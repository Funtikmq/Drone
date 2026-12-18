from __future__ import annotations

import numpy as np

import config
from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from .levels import rms_dbfs


class GainFilter(NoiseFilter):
    """Apply fixed gain after another filter, saturating at full scale."""

    def __init__(
        self,
        noise_filter: NoiseFilter,
        gain_db: float = config.POST_FILTER_GAIN_DB,
    ) -> None:
        if not np.isfinite(gain_db):
            raise ValueError("Gain must be finite")
        try:
            self._gain = 10.0 ** (float(gain_db) / 20.0)
        except OverflowError as exc:
            raise ValueError("Gain is too large") from exc
        self._noise_filter = noise_filter

    def process(self, frame: AudioFrame) -> FilteredFrame:
        result = self._noise_filter.process(frame)
        samples = np.asarray(result.frame.samples, dtype=np.float32)
        if not np.all(np.isfinite(samples)):
            raise RuntimeError("Filtered audio contains NaN or infinite values")

        amplified = np.clip(samples * self._gain, -1.0, 1.0).astype(np.float32)
        output_frame = AudioFrame(
            samples=amplified,
            sample_rate=result.frame.sample_rate,
            timestamp=result.frame.timestamp,
            seq=result.frame.seq,
        )
        return FilteredFrame(
            frame=output_frame,
            raw_level_db=result.raw_level_db,
            noise_level_db=rms_dbfs(amplified),
        )
