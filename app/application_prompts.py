from app.application_support import *


class PromptsMixin:
    """The page where users write their own system prompts, and switch them on."""

    def open_prompts(self) -> None:
        if not self.state.logged_in or self.state.locked:
            return
        self.prompts_dialog = PromptsDialog(self.window)
        self.prompts_dialog.create_requested.connect(lambda: self._edit_prompt(None))
        self.prompts_dialog.edit_requested.connect(self._edit_prompt)
        self.prompts_dialog.delete_requested.connect(self._delete_prompt)
        self.prompts_dialog.toggled.connect(self._toggle_prompt)
        self._refresh_prompts()
        self.prompts_dialog.open()

    def _refresh_prompts(self, note: tuple[int, str, bool] | None = None) -> None:
        """Every row with where its prompt stands. ``note`` is (prompt, text, is an error),
        shown on that row instead until the next change."""
        if self.prompts_dialog is None or self.state.current_user_id is None:
            return
        prompts = self.database.list_prompts(self.state.current_user_id)
        statuses: dict[int, tuple[str, bool]] = {}
        for prompt in prompts:
            if prompt.id in self.prompts_reading:
                statuses[prompt.id] = ("กำลังอ่าน..." if prompt.enabled else "กำลังปิด...", False)
            elif prompt.id in self.prompts_failed:
                statuses[prompt.id] = ("ไม่สำเร็จ ลองใหม่อีกครั้ง", True)
            elif prompt.enabled:
                statuses[prompt.id] = ("พร้อมใช้", False)
        if note is not None:
            statuses[note[0]] = note[1:]
        self.prompts_dialog.refresh(prompts, statuses)

    def _prompt(self, prompt_id: int):
        user_id = self.state.current_user_id
        prompts = self.database.list_prompts(user_id) if user_id is not None else []
        return next((item for item in prompts if item.id == prompt_id), None)

    def _edit_prompt(self, prompt_id: int | None) -> None:
        user_id = self.state.current_user_id
        old = self._prompt(prompt_id) if prompt_id is not None else None
        if user_id is None or (prompt_id is not None and old is None):
            return
        dialog = PromptEditDialog(
            "แก้ไข System Prompt" if old else "สร้าง System Prompt",
            old.name if old else "",
            old.text if old else "",
            self.prompts_dialog,
        )

        def submit(name: str, text: str) -> None:
            if self.state.current_user_id != user_id:
                dialog.reject()
                return
            try:
                self.database.save_prompt(user_id, prompt_id, name, text)
            except ValueError as error:
                dialog.show_error(str(error))
                return
            dialog.accept()

        dialog.submitted.connect(submit)
        if dialog.exec():
            if old is not None and old.enabled:
                self._apply_prompts_now({prompt_id})
            else:
                self._refresh_prompts()

    def _delete_prompt(self, prompt_id: int) -> None:
        user_id, prompt = self.state.current_user_id, self._prompt(prompt_id)
        if prompt is None:
            return
        dialog = ConfirmDialog(
            f"ลบ {prompt.name} ไหม",
            "ลบแล้วเอาคืนไม่ได้",
            "ลบ",
            self.prompts_dialog,
            danger=True,
        )
        if not dialog.exec() or self.state.current_user_id != user_id:
            return
        self.database.delete_prompt(user_id, prompt_id)
        if prompt.enabled:
            self._apply_prompts_now(set())
        else:
            self._refresh_prompts()

    def _toggle_prompt(self, prompt_id: int, enabled: bool) -> None:
        user_id = self.state.current_user_id
        if user_id is None:
            return
        try:
            self.database.set_prompt_enabled(user_id, prompt_id, enabled)
        except ValueError as error:  # too much is on; the switch goes back too
            self._refresh_prompts((prompt_id, str(error), True))
            return
        self._apply_prompts_now({prompt_id})

    def _apply_prompts_now(self, changed: set[int]) -> None:
        """Have the AI read what is on now; the ``changed`` prompts show that until it has."""
        self.prompts_reading |= changed
        self.prompts_failed -= changed
        self._refresh_prompts()
        self.prompts_task = asyncio.create_task(self._apply_prompts())

    async def _apply_prompts(self) -> None:
        user_id = self.state.current_user_id
        failed = False
        try:
            if self.ai_start is not None:
                await asyncio.shield(self.ai_start)
            await self._load_prompts(user_id)
            await self.controller.prepare_skills(wait_for=[])
        except Exception as error:
            print(f"PROMPTS ERROR: {error}")
            failed = True
        # Not when something was changed again meanwhile: that change is still being read.
        if self.prompts_task is asyncio.current_task() and self.state.current_user_id == user_id:
            if failed:
                self.prompts_failed |= self.prompts_reading
            self.prompts_reading.clear()
            self._refresh_prompts()

    async def _load_prompts(self, user_id: int) -> None:
        """Give the AI the user's prompts that are on; it reads them on prepare_skills()."""
        async with self.prompts_lock:
            if self.state.current_user_id != user_id:
                return
            prompts = await asyncio.to_thread(self.database.list_prompts, user_id)
            await self.controller.use_prompts([p.text for p in prompts if p.enabled])
