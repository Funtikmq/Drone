#!/usr/bin/env python3
"""Entry point on the Pi. Starts the modules from a simple menu.

Every capture test runs together with the motor test, and audio capture only
starts after the connection to the drone is established.
"""
from __future__ import annotations

from audio_capture import CaptureSession


def run_with_capture(session: CaptureSession, comm=None) -> None:
    """Motor test; `session` starts only once the drone is connected."""
    from motors import run_motor_test

    def on_connected() -> bool:
        if comm is not None and not comm.handshake():
            return False          # desktop unreachable: do not start
        session.start()
        return True

    try:
        run_motor_test(on_connected=on_connected)
    finally:
        session.stop()            # no-op if it never started


def main() -> None:
    print("1) Motor test")
    print("2) Motor test + capture, no filter (WAV saved on Pi)")
    print("3) Motor test + capture + filter (WAV saved on Pi)")
    print("4) Motor test + capture + filter + send to desktop (WAV saved on desktop)")
    choice = input("Select: ").strip()

    if choice == "1":
        from motors import run_motor_test
        run_motor_test()

    elif choice == "2":
        run_with_capture(CaptureSession(use_filter=False, save_raw=True))

    elif choice == "3":
        run_with_capture(CaptureSession(use_filter=True, save_raw=True, save_filtered=True))

    elif choice == "4":
        from communication import UdpCommunication
        comm = UdpCommunication()
        session = CaptureSession(use_filter=True, comm=comm, save_raw=False)
        try:
            run_with_capture(session, comm)
        finally:
            comm.close()          # also closed by session.stop(); closing twice is harmless

    else:
        print("Unknown option.")


if __name__ == "__main__":
    main()
