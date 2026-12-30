import asyncio
import json
import os
import re
import shutil
import socket
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from core.config import (
    USER_DATA_ROOT,
    DEFAULT_SKILL_DIR,
    SERVICE_DIR,
    SKILL_INSTRUCTION_FILE,
)


# A skill folder is used as soon as it holds these files; its folder name is
# the skill ID. Nothing has to be registered in code.
SKILL_MANIFEST_FILE = "skill.json"
SKILL_SERVER_FILE = "server.py"
# An action skill (skill.json "type": "action") has this file instead of a
# server and skill.md: the system runs it as soon as Chat picks the skill, with
# no worker, and speaks what it prints.
SKILL_ACTION_FILE = "action.py"
ACTION_TIMEOUT_SECONDS = 30
# Starting a service such as the browser from cold can take most of a minute.
ACTION_WITH_SERVICES_TIMEOUT_SECONDS = 90
TAG_CHARS = 24
SKILL_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
# Seconds a tool call may take. A tool that hangs (a page that never loads, a sign-in tab
# closed without an answer) then fails on its own instead of holding up the whole system.
# Longer than the Google sign-in limit, so that one can finish first.
TOOL_TIMEOUT_SECONDS = 180
# In a folder of shared skills: the name of the account that sent them.
SENDER_FILE = "sender.txt"
# A service folder holds these files; its folder name is the service name.
SERVICE_MANIFEST_FILE = "service.json"
# How a skill uses the service, for whoever writes skills (such as Claude).
SERVICE_USAGE_FILE = "usage.md"


@dataclass(frozen=True)
class SkillFolders:
    """Where one account keeps its skills: those in use, and the versions it chose to keep."""

    active: Path
    saved: Path | None

    @property
    def shared(self) -> Path:
        """Copies other accounts sent, in a folder per sender. Never used from there."""
        return self.active.parent / "shared_skills"

    def root(self, source: str) -> Path | None:
        """``source``: "active", "saved", "default" or "shared:<sender's user ID>"."""
        if source.startswith("shared:"):
            return self.shared / str(int(source.removeprefix("shared:")))
        return {"active": self.active, "saved": self.saved, "default": DEFAULT_SKILL_DIR}[source]


# Nobody signed in: the system's own skills, which are only read.
SYSTEM_FOLDERS = SkillFolders(DEFAULT_SKILL_DIR, None)


def account_folders(user_id: int | None) -> SkillFolders:
    """The account's skill folders; both start as copies of the system's own skills."""
    if user_id is None:
        return SYSTEM_FOLDERS
    home = USER_DATA_ROOT / str(user_id)
    folders = SkillFolders(home / "skills", home / "saved_skills")
    for folder in (folders.active, folders.saved):
        if not folder.exists():
            _copy(DEFAULT_SKILL_DIR, folder, home)
    return folders


@dataclass(frozen=True)
class ServiceDefinition:
    name: str
    directory: Path
    # Changes when the service's code changes, so it is started again.
    code_version: tuple = ()


@dataclass(frozen=True)
class SkillDefinition:
    skill_id: str
    description: str
    directory: Path
    # Changes when any file the skill's server runs from changes, so the next
    # use starts it again with the new code.
    code_version: tuple
    # Services the skill needs (skill.json "uses"), started before it.
    uses: tuple[str, ...] = ()
    # What the worker reads as the request (skill.json "worker_request"):
    # "thai" the user's own words, "english" the translation, or "both".
    worker_request: str = "thai"
    # "worker": the worker calls the skill's tools. "action": action.py runs
    # straight away.
    type: str = "worker"
    # Short requests that pick this skill (skill.json "examples"), shown to Chat.
    examples: tuple[str, ...] = ()
    # Shown to the user (skill.json "version"); the system raises it each time
    # Claude changes the skill, so equal numbers mean the same skill.
    version: int = 1
    # A few Thai words for the skill page (skill.json "summary"); Chat never reads it.
    summary: str = ""
    # The group the skill page filters by (skill.json "tag"); Chat never reads it.
    tag: str = ""

    @property
    def instructions(self) -> str:
        path = self.directory / SKILL_INSTRUCTION_FILE
        if not path.is_file():
            raise FileNotFoundError(f"ไม่พบคำสั่ง Skill: {path}")
        return path.read_text(encoding="utf-8").strip()


@dataclass(frozen=True)
class ToolDefinition:
    skill_id: str
    name: str
    description: str
    input_schema: dict[str, Any]
    # The tool only looks at state and changes nothing (MCP readOnlyHint).
    read_only: bool

    def as_openai_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }


