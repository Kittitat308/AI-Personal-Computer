import asyncio
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

from core.config import MODEL_DIR, PROMPT_DIR, SERVER_HOST, TRANSLATE_PORT
from core.local_ai import (
    START_TIMEOUT_SECONDS,
    _bind_to_parent_windows,
    _die_with_parent_linux,
    find_llama_server,
)


# Prompt format of ChindaMT; the rules keep the answer to the sentence alone.
PROMPT = (
    "Translate Thai to English.\n"
    "Rules:\n"
    "- Return only the translated text\n"
    "- Keep names of people, songs, channels, and websites as names\n"
    "{terms}"
    "TH: {text}"
)
TERMS_FILE = PROMPT_DIR / "translation_terms.txt"


def _terms_rule() -> str:
    """The word list as one rule. Every word is always included, before the
    user's sentence, so this part of the prompt stays the same and cached."""
    try:
        lines = TERMS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    terms = [line.strip() for line in lines if "->" in line and not line.lstrip().startswith("#")]
    if not terms:
        return ""
    # "Translate these words exactly as given" made the model explain the
    # rule instead of translating, so this asks only for the word choice.
    return ("- When one of these Thai words appears, use the English word given:\n"
            + "".join(f"  {term}\n" for term in terms))


class Translator:
    """Thai-to-English translation model in its own llama-server."""

    def __init__(self, model_file: str) -> None:
        self.model_file = model_file
        model_path = MODEL_DIR / model_file
        if not model_path.is_file():
            raise FileNotFoundError(f"ไม่พบโมเดลแปลภาษา: {model_path}")
        self.base_url = f"http://{SERVER_HOST}:{TRANSLATE_PORT}"
        self.process: subprocess.Popen | None = None
        # The word list whose prompt part is currently read into the cache.
        self.cached_terms: str | None = None
        self._start_server(model_path)

    def _start_server(self, model_path) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1.0)
            if probe.connect_ex((SERVER_HOST, TRANSLATE_PORT)) == 0:
                raise RuntimeError(f"port {TRANSLATE_PORT} ถูกใช้งานไปแล้ว")
        command = [
            str(find_llama_server()),
            "-m", str(model_path),
            "--device", "none",
            "-ngl", "0",
            "--parallel", "1",
            # One short sentence at a time.
            "--ctx-size", "1024",
            "--host", SERVER_HOST,
            "--port", str(TRANSLATE_PORT),
            "--reasoning-budget", "0",
            # ChindaMT is a hybrid model (Qwen3.5): its cache can only be
            # reused from saved checkpoints, and its prompt is short, so they
            # must be close together.
            "--checkpoint-min-step", "16",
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
        self._parent_job = (
            _bind_to_parent_windows(self.process) if os.name == "nt" else None
        )
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                code = self.process.returncode
                self.process = None
                raise RuntimeError(f"llama-server ของโมเดลแปลภาษาหยุดทำงาน (code {code})")
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=1):
                    return
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        self._stop_server()
        raise TimeoutError(f"โมเดลแปลภาษาใช้เวลาเริ่มระบบเกิน {START_TIMEOUT_SECONDS} วินาที")

    def _post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    def _prepare_cache(self, terms: str) -> None:
        """Read the fixed part of the prompt, up to the user's sentence, once.

        The cache of this hybrid model is only reused from a checkpoint, and
        llama-server saves one at the end of what it reads. Reading the fixed
        part alone puts a checkpoint right where every sentence begins.
        """
        if terms == self.cached_terms:
            return
        marker = "⁣TEXT⁣"
        rendered = self._post("/apply-template", {
            "messages": [{"role": "user", "content": PROMPT.format(terms=terms, text=marker)}],
            "chat_template_kwargs": {"enable_thinking": False},
        })["prompt"]
        self._post("/completion", {
            "prompt": rendered[: rendered.index(marker)],
            "n_predict": 0,
            "cache_prompt": True,
        })
        self.cached_terms = terms

    def _translate(self, text: str) -> str:
        terms = _terms_rule()
        self._prepare_cache(terms)
        # The decoding settings the model's authors report their results with.
        body = {
            "messages": [{"role": "user", "content": PROMPT.format(terms=terms, text=text)}],
            "temperature": 0.01,
            "top_p": 0.7,
            "top_k": 20,
            "repeat_penalty": 1.05,
            # Spoken commands are short; a long answer means the model began
            # explaining instead of translating, so stop it early.
            "max_tokens": 48,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        result = self._post("/v1/chat/completions", body)
        choice = result["choices"][0]
        translation = (choice["message"].get("content") or "").strip()
        # Not a one-line translation: give nothing, and Chat reads the
        # user's Thai instead of a wrong or rambling answer.
        if choice.get("finish_reason") == "length" or "\n" in translation:
            return ""
        return translation

    async def translate(self, text: str) -> str:
        return await asyncio.to_thread(self._translate, text)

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
