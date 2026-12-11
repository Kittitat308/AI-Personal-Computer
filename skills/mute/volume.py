"""Speaker volume in percent (0-100) on Windows (Core Audio) or Linux/Pi (PipeWire's wpctl).
AIPC_FAKE_VOLUME_FILE, when set, keeps the volume in that file instead, for tests."""
import ctypes
import math
import os
import subprocess
import sys
from pathlib import Path

STEP = 25
LOWEST = 25  # never quieter: below this the assistant could not be heard answering


def step_up(level: int) -> int:
    """The next step above (60 -> 75, 75 -> 100), at most 100."""
    return min(100, (level // STEP + 1) * STEP)


def step_down(level: int) -> int:
    """The next step below (60 -> 50, 75 -> 50), at least LOWEST."""
    return max(LOWEST, (math.ceil(level / STEP) - 1) * STEP)


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_VOLUME_FILE", "").strip()
    return Path(value) if value else None


# ---- Windows: IAudioEndpointVolume through plain ctypes COM ----

class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text: str):
        super().__init__()
        ole32 = ctypes.windll.ole32
        ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(self))


def _call(obj, index, *args, types=()):
    """Call method ``index`` of a COM object's vtable."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[index])
    result = function(obj, *args)
    if result < 0:
        raise OSError(f"Core Audio call failed: {result & 0xFFFFFFFF:#x}")


def _endpoint():
    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    enumerator = ctypes.c_void_p()
    result = ole32.CoCreateInstance(
        ctypes.byref(_GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,  # MMDeviceEnumerator
        ctypes.byref(_GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(enumerator))
    if result < 0:
        raise OSError("no audio device")
    device = ctypes.c_void_p()
    # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eConsole)
    _call(enumerator, 4, 0, 0, ctypes.byref(device), types=(ctypes.c_int, ctypes.c_int, ctypes.c_void_p))
    volume = ctypes.c_void_p()
    # IMMDevice::Activate(IID_IAudioEndpointVolume, CLSCTX_ALL)
    _call(device, 3, ctypes.byref(_GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")), 23, None,
          ctypes.byref(volume), types=(ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p))
    return volume


def _windows_get() -> int:
    level = ctypes.c_float()
    _call(_endpoint(), 9, ctypes.byref(level), types=(ctypes.c_void_p,))  # GetMasterVolumeLevelScalar
    return round(level.value * 100)


def _windows_set(percent: int) -> None:
    endpoint = _endpoint()
    _call(endpoint, 7, ctypes.c_float(percent / 100), None, types=(ctypes.c_float, ctypes.c_void_p))  # SetMasterVolumeLevelScalar
    _call(endpoint, 14, 0, None, types=(ctypes.c_int, ctypes.c_void_p))  # SetMute(FALSE): a muted speaker stays silent


# ---- Linux / Raspberry Pi: PipeWire ----

def _wpctl(*args: str) -> str:
    return subprocess.run(["wpctl", *args], capture_output=True, text=True, check=True, timeout=5).stdout


def _linux_get() -> int:
    # "Volume: 0.40" or "Volume: 0.40 [MUTED]"
    return round(float(_wpctl("get-volume", "@DEFAULT_AUDIO_SINK@").split()[1]) * 100)


def _linux_set(percent: int) -> None:
    _wpctl("set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent / 100:.2f}")
    _wpctl("set-mute", "@DEFAULT_AUDIO_SINK@", "0")


def get_volume() -> int:
    fake = _fake_file()
    if fake is not None:
        return int(fake.read_text().strip()) if fake.is_file() else 50
    return _windows_get() if sys.platform == "win32" else _linux_get()


def set_volume(percent: int) -> None:
    fake = _fake_file()
    if fake is not None:
        fake.write_text(str(percent))
    elif sys.platform == "win32":
        _windows_set(percent)
    else:
        _linux_set(percent)


# ---- Mute ----

def _fake_mute_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_MUTE_FILE", "").strip()
    return Path(value) if value else None


def is_muted() -> bool:
    fake = _fake_mute_file()
    if fake is not None:
        return fake.is_file() and fake.read_text().strip() == "1"
    if sys.platform == "win32":
        muted = ctypes.c_int()
        _call(_endpoint(), 15, ctypes.byref(muted), types=(ctypes.c_void_p,))  # GetMute
        return bool(muted.value)
    return "[MUTED]" in _wpctl("get-volume", "@DEFAULT_AUDIO_SINK@")


def mute() -> None:
    fake = _fake_mute_file()
    if fake is not None:
        fake.write_text("1")
    elif sys.platform == "win32":
        _call(_endpoint(), 14, 1, None, types=(ctypes.c_int, ctypes.c_void_p))  # SetMute(TRUE)
    else:
        _wpctl("set-mute", "@DEFAULT_AUDIO_SINK@", "1")
