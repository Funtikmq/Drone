from __future__ import annotations

import numpy as np
from scipy.signal import iirnotch, lfilter

import config
from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from .levels import rms_dbfs


class NotchNoiseFilter(NoiseFilter):
    """Attenuate one configured frequency while preserving state across frames."""

    def __init__(self):
        if config.NOTCH_FREQUENCY_HZ <= 0:
            raise ValueError("Notch frequency must be positive")
        if config.NOTCH_QUALITY_FACTOR <= 0:
            raise ValueError("Quality factor must be positive")

        self.notch_freq = config.NOTCH_FREQUENCY_HZ
        self.quality_factor = config.NOTCH_QUALITY_FACTOR
        self._sample_rate: int | None = None
        self._n_channels: int | None = None
        self._b: np.ndarray | None = None
        self._a: np.ndarray | None = None
        self._state: np.ndarray | None = None

    def _initialize(self, sample_rate: int, n_channels: int) -> None:
        if sample_rate <= 0 or self.notch_freq >= sample_rate / 2:
            raise ValueError("Notch frequency must be below the Nyquist frequency")

        self._b, self._a = iirnotch(
            self.notch_freq,
            self.quality_factor,
            fs=sample_rate,
        )
        self._state = np.zeros((max(len(self._a), len(self._b)) - 1, n_channels))
        self._sample_rate = sample_rate
        self._n_channels = n_channels

    def process(self, frame: AudioFrame) -> FilteredFrame:
        samples = np.asarray(frame.samples, dtype=np.float32)
        if samples.ndim == 1:
            samples = samples.reshape(-1, 1)
        if samples.ndim != 2 or samples.shape[0] == 0 or samples.shape[1] == 0:
            raise ValueError("Audio must have shape (samples, channels)")
        if not np.all(np.isfinite(samples)):
            raise ValueError("Audio contains NaN or infinite values")

        n_channels = samples.shape[1]
        if (
            self._sample_rate != frame.sample_rate
            or self._n_channels != n_channels
        ):
            self._initialize(frame.sample_rate, n_channels)

        if self._b is None or self._a is None or self._state is None:
            raise RuntimeError("Notch filter was not initialized")

        raw_level = rms_dbfs(samples)
        filtered, self._state = lfilter(
            self._b,
            self._a,
            samples,
            axis=0,
            zi=self._state,
        )
        filtered = np.clip(filtered, -1.0, 1.0).astype(np.float32)
        filtered_level = rms_dbfs(filtered)
        output_frame = AudioFrame(
            samples=filtered,
            sample_rate=frame.sample_rate,
            timestamp=frame.timestamp,
            seq=frame.seq,
        )

        return FilteredFrame(
            frame=output_frame,
            raw_level_db=raw_level,
            noise_level_db=filtered_level,
        )
