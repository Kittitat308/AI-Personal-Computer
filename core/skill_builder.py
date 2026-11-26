"""Claude CLI creates, changes and fixes skills; the system checks and installs them.

Claude works on draft copies in a temporary folder: every skill, plus the
translator's word list. When it finishes, the system checks every skill it
changed or added and the word list. Failed checks go back to Claude in the
same session, a few times at most. Drafts that pass replace the live skills
right away; nothing is installed otherwise.
"""
import ast
import asyncio
import filecmp
import importlib.util
import json
import platform
import re
import shutil
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any, Callable

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from core.config import PROMPT_DIR, SERVICE_DIR, SKILL_DIR
from core.skill_registry import (
    SERVICE_USAGE_FILE,
    SKILL_ACTION_FILE,
    SkillRegistry,
    SkillRuntime,
    scan_skills,
)


CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_EFFORT = "medium"
# Rounds in which Claude fixes what the checks found, after its first run.
FIX_ROUNDS = 2
CLAUDE_TIMEOUT_SECONDS = 20 * 60
TERMS_FILE = PROMPT_DIR / "translation_terms.txt"
BUILDER_PROMPT_FILE = PROMPT_DIR / "skill_builder.md"
TERM_LINE = re.compile(r"^[^#\s].*\s->\s*\S")
# Drafts may hold Claude's own test files; they are never installed.
IGNORED = shutil.ignore_patterns("__pycache__", "_test")
# System programs a skill may call, offered when installed.
SYSTEM_PROGRAMS = [
    "wlr-randr", "xset", "vcgencmd", "amixer", "pactl", "wpctl", "nmcli",
    "ffmpeg", "mpv", "ffplay", "espeak-ng", "libcamera-still", "rpicam-still",
]
RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "cannot", "no_change"]},
        "summary": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["status"],
}

Progress = Callable[[str], object]


def _computer_section() -> str:
    """What this computer has, read fresh for every run."""
    packages = sorted(
        {f"{dist.metadata['Name']} {dist.version}" for dist in metadata.distributions()
         if dist.metadata["Name"]},
        key=str.casefold,
    )
    found = [name for name in SYSTEM_PROGRAMS if shutil.which(name)]
    missing = [name for name in SYSTEM_PROGRAMS if name not in found]
    return (
        "## This computer (never install anything)\n\n"
        f"- System: {platform.system()} {platform.machine()}\n"
        f"- Python {platform.python_version()}. Run Python only as: `{sys.executable}`\n"
        f"- Python packages: {', '.join(packages)}\n"
        f"- System programs installed: {', '.join(found) or 'none of the usual ones'}\n"
        f"- Not installed: {', '.join(missing)}\n"
    )


def _services_section() -> str:
    guides = [
        f"### {path.parent.name}\n\n{path.read_text(encoding='utf-8').strip()}"
        for path in sorted(SERVICE_DIR.glob(f"*/{SERVICE_USAGE_FILE}"))
    ]
    return "## Services (use them; never change them)\n\n" + ("\n\n".join(guides) or "None.")


def _system_prompt() -> str:
    return "\n\n".join([
        BUILDER_PROMPT_FILE.read_text(encoding="utf-8").strip(),
        _computer_section(),
        _services_section(),
    ])


def _claude_arguments(workspace: Path) -> list[str]:
    python = sys.executable
    allowed = [
        "Read(./**)", "Edit(./**)", "Write(./**)", "Glob", "Grep",
        f"Bash({python} *)", "Bash(pip list)", "Bash(pip show *)",
        "WebSearch", "WebFetch",
    ]
    denied = [
        f"Bash({python} -m pip *)", "Bash(pip install *)", "Bash(sudo *)",
        "Bash(rm -rf *)", f"Bash({python} *{SKILL_ACTION_FILE}*)",
        f"Read({SKILL_DIR.parent}/**)",
    ]
    settings: dict[str, Any] = {}
    if platform.system() == "Linux":
        # Commands may write only inside the working folder (Linux sandbox).
        settings["sandbox"] = {"enabled": True, "autoAllowBashIfSandboxed": False}
    return [
        "--output-format", "json",
        "--model", CLAUDE_MODEL,
        "--effort", CLAUDE_EFFORT,
        # Anything not allowed below is refused; nobody is asked.
        "--permission-mode", "dontAsk",
        "--allowedTools", *allowed,
        "--disallowedTools", *denied,
        "--json-schema", json.dumps(RESULT_SCHEMA),
        *(["--settings", json.dumps(settings)] if settings else []),
    ]


