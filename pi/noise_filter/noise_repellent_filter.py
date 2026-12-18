from __future__ import annotations

import ctypes
from ctypes.util import find_library

import numpy as np

import config
from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from .levels import rms_dbfs
from .throttle_map import NotchBank, ThrottleState, noise_frequencies

_UINT32_MAX = (1 << 32) - 1
_LEARN_ALL = 1
_LEARN_OFF = 0
_SMOOTHING_NLM_2D = 1


class _DenoiserParameters(ctypes.Structure):
    _fields_ = [
        ("learn_noise", ctypes.c_int),
        ("residual_listen", ctypes.c_bool),
        ("reduction_gain", ctypes.c_float),
        ("smoothing_factor", ctypes.c_float),
        ("smoothing_mode", ctypes.c_int),
        ("dftt_strength", ctypes.c_float),
        ("whitening_factor", ctypes.c_float),
        ("adaptive_noise", ctypes.c_bool),
        ("noise_estimation_method", ctypes.c_int),
        ("masking_depth", ctypes.c_float),
        ("suppression_strength", ctypes.c_float),
        ("aggressiveness", ctypes.c_float),
        ("tonal_reduction_gain", ctypes.c_float),
        ("transient_protection_enable", ctypes.c_bool),
        ("noise_profile_scale", ctypes.c_float),
        ("reduction_curve_bias", ctypes.POINTER(ctypes.c_float)),
        ("reduction_curve_enabled", ctypes.c_bool),
        ("reduction_curve_size", ctypes.c_uint32),
        ("tonal_noise_profile_scale", ctypes.c_float),
        ("reduction_blend", ctypes.c_float),
    ]


def _load_library() -> ctypes.CDLL:
    library_path = find_library("specbleach")
    if library_path is None:
        raise RuntimeError(
            "libspecbleach v0.5.0 was not found. Install it using the "
            "instructions in README.md."
        )
    return ctypes.CDLL(library_path)


