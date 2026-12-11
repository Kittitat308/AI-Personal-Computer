"""Cross-platform display brightness control."""
from __future__ import annotations
import math, os, shutil, subprocess, sys
from pathlib import Path

STEP = 25
class Unsupported(Exception):
    pass

def step_up(level: int) -> int:
    return min(100, (level // STEP + 1) * STEP)

def step_down(level: int) -> int:
    return max(0, (math.ceil(level / STEP) - 1) * STEP)

def _fake_file() -> Path | None:
    value=os.environ.get("AIPC_FAKE_BRIGHTNESS_FILE", "").strip()
    return Path(value) if value else None

def _backlight() -> Path | None:
    root=Path("/sys/class/backlight")
    if not root.is_dir(): return None
    for item in root.iterdir():
        if (item/"brightness").is_file() and (item/"max_brightness").is_file(): return item
    return None

def _ddc_get() -> int:
    result=subprocess.run(["ddcutil", "getvcp", "10", "--terse"], capture_output=True, text=True, check=True, timeout=8)
    for token in result.stdout.replace("=", " ").split():
        if token.isdigit(): return int(token)
    raise Unsupported("ddcutil did not return brightness")

def _ddc_set(percent: int) -> None:
    subprocess.run(["ddcutil", "setvcp", "10", str(percent)], check=True, timeout=8)

def get_brightness() -> int:
    fake=_fake_file()
    if fake is not None: return int(fake.read_text().strip()) if fake.is_file() else 50
    backlight=_backlight()
    if backlight:
        return round(int((backlight/"brightness").read_text()) * 100 / int((backlight/"max_brightness").read_text()))
    if sys.platform == "win32": raise Unsupported("Windows brightness backend unavailable")
    if shutil.which("ddcutil"): return _ddc_get()
    raise Unsupported("no Linux backlight or DDC/CI monitor")

def set_brightness(percent: int) -> None:
    percent=max(0,min(100,int(percent)))
    fake=_fake_file()
    if fake is not None: fake.write_text(str(percent)); return
    backlight=_backlight()
    if backlight:
        maximum=int((backlight/"max_brightness").read_text())
        (backlight/"brightness").write_text(str(max(1, round(percent*maximum/100))))
        return
    if sys.platform != "win32" and shutil.which("ddcutil"):
        _ddc_set(percent); return
    raise Unsupported("no Linux brightness backend")
