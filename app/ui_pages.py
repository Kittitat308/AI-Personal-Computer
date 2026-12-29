import math

from app.ui_common import *
from app.ui_dialogs import (
    FaceScanDialog,
    FormDialog,
    LoadingDialog,
    LockPage,
    LoginPage,
    NoticeDialog,
    PopupDialog,
)


REPORT_BUTTON_SECONDS = 10
# The user's own choice, on top of the size that fits the screen.
TEXT_SIZES = (("ปกติ", 1.0), ("ใหญ่", 1.2), ("ใหญ่มาก", 1.45))
SIDEBAR_WIDTH, SIDEBAR_FOLDED_WIDTH = 224, 60
CHAT_WIDTH = 760  # the conversation stays this wide, in the middle, on any larger screen
SCROLLBAR_WIDTH = 10  # as in the stylesheet
INPUT_LINES = 6  # the message box grows to this many lines, then scrolls


class DeviceRow(QWidget):
    """A device's icon, name and switch. Folded, the icon alone is the switch."""

    def __init__(self, icon: str, label: str, parent=None):
        super().__init__(parent)
        self.setObjectName("plain")
        self.icon_kind, self.label_text, self.available = icon, label, True
        self.row = QHBoxLayout(self)
        self.icon = QPushButton()
        self.icon.setObjectName("iconButton")
        self.icon.setCursor(Qt.PointingHandCursor)
        self.name = QLabel(label)
        self.dot = QLabel("●")
        self.toggle = ToggleSwitch()
        self.icon.clicked.connect(self.toggle.click)
        self.toggle.toggled.connect(self.refresh)
        self.row.addWidget(self.icon)
        self.row.addWidget(self.name, 1)
        self.row.addWidget(self.dot)
        self.row.addWidget(self.toggle)
        self.apply_scale()

    def apply_scale(self) -> None:
        self.row.setContentsMargins(px(4), 0, px(8), 0)
        self.row.setSpacing(px(8))
        self.icon.setFixedSize(px(36), px(36))
        self.icon.setIconSize(QSize(px(20), px(20)))
        self.toggle.apply_scale()
        self.refresh()

    def set_collapsed(self, collapsed: bool) -> None:
        for widget in (self.name, self.dot, self.toggle):
            widget.setVisible(not collapsed)
        side = 0 if collapsed else px(4)
        self.row.setContentsMargins(side, 0, 0 if collapsed else px(8), 0)

    def refresh(self) -> None:
        on = self.toggle.isChecked()
        shade = "danger" if not self.available else "text" if on else "disabled"
        self.icon.setIcon(make_icon(self.icon_kind, px(20), color(shade)))
        self.icon.setToolTip(f"{self.label_text}: {'เปิดอยู่' if on else 'ปิดอยู่'}"
                             + ("" if self.available else " (ไม่พบอุปกรณ์)"))
        self.dot.setStyleSheet(f"color:{color('success' if self.available else 'danger')};font-size:{px(9)}px;")


