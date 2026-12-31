from app.application_support import *

# Shown while the AI's context is full and a new session is being made.
ROOM_STATUS = "กำลังเตรียมบทสนทนาต่อ"


class ChatMixin:
    async def _enter_chat_session(self) -> None:
        async with self.session_lock:
            if not self.state.logged_in or self.shutdown_started:
                return
            dialog = LoadingDialog("กำลังเตรียมระบบ", "กำลังเริ่มเซสชัน AI ใหม่...", self.window)
            dialog.show()
            errors: list[str] = []
            user_id = self.state.current_user_id
            try:
                await self.controller.set_active_user(user_id)
                self.skill_choices = await asyncio.to_thread(self.database.get_skill_choices, user_id)
                await self._load_prompts(user_id)
                await self.controller.prepare_skills()
                self.prompts_reading.clear()
                self.prompts_failed.clear()
                prompts = await asyncio.to_thread(self.database.list_prompts, user_id)
                self._apply_prompts_now({prompt.id for prompt in prompts if prompt.enabled})
            except Exception as error:
                errors.append(f"เตรียมข้อมูลผู้ใช้ไม่สำเร็จ: {error}")

            try:
                settings = await asyncio.to_thread(
                    self.database.get_device_settings,
                    user_id,
                )
                self.window.set_text_size(settings.text_size)
                self.state.voice_mode = "normal"
                self.window.chat.set_voice_mode("normal")
                self.login_timer.stop()
                self.state.claude_available = shutil.which("claude") is not None
                self.state.claude_enabled = settings.claude_enabled and self.state.claude_available

                if settings.camera_enabled and self.state.camera_available:
                    await asyncio.to_thread(self.face.open_camera)
                    self.state.camera_enabled = True
                    self.preview_timer.start()
                else:
                    self.preview_timer.stop()
                    await asyncio.to_thread(self.face.close_camera)
                    self.state.camera_enabled = False

                if settings.microphone_enabled and self.state.microphone_available:
                    dialog.update_message("กำลังโหลดระบบรับเสียง...")
                    errors.extend(await self._load_microphone_services())
                    self.state.microphone_enabled = self.stt_ready
                else:
                    await self._close_microphone_services()
                    self.state.microphone_enabled = False

                if settings.tts_enabled and self.state.speaker_available:
                    dialog.update_message("กำลังเตรียมระบบเสียงพูด...")
                    errors.extend(await self._load_tts_service())
                    self.state.tts_enabled = self.tts_ready
                else:
                    await self._close_tts_service()
                    self.state.tts_enabled = False
            except Exception as error:
                errors.append(f"โหลดการตั้งค่าอุปกรณ์ไม่สำเร็จ: {error}")

            dialog.close()
            self._refresh_settings()
            if errors and self.state.logged_in:
                self._show_error("\n".join(errors))

    async def _leave_chat_session(self) -> None:
        if self._room_running():
            self.room_task.cancel()
        async with self.session_lock:
            try:
                await self._close_microphone_services()
                await self._close_tts_service()
                await self.controller.set_active_user(None)
            except Exception as error:
                print(f"LOGOUT WARNING: {error}")
            finally:
                self.state.microphone_enabled = False
                self.state.tts_enabled = False
                self.push_to_talk_held = False
                self.push_to_talk_recording = False
                self.resume_voice_listener_after_push = False
                self.current_operation = None
                self.last_turn = None
                self.skill_choices = {}
                self.window.chat.hide_report_button()
                self._refresh_settings()

    def _show_context(self) -> None:
        if self.state.logged_in:
            self.window.chat.context_meter.set_usage(*self.controller.local_ai.context_usage())

    def _on_typed_message(self, text: str) -> None:
        if self.state.locked or (
            self.current_operation is not None and not self.current_operation.done()
        ):
            return
        self.current_operation = asyncio.create_task(self.process_message(text))
        self.current_operation.add_done_callback(self._operation_finished)

    def _on_utterance(self, audio) -> None:
        if self.state.assistant_busy or not self.state.logged_in or self.state.locked:
            return
        self.state.assistant_busy = True
        self.stt_in_progress = True
        self.window.chat.set_busy(True)
        self.stt.prepare_transcription()
        self.current_operation = asyncio.create_task(self._transcribe_and_process(audio))
        self.current_operation.add_done_callback(self._operation_finished)

    async def _transcribe_and_process(self, audio) -> None:
        failed = False
        try:
            self.window.chat.set_busy(True, "กำลังแปลงเสียงเป็นข้อความ")
            text = (await asyncio.to_thread(self.stt.transcribe_audio, audio)).strip()
            self.stt_in_progress = False
            if not text:
                return
            if self.stt.is_shutdown_command(text):
                self.window.close()
                return
            await self.process_message(text, busy_already=True, source="speech")
        except Exception as error:
            print(f"STT ERROR: {error}")
            failed = True
        finally:
            self.stt_in_progress = False
            if self.state.assistant_busy and not self.operation_canceling:
                self.state.assistant_busy = False
                self.window.chat.set_busy(False)
            if failed and not self.operation_canceling:
                self.window.chat.show_activity_error("แปลงเสียงเป็นข้อความล้มเหลว")
                # Spoken too: whoever talks to the system may not be looking at it.
                self._speak_error("stt_failed")

    def _speak_error(self, key: str) -> None:
        """A ready-made spoken error message (speech/tts/error_sounds.py)."""
        if self.state.tts_enabled and not self.state.locked:
            self.audio_queue.enqueue_error(key)

    async def process_message(
        self, text: str, busy_already: bool = False, source: str = "typed"
    ) -> None:
        if self.state.assistant_busy and not busy_already:
            return
        # A new request replaces the last one's record, reported or not.
        self.last_turn = None
        self.window.chat.hide_report_button()
        self.state.assistant_busy = True
        self.window.chat.set_busy(True, "AI กำลังประมวลผล")
        self.window.chat.add_message(text, "user")
        screen_off = False
        turn = {"source": source, "text": text, "translation": None, "chat": None, "worker": None}
        try:
            if self.ai_start is not None and not self.ai_start.done():
                self.window.chat.set_busy(True, "กำลังโหลด AI")
                await asyncio.shield(self.ai_start)
                self.window.chat.set_busy(True, "AI กำลังประมวลผล")
            await self._wait_for_room(text)
            # A skill being replaced by the skill builder is never run half way.
            async with self.controller.task_lock:
                chat = await self.controller.generate_chat(text)
                task = chat["task"]
                turn["translation"] = (chat.get("translation") or {}).get("text")
                turn["chat"] = {"skill_id": task["skill_id"] if task else "", "respond": chat["respond"]}
                if task is None:
                    answer, role = chat["respond"], "assistant"
                else:
                    # When a skill runs, only its answer is shown and spoken: Chat's
                    # own reply was written before the skill ran and can be wrong.
                    worker = await self.controller.execute_worker(task)
                    turn["worker"] = worker
                    answer, role = worker["response"], "result"
                    screen_off = (
                        task["skill_id"] == "screen_off" and worker.get("status") == "success"
                    )
            self.window.chat.add_message(answer, role)
            self._offer_report(turn, self._speak(answer))
            if self.state.tts_enabled:
                self.window.chat.set_busy(True, "กำลังสร้างเสียงตอบกลับ")
                await self.audio_queue.wait_until_idle()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            turn["error"] = str(error)
            if getattr(error, "worker_record", None):
                turn["worker"] = error.worker_record
            self._offer_report(turn, None)
            self._show_error(f"เกิดข้อผิดพลาด: {error}")
            self._speak_error("failed")  # any AI or skill error
        finally:
            if not self.operation_canceling:
                self.state.assistant_busy = False
                self.window.chat.set_busy(False)
            if screen_off:  # whoever turns the screen on again must be the owner
                self.lock_by_user()
        # At once, not when the next request comes: that one then need not wait.
        if self.state.logged_in and not self._room_running():
            self.room_task = asyncio.create_task(self._make_room())

    def _room_running(self) -> bool:
        return self.room_task is not None and not self.room_task.done()

    async def _make_room(self, message: str = "") -> None:
        """Starts a new AI session if the context is full, and says so on the page."""
        def started() -> None:
            self.making_room = True
            if self.state.assistant_busy:
                self.window.chat.set_busy(True, ROOM_STATUS)
            else:
                self.window.chat.show_status(ROOM_STATUS)

        try:
            await self.controller.local_ai.make_room(message, started)
        except Exception as error:
            print(f"CONTEXT ERROR: {error}")
        finally:
            if self.making_room and not self.state.assistant_busy:
                self.window.chat.show_status("")
            self.making_room = False

    async def _wait_for_room(self, message: str) -> None:
        """Before a request: a new session still being made is finished first. Stopping the
        request stops that too; it is then made again before the next one."""
        if self._room_running():
            if self.making_room:
                self.window.chat.set_busy(True, ROOM_STATUS)
            await asyncio.shield(self.room_task)
        await self._make_room(message)
        self.window.chat.set_busy(True, "AI กำลังประมวลผล")

    def _speak(self, text: str) -> asyncio.Future | None:
        if self.state.tts_enabled and not self.state.locked:
            return self.audio_queue.enqueue(text)
        return None

    def _offer_report(self, turn: dict, synthesized: asyncio.Future | None) -> None:
        """Keep the turn and show the report button once its answer's speech
        has been made (at once without speech). A stopped turn shows none."""
        self.last_turn = turn

        def show(_future=None) -> None:
            # Only Claude acts on a report, so without it there is no button.
            if (
                self.state.claude_enabled
                and self.last_turn is turn
                and not (synthesized and synthesized.cancelled())
            ):
                self.window.chat.show_report_button()

        if synthesized is None:
            show()
        else:
            synthesized.add_done_callback(show)

    def _skill_enabled(self, skill_id: str) -> bool:
        return self.skill_choices.get(skill_id, True)

    def open_skills(self) -> None:
        if not self.state.logged_in:
            return
        self.skills_dialog = SkillsDialog(self.window)
        self.skills_dialog.toggled.connect(self._on_skill_toggled)
        self.skills_dialog.save_requested.connect(self._save_skill)
        self.skills_dialog.restore_requested.connect(self._restore_skill)
        self.skills_dialog.share_requested.connect(self._share_skill)
        self.skills_dialog.delete_shared_requested.connect(self._delete_shared_skill)
        self.skills_dialog.delete_requested.connect(self._delete_skill)
        self.skills_dialog.accept_changed.connect(
            lambda accept: self.database.set_accept_shared(self.state.current_user_id, accept)
        )
        asyncio.create_task(self._refresh_skills_dialog())
        # open(), not exec(): restoring runs on the event loop while it is shown.
        self.skills_dialog.open()

    async def _refresh_skills_dialog(self, status: str = "") -> None:
        # Skills added or changed since the last request show up too.
        await self.controller.registry.refresh()
        catalog = self.controller.registry.catalog()
        definitions = self.controller.registry.definitions
        if self.skills_dialog is not None:
            data = {
                "active": [
                    {"id": skill_id, "description": definitions[skill_id].summary or catalog[skill_id],
                     "tag": definitions[skill_id].tag, "version": definitions[skill_id].version,
                     "enabled": self._skill_enabled(skill_id)}
                    for skill_id in sorted(catalog)
                ],
            }
            for source in ("saved", "default"):
                versions = self.controller.registry.versions(source)
                data[source] = [{"id": skill_id,
                                 "description": versions[skill_id].summary or versions[skill_id].description,
                                 "tag": versions[skill_id].tag, "version": versions[skill_id].version}
                                for skill_id in sorted(versions)]
            names = self._sender_names()
            data["shared"] = [
                {"id": skill_id, "description": skill.summary or skill.description,
                 "tag": skill.tag, "version": skill.version, "sender_id": sender_id,
                 "sender": names[sender_id]}
                for sender_id, (_name, skills) in self.controller.registry.shared_skills().items()
                for skill_id, skill in sorted(skills.items())
            ]
            user_id = self.state.current_user_id
            accepting = user_id is not None and self.database.get_device_settings(user_id).accept_shared
            self.skills_dialog.refresh(data, status, accepting)

    def _save_skill(self, skill_id: str) -> None:
        try:
            self.controller.registry.save_skill(skill_id)
        except (ValueError, OSError) as error:
            self._show_error(f"บันทึก Skill ไม่สำเร็จ: {error}")
            return
        asyncio.create_task(self._refresh_skills_dialog(f"บันทึก {skill_id} แล้ว"))

    def _sender_names(self) -> dict[int, str]:
        """Who sent the shared skills: the name now, or the last one of a deleted account."""
        names = {
            sender_id: name
            for sender_id, (name, _skills) in self.controller.registry.shared_skills().items()
        }
        return names | {user.id: user.username for user in self.database.list_users()}

    def _share_skill(self, skill_id: str, version: str) -> None:
        sender_id = self.state.current_user_id
        others = [user for user in self.database.list_users() if user.id != sender_id]
        if not others:
            self._show_notice("แชร์ Skill", "ยังไม่มีบัญชีอื่นในเครื่องนี้")
            return
        which = "บันทึกไว้" if version == "saved" else "ใช้อยู่"
        dialog = ShareSkillDialog(skill_id, which, others, self.skills_dialog)

        def send(receiver_id: int) -> None:
            if self.state.current_user_id != sender_id or self.database.get_user(receiver_id) is None:
                dialog.reject()
                return
            if not self.database.get_device_settings(receiver_id).accept_shared:
                dialog.show_closed(receiver_id)
                return
            try:
                self.controller.registry.share_skill(
                    skill_id, version, sender_id, self.state.current_username, receiver_id
                )
            except ValueError as error:
                dialog.show_result(receiver_id, str(error), error=True)
            except OSError as error:
                print(f"SHARE SKILL ERROR: {error}")
                dialog.show_result(receiver_id, "ส่งไม่สำเร็จ", error=True)
            else:
                dialog.show_result(receiver_id, "ส่งแล้ว")

        for user in others:
            if not self.database.get_device_settings(user.id).accept_shared:
                dialog.show_closed(user.id)
        dialog.send_requested.connect(send)
        dialog.exec()

    def _delete_shared_skill(self, skill_id: str, sender_id: int) -> None:
        folders = self.controller.registry.folders
        dialog = ConfirmDialog(
            f"ลบ {skill_id} จาก {self._sender_names().get(sender_id, '?')} ไหม",
            "ลบเฉพาะฉบับที่แชร์มา Skill ที่ใช้งานอยู่จะไม่เปลี่ยน",
            "ลบ",
            self.skills_dialog,
            danger=True,
        )
        if not dialog.exec() or self.controller.registry.folders != folders:
            return
        try:
            self.controller.registry.delete_shared(skill_id, sender_id)
        except (ValueError, OSError) as error:
            self._show_error(f"ลบ Skill ที่แชร์มาไม่สำเร็จ: {error}")
            return
        asyncio.create_task(self._refresh_skills_dialog(f"ลบ {skill_id} ที่แชร์มาแล้ว"))

    def _ask_to_stop_claude(self, change: str, title: str, message: str, confirm: str) -> tuple[bool, list[str]]:
        """The texts of a popup that asks before a skill in use is changed. Claude works on a
        copy of all the skills, which would come back over the user's change, so while it does
        the popup asks to stop it as well. Returns whether it does, and the three texts."""
        if self.claude_fixing is None or self.claude_fixing != self.state.current_user_id:
            return False, [title, message, confirm]
        return True, [
            "Claude กำลังแก้ Skill อยู่",
            f"ต้องหยุด Claude ก่อนถึงจะ{change}ได้ สิ่งที่ Claude แก้ไว้จะไม่ถูกใช้\n\n{message}",
            f"หยุดและ{confirm}",
        ]

    async def _stop_claude(self, user_id: int, agreed: bool) -> None:
        """Before a skill in use is changed. Called with the task lock, which Claude's changes
        need as well, so they are never stopped half way in."""
        if self.claude_fixing != user_id:
            return  # it has finished meanwhile, or works for someone else
        if not agreed:
            raise ValueError("Claude กำลังแก้ Skill อยู่ กรุณาลองใหม่อีกครั้ง")
        self.skill_builder_task.cancel()
        await asyncio.gather(self.skill_builder_task, return_exceptions=True)
        if self.state.current_user_id == user_id:
            self.window.chat.add_message("หยุดการตรวจรายงานแล้วครับ", "assistant")

    def _delete_skill(self, skill_id: str, version: str) -> None:
        user_id = self.state.current_user_id
        registry = self.controller.registry
        folders = registry.folders
        others = [
            f"{name} (V{found[skill_id].version})"
            for source, name in (("active", "ใช้งานอยู่"), ("saved", "ที่บันทึกไว้"), ("default", "เริ่มต้น"))
            if source != version and skill_id in (found := registry.versions(source))
        ]
        if version == "saved":
            effect = "Skill ที่ใช้งานอยู่จะไม่เปลี่ยน"
        elif others:
            effect = "AI จะใช้ Skill นี้ไม่ได้จนกว่าจะนำกลับมา"
        else:
            effect = "AI จะใช้ Skill นี้ไม่ได้อีก"
        left = (
            "ยังมีฉบับอื่นในหน้า " + ", ".join(others) if others
            else "ไม่มีฉบับอื่นเก็บไว้ ลบแล้วเอากลับมาไม่ได้"
        )
        stop, texts = False, [f"ลบ {skill_id} ที่บันทึกไว้ไหม", f"{effect}\n\n{left}", "ลบ"]
        if version == "active":
            stop, texts = self._ask_to_stop_claude(
                f"ลบ {skill_id} ", f"ลบ {skill_id} ไหม", f"{effect}\n\n{left}", "ลบ"
            )
        dialog = ConfirmDialog(*texts, self.skills_dialog, danger=True)
        if dialog.exec():
            asyncio.create_task(self._delete_skill_async(skill_id, version, folders, user_id, stop))

    async def _delete_skill_async(self, skill_id: str, version: str, folders, user_id: int,
                                  stop_claude: bool) -> None:
        try:
            # Waits for a running request, so no task loses the skill it is using.
            async with self.controller.task_lock:
                if version == "active":
                    await self._stop_claude(user_id, stop_claude)
                await self.controller.registry.delete_skill(skill_id, version, folders)
        except (ValueError, OSError) as error:
            self._show_error(f"ลบ Skill ไม่สำเร็จ: {error}")
            return
        await self._refresh_skills_dialog(f"ลบ {skill_id} แล้ว")
        if version == "active":
            await self.controller.prepare_skills()

    def _restore_skill(self, skill_id: str, source: str) -> None:
        user_id = self.state.current_user_id
        tag = None  # the group to put it under; None: as it is
        if source.startswith("shared:"):
            sender_id = int(source.removeprefix("shared:"))
            sender = self._sender_names().get(sender_id, "?")
            name = f"ฉบับที่ {sender} แชร์มา"
            registry = self.controller.registry
            shared = registry.versions(source).get(skill_id)
            if shared is None:
                self._show_error(f"ไม่มี Skill ชื่อ {skill_id}")
                return
            own = registry.own_tag(skill_id)
            groups = None if own is not None else [
                skill.tag for kind in ("active", "saved", "default")
                for skill in registry.versions(kind).values()
            ]
            stop, texts = self._ask_to_stop_claude(
                f"ใช้ {skill_id} จาก {sender} ",
                f"ใช้ {skill_id} จาก {sender} ไหม",
                "Skill เป็นโปรแกรมที่ทำงานบนเครื่องนี้ได้จริง ใช้เฉพาะจากคนที่ไว้ใจ\n\n"
                + ("ฉบับที่ใช้อยู่ตอนนี้จะหายไป ถ้ายังไม่ได้บันทึก" if skill_id in registry.definitions
                   else "ตอนนี้คุณยังไม่มี Skill นี้ใช้งานอยู่"),
                "นำมาใช้",
            )
            dialog = UseSharedDialog(
                *texts, own if own is not None else shared.tag, groups, self.skills_dialog
            )
        else:
            name = "ฉบับที่บันทึกไว้" if source == "saved" else "ฉบับเริ่มต้นของระบบ"
            stop, texts = self._ask_to_stop_claude(
                f"เปลี่ยน {skill_id} ",
                "คืนค่า Skill",
                f"คืนค่า {skill_id} เป็น{name}? ฉบับที่ใช้อยู่ตอนนี้จะหายไป ถ้ายังไม่ได้บันทึก",
                "คืนค่า",
            )
            dialog = ConfirmDialog(*texts, self.skills_dialog)
        folders = self.controller.registry.folders
        if dialog.exec():
            if source.startswith("shared:"):
                tag = dialog.tag
            asyncio.create_task(
                self._restore_skill_async(skill_id, source, name, folders, tag, user_id, stop)
            )

    async def _restore_skill_async(self, skill_id: str, source: str, name: str, folders,
                                   tag: str | None, user_id: int, stop_claude: bool) -> None:
        try:
            # Waits for a running request, so no task uses the skill as it is replaced.
            async with self.controller.task_lock:
                await self._stop_claude(user_id, stop_claude)
                if tag is not None and self.controller.registry.folders == folders:
                    self.controller.registry.set_shared_tag(skill_id, source, tag)
                await self.controller.registry.restore_skill(skill_id, source, folders)
        except (ValueError, OSError) as error:
            self._show_error(f"คืนค่า Skill ไม่สำเร็จ: {error}")
            return
        # On, also when it was switched off before: the user has just asked for it.
        self.database.set_skill_enabled(user_id, skill_id, True)
        if self.state.current_user_id == user_id:
            self.skill_choices[skill_id] = True
        await self._refresh_skills_dialog(f"เปลี่ยน {skill_id} เป็น{name}แล้ว")
        await self.controller.prepare_skills()

    def _on_skill_toggled(self, skill_id: str, enabled: bool) -> None:
        user_id = self.state.current_user_id
        if user_id is None:
            return
        self.skill_choices[skill_id] = enabled
        self.database.set_skill_enabled(user_id, skill_id, enabled)
        asyncio.create_task(self.controller.prepare_skills())

    def report_last_turn(self) -> None:
        turn, self.last_turn = self.last_turn, None
        self.window.chat.hide_report_button()
        if turn is None or self.state.current_user_id is None:
            return
        if self.skill_builder_task is not None and not self.skill_builder_task.done():
            self.window.chat.show_activity_error("กำลังแก้ไขจากรายงานก่อนหน้าอยู่ กรุณารอสักครู่")
            return
        self.skill_builder_task = asyncio.create_task(
            self._fix_from_report(turn, self.state.current_user_id)
        )

    async def _fix_from_report(self, turn: dict, user_id: int) -> None:
        """Claude checks the reported request and fixes skills if needed,
        while the user keeps using the system."""
        self.window.chat.add_message("ส่งรายงานให้ Claude ตรวจแล้ว ระหว่างนี้ใช้งานต่อได้ครับ", "assistant")
        request = (
            "The user pressed the report button after this request. Find what went "
            "wrong, if anything, and fix it.\n\n"
            + json.dumps(turn, ensure_ascii=False, indent=2)
        )
        self.claude_fixing = user_id
        try:
            result = await self.controller.build_skills(
                request, progress=lambda text: self.window.chat.show_activity_error(text)
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"SKILL BUILDER ERROR: {error}")
            result = {"status": "failed", "message": "ตรวจรายงานไม่สำเร็จครับ", "error": str(error)}
        finally:
            self.claude_fixing = None
        if self.database.get_user(user_id) is None:
            return  # the account was deleted meanwhile
        # A new skill is on, also when one of the same name was once switched off.
        for skill_id in result.get("created", []):
            await asyncio.to_thread(self.database.set_skill_enabled, user_id, skill_id, True)
            if self.state.current_user_id == user_id:
                self.skill_choices[skill_id] = True
        if result.get("installed") and self.state.current_user_id == user_id:
            # Told only when the next request can use the change without waiting.
            await self.controller.prepare_skills(result["installed"])
            if self.skills_dialog is not None and self.skills_dialog.isVisible():
                await self._refresh_skills_dialog()  # left open meanwhile
        # Kept with the report, so what Claude did can be looked at later.
        reports = self.project_root / "data" / "users" / str(user_id) / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        path = reports / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_text(json.dumps({"turn": turn, "result": result}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        if self.state.current_user_id == user_id and result.get("message"):
            self.window.chat.add_message("ผลการตรวจรายงาน: " + result["message"], "assistant")

    def open_profile_menu(self, anchor) -> None:
        admin = self.database.is_admin(self.state.current_user_id)
        self.window.show_profile_menu(
            anchor,
            {
                **({"users": self.manage_users} if admin else {}),
                "rename": self.rename_user,
                "face": self.manage_face,
                "password": self.change_password,
                "recovery_code": self.new_recovery_code,
                "delete_account": self.delete_account,
                "lock": self.lock_by_user,
                "logout": self.logout,
                "text_size": self.change_text_size,
            },
        )

    def change_text_size(self, size: int) -> None:
        self.database.set_text_size(self.state.current_user_id, size)
        self.window.set_text_size(size)

    def _operation_finished(self, task: asyncio.Task) -> None:
        if self.current_operation is task:
            self.current_operation = None
        if not task.cancelled():
            try:
                task.exception()
            except Exception:
                pass

    def stop_current_operation(self) -> None:
        if self.operation_canceling or self.state.locked:
            return
        self.operation_canceling = True
        if self._room_running():
            self.room_task.cancel()
        self.window.chat.set_busy(True, "กำลังหยุดการทำงาน")
        asyncio.create_task(self._stop_current_operation())

    async def _stop_current_operation(self) -> None:
        task = self.current_operation
        was_transcribing = self.stt_in_progress
        self.push_to_talk_held = False
        self.push_to_talk_recording = False
        self.stt.request_cancel()
        if self.manual_recorder.recording:
            await asyncio.to_thread(self.manual_recorder.stop)
            self.window.chat.set_manual_recording(False)
        if task is not None and not task.done():
            task.cancel()
        cancellations = []
        if self.tts_ready:
            cancellations.append(self.audio_queue.cancel())
        if was_transcribing:
            cancellations.append(asyncio.to_thread(self.stt.cancel_current))
        try:
            cleanup_tasks = {
                asyncio.create_task(cancellation)
                for cancellation in cancellations
            }
            _done, pending_cleanup = await asyncio.wait(
                cleanup_tasks,
                timeout=5,
            )
            if pending_cleanup:
                print("STOP WARNING: cleanup ใช้เวลานานเกิน 5 วินาที")
                for cleanup_task in pending_cleanup:
                    cleanup_task.cancel()
            if task is not None:
                done, _pending = await asyncio.wait({task}, timeout=2)
                if not done:
                    print("STOP WARNING: task ยังไม่หยุดภายใน 2 วินาที")
                elif not task.cancelled():
                    try:
                        task.exception()
                    except Exception:
                        pass
        finally:
            if self.current_operation is task:
                self.current_operation = None
            self.state.assistant_busy = False
            self.stt_in_progress = False
            self.operation_canceling = False
            self.window.chat.set_busy(False)
            if (
                self.resume_voice_listener_after_push
                and self.state.voice_mode == "automatic"
                and self.state.microphone_enabled
            ):
                self._start_voice_listener()
            self.resume_voice_listener_after_push = False
            if was_transcribing:
                self.window.chat.show_activity_error("แปลงเสียงเป็นข้อความล้มเหลว")
