import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Awaitable, Callable

from core.config import (
    LLAMA_SERVER_PATH,
    MODEL_DIR,
    PROJECT_ROOT,
    SERVER_HOST,
    SERVER_PORT,
    SLOT_CACHE_DIR,
    SLOT_CACHE_MAX_MB,
    SLOT_CONTEXT,
)
from core.schemas import WORKER_RESULT_SCHEMA


ToolCallback = Callable[[Any, dict[str, Any]], Awaitable[dict[str, Any]]]

START_TIMEOUT_SECONDS = 180
CHECKPOINT_STEP = 64
# Bump when the way the fixed prompt is built changes.
SLOT_CACHE_VERSION = 1
# Caches not used for this long are removed at start, for example those of
# skills that no longer exist.
SLOT_CACHE_MAX_AGE_DAYS = 30
# One cache slot per role: each keeps its own system prompt processed, so the
# next request only has to read what is new.
CHAT_SLOT = 0
WORKER_SLOT = 1


def _bind_to_parent_windows(process: subprocess.Popen) -> Any:
    """Put the server in a job that kills it when this program ends for any reason.

    Closing the terminal window or a crash skips the normal shutdown, which would
    leave llama-server running and holding the port. The returned job handle must
    stay referenced for as long as the server should live.
    """
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    if not ok or not kernel32.AssignProcessToJobObject(job, int(process._handle)):
        kernel32.CloseHandle(job)
        return None
    return job


