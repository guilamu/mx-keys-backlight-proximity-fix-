"""MX Keys Smart Backlight Daemon (Windows).

Neutralizes a buggy/hyperactive MX Keys proximity sensor without opening the keyboard:
- Keeps HID++ 2.0 Backlight2 (0x1982) OFF by default so the proximity sensor never lights the LEDs.
- Listens to Windows Raw Input keyboard events (no hooks, no admin rights, no keylogging).
- Turns backlight ON the instant you type a key on the MX Keys.
- Turns backlight back OFF after a configurable inactivity timeout, on Windows lock, sleep, or exit.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import math
import queue
import signal
import sys
import threading
import time

import hid

# --- Logitech Unifying / HID++ constants ---
LOGITECH_VID = 0x046D
UNIFYING_PID = 0xC52B
HIDPP_LONG = 0x11
FEAT_ROOT = 0x0000
FEAT_DEVICE_NAME = 0x0005
FEAT_BACKLIGHT2 = 0x1982
SW_ID = 0x0B  # software ID 1..15

# --- Win32 constants ---
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_ENDSESSION = 0x0016
WM_INPUT = 0x00FF
WM_TIMER = 0x0113
WM_POWERBROADCAST = 0x0218
WM_WTSSESSION_CHANGE = 0x02B1

PBT_APMSUSPEND = 0x0004
PBT_APMRESUMEAUTOMATIC = 0x0012
WTS_SESSION_LOCK = 0x7
NOTIFY_FOR_THIS_SESSION = 0

RIDEV_INPUTSINK = 0x00000100
RID_INPUT = 0x10000003
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 0x0001
RIDI_DEVICENAME = 0x20000007

ERROR_ALREADY_EXISTS = 183
TIMER_ID_CHECK = 1

# --- Win32 types (64-bit safe) ---
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HCURSOR),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", wintypes.USHORT),
        ("Flags", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("VKey", wintypes.USHORT),
        ("Message", wintypes.UINT),
        ("ExtraInformation", wintypes.ULONG),
    ]


class RAWINPUT_KB(ctypes.Structure):
    _fields_ = [
        ("header", RAWINPUTHEADER),
        ("keyboard", RAWKEYBOARD),
    ]


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
wtsapi32 = ctypes.windll.wtsapi32

# Explicit prototypes for 64-bit safety
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetLastError.argtypes = []
kernel32.GetLastError.restype = wintypes.DWORD

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL
user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT), wintypes.UINT,
]
user32.GetRawInputData.restype = wintypes.UINT
user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT),
]
user32.GetRawInputDeviceInfoW.restype = wintypes.UINT

wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL
wtsapi32.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
wtsapi32.WTSUnRegisterSessionNotification.restype = wintypes.BOOL


class MXKeysBacklightController:
    """Thread-safe HID++ 2.0 controller for MX Keys Backlight2 (0x1982)."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.short_dev: hid.device | None = None
        self.long_dev: hid.device | None = None
        self.dev_idx: int | None = None
        self.backlight_idx: int | None = None
        self.options_byte: int = 0x05
        self.device_name: str = ""
        self._lock = threading.Lock()

    def _log(self, msg: str):
        if self.verbose:
            print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def close(self):
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self):
        for attr in ("short_dev", "long_dev"):
            dev = getattr(self, attr)
            if dev is not None:
                try:
                    dev.close()
                except Exception:
                    pass
                setattr(self, attr, None)

    def _drain_unlocked(self):
        for dev in (self.short_dev, self.long_dev):
            if not dev:
                continue
            try:
                while dev.read(64):
                    pass
            except Exception:
                pass

    def _request_unlocked(
        self, dev_idx: int, feat_idx: int, func_id: int, params: bytes = b"", timeout: float = 0.5
    ) -> tuple[str, bytes]:
        if not self.long_dev:
            return ("closed", b"")
        self._drain_unlocked()
        sub = ((func_id & 0x0F) << 4) | (SW_ID & 0x0F)
        payload = (bytes([HIDPP_LONG, dev_idx, feat_idx, sub]) + params).ljust(20, b"\x00")[:20]
        try:
            self.long_dev.write(payload)
        except Exception:
            return ("ioerr", b"")

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for dev in (self.long_dev, self.short_dev):
                if not dev:
                    continue
                try:
                    data = dev.read(64)
                except Exception:
                    return ("ioerr", b"")
                if not data or len(data) < 4 or data[1] != dev_idx:
                    continue
                if data[2] == 0x8F:
                    return ("err10", bytes(data))
                if data[2] == 0xFF and len(data) >= 6 and data[3] == feat_idx and data[4] == sub:
                    return ("err20", bytes(data))
                if data[2] == feat_idx and data[3] == sub:
                    return ("ok", bytes(data[4:]))
            time.sleep(0.004)
        return ("timeout", b"")

    def connect(self) -> bool:
        with self._lock:
            return self._connect_unlocked()

    def _connect_unlocked(self) -> bool:
        self._close_unlocked()
        short_path = None
        long_path = None
        for d in hid.enumerate(LOGITECH_VID, UNIFYING_PID):
            if d["usage_page"] == 0xFF00 and d["usage"] == 0x0001:
                short_path = d["path"]
            elif d["usage_page"] == 0xFF00 and d["usage"] == 0x0002:
                long_path = d["path"]
        if not long_path:
            self._log("Unifying receiver HID++ interface not found.")
            return False

        try:
            self.long_dev = hid.device()
            self.long_dev.open_path(long_path)
            self.long_dev.set_nonblocking(True)
            if short_path:
                self.short_dev = hid.device()
                self.short_dev.open_path(short_path)
                self.short_dev.set_nonblocking(True)
        except Exception as exc:
            self._log(f"Failed to open Unifying HID interface: {exc}")
            self._close_unlocked()
            return False

        # Scan paired slots 1..6 for a device exposing Backlight2 (0x1982)
        for slot in range(1, 7):
            st, r = self._request_unlocked(slot, 0x00, 0x00, FEAT_BACKLIGHT2.to_bytes(2, "big"), timeout=0.25)
            if st == "ok" and len(r) >= 1 and r[0] != 0:
                bl_idx = r[0]
                name = self._read_name_unlocked(slot) or f"Slot {slot}"
                st_cfg, cfg = self._request_unlocked(slot, bl_idx, 0x00, timeout=0.3)
                if st_cfg == "ok" and len(cfg) >= 2:
                    self.dev_idx = slot
                    self.backlight_idx = bl_idx
                    self.options_byte = cfg[1]
                    self.device_name = name
                    self._log(
                        f"Connected to '{name}' (slot {slot}, 0x1982 idx={bl_idx}, options=0x{self.options_byte:02X})"
                    )
                    return True
        self._log("No device with Backlight2 (0x1982) responded on Unifying slots 1..6.")
        return False

    def _read_name_unlocked(self, slot: int) -> str:
        st, r = self._request_unlocked(slot, 0x00, 0x00, FEAT_DEVICE_NAME.to_bytes(2, "big"), timeout=0.2)
        if st != "ok" or not r or r[0] == 0:
            return ""
        name_idx = r[0]
        st, r = self._request_unlocked(slot, name_idx, 0x00, timeout=0.2)
        if st != "ok" or not r:
            return ""
        nlen = r[0]
        buf = bytearray()
        while len(buf) < nlen:
            st2, r2 = self._request_unlocked(slot, name_idx, 0x01, bytes([len(buf)]), timeout=0.2)
            if st2 != "ok" or not r2:
                break
            buf.extend(r2)
        return buf[:nlen].decode("utf-8", errors="replace")

    def set_backlight(self, enabled: bool) -> bool:
        """Set 0x1982 backlight enabled state, reconnecting once on error."""
        with self._lock:
            for attempt in range(2):
                if self.dev_idx is None or self.backlight_idx is None or self.long_dev is None:
                    if not self._connect_unlocked():
                        return False
                val = 0x01 if enabled else 0x00
                st, _ = self._request_unlocked(
                    self.dev_idx, self.backlight_idx, 0x01, bytes([val, self.options_byte]), timeout=0.4
                )
                if st == "ok":
                    self._log(f"Backlight -> {'ON' if enabled else 'OFF'}")
                    return True
                self._log(f"set_backlight({'ON' if enabled else 'OFF'}) failed ({st}), attempt {attempt + 1}")
                if st in ("ioerr", "closed", "timeout"):
                    self._close_unlocked()
                    self.dev_idx = None
                    self.backlight_idx = None
            return False


