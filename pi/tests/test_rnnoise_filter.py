from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np

from interfaces import AudioFrame
from noise_filter import RNNoiseFilter, ThrottleState


class RNNoiseFilterTest(unittest.TestCase):
    def test_process_preserves_audio_frame_contract(self) -> None:
        samples = np.sin(np.linspace(0, 8 * np.pi, 1024, dtype=np.float32))[:, None]
        frame = AudioFrame(samples=samples, sample_rate=44100, timestamp=12.5, seq=7)

        result = RNNoiseFilter().process(frame)

        self.assertEqual(result.frame.samples.shape, samples.shape)
        self.assertEqual(result.frame.samples.dtype, np.float32)
        self.assertEqual(
            (result.frame.sample_rate, result.frame.timestamp, result.frame.seq),
            (44100, 12.5, 7),
        )
        self.assertTrue(np.all(np.isfinite(result.frame.samples)))
        self.assertLessEqual(float(np.abs(result.frame.samples).max()), 1.0)
        self.assertTrue(np.isfinite(result.raw_level_db))
        self.assertTrue(np.isfinite(result.noise_level_db))

    def test_stream_reinitializes_when_channel_count_changes(self) -> None:
        denoiser = RNNoiseFilter()
        mono = AudioFrame(
            samples=np.zeros((1024, 1), dtype=np.float32),
            sample_rate=48000,
            timestamp=0.0,
            seq=0,
        )
        stereo = AudioFrame(
            samples=np.zeros((1024, 2), dtype=np.float32),
            sample_rate=48000,
            timestamp=1.0,
            seq=1,
        )

        self.assertEqual(denoiser.process(mono).frame.samples.shape, (1024, 1))
        self.assertEqual(denoiser.process(stereo).frame.samples.shape, (1024, 2))

    def test_suppresses_stationary_noise(self) -> None:
        rng = np.random.default_rng(42)
        denoiser = RNNoiseFilter()
        input_chunks = []
        output_chunks = []
        for seq in range(12):
            samples = rng.normal(0.0, 0.2, (1024, 1)).astype(np.float32)
            output = denoiser.process(
                AudioFrame(samples, 48000, seq / 50, seq)
            ).frame.samples
            if seq >= 2:
                input_chunks.append(samples)
                output_chunks.append(output)

        input_rms = float(np.sqrt(np.mean(np.concatenate(input_chunks) ** 2)))
        output_rms = float(np.sqrt(np.mean(np.concatenate(output_chunks) ** 2)))
        self.assertLess(output_rms, input_rms * 0.5)

    def test_applies_throttle_map_notches_before_rnnoise(self) -> None:
        captured: list[np.ndarray] = []

        class PassthroughRNNoise:
            def __init__(self, sample_rate: int) -> None:
                self.sample_rate = sample_rate

            def denoise_chunk(self, samples: np.ndarray):
                captured.append(samples.copy())
                return (
                    (np.zeros((1, 1), dtype=np.float32), samples[:, start:start + 480])
                    for start in range(0, samples.shape[1], 480)
                )

        rate = 48000
        samples = (
            0.5 * np.sin(2 * np.pi * 500 * np.arange(4800) / rate)
        ).astype(np.float32)[:, None]
        throttle = ThrottleState()
        throttle.percent = 10.0
        frame = AudioFrame(samples, rate, 0.0, 0)

        with patch("noise_filter.rnnoise_filter.RNNoise", PassthroughRNNoise):
            RNNoiseFilter(throttle=throttle).process(frame)

        filtered_input = captured[0].astype(np.float32) / 32768.0
        self.assertLess(float(np.sqrt(np.mean(filtered_input ** 2))), 0.2)

    def test_rejects_non_finite_samples(self) -> None:
        frame = AudioFrame(
            samples=np.array([[np.nan]], dtype=np.float32),
            sample_rate=48000,
            timestamp=0.0,
            seq=0,
        )

        with self.assertRaisesRegex(ValueError, "NaN or infinite"):
            RNNoiseFilter().process(frame)


if __name__ == "__main__":
    unittest.main()
