#!/usr/bin/env python3
"""Entry point on the Pi. Starts the modules from a simple menu."""
from __future__ import annotations

import threading
import time
import wave
from datetime import datetime

import numpy as np

from audio_capture import MicCapture
from interfaces import Communication
from noise_filter import PassThroughFilter


def audio_pipeline(stop_event: threading.Event,
                   comm: Communication | None = None,
                   verbose: bool = True) -> None:
    """capture -> filter (-> communication if given), until stop_event is set."""
    capture = MicCapture()
    noise_filter = PassThroughFilter()

    capture.start()
    print("[audio] pipeline running" + (" (sending to PC)" if comm else " (local only)"))
    try:
        while not stop_event.is_set():
            frame = capture.read(timeout=0.5)
            if frame is None:
                continue
            result = noise_filter.process(frame)
            if comm is not None:
                comm.send(result)
            if verbose and frame.seq % 50 == 0:   # ~1 line per second
                print(f"[audio] #{frame.seq} raw {result.raw_level_db:6.1f} dBFS"
                      f" | ambient {result.noise_level_db:6.1f} dBFS")
    finally:
        capture.stop()
        if comm is not None:
            comm.close()
        print("[audio] pipeline stopped")


def run_until_ctrl_c(comm: Communication | None = None) -> None:
    stop = threading.Event()
    try:
        audio_pipeline(stop, comm)
    except KeyboardInterrupt:
        stop.set()


# --------------------------------------------------------------------------
# Capture-only test: record from MicCapture and save to a WAV file
# --------------------------------------------------------------------------
def record_to_wav(seconds: float, path: str) -> None:
    """Record with MicCapture only (no filter, no network) and save a WAV file."""
    import sounddevice as sd
    import config

    try:
        dev = sd.query_devices(config.AUDIO_DEVICE, "input")
        print(f"[capture] input device: {dev['name']} "
              f"(max {dev['max_input_channels']} in ch)")
    except Exception as exc:                    # bad/missing device -> clear message
        print(f"[capture] cannot open input device {config.AUDIO_DEVICE!r}: {exc}")
        print("[capture] available devices:\n" + str(sd.query_devices()))
        return

    capture = MicCapture()
    chunks: list[np.ndarray] = []
    sample_rate = config.SAMPLE_RATE
    channels = config.CHANNELS
    last_seq = None
    dropped = 0

    capture.start()
    print(f"[capture] recording {seconds:.0f} s -> {path} (Ctrl+C to stop early)")
    t_end = time.monotonic() + seconds
    try:
        while time.monotonic() < t_end:
            frame = capture.read(timeout=0.5)
            if frame is None:
                continue
            # seq increments in the callback even when the queue is full,
            # so a gap here means frames were lost
            if last_seq is not None and frame.seq != last_seq + 1:
                dropped += frame.seq - last_seq - 1
            last_seq = frame.seq
            sample_rate = frame.sample_rate
            chunks.append(frame.samples)        # float32, shape (BLOCK_SIZE, CHANNELS)
    except KeyboardInterrupt:
        print("\n[capture] stopped by user")
    finally:
        capture.stop()

    if not chunks:
        print("[capture] no frames received - check the microphone")
        return

    pcm = np.concatenate(chunks, axis=0)        # (n_samples, channels), interleaved
    audio = (np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)                      # int16
        wf.setframerate(int(sample_rate))
        wf.writeframes(audio.tobytes())

    duration = audio.shape[0] / sample_rate
    peak_db = 20 * np.log10(max(np.abs(audio).max(), 1) / 32768)
    rms_db = 20 * np.log10(max(np.sqrt(np.mean(audio.astype(np.float64) ** 2)), 1) / 32768)
    print(f"[capture] saved {path}: {len(chunks)} frames, {duration:.2f} s, "
          f"{sample_rate} Hz, {channels} ch")
    print(f"[capture] peak {peak_db:6.1f} dBFS | rms {rms_db:6.1f} dBFS"
          f" | dropped frames: {dropped}")


def main() -> None:
    print("1) Motor test only")
    print("2) Audio capture + filter (local, prints levels)")
    print("3) Audio capture + filter + motor test")
    print("4) Audio capture + filter + send to PC")
    print("5) Audio capture only (record and save to WAV)")
    choice = input("Select: ").strip()

    if choice == "1":
        from motors import run_motor_test
        run_motor_test()

    elif choice == "2":
        print("Press Ctrl+C to stop.")
        run_until_ctrl_c()

    elif choice == "3":
        from motors import run_motor_test
        stop = threading.Event()
        audio = threading.Thread(target=audio_pipeline, args=(stop,), daemon=True)
        audio.start()
        try:
            run_motor_test()
        finally:
            stop.set()
            audio.join(timeout=3)

    elif choice == "4":
        from communication import UdpCommunication
        print("Press Ctrl+C to stop.")
        run_until_ctrl_c(UdpCommunication())

    elif choice == "5":
        secs = input("Duration in seconds [10]: ").strip()
        default_name = datetime.now().strftime("capture_%Y%m%d_%H%M%S.wav")
        name = input(f"Output file [{default_name}]: ").strip() or default_name
        record_to_wav(float(secs) if secs else 10.0, name)

    else:
        print("Unknown option.")


if __name__ == "__main__":
    main()