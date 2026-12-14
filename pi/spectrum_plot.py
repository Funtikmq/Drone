"""Plot raw and filtered audio spectrograms to PNG."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from scipy.signal import spectrogram


def _mono_samples(samples: np.ndarray) -> np.ndarray:
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 2 and data.shape[1] > 0:
        data = data.mean(axis=1)
    if data.ndim != 1:
        raise ValueError("Audio samples must have shape (samples,) or (samples, channels)")
    if data.size < 256:
        raise ValueError("At least 256 audio samples are required to plot a spectrogram")
    if not np.all(np.isfinite(data)):
        raise ValueError("Audio samples contain NaN or infinite values")
    return data


def save_spectrogram_png(
    raw_samples: np.ndarray,
    filtered_samples: np.ndarray,
    sample_rate: int,
    output_path: str | Path,
    notch_frequency_hz: float | None = None,
) -> Path:
    """Save raw and filtered audio spectrograms and return the PNG path."""
    if sample_rate <= 0:
        raise ValueError("Sample rate must be positive")

    raw = _mono_samples(raw_samples)
    filtered = _mono_samples(filtered_samples)
    if raw.size != filtered.size:
        raise ValueError("Raw and filtered audio must have the same number of samples")

    nperseg = min(8192, raw.size)
    noverlap = nperseg * 3 // 4
    spectra = [
        spectrogram(
            samples,
            fs=sample_rate,
            nperseg=nperseg,
            noverlap=noverlap,
            scaling="density",
            mode="psd",
        )
        for samples in (raw, filtered)
    ]
    levels = [10 * np.log10(power + 1e-20) for _, _, power in spectra]
    vmax = max(float(np.max(level)) for level in levels)

    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True, sharey=True)
    try:
        for ax, title, (freqs, times, _), level in zip(
            axes, ("Raw", "Filtered"), spectra, levels
        ):
            image = ax.pcolormesh(
                times,
                freqs,
                level,
                shading="auto",
                vmin=vmax - 80,
                vmax=vmax,
            )
            if notch_frequency_hz is not None:
                ax.axhline(
                    notch_frequency_hz,
                    color="white",
                    linestyle="--",
                    linewidth=1,
                    label=f"Notch: {notch_frequency_hz:g} Hz",
                )
                ax.legend(loc="upper right")
            ax.set_title(title)
            ax.set_ylabel("Frequency (Hz)")
            ax.set_ylim(0, min(2000, sample_rate / 2))

        axes[-1].set_xlabel("Time (s)")
        fig.colorbar(image, ax=axes, label="Power spectral density (dB/Hz)")
        path = Path(output_path)
        fig.savefig(path, dpi=150, bbox_inches="tight")
    finally:
        plt.close(fig)

    return path
