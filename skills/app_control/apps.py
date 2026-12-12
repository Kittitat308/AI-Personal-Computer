"""The programs this skill may open and close, on Raspberry Pi OS.

Each allowed program has commands that start it, best first; the first one installed is
used, so a program installed or removed later is found on the next lookup.
AIPC_FAKE_APPS_FILE, when set, keeps a made-up state in that file instead, for tests.
"""
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

# name -> what it is (shown to the Worker) and the commands that start it, best first.
ALLOWED = {
    "Word": {"about": "โปรแกรมพิมพ์เอกสาร", "commands": (("libreoffice", "--writer"), ("lowriter",))},
    "Excel": {"about": "โปรแกรมตารางคำนวณ", "commands": (("libreoffice", "--calc"), ("localc",))},
    "PowerPoint": {"about": "โปรแกรมนำเสนอ", "commands": (("libreoffice", "--impress"), ("loimpress",))},
    "Notepad": {"about": "โปรแกรมจดข้อความ", "commands": (("mousepad",), ("xed",), ("gedit",))},
    "Calculator": {"about": "เครื่องคิดเลข", "commands": (("gnome-calculator",), ("galculator",), ("kcalc",))},
}
# How long a program may take to close after it is asked to.
CLOSE_WAIT_SECONDS = 2.0


def _fake_file() -> Path | None:
    value = os.environ.get("AIPC_FAKE_APPS_FILE", "").strip()
    return Path(value) if value else None


def _fake() -> dict:
    return json.loads(_fake_file().read_text(encoding="utf-8"))


def _save_fake(data: dict) -> None:
    _fake_file().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _command(name: str) -> list[str] | None:
    """The first of the program's commands that is installed."""
    for command in ALLOWED[name]["commands"]:
        if shutil.which(command[0]):
            return list(command)
    return None


def find_installed() -> dict[str, str]:
    """The allowed programs on this computer: name -> the command that starts it."""
    if _fake_file() is not None:
        found = _fake()["found"]
        return {name: found[name] for name in ALLOWED if name in found}
    installed = {}
    for name in ALLOWED:
        command = _command(name)
        if command is not None:
            installed[name] = " ".join(command)
    return installed


def launch(name: str, app_id: str) -> None:
    if _fake_file() is not None:
        data = _fake()
        data.setdefault("opened", []).append(name)
        _save_fake(data)
        return
    command = _command(name)
    if command is None:
        raise FileNotFoundError(name)
    # Its own session, so the program keeps running when the skill's server stops.
    subprocess.Popen(command, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _processes(name: str) -> list[int]:
    """The running processes of an allowed program."""
    programs = {Path(command[0]).name for command in ALLOWED[name]["commands"]}
    result = subprocess.run(["ps", "-eo", "pid=,comm="], capture_output=True, text=True, check=False)
    found = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and Path(parts[1].strip()).name in programs:
            found.append(int(parts[0]))
    return found


def close(name: str) -> str:
    """Ask the program to close: "closed", "not_running", or "unsaved" (still open after
    CLOSE_WAIT_SECONDS, most likely asking the user what to do with unsaved work)."""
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
    processes = _processes(name)
    if not processes:
        return "not_running"
    for pid in processes:
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + CLOSE_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(0.1)
        if not _processes(name):
            return "closed"
    return "unsaved"