def sun_elevation_deg(dt_utc: datetime, lat_deg: float, lon_deg: float) -> float:
    """Compute solar elevation angle in degrees (NOAA equations, offline)."""
    y, m = dt_utc.year, dt_utc.month
    d = dt_utc.day + (dt_utc.hour + (dt_utc.minute + dt_utc.second / 60.0) / 60.0) / 24.0
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    jd = int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + b - 1524.5
    jc = (jd - 2451545.0) / 36525.0

    l0 = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360.0
    m_anom = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    ecc = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    m_rad = math.radians(m_anom)
    c_eq = (
        math.sin(m_rad) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
        + math.sin(2.0 * m_rad) * (0.019993 - 0.000101 * jc)
        + math.sin(3.0 * m_rad) * 0.000289
    )
    true_long = l0 + c_eq
    omega = 125.04 - 1934.136 * jc
    app_long = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
    obliq0 = 23.0 + (26.0 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60.0) / 60.0
    obliq = obliq0 + 0.00256 * math.cos(math.radians(omega))

    decl = math.asin(math.sin(math.radians(obliq)) * math.sin(math.radians(app_long)))
    y_eq = math.tan(math.radians(obliq / 2.0)) ** 2
    l0_rad = math.radians(l0)
    eq_time = 4.0 * math.degrees(
        y_eq * math.sin(2.0 * l0_rad)
        - 2.0 * ecc * math.sin(m_rad)
        + 4.0 * ecc * y_eq * math.sin(m_rad) * math.cos(2.0 * l0_rad)
        - 0.5 * y_eq * y_eq * math.sin(4.0 * l0_rad)
        - 1.25 * ecc * ecc * math.sin(2.0 * m_rad)
    )
    utc_mins = dt_utc.hour * 60.0 + dt_utc.minute + dt_utc.second / 60.0
    tst = (utc_mins + eq_time + 4.0 * lon_deg) % 1440.0
    ha = tst / 4.0 - 180.0
    lat_rad = math.radians(lat_deg)
    cos_zen = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(decl) * math.cos(math.radians(ha))
    cos_zen = max(-1.0, min(1.0, cos_zen))
    return 90.0 - math.degrees(math.acos(cos_zen))


