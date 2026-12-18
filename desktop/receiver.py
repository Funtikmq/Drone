#!/usr/bin/env python3
"""Receives audio frames from the Pi, prints levels, optionally plays them live
and/or saves a WAV.

Packet format must match pi/communication/packet.py.
"""
from __future__ import annotations

import argparse
import socket
import struct
import threading
import wave
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np

HEADER = struct.Struct("<IdIBff")
HELLO = b"DRONE_HELLO"   # connection check from the Pi; must match packet.py
ACK = b"DRONE_ACK"

PREFILL_FRAMES = 4    # frames buffered before playback starts (~85 ms at 48 kHz/1024)
MAX_FRAMES = 20       # above this the oldest audio is dropped to keep latency bounded


def default_save_path() -> str:
    """desktop/received_<timestamp>.wav, next to this script."""
    name = datetime.now().strftime("received_%Y%m%d_%H%M%S.wav")
    return str(Path(__file__).resolve().parent / name)


def decode(packet: bytes):
    seq, ts, sample_rate, channels, raw_db, noise_db = HEADER.unpack_from(packet)
    samples = np.frombuffer(packet[HEADER.size:], dtype="<f4").reshape(-1, channels)
    return seq, ts, sample_rate, channels, raw_db, noise_db, samples


class JitterBuffer:
    """Thread-safe FIFO of audio blocks feeding the sounddevice output callback.

    Plays silence until PREFILL_FRAMES blocks are queued, and again after an
    underrun, so playback restarts with a cushion instead of stuttering.
    """

    def __init__(self, channels: int) -> None:
        self._channels = channels
        self._blocks: deque[np.ndarray] = deque()
        self._lock = threading.Lock()
        self._playing = False
        self.underruns = 0
        self.dropped = 0

    def push(self, samples: np.ndarray) -> None:
        with self._lock:
            self._blocks.append(samples)
            while len(self._blocks) > MAX_FRAMES:
                self._blocks.popleft()
                self.dropped += 1

    def fill(self, outdata: np.ndarray) -> None:
        """Fill outdata (frames, channels); called from the audio thread."""
        needed = len(outdata)
        with self._lock:
            if not self._playing:
                if len(self._blocks) < PREFILL_FRAMES:
                    outdata.fill(0)
                    return
                self._playing = True

            pos = 0
            while pos < needed and self._blocks:
                block = self._blocks[0]
                take = min(len(block), needed - pos)
                outdata[pos:pos + take] = block[:take]
                pos += take
                if take == len(block):
                    self._blocks.popleft()
                else:
                    self._blocks[0] = block[take:]

            if pos < needed:
                outdata[pos:] = 0
                self._playing = False      # underrun: re-buffer before resuming
                self.underruns += 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5005)
    parser.add_argument("--save", help="save received audio to this WAV file "
                        "(default: desktop/received_<timestamp>.wav)")
    parser.add_argument("--no-save", action="store_true",
                        help="do not save a WAV file")
    parser.add_argument("--play", action="store_true",
                        help="play the received audio live on the default output device")
    args = parser.parse_args()
    if args.no_save:
        args.save = None
    elif not args.save:
        args.save = default_save_path()

    sd = None
    if args.play:
        import sounddevice as sd   # optional dependency, only needed for --play

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", args.port))
    print(f"Listening on UDP port {args.port} (Ctrl+C to stop)")

    wav = None
    stream = None
    jitter = None
    last_seq = None
    try:
        while True:
            packet, addr = sock.recvfrom(65535)
            if packet == HELLO:
                sock.sendto(ACK, addr)
                print(f"Pi connected ({addr[0]})")
                continue
            seq, ts, sr, ch, raw_db, noise_db, samples = decode(packet)

            if last_seq is not None and seq <= last_seq:
                last_seq = None          # new Pi session (seq restarted)
            if last_seq is not None and seq != last_seq + 1:
                print(f"lost {seq - last_seq - 1} frame(s)")
            last_seq = seq

            if args.play:
                if stream is None:
                    jitter = JitterBuffer(ch)
                    stream = sd.OutputStream(
                        samplerate=sr, channels=ch, dtype="float32",
                        callback=lambda outdata, frames, t, status: jitter.fill(outdata),
                    )
                    stream.start()
                    print(f"Playing live ({sr} Hz, {ch} ch)")
                jitter.push(np.clip(samples, -1, 1))

            if args.save and wav is None:
                wav = wave.open(args.save, "wb")
                wav.setnchannels(ch)
                wav.setsampwidth(2)
                wav.setframerate(sr)
            if wav is not None:
                wav.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())

            if seq % 200 == 0:
                extra = ""
                if jitter is not None:
                    extra = f" | underruns {jitter.underruns} dropped {jitter.dropped}"
                print(f"#{seq} received{extra}")
    except KeyboardInterrupt:
        pass
    finally:
        if stream is not None:
            stream.stop()
            stream.close()
        if wav is not None:
            wav.close()
            print(f"Saved {args.save}")
        sock.close()


if __name__ == "__main__":
    main()