class NoiseRepellentFilter(NoiseFilter):
    """Streaming adapter for the single-channel libspecbleach denoiser."""

    def __init__(self, throttle: ThrottleState | None = None) -> None:
        self._library = _load_library()
        try:
            self._library.specbleach_denoiser_get_default_parameters.restype = (
                _DenoiserParameters
            )
            self._library.specbleach_denoiser_get_noise_profile_size.argtypes = [
                ctypes.c_void_p
            ]
            self._library.specbleach_denoiser_get_noise_profile_size.restype = (
                ctypes.c_uint32
            )
            self._library.specbleach_denoiser_initialize.argtypes = [
                ctypes.c_uint32,
                ctypes.c_float,
                ctypes.c_uint32,
            ]
            self._library.specbleach_denoiser_initialize.restype = ctypes.c_void_p
            self._library.specbleach_denoiser_free.argtypes = [ctypes.c_void_p]
            self._library.specbleach_denoiser_load_parameters.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_DenoiserParameters),
                ctypes.c_uint32,
            ]
            self._library.specbleach_denoiser_load_parameters.restype = ctypes.c_bool
            self._library.specbleach_denoiser_process.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
            ]
            self._library.specbleach_denoiser_process.restype = ctypes.c_bool
        except AttributeError as exc:
            raise RuntimeError(
                "The installed libspecbleach does not expose the v0.5.0 API."
            ) from exc

        self._instances: list[int] = []
        self._sample_rate: int | None = None
        self._n_channels: int | None = None
        self._parameters: _DenoiserParameters | None = None
        self._learn_frames_remaining = 0
        self._reduction_curve: np.ndarray | None = None
        self._throttle = throttle
        self._notches = NotchBank()

    @staticmethod
    def _make_reduction_curve(
        sample_rate: int, profile_size: int
    ) -> np.ndarray:
        low_hz, high_hz = config.SPECBLEACH_REDUCTION_BAND_HZ
        ramp_hz = config.SPECBLEACH_REDUCTION_BAND_RAMP_HZ
        bias_db = config.SPECBLEACH_REDUCTION_BAND_BIAS_DB
        if (
            not np.isfinite(low_hz)
            or not np.isfinite(high_hz)
            or not np.isfinite(ramp_hz)
            or not np.isfinite(bias_db)
            or low_hz < 0
            or high_hz <= low_hz
            or ramp_hz < 0
        ):
            raise ValueError("Invalid Noise Repellent reduction band")

        frequencies = np.linspace(
            0.0, sample_rate / 2.0, profile_size, dtype=np.float32
        )
        if ramp_hz == 0:
            weights = ((frequencies >= low_hz) & (frequencies <= high_hz)).astype(
                np.float32
            )
        else:
            fade_in = np.clip(
                (frequencies - (low_hz - ramp_hz)) / ramp_hz, 0.0, 1.0
            )
            fade_out = np.clip(
                ((high_hz + ramp_hz) - frequencies) / ramp_hz, 0.0, 1.0
            )
            weights = np.minimum(fade_in, fade_out)
        return np.asarray(weights * bias_db, dtype=np.float32)

    def _initialize(self, sample_rate: int, n_channels: int) -> None:
        self.close()
        frame_size_ms = (
            config.SPECBLEACH_FRAME_SIZE_SAMPLES * 1000.0 / sample_rate
        )
        reduction_gain = 10.0 ** (-config.SPECBLEACH_REDUCTION_DB / 20.0)
        instances: list[int] = []
        parameters = self._library.specbleach_denoiser_get_default_parameters()
        parameters.learn_noise = (
            _LEARN_ALL if config.SPECBLEACH_LEARN_FRAMES > 0 else _LEARN_OFF
        )
        parameters.adaptive_noise = True
        parameters.noise_estimation_method = 0  # SPP-MMSE
        parameters.smoothing_mode = _SMOOTHING_NLM_2D
        parameters.reduction_gain = reduction_gain
        parameters.reduction_blend = config.SPECBLEACH_REDUCTION_BLEND
        parameters.transient_protection_enable = True
        reduction_curve: np.ndarray | None = None
        try:
            for _ in range(n_channels):
                instance = self._library.specbleach_denoiser_initialize(
                    sample_rate, frame_size_ms, 0
                )
                if not instance:
                    raise RuntimeError("libspecbleach could not initialize a denoiser")
                instances.append(instance)

                if reduction_curve is None:
                    profile_size = int(
                        self._library.specbleach_denoiser_get_noise_profile_size(
                            instance
                        )
                    )
                    if profile_size == 0:
                        raise RuntimeError(
                            "libspecbleach returned an invalid noise profile size"
                        )
                    if config.SPECBLEACH_REDUCTION_BAND_BIAS_DB != 0:
                        reduction_curve = self._make_reduction_curve(
                            sample_rate, profile_size
                        )
                        parameters.reduction_curve_bias = (
                            reduction_curve.ctypes.data_as(
                                ctypes.POINTER(ctypes.c_float)
                            )
                        )
                        parameters.reduction_curve_enabled = True
                        parameters.reduction_curve_size = profile_size

                if not self._library.specbleach_denoiser_load_parameters(
                    instance, ctypes.byref(parameters), ctypes.sizeof(parameters)
                ):
                    raise RuntimeError("libspecbleach rejected its denoiser parameters")
        except Exception:
            for instance in instances:
                self._library.specbleach_denoiser_free(instance)
            raise

        self._instances = instances
        self._sample_rate = sample_rate
        self._n_channels = n_channels
        self._parameters = parameters
        self._learn_frames_remaining = config.SPECBLEACH_LEARN_FRAMES
        self._reduction_curve = reduction_curve

    def process(self, frame: AudioFrame) -> FilteredFrame:
        samples = np.asarray(frame.samples, dtype=np.float32)
        mono = samples.ndim == 1
        if mono:
            samples = samples[:, None]
        if samples.ndim != 2 or samples.shape[0] == 0 or samples.shape[1] == 0:
            raise ValueError("Audio must have shape (samples,) or (samples, channels)")
        if frame.sample_rate <= 0:
            raise ValueError("Sample rate must be positive")
        if samples.shape[0] > _UINT32_MAX:
            raise ValueError("Audio frame is too large for libspecbleach")
        if not np.all(np.isfinite(samples)):
            raise ValueError("Audio contains NaN or infinite values")

        n_channels = samples.shape[1]
        if self._sample_rate != frame.sample_rate or self._n_channels != n_channels:
            self._initialize(frame.sample_rate, n_channels)

        raw_level = rms_dbfs(samples)
        if self._throttle is not None:
            frequencies = noise_frequencies(
                self._throttle.percent, frame.sample_rate
            )
            samples = self._notches.process(
                samples.astype(np.float64), frequencies, frame.sample_rate
            ).astype(np.float32)

        cleaned = np.empty_like(samples)
        for channel, instance in enumerate(self._instances):
            input_channel = np.ascontiguousarray(samples[:, channel])
            output_channel = np.empty_like(input_channel)
            input_pointer = input_channel.ctypes.data_as(
                ctypes.POINTER(ctypes.c_float)
            )
            output_pointer = output_channel.ctypes.data_as(
                ctypes.POINTER(ctypes.c_float)
            )
            if not self._library.specbleach_denoiser_process(
                instance, input_channel.size, input_pointer, output_pointer
            ):
                raise RuntimeError("libspecbleach failed to process an audio frame")
            cleaned[:, channel] = output_channel

        if self._learn_frames_remaining > 0:
            self._learn_frames_remaining -= 1
            if self._learn_frames_remaining == 0:
                self._finish_learning()

        if not np.all(np.isfinite(cleaned)):
            raise RuntimeError("libspecbleach produced NaN or infinite values")
        cleaned = np.clip(cleaned, -1.0, 1.0).astype(np.float32)
        if mono:
            cleaned = cleaned[:, 0]

        output_frame = AudioFrame(
            samples=cleaned,
            sample_rate=frame.sample_rate,
            timestamp=frame.timestamp,
            seq=frame.seq,
        )
        return FilteredFrame(
            frame=output_frame,
            raw_level_db=raw_level,
            noise_level_db=rms_dbfs(cleaned),
        )

    def _finish_learning(self) -> None:
        if self._parameters is None:
            raise RuntimeError("libspecbleach parameters were not initialized")
        self._parameters.learn_noise = _LEARN_OFF
        for instance in self._instances:
            if not self._library.specbleach_denoiser_load_parameters(
                instance,
                ctypes.byref(self._parameters),
                ctypes.sizeof(self._parameters),
            ):
                raise RuntimeError("libspecbleach failed to finalize noise learning")

    def close(self) -> None:
        for instance in self._instances:
            self._library.specbleach_denoiser_free(instance)
        self._instances = []
        self._sample_rate = None
        self._n_channels = None
        self._parameters = None
        self._learn_frames_remaining = 0
        self._reduction_curve = None