async def _run_claude(workspace: Path, prompt: str, session_id: str | None) -> dict:
    """One Claude CLI run; its JSON result, including ``session_id``."""
    claude = shutil.which("claude")
    if claude is None:
        raise RuntimeError("ไม่พบโปรแกรม Claude CLI ในเครื่อง")
    command = [claude, "-p", prompt, *_claude_arguments(workspace)]
    if session_id:
        command += ["--resume", session_id]
    else:
        # A file, not an argument: the prompt is longer than a Windows
        # command line allows. It sits outside the folder Claude may edit.
        prompt_file = workspace.parent / f"{workspace.name}_prompt.md"
        prompt_file.write_text(_system_prompt(), encoding="utf-8")
        command += ["--append-system-prompt-file", str(prompt_file)]
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(workspace),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), CLAUDE_TIMEOUT_SECONDS)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        process.kill()
        await process.wait()
        raise
    try:
        return json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        detail = (stderr or stdout).decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Claude CLI failed: {detail[-500:]}") from None


def _answer(run: dict) -> dict:
    """Claude's final JSON answer from a CLI result."""
    if run.get("is_error"):
        raise RuntimeError(f"Claude CLI error: {run.get('result') or run.get('subtype')}")
    answer = run.get("structured_output")
    if not isinstance(answer, dict):
        text = str(run.get("result", "")).strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        answer = json.loads(match.group(0)) if match else {}
    if answer.get("status") not in RESULT_SCHEMA["properties"]["status"]["enum"]:
        raise RuntimeError(f"Claude gave no result: {run.get('result')!r:.300}")
    return answer


def _changed_skills(drafts: Path) -> tuple[list[str], list[str]]:
    """Skills that differ from the live ones, and live skills missing from drafts."""
    live = {path.name for path in SKILL_DIR.iterdir() if path.is_dir()}
    draft = {path.name for path in drafts.iterdir() if path.is_dir()}

    def differs(a: Path, b: Path) -> bool:
        compare = filecmp.dircmp(a, b, ignore=["__pycache__", "_test"])
        if compare.left_only or compare.right_only or compare.funny_files:
            return True
        _, mismatch, errors = filecmp.cmpfiles(a, b, compare.common_files, shallow=False)
        return bool(mismatch or errors) or any(
            differs(a / name, b / name) for name in compare.common_dirs
        )

    changed = sorted(name for name in draft if name not in live or differs(SKILL_DIR / name, drafts / name))
    return changed, sorted(live - draft)


def _missing_imports(directory: Path) -> list[str]:
    """Top-level imports in the skill's code that are not on this computer."""
    local = {path.stem for path in directory.glob("*.py")}
    missing = set()
    for path in directory.rglob("*.py"):
        if "_test" in path.parts or "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top not in local and importlib.util.find_spec(top) is None:
                    missing.add(top)
    return sorted(missing)


async def _check_tools(registry: SkillRegistry, definition) -> str | None:
    """Start the draft's server and list its tools; a problem, or None."""
    runtime = SkillRuntime(definition)
    try:
        environment = {**registry.user_env, **await registry._service_addresses(definition)}
        await runtime.start(environment)
        async with streamable_http_client(runtime.url) as transport:
            async with ClientSession(transport[0], transport[1]) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
        if not tools:
            return "server.py has no tools"
        named = {tool.name for tool in tools}
        if not any(f"`{name}`" in definition.instructions for name in named):
            return f"skill.md names none of the tools: {', '.join(sorted(named))}"
        return None
    except Exception as error:
        return f"server.py does not start: {error}"
    finally:
        await runtime.close()


