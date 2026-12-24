from app.ui_common import *

class PopupDialog(QDialog):
    """A black card in the middle of the window, without the system's title bar.
    ``self.card`` is its layout. It is never larger than the screen."""

    def __init__(self, parent=None, width: int = 440):
        super().__init__(parent)
        self.setObjectName("popup")
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        window = parent.window() if parent is not None else self
        screen = window.screen().availableSize()
        self.setFixedWidth(min(px(width), screen.width() - px(24)))
        self.setMaximumHeight(screen.height() - px(24))
        self.card = QVBoxLayout(self)
        self.card.setContentsMargins(px(28), px(24), px(28), px(24))
        self.card.setSpacing(0)

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(color("border")), 1))
        painter.setBrush(QColor(color("raised")))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), px(16), px(16))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.PointingHandCursor)
        self._center()

    def event(self, event) -> bool:
        handled = super().event(event)
        # A longer text came in: Qt does not make an open dialog higher for wrapped lines.
        if event.type() == QEvent.LayoutRequest and self.isVisible():
            if self.card.heightForWidth(self.width()) > self.height() < self.maximumHeight():
                self.adjustSize()
                self._center()
        return handled

    def _center(self) -> None:
        """Again after a size change; Qt centers only the first size."""
        if self.parentWidget() is not None:
            middle = self.parentWidget().window().geometry().center()
            self.move(middle.x() - self.width() // 2, middle.y() - self.height() // 2)

    def add_heading(self, title: str, hint: str = "") -> QLabel:
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        heading.setWordWrap(True)
        self.card.addWidget(heading)
        if hint:
            self.card.addSpacing(px(6))
            self.card.addWidget(self.muted_label(hint))
        self.card.addSpacing(px(18))
        return heading

    @staticmethod
    def muted_label(text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("muted")
        label.setWordWrap(True)
        return label

    @staticmethod
    def button_row() -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(px(10))
        return row


class LoadingDialog(PopupDialog):
    def __init__(self, title: str, message: str, parent=None):
        super().__init__(parent, 420)
        self.title = self.add_heading(title)
        self.message = self.muted_label(message)
        self.card.addWidget(self.message)
        self.card.addSpacing(px(18))
        progress = QProgressBar()
        progress.setRange(0, 0)  # moves until the dialog closes
        progress.setTextVisible(False)
        progress.setFixedHeight(px(4))
        self.card.addWidget(progress)

    def update_message(self, message: str) -> None:
        self.message.setText(message)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        event.accept()  # Esc must not close it while the work goes on


class FormDialog(PopupDialog):
    submitted = Signal(list)
    secondary_requested = Signal()
    field_action_requested = Signal(int)

    def __init__(
        self,
        title: str,
        fields: list[tuple],
        parent=None,
        secondary_text: str | None = None,
        field_actions: dict[int, str] | None = None,
        submit_text: str = "ยืนยัน",
    ):
        super().__init__(parent, 480)
        self.inputs: list[QLineEdit] = []
        self.field_labels: list[str] = []
        self.required_fields: list[bool] = []
        self.field_errors: list[QLabel] = []
        self.field_action_buttons: dict[int, QPushButton] = {}
        self.field_verified_values: dict[int, str] = {}
        field_actions = field_actions or {}
        self.add_heading(title)
        # Only the fields scroll when the screen is too low; the buttons stay in view.
        self.fields = QWidget()
        self.fields.setObjectName("plain")
        outer = QVBoxLayout(self.fields)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.fields_scroll = QScrollArea()
        self.fields_scroll.setObjectName("plainScroll")
        self.fields_scroll.setWidgetResizable(True)
        self.fields_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.fields_scroll.setWidget(self.fields)
        self.card.addWidget(self.fields_scroll, 1)
        for field_spec in fields:
            if len(field_spec) == 2:
                label_text, secret = field_spec
                required = True
                placeholder = label_text
                show_required_marker = False
            elif len(field_spec) == 3:
                label_text, secret, required = field_spec
                placeholder = label_text
                show_required_marker = required
            elif len(field_spec) == 4:
                label_text, secret, required, placeholder = field_spec
                show_required_marker = required
            else:
                raise ValueError("ข้อมูลช่องกรอกไม่ถูกต้อง")
            self.field_labels.append(label_text)
            self.required_fields.append(required)
            label_row = QHBoxLayout()
            label_row.setSpacing(px(4))
            label = QLabel(label_text)
            label.setObjectName("fieldLabel")
            label_row.addWidget(label)
            if show_required_marker:
                required_marker = QLabel("*")
                required_marker.setObjectName("fieldRequired")
                label_row.addWidget(required_marker)
            label_row.addStretch()
            outer.addLayout(label_row)
            outer.addSpacing(px(6))
            field = QLineEdit()
            field.setPlaceholderText(placeholder)
            if secret:
                field.setEchoMode(QLineEdit.Password)
            self.inputs.append(field)
            field_index = len(self.inputs) - 1
            if field_index in field_actions:
                field_row = QHBoxLayout()
                field_row.setSpacing(px(8))
                field_row.addWidget(field, 1)
                action = QPushButton(field_actions[field_index])
                action.setObjectName("verifyEmail")
                action.setFixedWidth(px(112))
                action.setEnabled(False)
                action.clicked.connect(
                    lambda _checked=False, index=field_index:
                    self.field_action_requested.emit(index)
                )
                self.field_action_buttons[field_index] = action
                field_row.addWidget(action)
                outer.addLayout(field_row)
            else:
                outer.addWidget(field)
            error = QLabel("")
            error.setObjectName("error")
            error.setMinimumHeight(px(24))
            error.setWordWrap(True)
            self.field_errors.append(error)
            outer.addWidget(error)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.card.addWidget(self.error)
        self.card.addSpacing(px(8))
        buttons = self.button_row()
        cancel = QPushButton("ยกเลิก")
        self.submit_button = QPushButton(submit_text)
        self.submit_button.setObjectName("primary")
        self.submit_button.setDefault(True)
        self.submit_button.setEnabled(False)
        cancel.clicked.connect(self.reject)
        self.submit_button.clicked.connect(
            lambda: self.submitted.emit([i.text() for i in self.inputs])
        )
        for index, field in enumerate(self.inputs):
            field.textChanged.connect(self._update_submit_enabled)
            if index in self.field_action_buttons:
                field.textChanged.connect(
                    lambda text, field_index=index:
                    self._field_action_text_changed(field_index, text)
                )
            field.textChanged.connect(
                lambda _text, field_index=index: self._clear_field_error(field_index)
            )
        if secondary_text:
            secondary = QPushButton(secondary_text)
            secondary.setObjectName("linkButton")
            secondary.setAutoDefault(False)
            secondary.clicked.connect(self.secondary_requested)
            buttons.addWidget(secondary)
        cancel.setAutoDefault(False)
        for action in self.field_action_buttons.values():
            action.setAutoDefault(False)
        buttons.addStretch()
        for button in (cancel, self.submit_button):
            button.setMinimumWidth(px(104))
            buttons.addWidget(button)
        self.card.addLayout(buttons)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit_fields()
        if self.inputs:
            self.inputs[0].setFocus(Qt.OtherFocusReason)

    def _fit_fields(self) -> None:
        # A scroll area asks for little height; ask for all the fields.
        width = self.width() - 2 * px(28)
        self.fields.ensurePolished()
        needed = max(self.fields.sizeHint().height(), self.fields.heightForWidth(width))
        others = self.sizeHint().height() - self.fields_scroll.sizeHint().height()
        self.fields_scroll.setMinimumHeight(min(needed, max(px(120), self.maximumHeight() - others)))
        self.adjustSize()
        self._center()

    def _update_submit_enabled(self) -> None:
        required_complete = bool(self.inputs) and all(
            not required or field.text().strip()
            for field, required in zip(self.inputs, self.required_fields)
        )
        actions_valid = all(
            not self.inputs[index].text().strip() or self.is_field_verified(index)
            for index in self.field_action_buttons
        )
        self.submit_button.setEnabled(required_complete and actions_valid)

    def set_field_verified(
        self,
        index: int,
        verified: bool,
        value: str | None = None,
    ) -> None:
        button = self.field_action_buttons.get(index)
        if button is None:
            return
        current_value = self.inputs[index].text().strip()
        if verified and current_value:
            self.field_verified_values[index] = (
                current_value if value is None else value.strip()
            )
            button.setText("ยืนยันแล้ว")
            button.setObjectName("verifiedEmail")
            button.setEnabled(False)
        else:
            self.field_verified_values.pop(index, None)
            button.setText("ยืนยัน")
            button.setObjectName("verifyEmail")
            button.setEnabled(bool(current_value))
        restyle(button)
        self._update_submit_enabled()

    def is_field_verified(self, index: int) -> bool:
        return bool(self.inputs[index].text().strip()) and (
            self.field_verified_values.get(index)
            == self.inputs[index].text().strip()
        )

    def _field_action_text_changed(self, index: int, text: str) -> None:
        verified_value = self.field_verified_values.get(index)
        if verified_value is not None and verified_value != text.strip():
            self.field_verified_values.pop(index, None)
        button = self.field_action_buttons[index]
        verified = self.is_field_verified(index)
        button.setText("ยืนยันแล้ว" if verified else "ยืนยัน")
        button.setObjectName("verifiedEmail" if verified else "verifyEmail")
        button.setEnabled(bool(text.strip()) and not verified)
        restyle(button)
        self._update_submit_enabled()

    def _clear_field_error(self, index: int) -> None:
        self.field_errors[index].clear()
        self.error.clear()

    def _error_field_index(self, text: str) -> int | None:
        if "ชื่อผู้ใช้หรือรหัสผ่าน" in text:
            for index in range(len(self.field_labels) - 1, -1, -1):
                if "รหัสผ่าน" in self.field_labels[index]:
                    return index
            return None
        if "ชื่อผู้ใช้" in text:
            wanted = "ชื่อผู้ใช้"
        elif "ชื่อเล่น" in text:
            wanted = "ชื่อเล่น"
        elif "รหัสผ่านปัจจุบัน" in text:
            wanted = "รหัสผ่านปัจจุบัน"
        elif "ไม่ตรงกัน" in text:
            for index in range(len(self.field_labels) - 1, -1, -1):
                if "ยืนยันรหัสผ่าน" in self.field_labels[index]:
                    return index
            return None
        elif "รหัสผ่าน" in text:
            preferred = ("รหัสผ่านใหม่", "รหัสผ่าน")
            for wanted in preferred:
                for index, label in enumerate(self.field_labels):
                    if label == wanted:
                        return index
            return None
        elif "Gmail" in text or "อีเมล" in text:
            wanted = "Gmail"
        else:
            return None
        for index, label in enumerate(self.field_labels):
            if wanted in label:
                return index
        return None

    def show_error(self, text: str, field_index: int | None = None) -> None:
        target = self._error_field_index(text) if field_index is None else field_index
        self.show_errors(
            {target: text} if target is not None else {},
            "" if target is not None else text,
        )

    def show_errors(
        self,
        errors: dict[int, str],
        general_error: str = "",
    ) -> None:
        for error in self.field_errors:
            error.clear()
        self.error.clear()
        for target, text in errors.items():
            if 0 <= target < len(self.field_errors):
                self.field_errors[target].setText(text)
        self.error.setText(general_error)
        if self.isVisible():
            self._fit_fields()


class LoginPage(QWidget):
    sign_in_requested = Signal()
    register_requested = Signal()

    def __init__(self):
        super().__init__()
        self.page = QVBoxLayout(self)
        heading = QLabel("AI Personal Computer")
        heading.setObjectName("title")
        heading.setAlignment(Qt.AlignCenter)
        self.camera = CameraView("ไม่พบกล้อง")
        self.status = QLabel("มองกล้องเพื่อเข้าสู่ระบบ")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.sign_in_button = QPushButton("ลงชื่อเข้าใช้")
        self.sign_in_button.setObjectName("primary")
        self.register_button = QPushButton("สมัครบัญชี")
        self.register_button.clicked.connect(self.register_requested)
        self.sign_in_button.clicked.connect(self.sign_in_requested)
        self.buttons = QHBoxLayout()
        self.buttons.addStretch()
        self.buttons.addWidget(self.register_button)
        self.buttons.addWidget(self.sign_in_button)
        self.buttons.addStretch()
        self.page.addStretch()
        self.page.addWidget(heading)
        self.page.addWidget(self.camera, alignment=Qt.AlignCenter)
        self.page.addWidget(self.status)
        self.page.addLayout(self.buttons)
        self.page.addStretch()
        self.apply_scale()

    def apply_scale(self) -> None:
        self.page.setContentsMargins(px(24), px(20), px(24), px(20))
        self.page.setSpacing(px(20))
        self.buttons.setSpacing(px(12))
        for button in (self.register_button, self.sign_in_button):
            button.setFixedSize(px(170), px(44))
            button.setCursor(Qt.PointingHandCursor)
        self._fit_camera()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_camera()

    def _fit_camera(self) -> None:
        """16:9, as large as the page leaves room for."""
        height = min(self.height() - px(250), px(460), (self.width() - px(48)) * 9 // 16)
        height = max(px(180), height)
        self.camera.setFixedSize(height * 16 // 9, height)

    def show_frame(self, pixmap: QPixmap) -> None:
        self.camera.setPixmap(pixmap)


class FaceScanDialog(PopupDialog):
    next_requested = Signal()
    retry_requested = Signal()

    def __init__(
        self,
        parent=None,
        title_text: str = "สแกนใบหน้า",
        status_text: str = "มองกล้องเพื่อสแกนใบหน้า",
        show_next_button: bool = True,
        show_retry_button: bool = True,
    ):
        super().__init__(parent, 620)
        self.add_heading(title_text)
        self._complete = False
        self._initial_status = status_text
        self.camera = FaceCameraPreview()
        width = min(self.width() - 2 * px(28), (self.maximumHeight() - px(220)) * 16 // 9)
        self.camera.setFixedSize(width, width * 9 // 16)
        self.card.addWidget(self.camera, alignment=Qt.AlignCenter)
        self.card.addSpacing(px(14))
        self.status = QLabel(status_text)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.card.addWidget(self.status)
        self.card.addSpacing(px(18))
        buttons = self.button_row()
        cancel = QPushButton("ยกเลิก")
        self.retry_button = QPushButton("ลองอีกครั้ง")
        self.retry_button.setEnabled(False)
        self.retry_button.setVisible(show_retry_button)
        self.next_button = QPushButton("ยืนยัน")
        self.next_button.setObjectName("primary")
        self.next_button.setEnabled(False)
        self.next_button.setVisible(show_next_button)
        cancel.clicked.connect(self.reject)
        self.retry_button.clicked.connect(self.retry_requested)
        self.next_button.clicked.connect(self.next_requested)
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(self.retry_button)
        buttons.addWidget(self.next_button)
        for button in (cancel, self.retry_button, self.next_button):
            button.setMinimumWidth(px(104))
        self.card.addLayout(buttons)

    def show_frame(self, pixmap: QPixmap) -> None:
        if not self._complete:
            self.camera.setPixmap(pixmap)

    def set_complete(self, pixmap: QPixmap | None = None) -> None:
        self._complete = True
        if pixmap is not None:
            self.camera.setPixmap(pixmap)
        self.camera.set_scan_complete(True)
        self.status.setText("สแกนใบหน้าสำเร็จ")
        self.status.setObjectName("success")
        restyle(self.status)
        self.retry_button.setEnabled(True)
        self.next_button.setEnabled(True)

    def reset_scan(self) -> None:
        self._complete = False
        self.camera.set_scan_complete(False)
        self.status.setText(self._initial_status)
        self.status.setObjectName("muted")
        restyle(self.status)
        self.retry_button.setEnabled(False)
        self.next_button.setEnabled(False)


class OtpDialog(PopupDialog):
    code_completed = Signal(str)
    resend_requested = Signal()

    def __init__(self, masked_email: str, parent=None):
        super().__init__(parent, 480)
        self.setFocusPolicy(Qt.StrongFocus)
        self._submitting = False
        self._remaining_seconds = 0

        self.add_heading(
            "ยืนยันอีเมล",
            f"กรอกรหัส 6 หลักที่ส่งไปยัง {masked_email}\nรหัสจะหมดอายุใน 10 นาที",
        )
        code_row = QHBoxLayout()
        code_row.setSpacing(px(8))
        self.code_inputs: list[QLabel] = []
        for _index in range(6):
            field = QLabel("")
            field.setObjectName("otpDigit")
            field.setFixedHeight(px(60))
            field.setAlignment(Qt.AlignCenter)
            self.code_inputs.append(field)
            code_row.addWidget(field, 1)
        self.card.addLayout(code_row)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.card.addSpacing(px(8))
        self.card.addWidget(self.error)
        self.card.addSpacing(px(8))

        buttons = self.button_row()
        self.resend_button = QPushButton("ส่งรหัสอีกครั้ง")
        self.resend_button.setObjectName("linkButton")
        self.resend_button.setFocusPolicy(Qt.NoFocus)
        self.countdown = QLabel("")
        self.countdown.setObjectName("muted")
        cancel = QPushButton("ยกเลิก")
        cancel.setMinimumWidth(px(104))
        cancel.setFocusPolicy(Qt.NoFocus)
        cancel.clicked.connect(self.reject)
        self.resend_button.clicked.connect(self._request_resend)
        buttons.addWidget(self.resend_button)
        buttons.addWidget(self.countdown)
        buttons.addStretch()
        buttons.addWidget(cancel)
        self.card.addLayout(buttons)

        self.timer = QTimer(self)
        self.timer.setInterval(1_000)
        self.timer.timeout.connect(self._tick)
        self._refresh_code_fields()
        self.set_sending()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.setFocus(Qt.OtherFocusReason)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._submitting:
            event.accept()
            return
        text = event.text()
        if len(text) == 1 and text in "0123456789":
            for field in self.code_inputs:
                if not field.text():
                    field.setText(text)
                    break
            self.error.clear()
            self._refresh_code_fields()
            self._submit_if_complete()
            event.accept()
            return
        if event.key() in (Qt.Key_Backspace, Qt.Key_Delete):
            for field in reversed(self.code_inputs):
                if field.text():
                    field.clear()
                    break
            self.error.clear()
            self._refresh_code_fields()
            event.accept()
            return
        event.accept()

    def _submit_if_complete(self) -> None:
        code = "".join(field.text() for field in self.code_inputs)
        if len(code) != 6:
            return
        self._submitting = True
        self._refresh_code_fields()
        self.code_completed.emit(code)

    def _refresh_code_fields(self) -> None:
        active_index = next(
            (index for index, field in enumerate(self.code_inputs) if not field.text()),
            -1,
        )
        for index, field in enumerate(self.code_inputs):
            field.setProperty("active", index == active_index and not self._submitting)
            field.setEnabled(not self._submitting)
            restyle(field)

    def reset_code(self, message: str) -> None:
        self._submitting = False
        for field in self.code_inputs:
            field.clear()
        self.error.setText(message)
        self._refresh_code_fields()
        self.setFocus(Qt.OtherFocusReason)

    def set_sending(self) -> None:
        self.resend_button.setEnabled(False)
        self.resend_button.setText("กำลังส่งรหัส...")
        self.countdown.clear()

    def start_resend_cooldown(self, seconds: int = 60) -> None:
        self._remaining_seconds = seconds
        self.resend_button.setText("ส่งรหัสอีกครั้ง")
        self.resend_button.setEnabled(False)
        self._update_countdown()
        self.timer.start()
        self.setFocus(Qt.OtherFocusReason)

    def show_send_error(self, message: str) -> None:
        self.timer.stop()
        self._remaining_seconds = 0
        self.resend_button.setText("ส่งรหัสอีกครั้ง")
        self.resend_button.setEnabled(True)
        self.countdown.clear()
        self.error.setText(message)

    def _request_resend(self) -> None:
        self.set_sending()
        self.resend_requested.emit()

    def _tick(self) -> None:
        self._remaining_seconds -= 1
        if self._remaining_seconds <= 0:
            self.timer.stop()
            self.resend_button.setEnabled(True)
            self.countdown.clear()
            return
        self._update_countdown()

    def _update_countdown(self) -> None:
        self.countdown.setText(
            f"ได้ใน {self._remaining_seconds} วินาที"
        )


class NoticeDialog(PopupDialog):
    def __init__(self, title: str, message: str, parent=None, error: bool = False):
        super().__init__(parent)
        heading = self.add_heading(title)
        if error:
            heading.setProperty("error", True)
        # A long list of errors scrolls, so the button stays on the screen.
        text = QTextEdit()
        text.setObjectName("notice")
        text.setReadOnly(True)
        text.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        text.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        text.document().setDocumentMargin(0)
        text.setPlainText(message)
        text.ensurePolished()
        text.document().setDefaultFont(text.font())
        text.document().setTextWidth(self.width() - 2 * px(28))
        needed = int(text.document().size().height()) + px(4)
        text.setFixedHeight(min(needed, self.maximumHeight() - px(190)))
        self.card.addWidget(text)
        self.card.addSpacing(px(22))
        close_button = QPushButton("ตกลง")
        close_button.setObjectName("primary")
        close_button.setMinimumWidth(px(104))
        close_button.clicked.connect(self.accept)
        self.card.addWidget(close_button, alignment=Qt.AlignRight)


class ConfirmDialog(PopupDialog):
    """Accepted only when the user presses the confirm button."""

    def __init__(self, title: str, message: str, confirm_text: str, parent=None):
        super().__init__(parent)
        self.add_heading(title)
        self.card.addWidget(self.muted_label(message))
        self.card.addSpacing(px(22))
        buttons = self.button_row()
        cancel = QPushButton("ยกเลิก")
        cancel.setDefault(True)
        confirm = QPushButton(confirm_text)
        confirm.setObjectName("primary")
        confirm.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        buttons.addStretch()
        for button in (cancel, confirm):
            button.setMinimumWidth(px(104))
            buttons.addWidget(button)
        self.card.addLayout(buttons)