def _die_with_parent_linux() -> None:
    """Runs in the new process before it starts: ask the kernel to stop it with us."""
    import ctypes
    import signal

    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def find_llama_server() -> Path:
    candidates: list[Path] = []
    if LLAMA_SERVER_PATH:
        path = Path(LLAMA_SERVER_PATH).expanduser()
        candidates.append(path if path.is_absolute() else PROJECT_ROOT / path)
    found = shutil.which("llama-server")
    if found:
        candidates.append(Path(found))
    local_app_data = os.getenv("LOCALAPPDATA")
    if os.name == "nt" and local_app_data:
        packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        for directory in packages.glob("ggml.llamacpp_*"):
            candidates.extend(directory.rglob("llama-server.exe"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(
        "ไม่พบ llama-server กรุณาติดตั้ง llama.cpp หรือตั้ง LLAMA_SERVER_PATH ใน .env"
    )


class LocalAI:
    """The local model behind both Chat and Worker, served by llama-server."""

    def __init__(self, model_file: str) -> None:
        if not model_file:
            raise ValueError("ตั้ง LOCAL_MODEL ใน .env เป็นชื่อไฟล์โมเดล .gguf ในโฟลเดอร์ models/")
        self.model_file = model_file
        model_path = MODEL_DIR / model_file
        if not model_path.is_file():
            raise FileNotFoundError(f"ไม่พบโมเดล: {model_path}")
        self.base_url = f"http://{SERVER_HOST}:{SERVER_PORT}"
        self.process: subprocess.Popen | None = None
        self.server_path = find_llama_server()
        self.model_path = model_path
        # Cache key of the fixed prompt currently held by the worker slot.
        self.worker_slot_key: str | None = None
        SLOT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.runtime_key = self._runtime_key()
        self._clean_slot_cache()
        self._start_server(model_path)

    def _port_in_use(self) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1.0)
            return probe.connect_ex((SERVER_HOST, SERVER_PORT)) == 0

    def _start_server(self, model_path: Path) -> None:
        if self._port_in_use():
            raise RuntimeError(f"port {SERVER_PORT} ถูกใช้งานไปแล้ว")
        command = [
            str(self.server_path),
            "-m", str(model_path),
            # CPU only, the same way it runs on the Raspberry Pi.
            "--device", "none",
            "-ngl", "0",
            "--parallel", "2",
            "--ctx-size", str(SLOT_CONTEXT * 2),
            "--host", SERVER_HOST,
            "--port", str(SERVER_PORT),
            # Thinking ends at once. "--reasoning off" let Gemma 4 start
            # thinking inside the JSON answer until it ran out of tokens.
            "--reasoning-budget", "0",
            # Hybrid models (such as Qwen3.5) can only reuse the cache from saved
            # checkpoints. The default spacing (8192 tokens) is longer than our
            # prompts, so keep checkpoints close together to reuse most of it.
            "--checkpoint-min-step", str(CHECKPOINT_STEP),
            # Models with sliding-window attention (such as LFM3) keep only the
            # last few hundred tokens in some layers, which stops the cache from
            # being reused. A full-size cache for those layers fixes that; other
            # models are not affected.
            "--swa-full",
            "--slot-save-path", str(SLOT_CACHE_DIR),
            "--jinja",
            "--no-webui",
        ]
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            preexec_fn=_die_with_parent_linux if os.name == "posix" else None,
        )
        # Kept on the object so the job lives as long as this object does.
        self._parent_job = (
            _bind_to_parent_windows(self.process) if os.name == "nt" else None
        )
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                code = self.process.returncode
                self.process = None
                raise RuntimeError(f"llama-server หยุดทำงานระหว่างเริ่มระบบ (code {code})")
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=1):
                    return
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        self._stop_server()
        raise TimeoutError(f"llama-server ใช้เวลาเริ่มระบบเกิน {START_TIMEOUT_SECONDS} วินาที")

    def _completion(self, slot: int, **options: Any) -> dict[str, Any]:
        body = {
            "temperature": 0.0,
            "top_p": 1.0,
            "max_tokens": 512,
            "cache_prompt": True,
            "id_slot": slot,
            "chat_template_kwargs": {"enable_thinking": False},
            **options,
        }
        request = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"llama-server ตอบกลับผิดพลาด ({error.code}): {detail}") from error

    @staticmethod
    def _schema_format(schema: dict[str, Any]) -> dict[str, Any]:
        return {"type": "json_schema", "json_schema": {"schema": schema}}

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=600) as response:
            return json.load(response)

    def _fixed_prefix(self, system_content: str, tools_payload: list[dict]) -> str:
        """The worker prompt as the model sees it, cut where the task text starts."""
        marker = "⁣TASK⁣"
        rendered = self._post("/apply-template", {
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": marker},
            ],
            "tools": tools_payload,
            "chat_template_kwargs": {"enable_thinking": False},
        })["prompt"]
        return rendered[: rendered.index(marker)]

    def _slot_action(self, slot: int, action: str, filename: str) -> None:
        request = urllib.request.Request(
            f"{self.base_url}/slots/{slot}?action={action}",
            data=json.dumps({"filename": filename}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            response.read()

    def _runtime_key(self) -> str:
        """Changes when the model, llama-server or cache format changes."""
        model = self.model_path.stat()
        server = self.server_path.stat()
        material = json.dumps(
            {
                "version": SLOT_CACHE_VERSION,
                "model": [self.model_path.name, model.st_size, model.st_mtime_ns],
                "server": [str(self.server_path), server.st_size, server.st_mtime_ns],
                "context": SLOT_CONTEXT,
            },
            sort_keys=True,
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _content_key(system_content: str, tools_payload: list[dict]) -> str:
        """Changes when the worker prompt, skill instructions or tools change."""
        material = json.dumps(
            {"system": system_content, "tools": tools_payload},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _cache_files() -> list[Path]:
        return list(SLOT_CACHE_DIR.glob("worker-*.bin"))

    def _clean_slot_cache(self) -> None:
        """Remove caches that can no longer be used or have piled up."""
        now = time.time()
        kept: list[Path] = []
        for path in self._cache_files():
            parts = path.stem.split("-")
            stale = len(parts) != 4 or parts[1] != self.runtime_key
            unused = now - path.stat().st_mtime > SLOT_CACHE_MAX_AGE_DAYS * 86400
            if stale or unused:
                path.unlink(missing_ok=True)
            else:
                kept.append(path)
        kept.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        total = 0
        for path in kept:
            total += path.stat().st_size
            if total > SLOT_CACHE_MAX_MB * 1024 * 1024:
                path.unlink(missing_ok=True)

    def _prepare_worker_slot(
        self, skill_ids: list[str], system_content: str, tools_payload: list[dict]
    ) -> None:
        """Load this skill set's saved prompt cache, or build and save it once."""
        skill_set = "+".join(
            sorted(re.sub(r"[^a-z0-9_]", "_", skill.lower()) for skill in skill_ids)
        )
        content = self._content_key(system_content, tools_payload)
        key = f"{self.runtime_key}-{skill_set}-{content}"
        if key == self.worker_slot_key:
            return
        filename = f"worker-{key}.bin"
        path = SLOT_CACHE_DIR / filename
        try:
            if path.is_file():
                self._slot_action(WORKER_SLOT, "restore", filename)
                # Marks it as recently used for the age and size limits.
                os.utime(path)
            else:
                # Read exactly the fixed part, up to where the task begins, then
                # save it before any task is added. Hybrid models cannot step
                # back from a loaded cache, so it must not run past that point.
                self._post("/completion", {
                    "prompt": self._fixed_prefix(system_content, tools_payload),
                    "n_predict": 0,
                    "id_slot": WORKER_SLOT,
                    "cache_prompt": True,
                })
                self._slot_action(WORKER_SLOT, "save", filename)
                # The skill set changed, so its older versions are useless now.
                for old in SLOT_CACHE_DIR.glob(f"worker-{self.runtime_key}-{skill_set}-*.bin"):
                    if old != path:
                        old.unlink(missing_ok=True)
                self._clean_slot_cache()
            self.worker_slot_key = key
        except (urllib.error.URLError, OSError, RuntimeError) as error:
            # Without the cache the worker still runs; it only reads more.
            print(f"WORKER CACHE WARNING: {error}")
            self.worker_slot_key = None

    async def warm_up(self, chat_system_prompt: str, worker_system_prompt: str) -> None:
        """Read both system prompts into their slots before the first message."""
        for slot, system_prompt in (
            (CHAT_SLOT, chat_system_prompt),
            (WORKER_SLOT, worker_system_prompt),
        ):
            await asyncio.to_thread(
                self._completion,
                slot,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "สวัสดี"},
                ],
                max_tokens=1,
            )

    async def generate_chat(self, messages, schema):
        result = await asyncio.to_thread(
            self._completion,
            CHAT_SLOT,
            messages=messages,
            max_tokens=256,
            response_format=self._schema_format(schema),
        )
        output = json.loads(result["choices"][0]["message"].get("content", ""))
        # The worker gets the user's own words, so nothing Chat would leave
        # out or mistranslate is lost on the way.
        request = messages[-1]["content"]
        skill_id = output.get("skill_id") or ""
        task = {"request": request, "skill_id": skill_id} if skill_id else None
        return {"respond": output.get("respond", ""), "task": task}

    @staticmethod
    def _coerce(value: str, schema: dict[str, Any]) -> Any:
        value = value.strip()
        if schema.get("type") == "string":
            return value
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value

    @classmethod
    def _xml_calls(cls, content: str, tools_by_name: dict[str, Any]) -> list[dict]:
        calls = []
        functions = re.compile(
            r"<tool_call>\s*<function=([^>]+)>(.*?)</function>\s*</tool_call>",
            re.DOTALL,
        )
        parameters = re.compile(r"<parameter=([^>]+)>\s*(.*?)\s*</parameter>", re.DOTALL)
        for index, match in enumerate(functions.finditer(content), 1):
            name = match.group(1).strip()
            tool = tools_by_name.get(name)
            if tool is None:
                raise RuntimeError(f"Worker requested unknown tool: {name}")
            properties = tool.input_schema.get("properties", {})
            arguments = {
                item.group(1).strip(): cls._coerce(
                    item.group(2), properties.get(item.group(1).strip(), {})
                )
                for item in parameters.finditer(match.group(2))
            }
            calls.append({"id": f"local-{index}", "function": {"name": name, "arguments": arguments}})
        return calls

    @staticmethod
    def _bare_name_call(content: str, tools_by_name: dict[str, Any]) -> list[dict]:
        """A reply that is only the name of a tool without required arguments.

        Gemma sometimes writes such a tool's name as plain text, for example
        "close_browser", instead of calling it.
        """
        name = content.strip().strip("`").removesuffix("()").strip()
        tool = tools_by_name.get(name)
        if tool is None or tool.input_schema.get("required"):
            return []
        return [{"id": "local-1", "function": {"name": name, "arguments": {}}}]

    @staticmethod
    def _tool_result_payload(output: dict[str, Any]) -> Any:
        structured = output.get("structuredContent") or output.get("structured_content")
        if structured is not None:
            if isinstance(structured, dict) and set(structured) == {"result"}:
                return structured["result"]
            return structured

        for item in output.get("content", []):
            if item.get("type") != "text":
                continue
            text = item.get("text", "")
            try:
                return json.loads(text)
            except (TypeError, json.JSONDecodeError):
                return text
        return output

    async def execute_worker(
        self, *, task, system_prompt, skill_instructions, tools, call_tool: ToolCallback,
        trace: list[dict[str, Any]] | None = None,
    ):
        """``trace`` gets every step the model takes: each tool call with its
        arguments and result, and any text it wrote instead of a call."""
        trace = [] if trace is None else trace
        tools_by_name = {tool.name: tool for tool in tools}
        tools_payload = [tool.as_openai_tool() for tool in tools]
        # Everything that is the same for every task of these skills stays in
        # the system message, so its cache can be saved and loaded per skill set.
        system_content = (
            f"{system_prompt}\n\nSelected skill instructions:\n\n{skill_instructions}"
        )
        await asyncio.to_thread(
            self._prepare_worker_slot,
            [task["skill_id"]],
            system_content,
            tools_payload,
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": (
                f"User's request (their own words): {task['request']}\n\n"
                "Complete this request now by calling the supplied tool that "
                "does it. Never answer from your own knowledge; information "
                "about the user comes only from a tool result."
            )},
        ]
        used_tool = False
        for _ in range(6):
            result = await asyncio.to_thread(
                self._completion,
                WORKER_SLOT,
                messages=messages,
                tools=tools_payload,
                # The task may not be doable with these tools, for example
                # when it names no target, so calling one is not forced.
                tool_choice="auto",
            )
            message = result["choices"][0]["message"]
            content = message.get("content") or ""
            calls = (
                message.get("tool_calls")
                or self._xml_calls(content, tools_by_name)
                or self._bare_name_call(content, tools_by_name)
            )
            if not calls:
                if content.strip():
                    trace.append({"text": content.strip()})
                break
            used_tool = True
            terminal = False
            for index, call in enumerate(calls, 1):
                call["id"] = call.get("id") or f"call-{index}"
            assistant_message = {
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["function"]["name"],
                            "arguments": call["function"]["arguments"]
                            if isinstance(call["function"]["arguments"], str)
                            else json.dumps(call["function"]["arguments"], ensure_ascii=False),
                        },
                    }
                    for call in calls
                ],
            }
            messages.append(assistant_message)
            for call in calls:
                function = call["function"]
                tool = tools_by_name.get(function["name"])
                if tool is None:
                    raise RuntimeError(f"Worker requested unknown tool: {function['name']}")
                arguments = function.get("arguments") or {}
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                output = await call_tool(tool, arguments)
                payload = self._tool_result_payload(output)
                trace.append({
                    "tool": tool.name,
                    "arguments": arguments,
                    "result": payload,
                    "error": bool(output.get("isError")),
                })
                # A tool that finished the whole task can give the spoken
                # answer itself, which saves the model's final step.
                if (
                    len(calls) == 1
                    and not tool.read_only
                    and not output.get("isError")
                    and isinstance(payload, dict)
                    and isinstance(payload.get("response"), str)
                    and payload["response"].strip()
                ):
                    return {"status": "success", "response": payload["response"].strip()}
                # A tool that only reads state prepares the next step; any
                # other tool carries out the task itself.
                terminal = terminal or not tool.read_only
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": tool.name,
                    "content": json.dumps(payload, ensure_ascii=False),
                })
            if terminal:
                break
        messages.append({"role": "user", "content": (
            "Return the final Worker JSON now. Report success only when the tool result confirms it."
        )})
        result_schema = WORKER_RESULT_SCHEMA
        if not used_tool:
            # Nothing was done, so the model must not be able to claim success.
            result_schema = json.loads(json.dumps(WORKER_RESULT_SCHEMA))
            result_schema["properties"]["status"]["enum"] = ["failed"]
        # The same tools keep the prompt's start identical to the tool rounds,
        # so the cached part is reused and only the new messages are read.
        final = await asyncio.to_thread(
            self._completion,
            WORKER_SLOT,
            messages=messages,
            tools=tools_payload,
            tool_choice="none",
            response_format=self._schema_format(result_schema),
        )
        return json.loads(final["choices"][0]["message"].get("content", ""))

    def _stop_server(self) -> None:
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    async def close(self) -> None:
        await asyncio.to_thread(self._stop_server)
