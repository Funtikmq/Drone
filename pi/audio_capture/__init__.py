"""Audio capture: microphone (or simulated source) -> AudioFrame."""
from .sim_capture import SimulatedCapture
from .session import CaptureSession, make_capture

__all__ = ["MicCapture", "SimulatedCapture", "CaptureSession", "make_capture",
           "run_record_test"]


def __getattr__(name):
    # Lazy imports: sounddevice (PortAudio) is only needed for the real mic,
    # so the simulation also works on a machine without it.
    if name == "MicCapture":
        from .mic_capture import MicCapture
        return MicCapture
    if name == "run_record_test":
        from .test_capture import run_record_test
        return run_record_test
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