def parse_hhmm(value: str) -> int:
    """Parse HH:MM into minutes since midnight."""
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"Invalid time '{value}', expected HH:MM")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise argparse.ArgumentTypeError(f"Invalid time '{value}', expected 00:00..23:59")
    return h * 60 + m


class DaylightPolicy:
    """Determines whether backlight should be suppressed because it is daytime."""

    def __init__(
        self,
        always: bool = False,
        lat: float = 48.8566,
        lon: float = 2.3522,
        sun_threshold_deg: float = 0.0,
        night_start_min: int | None = None,
        night_end_min: int | None = None,
    ):
        self.always = always
        self.lat = lat
        self.lon = lon
        self.sun_threshold_deg = sun_threshold_deg
        self.night_start_min = night_start_min
        self.night_end_min = night_end_min
        self._cached_daytime: bool = False
        self._cached_elev: float | None = None
        self._last_eval: float = -999.0

    def is_daytime(self, force: bool = False) -> bool:
        if self.always:
            return False
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_eval) < 30.0:
            return self._cached_daytime
        self._last_eval = now_mono

        if self.night_start_min is not None and self.night_end_min is not None:
            now_loc = datetime.now()
            cur = now_loc.hour * 60 + now_loc.minute
            if self.night_start_min > self.night_end_min:
                is_night = cur >= self.night_start_min or cur < self.night_end_min
            else:
                is_night = self.night_start_min <= cur < self.night_end_min
            self._cached_daytime = not is_night
            return self._cached_daytime

        elev = sun_elevation_deg(datetime.now(timezone.utc), self.lat, self.lon)
        self._cached_elev = elev
        self._cached_daytime = elev > self.sun_threshold_deg
        return self._cached_daytime

    def describe(self) -> str:
        if self.always:
            return "24/7 (daylight check disabled)"
        day = self.is_daytime(force=True)
        state = "DAY (backlight OFF)" if day else "NIGHT (typing-triggered)"
        if self.night_start_min is not None and self.night_end_min is not None:
            s = f"{self.night_start_min // 60:02d}:{self.night_start_min % 60:02d}"
            e = f"{self.night_end_min // 60:02d}:{self.night_end_min % 60:02d}"
            return f"schedule night={s}-{e} -> {state}"
        elev = self._cached_elev if self._cached_elev is not None else 0.0
        return f"solar ({self.lat:.2f}N, {self.lon:.2f}E, sun={elev:+.1f} deg, thr={self.sun_threshold_deg:+.1f} deg) -> {state}"


