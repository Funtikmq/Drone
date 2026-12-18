"""All settings in one place."""

# Flight controller (Pixhawk over USB)
CONNECTION_STRING = "/dev/ttyACM0"   # e.g. "udp:127.0.0.1:14550" for MAVProxy
BAUD_RATE = 57600

# Audio capture
AUDIO_DEVICE = "RDPSource"        # None = default input; see `python -m sounddevice`
SAMPLE_RATE = 44100
CHANNELS = 1
BLOCK_SIZE = 1024          # samples per frame (~21 ms at 48 kHz)
# NOTCH_FREQUENCY_HZ = 500.0  # Set to the measured dominant motor-noise frequency
# NOTCH_QUALITY_FACTOR = 30.0

# Simulated capture (no microphone): loops a WAV file in real time
USE_SIMULATED_CAPTURE = False
SIM_WAV_PATH = "sample.wav"   # falls back to a 440 Hz sine if missing

# Communication (Pi -> PC)
import os
DESKTOP_HOST = os.environ.get("DESKTOP_HOST", "172.20.10.2")   
DESKTOP_PORT = 5005
