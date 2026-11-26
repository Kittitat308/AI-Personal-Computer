from app.ui_common import *
from app.ui_dialogs import (
    FaceScanDialog,
    FormDialog,
    LoadingDialog,
    LoginPage,
    NoticeDialog,
    OtpDialog,
)


REPORT_BUTTON_MS = 10_000


class ChatPage(QWidget):
    message_submitted = Signal(str)
    profile_requested = Signal(object)
    toggle_requested = Signal(str, bool)
    voice_mode_changed = Signal(str)
    manual_mic_requested = Signal(bool)
    stop_requested = Signal()
    report_requested = Signal()
    skills_requested = Signal()

    def __init__(self):
        super().__init__()
        self._busy = False
        self._manual_recording = False
        self._voice_mode = "normal"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 12)
        top = QFrame()
        top.setObjectName("topBar")
        top_layout = QHBoxLayout(top)
        title = QLabel("AI Personal Computer")
        title.setObjectName("title")
        top_layout.addWidget(title)
        top_layout.addStretch()
        outer.addWidget(top)

        center = QHBoxLayout()
        center.setSpacing(14)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(300)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(14, 14, 14, 14)
        sidebar_layout.setSpacing(12)
        self.device_rows = {}
        for key, icon, label in (
            ("camera", "camera", "กล้อง"),
            ("microphone", "microphone", "ไมโครโฟน"),
            ("tts", "speaker", "เสียง"),
            ("claude", "settings", "Claude CLI"),
        ):
            card = QFrame()
            card.setObjectName("deviceCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 12, 10)
            icon_label = QLabel()
            icon_label.setObjectName("deviceIcon")
            icon_label.setPixmap(make_icon(icon, 28).pixmap(28, 28))
            icon_label.setFixedSize(32, 32)
            icon_label.setAlignment(Qt.AlignCenter)
            name = QLabel(label)
            name.setStyleSheet("font-weight:600;")
            availability = QLabel("●")
            toggle = ToggleSwitch()
            toggle.toggled.connect(
                lambda value, item=key: self.toggle_requested.emit(item, value)
            )
            row.addWidget(icon_label)
            row.addWidget(name)
            row.addStretch()
            row.addWidget(availability)
            row.addWidget(toggle)
            sidebar_layout.addWidget(card)
            self.device_rows[key] = (availability, toggle)

        mode_card = QFrame()
        mode_card.setObjectName("deviceCard")
        mode_layout = QVBoxLayout(mode_card)
        mode_layout.setContentsMargins(14, 12, 14, 14)
        mode_layout.addWidget(QLabel("โหมดรับเสียง"))
        mode_buttons = QHBoxLayout()
        self.auto_mode_button = QPushButton("อัตโนมัติ")
        self.normal_mode_button = QPushButton("ปกติ")
        self.auto_mode_button.setCheckable(True)
        self.normal_mode_button.setCheckable(True)
        self.auto_mode_button.setObjectName("modeButton")
        self.normal_mode_button.setObjectName("modeButton")
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.auto_mode_button)
        self.mode_group.addButton(self.normal_mode_button)
        self.normal_mode_button.setChecked(True)
        self.auto_mode_button.clicked.connect(
            lambda: self.voice_mode_changed.emit("automatic")
        )
        self.normal_mode_button.clicked.connect(
            lambda: self.voice_mode_changed.emit("normal")
        )
        mode_buttons.addWidget(self.auto_mode_button)
        mode_buttons.addWidget(self.normal_mode_button)
        mode_layout.addLayout(mode_buttons)
        sidebar_layout.addWidget(mode_card)
        self.skills_button = QPushButton("  จัดการ Skill")
        self.skills_button.setIcon(make_icon("settings", 22))
        self.skills_button.setIconSize(QSize(22, 22))
        self.skills_button.clicked.connect(self.skills_requested)
        sidebar_layout.addWidget(self.skills_button)
        sidebar_layout.addStretch()
        self.profile_button = ProfileButton("ผู้ใช้")
        self.profile_button.clicked.connect(
            lambda: self.profile_requested.emit(self.profile_button)
        )
        sidebar_layout.addWidget(self.profile_button)
        center.addWidget(sidebar)

        column = QVBoxLayout()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("panel")
        self.messages = QWidget()
        self.messages_layout = QVBoxLayout(self.messages)
        self.messages_layout.setContentsMargins(34, 26, 34, 26)
        self.messages_layout.addStretch()
        self.scroll.setWidget(self.messages)
        column.addWidget(self.scroll, 1)

        composer = QFrame()
        composer.setObjectName("composer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(12, 10, 12, 10)
        composer_layout.setSpacing(8)
        self.input = MessageInput()
        self.input.setPlaceholderText("พิมพ์ข้อความ...")
        self.input.setMinimumHeight(54)
        self.input.setMaximumHeight(110)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input.submit_requested.connect(self._submit)
        self.input.textChanged.connect(self._update_send_enabled)
        self.mic_button = QPushButton("●")
        self.mic_button.setObjectName("micButton")
        self.mic_button.setFixedWidth(68)
        self.mic_button.setIcon(make_icon("microphone", 25))
        self.mic_button.setIconSize(QSize(25, 25))
        self.mic_button.setText("")
        self.mic_button.clicked.connect(self._toggle_manual_mic)
        self.send_button = QPushButton("ส่ง")
        self.send_button.setObjectName("primary")
        self.send_button.setEnabled(False)
        self.send_button.clicked.connect(self._primary_action)
        input_grid = QGridLayout()
        input_grid.setHorizontalSpacing(10)
        input_grid.setVerticalSpacing(8)
        input_grid.setColumnStretch(0, 1)
        input_grid.addWidget(self.input, 0, 0)
        input_grid.addWidget(self.mic_button, 0, 1)
        input_grid.addWidget(self.send_button, 0, 2)
        composer_layout.addLayout(input_grid)
        self.activity_status = QLabel("")
        self.activity_status.setAlignment(Qt.AlignRight)
        self.activity_status.setObjectName("activityStatus")
        # Shown for a while after each answer, so the user can report a wrong one.
        self.report_button = QPushButton("รายงานปัญหา")
        self.report_button.setObjectName("report")
        self.report_button.setToolTip("ส่งคำสั่งและคำตอบรอบนี้ให้ระบบตรวจและแก้ไข")
        self.report_button.setVisible(False)
        self.report_button.clicked.connect(self._report)
        self.report_timer = QTimer(self)
        self.report_timer.setSingleShot(True)
        self.report_timer.setInterval(REPORT_BUTTON_MS)
        self.report_timer.timeout.connect(self.hide_report_button)
        status_row = QHBoxLayout()
        status_row.addWidget(self.activity_status, 1)
        status_row.addWidget(self.report_button)
        column.addLayout(status_row)
        column.addWidget(composer)
        center.addLayout(column, 1)
        outer.addLayout(center, 1)

    def _primary_action(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        else:
            self._submit()

    def show_report_button(self) -> None:
        self.report_button.setVisible(True)
        self.report_timer.start()

    def hide_report_button(self) -> None:
        self.report_timer.stop()
        self.report_button.setVisible(False)

    def _report(self) -> None:
        self.hide_report_button()
        self.report_requested.emit()

    def _toggle_manual_mic(self) -> None:
        if not self.mic_button.isEnabled() or self._busy:
            return
        self.manual_mic_requested.emit(not self._manual_recording)

    def _submit(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            self.input.clear()
            self.message_submitted.emit(text)

    def _update_send_enabled(self) -> None:
        if not self._busy:
            self.send_button.setEnabled(
                self.input.isEnabled()
                and bool(self.input.toPlainText().strip())
            )

    def append_transcript(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        current = self.input.toPlainText()
        separator = " " if current and not current[-1].isspace() else ""
        self.input.setPlainText(current + separator + cleaned)
        cursor = self.input.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.input.setTextCursor(cursor)
        self.input.setFocus()

    def add_message(self, text: str, role: str) -> None:
        row = QHBoxLayout()
        message = QWidget()
        message_layout = QVBoxLayout(message)
        message_layout.setContentsMargins(0, 0, 0, 0)
        message_layout.setSpacing(4)
        bubble = QLabel(text)
        bubble.setWordWrap(True)
        bubble.setMaximumWidth(620)
        bubble.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        bubble.setCursor(Qt.IBeamCursor)
        footer = self._message_footer(text)
        if role == "user":
            bubble.setStyleSheet("background:#075bb5;border:1px solid #1597ff;border-radius:18px;padding:14px 18px;font-size:14px;")
            message_layout.addWidget(bubble, alignment=Qt.AlignRight)
            message_layout.addWidget(footer, alignment=Qt.AlignRight)
            row.addStretch()
            row.addWidget(message)
        elif role == "result":
            bubble.setStyleSheet("background:#092b35;border:1px solid #16a79e;border-radius:18px;padding:14px 18px;font-size:14px;")
            message_layout.addWidget(bubble, alignment=Qt.AlignLeft)
            message_layout.addWidget(footer, alignment=Qt.AlignLeft)
            row.addWidget(message)
            row.addStretch()
        else:
            bubble.setStyleSheet("background:#15273c;border:1px solid #607998;border-radius:18px;padding:14px 18px;font-size:14px;")
            message_layout.addWidget(bubble, alignment=Qt.AlignLeft)
            message_layout.addWidget(footer, alignment=Qt.AlignLeft)
            row.addWidget(message)
            row.addStretch()
        self.messages_layout.insertLayout(self.messages_layout.count() - 1, row)
        self.messages_layout.activate()
        self.messages.adjustSize()
        self._schedule_scroll_to_bottom(message)

    def _message_footer(self, text: str) -> QWidget:
        footer = QWidget()
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        timestamp = QLabel(datetime.now().strftime("%H:%M"))
        timestamp.setStyleSheet("color:#7890ad;font-size:12px;")

        copy_button = QPushButton()
        copy_button.setIcon(make_icon("copy", 14, "#7890ad"))
        copy_button.setIconSize(QSize(14, 14))
        copy_button.setFixedSize(20, 20)
        copy_button.setCursor(Qt.PointingHandCursor)
        copy_button.setToolTip("คัดลอกข้อความ")
        copy_button.setStyleSheet(
            "QPushButton { background:transparent; border:none; padding:2px; }"
            "QPushButton:hover { background:#19324d; border-radius:4px; }"
        )
        copy_button.clicked.connect(
            lambda _checked=False, value=text, button=copy_button: self._copy_message(
                value, button
            )
        )

        layout.addWidget(timestamp)
        layout.addWidget(copy_button)
        return footer

    @staticmethod
    def _copy_message(text: str, button: QPushButton) -> None:
        QApplication.clipboard().setText(text)
        generation = int(button.property("copyGeneration") or 0) + 1
        button.setProperty("copyGeneration", generation)
        button.setIcon(make_icon("check", 14, "#43e78f"))
        button.setToolTip("คัดลอกแล้ว")

        def restore() -> None:
            try:
                if button.property("copyGeneration") != generation:
                    return
                button.setIcon(make_icon("copy", 14, "#7890ad"))
                button.setToolTip("คัดลอกข้อความ")
            except RuntimeError:
                pass

        QTimer.singleShot(1000, restore)

    def _schedule_scroll_to_bottom(self, latest: QWidget) -> None:
        def reveal_latest() -> None:
            self.messages_layout.activate()
            self.messages.adjustSize()
            self.scroll.ensureWidgetVisible(latest, 0, 0)
            self._scroll_to_bottom()

        for delay in (0, 50, 150):
            QTimer.singleShot(delay, reveal_latest)

    def _scroll_to_bottom(self) -> None:
        scrollbar = self.scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def set_busy(self, busy: bool, status: str = "AI กำลังประมวลผล") -> None:
        self._busy = busy
        self.input.setEnabled(not busy)
        self.mic_button.setEnabled(
            not busy
            and self._voice_mode == "normal"
            and self.device_rows["microphone"][1].isChecked()
        )
        self.activity_status.setStyleSheet("")
        self.activity_status.setText(("◯  " + status) if busy else "")
        self.send_button.setText("หยุด" if busy else "ส่ง")
        self.send_button.setObjectName("stop" if busy else "primary")
        self.send_button.style().unpolish(self.send_button)
        self.send_button.style().polish(self.send_button)
        self.send_button.setEnabled(True if busy else bool(self.input.toPlainText().strip()))
        self._update_send_enabled()

    def show_activity_error(self, message: str, duration_ms: int = 3000) -> None:
        text = "◯  " + message
        self.activity_status.setStyleSheet("color:#ff6b72;padding:2px 12px;")
        self.activity_status.setText(text)

        def clear_if_current() -> None:
            if not self._busy and self.activity_status.text() == text:
                self.activity_status.clear()
                self.activity_status.setStyleSheet("")

        QTimer.singleShot(duration_ms, clear_if_current)

    def set_mic_enabled(self, enabled: bool) -> None:
        self.mic_button.setEnabled(
            enabled and self._voice_mode == "normal" and not self._busy
        )
        if not enabled:
            self.set_manual_recording(False)

    def set_manual_recording(self, recording: bool) -> None:
        self._manual_recording = recording
        self.mic_button.setIcon(QIcon() if recording else make_icon("microphone", 25))
        self.mic_button.setText("●" if recording else "")
        self.mic_button.setProperty("recording", recording)
        self.mic_button.style().unpolish(self.mic_button)
        self.mic_button.style().polish(self.mic_button)

    def set_voice_mode(self, mode: str) -> None:
        self._voice_mode = mode
        self.auto_mode_button.setChecked(mode == "automatic")
        self.normal_mode_button.setChecked(mode == "normal")
        microphone_enabled = self.device_rows["microphone"][1].isChecked()
        self.mic_button.setEnabled(
            mode == "normal" and microphone_enabled and not self._busy
        )

    def set_nickname(self, nickname: str) -> None:
        self.profile_button.set_nickname(nickname)

    def clear_messages(self, keep_input: bool = False) -> None:
        if not keep_input:
            self.input.clear()
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            child_layout = item.layout()
            if child_layout is not None:
                clear_layout(child_layout)
                child_layout.deleteLater()
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def update_device(self, key: str, available: bool, enabled: bool) -> None:
        availability, toggle = self.device_rows[key]
        availability.setStyleSheet(
            "color:#26e68b;font-weight:700;" if available else "color:#ff4d5b;font-weight:700;"
        )
        toggle.blockSignals(True)
        toggle.setChecked(enabled)
        # Let the user probe again when a device was missing at startup.
        toggle.setEnabled(True)
        toggle.blockSignals(False)
        if key == "microphone":
            self.set_mic_enabled(enabled)


class SkillsDialog(QDialog):
    """Skill list on the left; the chosen skill's switch, save and restore on
    the right. Every action is the app's to carry out; refresh() shows the
    result."""

    toggled = Signal(str, bool)
    save_requested = Signal(str)
    restore_requested = Signal(str, str)  # skill ID, "saved" or "default"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("popup")
        self.setModal(True)
        self.setMinimumSize(760, 520)
        self._skills: list[dict] = []
        self._current: str | None = None
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QFrame()
        side.setFixedWidth(230)
        side.setObjectName("skillSide")
        side.setStyleSheet("QFrame#skillSide { background:#e8eef6; border-right:1px solid #c9d8e8; }")
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(14, 20, 14, 14)
        heading = QLabel("จัดการ Skill")
        heading.setObjectName("pageTitle")
        heading.setStyleSheet("color:#10243a;border:none;")
        side_layout.addWidget(heading)
        self.skill_list = QListWidget()
        self.skill_list.setStyleSheet(
            "QListWidget { background:transparent; border:none; color:#10243a; font-size:14px; }"
            "QListWidget::item { padding:9px 10px; border-radius:8px; }"
            "QListWidget::item:selected { background:#1677e6; color:white; }"
            "QListWidget::item:hover:!selected { background:#d7e3f1; }"
        )
        self.skill_list.setFocusPolicy(Qt.NoFocus)
        self.skill_list.currentRowChanged.connect(self._show_row)
        side_layout.addWidget(self.skill_list, 1)
        outer.addWidget(side)

        panel = QVBoxLayout()
        panel.setContentsMargins(28, 24, 28, 22)
        title_row = QHBoxLayout()
        self.name_label = QLabel()
        self.name_label.setStyleSheet("color:#10243a;font-size:20px;font-weight:700;")
        self.enabled_switch = ToggleSwitch()
        self.enabled_switch.toggled.connect(
            lambda value: self._current and self.toggled.emit(self._current, value)
        )
        self.enabled_label = QLabel()
        self.enabled_label.setStyleSheet("color:#4d6480;")
        title_row.addWidget(self.name_label, 1)
        title_row.addWidget(self.enabled_label)
        title_row.addWidget(self.enabled_switch)
        panel.addLayout(title_row)
        self.description_label = QLabel()
        self.description_label.setWordWrap(True)
        self.description_label.setStyleSheet("color:#4d6480;font-size:13px;")
        panel.addWidget(self.description_label)
        panel.addSpacing(18)
        versions = QLabel("ฉบับของ Skill")
        versions.setStyleSheet("color:#10243a;font-weight:700;")
        panel.addWidget(versions)
        hint = QLabel(
            "บันทึกเมื่อ Skill ทำงานได้ดี ถ้าภายหลังถูกแก้แล้วแย่ลง "
            "คืนค่าเป็นฉบับที่บันทึกไว้ได้"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#4d6480;font-size:13px;")
        panel.addWidget(hint)
        panel.addSpacing(8)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("บันทึก")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(lambda: self._current and self.save_requested.emit(self._current))
        self.restore_saved_button = QPushButton("คืนค่าที่บันทึกไว้")
        self.restore_saved_button.clicked.connect(
            lambda: self._current and self.restore_requested.emit(self._current, "saved")
        )
        self.restore_default_button = QPushButton("คืนค่าเริ่มต้น")
        self.restore_default_button.clicked.connect(
            lambda: self._current and self.restore_requested.emit(self._current, "default")
        )
        for button in (self.save_button, self.restore_saved_button, self.restore_default_button):
            buttons.addWidget(button)
        buttons.addStretch()
        panel.addLayout(buttons)
        self.status_label = QLabel()
        self.status_label.setStyleSheet("color:#16824a;")
        panel.addWidget(self.status_label)
        panel.addStretch()
        close_button = QPushButton("เสร็จสิ้น")
        close_button.setObjectName("primary")
        close_button.clicked.connect(self.accept)
        panel.addWidget(close_button, alignment=Qt.AlignRight)
        outer.addLayout(panel, 1)

    def refresh(self, skills: list[dict], status: str = "") -> None:
        """Each skill as {"id", "description", "enabled", "saved", "default"}."""
        current = self._current
        self._skills = skills
        self.skill_list.blockSignals(True)
        self.skill_list.clear()
        for skill in skills:
            self.skill_list.addItem(("● " if skill["enabled"] else "○ ") + skill["id"])
        self.skill_list.blockSignals(False)
        ids = [skill["id"] for skill in skills]
        self.skill_list.setCurrentRow(ids.index(current) if current in ids else 0)
        self._show_row(self.skill_list.currentRow())
        self.status_label.setText(status)

    def _show_row(self, row: int) -> None:
        if not 0 <= row < len(self._skills):
            return
        skill = self._skills[row]
        self._current = skill["id"]
        self.name_label.setText(skill["id"])
        self.description_label.setText(skill["description"])
        self.enabled_switch.blockSignals(True)
        self.enabled_switch.setChecked(skill["enabled"])
        self.enabled_switch.blockSignals(False)
        self.enabled_label.setText("เปิดใช้งาน" if skill["enabled"] else "ปิดอยู่")
        self.restore_saved_button.setEnabled(skill["saved"])
        self.restore_saved_button.setToolTip("" if skill["saved"] else "ยังไม่เคยบันทึก Skill นี้")
        self.restore_default_button.setVisible(skill["default"])
        self.status_label.clear()


class MainWindow(QMainWindow):
    close_requested = Signal()

    def __init__(self):
        super().__init__()
        self._allow_close = False
        self.setWindowTitle("AI Personal Computer")
        self.setMinimumSize(1180, 720)
        self.setStyleSheet(STYLE)
        self.stack = QStackedWidget()
        self.login = LoginPage()
        self.chat = ChatPage()
        self.stack.addWidget(self.login)
        self.stack.addWidget(self.chat)

        self.setCentralWidget(self.stack)

    def show_login(self) -> None:
        self.stack.setCurrentWidget(self.login)

    def show_chat(self) -> None:
        self.stack.setCurrentWidget(self.chat)

    def show_profile_menu(self, anchor, callbacks: dict[str, Callable]) -> None:
        menu = QMenu(self)
        for text, key, icon_kind in (
            ("แก้ไขชื่อผู้ใช้", "rename", "user"),
            ("จัดการใบหน้า", "face", "face"),
            ("เปลี่ยนรหัสผ่าน", "password", "lock"),
            ("ออกจากระบบ", "logout", "logout"),
        ):
            if key == "logout":
                menu.addSeparator()
            action = menu.addAction(text)
            action.setIcon(
                make_menu_icon(
                    icon_kind,
                    "#ff4d5b" if key == "logout" else "#eef7ff",
                )
            )
            action.triggered.connect(callbacks[key])
        menu.adjustSize()
        position = anchor.mapToGlobal(anchor.rect().topLeft())
        position.setY(position.y() - menu.sizeHint().height() - 8)
        menu.exec(position)

    def closeEvent(self, event) -> None:
        if self._allow_close:
            event.accept()
            return
        event.ignore()
        self.close_requested.emit()

    def finish_close(self) -> None:
        self._allow_close = True
        self.close()


def numpy_to_pixmap(rgb) -> QPixmap:
    height, width, channels = rgb.shape
    image = QImage(rgb.data, width, height, channels * width, QImage.Format_RGB888)
    return QPixmap.fromImage(image.copy())
