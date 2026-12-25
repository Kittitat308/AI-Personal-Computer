from app.application_support import *


LOCK_LOGOUT_SECONDS = 30 * 60
OTHER_FACE_PAUSE_SECONDS = 3  # before the next look after a face that is not the owner's
# Locked on purpose, the owner may still sit there: the camera unlocks only after they
# were gone this long, or after the mouse or a key is used (not in the first seconds).
OWNER_GONE_SECONDS = 10
IGNORE_INPUT_SECONDS = 5
OTHER_USER_SECONDS = 10  # how long the button for another account stays after its face
OTHER_USER_LOGIN_SECONDS = 30  # later than this the other user is recognised again


class LockMixin:
    """The lock page. The owner stays signed in: running work goes on and the
    conversation is kept, but nobody can give the AI a new request."""

    def lock_by_user(self) -> None:
        self.lock(on_purpose=True)

    def lock(self, on_purpose: bool = False) -> None:
        if (
            not self.state.logged_in
            or self.state.locked
            or self.logout_in_progress
            or self.shutdown_started
            or self.session_lock.locked()  # still signing in
        ):
            return
        self.state.locked = True
        self.locked_since = time.monotonic()
        self.lock_next_scan = 0.0
        self.lock_other_user = None
        self.lock_other_seen = 0.0
        self.latest_frame = None  # only pictures taken from now on can unlock
        use_camera = self._can_scan_face(self.state.current_user_id)
        self.lock_wait_for_owner = on_purpose and use_camera
        self.lock_face_seen = self.locked_since
        self.window.show_lock(self.state.current_nickname, use_camera, self.lock_wait_for_owner)
        self.lock_timer.start()
        asyncio.create_task(self._close_microphone_for_lock())

    def _on_lock_input(self) -> None:
        if time.monotonic() - self.locked_since >= IGNORE_INPUT_SECONDS:
            self._start_lock_scan()

    def _start_lock_scan(self) -> None:
        if self.state.locked and self.lock_wait_for_owner:
            self.lock_wait_for_owner = False
            self.window.lock.show_camera_hint(waiting=False)

    async def _close_microphone_for_lock(self) -> None:
        self.push_to_talk_held = False
        self.push_to_talk_recording = False
        self.resume_voice_listener_after_push = False
        if self.voice_listener is not None:
            await asyncio.to_thread(self.voice_listener.stop)
        if self.manual_recorder.recording:
            await asyncio.to_thread(self.manual_recorder.stop)
        self.window.chat.set_manual_recording(False)
        if not self.state.locked:  # already unlocked again
            self._resume_voice_listener()

    def _resume_voice_listener(self) -> None:
        if (
            self.state.logged_in
            and self.state.voice_mode == "automatic"
            and self.state.microphone_enabled
        ):
            self._start_voice_listener()

    def unlock(self) -> None:
        if not self.state.locked:
            return
        self.state.locked = False
        self.lock_timer.stop()
        self.lock_other_user = None
        self.presence_missing_count = 0
        self.window.lock.start("", False)
        self.window.show_chat()
        self._resume_voice_listener()

    def _unlock_with_password(self, password: str) -> None:
        if not self.state.locked:
            return
        if self.database.authenticate(self.state.current_username, password) is None:
            self.window.lock.show_error("รหัสผ่านไม่ถูกต้อง")
            return
        self.unlock()

    def _lock_forgot_password(self) -> None:
        if not self.state.locked or self.account_dialog_open:
            return
        if self.database.has_recovery_code(self.state.current_user_id):
            self._open_code_recovery(self.state.current_username)
        else:
            self.window.lock.show_error("บัญชีนี้ยังไม่มีรหัสกู้คืน")

    def _lock_tick(self) -> None:
        if not self.state.locked or self.logout_in_progress:
            return
        now = time.monotonic()
        if now - self.locked_since >= LOCK_LOGOUT_SECONDS and not self._work_running():
            self.window.close_popups()
            self.logout()
            return
        if self.lock_other_user is not None and now - self.lock_other_seen > OTHER_USER_SECONDS:
            if not self.account_dialog_open:
                self.lock_other_user = None
                self.window.lock.offer_user("")
        if (
            self.lock_check_running
            or now < self.lock_next_scan
            or self.account_dialog_open
            or not self._can_scan_face(self.state.current_user_id)
        ):
            return
        frame = None if self.latest_frame is None else self.latest_frame.copy()
        self.lock_check_running = True
        asyncio.create_task(self._lock_face_check(frame))

    def _work_running(self) -> bool:
        return self.state.assistant_busy or any(
            task is not None and not task.done()
            for task in (self.current_operation, self.skill_builder_task)
        )

    async def _lock_face_check(self, frame) -> None:
        try:
            if frame is None:
                return
            locked_since = self.locked_since
            user_id = self.state.current_user_id
            if self.lock_wait_for_owner:
                now = time.monotonic()
                if await asyncio.to_thread(self.face.has_face, frame):
                    self.lock_face_seen = now
                elif now - self.lock_face_seen >= OWNER_GONE_SECONDS:
                    self._start_lock_scan()
                return
            result = await asyncio.to_thread(self.face.extract_largest, frame)
            if not result.detected:
                return
            # The owner first, so someone who looks alike cannot keep them out.
            owner = await asyncio.to_thread(self.face.is_user, user_id, result.embedding)
            other = None
            if not owner:
                other = await asyncio.to_thread(self.face.recognize, result.embedding)
            if (
                not self.state.locked
                or self.locked_since != locked_since
                or self.logout_in_progress
                or self.account_dialog_open
            ):
                return  # something else happened while the picture was checked
            if owner:
                self.unlock()
                return
            self.lock_next_scan = time.monotonic() + OTHER_FACE_PAUSE_SECONDS
            if other is not None:
                self.lock_other_user = other
                self.lock_other_seen = time.monotonic()
                self.window.lock.offer_user(other.nickname)
        except Exception as error:
            print(f"LOCK FACE CHECK: {error}")  # the password still unlocks
        finally:
            self.lock_check_running = False

    def _switch_user(self) -> None:
        self._leave_owner("เปลี่ยนผู้ใช้", None)

    def _switch_to_other_user(self) -> None:
        if self.lock_other_user is not None:
            self._leave_owner(f"เข้าใช้เป็น {self.lock_other_user.nickname}", self.lock_other_user)

    def _leave_owner(self, title: str, next_user) -> None:
        """Sign the owner out after a warning; ``next_user`` was just recognised."""
        if not self.state.locked or self.logout_in_progress or self.account_dialog_open:
            return
        seen = self.lock_other_seen
        dialog = ConfirmDialog(
            f"{title}ไหม",
            f"{self.state.current_nickname} จะถูกออกจากระบบ "
            "บทสนทนาและงานที่เปิดค้างไว้จะหายไป",
            title,
            self.window,
            danger=True,
        )
        self.account_dialog_open = True
        try:
            confirmed = dialog.exec()
        finally:
            self.account_dialog_open = False
        if not confirmed or not self.state.locked or self.logout_in_progress:
            return
        if time.monotonic() - seen > OTHER_USER_LOGIN_SECONDS:
            next_user = None  # someone else may sit there now; the login page looks again
        self.logout_in_progress = True
        asyncio.create_task(self._logout_to_login(next_user=next_user))
