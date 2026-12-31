"""Chat and Worker on LiteRT-LM's Session API (Gemma 4 E2B, in this process).

Choices with a fixed set of answers (which skill, call a tool or answer, which
tool) are made by scoring the possible next tokens; only tool arguments and
Thai answers are generated. Every prompt part that does not change is read
once into a cached session, and each request continues a clone of it.

With history on, Chat keeps a running session of the conversation, including the
data that read-only skills returned, and saves each finished turn in the
background while the answer is spoken. When its context is full, a new session
starts from the prompt and the newest turns, and the older ones are forgotten.
A Worker keeps its session while its skill is used again; a KEEP_SESSION_SKILLS
session is parked rather than closed.

The system is ready once Chat's prompt is read: conversation and action skills
work from then on. The Workers' prompts are read afterwards in short pieces,
only while no request runs; a request for a Worker not ready yet reads the rest.
When a skill changes, Chat's new prompt is read the same way while the old one still
answers, and takes its place once it is read.
"""
import asyncio
import json
import re
import threading
import time
from contextlib import asynccontextmanager
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Awaitable, Callable

import litert_lm as L

from core.config import (
    AI_THREADS,
    CHAT_HISTORY,
    CHAT_KEEP_TOKENS,
    HISTORY_TURNS,
    KEEP_SESSION_SKILLS,
    MAX_TOKENS,
    MODEL_DIR,
    PROMPT_DIR,
    RAW_DATA_SKILLS,
    WORKER_HISTORY_TURNS,
)
from core.user_prompts import CHAT_RULES, WORKER_RULES

ToolCallback = Callable[[Any, dict[str, Any]], Awaitable[dict[str, Any]]]

MAX_ROUNDS = 6
Q = '<|"|>'  # Gemma's string quote inside tool calls
USER_PART = "<|turn>user\n{text}<turn|>\n<|turn>model\n"
TURN_END = "<turn|>\n"
CHAT_PREFIX = '{"skill_id":'
# One read over 1024 tokens keeps about 0.55 GB more memory for good, so long
# text is read in parts under this many tokens.
READ_LIMIT = 900
# The same limit for reading in the background: a request waits for the piece being read.
BACKGROUND_READ_LIMIT = 128
# Quiet seconds after a request before background reading goes on (its answer's speech
# is being made then).
QUIET_SECONDS = 3
# Characters of a tool result kept in history, and of a reply a Worker reads (Chat reads all of it).
RESULT_CHARS = 1500
REPLY_CHARS = 200
# Most a Worker may write as one answer. Answers end at their closing quote, so short
# ones stay short; the cap only stops an answer that never ends.
WORKER_ANSWER_TOKENS = 300
# Tokens kept free in Chat's session for one more turn (its tool data is clipped to
# RESULT_CHARS), and in a Worker session for one more full tool result: a real Gmail
# read is up to 3 emails of 2,000 characters, about 3,000 tokens.
NEXT_TURN_ROOM = 1500
WORKER_TURN_ROOM = 3500
FAILED_RESPONSE = "ทำคำสั่งไม่สำเร็จครับ"


class _Declaration(L.Tool):
    """Only used to have LiteRT-LM render a tool declaration in Gemma's format."""

    def __init__(self, tool):
        self.tool = tool

    def get_tool_description(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.tool.name, "description": self.tool.description,
                                                 "parameters": self.tool.input_schema}}

    def execute(self, param):
        raise RuntimeError("not called")


def parse_arguments(text: str) -> dict[str, Any]:
    """Gemma's tool-call arguments, such as period:<|"|>today<|"|>,count:3, as a dict."""
    out: dict[str, Any] = {}
    i = 0
    while i < len(text):
        match = re.match(r"\s*,?\s*([A-Za-z_][A-Za-z0-9_]*)\s*:", text[i:])
        if not match:
            break
        key = match.group(1)
        i += match.end()
        if text.startswith(Q, i):
            end = text.index(Q, i + len(Q))
            out[key] = text[i + len(Q):end]
            i = end + len(Q)
        else:
            value = re.match(r"[^,}]*", text[i:]).group(0).strip()
            i += len(value)
            try:
                out[key] = json.loads(value) if value else None
            except json.JSONDecodeError:
                out[key] = value  # an unquoted word such as latest; check_arguments decides
    return out


def check_arguments(arguments: dict[str, Any], schema: dict[str, Any]) -> str | None:
    """A problem with the arguments, or None."""
    properties = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in arguments:
            return f"missing {name}"
    # Arguments the tool does not have are left out, as an MCP server would ignore them.
    for name in [n for n in arguments if n not in properties]:
        del arguments[name]
    for name, value in arguments.items():
        spec = properties[name]
        allowed = spec.get("enum")
        if allowed and value not in allowed:
            return f"{name} must be one of {allowed}"
        kind = spec.get("type")
        if kind == "boolean" and isinstance(value, str):
            arguments[name] = value.lower() == "true"
        if kind == "string" and not isinstance(value, str):
            arguments[name] = str(value)
    return None


def tool_payload(output: dict[str, Any]) -> Any:
    structured = output.get("structuredContent") or output.get("structured_content")
    if structured is not None:
        return structured["result"] if isinstance(structured, dict) and set(structured) == {"result"} else structured
    for item in output.get("content", []):
        if item.get("type") == "text":
            try:
                return json.loads(item.get("text", ""))
            except (TypeError, json.JSONDecodeError):
                return item.get("text", "")
    return output


