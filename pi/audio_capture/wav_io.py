"""Shared WAV writer (16-bit PCM)."""
from __future__ import annotations

import wave

import numpy as np


def save_wav(path, samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Write float32 samples (n, channels) in [-1, 1] as a 16-bit WAV.

    Returns the int16 data that was written.
    """
    if samples.ndim == 1:
        samples = samples[:, None]
    audio = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(audio.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(audio.tobytes())
    return audio
