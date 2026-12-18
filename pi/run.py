#!/usr/bin/env python3
"""Entry point on the Pi. Starts the modules from a simple menu.

Every capture test runs together with the motor test. Audio capture starts
only when the motors start (after the drone connection is established and,
for option 4, the desktop has answered) and stops when the motors stop.
Each motor run produces its own WAV.
"""
from __future__ import annotations

from audio_capture import CaptureSession


def run_with_capture(session: CaptureSession, comm=None) -> None:
    from motors import run_motor_test

    def on_connected() -> bool:
        # Fail early, before any motor spins, if the desktop is unreachable.
        return comm is None or comm.handshake()

    try:
        run_motor_test(on_connected=on_connected,
                       on_motors_start=session.start,       # called with the throttle (%)
                       on_throttle=session.set_throttle,    # live (ramped) throttle
                       on_motors_stop=session.stop)
    finally:
        session.stop()            # no-op if not recording (e.g. Ctrl+C mid-run)
        if comm is not None:
            comm.close()


def main() -> None:
    print("1) Motor test")
    print("2) Motor test + capture, no filter (WAV saved on Pi)")
    print("3) Motor test + capture + harmonic notches + Noise Repellent "
          "(WAV saved on Pi)")
    print("4) Motor test + capture + harmonic notches + Noise Repellent "
          "+ send to desktop "
          "(WAV saved on desktop)")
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
        run_with_capture(CaptureSession(use_filter=True, comm=comm, save_raw=False), comm)

    else:
        print("Unknown option.")


if __name__ == "__main__":
    main()