def render_value(value: Any) -> str:
    """A tool result in Gemma's object syntax (keys bare, strings in <|"|>)."""
    if isinstance(value, dict):
        return "{" + ",".join(f"{k}:{render_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(render_value(v) for v in value) + "]"
    if isinstance(value, str):
        return f"{Q}{value}{Q}"
    return json.dumps(value)


def clip(text: str, limit: int = REPLY_CHARS) -> str:
    return text[:limit]


class LazySession:
    """A session whose new text is queued and read in one call right before the
    model must score or generate: every read costs a fixed minimum."""

    def __init__(self, session, split):
        self.session = session
        self.split = split  # text -> parts each under READ_LIMIT tokens
        self.pending: list[str] = []
        self.chars = 0  # everything read or generated, to tell when it is nearly full

    def add(self, text: str) -> None:
        if text:
            self.pending.append(text)

    def flush(self) -> None:
        if self.pending:
            text = "".join(self.pending)
            for part in self.split(text):  # a long tool result is read in parts (memory)
                self.session.run_prefill([part])
            self.pending = []
            self.chars += len(text)

    def score(self, heads: list[str]) -> list[float]:
        self.flush()
        probe = self.session.clone()  # a session cannot read again after scoring
        scores = probe.run_text_scoring(heads).scores
        probe.close()
        return scores

    def decode(self) -> str:
        self.flush()
        text = self.session.run_decode().texts[0]
        self.chars += len(text)
        return text

    def nearly_full(self, prompt_tokens: int, extra: str = "") -> bool:
        """Too full for `extra` (text still to be read) plus one more long tool result.
        About two characters of Thai text per token."""
        used = prompt_tokens + (self.chars + sum(map(len, self.pending)) + len(extra)) / 2
        return used + WORKER_TURN_ROOM > MAX_TOKENS

    def close(self) -> None:
        self.session.close()


