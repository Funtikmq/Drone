from __future__ import annotations

import ctypes
import unittest
from unittest.mock import Mock, patch

import numpy as np

import config
from interfaces import AudioFrame
from noise_filter.noise_repellent_filter import (
    NoiseRepellentFilter,
    _DenoiserParameters,
    _load_library,
)
from noise_filter.throttle_map import ThrottleState


class NativeFunction:
    def __init__(self, function) -> None:
        self._function = function
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._function(*args)


class FakeLibrary:
    def __init__(self) -> None:
        self.initialized: list[tuple[int, float, int]] = []
        self.parameters: list[_DenoiserParameters] = []
        self.freed: list[int] = []
        self.processed_inputs: list[np.ndarray] = []
        self.specbleach_denoiser_get_default_parameters = NativeFunction(
            self._default_parameters
        )
        self.specbleach_denoiser_get_noise_profile_size = NativeFunction(
            lambda instance: 1025
        )
        self.specbleach_denoiser_initialize = NativeFunction(self._initialize)
        self.specbleach_denoiser_free = NativeFunction(self.freed.append)
        self.specbleach_denoiser_load_parameters = NativeFunction(
            self._load_parameters
        )
        self.specbleach_denoiser_process = NativeFunction(self._process)

    @staticmethod
    def _default_parameters() -> _DenoiserParameters:
        parameters = _DenoiserParameters()
        parameters.whitening_factor = 0.75
        return parameters

    def _initialize(self, sample_rate: int, frame_size_ms: float, flags: int) -> int:
        self.initialized.append((sample_rate, frame_size_ms, flags))
        return len(self.initialized)

    def _load_parameters(self, instance, parameters, size: int) -> bool:
        params = ctypes.cast(
            parameters, ctypes.POINTER(_DenoiserParameters)
        ).contents
        self.parameters.append(
            _DenoiserParameters.from_buffer_copy(
                ctypes.string_at(ctypes.byref(params), size)
            )
        )
        return size == ctypes.sizeof(_DenoiserParameters)

    def _process(self, instance, n_samples: int, input_pointer, output_pointer) -> bool:
        input_samples = np.ctypeslib.as_array(input_pointer, shape=(n_samples,))
        output_samples = np.ctypeslib.as_array(output_pointer, shape=(n_samples,))
        self.processed_inputs.append(input_samples.copy())
        output_samples[:] = input_samples * 0.5
        return True


class NoiseRepellentFilterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.library = FakeLibrary()
        self.library_patch = patch(
            "noise_filter.noise_repellent_filter._load_library",
            return_value=self.library,
        )
        self.library_patch.start()
        self.addCleanup(self.library_patch.stop)

    def test_process_preserves_frame_contract_and_configures_adaptive_filter(self) -> None:
        samples = np.full((1024, 1), 0.4, dtype=np.float32)
        frame = AudioFrame(samples, 44100, 12.5, 7)
        denoiser = NoiseRepellentFilter()

        result = denoiser.process(frame)

        self.assertEqual(result.frame.samples.shape, samples.shape)
        np.testing.assert_allclose(result.frame.samples, 0.2)
        self.assertEqual(
            (result.frame.sample_rate, result.frame.timestamp, result.frame.seq),
            (44100, 12.5, 7),
        )
        self.assertEqual(len(self.library.initialized), 1)
        self.assertEqual(self.library.initialized[0][0], 44100)
        self.assertAlmostEqual(self.library.initialized[0][1], 2048 * 1000 / 44100)
        self.assertEqual(self.library.initialized[0][2], 0)
        parameters = self.library.parameters[0]
        self.assertEqual(parameters.learn_noise, 1)
        self.assertTrue(parameters.adaptive_noise)
        self.assertEqual(parameters.noise_estimation_method, 0)
        self.assertEqual(parameters.smoothing_mode, 1)
        self.assertTrue(parameters.transient_protection_enable)
        self.assertAlmostEqual(
            parameters.reduction_blend, config.SPECBLEACH_REDUCTION_BLEND
        )
        self.assertTrue(parameters.reduction_curve_enabled)
        self.assertEqual(parameters.reduction_curve_size, 1025)
        reduction_curve = np.ctypeslib.as_array(
            parameters.reduction_curve_bias,
            shape=(parameters.reduction_curve_size,),
        )
        band_center = sum(config.SPECBLEACH_REDUCTION_BAND_HZ) / 2
        band_bin = round(band_center / (44100 / 2) * 1024)
        self.assertAlmostEqual(
            float(reduction_curve[band_bin]),
            config.SPECBLEACH_REDUCTION_BAND_BIAS_DB,
        )
        self.assertAlmostEqual(parameters.reduction_gain, 0.1)
        self.assertAlmostEqual(parameters.whitening_factor, 0.75)
        for seq in range(1, config.SPECBLEACH_LEARN_FRAMES):
            denoiser.process(AudioFrame(samples, 44100, seq / 50, seq))
        self.assertEqual([p.learn_noise for p in self.library.parameters], [1, 0])
        denoiser.close()
        self.assertEqual(self.library.freed, [1])

    def test_applies_throttle_harmonic_notches_before_denoising(self) -> None:
        throttle = ThrottleState()
        throttle.percent = 20.0
        samples = np.full((1024, 1), 0.4, dtype=np.float32)
        notch_bank = Mock()
        notch_bank.process.side_effect = (
            lambda audio, freqs, sample_rate: audio * 0.25
        )
        with patch(
            "noise_filter.noise_repellent_filter.NotchBank",
            return_value=notch_bank,
        ):
            denoiser = NoiseRepellentFilter(throttle=throttle)

        denoiser.process(AudioFrame(samples, 48000, 0.0, 0))

        notch_args = notch_bank.process.call_args.args
        self.assertEqual(notch_args[1], [150.0, 300.0, 450.0, 600.0, 750.0, 900.0])
        self.assertEqual(notch_args[2], 48000)
        np.testing.assert_allclose(self.library.processed_inputs[0], samples[:, 0] * 0.25)
        denoiser.close()

    def test_process_creates_one_native_instance_per_channel(self) -> None:
        samples = np.column_stack(
            (np.full(32, 0.4, dtype=np.float32), np.full(32, -0.2, dtype=np.float32))
        )
        denoiser = NoiseRepellentFilter()
        result = denoiser.process(AudioFrame(samples, 48000, 0.0, 0))

        self.assertEqual(result.frame.samples.shape, samples.shape)
        np.testing.assert_allclose(result.frame.samples, samples * 0.5)
        self.assertEqual(len(self.library.initialized), 2)
        denoiser.close()
        self.assertEqual(self.library.freed, [1, 2])

    def test_rejects_non_finite_samples(self) -> None:
        denoiser = NoiseRepellentFilter()
        frame = AudioFrame(np.array([[np.nan]], dtype=np.float32), 48000, 0.0, 0)

        with self.assertRaisesRegex(ValueError, "NaN or infinite"):
            denoiser.process(frame)

    def test_reports_missing_native_library(self) -> None:
        with patch("noise_filter.noise_repellent_filter.find_library", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "libspecbleach v0.5.0"):
                _load_library()