class SkillRuntime:
    """The server process of a skill, or of a service (``port_env`` names the
    variable that tells it its port)."""

    def __init__(
        self,
        definition: SkillDefinition | ServiceDefinition,
        port_env: str = "MCP_PORT",
        keep_port: bool = False,
    ) -> None:
        self.definition = definition
        self.port_env = port_env
        # A service keeps its port across restarts, so the skills already
        # told where it is still find it.
        self.keep_port = keep_port
        self.process: asyncio.subprocess.Process | None = None
        self.port: int | None = None
        self.stderr_task: asyncio.Task | None = None
        self.stderr_lines: list[str] = []
        self.lock = asyncio.Lock()

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            return int(listener.getsockname()[1])

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError("MCP runtime is not started")
        return f"http://127.0.0.1:{self.port}/mcp"

    async def start(self, extra_env: dict[str, str] | None = None) -> None:
        async with self.lock:
            if self.process is not None and self.process.returncode is None:
                return
            if not self.keep_port or self.port is None:
                self.port = self._free_port()
            environment = os.environ.copy()
            # One fixed name for every skill, so a skill works whatever its
            # folder is called.
            environment[self.port_env] = str(self.port)
            environment.update(extra_env or {})
            self.process = await asyncio.create_subprocess_exec(
                sys.executable,
                str(self.definition.directory / "server.py"),
                cwd=str(self.definition.directory),
                env=environment,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            self.stderr_task = asyncio.create_task(self._capture_stderr())
            for _ in range(100):
                if self.process.returncode is not None:
                    detail = self.stderr_lines[-1] if self.stderr_lines else ""
                    await self.close()
                    raise RuntimeError(f"MCP server stopped during startup: {detail}")
                try:
                    _, writer = await asyncio.open_connection("127.0.0.1", self.port)
                except OSError:
                    await asyncio.sleep(0.05)
                    continue
                writer.close()
                await writer.wait_closed()
                return
            await self.close()
            raise TimeoutError("Timed out starting MCP server")

    async def _capture_stderr(self) -> None:
        if self.process is None or self.process.stderr is None:
            return
        while True:
            line = await self.process.stderr.readline()
            if not line:
                return
            message = line.decode("utf-8", errors="replace").strip()
            if message:
                self.stderr_lines = [*self.stderr_lines[-29:], message]

    async def close(self) -> None:
        process = self.process
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.write(b"\n")
            try:
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
        try:
            await asyncio.wait_for(process.wait(), timeout=10)
        except asyncio.TimeoutError:
            process.terminate()
            await process.wait()
        if self.stderr_task is not None:
            await self.stderr_task
        self.process = None
        if not self.keep_port:
            self.port = None
        self.stderr_task = None


_reported_problems: set[str] = set()


def _code_version(directory: Path) -> tuple:
    # skill.md and skill.json are read fresh for every task and message, and
    # the skill's server reads neither (nor a service its usage.md), so
    # editing them needs no restart.
    return tuple(sorted(
        (str(path.relative_to(directory)), path.stat().st_mtime_ns, path.stat().st_size)
        for path in directory.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.name not in (
            SKILL_INSTRUCTION_FILE, SKILL_MANIFEST_FILE, SERVICE_MANIFEST_FILE, SERVICE_USAGE_FILE
        )
    ))


def _report(problem: str) -> None:
    # Scanned before every message, so say it once, not every time.
    if problem not in _reported_problems:
        _reported_problems.add(problem)
        print(problem)


def scan_services(root: Path = SERVICE_DIR) -> dict[str, ServiceDefinition]:
    """Every usable service folder in ``root``."""
    services: dict[str, ServiceDefinition] = {}
    for manifest in sorted(root.glob(f"*/{SERVICE_MANIFEST_FILE}")):
        directory = manifest.parent
        if not SKILL_ID_PATTERN.match(directory.name):
            _report(f"ข้าม Service {directory.name}: ชื่อโฟลเดอร์ต้องเป็น a-z, 0-9 หรือ _")
        elif not (directory / SKILL_SERVER_FILE).is_file():
            _report(f"ข้าม Service {directory.name}: ไม่มีไฟล์ {SKILL_SERVER_FILE}")
        else:
            services[directory.name] = ServiceDefinition(
                directory.name, directory, _code_version(directory)
            )
    return services


def scan_skills(root: Path = DEFAULT_SKILL_DIR) -> dict[str, SkillDefinition]:
    """Every usable skill folder in ``root``; unusable ones are reported and skipped."""
    definitions: dict[str, SkillDefinition] = {}
    services = scan_services()
    for manifest in sorted(root.glob(f"*/{SKILL_MANIFEST_FILE}")):
        directory = manifest.parent
        skill_id = directory.name
        try:
            if not SKILL_ID_PATTERN.match(skill_id):
                raise ValueError("ชื่อโฟลเดอร์ต้องเป็น a-z, 0-9 หรือ _ และขึ้นต้นด้วยตัวอักษร")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            skill_type = data.get("type", "worker") if isinstance(data, dict) else "worker"
            if skill_type not in ("worker", "action"):
                raise ValueError("type ต้องเป็น worker หรือ action")
            required_files = (
                (SKILL_ACTION_FILE,) if skill_type == "action"
                else (SKILL_SERVER_FILE, SKILL_INSTRUCTION_FILE)
            )
            for required in required_files:
                if not (directory / required).is_file():
                    raise ValueError(f"ไม่มีไฟล์ {required}")
            description = data.get("description") if isinstance(data, dict) else None
            if not isinstance(description, str) or not description.strip():
                raise ValueError(f"{SKILL_MANIFEST_FILE} ต้องมี description")
            uses = data.get("uses", [])
            if not isinstance(uses, list) or not all(isinstance(item, str) for item in uses):
                raise ValueError(f"uses ใน {SKILL_MANIFEST_FILE} ต้องเป็นรายชื่อ service")
            missing = [name for name in uses if name not in services]
            if missing:
                raise ValueError("ไม่พบ Service " + ", ".join(missing))
            worker_request = data.get("worker_request", "thai")
            if worker_request not in ("thai", "english", "both"):
                raise ValueError("worker_request ต้องเป็น thai, english หรือ both")
            code_version = _code_version(directory)
        except (OSError, ValueError) as error:
            _report(f"ข้าม Skill {skill_id}: {error}")
            continue
        definitions[skill_id] = SkillDefinition(
            skill_id=skill_id,
            description=description.strip(),
            directory=directory,
            code_version=code_version,
            uses=tuple(uses),
            worker_request=worker_request,
            type=skill_type,
            examples=tuple(item.strip() for item in data.get("examples", []) if isinstance(item, str) and item.strip()),
            version=_manifest_version(data),
            summary=data.get("summary", "").strip() if isinstance(data.get("summary"), str) else "",
            tag=" ".join(data["tag"].split())[:TAG_CHARS] if isinstance(data.get("tag"), str) else "",
        )
    return definitions


def _copy(source: Path, target: Path, home: Path) -> None:
    """Put a copy of ``source`` in place of ``target``. It is made in the account's folder
    (``home``) first, so a full disk or a power loss half way leaves the old one as it was."""
    unfinished = home / "copy.new"
    shutil.rmtree(unfinished, ignore_errors=True)
    try:
        shutil.copytree(source, unfinished, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.rmtree(target, ignore_errors=True)
        if target.exists():
            # Windows keeps a folder that a program still works in; only its files change.
            shutil.copytree(unfinished, target, dirs_exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            unfinished.rename(target)
    finally:
        shutil.rmtree(unfinished, ignore_errors=True)


def _contents(directory: Path) -> dict[str, Any]:
    """The skill's files, without its version number and group, which each account has its
    own of: what tells two copies apart."""
    contents: dict[str, Any] = {}
    for path in directory.rglob("*"):
        name = path.relative_to(directory).as_posix()
        if path.is_file() and "__pycache__" not in name:
            contents[name] = path.read_bytes()
    manifest = json.loads(contents[SKILL_MANIFEST_FILE].decode("utf-8"))
    manifest.pop("version", None)
    manifest.pop("tag", None)
    contents[SKILL_MANIFEST_FILE] = manifest
    return contents


def _manifest_version(data) -> int:
    version = data.get("version", 1) if isinstance(data, dict) else 1
    return version if isinstance(version, int) and not isinstance(version, bool) and version >= 1 else 1


def _next_version(skill_id: str, folders: SkillFolders) -> int:
    """A number no copy of the skill the account can use has (1 when there is none), so for
    that account a version number always means one set of files."""
    numbers = [0]
    shared = [root for root in folders.shared.glob("*") if root.is_dir()]
    for root in (folders.active, folders.saved, DEFAULT_SKILL_DIR, *shared):
        manifest = root / skill_id / SKILL_MANIFEST_FILE
        if manifest.is_file():
            try:
                numbers.append(_manifest_version(json.loads(manifest.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                pass
    return max(numbers) + 1


def _write_manifest(directory: Path, **values) -> None:
    manifest = directory / SKILL_MANIFEST_FILE
    data = json.loads(manifest.read_text(encoding="utf-8")) | values
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def stamp_next_version(skill_id: str, directory: Path, folders: SkillFolders) -> int:
    """Number a changed skill (in ``directory``) before it is installed for the account."""
    version = _next_version(skill_id, folders)
    _write_manifest(directory, version=version)
    return version


class SkillRegistry:
    def __init__(self) -> None:
        # The signed-in account's skills; the system's own while nobody is signed in.
        self.folders = SYSTEM_FOLDERS
        self.definitions = scan_skills(self.folders.active)
        self.runtimes = {key: SkillRuntime(value) for key, value in self.definitions.items()}
        # Started only when a skill that uses them starts.
        self.services: dict[str, SkillRuntime] = {}
        # A service keeps its port even when its code changes and it is
        # started again, so skills already told where it is still find it.
        self.service_ports: dict[str, int] = {}
        # Where skills keep the signed-in user's tokens and browser profile.
        self.user_env = self._user_env(None)

    @staticmethod
    def _user_env(user_id: int | None) -> dict[str, str]:
        directory = (USER_DATA_ROOT / (str(user_id) if user_id is not None else "default")).resolve()
        return {
            "AIPC_USER_DATA_DIR": str(directory),
            "AIPC_BROWSER_DATA_DIR": str(directory / "browser_data"),
        }

    async def set_active_user(self, user_id: int | None) -> None:
        """Change to this account's skills. Running skills and services hold the last user's
        data, so they stop and start again with the new user's when next needed."""
        user_env = self._user_env(user_id)
        if user_env == self.user_env:
            return
        self.user_env = user_env
        for runtime in [*self.runtimes.values(), *self.services.values()]:
            await runtime.close()
        # Until the account's own folders are ready, nothing of the last account is left.
        self._use_folders(SYSTEM_FOLDERS)
        self._use_folders(await asyncio.to_thread(account_folders, user_id))

    def _use_folders(self, folders: SkillFolders) -> None:
        self.folders = folders
        self.definitions = scan_skills(folders.active)
        self.runtimes = {key: SkillRuntime(value) for key, value in self.definitions.items()}

    async def _refresh_services(self) -> None:
        """Stop services whose code changed or that were removed; the next
        skill that needs one starts it again with the new code."""
        found = scan_services()
        for name, service in list(self.services.items()):
            new = found.get(name)
            if new is None or new.code_version != service.definition.code_version:
                await service.close()
                del self.services[name]

    async def refresh(self) -> bool:
        """Pick up skill folders added, changed or removed since the last scan."""
        await self._refresh_services()
        found = scan_skills(self.folders.active)
        if found == self.definitions:
            return False
        for skill_id, runtime in list(self.runtimes.items()):
            # Only a removed skill, new code or other services need its server
            # restarted; a new description only changes what Chat reads.
            new = found.get(skill_id)
            old = self.definitions[skill_id]
            if new is None or new.code_version != old.code_version or new.uses != old.uses:
                await runtime.close()
                del self.runtimes[skill_id]
        for skill_id, definition in found.items():
            if skill_id not in self.runtimes:
                self.runtimes[skill_id] = SkillRuntime(definition)
        self.definitions = found
        return True

    def catalog(self) -> dict[str, str]:
        """What Chat sees of each skill: its description."""
        return {key: value.description for key, value in self.definitions.items()}

    def examples(self) -> dict[str, tuple[str, ...]]:
        """Each skill's example requests, shown to Chat."""
        return {key: value.examples for key, value in self.definitions.items()}

    def resolve(self, skill_ids: list[str]) -> list[SkillDefinition]:
        unknown = [item for item in skill_ids if item not in self.definitions]
        if unknown:
            raise ValueError("Unknown skill IDs: " + ", ".join(unknown))
        return [self.definitions[item] for item in skill_ids]

    async def _service_addresses(self, definition: SkillDefinition) -> dict[str, str]:
        """Start the services the skill uses; their addresses, such as CHROMIUM_URL."""
        addresses: dict[str, str] = {}
        if definition.uses:
            found = scan_services()
            for name in definition.uses:
                service = self.services.get(name)
                if service is None:
                    service = SkillRuntime(found[name], port_env="SERVICE_PORT", keep_port=True)
                    service.port = self.service_ports.get(name)
                    self.services[name] = service
                await service.start(self.user_env)
                self.service_ports[name] = service.port
                addresses[f"{name.upper()}_URL"] = f"http://127.0.0.1:{service.port}"
        return addresses

    async def run_action(self, skill_id: str) -> str:
        """Run an action skill's action.py; what it prints is the spoken answer."""
        definition = self.definitions[skill_id]
        environment = {**os.environ, **self.user_env, **await self._service_addresses(definition)}
        # Thai answers print as UTF-8 whatever the console's code page is.
        environment["PYTHONIOENCODING"] = "utf-8"
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(definition.directory / SKILL_ACTION_FILE),
            cwd=str(definition.directory),
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                ACTION_WITH_SERVICES_TIMEOUT_SECONDS if definition.uses else ACTION_TIMEOUT_SECONDS,
            )
        except (asyncio.TimeoutError, asyncio.CancelledError):
            process.kill()
            await process.wait()
            raise
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise RuntimeError(f"Action {skill_id} failed: {detail[-1] if detail else process.returncode}")
        lines = stdout.decode("utf-8", errors="replace").strip().splitlines()
        if not lines:
            raise RuntimeError(f"Action {skill_id} printed no answer")
        return lines[-1].strip()

    async def _start_skill(self, skill_id: str) -> SkillRuntime:
        """Start the skill's services first, then the skill, telling it where
        each service is (for example CHROMIUM_URL)."""
        addresses = await self._service_addresses(self.definitions[skill_id])
        runtime = self.runtimes[skill_id]
        await runtime.start({**self.user_env, **addresses})
        return runtime

    async def start_runtimes(self, definitions: list[SkillDefinition]) -> None:
        for definition in definitions:
            await self._start_skill(definition.skill_id)

    @asynccontextmanager
    async def _session(self, skill_id: str) -> AsyncIterator[ClientSession]:
        runtime = await self._start_skill(skill_id)
        async with streamable_http_client(runtime.url) as transport:
            async with ClientSession(transport[0], transport[1]) as session:
                await session.initialize()
                yield session

    async def list_tools(self, definitions: list[SkillDefinition]) -> list[ToolDefinition]:
        tools: list[ToolDefinition] = []
        for definition in definitions:
            async with self._session(definition.skill_id) as session:
                result = await session.list_tools()
                tools.extend(
                    ToolDefinition(
                        skill_id=definition.skill_id,
                        name=tool.name,
                        description=tool.description or "",
                        input_schema=tool.input_schema,
                        read_only=bool(tool.annotations and tool.annotations.read_only_hint),
                    )
                    for tool in result.tools
                )
        return tools

    async def call_tool(self, tool: ToolDefinition, arguments: dict[str, Any]) -> dict[str, Any]:
        async def call() -> dict[str, Any]:
            async with self._session(tool.skill_id) as session:
                result = await session.call_tool(tool.name, arguments)
                return result.model_dump(mode="json", exclude_none=True)

        try:
            return await asyncio.wait_for(call(), timeout=TOOL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            # Reported like any failed tool, so the skill gives its usual "could not" answer.
            return {"content": [{"type": "text", "text": f"{tool.name} did not answer within "
                                                         f"{TOOL_TIMEOUT_SECONDS} seconds"}], "isError": True}

    def versions(self, source: str) -> dict[str, SkillDefinition]:
        """The skills the account can put back in use: its "saved" ones or the system's "default"."""
        root = self.folders.root(source)
        return scan_skills(root) if root is not None and root.is_dir() else {}

    def save_skill(self, skill_id: str) -> None:
        """Keep the skill as it is now as the account's saved version."""
        source = self.folders.active / skill_id
        if self.folders.saved is None or not SKILL_ID_PATTERN.match(skill_id) or not source.is_dir():
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        _copy(source, self.folders.saved / skill_id, self.folders.saved.parent)

    def share_skill(
        self, skill_id: str, version: str, sender_id: int, sender: str, receiver_id: int
    ) -> None:
        """Send a copy of the account's "active" or "saved" ``version`` of a skill to another
        account, which decides whether to use it. It replaces what the same sender sent of
        this skill before."""
        if self.folders.saved is None or not SKILL_ID_PATTERN.match(skill_id):
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        source = self.folders.root(version) / skill_id
        if not source.is_dir():
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        receiver = account_folders(receiver_id)
        used = receiver.active / skill_id
        if (used / SKILL_MANIFEST_FILE).is_file() and _contents(used) == _contents(source):
            raise ValueError("ใช้ฉบับนี้อยู่แล้ว")
        root = receiver.root(f"shared:{sender_id}")
        number = _next_version(skill_id, receiver)  # counted from the receiver's own copies
        _copy(source, root / skill_id, receiver.active.parent)
        _write_manifest(root / skill_id, version=number)
        # For when the sender's account is deleted later.
        (root / SENDER_FILE).write_text(sender, encoding="utf-8")

    def shared_skills(self) -> dict[int, tuple[str, dict[str, SkillDefinition]]]:
        """What others sent this account: sender's user ID -> (name then, the skills)."""
        found = {}
        if self.folders.saved is None:
            return found
        for root in sorted(self.folders.shared.glob("*")):
            if root.name.isdecimal() and (skills := scan_skills(root)):
                name = root / SENDER_FILE
                found[int(root.name)] = (
                    name.read_text(encoding="utf-8") if name.is_file() else "?", skills
                )
        return found

    def own_tag(self, skill_id: str) -> str | None:
        """The group the account already has this skill under; None when it has no copy."""
        for source in ("active", "saved", "default"):
            if (skill := self.versions(source).get(skill_id)) is not None:
                return skill.tag
        return None

    def set_shared_tag(self, skill_id: str, source: str, tag: str) -> None:
        """Put a skill that was sent under one of this account's own groups, before it is used."""
        root = self.folders.root(source)
        if not source.startswith("shared:") or not SKILL_ID_PATTERN.match(skill_id) \
                or not (root / skill_id).is_dir():
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        _write_manifest(root / skill_id, tag=tag)

    def delete_shared(self, skill_id: str, sender_id: int) -> None:
        """Remove what was sent; a copy already in use stays."""
        if self.folders.saved is None or not SKILL_ID_PATTERN.match(skill_id):
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        shutil.rmtree(self.folders.root(f"shared:{sender_id}") / skill_id)

    async def install_skill(self, skill_id: str, source: Path, folders: SkillFolders) -> None:
        """Put a version of a skill into use for the account that owns ``folders``, replacing
        the one there. Someone else may be signed in by now; their skills stay as they are.

        The skill's server is stopped first (Windows will not empty a folder a
        running server works in); the next use starts it with the new code.
        To keep the replaced version, the user saves it first.
        """
        if folders.saved is None:
            raise ValueError("ต้องเข้าสู่ระบบก่อน")  # the system's own skills never change
        await self._stop_server(skill_id, folders)
        if not folders.active.is_dir():
            raise ValueError("บัญชีนี้ถูกลบแล้ว")
        _copy(source, folders.active / skill_id, folders.active.parent)

    async def _stop_server(self, skill_id: str, folders: SkillFolders) -> None:
        """Only the signed-in account's skills have a server running."""
        if folders == self.folders:
            runtime = self.runtimes.pop(skill_id, None)
            if runtime is not None:
                await runtime.close()

    async def delete_skill(self, skill_id: str, version: str, folders: SkillFolders) -> None:
        """Remove the account's "active" or "saved" ``version``; the other one stays."""
        if folders.saved is None or version not in ("active", "saved") \
                or not SKILL_ID_PATTERN.match(skill_id) \
                or not (folders.root(version) / skill_id).is_dir():
            raise ValueError(f"ไม่มี Skill ชื่อ {skill_id}")
        if version == "active":
            await self._stop_server(skill_id, folders)
        # Moved away first, so a file still in use cannot leave half a skill behind.
        removed = folders.active.parent / "removed"
        shutil.rmtree(removed, ignore_errors=True)
        (folders.root(version) / skill_id).rename(removed)
        shutil.rmtree(removed, ignore_errors=True)

    async def restore_skill(self, skill_id: str, source: str, folders: SkillFolders) -> None:
        """Put the account's saved version, the system's own or a shared one into use
        (``source`` as in SkillFolders.root)."""
        root = folders.root(source)
        if root is None or not SKILL_ID_PATTERN.match(skill_id) or not (root / skill_id).is_dir():
            raise ValueError(f"ไม่มี Skill {skill_id} ให้คืนค่า")
        await self.install_skill(skill_id, root / skill_id, folders)

    async def close(self) -> None:
        # Skills first, so none is left using a service that has stopped.
        for runtime in reversed(list(self.runtimes.values())):
            await runtime.close()
        for service in self.services.values():
            await service.close()
