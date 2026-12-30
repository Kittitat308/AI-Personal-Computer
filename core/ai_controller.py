import asyncio
from pathlib import Path
from typing import Callable

from core import user_prompts
from core.config import LOCAL_MODEL
from core.litert_ai import LiteRTAI
from core.schemas import validate_chat_result, validate_task, validate_worker_result
from core.skill_registry import SkillRegistry


class AIController:
    def __init__(self) -> None:
        self.registry = SkillRegistry()
        self.local_ai = LiteRTAI(LOCAL_MODEL, self.registry)
        # Held for a whole request (Chat and its skill) and while the skill
        # builder replaces skills, so no request runs a skill being replaced.
        self.task_lock = asyncio.Lock()
        # Which skills the signed-in user has on. Chat also sees those switched off: with one
        # hidden it chose the nearest other skill (volume down for "louder").
        self.skill_enabled: Callable[[str], bool] = lambda skill_id: True
        self._turn: dict | None = None  # the request whose skill is still running

    async def build_skills(self, request: str, progress=None) -> dict:
        """Claude creates, changes or fixes skills for ``request``; see core.skill_builder."""
        from core.skill_builder import build_skills
        return await build_skills(self.registry, request, self.task_lock, progress)

    @property
    def model_file(self) -> str:
        return self.local_ai.model_file

    async def generate_chat(self, message: str) -> dict:
        message = message.strip()
        if not message:
            raise ValueError("ข้อความต้องไม่ว่าง")
        # Skill folders may be added or removed while the system runs, and the
        # list differs between users; Chat's prompt follows both, in the background.
        await self.local_ai.wait_for_save()
        await self.registry.refresh()
        await self.local_ai.update_skills(self.registry.catalog(), self.registry.examples())
        skill, respond = await self.local_ai.choose(message)
        if skill and not self.skill_enabled(skill):
            # Not remembered: Chat would repeat this answer once the skill is on again.
            name = self.registry.definitions[skill].summary or skill
            return {"respond": f"Skill {name} ปิดอยู่ครับ เปิดได้ที่หน้าจัดการ Skill", "task": None,
                    "translation": None}
        task = {"skill_id": skill, "request": message} if skill else None
        result = validate_chat_result({"respond": respond, "task": task}, set(self.registry.catalog()))
        if task is None:
            self.local_ai.remember(message, "", [], result["respond"])
        else:
            self._turn = {"message": message}
        return {**result, "translation": None}

    async def execute_worker(self, task: dict) -> dict:
        """The result, plus ``request`` (what the skill was given) and ``steps``
        (each tool call and its result), so a wrong answer can be traced."""
        task = validate_task(task)
        message = (self._turn or {}).get("message", task["request"])
        self._turn = None
        steps: list[dict] = []
        record = {"request": task["request"], "steps": steps}
        if self.registry.definitions[task["skill_id"]].type == "action":
            # An action skill needs no worker: it runs as soon as Chat picks it.
            try:
                response = await self.registry.run_action(task["skill_id"])
                steps.append({"action": task["skill_id"], "output": response})
                result = {"status": "success", "response": response}
            except asyncio.CancelledError:
                raise
            except Exception as error:
                print(f"ACTION ERROR: {error}")
                steps.append({"action": task["skill_id"], "error": str(error)})
                result = {"status": "failed", "response": "ทำคำสั่งไม่สำเร็จครับ"}
            self.local_ai.remember(message, task["skill_id"], [], result["response"])
            return {**result, **record}
        try:
            result, worker_steps = await self.local_ai.execute(task, self.registry.call_tool)
        except Exception as error:
            # The steps taken before the error are what explains it.
            error.worker_record = record
            raise
        steps.extend(worker_steps)
        result = validate_worker_result(result)
        self.local_ai.remember(message, task["skill_id"], worker_steps, result["response"])
        return {**result, **record}

    async def use_prompts(self, texts: list[str]) -> None:
        """The texts of the signed-in user's own system prompts that are on. prepare_skills()
        or the next request makes the AI read them."""
        user_env = self.registry.user_env
        await asyncio.to_thread(
            user_prompts.write_websites, Path(user_env["AIPC_USER_DATA_DIR"]), texts
        )
        if self.registry.user_env is user_env:  # nobody else signed in meanwhile
            self.local_ai.notes = user_prompts.notes(texts)

    async def forget_conversation(self) -> None:
        """Another user signed in (or nobody is): nothing of the last conversation may carry over."""
        await self.local_ai.reset_history()

    async def prepare_skills(self, wait_for: list[str] | None = None) -> None:
        """Reads what changed in the skills now, so the next request does not wait for it.
        With ``wait_for``, returns once Chat and these skills are ready."""
        async with self.task_lock:  # never while a request uses a skill
            await self.registry.refresh()
            await self.local_ai.update_skills(self.registry.catalog(), self.registry.examples())
        if wait_for is not None:
            await self.local_ai.wait_until_read(wait_for)

    async def start(self) -> None:
        await self.local_ai.start(self.registry.catalog(), self.registry.examples())

    async def close(self) -> None:
        try:
            await self.local_ai.close()
        finally:
            await self.registry.close()
