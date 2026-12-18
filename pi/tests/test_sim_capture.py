"""Hardware-free tests. Run from pi/:  python3 -m unittest discover -s tests -t .

Covers SimulatedCapture and the Pi -> desktop packet round trip.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
import wave

import numpy as np

import config
from audio_capture import SimulatedCapture
from communication.packet import encode
from interfaces import AudioFrame, FilteredFrame

DESKTOP_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "desktop")


def _write_wav(path: str, data: np.ndarray, rate: int) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((data * 32767).astype("<i2").tobytes())


class SaveWavTest(unittest.TestCase):
    def test_roundtrip(self) -> None:
        from audio_capture.wav_io import save_wav
        data = np.linspace(-1, 1, 480, dtype=np.float32)[:, None]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.wav")
            save_wav(path, data, 48000)
            with wave.open(path, "rb") as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()),
                                 (1, 2, 48000))
                self.assertEqual(w.getnframes(), 480)

    def test_receiver_default_path_is_in_desktop_dir(self) -> None:
        sys.path.insert(0, DESKTOP_DIR)
        try:
            from receiver import default_save_path
        finally:
            sys.path.remove(DESKTOP_DIR)
        p = default_save_path()
        self.assertEqual(os.path.realpath(os.path.dirname(p)), os.path.realpath(DESKTOP_DIR))
        self.assertTrue(p.endswith(".wav"))


class SimulatedCaptureTest(unittest.TestCase):
    def test_frames_shape_seq_and_realtime_pace(self) -> None:
        cap = SimulatedCapture(path="does_not_exist.wav")   # sine fallback
        cap.start()
        try:
            t0 = time.monotonic()
            frames = [cap.read(timeout=1.0) for _ in range(10)]
            elapsed = time.monotonic() - t0
        finally:
            cap.stop()

        self.assertTrue(all(f is not None for f in frames))
        for i, f in enumerate(frames):
            self.assertEqual(f.seq, i)
            self.assertEqual(f.samples.shape, (config.BLOCK_SIZE, 1))
            self.assertEqual(f.samples.dtype, np.float32)
            self.assertEqual(f.sample_rate, config.SAMPLE_RATE)
        # 10 frames at ~21.3 ms: the first is immediate, so ~9 periods.
        expected = 9 * config.BLOCK_SIZE / config.SAMPLE_RATE
        self.assertGreater(elapsed, expected * 0.7)
        self.assertLess(elapsed, expected * 2.0)

    def test_wav_loops_and_is_resampled(self) -> None:
        # 0.1 s ramp at 16 kHz: shorter than the 10 frames we read, so it must loop.
        ramp = np.linspace(-0.5, 0.5, 1600, dtype=np.float32)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ramp.wav")
            _write_wav(path, ramp, 16000)
            cap = SimulatedCapture(path=path)
            cap.start()
            try:
                samples = np.concatenate(
                    [cap.read(timeout=1.0).samples[:, 0] for _ in range(10)])
            finally:
                cap.stop()

        self.assertEqual(len(samples), 10 * config.BLOCK_SIZE)
        self.assertLessEqual(float(np.abs(samples).max()), 0.51)
        self.assertGreater(float(np.abs(samples).max()), 0.4)
        # ramp restarts from about -0.5 after each pass
        self.assertGreater(int(np.sum(np.diff(samples) < -0.5)), 0)

    def test_stop_ends_producer_thread(self) -> None:
        cap = SimulatedCapture(path="does_not_exist.wav")
        cap.start()
        cap.stop()
        self.assertIsNone(cap._thread)


class PacketRoundTripTest(unittest.TestCase):
    def test_encode_then_receiver_decode(self) -> None:
        sys.path.insert(0, DESKTOP_DIR)
        try:
            from receiver import decode
        finally:
            sys.path.remove(DESKTOP_DIR)

        samples = np.random.default_rng(0).uniform(-1, 1, (1024, 1)).astype(np.float32)
        frame = AudioFrame(samples=samples, sample_rate=48000, timestamp=123.5, seq=77)
        packet = encode(FilteredFrame(frame=frame, raw_level_db=-20.5, noise_level_db=-40.25))

        seq, ts, sr, ch, raw_db, noise_db, out = decode(packet)
        self.assertEqual((seq, ts, sr, ch), (77, 123.5, 48000, 1))
        self.assertAlmostEqual(raw_db, -20.5, places=4)
        self.assertAlmostEqual(noise_db, -40.25, places=4)
        np.testing.assert_array_equal(out, samples)
        self.assertLess(len(packet), 65507)   # fits one UDP datagram


class JitterBufferTest(unittest.TestCase):
    def setUp(self) -> None:
        sys.path.insert(0, DESKTOP_DIR)
        try:
            from receiver import JitterBuffer, MAX_FRAMES, PREFILL_FRAMES
        finally:
            sys.path.remove(DESKTOP_DIR)
        self.JitterBuffer, self.MAX, self.PREFILL = JitterBuffer, MAX_FRAMES, PREFILL_FRAMES

    def test_silence_until_prefilled_then_audio_then_underrun(self) -> None:
        jb = self.JitterBuffer(1)
        block = np.ones((1024, 1), dtype=np.float32)
        out = np.empty((1024, 1), dtype=np.float32)

        jb.push(block)
        jb.fill(out)
        self.assertEqual(float(np.abs(out).max()), 0.0)      # not prefilled yet

        for _ in range(self.PREFILL - 1):
            jb.push(block)
        jb.fill(out)
        self.assertEqual(float(out.min()), 1.0)              # playing

        for _ in range(self.PREFILL + 1):                    # drain -> underrun
            jb.fill(out)
        self.assertEqual(jb.underruns, 1)
        self.assertEqual(float(np.abs(out).max()), 0.0)

    def test_overflow_drops_oldest(self) -> None:
        jb = self.JitterBuffer(1)
        for _ in range(self.MAX + 5):
            jb.push(np.zeros((1024, 1), dtype=np.float32))
        self.assertEqual(jb.dropped, 5)


if __name__ == "__main__":
    unittest.main()
