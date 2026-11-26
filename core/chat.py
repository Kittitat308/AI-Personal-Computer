from typing import Any

from core.config import PROMPT_DIR
from core.local_ai import LocalAI
from core.schemas import chat_schema, validate_chat_result


class ChatAI:
    def __init__(
        self, local_ai: LocalAI, available_skills: dict[str, str]
    ) -> None:
        self.local_ai = local_ai
        self.base_prompt = (PROMPT_DIR / "chat.md").read_text(encoding="utf-8").strip()
        self.update_skills(available_skills)

    def update_skills(self, available_skills: dict[str, str]) -> None:
        self.available_skills = available_skills
        self.schema = chat_schema(list(available_skills))
        catalog = "\n".join(
            f"- `{skill_id}`: {description}"
            for skill_id, description in available_skills.items()
        ) or "- No skills are currently available."
        self.system_prompt = self.base_prompt + (
            "\n\n## Runtime output contract\n\n"
            "Return exactly one JSON object with `skill_id` and `respond`. "
            "For conversation, return an empty `skill_id`. For an action, "
            "return the one skill ID that does it."
            "\n\n## Available skills\n\n"
            + catalog
        )

    async def generate(self, user_message: str, translated: str | None = None) -> dict[str, Any]:
        """Chat reads `translated` when given; the worker always gets the
        user's own words, so names are never lost in translation."""
        message = user_message.strip()
        if not message:
            raise ValueError("ข้อความต้องไม่ว่าง")
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": (translated or "").strip() or message},
        ]
        raw = await self.local_ai.generate_chat(messages, self.schema)
        if raw["task"] is not None:
            raw["task"]["request"] = message
        return validate_chat_result(raw, set(self.available_skills))
