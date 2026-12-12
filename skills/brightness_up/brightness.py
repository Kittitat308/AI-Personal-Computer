"""Screen brightness in percent (0-100) on Raspberry Pi OS.

The official touch display has a backlight in /sys/class/backlight; an HDMI monitor is
set over DDC/CI with ddcutil, when the monitor supports it.
AIPC_FAKE_BRIGHTNESS_FILE, when set, keeps the brightness in that file instead, for tests.
"""
import math
import os
import shutil
import subprocess
from pathlib import Path

STEP = 25
BACKLIGHT_ROOT = Path("/sys/class/backlight")


class Unsupported(Exception):
    """This screen's brightness cannot be set (no backlight, and no DDC/CI monitor)."""


def step_up(level: int) -> int:
    """The next step above (60 -> 75, 75 -> 100), at most 100."""
    return min(100, (level // STEP + 1) * STEP)


def step_down(level: int) -> int:
    """The next step below (60 -> 50, 75 -> 50), at least 0."""
    return max(0, (math.ceil(level / STEP) - 1) * STEP)


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_BRIGHTNESS_FILE", "").strip()
    return Path(value) if value else None


# ---- the official display: its backlight ----

def _backlight() -> Path | None:
    if not BACKLIGHT_ROOT.is_dir():
        return None
    for device in BACKLIGHT_ROOT.iterdir():
        if (device / "brightness").is_file() and (device / "max_brightness").is_file():
            return device
    return None


def _backlight_get(device: Path) -> int:
    raw = int((device / "brightness").read_text())
    return round(raw * 100 / int((device / "max_brightness").read_text()))


def _backlight_set(device: Path, percent: int) -> None:
    maximum = int((device / "max_brightness").read_text())
    # 0% is the dimmest light, never 1 -> 0: a backlight at 0 is off, and turning the
    # screen off is screen_off's job.
    (device / "brightness").write_text(str(max(1, round(percent * maximum / 100))))


# ---- an HDMI monitor: DDC/CI ----

def _ddc_get() -> int:
    result = subprocess.run(["ddcutil", "getvcp", "10", "--terse"],
                            capture_output=True, text=True, check=True, timeout=8)
    # "VCP 10 C 50 100": the current value, then the maximum
    numbers = [int(token) for token in result.stdout.split() if token.isdigit()]
    if len(numbers) < 3:
        raise Unsupported("ddcutil did not return the brightness")
    current, maximum = numbers[-2], numbers[-1]
    return round(current * 100 / maximum) if maximum else current


def _ddc_set(percent: int) -> None:
    subprocess.run(["ddcutil", "setvcp", "10", str(percent)], check=True, timeout=8)


def get_brightness() -> int:
    fake = _fake_file()
    if fake is not None:
        return int(fake.read_text().strip()) if fake.is_file() else 50
    device = _backlight()
    if device is not None:
        return _backlight_get(device)
    if shutil.which("ddcutil"):
        return _ddc_get()
    raise Unsupported("no backlight and no ddcutil")


def set_brightness(percent: int) -> None:
    percent = max(0, min(100, int(percent)))
    fake = _fake_file()
    if fake is not None:
        fake.write_text(str(percent))
        return
    device = _backlight()
    if device is not None:
        _backlight_set(device, percent)
    elif shutil.which("ddcutil"):
        _ddc_set(percent)
    else:
        raise Unsupported("no backlight and no ddcutil")
