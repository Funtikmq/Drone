"""Motor/propeller noise removal and ambient noise level estimation.

Owner: colleague. Add new filters as separate files in this folder and
export the one to use here.
"""

# from .notch_filter import NotchNoiseFilter
from .spectral_filter import SpectralNoiseFilter
from .throttle_map import ThrottleState

__all__ = ["SpectralNoiseFilter", "ThrottleState"]
