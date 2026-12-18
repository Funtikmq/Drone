#!/usr/bin/env python3
"""Entry point on the Pi. Starts the modules from a simple menu."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import numpy as np

from audio_capture import MicCapture
from interfaces import Communication

import config
from interfaces import AudioCapture, Communication
from noise_filter import SpectralNoiseFilter
# from noise_filter import NotchNoiseFilter
from spectrum_plot import save_spectrogram_png
from audio_capture.wav_io import save_wav

def make_capture() -> AudioCapture:
    """Real microphone, or the simulated WAV source if config says so."""
    if config.USE_SIMULATED_CAPTURE:
        from audio_capture import SimulatedCapture
        return SimulatedCapture()
    from audio_capture import MicCapture
    return MicCapture()


def audio_pipeline(stop_event: threading.Event,
                   comm: Communication | None = None,
                   verbose: bool = True,
                   save_plot: bool = False,
                   save_wav_files: bool = False) -> None:
    """capture -> filter (-> communication if given), until stop_event is set."""
    capture = MicCapture()
    noise_filter = SpectralNoiseFilter()
    raw_chunks: list[np.ndarray] = []
    filtered_chunks: list[np.ndarray] = []
    sample_rate: int | None = None

    capture.start()
    print("[audio] pipeline running" + (" (sending to PC)" if comm else " (local only)"))
    try:
        while not stop_event.is_set():
            frame = capture.read(timeout=0.5)
            if frame is None:
                continue
            result = noise_filter.process(frame)
            if save_plot or save_wav_files:
                raw_chunks.append(frame.samples.copy())
                filtered_chunks.append(result.frame.samples.copy())
                sample_rate = frame.sample_rate
            if comm is not None:
                comm.send(result)
            if verbose and frame.seq % 50 == 0:   # ~1 line per second
                print(f"[audio] #{frame.seq} raw {result.raw_level_db:6.1f} dBFS"
                      f" | ambient {result.noise_level_db:6.1f} dBFS")
    finally:
        capture.stop()
        if comm is not None:
            comm.close()
        if (save_plot or save_wav_files) and raw_chunks and sample_rate is not None:
            raw = np.concatenate(raw_chunks, axis=0)
            filtered = np.concatenate(filtered_chunks, axis=0)
            if save_wav_files:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                out_dir = Path(__file__).parent
                raw_path = out_dir / f"audio_{stamp}_raw.wav"
                filtered_path = out_dir / f"audio_{stamp}_filtered.wav"
                save_wav(raw_path, raw, sample_rate)
                save_wav(filtered_path, filtered, sample_rate)
                print(f"[audio] WAV saved: {raw_path}\n[audio] WAV saved: {filtered_path}")
            if save_plot and raw.shape[0] >= 256:
                output_path = Path(__file__).with_name("audio_spectrogram.png")
                saved_path = save_spectrogram_png(
                    raw,
                    filtered,
                    sample_rate,
                    output_path,
                    # notch_frequency_hz=noise_filter.notch_freq,
                )
                print(f"[audio] spectrogram saved to {saved_path}")
            elif save_plot:
                print("[audio] not enough samples to create a spectrogram")
        print("[audio] pipeline stopped")


def run_until_ctrl_c(
    comm: Communication | None = None,
    save_plot: bool = False,
    save_wav_files: bool = False,
) -> None:
    stop = threading.Event()
    try:
        audio_pipeline(stop, comm, save_plot=save_plot, save_wav_files=save_wav_files)
    except KeyboardInterrupt:
        stop.set()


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
        run_until_ctrl_c(save_plot=True, save_wav_files=True)

    elif choice == "3":
        from motors import run_motor_test
        stop = threading.Event()
        audio = threading.Thread(target=audio_pipeline, args=(stop,),
                                 kwargs={"save_wav_files": True}, daemon=True)
        audio.start()
        try:
            run_motor_test()
        finally:
            stop.set()
            audio.join(timeout=10)

    elif choice == "4":
        from communication import UdpCommunication
        print("Press Ctrl+C to stop.")
        run_until_ctrl_c(UdpCommunication())

    elif choice == "5":
        from audio_capture import run_record_test
        run_record_test()


    else:
        print("Unknown option.")


if __name__ == "__main__":
    main()