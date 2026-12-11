"""The programs this skill may open and close, and where they are on this computer.

Only the programs in ALLOWED can be opened or closed. They are looked up on the computer
(Windows: the Start menu, through Get-StartApps), so a program installed or moved is found as
it is now. Closing is like pressing a window's X: a program with unsaved work asks the user
itself and stays open; nothing is ever forced shut.
AIPC_FAKE_APPS_FILE, when set, is a JSON file used instead, for tests: {"found": {name: id},
"running": [...], "unsaved": [...], "opened": [...], "closed": [...]}.
"""
import ctypes
import json
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

# name the AI uses -> Start menu names it matches, what it is (for the AI), and how its
# windows are found: process file names, or window titles for a Store app like Calculator
# (its windows belong to ApplicationFrameHost.exe, not to a process of its own).
ALLOWED = {
    "Word": {"match": ("Word",), "about": "Microsoft Word: writing documents, letters, reports (โปรแกรมพิมพ์เอกสาร เวิร์ด)",
             "processes": ("winword.exe",)},
    "Excel": {"match": ("Excel",), "about": "Microsoft Excel: spreadsheets, tables, numbers (โปรแกรมตาราง เอ็กเซล)",
              "processes": ("excel.exe",)},
    "PowerPoint": {"match": ("PowerPoint",), "about": "Microsoft PowerPoint: slides, presentations (โปรแกรมทำสไลด์ พาวเวอร์พอยต์)",
                   "processes": ("powerpnt.exe",)},
    "Notepad": {"match": ("Notepad",), "about": "Notepad: plain text notes (โปรแกรมจดข้อความ โน้ตแพด)",
                "processes": ("notepad.exe",)},
    "Calculator": {"match": ("Calculator",), "about": "Calculator (เครื่องคิดเลข)",
                   "titles": ("Calculator", "เครื่องคิดเลข")},
}


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_APPS_FILE", "").strip()
    return Path(value) if value else None


def _fake() -> dict:
    return json.loads(_fake_file().read_text(encoding="utf-8"))


def _save_fake(data: dict) -> None:
    _fake_file().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _start_menu() -> dict[str, str]:
    """Start menu name -> AppID."""
    if _fake_file() is not None:
        return _fake()["found"]
    output = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=20,
    ).stdout
    items = json.loads(output) if output.strip() else []
    if isinstance(items, dict):
        items = [items]
    return {item["Name"]: item["AppID"] for item in items}


def find_installed() -> dict[str, str]:
    """Allowed name -> AppID, for the allowed programs installed on this computer."""
    found = _start_menu()
    installed = {}
    for name, program in ALLOWED.items():
        app_id = next((found[match] for match in program["match"] if match in found), None)
        if app_id is not None:
            installed[name] = app_id
    return installed


def launch(name: str, app_id: str) -> None:
    if _fake_file() is not None:
        data = _fake()
        data.setdefault("opened", []).append(name)
        _save_fake(data)
        return
    # One way for every Start menu program, desktop or Store app alike.
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])


# ---- closing (Windows) ----

WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _windows_of(name: str) -> list[int]:
    """The visible top-level windows of an allowed program."""
    program = ALLOWED[name]
    processes = program.get("processes", ())
    titles = program.get("titles", ())
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    found: list[int] = []

    def process_file(hwnd: int) -> str:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return ""
            return os.path.basename(buffer.value).lower()
        finally:
            kernel32.CloseHandle(handle)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # skip owned windows (GW_OWNER)
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if (processes and process_file(hwnd) in processes) or (titles and title.value in titles):
            found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def close(name: str) -> str:
    """Ask every window of the program to close, like pressing X. Returns "closed",
    "not_running", or "unsaved" (the program kept a window open, asking about unsaved work)."""
    if _fake_file() is not None:
        data = _fake()
        if name not in data.get("running", []):
            return "not_running"
        if name in data.get("unsaved", []):
            return "unsaved"
        data["running"].remove(name)
        data.setdefault("closed", []).append(name)
        _save_fake(data)
        return "closed"
    windows = _windows_of(name)
    if not windows:
        return "not_running"
    for hwnd in windows:
        ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    for _ in range(20):  # up to 2 seconds for the program to close
        time.sleep(0.1)
        if not _windows_of(name):
            return "closed"
    return "unsaved"
