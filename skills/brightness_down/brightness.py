"""Screen brightness in percent (0-100) on Windows (WMI, built-in laptop screens).
AIPC_FAKE_BRIGHTNESS_FILE, when set, keeps the brightness in that file instead, for tests.

Raspberry Pi is not done yet. To add on the Pi:
- official touch display: /sys/class/backlight/<name>/brightness, raw = round(percent * max_brightness / 100);
  0% must write 1, not 0 (0 switches the backlight off; turning the screen off is screen_off's job)
- HDMI monitor: ddcutil getvcp/setvcp 10 (DDC/CI), when the monitor supports it
"""
import math
import os
import subprocess
import sys
from pathlib import Path

STEP = 25


class Unsupported(Exception):
    """This screen's brightness cannot be set (e.g. an external monitor on Windows)."""


def step_up(level: int) -> int:
    """The next step above (60 -> 75, 75 -> 100), at most 100."""
    return min(100, (level // STEP + 1) * STEP)


def step_down(level: int) -> int:
    """The next step below (60 -> 50, 75 -> 50), at least 0."""
    return max(0, (math.ceil(level / STEP) - 1) * STEP)


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_BRIGHTNESS_FILE", "").strip()
    return Path(value) if value else None


# ---- Windows: WMI root/wmi brightness classes, only built-in screens have them ----

def _powershell(script: str) -> str:
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode != 0 or not result.stdout.strip():
        raise Unsupported(result.stderr.strip())
    return result.stdout.strip()


def _windows_get() -> int:
    return int(_powershell(
        "(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction Stop"
        " | Select-Object -First 1).CurrentBrightness"))


def _windows_set(percent: int) -> None:
    _powershell(
        "Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop"
        f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=0; Brightness={percent}}}"
        " -ErrorAction Stop | Out-Null; 'ok'")


def get_brightness() -> int:
    fake = _fake_file()
    if fake is not None:
        return int(fake.read_text().strip()) if fake.is_file() else 50
    if sys.platform == "win32":
        return _windows_get()
    raise Unsupported("brightness on Linux/Pi is not done yet")


def set_brightness(percent: int) -> None:
    fake = _fake_file()
    if fake is not None:
        fake.write_text(str(percent))
    elif sys.platform == "win32":
        _windows_set(percent)
    else:
        raise Unsupported("brightness on Linux/Pi is not done yet")
