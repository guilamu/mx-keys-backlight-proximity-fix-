# MX Keys Backlight Fix (Broken Proximity Sensor)

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)

A lightweight Windows software workaround for the widespread **broken proximity sensor** defect on the **Logitech MX Keys** keyboard — neutralizing phantom wake-ups and restoring typing-only backlighting without opening the keyboard.

---

## Why This Exists

A very common hardware failure on the Logitech MX Keys (reported across countless Reddit, iFixit, and Logitech support threads) is **capacitive proximity sensor drift/failure**: the hand-detection sensor starts triggering non-stop on its own (often called the *"backlight breathing"* or phantom wake-up loop), keeping the LEDs cycling even when nobody is near the desk and **draining the battery in 1–2 days instead of months**.

If the sensor didn't fail — or if Logitech exposed a simple toggle to disable it — this tool wouldn't be needed. Unfortunately:

- Logitech's official software (Logi Options+) and open-source managers (OpenLogi, Solaar) offer no setting to disable *only* the proximity sensor while keeping keypress-activated backlighting.
- On the original MX Keys (`MPK 12.01`, `Backlight2` `0x1982 v1`), no public or hidden HID++ 2.0 feature exposes proximity sensor control, and the `BL1` bootloader enforces cryptographically signed DFU firmware updates.

**This tool works around the faulty sensor purely in software on Windows**, giving you backlight *only when you actually type* (and optionally only at night).

---

## How It Works

- Communicates directly with your MX Keys over the **Logitech Unifying Receiver** (`VID_046D&PID_C52B`) using the **HID++ 2.0 `Backlight2` (`0x1982`)** feature.
- Keeps backlighting **OFF** (`enabled = 0`) at rest so the faulty proximity sensor can no longer turn on the LEDs.
- Listens for key-down events using the native **Windows Raw Input API** (`WM_INPUT` / `RIDEV_INPUTSINK`):
  - **No keyboard hooks**, **no administrator privileges**, and **no keylogging** — key codes are never inspected, logged, or stored.
  - Filtered by default to the Logitech Unifying keyboard device (`VID_046D&PID_C52B`).
- Turns backlighting **ON** the instant you start typing and turns it back **OFF** after a configurable inactivity timeout (default: `10` seconds).
- Automatically forces backlighting **OFF** when you **lock Windows**, **put the PC to sleep**, or **shut down**, so the faulty sensor cannot drain the battery while you are away.
- **Zero idle polling**: sends only a single 20-byte HID++ packet on `OFF → ON` and `ON → OFF` transitions.
- **Optional offline daylight suppression**: calculates local sun elevation offline (NOAA solar equations, no internet required) to keep the backlight completely off during daytime — or use a fixed night schedule or 24/7 mode.

---

## Requirements

- **OS:** Windows 10 / 11
- **Hardware:** Logitech MX Keys connected via a **Logitech Unifying Receiver** (`VID_046D&PID_C52B`)
- **Python:** Python 3.10+ with `hidapi`:
  ```powershell
  pip install hidapi
  ```

---

## Installation (Windows Startup, Silent)

Run the interactive installer by double-clicking `install.bat`, or from PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The installer will ask you:
1. **Inactivity timeout** in seconds (default: `10`).
2. **Optional solar daytime suppression** (`[O/n]`):
   - **Yes:** keeps backlight off between sunrise and sunset (customizable latitude, longitude, and sun elevation threshold).
   - **No:** enables typing-triggered backlight 24/7 (`--always`).

It installs `mxkeys_smart_backlight.py` to `%LOCALAPPDATA%\MXKeysSmartBacklight\`, creates a silent Windows Startup shortcut using `pythonw.exe` (no console window, no admin rights required), and starts the daemon immediately.

### Unattended Installation Examples

```powershell
# With automatic solar daytime cutoff (e.g. Lyon, turn on slightly before sunset)
.\install.ps1 -Unattended -Timeout 10 -UseSolar:$true -Lat 45.75 -Lon 4.85 -SunThreshold 2

# Without daytime cutoff (typing-triggered 24/7)
.\install.ps1 -Unattended -Timeout 10 -UseSolar:$false
```

### Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\MXKeysSmartBacklight\uninstall.ps1"
```

---

## Manual Usage & CLI Options

To test interactively in a terminal with live transition logs:

```powershell
python .\mxkeys_smart_backlight.py --verbose
```

| Option | Default | Description |
|---|---|---|
| `--timeout SECONDS` | `10` | Seconds after the last keypress before turning the backlight OFF. |
| `--always` | off | Disable daytime suppression (enable typing-triggered backlight 24/7). |
| `--lat FLOAT` | `48.8566` | Latitude for offline sunrise/sunset calculation. |
| `--lon FLOAT` | `2.3522` | Longitude for offline sunrise/sunset calculation. |
| `--sun-threshold DEG` | `0.0` | Solar elevation threshold in degrees (`0.0` = sunrise/sunset; higher values like `2.0` enable backlighting ~15–20 min earlier before sunset). |
| `--night-start HH:MM` | none | Fixed night start time (overrides solar mode; requires `--night-end`). |
| `--night-end HH:MM` | none | Fixed night end time (overrides solar mode; requires `--night-start`). |
| `--any-keyboard` | off | React to keypresses from any keyboard instead of filtering to `VID_046D&PID_C52B`. |
| `--restore-on-exit` | off | Turn backlighting back ON when the daemon exits (default leaves it OFF). |
| `-v`, `--verbose` | off | Print timestamped state transitions. |

### Examples

```powershell
# 5-second timeout, 24/7 mode
python .\mxkeys_smart_backlight.py --timeout 5 --always --verbose

# Fixed schedule (only light up between 17:30 and 08:30)
python .\mxkeys_smart_backlight.py --night-start 17:30 --night-end 08:30 --verbose
```

---

## Included Diagnostic Scripts

This repository also includes read-only HID++ 2.0 inspection utilities used while researching the MX Keys firmware:

- `inspect_mxkeys.py` — Enumerates all paired Unifying devices, firmware versions, and full HID++ 2.0 feature tables (public and hidden).
- `monitor_1a20.py` — Read-only live monitor for hidden feature `0x1A20` (confirmed to be the Ambient Light Sensor calibration/readout interface, independent of the capacitive proximity sensor) and `0x1982` backlight status.

---

## Notes & Limitations

- **Bluetooth / Logi Bolt:** Currently targets the Logitech Unifying Receiver (`046D:C52B`).
- **Coexistence:** Tested alongside OpenLogi (`openlogi-agent`) using shared HID access.
- **Multi-device switching (Easy-Switch):** Because the daemon leaves `0x1982` set to `OFF` when idle, the keyboard will stay dark when switched to another device until you manually increase brightness (`F7`) or switch back.

---

## License

Copyright (C) 2026

This program is free software: you can redistribute it and/or modify it under the terms of the **GNU Affero General Public License** as published by the Free Software Foundation, either **version 3** of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but **WITHOUT ANY WARRANTY**; without even the implied warranty of **MERCHANTABILITY** or **FITNESS FOR A PARTICULAR PURPOSE**. See the [GNU Affero General Public License v3.0](https://www.gnu.org/licenses/agpl-3.0.en.html) for more details.
