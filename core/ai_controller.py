import asyncio
import time
from typing import Callable

from core.chat import ChatAI
from core.config import LOCAL_MODEL, TRANSLATE_MODEL
from core.local_ai import LocalAI
from core.skill_registry import SkillRegistry
from core.translator import Translator
from core.worker import WorkerAI


class AIController:
    def __init__(self) -> None:
        self.local_ai = LocalAI(LOCAL_MODEL)
        self.translator = Translator(TRANSLATE_MODEL) if TRANSLATE_MODEL else None
        self.registry = SkillRegistry()
        self.chat = ChatAI(self.local_ai, self.registry.catalog())
        self.worker = WorkerAI(self.local_ai, self.registry)
        # Held for a whole request (Chat and its skill) and while the skill
        # builder replaces skills, so no request runs a skill being replaced.
        self.task_lock = asyncio.Lock()
        # Which skills the signed-in user has on; Chat sees only those.
        self.skill_enabled: Callable[[str], bool] = lambda skill_id: True

    def _catalog(self) -> dict[str, str]:
        return {
            skill_id: description
            for skill_id, description in self.registry.catalog().items()
            if self.skill_enabled(skill_id)
        }

    async def build_skills(self, request: str, progress=None) -> dict:
        """Claude creates, changes or fixes skills for ``request``; see core.skill_builder."""
        from core.skill_builder import build_skills
        return await build_skills(self.registry, request, self.task_lock, progress)

    @property
    def model_file(self) -> str:
        return self.local_ai.model_file

    async def generate_chat(self, message: str) -> dict:
        # Skill folders may be added or removed while the system runs.
        await self.registry.refresh()
        catalog = self._catalog()
        if catalog != self.chat.available_skills:
            self.chat.update_skills(catalog)
        translation = None
        if self.translator:
            started = time.perf_counter()
            text = await self.translator.translate(message)
            translation = {"text": text, "seconds": time.perf_counter() - started}
        result = await self.chat.generate(message, translation and translation["text"])
        task = result["task"]
        if task is not None and translation and translation["text"]:
            # Each skill chooses whether its worker reads the user's words,
            # the translation, or both; without a translation it gets Thai.
            mode = self.registry.definitions[task["skill_id"]].worker_request
            if mode == "english":
                task["request"] = translation["text"]
            elif mode == "both":
                task["request"] = f"{message} (English: {translation['text']})"
        return {**result, "translation": translation}

    async def execute_worker(self, task: dict) -> dict:
        """The result, plus ``request`` (what the skill was given) and ``steps``
        (each tool call and its result), so a wrong answer can be traced."""
        steps: list[dict] = []
        record = {"request": task["request"], "steps": steps}
        if self.registry.definitions[task["skill_id"]].type == "action":
            # An action skill needs no worker: it runs as soon as Chat picks it.
            try:
                response = await self.registry.run_action(task["skill_id"])
                steps.append({"action": task["skill_id"], "output": response})
                return {"status": "success", "response": response, **record}
            except asyncio.CancelledError:
                raise
            except Exception as error:
                print(f"ACTION ERROR: {error}")
                steps.append({"action": task["skill_id"], "error": str(error)})
                return {"status": "failed", "response": "ทำคำสั่งไม่สำเร็จครับ", **record}
        try:
            return {**await self.worker.execute(task, steps), **record}
        except Exception as error:
            # The steps taken before the error are what explains it.
            error.worker_record = record
            raise

    async def start(self) -> None:
        await self.local_ai.warm_up(self.chat.system_prompt, self.worker.system_prompt)
        if self.translator:
            # The first request loads the model's weights into memory.
            await self.translator.translate("สวัสดี")

    async def close(self) -> None:
        try:
            await self.local_ai.close()
            if self.translator:
                await self.translator.close()
        finally:
            await self.registry.close()
