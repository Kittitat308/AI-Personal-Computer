"""Cross-platform launcher for the small allow-listed application set."""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

ALLOWED = {
    "Word": {"match": ("Word",), "about": "โปรแกรมพิมพ์เอกสาร", "processes": ("winword.exe",), "linux": (("libreoffice", "--writer"), ("lowriter",))},
    "Excel": {"match": ("Excel",), "about": "โปรแกรมตารางคำนวณ", "processes": ("excel.exe",), "linux": (("libreoffice", "--calc"), ("localc",))},
    "PowerPoint": {"match": ("PowerPoint",), "about": "โปรแกรมนำเสนอ", "processes": ("powerpnt.exe",), "linux": (("libreoffice", "--impress"), ("loimpress",))},
    "Notepad": {"match": ("Notepad",), "about": "โปรแกรมจดข้อความ", "processes": ("notepad.exe",), "linux": (("mousepad",), ("xed",), ("gedit",))},
    "Calculator": {"match": ("Calculator",), "about": "เครื่องคิดเลข", "titles": ("Calculator", "เครื่องคิดเลข"), "linux": (("gnome-calculator",), ("galculator",), ("kcalc",))},
}


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_APPS_FILE", "").strip()
    return Path(value) if value else None


def _fake() -> dict:
    return json.loads(_fake_file().read_text(encoding="utf-8"))


def _save_fake(data: dict) -> None:
    _fake_file().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _start_menu() -> dict[str, str]:
    if _fake_file() is not None:
        return _fake()["found"]
    if os.name != "nt":
        return {}
    output = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"], capture_output=True, text=True, encoding="utf-8", check=True, timeout=20).stdout
    items = json.loads(output) if output.strip() else []
    if isinstance(items, dict):
        items = [items]
    return {item["Name"]: item["AppID"] for item in items}


def _linux_command(name: str) -> list[str] | None:
    for candidate in ALLOWED[name].get("linux", ()):
        if candidate and shutil.which(candidate[0]):
            return list(candidate)
    return None


def find_installed() -> dict[str, str]:
    if _fake_file() is not None:
        found = _start_menu()
        return {name: found[name] for name in ALLOWED if name in found}
    if os.name != "nt":
        return {name: " ".join(command) for name in ALLOWED if (command := _linux_command(name))}
    found = _start_menu()
    installed = {}
    for name, program in ALLOWED.items():
        app_id = next((found[match] for match in program["match"] if match in found), None)
        if app_id is not None:
            installed[name] = app_id
    return installed


def launch(name: str, app_id: str) -> None:
    if _fake_file() is not None:
        data = _fake(); data.setdefault("opened", []).append(name); _save_fake(data); return
    if os.name != "nt":
        command = _linux_command(name)
        if command is None:
            raise FileNotFoundError(name)
        subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])


WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _windows_of(name: str) -> list[int]:
    program = ALLOWED[name]
    processes, titles = program.get("processes", ()), program.get("titles", ())
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    found: list[int] = []
    def process_file(hwnd: int) -> str:
        pid = wintypes.DWORD(); user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle: return ""
        try:
            size = wintypes.DWORD(1024); buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)): return ""
            return os.path.basename(buffer.value).lower()
        finally: kernel32.CloseHandle(handle)
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4): return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length: return True
        title = ctypes.create_unicode_buffer(length + 1); user32.GetWindowTextW(hwnd, title, length + 1)
        if (processes and process_file(hwnd) in processes) or (titles and title.value in titles): found.append(hwnd)
        return True
    user32.EnumWindows(visit, 0)
    return found


def _linux_processes(name: str) -> list[int]:
    commands = {Path(c[0]).name for c in ALLOWED[name].get("linux", ())}
    if not commands: return []
    result = subprocess.run(["ps", "-eo", "pid=,comm="], capture_output=True, text=True, check=False)
    pids=[]
    for line in result.stdout.splitlines():
        parts=line.split(None,1)
        if len(parts)==2 and Path(parts[1].strip()).name in commands:
            pids.append(int(parts[0]))
    return pids


def close(name: str) -> str:
    if _fake_file() is not None:
        data = _fake()
        if name not in data.get("running", []): return "not_running"
        if name in data.get("unsaved", []): return "unsaved"
        data["running"].remove(name); data.setdefault("closed", []).append(name); _save_fake(data); return "closed"
    if os.name != "nt":
        pids = _linux_processes(name)
        if not pids: return "not_running"
        for pid in pids:
            os.kill(pid, 15)
        for _ in range(20):
            time.sleep(0.1)
            if not _linux_processes(name): return "closed"
        return "unsaved"
    windows = _windows_of(name)
    if not windows: return "not_running"
    for hwnd in windows: ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    for _ in range(20):
        time.sleep(0.1)
        if not _windows_of(name): return "closed"
    return "unsaved"
