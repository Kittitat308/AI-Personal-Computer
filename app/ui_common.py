from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTextCursor,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.face import FACE_GUIDE_HEIGHT_RATIO, FACE_GUIDE_WIDTH_RATIO
from app.ui_theme import build_style, color, px, screen_scale, set_scale, styled


ICON_DETAIL = 3  # drawn this many times larger, so icons stay sharp on any display scaling


def make_icon(kind: str, size: int = 28, color: str = "#ededed") -> QIcon:
    pixmap = QPixmap(size * ICON_DETAIL, size * ICON_DETAIL)
    pixmap.setDevicePixelRatio(ICON_DETAIL)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(1.4, size / 15))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    scale = size / 28.0

    if kind == "camera":
        painter.drawRoundedRect(QRectF(3 * scale, 7 * scale, 22 * scale, 16 * scale), 3, 3)
        painter.drawRect(QRectF(8 * scale, 4 * scale, 7 * scale, 4 * scale))
        painter.drawEllipse(QPointF(14 * scale, 15 * scale), 5 * scale, 5 * scale)
    elif kind == "microphone":
        painter.drawRoundedRect(QRectF(9 * scale, 2 * scale, 10 * scale, 16 * scale), 5, 5)
        path = QPainterPath()
        path.moveTo(5 * scale, 13 * scale)
        path.cubicTo(5 * scale, 23 * scale, 23 * scale, 23 * scale, 23 * scale, 13 * scale)
        painter.drawPath(path)
        painter.drawLine(QPointF(14 * scale, 22 * scale), QPointF(14 * scale, 27 * scale))
        painter.drawLine(QPointF(9 * scale, 27 * scale), QPointF(19 * scale, 27 * scale))
    elif kind == "speaker":
        polygon = QPolygonF([
            QPointF(3 * scale, 11 * scale), QPointF(8 * scale, 11 * scale),
            QPointF(14 * scale, 6 * scale), QPointF(14 * scale, 22 * scale),
            QPointF(8 * scale, 17 * scale), QPointF(3 * scale, 17 * scale),
        ])
        painter.drawPolygon(polygon)
        painter.drawArc(QRectF(13 * scale, 8 * scale, 9 * scale, 12 * scale), -60 * 16, 120 * 16)
        painter.drawArc(QRectF(12 * scale, 4 * scale, 15 * scale, 20 * scale), -55 * 16, 110 * 16)
    elif kind == "user":
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(14 * scale, 8 * scale), 5 * scale, 5 * scale)
        painter.drawRoundedRect(QRectF(5 * scale, 15 * scale, 18 * scale, 11 * scale), 8, 8)
    elif kind == "users":
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(10 * scale, 9 * scale), 4.5 * scale, 4.5 * scale)
        painter.drawRoundedRect(QRectF(2 * scale, 15.5 * scale, 16 * scale, 10 * scale), 7 * scale, 7 * scale)
        painter.drawEllipse(QPointF(20.5 * scale, 10 * scale), 3.5 * scale, 3.5 * scale)
        painter.drawRoundedRect(QRectF(20 * scale, 16 * scale, 6.5 * scale, 8 * scale), 3 * scale, 3 * scale)
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(3 * scale, 8 * scale)
        path.lineTo(11 * scale, 8 * scale)
        path.lineTo(14 * scale, 11 * scale)
        path.lineTo(25 * scale, 11 * scale)
        path.lineTo(25 * scale, 23 * scale)
        path.lineTo(3 * scale, 23 * scale)
        path.closeSubpath()
        painter.drawPath(path)
    elif kind == "document":
        path = QPainterPath()
        path.moveTo(6 * scale, 2 * scale)
        path.lineTo(17 * scale, 2 * scale)
        path.lineTo(23 * scale, 8 * scale)
        path.lineTo(23 * scale, 26 * scale)
        path.lineTo(6 * scale, 26 * scale)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(17 * scale, 2 * scale), QPointF(17 * scale, 8 * scale))
        painter.drawLine(QPointF(17 * scale, 8 * scale), QPointF(23 * scale, 8 * scale))
        painter.drawLine(QPointF(9 * scale, 13 * scale), QPointF(20 * scale, 13 * scale))
        painter.drawLine(QPointF(9 * scale, 18 * scale), QPointF(20 * scale, 18 * scale))
        painter.drawLine(QPointF(9 * scale, 23 * scale), QPointF(16 * scale, 23 * scale))
    elif kind == "face":
        painter.drawLine(QPointF(3 * scale, 9 * scale), QPointF(3 * scale, 3 * scale))
        painter.drawLine(QPointF(3 * scale, 3 * scale), QPointF(9 * scale, 3 * scale))
        painter.drawLine(QPointF(19 * scale, 3 * scale), QPointF(25 * scale, 3 * scale))
        painter.drawLine(QPointF(25 * scale, 3 * scale), QPointF(25 * scale, 9 * scale))
        painter.drawLine(QPointF(3 * scale, 19 * scale), QPointF(3 * scale, 25 * scale))
        painter.drawLine(QPointF(3 * scale, 25 * scale), QPointF(9 * scale, 25 * scale))
        painter.drawLine(QPointF(19 * scale, 25 * scale), QPointF(25 * scale, 25 * scale))
        painter.drawLine(QPointF(25 * scale, 25 * scale), QPointF(25 * scale, 19 * scale))
        painter.drawPoint(QPointF(10 * scale, 12 * scale))
        painter.drawPoint(QPointF(18 * scale, 12 * scale))
        painter.drawArc(QRectF(9 * scale, 12 * scale, 10 * scale, 8 * scale), 200 * 16, 140 * 16)
    elif kind == "key":
        painter.drawEllipse(QPointF(9 * scale, 14 * scale), 5 * scale, 5 * scale)
        painter.drawLine(QPointF(14 * scale, 14 * scale), QPointF(25 * scale, 14 * scale))
        painter.drawLine(QPointF(24 * scale, 14 * scale), QPointF(24 * scale, 19 * scale))
        painter.drawLine(QPointF(19 * scale, 14 * scale), QPointF(19 * scale, 18 * scale))
    elif kind == "lock":
        painter.drawRoundedRect(QRectF(5 * scale, 12 * scale, 18 * scale, 13 * scale), 2, 2)
        painter.drawArc(QRectF(8 * scale, 3 * scale, 12 * scale, 15 * scale), 0, 180 * 16)
        painter.drawPoint(QPointF(14 * scale, 18 * scale))
    elif kind == "settings":
        painter.drawEllipse(QPointF(14 * scale, 14 * scale), 5 * scale, 5 * scale)
        for x1, y1, x2, y2 in (
            (14, 2, 14, 7), (14, 21, 14, 26), (2, 14, 7, 14), (21, 14, 26, 14),
            (5, 5, 9, 9), (19, 19, 23, 23), (23, 5, 19, 9), (9, 19, 5, 23),
        ):
            painter.drawLine(QPointF(x1 * scale, y1 * scale), QPointF(x2 * scale, y2 * scale))
    elif kind == "logout":
        painter.drawRoundedRect(QRectF(3 * scale, 4 * scale, 13 * scale, 20 * scale), 2, 2)
        painter.drawLine(QPointF(11 * scale, 14 * scale), QPointF(26 * scale, 14 * scale))
        painter.drawLine(QPointF(21 * scale, 9 * scale), QPointF(26 * scale, 14 * scale))
        painter.drawLine(QPointF(21 * scale, 19 * scale), QPointF(26 * scale, 14 * scale))
    elif kind == "trash":
        painter.drawLine(QPointF(4 * scale, 7 * scale), QPointF(24 * scale, 7 * scale))
        painter.drawLine(QPointF(11 * scale, 3 * scale), QPointF(17 * scale, 3 * scale))
        painter.drawRoundedRect(QRectF(7 * scale, 7 * scale, 14 * scale, 18 * scale), 2, 2)
        painter.drawLine(QPointF(12 * scale, 12 * scale), QPointF(12 * scale, 20 * scale))
        painter.drawLine(QPointF(16 * scale, 12 * scale), QPointF(16 * scale, 20 * scale))
    elif kind == "edit":
        painter.drawPolygon([
            QPointF(4 * scale, 24 * scale), QPointF(5.5 * scale, 18 * scale),
            QPointF(19 * scale, 4.5 * scale), QPointF(23.5 * scale, 9 * scale),
            QPointF(10 * scale, 22.5 * scale),
        ])
        painter.drawLine(QPointF(16 * scale, 7.5 * scale), QPointF(20.5 * scale, 12 * scale))
    elif kind == "share":
        painter.drawLine(QPointF(14 * scale, 17 * scale), QPointF(14 * scale, 4 * scale))
        painter.drawPolyline([QPointF(9 * scale, 9 * scale), QPointF(14 * scale, 4 * scale),
                              QPointF(19 * scale, 9 * scale)])
        painter.drawPolyline([QPointF(8 * scale, 13 * scale), QPointF(5 * scale, 13 * scale),
                              QPointF(5 * scale, 24 * scale), QPointF(23 * scale, 24 * scale),
                              QPointF(23 * scale, 13 * scale), QPointF(20 * scale, 13 * scale)])
    elif kind == "chevron_down":
        painter.drawPolyline([QPointF(7 * scale, 11 * scale), QPointF(14 * scale, 18 * scale),
                              QPointF(21 * scale, 11 * scale)])
    elif kind == "close":
        painter.drawLine(QPointF(6 * scale, 6 * scale), QPointF(22 * scale, 22 * scale))
        painter.drawLine(QPointF(22 * scale, 6 * scale), QPointF(6 * scale, 22 * scale))
    elif kind == "copy":
        painter.drawRoundedRect(QRectF(8 * scale, 4 * scale, 15 * scale, 16 * scale), 2, 2)
        painter.drawRoundedRect(QRectF(4 * scale, 8 * scale, 15 * scale, 16 * scale), 2, 2)
    elif kind == "check":
        painter.drawLine(QPointF(4 * scale, 15 * scale), QPointF(11 * scale, 22 * scale))
        painter.drawLine(QPointF(11 * scale, 22 * scale), QPointF(24 * scale, 6 * scale))
    elif kind == "layers":
        for top in (4, 11):
            painter.drawPolygon([
                QPointF(14 * scale, top * scale), QPointF(25 * scale, (top + 6) * scale),
                QPointF(14 * scale, (top + 12) * scale), QPointF(3 * scale, (top + 6) * scale),
            ])
    elif kind == "bookmark":
        painter.drawPolygon([
            QPointF(7 * scale, 4 * scale), QPointF(21 * scale, 4 * scale),
            QPointF(21 * scale, 25 * scale), QPointF(14 * scale, 19 * scale),
            QPointF(7 * scale, 25 * scale),
        ])
    elif kind == "restore":
        painter.drawArc(QRectF(4 * scale, 4 * scale, 20 * scale, 20 * scale), 120 * 16, 280 * 16)
        painter.drawLine(QPointF(5 * scale, 4 * scale), QPointF(5 * scale, 10 * scale))
        painter.drawLine(QPointF(5 * scale, 10 * scale), QPointF(11 * scale, 10 * scale))
    elif kind == "terminal":
        painter.drawRoundedRect(QRectF(3 * scale, 5 * scale, 22 * scale, 18 * scale), 3 * scale, 3 * scale)
        painter.drawPolyline([QPointF(8 * scale, 10 * scale), QPointF(12 * scale, 14 * scale),
                              QPointF(8 * scale, 18 * scale)])
        painter.drawLine(QPointF(15 * scale, 18 * scale), QPointF(20 * scale, 18 * scale))
    elif kind == "sidebar":
        painter.drawRoundedRect(QRectF(3 * scale, 5 * scale, 22 * scale, 18 * scale), 3 * scale, 3 * scale)
        painter.drawLine(QPointF(11 * scale, 5 * scale), QPointF(11 * scale, 23 * scale))
    elif kind == "text":
        painter.drawPolyline([QPointF(4 * scale, 22 * scale), QPointF(10 * scale, 6 * scale),
                              QPointF(16 * scale, 22 * scale)])
        painter.drawLine(QPointF(6 * scale, 17 * scale), QPointF(14 * scale, 17 * scale))
        painter.drawEllipse(QRectF(18 * scale, 15 * scale, 7 * scale, 7 * scale))
        painter.drawLine(QPointF(25 * scale, 14 * scale), QPointF(25 * scale, 22 * scale))
    elif kind == "arrow_up":
        painter.drawLine(QPointF(14 * scale, 23 * scale), QPointF(14 * scale, 5 * scale))
        painter.drawPolyline([QPointF(7 * scale, 12 * scale), QPointF(14 * scale, 5 * scale),
                              QPointF(21 * scale, 12 * scale)])
    elif kind == "stop":
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(8 * scale, 8 * scale, 12 * scale, 12 * scale), 2 * scale, 2 * scale)
    elif kind == "save":
        painter.drawLine(QPointF(14 * scale, 4 * scale), QPointF(14 * scale, 17 * scale))
        painter.drawLine(QPointF(9 * scale, 12 * scale), QPointF(14 * scale, 17 * scale))
        painter.drawLine(QPointF(19 * scale, 12 * scale), QPointF(14 * scale, 17 * scale))
        painter.drawLine(QPointF(5 * scale, 19 * scale), QPointF(5 * scale, 24 * scale))
        painter.drawLine(QPointF(5 * scale, 24 * scale), QPointF(23 * scale, 24 * scale))
        painter.drawLine(QPointF(23 * scale, 24 * scale), QPointF(23 * scale, 19 * scale))
    painter.end()
    return QIcon(pixmap)