class SmartBacklightDaemon:
    def __init__(
        self,
        timeout_sec: float = 10.0,
        any_keyboard: bool = False,
        restore_on_exit: bool = False,
        verbose: bool = False,
        daylight: DaylightPolicy | None = None,
    ):
        self.timeout_sec = max(1.0, float(timeout_sec))
        self.any_keyboard = any_keyboard
        self.restore_on_exit = restore_on_exit
        self.verbose = verbose
        self.daylight = daylight or DaylightPolicy()
        self._last_day_state: bool | None = None

        self.ctrl = MXKeysBacklightController(verbose=verbose)
        self.is_on = False
        self.last_key_ts = 0.0
        self.hwnd: wintypes.HWND | None = None
        self._dev_match_cache: dict[int, bool] = {}

        # Background worker so HID++ I/O never stalls the Win32 message loop
        self._cmd_queue: queue.Queue[str | None] = queue.Queue()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._stop_event = threading.Event()
        self._wndproc_ref = WNDPROC(self._wndproc)

    def _log(self, msg: str):
        if self.verbose:
            print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def _worker_loop(self):
        while not self._stop_event.is_set():
            try:
                cmd = self._cmd_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if cmd is None:
                break
            # Coalesce bursts: only apply the latest desired state
            while True:
                try:
                    nxt = self._cmd_queue.get_nowait()
                    if nxt is None:
                        cmd = None
                        break
                    cmd = nxt
                except queue.Empty:
                    break
            if cmd is None:
                break
            if cmd == "on":
                if self.ctrl.set_backlight(True):
                    self.is_on = True
            elif cmd == "off":
                if self.ctrl.set_backlight(False):
                    self.is_on = False
                else:
                    self.is_on = False
            elif cmd == "resume":
                time.sleep(1.0)
                self.ctrl.connect()
                self.ctrl.set_backlight(False)
                self.is_on = False

    def _enqueue(self, cmd: str):
        self._cmd_queue.put(cmd)

    def _is_target_keyboard(self, hdevice: int) -> bool:
        if self.any_keyboard or not hdevice:
            return True
        cached = self._dev_match_cache.get(hdevice)
        if cached is not None:
            return cached

        size = wintypes.UINT(0)
        res = user32.GetRawInputDeviceInfoW(hdevice, RIDI_DEVICENAME, None, ctypes.byref(size))
        if res == 0xFFFFFFFF or size.value == 0:
            self._dev_match_cache[hdevice] = True
            return True
        buf = ctypes.create_unicode_buffer(size.value)
        res = user32.GetRawInputDeviceInfoW(hdevice, RIDI_DEVICENAME, buf, ctypes.byref(size))
        if res == 0xFFFFFFFF:
            self._dev_match_cache[hdevice] = True
            return True

        dev_name = buf.value.upper()
        matched = ("VID_046D" in dev_name) and ("PID_C52B" in dev_name)
        self._dev_match_cache[hdevice] = matched
        self._log(f"RawInput keyboard discovered: match={matched} ({dev_name})")
        return matched

    def _handle_raw_input(self, lparam: int):
        raw = RAWINPUT_KB()
        size = wintypes.UINT(ctypes.sizeof(raw))
        ret = user32.GetRawInputData(
            wintypes.HANDLE(lparam),
            RID_INPUT,
            ctypes.byref(raw),
            ctypes.byref(size),
            ctypes.sizeof(RAWINPUTHEADER),
        )
        if ret == 0xFFFFFFFF or raw.header.dwType != RIM_TYPEKEYBOARD:
            return
        # Only trigger on key-down (ignore key-up / break)
        if raw.keyboard.Flags & RI_KEY_BREAK:
            return
        hdev = int(raw.header.hDevice or 0)
        if not self._is_target_keyboard(hdev):
            return

        if self.daylight.is_daytime():
            return

        self.last_key_ts = time.monotonic()
        if not self.is_on:
            self.is_on = True  # optimistic to avoid queueing duplicate ONs during burst
            self._enqueue("on")

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._handle_raw_input(lparam)
            return 0
        if msg == WM_TIMER and wparam == TIMER_ID_CHECK:
            is_day = self.daylight.is_daytime()
            if self._last_day_state is not None and is_day != self._last_day_state:
                self._log(f"Daylight state changed -> {self.daylight.describe()}")
            self._last_day_state = is_day
            if self.is_on and (is_day or (time.monotonic() - self.last_key_ts) >= self.timeout_sec):
                self.is_on = False
                self._enqueue("off")
            return 0
        if msg == WM_WTSSESSION_CHANGE and wparam == WTS_SESSION_LOCK:
            self._log("Session locked -> forcing backlight OFF")
            self.is_on = False
            self._enqueue("off")
            return 0
        if msg == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                self._log("System suspending -> forcing backlight OFF")
                self.is_on = False
                self.ctrl.set_backlight(False)
            elif wparam == PBT_APMRESUMEAUTOMATIC:
                self._log("System resumed -> reconnecting & ensuring backlight OFF")
                self._dev_match_cache.clear()
                self._enqueue("resume")
            return 1
        if msg == WM_ENDSESSION:
            self.ctrl.set_backlight(False)
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.KillTimer(hwnd, TIMER_ID_CHECK)
            wtsapi32.WTSUnRegisterSessionNotification(hwnd)
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self, self_test: bool = False) -> int:
        # Single-instance guard
        mutex = kernel32.CreateMutexW(None, False, "Local\\MXKeysSmartBacklight_v1")
        if not mutex or kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            print("MX Keys Smart Backlight is already running.", file=sys.stderr)
            if mutex:
                kernel32.CloseHandle(mutex)
            return 1

        try:
            self.ctrl.connect()
            # Neutralize proximity sensor immediately on startup
            self.ctrl.set_backlight(False)
            self.is_on = False

            hinst = kernel32.GetModuleHandleW(None)
            cls_name = "MXKeysSmartBacklightHiddenWnd"
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            if not user32.RegisterClassExW(ctypes.byref(wc)):
                raise RuntimeError("RegisterClassExW failed")

            # Hidden top-level window (receives WM_INPUT, WM_POWERBROADCAST & WM_WTSSESSION_CHANGE)
            self.hwnd = user32.CreateWindowExW(
                0, cls_name, "MX Keys Smart Backlight", 0,
                0, 0, 0, 0, None, None, hinst, None,
            )
            if not self.hwnd:
                raise RuntimeError("CreateWindowExW failed")

            rid = RAWINPUTDEVICE(0x01, 0x06, RIDEV_INPUTSINK, self.hwnd)
            if not user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)):
                raise RuntimeError("RegisterRawInputDevices failed")

            wtsapi32.WTSRegisterSessionNotification(self.hwnd, NOTIFY_FOR_THIS_SESSION)
            user32.SetTimer(self.hwnd, TIMER_ID_CHECK, 500, None)

            self._worker.start()

            if self_test:
                self._log("Self-test: window + RawInput + HID++ OK; testing ON -> OFF...")
                assert self.ctrl.set_backlight(True), "Failed to set backlight ON"
                time.sleep(0.25)
                assert self.ctrl.set_backlight(False), "Failed to set backlight OFF"
                user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            else:
                mode = "any keyboard" if self.any_keyboard else "Logitech Unifying (VID_046D&PID_C52B)"
                self._last_day_state = self.daylight.is_daytime(force=True)
                print(
                    f"MX Keys Smart Backlight active ({self.ctrl.device_name or 'waiting for keyboard'}) | "
                    f"timeout={self.timeout_sec:g}s | {self.daylight.describe()} | filter={mode} | Ctrl+C to stop",
                    flush=True,
                )

            # Allow Ctrl+C to cleanly close the Win32 message loop
            def _on_sigint(_sig, _frame):
                if self.hwnd:
                    user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

            signal.signal(signal.SIGINT, _on_sigint)
            signal.signal(signal.SIGTERM, _on_sigint)

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            return 0
        finally:
            self._stop_event.set()
            self._cmd_queue.put(None)
            if self._worker.is_alive():
                self._worker.join(timeout=2.0)
            # Ensure final state
            self.ctrl.set_backlight(self.restore_on_exit)
            self.ctrl.close()
            kernel32.CloseHandle(mutex)


