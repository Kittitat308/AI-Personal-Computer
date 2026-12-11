"""Turn the display off or on: Windows (monitor power message) or Linux/Pi on Wayland (wlopm).
AIPC_FAKE_SCREEN_FILE, when set, writes "on" or "off" to that file instead, for tests."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
MOUSEEVENTF_MOVE = 0x0001


def set_screen(on: bool) -> None:
    fake = os.environ.get("AIPC_FAKE_SCREEN_FILE", "").strip()
    if fake:
        Path(fake).write_text("on" if on else "off")
    elif sys.platform == "win32":
        user32 = ctypes.windll.user32
        if on:
            # Waking by message alone is unreliable on recent Windows; a tiny mouse move always works.
            user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, -1)
            user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)
            user32.mouse_event(MOUSEEVENTF_MOVE, -1, 0, 0, 0)
        else:
            # PostMessage: SendMessage to every window could wait on one that does not answer.
            user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
    else:
        subprocess.run(["wlopm", "--on" if on else "--off", "*"], check=True, timeout=5)
