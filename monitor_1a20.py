"""Read-only live monitor for 0x1A20 fn1 and 0x1982 fn2 (backlight info).

Press Ctrl+C to stop. Automatically re-locks 0x1E00 on exit.
"""
import time
from inspect_mxkeys import HidppUnifying

DEV_IDX = 2
IDX_BACKLIGHT2 = 11  # 0x1982
IDX_HIDDEN = 28      # 0x1E00
IDX_1A20 = 31        # 0x1A20


def main():
    u = HidppUnifying()
    try:
        u.request(DEV_IDX, IDX_HIDDEN, 1, bytes([0x01]))
        print("Monitoring 0x1A20 fn1 & 0x1982 fn2 (Ctrl+C to stop)...")
        print("Test 1: Shine a light on / cover the ambient light sensor (top-right).")
        print("Test 2: Wave your hand over the keys (proximity sensor).")
        print("-" * 72)

        last = None
        while True:
            st1, r1 = u.request(DEV_IDX, IDX_1A20, 1)
            st_b, r_b = u.request(DEV_IDX, IDX_BACKLIGHT2, 2)
            # Interpret first 6 bytes of 0x1A20 fn1 in both BE/LE for clarity
            b = r1[:8] if st1 == "ok" else b""
            b_info = r_b[:4] if st_b == "ok" else b""
            snap = (b[:4], b_info)
            if snap != last:
                be0 = int.from_bytes(b[0:2], "big") if len(b) >= 2 else -1
                be2 = int.from_bytes(b[2:4], "big") if len(b) >= 4 else -1
                le2 = int.from_bytes(b[2:4], "little") if len(b) >= 4 else -1
                ts = time.strftime("%H:%M:%S")
                print(
                    f"[{ts}] 1A20 fn1={b.hex(' ')} (u16be[0]={be0}, u16be[2]={be2}, u16le[2]={le2}) "
                    f"| 1982 fn2={b_info.hex(' ')}"
                )
                last = snap
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        u.request(DEV_IDX, IDX_HIDDEN, 1, bytes([0x00]))
        u.close()
        print("0x1E00 re-locked.")


if __name__ == "__main__":
    main()
