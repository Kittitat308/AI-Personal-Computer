from core.ai_controller import AIController


class GUIController(AIController):
    async def set_active_user(self, user_id: int | None) -> None:
        await self.registry.set_active_user(user_id)
        # One user's conversation (and the emails it read) must never reach the next.
        await self.forget_conversation()
        self.local_ai.notes = ""  # until use_prompts() gives the new user's own