def main():
    parser = argparse.ArgumentParser(description="Typing-triggered backlight daemon for Logitech MX Keys.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Seconds after last keypress before turning backlight OFF (default: 10).",
    )
    parser.add_argument(
        "--any-keyboard",
        action="store_true",
        help="Trigger on any keyboard instead of only Logitech Unifying (VID_046D&PID_C52B).",
    )
    parser.add_argument(
        "--restore-on-exit",
        action="store_true",
        help="Turn backlight back ON when exiting (default: leave OFF so buggy sensor stays disabled).",
    )
    parser.add_argument(
        "--always",
        action="store_true",
        help="Disable daytime suppression (allow typing-triggered backlight 24/7).",
    )
    parser.add_argument(
        "--lat",
        type=float,
        default=48.8566,
        help="Latitude for automatic sunrise/sunset (default: 48.8566 Paris).",
    )
    parser.add_argument(
        "--lon",
        type=float,
        default=2.3522,
        help="Longitude for automatic sunrise/sunset (default: 2.3522 Paris).",
    )
    parser.add_argument(
        "--sun-threshold",
        type=float,
        default=0.0,
        help="Sun elevation threshold in degrees (default: 0.0 = sunrise/sunset; higher = turns on earlier before sunset).",
    )
    parser.add_argument(
        "--night-start",
        type=parse_hhmm,
        default=None,
        help="Optional fixed night start time HH:MM (overrides solar mode; requires --night-end).",
    )
    parser.add_argument(
        "--night-end",
        type=parse_hhmm,
        default=None,
        help="Optional fixed night end time HH:MM (overrides solar mode; requires --night-start).",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print state transitions.")
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if (args.night_start is None) != (args.night_end is None):
        parser.error("--night-start and --night-end must be specified together.")

    daylight = DaylightPolicy(
        always=args.always,
        lat=args.lat,
        lon=args.lon,
        sun_threshold_deg=args.sun_threshold,
        night_start_min=args.night_start,
        night_end_min=args.night_end,
    )

    daemon = SmartBacklightDaemon(
        timeout_sec=args.timeout,
        any_keyboard=args.any_keyboard,
        restore_on_exit=args.restore_on_exit,
        verbose=args.verbose,
        daylight=daylight,
    )
    sys.exit(daemon.run(self_test=args.self_test))


if __name__ == "__main__":
    main()
