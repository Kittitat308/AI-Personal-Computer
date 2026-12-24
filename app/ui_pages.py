from app.ui_common import *
from app.ui_dialogs import (
    FaceScanDialog,
    FormDialog,
    LoadingDialog,
    LoginPage,
    NoticeDialog,
    OtpDialog,
)


REPORT_BUTTON_SECONDS = 10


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
        self.report_timer.setInterval(1000)
        self.report_timer.timeout.connect(self._count_report_down)
        self.report_seconds = 0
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
        self.report_seconds = REPORT_BUTTON_SECONDS
        self._show_report_seconds()
        # Wide enough for the first number, so it does not shrink while counting.
        self.report_button.setMinimumWidth(self.report_button.sizeHint().width())
        self.report_button.setVisible(True)
        self.report_timer.start()

    def _show_report_seconds(self) -> None:
        self.report_button.setText(f"รายงานปัญหา ({self.report_seconds})")

    def _count_report_down(self) -> None:
        self.report_seconds -= 1
        if self.report_seconds > 0:
            self._show_report_seconds()
        else:
            self.hide_report_button()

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


SKILLS_DIALOG_STYLE = """
QDialog#skillsDialog { background: #06111f; }
QFrame#skillSide { background: #040c17; border: none; border-right: 1px solid #12263d; }
QLabel#skillBrand { color: #f2f7ff; font-size: 20px; font-weight: 700; }
QLabel#skillBrandHint { color: #6f86a2; font-size: 12px; }
QPushButton#skillNav {
    background: transparent; color: #9bb0c8; border: none; border-radius: 10px;
    padding: 11px 12px; text-align: left; font-size: 14px;
}
QPushButton#skillNav:hover { background: #0b1b2e; color: #e3edf9; }
QPushButton#skillNav:checked { background: #0f2a47; color: #ffffff; font-weight: 600; }
QLabel#skillNavCount {
    background: #13263b; color: #9bb0c8; border-radius: 9px;
    padding: 1px 8px; font-size: 12px; font-weight: 600;
}
QLabel#skillTitle { color: #f2f7ff; font-size: 22px; font-weight: 700; }
QLabel#skillSubtitle { color: #7f95b0; font-size: 13px; }
QFrame#skillCard { background: #0a1829; border: 1px solid #16304d; border-radius: 14px; }
QFrame#skillCard:hover { border-color: #24508a; }
QLabel#skillName { color: #f2f7ff; font-size: 15px; font-weight: 600; }
QLabel#skillDescription { color: #8fa4bd; font-size: 13px; }
QLabel#chipOn {
    background: #0f3326; color: #45d98d; border-radius: 9px;
    padding: 2px 9px; font-size: 11px; font-weight: 600;
}
QLabel#skillVersion {
    color: #9bb0c8; border: 1px solid #24405f; border-radius: 9px;
    padding: 1px 8px; font-size: 11px; font-weight: 600;
}
QLabel#chipOff {
    background: #16273a; color: #7f95b0; border-radius: 9px;
    padding: 2px 9px; font-size: 11px; font-weight: 600;
}
QPushButton#skillGhost {
    background: transparent; color: #cfe0f4; border: 1px solid #24405f;
    border-radius: 10px; padding: 7px 14px; font-size: 13px;
}
QPushButton#skillGhost:hover { background: #10243b; border-color: #3a7bd5; color: #ffffff; }
QPushButton#skillGhost:disabled { color: #45d98d; border-color: #1e6b47; }
QPushButton#skillPrimary {
    background: #1f7cf0; color: #ffffff; border: 1px solid #3d92ff;
    border-radius: 10px; padding: 7px 16px; font-size: 13px; font-weight: 600;
}
QPushButton#skillPrimary:hover { background: #1868cc; }
QPushButton#skillPrimary:disabled { background: #13263b; color: #5d728b; border-color: #182c43; }
QPushButton#skillClose {
    background: #13263b; color: #e3edf9; border: 1px solid #24405f;
    border-radius: 10px; padding: 9px 22px; font-size: 14px;
}
QPushButton#skillClose:hover { background: #1a3350; border-color: #3a7bd5; }
QFrame#skillDivider { background: #12263d; border: none; }
QLabel#skillStatus { color: #45d98d; font-size: 13px; }
QLabel#skillEmpty { color: #6f86a2; font-size: 14px; }
QScrollArea, QWidget#skillViewport, QWidget#skillRows { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #1f3955; border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: #2c5480; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""


class SkillsDialog(QDialog):
    """Three lists picked in the sidebar: the skills in use (switch, save),
    the saved versions and the system's own (each can be put back in use).
    Every action is the app's to carry out; refresh() shows the result."""

    toggled = Signal(str, bool)
    save_requested = Signal(str)
    restore_requested = Signal(str, str)  # skill ID, "saved" or "default"

    SECTIONS = [
        ("active", "layers", "ใช้งานอยู่", "Skill ที่ใช้งานอยู่",
         "Skill ที่ระบบใช้ตอนนี้ เปิดเฉพาะตัวที่ต้องการ และบันทึกไว้เมื่อทำงานได้ดี"),
        ("saved", "bookmark", "ที่บันทึกไว้", "Skill ที่บันทึกไว้",
         "ฉบับที่บันทึกไว้ ถ้า Skill ที่ใช้งานอยู่ถูกแก้แล้วแย่ลง นำฉบับนี้กลับมาใช้ได้"),
        ("default", "restore", "เริ่มต้น", "Skill เริ่มต้น",
         "ฉบับดั้งเดิมของระบบ นำกลับมาใช้แทน Skill ที่ใช้งานอยู่ได้ทุกเมื่อ"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("skillsDialog")
        self.setWindowTitle("จัดการ Skill")
        self.setModal(True)
        self.setMinimumSize(900, 600)
        self.setStyleSheet(SKILLS_DIALOG_STYLE)
        self._data: dict[str, list[dict]] = {key: [] for key, *_ in self.SECTIONS}
        self._section = 0
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QFrame()
        side.setObjectName("skillSide")
        side.setFixedWidth(232)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(16, 24, 16, 20)
        side_layout.setSpacing(4)
        brand = QLabel("จัดการ Skill")
        brand.setObjectName("skillBrand")
        brand_hint = QLabel("ความสามารถของผู้ช่วย")
        brand_hint.setObjectName("skillBrandHint")
        side_layout.addWidget(brand)
        side_layout.addWidget(brand_hint)
        side_layout.addSpacing(22)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_counts: list[QLabel] = []
        for index, (_, icon, label, _, _) in enumerate(self.SECTIONS):
            button = QPushButton(f"  {label}")
            button.setObjectName("skillNav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setIcon(make_icon(icon, 18, "#9bb0c8"))
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _c=False, row=index: self._select(row))
            count = QLabel("0", button)
            count.setObjectName("skillNavCount")
            count.setFixedHeight(20)
            count.setAlignment(Qt.AlignCenter)
            row_layout = QHBoxLayout(button)
            row_layout.setContentsMargins(0, 0, 12, 0)
            row_layout.addStretch()
            row_layout.addWidget(count, alignment=Qt.AlignVCenter)
            self.nav_group.addButton(button, index)
            self.nav_counts.append(count)
            side_layout.addWidget(button)
        side_layout.addStretch()
        outer.addWidget(side)

        main = QVBoxLayout()
        main.setContentsMargins(32, 28, 32, 22)
        main.setSpacing(0)
        self.title_label = QLabel()
        self.title_label.setObjectName("skillTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("skillSubtitle")
        self.subtitle_label.setWordWrap(True)
        main.addWidget(self.title_label)
        main.addSpacing(4)
        main.addWidget(self.subtitle_label)
        main.addSpacing(20)

        self.rows_scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("skillViewport")
        rows = QWidget()
        rows.setObjectName("skillRows")
        self.rows_layout = QVBoxLayout(rows)
        self.rows_layout.setContentsMargins(0, 0, 10, 0)
        self.rows_layout.setSpacing(10)
        scroll.setWidget(rows)
        main.addWidget(scroll, 1)

        main.addSpacing(16)
        divider = QFrame()
        divider.setObjectName("skillDivider")
        divider.setFixedHeight(1)
        main.addWidget(divider)
        main.addSpacing(14)
        footer = QHBoxLayout()
        self.status_label = QLabel()
        self.status_label.setObjectName("skillStatus")
        close_button = QPushButton("ปิด")
        close_button.setObjectName("skillClose")
        close_button.setCursor(Qt.PointingHandCursor)
        close_button.clicked.connect(self.accept)
        footer.addWidget(self.status_label, 1)
        footer.addWidget(close_button)
        main.addLayout(footer)
        outer.addLayout(main, 1)
        self._select(0)

    def refresh(self, data: dict[str, list[dict]], status: str = "") -> None:
        """data["active"]: {"id", "description", "enabled"} per skill;
        data["saved"] and data["default"]: {"id", "description"}."""
        self._data = data
        for (key, *_), count in zip(self.SECTIONS, self.nav_counts):
            count.setText(str(len(data.get(key, []))))
        # Saving a skill rebuilds the list; the user stays where they were.
        bar = self.rows_scroll.verticalScrollBar()
        position = bar.value()
        self._render()
        QTimer.singleShot(0, lambda: bar.setValue(min(position, bar.maximum())))
        self.status_label.setText(f"✓  {status}" if status else "")

    def _select(self, row: int) -> None:
        self._section = row
        self.nav_group.button(row).setChecked(True)
        for index, (_, icon, *_rest) in enumerate(self.SECTIONS):
            color = "#ffffff" if index == row else "#9bb0c8"
            self.nav_group.button(index).setIcon(make_icon(icon, 18, color))
        self.status_label.clear()
        self._render()
        self.rows_scroll.verticalScrollBar().setValue(0)

    def _render(self) -> None:
        key, _, _, title, subtitle = self.SECTIONS[self._section]
        self.title_label.setText(title)
        self.subtitle_label.setText(subtitle)
        # Hidden at once; deleteLater only removes them on a later event.
        for index in range(self.rows_layout.count()):
            widget = self.rows_layout.itemAt(index).widget()
            if widget is not None:
                widget.hide()
        clear_layout(self.rows_layout)
        skills = self._data.get(key, [])
        if not skills:
            empty = QLabel("ยังไม่มี Skill ในหมวดนี้")
            empty.setObjectName("skillEmpty")
            empty.setAlignment(Qt.AlignCenter)
            empty.setMinimumHeight(160)
            self.rows_layout.addWidget(empty)
        for skill in skills:
            self.rows_layout.addWidget(self._card(key, skill))
        self.rows_layout.addStretch()

    def _card(self, key: str, skill: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("skillCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(18, 14, 16, 14)
        layout.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(5)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        name = QLabel(skill["id"])
        name.setObjectName("skillName")
        heading.addWidget(name)
        version = QLabel(f"V{skill['version']}")
        version.setObjectName("skillVersion")
        heading.addWidget(version)
        chip = None
        if key == "active":
            chip = QLabel()
            heading.addWidget(chip)
            self._set_chip(chip, skill["enabled"])
        heading.addStretch()
        text.addLayout(heading)
        description = QLabel(skill["description"])
        description.setObjectName("skillDescription")
        description.setWordWrap(True)
        text.addWidget(description)
        layout.addLayout(text, 1)

        if key == "active":
            save = QPushButton(" บันทึก")
            save.setObjectName("skillGhost")
            save.setIcon(make_icon("save", 16, "#cfe0f4"))
            save.setIconSize(QSize(16, 16))
            save.setCursor(Qt.PointingHandCursor)
            save.setToolTip("เก็บฉบับนี้ไว้ เพื่อนำกลับมาใช้ภายหลัง")
            if self._version_of("saved", skill["id"]) == skill["version"]:
                save.setText(" บันทึกแล้ว")
                save.setIcon(make_icon("save", 16, "#45d98d"))
                save.setEnabled(False)
            save.clicked.connect(lambda _c=False, item=skill["id"]: self.save_requested.emit(item))
            switch = ToggleSwitch()
            switch.setChecked(skill["enabled"])
            switch.setToolTip("เปิดหรือปิด Skill นี้สำหรับคุณ")
            switch.toggled.connect(
                lambda value, item=skill, label=chip: self._on_switch(item, label, value)
            )
            layout.addWidget(save, alignment=Qt.AlignVCenter)
            layout.addWidget(switch, alignment=Qt.AlignVCenter)
        else:
            use = QPushButton(" นำมาใช้")
            use.setObjectName("skillPrimary")
            use.setIcon(make_icon("restore", 16, "#ffffff"))
            use.setIconSize(QSize(16, 16))
            use.setCursor(Qt.PointingHandCursor)
            use.setToolTip("แทนที่ Skill ที่ใช้งานอยู่ด้วยฉบับนี้")
            if self._version_of("active", skill["id"]) == skill["version"]:
                use.setText(" ใช้อยู่")
                use.setIcon(make_icon("restore", 16, "#5d728b"))
                use.setEnabled(False)
            use.clicked.connect(
                lambda _c=False, item=skill["id"], source=key: self.restore_requested.emit(item, source)
            )
            layout.addWidget(use, alignment=Qt.AlignVCenter)
        return card

    def _version_of(self, key: str, skill_id: str) -> int | None:
        # Version numbers are never reused, so equal numbers mean the same files.
        return next((item["version"] for item in self._data.get(key, []) if item["id"] == skill_id), None)

    def _on_switch(self, skill: dict, chip: QLabel, enabled: bool) -> None:
        # The cards are rebuilt from _data when the section changes.
        skill["enabled"] = enabled
        self._set_chip(chip, enabled)
        self.toggled.emit(skill["id"], enabled)

    @staticmethod
    def _set_chip(chip: QLabel, enabled: bool) -> None:
        chip.setText("เปิดอยู่" if enabled else "ปิดอยู่")
        chip.setObjectName("chipOn" if enabled else "chipOff")
        chip.style().unpolish(chip)
        chip.style().polish(chip)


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
