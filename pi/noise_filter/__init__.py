"""Motor/propeller noise removal and ambient noise level estimation.

Add filter implementations as separate files in this folder and export them
here.
"""

# from .notch_filter import NotchNoiseFilter
from .spectral_filter import SpectralNoiseFilter
from .rnnoise_filter import RNNoiseFilter
from .noise_repellent_filter import NoiseRepellentFilter
from .gain_filter import GainFilter
from .throttle_map import ThrottleState

__all__ = [
    "SpectralNoiseFilter",
    "RNNoiseFilter",
    "NoiseRepellentFilter",
    "GainFilter",
    "ThrottleState",
]