def make_menu_icon(kind: str, color: str = "#ededed") -> QIcon:
    """Shift an icon right inside the existing menu slot without moving text."""
    slot, icon = px(22), px(18)
    canvas = QPixmap(slot * ICON_DETAIL, slot * ICON_DETAIL)
    canvas.setDevicePixelRatio(ICON_DETAIL)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    make_icon(kind, icon, color).paint(painter, px(4), px(2), icon, icon)
    painter.end()
    return QIcon(canvas)


def restyle(widget: QWidget) -> None:
    """Apply the stylesheet again after an object name or property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()


class MessageInput(QPlainTextEdit):
    submit_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() in (Qt.Key_Return, Qt.Key_Enter)
            and not event.modifiers() & Qt.ShiftModifier
        ):
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)


class ElidedLabel(QLabel):
    """One line that ends in … when it does not fit."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setTextFormat(Qt.PlainText)
        self.full_text = " ".join(text.split())
        self.setText(self.full_text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.ElideRight, self.width()))


class ToggleSwitch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.apply_scale()

    def apply_scale(self) -> None:
        self.setFixedSize(px(36), px(20))

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            track, knob = color("line"), color("disabled")
        elif self.isChecked():
            track, knob = color("solid_hover" if self.underMouse() else "solid"), color("on_solid")
        else:
            track, knob = color("border_strong" if self.underMouse() else "border"), color("text")
        height = self.height()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(track))
        painter.drawRoundedRect(QRectF(self.rect()), height / 2, height / 2)
        painter.setBrush(QColor(knob))
        center = self.width() - height / 2 if self.isChecked() else height / 2
        painter.drawEllipse(QPointF(center, height / 2), height * 0.36, height * 0.36)


