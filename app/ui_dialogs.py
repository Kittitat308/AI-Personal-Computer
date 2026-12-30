from app.ui_common import *

class Shade(QWidget):
    """Covers the page under a popup and takes its clicks."""

    def paintEvent(self, event) -> None:
        del event
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 130))

    def event(self, event) -> bool:
        if event.type() in (
            QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
            QEvent.Wheel, QEvent.ContextMenu,
        ):
            return True
        return super().event(event)


class PopupDialog(QDialog):
    """A black card in the middle of the window. ``self.card`` is its layout.

    It is a part of the window, not a window of its own: the page behind is blocked, but
    the window can still be moved, minimized, resized and closed."""

    def __init__(self, parent, width: int = 440):
        self.host = parent.window()
        super().__init__(self.host)
        self.setObjectName("popup")
        self.setWindowFlags(Qt.Widget)
        self.setFocusPolicy(Qt.StrongFocus)
        self.shade: Shade | None = None
        self.focus_before: QWidget | None = None
        self.setFixedWidth(min(px(width), self.host.width() - px(24)))
        self.setMaximumHeight(self.host.height() - px(24))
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
        if event.spontaneous():
            return  # the window came back from being minimized
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.PointingHandCursor)
        if self.shade is None:
            self.shade = Shade(self.host)
            self.host.installEventFilter(self)
            self.focus_before = QApplication.focusWidget()
        self.shade.setGeometry(self.host.rect())
        self.shade.show()
        self.shade.raise_()
        self.raise_()
        self._fit_height()
        self._take_focus()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if event.spontaneous() or self.shade is None:
            return
        self.host.removeEventFilter(self)
        self.shade.hide()
        self.shade.deleteLater()
        self.shade = None
        self.host.fit_minimum()
        focus, before, self.focus_before = QApplication.focusWidget(), self.focus_before, None
        try:
            if before is not None and before.isVisible() and (focus is None or not focus.isVisible()
                                                              or self.isAncestorOf(focus) or focus is self):
                before.setFocus(Qt.OtherFocusReason)
        except RuntimeError:
            pass  # it was deleted meanwhile

    def eventFilter(self, watched, event) -> bool:
        if watched is self.host and event.type() == QEvent.Resize and self.shade is not None:
            self.shade.setGeometry(self.host.rect())
            self.setMaximumHeight(max(self.host.height() - px(24), self.minimumHeight()))
            self._center()
        return super().eventFilter(watched, event)

    def _tab_widgets(self) -> list[QWidget]:
        """What Tab goes through, in order. (Not with nextInFocusChain(): in PySide it
        deletes widgets that are still in use.)"""
        return [
            widget for widget in self.findChildren(QWidget)
            if widget.isVisible() and widget.isEnabled() and widget.focusPolicy() & Qt.TabFocus
        ]

    def _take_focus(self) -> None:
        """Typing must reach the popup, never the page behind it."""
        focus = QApplication.focusWidget()
        if focus is not None and self.isAncestorOf(focus):
            return
        widgets = self._tab_widgets()
        default = [w for w in widgets if isinstance(w, QPushButton) and w.isDefault()]
        fields = [w for w in widgets if isinstance(w, QLineEdit)]
        (fields + default + widgets + [self])[0].setFocus(Qt.OtherFocusReason)

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Tab stays inside the popup."""
        widgets = self._tab_widgets()
        if widgets:
            focus = QApplication.focusWidget()
            step = 1 if forward else -1
            index = widgets.index(focus) + step if focus in widgets else (0 if forward else -1)
            widgets[index % len(widgets)].setFocus(
                Qt.TabFocusReason if forward else Qt.BacktabFocusReason
            )
        return True

    def _fit_height(self) -> None:
        """As high as the content. Qt itself stops at two thirds of the screen."""
        wanted = max(self.card.heightForWidth(self.width()), self.card.sizeHint().height())
        self.resize(self.width(), min(wanted, self.maximumHeight()))
        self.host.fit_minimum()
        self._center()

    def event(self, event) -> bool:
        handled = super().event(event)
        # A longer text came in: Qt does not make an open dialog higher for wrapped lines.
        if event.type() == QEvent.LayoutRequest and self.isVisible():
            if self.card.heightForWidth(self.width()) > self.height() < self.maximumHeight():
                self._fit_height()
        return handled

    def _center(self) -> None:
        self.move((self.host.width() - self.width()) // 2, (self.host.height() - self.height()) // 2)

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

    def __init__(
        self,
        title: str,
        fields: list[tuple],
        parent=None,
        secondary_text: str | None = None,
        submit_text: str = "ยืนยัน",
    ):
        super().__init__(parent, 480)
        self.inputs: list[QLineEdit] = []
        self.field_labels: list[str] = []
        self.required_fields: list[bool] = []
        self.field_errors: list[QLabel] = []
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
        self._fit_height()

    def _update_submit_enabled(self) -> None:
        required_complete = bool(self.inputs) and all(
            not required or field.text().strip()
            for field, required in zip(self.inputs, self.required_fields)
        )
        self.submit_button.setEnabled(required_complete)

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


class LockPage(QWidget):
    """In front of the chat until its owner is back. The password box is always there;
    the camera is shown when the owner can also be recognised by face."""

    password_submitted = Signal(str)
    forgot_requested = Signal()
    switch_requested = Signal()
    other_user_requested = Signal()
    input_used = Signal()  # the mouse or a key

    def __init__(self):
        super().__init__()
        self.page = QVBoxLayout(self)
        self.camera = CameraView("กำลังเปิดกล้อง...")
        self.name = QLabel()
        self.name.setObjectName("title")
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("รหัสผ่าน")
        self.submit_button = QPushButton("ยืนยัน")
        self.submit_button.setObjectName("primary")
        self.error = QLabel()
        self.error.setObjectName("error")
        for label in (self.name, self.status, self.error):
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
        self.other_button = QPushButton()
        self.forgot_button = QPushButton("ลืมรหัสผ่าน")
        self.switch_button = QPushButton("เปลี่ยนผู้ใช้")
        for button in (self.forgot_button, self.switch_button):
            button.setObjectName("linkButton")
        self.password.returnPressed.connect(self._submit)
        self.password.textEdited.connect(lambda _text: self.error.clear())
        self.submit_button.clicked.connect(self._submit)
        self.other_button.clicked.connect(self.other_user_requested)
        self.forgot_button.clicked.connect(self.forgot_requested)
        self.switch_button.clicked.connect(self.switch_requested)
        self.entry = QHBoxLayout()
        self.entry.addStretch()
        self.entry.addWidget(self.password)
        self.entry.addWidget(self.submit_button)
        self.entry.addStretch()
        self.links = QHBoxLayout()
        self.links.addStretch()
        self.links.addWidget(self.forgot_button)
        self.links.addWidget(self.switch_button)
        self.links.addStretch()
        self.page.addStretch()
        self.page.addWidget(self.camera, alignment=Qt.AlignCenter)
        self.page.addWidget(self.name)
        self.page.addWidget(self.status)
        self.page.addLayout(self.entry)
        self.page.addWidget(self.error)
        self.page.addWidget(self.other_button, alignment=Qt.AlignCenter)
        self.page.addLayout(self.links)
        self.page.addStretch()
        for widget in (self, *self.findChildren(QWidget)):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)
        self.start("", False)
        self.apply_scale()

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.KeyPress):
            self.input_used.emit()
        return super().eventFilter(watched, event)

    def show_camera_hint(self, waiting: bool) -> None:
        self.status.setText(
            "ขยับเมาส์แล้วมองกล้องเพื่อใช้งานต่อ" if waiting else "มองกล้องเพื่อใช้งานต่อ"
        )

    def start(self, username: str, use_camera: bool, waiting: bool = False) -> None:
        self.name.setText(username)
        self.camera.setVisible(use_camera)
        if use_camera:
            self.show_camera_hint(waiting)
        else:
            self.status.setText("ใส่รหัสผ่านเพื่อใช้งานต่อ")
        self.password.clear()
        self.error.clear()
        self.offer_user("")
        self.password.setFocus()

    def offer_user(self, username: str) -> None:
        """A button for someone else with an account in front of the camera."""
        self.other_button.setText(f"เข้าใช้เป็น {username}")
        self.other_button.setVisible(bool(username))

    def show_error(self, message: str) -> None:
        self.error.setText(message)
        self.password.clear()
        self.password.setFocus()

    def _submit(self) -> None:
        if self.password.text():
            self.password_submitted.emit(self.password.text())

    def apply_scale(self) -> None:
        self.page.setContentsMargins(px(24), px(16), px(24), px(16))
        self.page.setSpacing(px(10))
        self.entry.setSpacing(px(10))
        self.links.setSpacing(px(20))
        self.password.setFixedWidth(px(260))
        self.submit_button.setFixedWidth(px(110))
        for button in (
            self.submit_button, self.other_button, self.forgot_button, self.switch_button
        ):
            button.setCursor(Qt.PointingHandCursor)
        self._fit_camera()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_camera()

    def _fit_camera(self) -> None:
        """16:9, as large as the page leaves room for."""
        height = min(self.height() - px(345), px(400), (self.width() - px(48)) * 9 // 16)
        height = max(px(130), height)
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
        self.next_button = QPushButton("ยืนยัน")
        self.next_button.setObjectName("primary")
        self.next_button.setEnabled(False)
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
        # Only now: before they are in the popup they would show as windows of their own.
        self.retry_button.setVisible(show_retry_button)
        self.next_button.setVisible(show_next_button)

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


class RecoveryCodeDialog(PopupDialog):
    """Shows a new recovery code, once. Closes only with its button, never by Esc."""

    def __init__(self, code: str, parent=None):
        super().__init__(parent, 480)
        self.add_heading(
            "รหัสกู้คืนของคุณ",
            "ใช้ตั้งรหัสผ่านใหม่เมื่อลืมรหัสผ่าน จดหรือบันทึกไว้ในที่ปลอดภัย "
            "เพราะรหัสนี้แสดงเพียงครั้งเดียว",
        )
        self.code = QLabel(code)
        self.code.setObjectName("recoveryCode")
        self.code.setAlignment(Qt.AlignCenter)
        self.code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.card.addWidget(self.code)
        self.card.addSpacing(px(14))
        self.card.addWidget(self.muted_label(
            "ถ้ารหัสนี้หายและไม่ได้ลงทะเบียนใบหน้าไว้ จะกู้คืนบัญชีไม่ได้"
        ))
        self.card.addSpacing(px(22))
        buttons = self.button_row()
        self.copy_button = QPushButton("คัดลอก")
        self.copy_button.setIcon(make_icon("copy", px(16), color("text")))
        self.copy_button.setIconSize(QSize(px(16), px(16)))
        self.copy_button.setAutoDefault(False)
        self.copy_button.clicked.connect(self._copy)
        self.done_button = QPushButton("จดไว้แล้ว")
        self.done_button.setObjectName("primary")
        self.done_button.setAutoDefault(False)
        self.done_button.clicked.connect(self.accept)
        buttons.addWidget(self.copy_button)
        buttons.addStretch()
        buttons.addWidget(self.done_button)
        for button in (self.copy_button, self.done_button):
            button.setMinimumWidth(px(124))
        self.card.addLayout(buttons)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.code.text())
        self.copy_button.setText("คัดลอกแล้ว")
        self.copy_button.setIcon(make_icon("check", px(16), color("success")))

    def reject(self) -> None:
        pass  # Esc or closing the window: the code would be lost


class NoticeDialog(PopupDialog):
    """``close_after`` seconds it closes by itself; 0 waits for the user."""

    def __init__(
        self, title: str, message: str, parent=None, error: bool = False, close_after: int = 0
    ):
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
        self.card.addWidget(text)  # inside the popup first, so the theme's text size is measured
        text.ensurePolished()
        text.document().setDefaultFont(text.font())
        text.document().setTextWidth(self.width() - 2 * px(28))
        needed = int(text.document().size().height()) + px(4)
        text.setFixedHeight(min(needed, self.maximumHeight() - px(190)))
        self.card.addSpacing(px(22))
        close_button = QPushButton("ตกลง")
        close_button.setObjectName("primary")
        close_button.setMinimumWidth(px(104))
        close_button.clicked.connect(self.accept)
        self.card.addWidget(close_button, alignment=Qt.AlignRight)
        if close_after:
            self._close_button = close_button
            self._seconds_left = close_after
            close_button.setText(f"ตกลง ({close_after})")
            self._countdown = QTimer(self)
            self._countdown.timeout.connect(self._count_down)
            self.finished.connect(self._countdown.stop)
            self._countdown.start(1000)

    def _count_down(self) -> None:
        self._seconds_left -= 1
        if self._seconds_left <= 0:
            self.accept()
        else:
            self._close_button.setText(f"ตกลง ({self._seconds_left})")


class ConfirmDialog(PopupDialog):
    """Accepted only when the user presses the confirm button."""

    def __init__(
        self, title: str, message: str, confirm_text: str, parent=None, danger: bool = False
    ):
        super().__init__(parent)
        self.add_heading(title)
        self.card.addWidget(self.muted_label(message))
        self.card.addSpacing(px(22))
        buttons = self.button_row()
        cancel = QPushButton("ยกเลิก")
        cancel.setDefault(True)
        confirm = QPushButton(confirm_text)
        confirm.setObjectName("danger" if danger else "primary")
        confirm.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        buttons.addStretch()
        for button in (cancel, confirm):
            button.setMinimumWidth(px(104))
            buttons.addWidget(button)
        self.card.addLayout(buttons)
