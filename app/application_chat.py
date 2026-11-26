from app.application_support import *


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
            except Exception as error:
                errors.append(f"เตรียมข้อมูลผู้ใช้ไม่สำเร็จ: {error}")

            try:
                settings = await asyncio.to_thread(
                    self.database.get_device_settings,
                    user_id,
                )
                self.state.voice_mode = "normal"
                self.window.chat.set_voice_mode("normal")
                self.login_timer.stop()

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
                self._refresh_settings()

    def _on_typed_message(self, text: str) -> None:
        if self.current_operation is not None and not self.current_operation.done():
            return
        self.current_operation = asyncio.create_task(self.process_message(text))
        self.current_operation.add_done_callback(self._operation_finished)

    def _on_utterance(self, audio) -> None:
        if self.state.assistant_busy or not self.state.logged_in:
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
            await self.process_message(text, busy_already=True)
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

    async def process_message(self, text: str, busy_already: bool = False) -> None:
        if self.state.assistant_busy and not busy_already:
            return
        self.state.assistant_busy = True
        self.window.chat.set_busy(True, "AI กำลังประมวลผล")
        self.window.chat.add_message(text, "user")
        try:
            if self.ai_start is not None and not self.ai_start.done():
                self.window.chat.set_busy(True, "กำลังโหลด AI")
                await asyncio.shield(self.ai_start)
                self.window.chat.set_busy(True, "AI กำลังประมวลผล")
            chat = await self.controller.generate_chat(text)
            task = chat["task"]
            if task is None:
                self.window.chat.add_message(chat["respond"], "assistant")
                self._speak(chat["respond"])
            else:
                # When a skill runs, only its answer is shown and spoken: Chat's
                # own reply was written before the skill ran and can be wrong.
                worker = await self.controller.execute_worker(task)
                self.window.chat.add_message(worker["response"], "result")
                self._speak(worker["response"])
            if self.state.tts_enabled:
                self.window.chat.set_busy(True, "กำลังสร้างเสียงตอบกลับ")
                await self.audio_queue.wait_until_idle()
        except Exception as error:
            self._show_error(f"เกิดข้อผิดพลาด: {error}")
        finally:
            if not self.operation_canceling:
                self.state.assistant_busy = False
                self.window.chat.set_busy(False)

    def _speak(self, text: str) -> None:
        if self.state.tts_enabled:
            self.audio_queue.enqueue(text)

    def open_profile_menu(self, anchor) -> None:
        self.window.show_profile_menu(
            anchor,
            {
                "rename": self.rename_user,
                "face": self.manage_face,
                "password": self.change_password,
                "logout": self.logout,
            },
        )

    def _operation_finished(self, task: asyncio.Task) -> None:
        if self.current_operation is task:
            self.current_operation = None
        if not task.cancelled():
            try:
                task.exception()
            except Exception:
                pass

    def stop_current_operation(self) -> None:
        if self.operation_canceling:
            return
        self.operation_canceling = True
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
