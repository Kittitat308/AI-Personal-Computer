from app.application_support import *


class AccountMixin:
    def open_sign_in(self) -> None:
        if self.account_dialog_open:
            return
        camera_was_enabled = self._suspend_camera_for_account_dialog()
        self.account_dialog_open = True
        dialog = FormDialog(
            "ลงชื่อเข้าใช้",
            [("ชื่อผู้ใช้", False), ("รหัสผ่าน", True)],
            self.window,
            secondary_text="ลืมรหัสผ่าน",
        )
        forgot_password = False

        def submit(values: list[str]) -> None:
            user = self.database.authenticate(values[0], values[1])
            if user is None:
                dialog.show_error("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
                return
            dialog.accept()
            self._login(user.id, user.username, user.nickname)

        dialog.submitted.connect(submit)

        def request_password_recovery() -> None:
            nonlocal forgot_password
            forgot_password = True
            dialog.reject()

        dialog.secondary_requested.connect(request_password_recovery)
        try:
            dialog.exec()
        finally:
            self.account_dialog_open = False
            self._restore_camera_after_account_dialog(camera_was_enabled)
        if forgot_password:
            QTimer.singleShot(0, self.open_password_recovery)

    def open_password_recovery(self) -> None:
        """From the login page: the user name and the recovery code."""
        if self.account_dialog_open:
            return
        self._open_code_recovery()

    def _open_code_recovery(self, username: str | None = None, face_user_id: int | None = None) -> None:
        """Ask for the recovery code; ``username`` is known when someone is signed in.
        With ``face_user_id`` that user may scan their face instead."""
        camera_was_enabled = self._suspend_camera_for_account_dialog()
        self.account_dialog_open = True
        fields = [] if username else [("ชื่อผู้ใช้", False)]
        dialog = FormDialog(
            "ลืมรหัสผ่าน",
            [*fields, ("รหัสกู้คืน", False)],
            self.window,
            submit_text="ถัดไป",
            secondary_text="ใช้ใบหน้าแทน" if face_user_id is not None else None,
        )
        dialog.inputs[-1].setPlaceholderText("XXXX-XXXX-XXXX")
        found = None
        use_face = False

        def switch_to_face() -> None:
            nonlocal use_face
            use_face = True
            dialog.reject()

        dialog.secondary_requested.connect(switch_to_face)

        def submit(values: list[str]) -> None:
            nonlocal found
            found = self.database.user_by_recovery_code(username or values[0], values[-1])
            if found is None:
                dialog.show_error(
                    "รหัสกู้คืนไม่ถูกต้อง" if username else "ชื่อผู้ใช้หรือรหัสกู้คืนไม่ถูกต้อง",
                    len(values) - 1,
                )
                return
            dialog.accept()

        dialog.submitted.connect(submit)
        try:
            dialog.exec()
        finally:
            self.account_dialog_open = False
            self._restore_camera_after_account_dialog(camera_was_enabled)
        if use_face:
            QTimer.singleShot(0, lambda: self._open_chat_face_recovery(face_user_id))
        elif found is not None:
            QTimer.singleShot(0, lambda: self._open_reset_password_form(found, code_used=True))

    def new_recovery_code(self) -> None:
        self._confirm_owner(
            "สร้างรหัสกู้คืนใหม่",
            "สร้างรหัส",
            lambda user: self._show_new_recovery_code(user.id),
        )

    def delete_account(self) -> None:
        self._confirm_owner("ลบบัญชี", "ถัดไป", self._delete_account_confirmed)

    def manage_users(self) -> None:
        """The admin (the first account made) sees every account and may delete the others."""
        if self.state.locked or not self.database.is_admin(self.state.current_user_id):
            return
        dialog = UsersDialog(self.database.list_users(), self.window)
        chosen = None

        def choose(user_id: int) -> None:
            nonlocal chosen
            chosen = self.database.get_user(user_id)
            dialog.accept()

        dialog.delete_requested.connect(choose)
        dialog.exec()
        if chosen is not None:
            self._confirm_owner(
                f"ลบบัญชี {chosen.nickname}",
                "ถัดไป",
                lambda admin: self._delete_other_confirmed(admin.id, chosen),
            )

    def _delete_other_confirmed(self, admin_id: int, user) -> None:
        if self._skill_builder_running():
            self._show_error("Claude กำลังแก้ Skill อยู่ กรุณาลบบัญชีหลังจากแก้เสร็จ")
            return
        dialog = ConfirmDialog(
            f"ลบบัญชี {user.nickname} ถาวรไหม",
            f"ใบหน้า Skill การตั้งค่า และข้อมูลทั้งหมดของ {user.username} "
            "จะถูกลบ และเอาคืนไม่ได้",
            "ลบบัญชี",
            self.window,
            danger=True,
        )
        if (
            dialog.exec()
            and not self.state.locked
            and not self.logout_in_progress
            and self.state.current_user_id == admin_id != user.id
            and self.database.is_admin(admin_id)
        ):
            asyncio.create_task(self._delete_other_user(user))

    def _skill_builder_running(self) -> bool:
        """It may still write into the folder of the user who sent the report."""
        return self.skill_builder_task is not None and not self.skill_builder_task.done()

    async def _delete_other_user(self, user) -> None:
        dialog = LoadingDialog("กำลังลบบัญชี", f"กำลังลบข้อมูลของ {user.nickname}...", self.window)
        dialog.show()
        try:
            error = await asyncio.to_thread(self._delete_user_data, user.id)
        except Exception as problem:
            error = f"ลบบัญชีไม่สำเร็จ: {problem}"
        finally:
            dialog.close()

        def show_result() -> None:
            if error:
                self._show_error(error)
            else:
                self._show_notice(
                    "ลบบัญชีแล้ว", f"ข้อมูลของ {user.nickname} ถูกลบออกจากเครื่องแล้ว", close_after=5
                )

        # Outside this task, because a popup that waits here would block the others.
        QTimer.singleShot(0, show_result)

    def _delete_account_confirmed(self, user) -> None:
        others = [other for other in self.database.list_users() if other.id != user.id]
        next_admin = (
            f"\n\n{others[0].nickname} จะเป็นผู้ดูแลเครื่องแทน"
            if others and self.database.is_admin(user.id)
            else ""
        )
        dialog = ConfirmDialog(
            f"ลบบัญชี {user.nickname} ถาวรไหม",
            "ใบหน้า รหัสกู้คืน การตั้งค่า รายงาน และการเข้าสู่ระบบเว็บไซต์ของบัญชีนี้"
            "จะถูกลบทั้งหมด และเอาคืนไม่ได้" + next_admin,
            "ลบบัญชี",
            self.window,
            danger=True,
        )
        if dialog.exec() and not self.logout_in_progress and self.state.current_user_id == user.id:
            self.logout_in_progress = True
            asyncio.create_task(self._logout_to_login(delete_user_id=user.id))

    def _delete_user_data(self, user_id: int) -> str:
        """Remove the account and its folder; an error text when files are left."""
        self.database.delete_user(user_id)
        directory = self.project_root / "data" / "users" / str(user_id)
        for _ in range(20):  # the browser may hold its files a moment after closing
            shutil.rmtree(directory, ignore_errors=True)
            if not directory.exists():
                return ""
            time.sleep(0.25)
        print(f"DELETE ACCOUNT: files left in {directory}")
        return "ลบบัญชีแล้ว แต่ลบไฟล์บางส่วนไม่สำเร็จ"

    def _confirm_owner(self, title: str, submit_text: str, confirmed) -> None:
        """Call ``confirmed(user)`` after the password or a face scan shows that it is
        really the owner, not someone at a computer left signed in."""
        user_id = self.state.current_user_id
        dialog = FormDialog(
            title,
            [("รหัสผ่านปัจจุบัน", True)],
            self.window,
            submit_text=submit_text,
            secondary_text="ใช้ใบหน้าแทน" if self._can_scan_face(user_id) else None,
        )
        owner = None
        use_face = False

        def switch_to_face() -> None:
            nonlocal use_face
            use_face = True
            dialog.reject()

        dialog.secondary_requested.connect(switch_to_face)

        def submit(values: list[str]) -> None:
            nonlocal owner
            owner = self.database.authenticate(self.state.current_username, values[0])
            if owner is None:
                dialog.show_error("รหัสผ่านปัจจุบันไม่ถูกต้อง")
                return
            dialog.accept()

        dialog.submitted.connect(submit)
        dialog.exec()
        if use_face:
            QTimer.singleShot(0, lambda: self._open_chat_face_recovery(user_id, confirmed))
        elif owner is not None:
            confirmed(owner)

    def _can_scan_face(self, user_id: int) -> bool:
        return self.state.camera_enabled and self.database.user_has_face_profiles(user_id)

    def _show_new_recovery_code(self, user_id: int) -> None:
        if self.state.locked:
            return  # locked while the popup before it was open
        RecoveryCodeDialog(self.database.new_recovery_code(user_id), self.window).exec()

    def _schedule_recovery_scan(self) -> None:
        if (
            self.recovery_dialog is None
            or self.recovery_scan_running
            or not self.state.camera_enabled
        ):
            return
        frame = None if self.latest_frame is None else self.latest_frame.copy()
        self.recovery_scan_running = True
        asyncio.create_task(self._recovery_scan(frame))

    async def _recovery_scan(self, frame) -> None:
        try:
            if self.recovery_face_count < 2:
                detected = await asyncio.to_thread(self.face.has_face, frame)
                if not detected:
                    self.recovery_face_count = 0
                    if self.recovery_dialog is not None:
                        self.recovery_dialog.status.setText("มองกล้องเพื่อยืนยันตัวตน")
                    return
                self.recovery_face_count += 1
                if self.recovery_dialog is not None:
                    self.recovery_dialog.status.setText(
                        f"กำลังยืนยันใบหน้า {self.recovery_face_count} จาก 3"
                    )
                return

            result = await asyncio.to_thread(self.face.extract_largest, frame)
            if not result.detected:
                self.recovery_face_count = 0
                if self.recovery_dialog is not None:
                    self.recovery_dialog.status.setText("มองกล้องเพื่อยืนยันตัวตน")
                return

            self.recovery_face_count = 0
            user = await asyncio.to_thread(self.face.recognize, result.embedding)
            if user is None:
                if self.recovery_dialog is not None:
                    self.recovery_dialog.status.setText("ไม่พบใบหน้าที่ลงทะเบียนไว้")
                return
            if (
                self.recovery_target_user_id is not None
                and user.id != self.recovery_target_user_id
            ):
                if self.recovery_dialog is not None:
                    self.recovery_dialog.status.setText(
                        "ใบหน้าไม่ตรงกับบัญชีที่กำลังใช้งาน"
                    )
                return

            self.recovery_timer.stop()
            if self.recovery_dialog is None:
                return  # cancelled while the last picture was being checked
            confirmed = self.recovery_confirmed
            self.recovery_dialog.accept()
            QTimer.singleShot(0, lambda: confirmed(user))
        except Exception as error:
            self._show_error(f"ยืนยันใบหน้าไม่สำเร็จ: {error}")
        finally:
            self.recovery_scan_running = False

    def _recovery_closed(self) -> None:
        self.recovery_timer.stop()
        self.recovery_dialog = None
        self.recovery_face_count = 0
        self.recovery_scan_running = False
        self.recovery_target_user_id = None

    def _start_chat_password_recovery(self) -> None:
        user_id = self.state.current_user_id
        if user_id is None:
            return
        user = self.database.get_user(user_id)
        if user is None:
            self._show_error("ไม่พบบัญชีผู้ใช้")
            return

        can_scan = self._can_scan_face(user_id)
        # The code first: the light or the camera may not be good enough for a scan.
        if self.database.has_recovery_code(user_id):
            self._open_code_recovery(user.username, user_id if can_scan else None)
            return
        if can_scan:
            self._open_chat_face_recovery(user_id)
            return
        if self.database.user_has_face_profiles(user_id):
            self._show_error("กรุณาเปิดกล้องก่อนกู้คืนรหัสผ่านด้วยใบหน้า")
            return
        self._show_error("บัญชีนี้ยังไม่มีใบหน้าหรือรหัสกู้คืน")

    def _open_chat_face_recovery(self, user_id: int, confirmed=None) -> None:
        """Scan the signed-in user's face, then call ``confirmed(user)``: a new
        password unless told otherwise."""
        if self.recovery_dialog is not None or self.account_dialog_open:
            return
        self.recovery_face_count = 0
        self.recovery_target_user_id = user_id
        self.recovery_confirmed = confirmed or self._open_reset_password_form
        dialog = FaceScanDialog(
            self.window,
            title_text="ยืนยันใบหน้า",
            status_text="มองกล้องเพื่อยืนยันตัวตน",
            show_next_button=False,
            show_retry_button=False,
        )
        self.recovery_dialog = dialog
        dialog.finished.connect(self._recovery_closed)
        self.recovery_timer.start()
        dialog.open()

    def _open_reset_password_form(self, user, code_used: bool = False) -> None:
        camera_was_enabled = self._suspend_camera_for_account_dialog()
        self.account_dialog_open = True
        dialog = FormDialog(
            f"ตั้งรหัสผ่านใหม่สำหรับ {user.nickname}",
            [("รหัสผ่านใหม่", True), ("ยืนยันรหัสผ่านใหม่", True)],
            self.window,
        )

        def submit(values: list[str]) -> None:
            if values[0] != values[1]:
                dialog.show_error("รหัสผ่านใหม่ไม่ตรงกัน")
                return
            try:
                self.database.reset_password(user.id, values[0])
            except ValueError as error:
                dialog.show_error(str(error))
                return
            dialog.accept()
            self.unlock()  # from the lock page this proved to be the owner
            self._show_notice(
                "เปลี่ยนรหัสผ่านแล้ว",
                "รหัสกู้คืนเดิมใช้ไปแล้ว หน้าถัดไปจะแสดงรหัสกู้คืนใหม่"
                if code_used
                else "ครั้งต่อไปให้ใช้รหัสผ่านใหม่",
                close_after=0 if code_used else 5,
            )
            if code_used:  # a code works only once
                self._show_new_recovery_code(user.id)
            if not self.state.logged_in:
                self.window.login.status.setText("เปลี่ยนรหัสผ่านสำเร็จ กรุณาลงชื่อเข้าใช้")

        dialog.submitted.connect(submit)
        try:
            dialog.exec()
        finally:
            self.account_dialog_open = False
            self._restore_camera_after_account_dialog(camera_was_enabled)

    def open_registration_without_face(self) -> None:
        self._open_registration_form([])

    def open_registration_with_face(self, embedding: np.ndarray) -> None:
        self._open_registration_form([embedding], includes_face=True)

    def _schedule_registration_scan(self) -> None:
        if (
            self.registration_dialog is None
            or self.registration_scan_running
            or self.state.assistant_busy
        ):
            return
        frame = None if self.latest_frame is None else self.latest_frame.copy()
        self.registration_scan_running = True
        asyncio.create_task(self._registration_scan(frame))

    async def _registration_scan(self, frame) -> None:
        try:
            result = await asyncio.to_thread(self.face.extract_for_enrollment, frame)
            if not result.detected or result.embedding is None:
                self.registration_embeddings.clear()
                if self.registration_dialog is not None:
                    self.registration_dialog.status.setText(
                        result.reason or "มองกล้องเพื่อสแกนใบหน้า"
                    )
                return
            self.registration_embeddings.append(result.embedding)
            if self.registration_dialog is not None:
                self.registration_dialog.status.setText(
                    f"กำลังสแกนใบหน้า {len(self.registration_embeddings)} จาก 3"
                )
            if len(self.registration_embeddings) >= 3 and self.registration_dialog is not None:
                self.registration_timer.stop()
                completed_pixmap = numpy_to_pixmap(self.face.frame_to_rgb(frame))
                self.registration_dialog.set_complete(completed_pixmap)
        except Exception as error:
            self._show_error(f"สแกนใบหน้าไม่สำเร็จ: {error}")
        finally:
            self.registration_scan_running = False

    def _registration_closed(self) -> None:
        self.registration_timer.stop()
        self.registration_dialog = None
        self.registration_scan_running = False

    def _open_registration_form(
        self,
        embeddings: list[np.ndarray],
        includes_face: bool = False,
    ) -> None:
        if self.account_dialog_open:
            return
        camera_was_enabled = self._suspend_camera_for_account_dialog()
        self.account_dialog_open = True
        dialog = FormDialog(
            "สมัครบัญชีด้วยใบหน้า" if includes_face else "สมัครบัญชี",
            [
                ("ชื่อผู้ใช้ (อังกฤษตัวเล็กและตัวเลข)", False, True, "ชื่อผู้ใช้"),
                ("ชื่อเล่น", False, True, "ชื่อเล่น"),
                ("รหัสผ่าน", True, True, "รหัสผ่าน"),
                ("ยืนยันรหัสผ่าน", True, True, "ยืนยันรหัสผ่าน"),
            ],
            self.window,
        )

        def submit(values: list[str]) -> None:
            validation = self.database.validate_new_user(*values[:3])
            field_indexes = {
                "username": 0,
                "nickname": 1,
                "password": 2,
            }
            field_errors = {
                field_indexes[name]: message
                for name, message in validation.items()
            }
            if values[2] != values[3]:
                field_errors[3] = "รหัสผ่านไม่ตรงกัน"
            if field_errors:
                dialog.show_errors(field_errors)
                return
            try:
                user = self.database.create_user(
                    values[0],
                    values[1],
                    values[2],
                    embeddings,
                )
            except ValueError as error:
                dialog.show_error(str(error))
                return
            dialog.accept()
            self._show_new_recovery_code(user.id)
            self._login(user.id, user.username, user.nickname)

        dialog.submitted.connect(submit)
        try:
            dialog.exec()
        finally:
            self.account_dialog_open = False
            self._restore_camera_after_account_dialog(camera_was_enabled)

    def _suspend_camera_for_account_dialog(self) -> bool:
        # Only the login page looks for faces to sign in; in a chat the camera stays on.
        if not self.state.camera_enabled or self.state.logged_in:
            return False
        self.preview_timer.stop()
        self.login_timer.stop()
        self.face.close_camera()
        self.latest_frame = None
        self.login_face_count = 0
        self.state.camera_enabled = False
        return True

    def _restore_camera_after_account_dialog(self, should_restore: bool) -> None:
        if (
            not should_restore
            or self.shutdown_started
            or self.state.logged_in
            or not self.state.camera_available
        ):
            return
        try:
            self.face.open_camera()
            self.state.camera_enabled = True
            self.preview_timer.start()
            self.login_timer.start()
        except Exception as error:
            self.state.camera_available = False
            self.state.camera_enabled = False
            self.window.login.camera.setText("ไม่พบกล้อง")
            self._show_error(f"เปิดกล้องกลับไม่สำเร็จ: {error}")
        finally:
            self._refresh_settings()

    def _login(self, user_id: int, username: str, nickname: str) -> None:
        self.state.login(user_id, username, nickname)
        self.state.voice_mode = "normal"
        self.login_face_count = 0
        self.presence_missing_count = 0
        self.window.chat.clear_messages()
        self.window.chat.set_nickname(nickname)
        self.window.chat.set_voice_mode("normal")
        self.window.show_chat()
        asyncio.create_task(self._enter_chat_session())

    def logout(self) -> None:
        if self.logout_in_progress:
            return
        self.logout_in_progress = True
        asyncio.create_task(self._logout_to_login())

    async def _logout_to_login(self, delete_user_id: int | None = None, next_user=None) -> None:
        dialog = LoadingDialog(
            "กำลังออกจากระบบ" if delete_user_id is None else "กำลังลบบัญชี",
            "กำลังตรวจสอบอุปกรณ์ก่อนกลับหน้าเข้าสู่ระบบ...",
            self.window,
        )
        dialog.show()
        errors: list[str] = []
        deleted = False
        try:
            if self.current_operation is not None and not self.current_operation.done():
                self.current_operation.cancel()
            await self._leave_chat_session()
            if delete_user_id is not None:
                # Only now: the skills and the browser no longer use the folder.
                try:
                    left = await asyncio.to_thread(self._delete_user_data, delete_user_id)
                    if left:
                        errors.append(left)
                    deleted = not left
                except Exception as error:
                    errors.append(f"ลบบัญชีไม่สำเร็จ: {error}")
            self.preview_timer.stop()
            self.login_timer.stop()
            await asyncio.to_thread(self.face.close_camera)
            self.lock_timer.stop()
            self.state.logout()
            self.presence_missing_count = 0
            self.latest_frame = None
            self.window.chat.clear_messages()
            self.window.chat.set_nickname("")
            self.window.set_text_size(0)
            errors.extend(await self._prepare_login_services())
            self._refresh_settings()
            self.window.login.camera.setText(
                "กำลังเปิดกล้อง..."
                if self.state.camera_available
                else "ไม่พบกล้อง"
            )
            self.window.show_login()
            await asyncio.sleep(0.05)
            camera_error = await self._open_login_camera()
            if camera_error:
                errors.append(camera_error)
            self._refresh_settings()
        finally:
            dialog.close()
            self.logout_in_progress = False
        if errors:
            self.window.login.status.setText("\n".join(errors))
        if next_user is not None and not self.shutdown_started:
            self._login(next_user.id, next_user.username, next_user.nickname)
        if deleted:
            # The face login waits until the notice is closed. It opens outside this
            # task, because a popup that waits here would block the others.
            self.account_dialog_open = True
            QTimer.singleShot(0, self._show_account_deleted)

    def _show_account_deleted(self) -> None:
        try:
            self._show_notice(
                "ลบบัญชีแล้ว", "ข้อมูลของบัญชีนี้ถูกลบออกจากเครื่องแล้ว", close_after=5
            )
        finally:
            self.account_dialog_open = False

