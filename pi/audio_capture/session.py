"""Capture session used together with the motor test.

Raw audio is read in a light "reader" thread so the capture queue never fills
up. If a filter is requested, a separate "filter" thread processes the raw
frames from an unbounded backlog queue (the noise filter can be slower than
real time on the Pi). Filtered frames are optionally sent over `comm`.
Only WAV files are produced; nothing about levels is printed.
"""
from __future__ import annotations

import queue
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

import config
from interfaces import AudioCapture, AudioFrame, Communication

from .wav_io import save_wav

_DONE = object()   # sentinel: reader finished, filter thread may stop


def make_capture() -> AudioCapture:
    """Real microphone, or the simulated WAV source if config says so."""
    if config.USE_SIMULATED_CAPTURE:
        from .sim_capture import SimulatedCapture
        return SimulatedCapture()
    from .mic_capture import MicCapture
    return MicCapture()


class CaptureSession:
    """capture -> [filter -> [send]] and WAV files.

    save_raw / save_filtered choose which WAV files are written locally
    (save_filtered needs use_filter). With comm set, filtered frames are sent.
    """

    def __init__(self, use_filter: bool = False, comm: Communication | None = None,
                 save_raw: bool = True, save_filtered: bool = False,
                 save_dir: str | Path | None = None, capture: AudioCapture | None = None) -> None:
        if (comm is not None or save_filtered) and not use_filter:
            raise ValueError("comm / save_filtered require use_filter=True")
        self._use_filter = use_filter
        self._comm = comm
        self._save_raw = save_raw
        self._save_filtered = save_filtered
        self._save_dir = Path(save_dir) if save_dir else Path(__file__).resolve().parent.parent
        self._capture = capture or make_capture()

        self._stop_event = threading.Event()
        self._backlog: queue.Queue = queue.Queue()      # unbounded on purpose
        self._raw_chunks: list[np.ndarray] = []
        self._filtered_chunks: list[np.ndarray] = []
        self._sample_rate = config.SAMPLE_RATE
        self._reader: threading.Thread | None = None
        self._worker: threading.Thread | None = None
        self._frames = 0
        self._lost = 0
        self._max_backlog = 0
        self._filter_errors = 0
        self._live_throttle = 0.0
        self._filter_throttle = None
        self._close_filter: Callable[[], None] | None = None
        self._label = ""

    # ---------- lifecycle ----------

    def set_throttle(self, percent: float) -> None:
        """Current motor throttle (%); stamped on every frame at capture time."""
        self._live_throttle = float(percent)

    def start(self, throttle: float | None = None) -> None:
        """Start a recording. Can be called again after stop(): one WAV per run.

        throttle: the throttle (%) of this run, used in the WAV file name.
        """
        if self._reader is not None:
            return
        if throttle is not None:
            self._live_throttle = float(throttle)
            self._label = f"t{throttle:g}"
        else:
            self._label = ""
        self._stop_event.clear()
        self._backlog = queue.Queue()
        self._raw_chunks = []
        self._filtered_chunks = []
        self._frames = self._lost = self._max_backlog = self._filter_errors = 0
        noise_filter = None
        if self._use_filter:
            from noise_filter import GainFilter, NoiseRepellentFilter, ThrottleState
            self._filter_throttle = ThrottleState()
            repellent = NoiseRepellentFilter(throttle=self._filter_throttle)
            self._close_filter = repellent.close
            noise_filter = GainFilter(
                repellent,
                gain_db=config.POST_FILTER_GAIN_DB,
            )
        try:
            self._capture.start()
        except Exception:
            if self._close_filter is not None:
                self._close_filter()
                self._close_filter = None
            self._filter_throttle = None
            raise
        if noise_filter is not None:
            self._worker = threading.Thread(target=self._filter_loop, args=(noise_filter,),
                                            name="filter", daemon=True)
            self._worker.start()
        self._reader = threading.Thread(target=self._read_loop, name="reader", daemon=True)
        self._reader.start()
        print("[capture] started")

    def stop(self) -> None:
        """Stop capturing, finish filtering, save WAV files (comm stays open)."""
        if self._reader is None:
            return
        self._capture.stop()
        self._stop_event.set()
        self._reader.join()
        if self._worker is not None:
            left = self._backlog.qsize()
            if left > 1:
                print(f"[capture] finishing filter, {left} frames left ...")
            self._worker.join()
        if self._close_filter is not None:
            self._close_filter()
            self._close_filter = None
        self._filter_throttle = None
        self._reader = self._worker = None
        self._save_files()
        print(f"[capture] stopped: {self._frames} frames, lost {self._lost}"
              + (f", max filter backlog {self._max_backlog} frames, "
                 f"filter errors {self._filter_errors}" if self._use_filter else ""))

    # ---------- threads ----------

    def _read_loop(self) -> None:
        last_seq: int | None = None
        try:
            while True:
                frame = self._capture.read(timeout=0.2)
                if frame is None:
                    if self._stop_event.is_set():     # capture stopped and drained
                        break
                    continue
                if last_seq is not None and frame.seq != last_seq + 1:
                    self._lost += frame.seq - last_seq - 1
                last_seq = frame.seq
                self._frames += 1
                self._sample_rate = frame.sample_rate
                if self._save_raw:
                    self._raw_chunks.append(frame.samples)
                if self._use_filter:
                    self._backlog.put((frame, self._live_throttle))
                    self._max_backlog = max(self._max_backlog, self._backlog.qsize())
        finally:
            if self._use_filter:
                self._backlog.put(_DONE)

    def _filter_loop(self, noise_filter) -> None:
        while True:
            item = self._backlog.get()
            if item is _DONE:
                break
            frame, throttle = item
            self._filter_throttle.percent = throttle
            try:
                result = noise_filter.process(frame)
            except Exception as exc:
                self._filter_errors += 1
                if self._filter_errors == 1:
                    print(f"[filter] error: {exc} (further errors counted silently)")
                continue
            if self._save_filtered:
                self._filtered_chunks.append(result.frame.samples)
            if self._comm is not None:
                self._comm.send(result)

    # ---------- output ----------

    def _save_files(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        for enabled, chunks, suffix in ((self._save_raw, self._raw_chunks, "raw"),
                                        (self._save_filtered, self._filtered_chunks, "filtered")):
            if not enabled:
                continue
            if not chunks:
                print(f"[capture] no {suffix} audio to save")
                continue
            tag = f"_{self._label}" if self._label else ""
            path = self._save_dir / f"audio_{stamp}{tag}_{suffix}.wav"
            audio = save_wav(path, np.concatenate(chunks, axis=0), self._sample_rate)
            print(f"[capture] WAV saved: {path} ({audio.shape[0] / self._sample_rate:.1f} s)")
