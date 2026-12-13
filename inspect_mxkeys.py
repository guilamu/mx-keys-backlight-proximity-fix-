"""Read-only HID++ 2.0 inspector for Logitech Unifying devices (MX Keys)."""
import hid
import time

SW_ID = 0x0A  # arbitrary software ID (1..15)


class HidppUnifying:
    def __init__(self):
        self.short_dev = None
        self.long_dev = None
        for d in hid.enumerate(0x046D, 0xC52B):
            if d["usage_page"] == 0xFF00 and d["usage"] == 0x0001:
                self.short_dev = hid.device()
                self.short_dev.open_path(d["path"])
                self.short_dev.set_nonblocking(True)
            elif d["usage_page"] == 0xFF00 and d["usage"] == 0x0002:
                self.long_dev = hid.device()
                self.long_dev.open_path(d["path"])
                self.long_dev.set_nonblocking(True)
        if not self.long_dev:
            raise RuntimeError("Unifying HID++ long report interface not found")

    def close(self):
        if self.short_dev:
            self.short_dev.close()
        if self.long_dev:
            self.long_dev.close()

    def _drain(self):
        for dev in (self.short_dev, self.long_dev):
            if not dev:
                continue
            while dev.read(64):
                pass

    def request(self, dev_idx: int, feat_idx: int, func_id: int, params: bytes = b"", timeout: float = 0.8):
        """Send a HID++ 2.0 long report (0x11) and wait for matching reply."""
        self._drain()
        sub = ((func_id & 0x0F) << 4) | (SW_ID & 0x0F)
        payload = bytes([0x11, dev_idx, feat_idx, sub]) + params
        payload = payload.ljust(20, b"\x00")[:20]
        self.long_dev.write(payload)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for dev in (self.long_dev, self.short_dev):
                if not dev:
                    continue
                data = dev.read(64)
                if not data:
                    continue
                # Match reply for our dev_idx
                if len(data) >= 4 and data[1] == dev_idx:
                    # HID++ 1.0 error (0x8F)
                    if data[2] == 0x8F:
                        return ("err10", bytes(data))
                    # HID++ 2.0 error (0xFF)
                    if data[2] == 0xFF and len(data) >= 6 and data[3] == feat_idx and data[4] == sub:
                        return ("err20", bytes(data))
                    # Normal HID++ 2.0 reply
                    if data[2] == feat_idx and data[3] == sub:
                        return ("ok", bytes(data[4:]))
            time.sleep(0.005)
        return ("timeout", b"")


def main():
    u = HidppUnifying()
    try:
        for dev_idx in range(1, 7):
            status, data = u.request(dev_idx, 0x00, 0x01, bytes([0x00, 0x00, 0xAA]), timeout=0.3)
            if status != "ok":
                continue
            proto_major, proto_minor = data[0], data[1]
            print(f"\n=== Device slot {dev_idx}: HID++ {proto_major}.{proto_minor} ===")

            # Lookup IFeatureSet (0x0001)
            st, r = u.request(dev_idx, 0x00, 0x00, bytes([0x00, 0x01]))
            if st != "ok" or r[0] == 0:
                print("  No IFeatureSet (0x0001)")
                continue
            fs_idx = r[0]
            st, r = u.request(dev_idx, fs_idx, 0x00)
            if st != "ok":
                print("  Failed to get feature count")
                continue
            count = r[0]
            print(f"  Feature count: {count}")

            features = {}
            for i in range(count + 1):
                st, r = u.request(dev_idx, fs_idx, 0x01, bytes([i]))
                if st != "ok":
                    continue
                fid = (r[0] << 8) | r[1]
                ftype = r[2]
                fver = r[3]
                flags = []
                if ftype & 0x80:
                    flags.append("obsolete")
                if ftype & 0x40:
                    flags.append("hidden")
                if ftype & 0x20:
                    flags.append("internal")
                if ftype & 0x10:
                    flags.append("eng")
                flag_str = f" [{', '.join(flags)}]" if flags else ""
                print(f"    [{i:2d}] 0x{fid:04X} v{fver}{flag_str}")
                features[fid] = (i, fver, ftype)

            # Device Name (0x0005)
            if 0x0005 in features:
                idx = features[0x0005][0]
                st, r = u.request(dev_idx, idx, 0x00)
                if st == "ok":
                    nlen = r[0]
                    name_bytes = bytearray()
                    while len(name_bytes) < nlen:
                        st2, r2 = u.request(dev_idx, idx, 0x01, bytes([len(name_bytes)]))
                        if st2 != "ok":
                            break
                        name_bytes.extend(r2)
                    print(f"  Name: {name_bytes[:nlen].decode('utf-8', errors='replace')}")

            # Firmware info (0x0003)
            if 0x0003 in features:
                idx = features[0x0003][0]
                st, r = u.request(dev_idx, idx, 0x00)
                if st == "ok":
                    ent_cnt = r[0]
                    for e in range(ent_cnt):
                        st2, r2 = u.request(dev_idx, idx, 0x01, bytes([e]))
                        if st2 == "ok":
                            etype = r2[0] & 0x0F
                            prefix = r2[1:4].decode("ascii", errors="replace").strip("\x00")
                            fw_num = f"{r2[4]:02X}.{r2[5]:02X}"
                            build = (r2[6] << 8) | r2[7]
                            print(f"  FW entity {e}: type={etype} {prefix} {fw_num} build {build:04X}")

            # Backlight2 (0x1982)
            if 0x1982 in features:
                idx, ver, _ = features[0x1982]
                print(f"  --- Backlight2 (0x1982 v{ver}) at index {idx} ---")
                for fn in (0, 2, 4, 6):
                    st, r = u.request(dev_idx, idx, fn)
                    print(f"    fn {fn}: {st} {r.hex(' ')}")

            # Backlight3 (0x1983)
            if 0x1983 in features:
                idx, ver, _ = features[0x1983]
                print(f"  --- Backlight3 (0x1983 v{ver}) at index {idx} ---")
                for fn in (0, 2):
                    st, r = u.request(dev_idx, idx, fn)
                    print(f"    fn {fn}: {st} {r.hex(' ')}")

            # EnableHiddenFeatures (0x1E00)
            if 0x1E00 in features:
                idx, ver, _ = features[0x1E00]
                st, r = u.request(dev_idx, idx, 0)
                print(f"  --- EnableHiddenFeatures (0x1E00 v{ver}) at index {idx}: fn0={st} {r.hex(' ')}")

            # 0x1EB0
            if 0x1EB0 in features:
                idx, ver, _ = features[0x1EB0]
                st, r = u.request(dev_idx, idx, 0)
                print(f"  --- Feature 0x1EB0 (v{ver}) at index {idx}: fn0={st} {r.hex(' ')}")
    finally:
        u.close()


if __name__ == "__main__":
    main()
