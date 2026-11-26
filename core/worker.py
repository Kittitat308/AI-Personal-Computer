from typing import Any

from core.config import PROMPT_DIR
from core.local_ai import LocalAI
from core.schemas import validate_task, validate_worker_result
from core.skill_registry import SkillRegistry


class WorkerAI:
    def __init__(self, local_ai: LocalAI, registry: SkillRegistry) -> None:
        self.local_ai = local_ai
        self.registry = registry
        self.system_prompt = (PROMPT_DIR / "worker.md").read_text(encoding="utf-8").strip()

    async def execute(
        self, raw_task: dict[str, Any], trace: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        task = validate_task(raw_task)
        definitions = self.registry.resolve([task["skill_id"]])
        await self.registry.start_runtimes(definitions)
        tools = await self.registry.list_tools(definitions)
        if not tools:
            raise RuntimeError("The selected skill has no tools")
        skill_instructions = "\n\n".join(
            f"## Skill: {item.skill_id}\n\n{item.instructions}"
            for item in definitions
        )
        result = await self.local_ai.execute_worker(
            task=task,
            system_prompt=self.system_prompt,
            skill_instructions=skill_instructions,
            tools=tools,
            call_tool=self.registry.call_tool,
            trace=trace,
        )
        return validate_worker_result(result)
