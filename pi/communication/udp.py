"""Sends filtered frames to the PC over UDP."""
from __future__ import annotations

import socket

import config
from interfaces import Communication, FilteredFrame

from .packet import ACK, HELLO, encode


class UdpCommunication(Communication):
    def __init__(self, host: str = config.DESKTOP_HOST, port: int = config.DESKTOP_PORT) -> None:
        self._addr = (host, port)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def handshake(self, timeout: float = 3.0, retries: int = 5) -> bool:
        """Check that the desktop receiver is up: send HELLO, wait for ACK."""
        print(f"[comm] checking desktop {self._addr[0]}:{self._addr[1]} ...")
        self._sock.settimeout(timeout)
        try:
            for attempt in range(1, retries + 1):
                try:
                    self._sock.sendto(HELLO, self._addr)
                    while True:
                        data, _ = self._sock.recvfrom(64)
                        if data == ACK:
                            print("[comm] desktop connected")
                            return True
                except socket.timeout:
                    print(f"[comm] no answer ({attempt}/{retries})")
                except OSError as exc:
                    print(f"[comm] handshake error: {exc}")
                    return False
            print("[comm] desktop did not answer: is desktop/receiver.py running "
                  "and DESKTOP_HOST correct?")
            return False
        finally:
            self._sock.settimeout(None)

    def send(self, result: FilteredFrame) -> None:
        try:
            self._sock.sendto(encode(result), self._addr)
        except OSError as exc:
            print(f"[comm] send failed: {exc}")

    def close(self) -> None:
        self._sock.close()