class LiteRTAI:
    def __init__(self, model_file: str, registry) -> None:
        self.model_file = model_file
        self.registry = registry
        self.engine: L.Engine | None = None
        self.chat_rules = (PROMPT_DIR / "chat_rules.md").read_text(encoding="utf-8").strip()
        self.chat_base_prompt = (PROMPT_DIR / "chat.md").read_text(encoding="utf-8").strip()
        self.worker_prompt = (PROMPT_DIR / "worker.md").read_text(encoding="utf-8").strip()
        self.skills: dict[str, str] = {}
        self.examples: dict[str, tuple[str, ...]] = {}
        self.notes = ""  # the user's own system prompts that are on
        self.chat_base = None
        self.chat_built = None  # the skills, examples and notes chat_base was made from
        self.user_changed = False  # chat_base may still hold the last user's notes
        self.chat_draft: dict[str, Any] | None = None  # its replacement, while it is being read
        # Chat's prompt up to the user's notes, which come last: switching a note on or off
        # reads only the notes into a copy of this, not everything again.
        self.chat_plain: dict[str, Any] | None = None
        self.choice_tokens: dict[str, list[str]] = {}
        # skill -> (session, tools, prompt tokens, the skill's code version when it was made)
        self.bases: dict[str, tuple[Any, list, int, Any]] = {}
        # skill -> a copy of its base that has also read ``worker_notes``, made on first use.
        self.noted_bases: dict[str, Any] = {}
        self.worker_notes = ""
        # The start every Worker's prompt shares, read once: each Worker continues a copy.
        self.worker_start = (f"<|turn>system\n{self.worker_prompt}\n\n"
                             "Selected skill instructions:\n\n")
        self.shared: dict[str, Any] | None = None  # its session, and the text still to read
        self.unfinished: dict[str, dict[str, Any]] = {}  # skill -> a base not fully read yet
        # Held while a Worker's prompt is read; background reading stops between pieces
        # while ``requests`` counts any.
        self.base_lock = asyncio.Lock()
        self.requests = 0
        self.last_request = 0.0
        self.closing = False
        self.preparing: asyncio.Task | None = None
        self.broken: dict[str, Any] = {}  # skill -> the version whose prompt could not be made
        # History mode.
        self.history: list[dict[str, Any]] = []
        self.conv: dict[str, Any] | None = None  # Chat's running session (see _open_conv)
        self.turn_count = 0  # turns recorded so far (each history entry keeps its number "n")
        self.cuts = 0  # how many times older turns were dropped from the history
        self.room_stop = threading.Event()  # set to give up the new session being made
        self.room_job: asyncio.Future | None = None
        self.chat_prompt_tokens = 0
        self.active: dict[str, Any] = {"skill": None, "session": None, "turns": 0}
        self.kept: dict[str, dict[str, Any]] = {}
        self.background = ThreadPoolExecutor(1)
        # Chat runs in worker threads; a request stopped half way leaves its thread running,
        # so the next request's Chat waits for it instead of using the model at the same time.
        self.chat_lock = threading.RLock()
        self.pending_save: Future | None = None

    # ---- start and prompts ----

    def _session(self, max_output_tokens: int):
        return self.engine.create_session(apply_prompt_template=False,
                                          sampler_config=L.SamplerConfig(temperature=0.0, top_k=1),
                                          max_output_tokens=max_output_tokens)

    def _parts(self, text: str) -> list[str]:
        """The text as it is when short; otherwise cut after a space, comma or line break into
        parts under READ_LIMIT tokens, so one read never goes over 1024 tokens."""
        if len(self.engine.tokenize(text)) <= READ_LIMIT:
            return [text]
        parts, chunk = [], ""
        for piece in re.split(r"(?<=[ ,\n])", text):
            if chunk and len(self.engine.tokenize(chunk + piece)) > READ_LIMIT:
                parts.append(chunk)
                chunk = piece
            else:
                chunk += piece
        if chunk:
            parts.append(chunk)
        return parts

    def _read_in_parts(self, session, text: str) -> None:
        """Paragraphs grouped into reads under READ_LIMIT tokens."""
        chunk = ""
        for paragraph in text.split("\n\n"):
            joined = f"{chunk}\n\n{paragraph}" if chunk else paragraph
            if chunk and len(self.engine.tokenize(joined)) > READ_LIMIT:
                session.run_prefill([chunk + "\n\n"])
                chunk = paragraph
            else:
                chunk = joined
        if chunk:
            session.run_prefill([chunk])

    def _load(self) -> None:
        path = MODEL_DIR / self.model_file
        if not path.is_file():
            raise FileNotFoundError(f"ไม่พบโมเดล {path}")
        self.engine = L.Engine(str(path), L.Backend.CPU(thread_count=AI_THREADS),
                               max_num_tokens=MAX_TOKENS, cache_dir=str(path.parent))

    def _open_chat(self) -> dict[str, Any]:
        """Chat's prompt for the skills now on, still to be read, without the user's notes."""
        skills, examples = dict(self.skills), dict(self.examples)
        catalog = "\n".join(f"- `{k}`: {v}" for k, v in skills.items()) or "- No skills are currently available."
        lines = "\n\n".join(f'User: {text}\n{{"skill_id": "{skill}", "respond": ""}}'
                            for skill, texts in examples.items() for text in texts)
        system = (self.chat_base_prompt
                  + "\n\n## Runtime output contract\n\nReturn exactly one JSON object with `skill_id` and `respond`. "
                    "For conversation, return an empty `skill_id`. For an action, return the one skill ID that does it."
                  + "\n\n## Available skills\n\n" + catalog
                  + ("\n\n## Skill examples\n\n" + lines if lines else "")
                  + "\n\n" + self.chat_rules)
        text = f"<|turn>system\n{system}"
        return {"key": (skills, examples), "session": self._session(120), "rest": text,
                "tokens": len(self.engine.tokenize(text))}

    def _read_chat(self, limit: int | None) -> None:
        """One step in making Chat's prompt for the skills now on (all of it when limit is
        None). Once read, it replaces the one in use and the conversation is read into it."""
        with self.chat_lock:
            key = self._chat_key()
            draft = self.chat_draft
            if draft is not None and draft["key"] not in (key, key[:2]):
                self._close_draft()  # the skills or notes changed again meanwhile
                draft = self.chat_draft = None
            if draft is None:
                plain = self.chat_plain
                if plain is None or plain["key"] != key[:2]:
                    draft = self._open_chat()
                else:
                    end = self._notes_part(CHAT_RULES) + TURN_END
                    draft = {"key": key, "session": plain["session"].clone(), "rest": end,
                             "tokens": plain["tokens"] + len(self.engine.tokenize(end))}
                self.chat_draft = draft
            if draft["rest"]:
                self._read_some(draft, limit)
                if draft["rest"]:
                    return
            if len(draft["key"]) == 2:
                if self.chat_plain is not None:
                    self.chat_plain["session"].close()
                self.chat_plain, self.chat_draft = draft, None
                if limit is None:
                    self._read_chat(None)  # now the notes
                return
            # The conversation is read into it too, while the old session still answers.
            conv = draft.get("conv")
            if CHAT_HISTORY and self.history:
                if conv is not None and conv["cuts"] != self.cuts:
                    conv["session"].close()  # older turns were dropped meanwhile
                    conv = None
                if conv is None:
                    conv = draft["conv"] = self._open_conv(draft["session"], draft["tokens"])
                while self._read_turns(conv, limit or READ_LIMIT):
                    if limit is not None:
                        return
            elif conv is not None:
                conv["session"].close()
                conv = None
            if self.chat_base is not None:
                self.chat_base.close()
            self.chat_base, self.chat_prompt_tokens = draft["session"], draft["tokens"]
            self.chat_built, self.chat_draft = draft["key"], None
            self.user_changed = False
            self.choice_tokens = {c: [self.engine.detokenize([i]) for i in self.engine.tokenize(f' "{c}", "respond": "')]
                                  for c in [*sorted(draft["key"][0]), ""]}
            self._use_conv(conv)

    def _close_draft(self) -> None:
        if self.chat_draft is not None:
            if self.chat_draft.get("conv"):
                self.chat_draft["conv"]["session"].close()
            self.chat_draft["session"].close()
            self.chat_draft = None

    def _notes_part(self, rules: str) -> str:
        return f"\n\n{rules}{self.notes}" if self.notes else ""

    def _chat_key(self):
        return self.skills, self.examples, self.notes

    def _chat_current(self) -> bool:
        return self.chat_built == self._chat_key()

    async def start(self, skills: dict[str, str], examples: dict[str, tuple[str, ...]]) -> None:
        self.skills, self.examples = skills, examples
        await asyncio.to_thread(self._load)
        await asyncio.to_thread(self._read_chat, None)
        await asyncio.to_thread(self._warm_up)
        self.preparing = asyncio.create_task(self._prepare())

    def _warm_up(self) -> None:
        """The first read, score and generation are each slower (1.5-2.6 s measured), so one of
        each runs at start on copies of the cached session, which are then thrown away: nothing
        reaches the history or the session requests use. Workers gain from it too."""
        probe = self.chat_base.clone()
        probe.run_prefill([USER_PART.format(text="สวัสดีครับ") + CHAT_PREFIX])
        scorer = probe.clone()
        scorer.run_text_scoring([" ", "ส"])
        scorer.close()
        # Like a real reply: the chosen text is read, then the answer generated.
        probe.run_prefill([' "", "respond": "'])
        probe.run_decode()
        probe.close()

    @asynccontextmanager
    async def _request(self):
        """Around everything a request does with the model: background reading stops, and the
        piece being read is finished first, so the two never use the model together."""
        self.requests += 1
        try:
            async with self.base_lock:
                pass
            yield
        finally:
            self.requests -= 1
            self.last_request = time.monotonic()

    def _idle(self) -> bool:
        return (not self.requests and time.monotonic() - self.last_request >= QUIET_SECONDS
                and (self.pending_save is None or self.pending_save.done()))

    def _unread_workers(self) -> list[str]:
        """Skills whose Worker prompt is still to be read, the shortest first."""
        todo = [skill_id for skill_id in self.skills
                if skill_id not in self.bases and self._has_worker(skill_id)
                and self.broken.get(skill_id) != self._base_key(skill_id)]
        return sorted(todo, key=lambda skill_id: len(self._base_key(skill_id)[2] or ""))

    async def _prepare(self) -> None:
        """Reads in the background whatever is not read yet: Chat's new prompt after a skill
        changed, then the Workers' prompts."""
        # Together, as each server takes seconds to start; a failure is met again below.
        await asyncio.gather(*(self.registry.start_runtimes(self.registry.resolve([skill_id]))
                               for skill_id in self._unread_workers()), return_exceptions=True)
        failures: dict[str, int] = {}
        while not self.closing and self._something_to_read():
            if not self._idle():
                await asyncio.sleep(0.2)
                continue
            async with self.base_lock:
                if self.requests:
                    continue
                if not self._chat_current():
                    await asyncio.to_thread(self._read_chat, BACKGROUND_READ_LIMIT)
                    continue
                skill_id = self._unread_workers()[0]
                try:
                    await self._read_base(skill_id, BACKGROUND_READ_LIMIT)
                except Exception as error:
                    # Tried once more (signing in restarts the servers). One broken skill must
                    # not stop the others, and it is tried again on its next request.
                    failures[skill_id] = failures.get(skill_id, 0) + 1
                    if failures[skill_id] == 2:
                        if skill_id in self.registry.definitions:
                            self.broken[skill_id] = self._base_key(skill_id)
                        print(f"Skill {skill_id} ยังใช้งานไม่ได้: {error}", flush=True)

    async def update_skills(self, skills: dict[str, str], examples: dict[str, tuple[str, ...]]) -> None:
        """A skill was added, changed, removed, or switched on or off. Chat's prompt lists every
        skill, so a new one is read in the background; a Worker's cached prompt is dropped only
        for a skill that is gone or whose code or instructions changed."""
        self.skills, self.examples = skills, examples
        if self.preparing is None:
            return  # still starting; start() goes on to read what differs
        async with self.base_lock:
            for skill_id in list(self.bases):
                if self._base_key(skill_id) != self.bases[skill_id][3]:
                    self._drop_worker(skill_id)
        self._prepare_more()

    def _something_to_read(self) -> bool:
        return not self._chat_current() or bool(self._unread_workers())

    def _prepare_more(self) -> None:
        if (self.preparing is not None and self.preparing.done() and not self.closing
                and self._something_to_read()):
            self.preparing = asyncio.create_task(self._prepare())

    async def wait_until_read(self, skill_ids: list[str]) -> None:
        """Returns once Chat knows the skills now on and the Workers of these skills are ready
        (or could not be made)."""
        while not self.preparing.done() and (
                not self._chat_current() or set(skill_ids) & set(self._unread_workers())):
            await asyncio.sleep(0.2)

    def _has_worker(self, skill_id: str) -> bool:
        """An action skill runs its action.py with no worker, so it has no cached prompt."""
        definition = self.registry.definitions.get(skill_id)
        return definition is not None and getattr(definition, "type", "worker") != "action"

    async def reset_history(self) -> None:
        """Forgets the conversation (another user signed in): Chat's session, every Worker
        session and the history. The cached prompts stay."""
        self.room_stop.set()
        async with self._request():
            await self.wait_for_save()
            if self.room_job is not None:
                await asyncio.wait({self.room_job})  # it stops within a few turns' reading
            self._forget_chat()
            if self.active["session"] is not None:
                self.active["session"].close()
            self.active.update(skill=None, session=None, turns=0)
            for entry in self.kept.values():
                entry["session"].close()
            self.kept.clear()

    def _close_chat(self) -> None:
        with self.chat_lock:  # after a new session that was stopped has let go
            self._close_draft()
            self._use_conv(None)

    def _forget_chat(self) -> None:
        # A stopped request may still be in Chat, but on its own copy of the session.
        self.history = []
        self.cuts += 1
        self.user_changed = True
        self._use_conv(None)

    def _base_key(self, skill_id: str):
        """What a Worker's cached prompt was made from: the skill's code and its skill.md (read
        fresh each time, so an edited skill.md is used from the next request on)."""
        definition = self.registry.definitions.get(skill_id)
        if definition is None:
            return None
        try:
            instructions = definition.instructions
        except OSError:
            instructions = None
        return definition.code_version, definition.uses, instructions

    def _drop_worker(self, skill_id: str) -> None:
        self.bases.pop(skill_id)[0].close()
        if skill_id in self.noted_bases:
            self.noted_bases.pop(skill_id).close()
        if self.active["skill"] == skill_id:
            self.active["session"].close()
            self.active.update(skill=None, session=None, turns=0)
        entry = self.kept.pop(skill_id, None)
        if entry:
            entry["session"].close()

    async def _worker_base(self, skill_id: str):
        """A skill's cached prompt, read now if the background has not finished it, and the
        text that still has to follow it."""
        async with self.base_lock:
            while not await self._read_base(skill_id, None):
                pass
            session, tools, tokens, _ = self.bases[skill_id]
            if not self.notes:
                return session, tools, tokens, TURN_END
            if skill_id not in self.noted_bases:
                noted = {"session": session.clone(), "rest": self._notes_part(WORKER_RULES) + TURN_END}
                await asyncio.to_thread(self._read_some, noted, None)
                self.noted_bases[skill_id] = noted["session"]
            return self.noted_bases[skill_id], tools, tokens + len(self.engine.tokenize(self.notes)) + 80, ""

    def _forget_old_notes(self) -> None:
        """The user changed what is on: no Worker may go on with what it read before."""
        if self.worker_notes == self.notes:
            return
        self.worker_notes = self.notes
        for session in [*self.noted_bases.values(), *(entry["session"] for entry in self.kept.values()),
                        *([self.active["session"]] if self.active["session"] is not None else [])]:
            session.close()
        self.noted_bases.clear()
        self.kept.clear()
        self.active.update(skill=None, session=None, turns=0)

    async def _read_base(self, skill_id: str, limit: int | None) -> bool:
        """One step in making a skill's cached prompt (all that is left when limit is None);
        True once it is ready. Called with base_lock held."""
        key = self._base_key(skill_id)
        if skill_id in self.bases:
            if self.bases[skill_id][3] == key:
                return True
            self._drop_worker(skill_id)  # skill.md or the code changed: make it again
        if self.shared is None:
            self.shared = {"session": self._session(WORKER_ANSWER_TOKENS), "rest": self.worker_start}
        if self.shared["rest"]:
            await asyncio.to_thread(self._read_some, self.shared, limit)
            return False
        base = self.unfinished.get(skill_id)
        if base is not None and base["key"] != key:
            self.unfinished.pop(skill_id)["session"].close()
            base = None
        if base is None:
            self.unfinished[skill_id] = await self._open_base(skill_id, key)
            return False
        await asyncio.to_thread(self._read_some, base, limit)
        if base["rest"]:
            return False
        del self.unfinished[skill_id]
        self.bases[skill_id] = (base["session"], base["tools"], base["tokens"], key)
        return True

    async def _open_base(self, skill_id: str, key) -> dict[str, Any]:
        """A skill's prompt with its tools, to be read into a copy of the shared start."""
        definitions = self.registry.resolve([skill_id])
        await self.registry.start_runtimes(definitions)
        tools = await self.registry.list_tools(definitions)
        if not tools:
            raise RuntimeError("The selected skill has no tools")
        system = (f"{self.worker_prompt}\n\nSelected skill instructions:\n\n"
                  f"## Skill: {skill_id}\n\n{key[2]}")

        def build():
            # LiteRT-LM renders the declarations; the system turn is everything before the user turn.
            renderer = self.engine.create_conversation(
                system_message=system, tools=[_Declaration(t) for t in tools],
                thinking_config=L.ThinkingConfig(enable_thinking=False), automatic_tool_calling=False)
            system_turn = renderer.render_message_to_string("X").split("<|turn>user", 1)[0]
            renderer.close()
            # Left open, so the user's notes can still follow (see _worker_base).
            system_turn = system_turn.removesuffix(TURN_END)
            if system_turn.startswith(self.worker_start):
                session, rest = self.shared["session"].clone(), system_turn[len(self.worker_start):]
            else:
                session, rest = self._session(WORKER_ANSWER_TOKENS), system_turn
            return {"session": session, "rest": rest, "tools": tools, "key": key,
                    "tokens": len(self.engine.tokenize(system_turn))}

        return await asyncio.to_thread(build)

    def _read_some(self, base: dict[str, Any], limit: int | None) -> None:
        """Reads whole lines of base["rest"] up to ``limit`` tokens (at least one line), or all."""
        if limit is None:
            self._read_in_parts(base["session"], base["rest"])
            base["rest"] = ""
            return
        piece = ""
        for line in re.split(r"(?<=\n)(?=[^\n])", base["rest"]):
            if piece and len(self.engine.tokenize(piece + line)) > limit:
                break
            piece += line
        base["session"].run_prefill([piece])
        base["rest"] = base["rest"][len(piece):]

    # ---- Chat ----

    def _chat_turn_text(self, turn: dict, with_data: bool = True) -> str:
        data = ""
        if with_data and turn["skill"] in RAW_DATA_SKILLS and turn["result"] is not None:
            data = (f"{turn['skill']} read (answer from this if it contains the answer; otherwise choose "
                    f"{turn['skill']}): " + json.dumps(turn["result"], ensure_ascii=False)[:RESULT_CHARS] + "\n")
        reply = json.dumps({"skill_id": turn["skill"], "respond": turn["reply"].replace('"', "'")},
                           ensure_ascii=False)
        return USER_PART.format(text=turn["user"]) + data + reply + "<turn|>\n"

    def context_usage(self) -> tuple[int, int]:
        """Tokens in Chat's context (its prompt and the conversation) and the most it holds;
        (0, 0) before the prompt is read."""
        conv = self.conv
        if not self.chat_prompt_tokens:
            return 0, 0
        return (conv["tokens"] if conv else self.chat_prompt_tokens), MAX_TOKENS

    def _count(self, text: str) -> int:
        return len(self.engine.tokenize(text))

    def _recent(self, turns: list[dict], room: int) -> list[dict]:
        """The newest of these turns that fit in ``room`` tokens, each one whole. A newest turn
        that is too long by itself is kept with its reply shortened and without its data."""
        first, seen = len(turns), set()  # only each skill's newest data is read
        while first:
            turn = turns[first - 1]
            room -= self._count(self._chat_turn_text(turn, turn["skill"] not in seen))
            if room < 0:
                break
            seen.add(turn["skill"])
            first -= 1
        if turns and first == len(turns):
            short = {**turns[-1], "reply": clip(turns[-1]["reply"]), "result": None}
            if self._count(self._chat_turn_text(short)) <= room + self._count(self._chat_turn_text(turns[-1])):
                return [short]
        return turns[first:]

    def _open_conv(self, base, tokens: int, history: list[dict] | None = None) -> dict[str, Any]:
        """A running session that has read Chat's prompt (``base``). _read_turns() then reads
        the turns after number ``last`` into it."""
        turns = list(self.history if history is None else history)
        fits = self._recent(turns, MAX_TOKENS - tokens - NEXT_TURN_ROOM // 3)
        return {"session": base.clone(), "tokens": tokens, "cuts": self.cuts,
                "last": fits[0]["n"] - 1 if fits else self.turn_count}

    def _read_turns(self, conv: dict, limit: int, history: list[dict] | None = None) -> bool:
        """Reads the next turns, up to ``limit`` tokens (at least one turn); False when there are
        none. Only each skill's newest data is read: an older result is out of date."""
        turns = list(self.history if history is None else history)
        newest = {turn["skill"]: turn["n"] for turn in turns}
        chunk, size = "", 0
        for turn in turns:
            if turn["n"] <= conv["last"]:
                continue
            text = self._chat_turn_text(turn, newest[turn["skill"]] == turn["n"])
            tokens = self._count(text)
            if chunk and size + tokens > limit:
                break
            chunk, size = chunk + text, size + tokens
            last = turn["n"]
        if not chunk:
            return False
        for part in self._parts(chunk):
            conv["session"].run_prefill([part])
        conv["last"] = last
        conv["tokens"] += size
        return True

    def _use_conv(self, conv: dict | None) -> None:
        old, self.conv = self.conv, conv
        if old is not None:
            old["session"].close()

    def _rebuild_chat(self) -> None:
        with self.chat_lock:
            self._use_conv(None)
            conv = self._open_conv(self.chat_base, self.chat_prompt_tokens)
            while self._read_turns(conv, READ_LIMIT):
                pass
            self._use_conv(conv)

    def _save_turn(self) -> None:
        """Adds the newest turn to Chat's running session (run in the background)."""
        with self.chat_lock:
            if self.conv is None:
                self._rebuild_chat()
            elif self.conv["tokens"] + self._count(self._chat_turn_text(self.history[-1])) > MAX_TOKENS:
                self._start_over("", threading.Event())  # a very long turn
            else:
                self._read_turns(self.conv, READ_LIMIT)

    # ---- a full context ----

    def needs_room(self, message: str = "") -> bool:
        """Too little of Chat's context is left for this request, or for an ordinary next one."""
        if not CHAT_HISTORY or not self.history or self.conv is None:
            return False
        return self.conv["tokens"] + self._room(message) > MAX_TOKENS

    def _room(self, message: str) -> int:
        return max(NEXT_TURN_ROOM, self._count(message) + NEXT_TURN_ROOM // 3)

    async def make_room(self, message: str = "", on_start: Callable[[], None] | None = None) -> None:
        """When Chat's context is full: goes on in a new session with the newest turns.
        Cancelled, the conversation stays as it was."""
        await self.wait_for_save()
        if not self.needs_room(message):
            return
        if on_start is not None:
            on_start()
        async with self._request():
            stop = self.room_stop = threading.Event()
            job = self.room_job = asyncio.ensure_future(asyncio.to_thread(self._start_over, message, stop))
            try:
                await asyncio.shield(job)
            except asyncio.CancelledError:
                stop.set()
                await asyncio.wait({job})
                raise

    def _start_over(self, message: str, stop: threading.Event) -> None:
        with self.chat_lock:
            free = MAX_TOKENS - self._room(message) - self.chat_prompt_tokens
            # At most half of what is free, so the context is not full again right away.
            keep = self._recent(self.history, min(CHAT_KEEP_TOKENS, free // 2))
            conv = self._open_conv(self.chat_base, self.chat_prompt_tokens, keep)
            while not stop.is_set() and self._read_turns(conv, READ_LIMIT // 3, keep):
                pass
            if stop.is_set():
                conv["session"].close()
                return
            self.history = keep
            self.cuts += 1
            conv["cuts"] = self.cuts
            self._use_conv(conv)

    # ---- Chat's choice ----

    def _choose_skill(self, message: str) -> tuple[str, str]:
        with self.chat_lock:
            return self._choose_skill_locked(message)

    def _choose_skill_locked(self, message: str) -> tuple[str, str]:
        session = (self.conv["session"] if self.conv else self.chat_base).clone()
        try:
            session.run_prefill([USER_PART.format(text=message) + CHAT_PREFIX])
            remaining = {c: list(t) for c, t in self.choice_tokens.items()}
            pending: list[str] = []
            while len(remaining) > 1:
                heads = sorted({t[0] for t in remaining.values()})
                if len(heads) == 1:
                    best = heads[0]
                else:
                    if pending:
                        session.run_prefill(["".join(pending)])
                        pending = []
                    probe = session.clone()
                    scores = probe.run_text_scoring(heads).scores
                    probe.close()
                    best = heads[max(range(len(heads)), key=lambda i: scores[i])]
                pending.append(best)
                remaining = {c: t[1:] for c, t in remaining.items() if t[0] == best}
            skill, rest = next(iter(remaining.items()))
            respond = ""
            if skill == "":
                session.run_prefill(["".join(pending + rest)])
                respond = session.run_decode().texts[0].split('"', 1)[0]
            return skill, respond.strip()
        finally:
            session.close()

    async def wait_for_save(self) -> None:
        if self.pending_save is None:
            return
        save, self.pending_save = self.pending_save, None
        try:
            await asyncio.wrap_future(save)
        except Exception:
            # A failed save leaves Chat's session unknown; it is rebuilt from history.
            if CHAT_HISTORY and self.history:
                await asyncio.to_thread(self._rebuild_chat)

    async def choose(self, message: str) -> tuple[str, str]:
        await self.make_room(message)
        async with self._request():
            await self.wait_for_save()
            if self.user_changed and self.chat_built[2] != self.notes:
                # What the last user wrote must never reach this one, not even while the new
                # prompt is still being read in the background.
                await asyncio.to_thread(self._read_chat, None)
            skill, respond = await asyncio.to_thread(self._choose_skill, message)
            if skill and skill not in self.skills:
                # Removed or switched off, but the prompt in use still lists it: read the new
                # one now rather than let the next best skill run instead.
                await asyncio.to_thread(self._read_chat, None)
                skill, respond = await asyncio.to_thread(self._choose_skill, message)
            return skill, respond

    def remember(self, user: str, skill: str, steps: list[dict], reply: str) -> None:
        """Records a finished turn; Chat's session reads it in the background while the answer is spoken."""
        if not CHAT_HISTORY:
            return
        calls = [(s["tool"], s.get("arguments", {})) for s in steps if "tool" in s]
        results = [s.get("result") for s in steps if "tool" in s]
        # Each turn keeps its number: old turns are dropped from the list, so a position in it
        # would shift, but a parked Worker session remembers the last number it saw.
        self.turn_count += 1
        self.history.append({"n": self.turn_count, "user": user, "skill": skill, "calls": calls,
                             "result": results[-1] if results else None, "reply": reply})
        self.pending_save = self.background.submit(self._save_turn)

    # ---- Worker ----

    def _choose(self, session: LazySession, options: list[str]) -> str:
        """The most likely of several continuations, scoring only where they differ.
        The chosen text is queued, not read."""
        tokens = {o: [self.engine.detokenize([i]) for i in self.engine.tokenize(o)] for o in options}
        remaining = dict(tokens)
        while len(remaining) > 1:
            heads = sorted({t[0] for t in remaining.values()})
            if len(heads) == 1:
                best = heads[0]
            else:
                scores = session.score(heads)
                best = heads[max(range(len(heads)), key=lambda i: scores[i])]
            session.add(best)
            remaining = {o: t[1:] for o, t in remaining.items() if t[0] == best}
        option, rest = next(iter(remaining.items()))
        session.add("".join(rest))
        return option

    def _worker_context(self, skill: str) -> str:
        """Compact history for a Worker whose skill takes over: the raw last result only if it
        is this skill's own."""
        turns = self.history[-min(HISTORY_TURNS, WORKER_HISTORY_TURNS):]
        if not turns:
            return ""
        lines = ["Earlier conversation (oldest first), for context only:"]
        for i, turn in enumerate(turns):
            lines.append(f"User: {turn['user']}")
            for name, args in turn["calls"]:
                lines.append(f"System called: {name}({json.dumps(args, ensure_ascii=False)})")
            if i == len(turns) - 1 and turn["skill"] == skill and turn["result"] is not None:
                lines.append(f"Tool result: {json.dumps(turn['result'], ensure_ascii=False)[:RESULT_CHARS]}")
            lines.append(f"System said: {clip(turn['reply'])}")
        return "\n".join(lines) + "\n\n"

    async def _run_worker(self, task: dict, session: LazySession, tools: list, context: str,
                          fresh: bool, call_tool: ToolCallback, steps: list) -> dict:
        by_name = {t.name: t for t in tools}
        session.add(f"<|turn>user\n{context}User's request (their own words): {task['request']}\n\n"
                    "Complete this request now by calling the supplied tool that does it. Never answer "
                    "from your own knowledge; information about the user comes only from a tool result."
                    "<turn|>\n<|turn>model\n")
        used_tool = False
        for round_index in range(MAX_ROUNDS):
            # A fresh session has nothing to answer from yet, so its first step is always a tool
            # call; with one tool even the name is known. Skipping those choices saves reads.
            if fresh and round_index == 0:
                session.add("<|tool_call>call:")
                action = "<|tool_call>call:"
            else:
                action = self._choose(session, ["<|tool_call>call:", '{"status":'])
            if action != "<|tool_call>call:":
                break
            if fresh and round_index == 0 and len(by_name) == 1:
                name = next(iter(by_name))
                session.add(f"{name}{{")
            else:
                name = self._choose(session, [f"{t}{{" for t in by_name])[:-1]
            tool = by_name[name]
            generated = session.decode()
            arg_text = generated.split("}<tool_call|>", 1)[0].split("<tool_call|>", 1)[0].rstrip("}")
            arguments = parse_arguments(arg_text)
            problem = check_arguments(arguments, tool.input_schema)
            if problem:
                steps.append({"tool": name, "arguments": arguments, "error": f"bad arguments: {problem}"})
                return {"status": "failed", "response": FAILED_RESPONSE, "tail": "<turn|>\n"}
            output = await call_tool(tool, arguments)
            payload = tool_payload(output)
            failed = bool(output.get("isError"))
            steps.append({"tool": name, "arguments": arguments, "result": payload, "error": failed})
            used_tool = True
            # A tool that finished the task gives the spoken answer itself; "failed" in it
            # (no internet, unknown place) only sets the status.
            if (not failed and not tool.read_only and isinstance(payload, dict)
                    and isinstance(payload.get("response"), str) and payload["response"].strip()):
                response = payload["response"].strip()
                status = "failed" if payload.get("failed") else "success"
                tail = (f"<|tool_response>response:{name}{render_value(payload)}<tool_response|>"
                        + json.dumps({"status": status, "response": response}, ensure_ascii=False) + "<turn|>\n")
                return {"status": status, "response": response, "tail": tail}
            session.add(f"<|tool_response>response:{name}"
                        f"{render_value(payload if isinstance(payload, dict) else {'result': payload})}"
                        "<tool_response|>")
            # Only a tool that reads state leads to another tool.
            if not tool.read_only:
                session.add('{"status":')
                break
        else:
            session.add('{"status":')
        # Status comes from the tool results, not the model. Answering with no tool call is a
        # success only when the session already holds earlier results to answer from.
        errored = any(s.get("error") for s in steps if "tool" in s)
        status = "failed" if errored or (not used_tool and fresh) else "success"
        session.add(f' "{status}", "response": "')
        response = session.decode().split('"', 1)[0].strip()
        return {"status": status, "response": response or FAILED_RESPONSE, "tail": "<turn|>\n"}

    async def execute(self, task: dict, call_tool: ToolCallback) -> tuple[dict, list]:
        """Runs one task; returns the result and the steps (tool calls and their results)."""
        async with self._request():
            return await self._execute(task, call_tool)

    async def _execute(self, task: dict, call_tool: ToolCallback) -> tuple[dict, list]:
        skill = task["skill_id"]
        self._forget_old_notes()
        base, tools, prompt_tokens, end = await self._worker_base(skill)
        steps: list[dict] = []
        if not CHAT_HISTORY:
            session = LazySession(base.clone(), self._parts)
            session.add(end)
            try:
                out = await self._run_worker(task, session, tools, "", True, call_tool, steps)
            finally:
                session.close()
            out.pop("tail", None)
            return out, steps

        active, keep = self.active, skill in KEEP_SESSION_SKILLS
        if (active["skill"] == skill and (keep or active["turns"] < HISTORY_TURNS)
                and not (keep and active["session"].nearly_full(prompt_tokens))):
            session, context, fresh = active["session"], "", False
        else:
            if active["session"] is not None:
                if active["skill"] in KEEP_SESSION_SKILLS:
                    # Parked, not closed: it keeps its data for when this skill comes back.
                    self.kept[active["skill"]] = {"session": active["session"], "seen": self.turn_count}
                else:
                    active["session"].close()
            entry = self.kept.pop(skill, None)
            context = ""
            if entry is not None:
                # Back to a parked session: it reads only the turns it missed, with the new request.
                missed = [t for t in self.history if t["n"] > entry["seen"]][-2 * HISTORY_TURNS:]
                lines = [f"User: {t['user']}\nSystem said: {clip(t['reply'])}" for t in missed]
                context = ("While you were away (other skills, oldest first):\n" + "\n".join(lines) + "\n\n"
                           if missed else "")
                if entry["session"].nearly_full(prompt_tokens, context):
                    entry["session"].close()
                    entry = None
            if entry is not None:
                session, fresh = entry["session"], False
            else:
                session, context, fresh = LazySession(base.clone(), self._parts), self._worker_context(skill), True
                session.add(end)
            active.update(skill=skill, session=session, turns=0)
        try:
            out = await self._run_worker(task, session, tools, context, fresh, call_tool, steps)
        except BaseException:
            # A half-finished turn must not be continued: the next request starts afresh.
            session.close()
            active.update(skill=None, session=None, turns=0)
            raise
        session.add(out.pop("tail", "<turn|>\n"))  # read together with the next request
        active["turns"] += 1
        return out, steps

    async def close(self) -> None:
        self.closing = True
        self.room_stop.set()
        if self.preparing is not None:
            await self.preparing  # stops after the piece it is reading
        await self.wait_for_save()
        self.background.shutdown(wait=True)
        for entry in self.kept.values():
            entry["session"].close()
        if self.active["session"] is not None:
            self.active["session"].close()
        for session in [*(base[0] for base in self.bases.values()), *self.noted_bases.values()]:
            session.close()
        for base in [*self.unfinished.values(), *([self.shared] if self.shared else []),
                     *([self.chat_plain] if self.chat_plain else [])]:
            base["session"].close()
        await asyncio.to_thread(self._close_chat)
        if self.chat_base is not None:
            self.chat_base.close()
        self.engine = None
