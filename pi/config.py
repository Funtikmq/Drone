"""All settings in one place."""

# Flight controller (Pixhawk over USB)
CONNECTION_STRING = "/dev/ttyACM0"   # e.g. "udp:127.0.0.1:14550" for MAVProxy
BAUD_RATE = 57600

# Audio capture
AUDIO_DEVICE = 0        # None = default input; see `python -m sounddevice`
SAMPLE_RATE = 44100
CHANNELS = 1
BLOCK_SIZE = 1024          # samples per frame (~21 ms at 48 kHz)
# NOTCH_FREQUENCY_HZ = 500.0  # Set to the measured dominant motor-noise frequency
# NOTCH_QUALITY_FACTOR = 30.0

# Motor noise map: throttle (%, same scale as the motor test prompt) -> fundamental
# frequency (Hz) of the motor/propeller noise. Linear interpolation between points.
THROTTLE_NOISE_MAP = [
    (0, 0.0),        # motors idle: no notch
    (10, 600.0),
    (20, 150.0),
    (30, 200.0),
    (40, 250.0),
    (50, 300.0),
]
NOISE_HARMONICS = 6          # fundamental plus the first five harmonics
NOISE_NOTCH_Q = 15.0         # higher = narrower notch
NOISE_MIN_HZ = 30.0          # below this fundamental the notch bank is off
POST_FILTER_GAIN_DB = 6.0     # fixed gain after noise reduction; clips at full scale
SPECBLEACH_REDUCTION_DB = 20.0       # target broadband reduction
SPECBLEACH_FRAME_SIZE_SAMPLES = 2048  # ~46 ms at 44.1 kHz
SPECBLEACH_LEARN_FRAMES = 128
SPECBLEACH_REDUCTION_BLEND = 0.45
SPECBLEACH_REDUCTION_BAND_HZ = (4500.0, 5600.0)
SPECBLEACH_REDUCTION_BAND_RAMP_HZ = 250.0
SPECBLEACH_REDUCTION_BAND_BIAS_DB = 6.0
# Simulated capture (no microphone): loops a WAV file in real time
USE_SIMULATED_CAPTURE = False
SIM_WAV_PATH = "sample.wav"   # falls back to a 440 Hz sine if missing

# Communication (Pi -> PC)
import os
DESKTOP_HOST = os.environ.get("DESKTOP_HOST", "172.20.10.3")
DESKTOP_PORT = 5005
