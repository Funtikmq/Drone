"""Throttle -> motor noise frequencies, and a tracking notch bank.

The motor noise is harmonic and its fundamental follows the throttle, so a
fixed band cannot cover it. The map in config.THROTTLE_NOISE_MAP gives the
fundamental per throttle; this module interpolates it and builds notches at
the fundamental and its harmonics.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import iirnotch, sosfilt, tf2sos

import config


class ThrottleState:
    """Current throttle (%), written by the motor test, read by the filter."""

    def __init__(self) -> None:
        self.percent = 0.0


def noise_frequencies(throttle_percent: float, sample_rate: int) -> list[float]:
    """Frequencies (Hz) to notch for this throttle; empty when motors are idle."""
    points = sorted(config.THROTTLE_NOISE_MAP)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    fundamental = float(np.interp(throttle_percent, xs, ys))   # clamps at the ends
    if fundamental < config.NOISE_MIN_HZ:
        return []
    nyquist = sample_rate / 2
    freqs = [fundamental * k for k in range(1, config.NOISE_HARMONICS + 1)]
    return [f for f in freqs if f < nyquist * 0.95]


class NotchBank:
    """Cascade of notches that follows a changing list of frequencies.

    Filter state is kept across frames; it is reset only when the number of
    notches changes. Frequencies within `tolerance_hz` are not re-designed.
    """

    def __init__(self, tolerance_hz: float = 2.0) -> None:
        self._tol = tolerance_hz
        self._freqs: list[float] = []
        self._sos: np.ndarray | None = None
        self._zi: np.ndarray | None = None
        self._channels = 0
        self._rate = 0

    def _same(self, freqs: list[float]) -> bool:
        return (len(freqs) == len(self._freqs)
                and all(abs(a - b) <= self._tol for a, b in zip(freqs, self._freqs)))

    def process(self, samples: np.ndarray, freqs: list[float], sample_rate: int) -> np.ndarray:
        """samples: (n, channels) float. Returns the notched signal."""
        if not freqs:
            self._freqs, self._sos, self._zi = [], None, None
            return samples
        channels = samples.shape[1]
        if (self._sos is None or channels != self._channels or sample_rate != self._rate
                or not self._same(freqs)):
            sections = [tf2sos(*iirnotch(f, config.NOISE_NOTCH_Q, fs=sample_rate))
                        for f in freqs]
            sos = np.vstack(sections)
            if (self._zi is None or len(freqs) != len(self._freqs)
                    or channels != self._channels or sample_rate != self._rate):
                self._zi = np.zeros((sos.shape[0], 2, channels))
            self._sos, self._freqs = sos, list(freqs)
            self._channels, self._rate = channels, sample_rate
        out, self._zi = sosfilt(self._sos, samples, axis=0, zi=self._zi)
        return out