class ContextMeter(QWidget):
    """A small bar: how much of the AI's context is used. The numbers show on hover."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.used = self.limit = 0
        self.setAccessibleName("Context")
        self.apply_scale()

    def apply_scale(self) -> None:
        self.setFixedSize(px(44), px(38))  # taller than the bar, so it is easy to point at

    def set_usage(self, used: int, limit: int) -> None:
        if (used, limit) == (self.used, self.limit):
            return
        self.used, self.limit = used, limit
        text = ""
        if limit:
            percent = min(100, round(100 * used / limit))
            text = (f"Context {used / 1000:.1f}K / {limit / 1000:.1f}K ({percent}%)\n"
                    "เมื่อใกล้เต็ม AI จะจำเฉพาะบทสนทนาล่าสุด\n"
                    "เรื่องที่อยากให้จำตลอด ใส่ไว้ใน System Prompt ได้")
        self.setToolTip(text)
        self.setAccessibleDescription(text)
        self.update()

    def paintEvent(self, event) -> None:
        del event
        if not self.limit:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        height = px(8)
        bar = QRectF(px(4), (self.height() - height) / 2, self.width() - px(8), height)
        painter.setBrush(QColor(color("border")))
        painter.drawRoundedRect(bar, height / 2, height / 2)
        if self.used:
            bar.setWidth(max(height, bar.width() * min(1, self.used / self.limit)))
            painter.setBrush(QColor(color("text" if self.underMouse() else "solid_hover")))
            painter.drawRoundedRect(bar, height / 2, height / 2)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()


class CameraView(QLabel):
    """The camera picture with rounded corners, or a text when there is none."""

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), px(16), px(16))
        painter.fillPath(frame, QColor(color("side")))
        picture = self.pixmap()
        if picture.isNull():
            painter.setPen(QColor(color("muted")))
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.text())
        else:
            painter.setClipPath(frame)
            painter.drawPixmap(self.picture_rect(), picture, QRectF(picture.rect()))
            painter.setClipping(False)
        painter.setPen(QPen(QColor(color("border")), 1))
        painter.drawPath(frame)

    def picture_rect(self) -> QRectF:
        """Where the whole picture fits, in the middle."""
        picture = self.pixmap()
        if picture.isNull():
            return QRectF(self.rect())
        ratio = min(self.width() / picture.width(), self.height() / picture.height())
        width, height = picture.width() * ratio, picture.height() * ratio
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)


class FaceCameraPreview(CameraView):
    """Camera preview with a stable face-position guide."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scan_complete = False

    def set_scan_complete(self, complete: bool) -> None:
        self._scan_complete = complete
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color("success" if self._scan_complete else "text")), px(2))
        pen.setStyle(Qt.SolidLine if self._scan_complete else Qt.DashLine)
        painter.setPen(pen)
        area = self.picture_rect()
        width, height = area.width() * FACE_GUIDE_WIDTH_RATIO, area.height() * FACE_GUIDE_HEIGHT_RATIO
        painter.drawEllipse(area.center(), width / 2, height / 2)