class MessageText(QTextEdit):
    """A message that can be selected but not edited, always as high as its text. Unlike a
    QLabel it also breaks a long link. The user's own is only as wide as its text needs."""

    def __init__(self, text: str, mine: bool):
        super().__init__()
        self.mine = mine
        self.setObjectName("msgUser" if mine else "msgAi")
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.setPlainText(text)

    def fit(self, available: int) -> None:
        self.ensurePolished()
        side, top = (px(15), px(9)) if self.mine else (0, 0)
        self.setViewportMargins(side, top, side, top)
        document = self.document()
        document.setDefaultFont(self.font())
        if self.mine:
            document.setTextWidth(-1)
            available = min(math.ceil(document.idealWidth()) + 2 * side + 2, int(available * 0.8))
        document.setTextWidth(available - 2 * side)
        self.setFixedSize(available, math.ceil(document.size().height()) + 2 * top)

    def wheelEvent(self, event) -> None:
        event.ignore()  # scrolls the conversation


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
        self._folded_by_user: bool | None = None  # None: folded only when the window is narrow
        self._folded = False
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())
        outer.addWidget(self._build_conversation(), 1)
        self.apply_scale()

    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.side_layout = layout = QVBoxLayout(self.sidebar)
        self.brand_row = QHBoxLayout()
        self.brand = QLabel("AI Personal Computer")
        self.brand.setObjectName("brand")
        self.fold_button = QPushButton()
        self.fold_button.setObjectName("iconButton")
        self.fold_button.setCursor(Qt.PointingHandCursor)
        self.fold_button.clicked.connect(self._toggle_fold)
        self.brand_row.addWidget(self.brand, 1)
        self.brand_row.addWidget(self.fold_button)
        layout.addLayout(self.brand_row)

        self.device_section = QLabel("อุปกรณ์")
        self.device_section.setObjectName("section")
        layout.addWidget(self.device_section)
        self.device_rows: dict[str, DeviceRow] = {}
        for key, icon, label in (
            ("camera", "camera", "กล้อง"),
            ("microphone", "microphone", "ไมโครโฟน"),
            ("tts", "speaker", "เสียง"),
            ("claude", "terminal", "Claude CLI"),
        ):
            row = DeviceRow(icon, label)
            row.toggle.toggled.connect(
                lambda value, item=key: self.toggle_requested.emit(item, value)
            )
            layout.addWidget(row)
            self.device_rows[key] = row

        self.mode_section = QLabel("โหมดรับเสียง")
        self.mode_section.setObjectName("section")
        layout.addWidget(self.mode_section)
        self.mode_box = QFrame()
        self.mode_box.setObjectName("modeBox")
        self.mode_layout = QHBoxLayout(self.mode_box)
        self.auto_mode_button = QPushButton("อัตโนมัติ")
        self.normal_mode_button = QPushButton("ปกติ")
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        for button, mode in ((self.auto_mode_button, "automatic"), (self.normal_mode_button, "normal")):
            button.setCheckable(True)
            button.setObjectName("modeButton")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, item=mode: self.voice_mode_changed.emit(item))
            self.mode_group.addButton(button)
            self.mode_layout.addWidget(button, 1)
        self.normal_mode_button.setChecked(True)
        layout.addWidget(self.mode_box)
        self.side_gap = QWidget()
        self.side_gap.setObjectName("plain")
        layout.addWidget(self.side_gap)

        self.side_line = QFrame()
        self.side_line.setObjectName("sideLine")
        self.side_line.setFixedHeight(1)
        layout.addWidget(self.side_line)
        self.skills_button = QPushButton()
        self.skills_button.setObjectName("sideButton")
        self.skills_button.setCursor(Qt.PointingHandCursor)
        self.skills_button.clicked.connect(self.skills_requested)
        layout.addWidget(self.skills_button)
        layout.addStretch()
        self.profile_button = ProfileButton("ผู้ใช้")
        self.profile_button.clicked.connect(
            lambda: self.profile_requested.emit(self.profile_button)
        )
        layout.addWidget(self.profile_button)
        return self.sidebar

    def _build_conversation(self) -> QWidget:
        page = QWidget()
        self.page_layout = QVBoxLayout(page)
        self.page_layout.setSpacing(0)

        # Shown until the first message.
        self.greeting_page = QWidget()
        greeting_layout = QVBoxLayout(self.greeting_page)
        greeting = QLabel("สวัสดีครับ")
        greeting.setObjectName("greeting")
        hint = QLabel("พูดหรือพิมพ์สิ่งที่อยากให้ช่วยได้เลย")
        hint.setObjectName("greetingHint")
        greeting_layout.addStretch()
        greeting_layout.addWidget(greeting, alignment=Qt.AlignHCenter)
        greeting_layout.addWidget(hint, alignment=Qt.AlignHCenter)
        greeting_layout.addStretch()
        self.page_layout.addWidget(self.greeting_page, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.messages = QWidget()
        centered = QHBoxLayout(self.messages)
        centered.setContentsMargins(0, 0, 0, 0)
        self.message_column = QWidget()
        self.messages_layout = QVBoxLayout(self.message_column)
        self.messages_layout.addStretch()
        centered.addStretch()
        centered.addWidget(self.message_column, 1)
        centered.addStretch()
        self.scroll.setWidget(self.messages)
        self.scroll.setVisible(False)
        self.page_layout.addWidget(self.scroll, 1)

        self.bottom_row = bottom = QHBoxLayout()
        # The message box stays in line with the messages when the scroll bar takes room.
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda _low, high: bottom.setContentsMargins(0, 0, px(SCROLLBAR_WIDTH) if high else 0, 0)
        )
        self.bottom_column = QWidget()
        bottom.addStretch()
        bottom.addWidget(self.bottom_column, 1)
        bottom.addStretch()
        self.page_layout.addLayout(bottom)
        self.bottom_layout = QVBoxLayout(self.bottom_column)

        self.status_bar = QWidget()
        status_row = QHBoxLayout(self.status_bar)
        status_row.setContentsMargins(0, 0, 0, 0)
        self.activity_status = QLabel("")
        self.activity_status.setObjectName("activityStatus")
        # Shown for a while after each answer, so the user can report a wrong one.
        self.report_button = QPushButton("รายงานปัญหา")
        self.report_button.setObjectName("report")
        self.report_button.setCursor(Qt.PointingHandCursor)
        self.report_button.setToolTip("ส่งคำสั่งและคำตอบรอบนี้ให้ระบบตรวจและแก้ไข")
        self.report_button.setVisible(False)
        self.report_button.clicked.connect(self._report)
        self.report_timer = QTimer(self)
        self.report_timer.setInterval(1000)
        self.report_timer.timeout.connect(self._count_report_down)
        self.report_seconds = 0
        status_row.addWidget(self.activity_status, 1)
        status_row.addWidget(self.report_button)
        self.bottom_layout.addWidget(self.status_bar)

        self.composer = QFrame()
        self.composer.setObjectName("composer")
        self.composer_layout = QVBoxLayout(self.composer)
        self.input = MessageInput()
        self.input.setPlaceholderText("พิมพ์ข้อความ...")
        self.input.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input.submit_requested.connect(self._submit)
        self.input.textChanged.connect(self._update_send_enabled)
        self.input.document().documentLayout().documentSizeChanged.connect(self._fit_input)
        self.composer_layout.addWidget(self.input)
        actions = QHBoxLayout()
        self.mic_button = QPushButton()
        self.mic_button.setObjectName("micButton")
        self.mic_button.setCursor(Qt.PointingHandCursor)
        self.mic_button.clicked.connect(self._toggle_manual_mic)
        self.send_button = QPushButton()
        self.send_button.setObjectName("send")
        self.send_button.setCursor(Qt.PointingHandCursor)
        self.send_button.setEnabled(False)
        self.send_button.clicked.connect(self._primary_action)
        actions.addStretch()
        actions.addWidget(self.mic_button)
        actions.addWidget(self.send_button)
        self.composer_layout.addLayout(actions)
        self.bottom_layout.addWidget(self.composer)
        return page

    # ---- size ----

    def apply_scale(self) -> None:
        """Every size that the stylesheet does not set; again when the screen changes."""
        self.side_layout.setContentsMargins(px(10), px(12), px(10), px(12))
        self.side_layout.setSpacing(px(4))
        self.fold_button.setFixedSize(px(36), px(36))
        self.fold_button.setIconSize(QSize(px(20), px(20)))
        self.fold_button.setIcon(make_icon("sidebar", px(20), color("muted")))
        self.brand.setContentsMargins(px(12), 0, 0, 0)
        self.side_gap.setFixedHeight(px(8))
        for section in (self.device_section, self.mode_section):
            section.setContentsMargins(px(12), px(12), 0, px(4))
        for row in self.device_rows.values():
            row.apply_scale()
        self.mode_layout.setContentsMargins(px(3), px(3), px(3), px(3))
        self.mode_layout.setSpacing(px(2))
        self.skills_button.setIcon(make_icon("layers", px(20)))
        self.skills_button.setIconSize(QSize(px(20), px(20)))
        self.skills_button.setFixedHeight(px(40))
        self.profile_button.apply_scale()

        margin = px(24)
        self.page_layout.setContentsMargins(0, 0, 0, px(18))
        for column in (self.message_column, self.bottom_column):
            column.setMaximumWidth(px(CHAT_WIDTH) + 2 * margin)
        self.messages_layout.setContentsMargins(margin, px(28), margin, px(12))
        self.messages_layout.setSpacing(px(22))
        self.bottom_layout.setContentsMargins(margin, 0, margin, 0)
        self.bottom_layout.setSpacing(px(8))
        self.status_bar.setFixedHeight(px(34))
        self.composer_layout.setContentsMargins(px(16), px(12), px(10), px(10))
        self.composer_layout.setSpacing(px(6))
        for button in (self.mic_button, self.send_button):
            button.setFixedSize(px(38), px(38))
            button.setIconSize(QSize(px(20), px(20)))
        self._show_mic_icon()
        self._show_send_icon()
        for button in self.message_column.findChildren(QPushButton):
            self._size_copy_button(button)
        self._apply_fold()
        self._fit_input()
        self._fit_messages()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_fold()
        self._fit_messages()

    def _toggle_fold(self) -> None:
        self._folded_by_user = not self._folded
        self._apply_fold()
        self._fit_messages()

    def _apply_fold(self) -> None:
        narrow = self.width() < px(1100)
        self._folded = narrow if self._folded_by_user is None else self._folded_by_user
        folded = self._folded
        self.sidebar.setFixedWidth(px(SIDEBAR_FOLDED_WIDTH if folded else SIDEBAR_WIDTH))
        for widget in (self.brand, self.device_section, self.mode_section, self.mode_box):
            widget.setVisible(not folded)
        self.fold_button.setToolTip("กางแถบด้านซ้าย" if folded else "พับแถบด้านซ้าย")
        for row in self.device_rows.values():
            row.set_collapsed(folded)
        self.skills_button.setText("" if folded else "   จัดการ Skill")
        self.skills_button.setToolTip("จัดการ Skill" if folded else "")
        if self.skills_button.property("collapsed") != folded:
            self.skills_button.setProperty("collapsed", folded)
            restyle(self.skills_button)
        self.profile_button.set_collapsed(folded)

    def _fit_input(self, _size=None) -> None:
        """As high as its text, from one line to INPUT_LINES."""
        self.input.ensurePolished()
        lines = max(1, int(self.input.document().size().height()))
        height = min(lines, INPUT_LINES) * self.input.fontMetrics().lineSpacing()
        self.input.setFixedHeight(height + 2 * int(self.input.document().documentMargin()) + px(2))
        self.input.setVerticalScrollBarPolicy(
            Qt.ScrollBarAsNeeded if lines > INPUT_LINES else Qt.ScrollBarAlwaysOff
        )

    def _fit_messages(self) -> None:
        room = self.width() - self.sidebar.width() - 2 * px(24) - px(SCROLLBAR_WIDTH)
        width = min(room, px(CHAT_WIDTH))
        for message in self.message_column.findChildren(MessageText):
            message.fit(width)

    # ---- actions ----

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
            self._show_send_icon()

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
        self.greeting_page.setVisible(False)
        self.scroll.setVisible(True)
        message = QWidget()
        # Never higher than its content when there are only a few messages.
        message.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        message_layout = QVBoxLayout(message)
        message_layout.setContentsMargins(0, 0, 0, 0)
        message_layout.setSpacing(px(4))
        mine = role == "user"
        label = MessageText(text, mine)
        side = Qt.AlignRight if mine else Qt.AlignLeft
        message_layout.addWidget(label, alignment=side)
        message_layout.addWidget(self._message_footer(text), alignment=side)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, message)
        self._fit_messages()
        self.messages_layout.activate()
        self._schedule_scroll_to_bottom(message)

    def _message_footer(self, text: str) -> QWidget:
        footer = QWidget()
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(4))

        timestamp = QLabel(datetime.now().strftime("%H:%M"))
        timestamp.setObjectName("msgTime")

        copy_button = QPushButton()
        copy_button.setObjectName("iconButton")
        copy_button.setCursor(Qt.PointingHandCursor)
        copy_button.setToolTip("คัดลอกข้อความ")
        self._size_copy_button(copy_button)
        copy_button.clicked.connect(
            lambda _checked=False, value=text, button=copy_button: self._copy_message(
                value, button
            )
        )

        layout.addWidget(timestamp)
        layout.addWidget(copy_button)
        return footer

    @staticmethod
    def _size_copy_button(button: QPushButton) -> None:
        button.setFixedSize(px(26), px(26))
        button.setIconSize(QSize(px(16), px(16)))
        button.setIcon(make_icon("copy", px(16), color("muted")))

    @staticmethod
    def _copy_message(text: str, button: QPushButton) -> None:
        QApplication.clipboard().setText(text)
        generation = int(button.property("copyGeneration") or 0) + 1
        button.setProperty("copyGeneration", generation)
        button.setIcon(make_icon("check", px(16), color("success")))
        button.setToolTip("คัดลอกแล้ว")

        def restore() -> None:
            try:
                if button.property("copyGeneration") != generation:
                    return
                button.setIcon(make_icon("copy", px(16), color("muted")))
                button.setToolTip("คัดลอกข้อความ")
            except RuntimeError:
                pass

        QTimer.singleShot(1000, restore)

    def _schedule_scroll_to_bottom(self, latest: QWidget) -> None:
        def reveal_latest() -> None:
            self.messages_layout.activate()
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
            and self.device_rows["microphone"].toggle.isChecked()
        )
        self._show_mic_icon()
        self._show_status(status if busy else "")
        self.send_button.setEnabled(True if busy else bool(self.input.toPlainText().strip()))
        self._update_send_enabled()
        self._show_send_icon()

    def _show_status(self, text: str, error: bool = False) -> None:
        self.activity_status.setProperty("error", error)
        restyle(self.activity_status)
        self.activity_status.setText(text)

    def _show_send_icon(self) -> None:
        shade = "on_solid" if self.send_button.isEnabled() else "disabled"
        self.send_button.setIcon(make_icon("stop" if self._busy else "arrow_up", px(20), color(shade)))
        self.send_button.setToolTip("หยุด" if self._busy else "ส่ง")

    def _show_mic_icon(self) -> None:
        shade = "text" if self.mic_button.isEnabled() else "disabled"
        self.mic_button.setIcon(
            make_icon("stop" if self._manual_recording else "microphone", px(20), color(shade))
        )
        self.mic_button.setToolTip("หยุดพูด" if self._manual_recording else "พูด")

    def show_activity_error(self, message: str, duration_ms: int = 3000) -> None:
        self._show_status(message, error=True)

        def clear_if_current() -> None:
            if not self._busy and self.activity_status.text() == message:
                self._show_status("")

        QTimer.singleShot(duration_ms, clear_if_current)

    def set_mic_enabled(self, enabled: bool) -> None:
        self.mic_button.setEnabled(
            enabled and self._voice_mode == "normal" and not self._busy
        )
        self._show_mic_icon()
        if not enabled:
            self.set_manual_recording(False)

    def set_manual_recording(self, recording: bool) -> None:
        self._manual_recording = recording
        self.mic_button.setProperty("recording", recording)
        restyle(self.mic_button)
        self._show_mic_icon()

    def set_voice_mode(self, mode: str) -> None:
        self._voice_mode = mode
        self.auto_mode_button.setChecked(mode == "automatic")
        self.normal_mode_button.setChecked(mode == "normal")
        microphone_enabled = self.device_rows["microphone"].toggle.isChecked()
        self.mic_button.setEnabled(
            mode == "normal" and microphone_enabled and not self._busy
        )
        self._show_mic_icon()

    def set_username(self, username: str) -> None:
        self.profile_button.set_username(username)

    def clear_messages(self, keep_input: bool = False) -> None:
        if not keep_input:
            self.input.clear()
        while self.messages_layout.count() > 1:
            widget = self.messages_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.scroll.setVisible(False)
        self.bottom_row.setContentsMargins(0, 0, 0, 0)
        self.greeting_page.setVisible(True)

    def update_device(self, key: str, available: bool, enabled: bool) -> None:
        row = self.device_rows[key]
        row.available = available
        row.toggle.blockSignals(True)
        row.toggle.setChecked(enabled)
        # Let the user probe again when a device was missing at startup.
        row.toggle.setEnabled(True)
        row.toggle.blockSignals(False)
        row.refresh()
        if key == "microphone":
            self.set_mic_enabled(enabled)


