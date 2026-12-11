"""Screenshot of the whole screen, saved as a PNG in the user's Pictures/Capture folder.
Windows: plain ctypes GDI (no Pillow). Linux/Pi: grim (Wayland), folder from xdg-user-dir.
AIPC_FAKE_CAPTURE_DIR, when set, saves into that folder instead, for tests."""
import ctypes
import os
import struct
import subprocess
import sys
import zlib
from datetime import datetime
from pathlib import Path

FOLDER = "Capture"


def _windows_pictures() -> Path:
    """Pictures as Windows knows it: OneDrive may have moved it out of the home folder."""
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    folder_id = GUID()
    ctypes.windll.ole32.CLSIDFromString("{33E28130-4E1E-4676-835A-98395C3BC3BB}", ctypes.byref(folder_id))  # FOLDERID_Pictures
    path = wintypes.LPWSTR()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(path)) != 0:
        return Path.home() / "Pictures"
    try:
        return Path(path.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path)


def _linux_pictures() -> Path:
    """The folder may be named in the account's language (e.g. ~/รูปภาพ)."""
    try:
        value = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        value = ""
    # xdg-user-dir answers the home folder itself when PICTURES is not set
    return Path(value) if value and Path(value) != Path.home() else Path.home() / "Pictures"


def capture_folder() -> Path:
    fake = os.environ.get("AIPC_FAKE_CAPTURE_DIR", "").strip()
    folder = Path(fake) if fake else (_windows_pictures() if sys.platform == "win32" else _linux_pictures()) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _png(width: int, height: int, rows: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


def _windows_capture(target: Path) -> None:
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, not scaled ones
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()
    left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)  # all monitors
    width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    gdi32.SelectObject(memory, bitmap)
    gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
    # BITMAPINFOHEADER: top-down (negative height), 32-bit BGRA
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    buffer = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory, bitmap, 0, height, buffer, ctypes.c_char_p(info), 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(None, screen)
    bgra = buffer.raw
    rgb = bytearray(width * 3 * height)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    rows = b"".join(b"\x00" + bytes(rgb[y * stride:(y + 1) * stride]) for y in range(height))
    target.write_bytes(_png(width, height, rows))


def take_screenshot() -> Path:
    target = capture_folder() / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
    if sys.platform == "win32":
        _windows_capture(target)
    else:
        subprocess.run(["grim", str(target)], check=True, timeout=15)
    return target