class ProfileButton(QAbstractButton):
    """The user's initial and name; only the initial when the sidebar is folded."""

    def __init__(self, username: str = "ผู้ใช้", parent=None):
        super().__init__(parent)
        self.username = username
        self.collapsed = False
        self.setCursor(Qt.PointingHandCursor)
        self.apply_scale()

    def apply_scale(self) -> None:
        self.setFixedHeight(px(44))
        self.update()

    def set_collapsed(self, collapsed: bool) -> None:
        self.collapsed = collapsed
        self.setToolTip(self.username if collapsed else "")
        self.update()

    def set_username(self, username: str) -> None:
        self.username = username or "ผู้ใช้"
        self.set_collapsed(self.collapsed)

    def _initial(self) -> str:
        return self.username[:1].upper()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.underMouse():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color("hover")))
            painter.drawRoundedRect(QRectF(self.rect()), px(8), px(8))
        size = px(30)
        left = (self.width() - size) / 2 if self.collapsed else px(8)
        avatar = QRectF(left, (self.height() - size) / 2, size, size)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color("border")))
        painter.drawEllipse(avatar)
        painter.setPen(QColor(color("text")))
        painter.drawText(avatar, Qt.AlignCenter, self._initial())
        if self.collapsed:
            return
        text = QRectF(avatar.right() + px(10), 0, self.width() - avatar.right() - px(40), self.height())
        name = QFontMetrics(self.font()).elidedText(self.username, Qt.ElideRight, int(text.width()))
        painter.drawText(text, Qt.AlignVCenter | Qt.AlignLeft, name)
        x, y, arm = self.width() - px(16), self.height() / 2, px(4)
        painter.setPen(QPen(QColor(color("muted")), px(2), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline([QPointF(x - arm, y + arm / 2), QPointF(x, y - arm / 2), QPointF(x + arm, y + arm / 2)])