class SkillsDialog(PopupDialog):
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
        super().__init__(parent, 960)
        # Inside the app's window, also when the user made that smaller, but never too
        # small to read. PopupDialog already keeps it on the screen.
        window = parent.window().size() if parent is not None else self.maximumSize()
        self.setFixedWidth(min(self.width(), max(window.width() - px(48), px(640))))
        self.setFixedHeight(
            min(px(640), self.maximumHeight(), max(window.height() - px(48), px(420)))
        )
        self._data: dict[str, list[dict]] = {key: [] for key, *_ in self.SECTIONS}
        self._section = 0
        self.card.setContentsMargins(0, 0, 0, 0)
        outer = QHBoxLayout()
        outer.setSpacing(0)
        self.card.addLayout(outer)

        side = QWidget()
        side.setObjectName("plain")
        side.setFixedWidth(px(210))
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(px(14), px(24), px(14), px(20))
        side_layout.setSpacing(px(4))
        brand = QLabel("จัดการ Skill")
        brand.setObjectName("brand")
        brand.setContentsMargins(px(12), 0, 0, px(14))
        side_layout.addWidget(brand)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_counts: list[QLabel] = []
        for index, (_, _icon, label, _, _) in enumerate(self.SECTIONS):
            button = QPushButton(f"  {label}")
            button.setObjectName("skillNav")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
            button.setIconSize(QSize(px(18), px(18)))
            button.setFixedHeight(px(40))
            button.clicked.connect(lambda _c=False, row=index: self._select(row))
            count = QLabel("0", button)
            count.setObjectName("skillNavCount")
            row_layout = QHBoxLayout(button)
            row_layout.setContentsMargins(0, 0, px(12), 0)
            row_layout.addStretch()
            row_layout.addWidget(count, alignment=Qt.AlignVCenter)
            self.nav_group.addButton(button, index)
            self.nav_counts.append(count)
            side_layout.addWidget(button)
        side_layout.addStretch()
        outer.addWidget(side)
        line = QFrame()
        line.setObjectName("sideLine")
        line.setFixedWidth(1)
        outer.addWidget(line)

        main = QVBoxLayout()
        main.setContentsMargins(px(28), px(24), px(20), px(20))
        main.setSpacing(0)
        self.title_label = QLabel()
        self.title_label.setObjectName("skillTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("skillSubtitle")
        self.subtitle_label.setWordWrap(True)
        main.addWidget(self.title_label)
        main.addSpacing(px(4))
        main.addWidget(self.subtitle_label)
        main.addSpacing(px(10))

        self.rows_scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setObjectName("plainScroll")
        rows = QWidget()
        rows.setObjectName("plain")
        self.rows_layout = QVBoxLayout(rows)
        self.rows_layout.setContentsMargins(0, 0, px(10), 0)
        self.rows_layout.setSpacing(0)
        scroll.setWidget(rows)
        main.addWidget(scroll, 1)

        main.addSpacing(px(14))
        footer = QHBoxLayout()
        self.status_label = QLabel()
        self.status_label.setObjectName("skillStatus")
        self.status_label.setWordWrap(True)
        close_button = QPushButton("ปิด")
        close_button.setMinimumWidth(px(104))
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
            shade = color("text" if index == row else "muted")
            self.nav_group.button(index).setIcon(make_icon(icon, px(18), shade))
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
            empty.setMinimumHeight(px(160))
            self.rows_layout.addWidget(empty)
        for skill in skills:
            self.rows_layout.addWidget(self._card(key, skill))
        self.rows_layout.addStretch()

    def _card(self, key: str, skill: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("skillRow")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(0, px(14), 0, px(14))
        layout.setSpacing(px(16))
        text = QVBoxLayout()
        text.setSpacing(px(4))
        heading = QHBoxLayout()
        heading.setSpacing(px(8))
        name = QLabel(skill["id"])
        name.setObjectName("skillName")
        heading.addWidget(name)
        version = QLabel(f"V{skill['version']}")
        version.setObjectName("skillVersion")
        heading.addWidget(version)
        heading.addStretch()
        text.addLayout(heading)
        description = QLabel(skill["description"])
        description.setObjectName("skillDescription")
        description.setWordWrap(True)
        text.addWidget(description)
        layout.addLayout(text, 1)

        if key == "active":
            saved = self._version_of("saved", skill["id"]) == skill["version"]
            save = self._row_button(
                "บันทึกแล้ว" if saved else "บันทึก", "check" if saved else "save",
                color("success" if saved else "text"),
            )
            save.setToolTip("เก็บฉบับนี้ไว้ เพื่อนำกลับมาใช้ภายหลัง")
            save.setProperty("done", saved)
            save.setEnabled(not saved)
            save.clicked.connect(lambda _c=False, item=skill["id"]: self.save_requested.emit(item))
            switch = ToggleSwitch()
            switch.setChecked(skill["enabled"])
            switch.setToolTip("เปิดหรือปิด Skill นี้สำหรับคุณ")
            switch.toggled.connect(lambda value, item=skill: self._on_switch(item, value))
            layout.addWidget(save, alignment=Qt.AlignVCenter)
            layout.addWidget(switch, alignment=Qt.AlignVCenter)
        else:
            in_use = self._version_of("active", skill["id"]) == skill["version"]
            use = self._row_button(
                "ใช้อยู่" if in_use else "นำมาใช้", "check" if in_use else "restore",
                color("success" if in_use else "text"),
            )
            use.setToolTip("แทนที่ Skill ที่ใช้งานอยู่ด้วยฉบับนี้")
            use.setProperty("done", in_use)
            use.setEnabled(not in_use)
            use.clicked.connect(
                lambda _c=False, item=skill["id"], source=key: self.restore_requested.emit(item, source)
            )
            layout.addWidget(use, alignment=Qt.AlignVCenter)
        return card

    @staticmethod
    def _row_button(text: str, icon: str, shade: str) -> QPushButton:
        button = QPushButton(" " + text)
        button.setObjectName("small")
        button.setAutoDefault(False)
        button.setCursor(Qt.PointingHandCursor)
        picture = make_icon(icon, px(16), shade)
        # Qt would grey the icon of a disabled button.
        picture.addPixmap(picture.pixmap(px(16) * 3), QIcon.Disabled)
        button.setIcon(picture)
        button.setIconSize(QSize(px(16), px(16)))
        return button

    def _version_of(self, key: str, skill_id: str) -> int | None:
        # Version numbers are never reused, so equal numbers mean the same files.
        return next((item["version"] for item in self._data.get(key, []) if item["id"] == skill_id), None)

    def _on_switch(self, skill: dict, enabled: bool) -> None:
        # The rows are rebuilt from _data when the section changes.
        skill["enabled"] = enabled
        self.toggled.emit(skill["id"], enabled)


class UsersDialog(PopupDialog):
    """The accounts on this computer, for the admin. Each other account can be deleted."""

    delete_requested = Signal(int)

    def __init__(self, users: list, parent=None):
        super().__init__(parent, 540)
        self.add_heading(
            "จัดการผู้ใช้", f"มี {len(users)} บัญชีในเครื่องนี้ บัญชีแรกเป็นผู้ดูแล"
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setObjectName("plainScroll")
        rows = QWidget()
        rows.setObjectName("plain")
        rows_layout = QVBoxLayout(rows)
        rows_layout.setContentsMargins(0, 0, px(10), 0)
        rows_layout.setSpacing(0)
        for index, user in enumerate(users):
            rows_layout.addWidget(self._row(user, admin=index == 0))
        rows_layout.addStretch()
        scroll.setWidget(rows)
        self.rows, self.rows_scroll = rows, scroll
        self.card.addWidget(scroll)
        self.card.addSpacing(px(20))
        buttons = self.button_row()
        close_button = QPushButton("ปิด")
        close_button.setMinimumWidth(px(104))
        close_button.setDefault(True)
        close_button.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(close_button)
        self.card.addLayout(buttons)

    def showEvent(self, event) -> None:
        # As high as the list, up to about five accounts; more are scrolled. Measured
        # only now, when the texts have their real size.
        for label in self.rows.findChildren(QLabel):
            label.ensurePolished()
        self.rows.layout().activate()
        height = self.rows.layout().sizeHint().height()
        self.rows_scroll.setFixedHeight(min(height, px(370), self.maximumHeight() // 2))
        super().showEvent(event)

    def _row(self, user, admin: bool) -> QFrame:
        row = QFrame()
        row.setObjectName("skillRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, px(12), 0, px(12))
        layout.setSpacing(px(16))
        name = QLabel(user.username)
        name.setObjectName("skillName")
        layout.addWidget(name, 1)
        if admin:
            label = QLabel("ผู้ดูแล (คุณ)")
            label.setObjectName("skillStatus")
            layout.addWidget(label, alignment=Qt.AlignVCenter)
        else:
            delete = SkillsDialog._row_button("ลบ", "trash", color("danger"))
            delete.setToolTip(f"ลบบัญชี {user.username}")
            delete.clicked.connect(lambda _c=False: self.delete_requested.emit(user.id))
            layout.addWidget(delete, alignment=Qt.AlignVCenter)
        return row


class MainWindow(QMainWindow):
    close_requested = Signal()

    def __init__(self):
        super().__init__()
        self._allow_close = False
        self.setWindowTitle("AI Personal Computer")
        self._scale = 0.0
        self._screen = None
        self._text_size = 0
        self.stack = QStackedWidget()
        self.login = LoginPage()
        self.chat = ChatPage()
        self.lock = LockPage()
        self.stack.addWidget(self.login)
        self.stack.addWidget(self.chat)
        self.stack.addWidget(self.lock)

        self.setCentralWidget(self.stack)
        self._fit_screen()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.windowHandle().screenChanged.connect(self._fit_screen, Qt.UniqueConnection)
        self._fit_screen()

    def _fit_screen(self, _changed=None) -> None:
        """Sizes for the screen the window is on: at start, when it moves to another screen, and
        when that screen's resolution changes."""
        screen = self.screen()
        if screen is not self._screen:
            if self._screen is not None:
                try:
                    self._screen.geometryChanged.disconnect(self._fit_screen)
                except (RuntimeError, TypeError):
                    pass  # that screen was unplugged
            self._screen = screen
            screen.geometryChanged.connect(self._fit_screen)
        self.apply_scale(screen_scale(screen.size().width(), screen.size().height())
                         * TEXT_SIZES[self._text_size][1])

    def set_text_size(self, size: int) -> None:
        self._text_size = size
        self._fit_screen()

    def apply_scale(self, scale: float) -> None:
        if scale == self._scale:
            return
        self._scale = scale
        set_scale(scale)
        self.setStyleSheet(build_style())
        # Everything in the sidebar fits; never more than a small projector has.
        screen = self.screen().availableSize()
        self.setMinimumSize(min(px(760), screen.width()), min(px(560), screen.height() - px(40)))
        self.login.apply_scale()
        self.chat.apply_scale()
        self.lock.apply_scale()

    def show_login(self) -> None:
        self.stack.setCurrentWidget(self.login)

    def show_chat(self) -> None:
        self.stack.setCurrentWidget(self.chat)

    def show_lock(self, username: str, use_camera: bool, waiting: bool = False) -> None:
        self.close_popups()  # they may show, or change, what belongs to the owner
        self.stack.setCurrentWidget(self.lock)
        self.lock.start(username, use_camera, waiting)

    def close_popups(self) -> None:
        """Cancel every open menu and popup. A loading popup closes with its own work."""
        while (menu := QApplication.activePopupWidget()) is not None:
            menu.close()
        for dialog in reversed(self.findChildren(PopupDialog)):
            if dialog.isVisible() and not isinstance(dialog, LoadingDialog):
                dialog.done(0)

    def show_profile_menu(self, anchor, callbacks: dict[str, Callable]) -> None:
        menu = QMenu(self)
        for text, key, icon_kind in (
            ("แก้ไขชื่อผู้ใช้", "rename", "user"),
            ("จัดการใบหน้า", "face", "face"),
            ("เปลี่ยนรหัสผ่าน", "password", "key"),
            ("สร้างรหัสกู้คืนใหม่", "recovery_code", "restore"),
            ("จัดการผู้ใช้", "users", "users"),
            ("ลบบัญชี", "delete_account", "trash"),
            ("ล็อกหน้าจอ", "lock", "lock"),
            ("ออกจากระบบ", "logout", "logout"),
        ):
            if key not in callbacks:
                continue  # only the admin manages the users
            if key == "lock":
                sizes = QMenu("ขนาดตัวอักษร", menu)
                menu.addMenu(sizes)
                sizes.setIcon(make_menu_icon("text", color("text")))
                for index, (label, _factor) in enumerate(TEXT_SIZES):
                    choice = sizes.addAction(label)
                    choice.setIcon(make_menu_icon("check" if index == self._text_size else "", color("text")))
                    choice.triggered.connect(
                        lambda _c=False, size=index: callbacks["text_size"](size)
                    )
                menu.addSeparator()
            action = menu.addAction(text)
            action.setIcon(
                make_menu_icon(
                    icon_kind,
                    color("danger" if key in ("logout", "delete_account") else "text"),
                )
            )
            action.triggered.connect(callbacks[key])
        menu.adjustSize()
        position = anchor.mapToGlobal(anchor.rect().topLeft())
        position.setY(position.y() - menu.sizeHint().height() - px(8))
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