def _check_terms(original: list[str], draft: list[str]) -> tuple[list[str], list[str]]:
    """Added word-list lines, and problems (changed or removed lines, bad format)."""
    problems = [f"removed or changed line: {line}" for line in original
                if line.strip() and line not in draft]
    known = set(original)
    added = [line for line in draft if line.strip() and line not in known]
    problems += [f"wrong format: {line}" for line in added
                 if not line.lstrip().startswith("#") and not TERM_LINE.match(line)]
    return added, problems


async def _check(registry: SkillRegistry, workspace: Path, original_terms: list[str]):
    """Problems found in the drafts, the skills to install, and new word-list lines."""
    drafts = workspace / "skills"
    changed, removed = _changed_skills(drafts)
    problems = [f"skill {name} was deleted; never delete a skill" for name in removed]
    found = scan_skills(drafts)
    for name in changed:
        definition = found.get(name)
        if definition is None:
            problems.append(f"skill {name}: not a usable skill (check its files and skill.json)")
            continue
        missing = _missing_imports(definition.directory)
        if missing:
            problems.append(f"skill {name}: imports packages that are not installed: {', '.join(missing)}")
            continue
        try:
            for path in definition.directory.rglob("*.py"):
                if "_test" not in path.parts:
                    compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError as error:
            problems.append(f"skill {name}: {error}")
            continue
        if definition.type == "worker":
            problem = await _check_tools(registry, definition)
            if problem:
                problems.append(f"skill {name}: {problem}")
    terms = (workspace / TERMS_FILE.name).read_text(encoding="utf-8").splitlines()
    added_terms, term_problems = _check_terms(original_terms, terms)
    problems += [f"{TERMS_FILE.name}: {problem}" for problem in term_problems]
    return problems, changed, added_terms


async def build_skills(
    registry: SkillRegistry,
    request: str,
    install_lock: asyncio.Lock,
    progress: Progress | None = None,
) -> dict:
    """Run Claude on ``request`` and install what passes the checks.

    Returns ``{"status", "message", "installed"}``: status is Claude's (done,
    no_change, cannot) or "failed"; message is one Thai sentence for the user.
    ``install_lock`` is held while skills are replaced, so no task uses a skill
    half way through.
    """
    workspace = Path(tempfile.mkdtemp(prefix="ai_pc_skill_builder_"))
    try:
        shutil.copytree(SKILL_DIR, workspace / "skills", ignore=IGNORED)
        original_terms = TERMS_FILE.read_text(encoding="utf-8").splitlines()
        shutil.copy2(TERMS_FILE, workspace / TERMS_FILE.name)

        prompt, session_id = request, None
        for round_number in range(FIX_ROUNDS + 1):
            run = await _run_claude(workspace, prompt, session_id)
            session_id = run.get("session_id") or session_id
            answer = _answer(run)
            if answer["status"] != "done":
                # Nothing is installed for no_change or cannot.
                return {"status": answer["status"],
                        "message": answer.get("reason") or answer.get("summary") or "",
                        "installed": []}
            problems, changed, added_terms = await _check(registry, workspace, original_terms)
            if not problems:
                break
            if progress:
                progress("กำลังให้ Claude แก้สิ่งที่ตรวจไม่ผ่าน")
            prompt = (
                "The system checked your drafts and found these problems. Fix them, "
                "then reply with the JSON object again:\n- " + "\n- ".join(problems)
            )
        else:
            return {"status": "failed",
                    "message": "แก้ skill ไม่สำเร็จ ยังใช้ skill เดิมอยู่ครับ",
                    "installed": [], "problems": problems}

        created = [name for name in changed if not (SKILL_DIR / name).is_dir()]
        async with install_lock:
            for name in changed:
                await registry.install_skill(name, workspace / "skills" / name)
            if added_terms:
                # Appended to the current file, so the user's own edits since
                # the copy was made are kept.
                current = TERMS_FILE.read_text(encoding="utf-8")
                separator = "" if current.endswith("\n") or not current else "\n"
                TERMS_FILE.write_text(current + separator + "\n".join(added_terms) + "\n",
                                      encoding="utf-8")
        return {"status": "done", "message": answer.get("summary", ""), "installed": changed,
                "created": created, "added_terms": added_terms}
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
        (workspace.parent / f"{workspace.name}_prompt.md").unlink(missing_ok=True)
