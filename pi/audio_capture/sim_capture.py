"""Simulated capture: plays a WAV file in a loop as if it came from a microphone.

Delivers one block of config.BLOCK_SIZE samples every BLOCK_SIZE / SAMPLE_RATE
seconds (real time), so the rest of the pipeline behaves as with MicCapture.
"""
from __future__ import annotations

import os
import queue
import threading
import time
import wave

import numpy as np

import config
from interfaces import AudioCapture, AudioFrame


def _load_wav(path: str, target_rate: int) -> np.ndarray:
    """Read a WAV file as mono float32 in [-1, 1], resampled to target_rate."""
    with wave.open(path, "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        raw = wav.readframes(wav.getnframes())

    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"unsupported WAV sample width: {width} bytes")

    data = data.reshape(-1, channels).mean(axis=1)

    if rate != target_rate and len(data) > 1:
        n_out = int(round(len(data) * target_rate / rate))
        x_old = np.linspace(0.0, 1.0, len(data), endpoint=False)
        x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
        data = np.interp(x_new, x_old, data).astype(np.float32)
    return data.astype(np.float32)


def _sine(seconds: float = 2.0, freq: float = 440.0) -> np.ndarray:
    t = np.arange(int(seconds * config.SAMPLE_RATE)) / config.SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class SimulatedCapture(AudioCapture):
    def __init__(self, path: str | None = None) -> None:
        self._path = path or config.SIM_WAV_PATH
        self._queue: queue.Queue[AudioFrame] = queue.Queue(maxsize=100)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._seq = 0

    def _load(self) -> np.ndarray:
        if os.path.isfile(self._path):
            data = _load_wav(self._path, config.SAMPLE_RATE)
            if len(data) >= config.BLOCK_SIZE:
                print(f"[capture] simulated source: {self._path}")
                return data
        print(f"[capture] WAV '{self._path}' missing or too short, using 440 Hz sine")
        return _sine()

    def _run(self, data: np.ndarray) -> None:
        block = config.BLOCK_SIZE
        period = block / config.SAMPLE_RATE
        pos = 0
        next_t = time.monotonic()
        while not self._stop.is_set():
            # Loop around the end of the file.
            idx = (np.arange(block) + pos) % len(data)
            samples = data[idx].reshape(-1, 1)
            pos = (pos + block) % len(data)

            frame = AudioFrame(
                samples=samples,
                sample_rate=config.SAMPLE_RATE,
                timestamp=time.time(),
                seq=self._seq,
            )
            self._seq += 1
            try:
                self._queue.put_nowait(frame)
            except queue.Full:
                print("[capture] Queue full")

            next_t += period
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stop.wait(delay)
            else:
                next_t = time.monotonic()   # fell behind, do not burst

    def start(self) -> None:
        data = self._load()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(data,), daemon=True)
        self._thread.start()

    def read(self, timeout: float = 1.0) -> AudioFrame | None:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
