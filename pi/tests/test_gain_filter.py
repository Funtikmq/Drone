from __future__ import annotations

import unittest

import numpy as np

from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from noise_filter import GainFilter
from noise_filter.levels import rms_dbfs


class PassthroughFilter(NoiseFilter):
    def process(self, frame: AudioFrame) -> FilteredFrame:
        return FilteredFrame(
            frame=frame,
            raw_level_db=rms_dbfs(frame.samples),
            noise_level_db=rms_dbfs(frame.samples),
        )


class GainFilterTest(unittest.TestCase):
    def test_applies_configured_gain_and_preserves_frame_metadata(self) -> None:
        samples = np.full((32, 1), 0.1, dtype=np.float32)
        frame = AudioFrame(samples, 48000, 12.5, 7)

        result = GainFilter(PassthroughFilter(), gain_db=6.0).process(frame)

        expected = 0.1 * 10 ** (6.0 / 20.0)
        np.testing.assert_allclose(result.frame.samples, expected, rtol=1e-6)
        self.assertEqual(
            (result.frame.sample_rate, result.frame.timestamp, result.frame.seq),
            (48000, 12.5, 7),
        )
        self.assertAlmostEqual(result.raw_level_db, rms_dbfs(samples))
        self.assertAlmostEqual(result.noise_level_db, rms_dbfs(result.frame.samples))

    def test_limits_samples_to_full_scale(self) -> None:
        samples = np.array([[0.75], [-0.75]], dtype=np.float32)
        frame = AudioFrame(samples, 48000, 0.0, 0)

        result = GainFilter(PassthroughFilter(), gain_db=6.0).process(frame)

        np.testing.assert_array_equal(result.frame.samples, [[1.0], [-1.0]])

    def test_rejects_non_finite_gain(self) -> None:
        with self.assertRaisesRegex(ValueError, "Gain must be finite"):
            GainFilter(PassthroughFilter(), gain_db=float("nan"))


if __name__ == "__main__":
    unittest.main()
