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
    (10, 5000.0),
    (20, 150.0),
    (30, 200.0),
    (40, 250.0),
    (50, 300.0),
]
NOISE_HARMONICS = 4          # notch the fundamental and this many multiples (total = this)
NOISE_NOTCH_Q = 15.0         # higher = narrower notch
NOISE_MIN_HZ = 30.0          # below this fundamental the notch bank is off
POST_FILTER_GAIN_DB = 12.0    # fixed gain after noise reduction; clips at full scale

# Simulated capture (no microphone): loops a WAV file in real time
USE_SIMULATED_CAPTURE = False
SIM_WAV_PATH = "sample.wav"   # falls back to a 440 Hz sine if missing

# Communication (Pi -> PC)
import os
DESKTOP_HOST = os.environ.get("DESKTOP_HOST", "172.20.10.2")   
DESKTOP_PORT = 5005
