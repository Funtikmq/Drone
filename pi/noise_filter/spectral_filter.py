from __future__ import annotations

import numpy as np
import noisereduce as nr

from interfaces import AudioFrame, FilteredFrame, NoiseFilter
from .levels import rms_dbfs
from .throttle_map import NotchBank, ThrottleState, noise_frequencies


class SpectralNoiseFilter(NoiseFilter):
    def __init__(self, prop_decrease: float = 0.85, stationary: bool = False,
                 throttle: ThrottleState | None = None):
        """
        Initializes the spectral noise reduction filter.
        prop_decrease: noise reduction intensity (0.0 -> 1.0). 0.85 helps avoid metallic artifacts.
        stationary: If set to False, it adapts to changes in motor speed (RPM).
        throttle: if given, notches at the motor noise frequencies for the current
        throttle (config.THROTTLE_NOISE_MAP) are applied before noise reduction.
        """
        self.prop_decrease = prop_decrease
        self.stationary = stationary
        self.throttle = throttle
        self._notches = NotchBank()

    def process(self, frame: AudioFrame) -> FilteredFrame:
        samples = np.asarray(frame.samples, dtype=np.float32)
        if samples.ndim not in (1, 2) or samples.shape[0] == 0:
            raise ValueError("Audio must have shape (samples,) or (samples, channels)")
        if samples.ndim == 2 and samples.shape[1] == 0:
            raise ValueError("Audio must contain at least one channel")
        if frame.sample_rate <= 0:
            raise ValueError("Sample rate must be positive")
        if not np.all(np.isfinite(samples)):
            raise ValueError("Audio contains NaN or infinite values")

        raw_level = rms_dbfs(samples)
        if self.throttle is not None:
            freqs = noise_frequencies(self.throttle.percent, frame.sample_rate)
            as_2d = samples if samples.ndim == 2 else samples[:, None]
            notched = self._notches.process(as_2d.astype(np.float64), freqs, frame.sample_rate)
            samples = notched.astype(np.float32) if samples.ndim == 2 \
                else notched[:, 0].astype(np.float32)
        channel_first = samples.T if samples.ndim == 2 else samples.reshape(1, -1)
        active_channels = np.any(channel_first != 0, axis=1)
        cleaned = channel_first.copy()

        if np.any(active_channels):
            reduced = nr.reduce_noise(
                y=channel_first[active_channels],
                sr=frame.sample_rate,
                stationary=self.stationary,
                prop_decrease=self.prop_decrease,
                n_fft=512,
            )
            if not np.all(np.isfinite(reduced)):
                raise RuntimeError("Noise reduction produced NaN or infinite values")
            cleaned[active_channels] = reduced

        if samples.ndim == 2:
            cleaned = cleaned.T
        else:
            cleaned = cleaned[0]
        cleaned = np.clip(cleaned, -1.0, 1.0).astype(np.float32)
        cleaned_level = rms_dbfs(cleaned)
        output_frame = AudioFrame(
            samples=cleaned,
            sample_rate=frame.sample_rate,
            timestamp=frame.timestamp,
            seq=frame.seq,
        )

        return FilteredFrame(
            frame=output_frame,
            raw_level_db=raw_level,
            noise_level_db=cleaned_level,
        )
