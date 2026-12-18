from __future__ import annotations

import numpy as np
from pyrnnoise import RNNoise

from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from .levels import rms_dbfs
from .throttle_map import NotchBank, ThrottleState, noise_frequencies

_RNNOISE_FRAME_SIZE = 480


class RNNoiseFilter(NoiseFilter):
    """Streaming RNNoise denoiser with optional throttle-tracked notches."""

    def __init__(self, throttle: ThrottleState | None = None) -> None:
        self.throttle = throttle
        self._notches = NotchBank()
        self._denoiser: RNNoise | None = None
        self._sample_rate: int | None = None
        self._n_channels: int | None = None
        self._output_buffer: np.ndarray | None = None

    def _initialize(self, sample_rate: int, n_channels: int) -> None:
        self._denoiser = RNNoise(sample_rate=sample_rate)
        self._sample_rate = sample_rate
        self._n_channels = n_channels
        # RNNoise emits complete 480-sample frames; this cushion preserves
        # the input block length while those frames are assembled.
        self._output_buffer = np.zeros(
            (n_channels, _RNNOISE_FRAME_SIZE), dtype=np.float32
        )

    def process(self, frame: AudioFrame) -> FilteredFrame:
        samples = np.asarray(frame.samples, dtype=np.float32)
        mono = samples.ndim == 1
        if mono:
            samples = samples[:, None]
        if samples.ndim != 2 or samples.shape[0] == 0 or samples.shape[1] == 0:
            raise ValueError("Audio must have shape (samples,) or (samples, channels)")
        if frame.sample_rate <= 0:
            raise ValueError("Sample rate must be positive")
        if not np.all(np.isfinite(samples)):
            raise ValueError("Audio contains NaN or infinite values")

        n_channels = samples.shape[1]
        if self._sample_rate != frame.sample_rate or self._n_channels != n_channels:
            self._initialize(frame.sample_rate, n_channels)
        if self._denoiser is None or self._output_buffer is None:
            raise RuntimeError("RNNoise was not initialized")

        raw_level = rms_dbfs(samples)
        if self.throttle is not None:
            freqs = noise_frequencies(self.throttle.percent, frame.sample_rate)
            samples = self._notches.process(
                samples.astype(np.float64), freqs, frame.sample_rate
            ).astype(np.float32)

        pcm = np.clip(np.rint(samples.T * 32768.0), -32768, 32767).astype(np.int16)
        denoised_frames = [
            denoised
            for _, denoised in self._denoiser.denoise_chunk(pcm)
        ]
        if denoised_frames:
            denoised = np.concatenate(denoised_frames, axis=1).astype(np.float32)
            denoised /= 32768.0
            if denoised.shape[0] != n_channels or not np.all(np.isfinite(denoised)):
                raise RuntimeError("RNNoise produced invalid audio")
            self._output_buffer = np.concatenate(
                (self._output_buffer, denoised), axis=1
            )

        n_samples = samples.shape[0]
        if self._output_buffer.shape[1] < n_samples:
            raise RuntimeError("RNNoise did not produce enough samples for this frame")
        cleaned = self._output_buffer[:, :n_samples].T.copy()
        self._output_buffer = self._output_buffer[:, n_samples:].copy()
        if mono:
            cleaned = cleaned[:, 0]
        cleaned = np.clip(cleaned, -1.0, 1.0).astype(np.float32)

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