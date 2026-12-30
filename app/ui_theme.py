"""The look of the whole GUI in one place: colours, and sizes that follow the screen.

Sizes are written for a 1280x720 screen. ``px(16)`` and ``@16`` in STYLE_TEMPLATE give that
size on the screen in use, so text is as readable on a 4K television as on a small monitor.
"""

import re

COLORS = {
    "bg": "#0d0d0d",            # the page
    "side": "#141414",          # sidebar
    "raised": "#1c1c1c",        # message box, popups, cards
    "field": "#262626",         # text fields, the user's messages
    "hover": "#2b2b2b",
    "line": "#2a2a2a",          # quiet dividers
    "border": "#3a3a3a",        # edges of things that can be used
    "border_strong": "#6a6a6a",
    "text": "#ededed",
    "muted": "#a0a0a0",
    "disabled": "#707070",
    "solid": "#ededed",         # the main button of a view
    "solid_hover": "#c4c4c4",
    "solid_pressed": "#a3a3a3",
    "on_solid": "#141414",
    "danger": "#ff8f8f",        # text
    "danger_fill": "#c93a3a",
    "danger_hover": "#dc4a4a",
    "danger_line": "#6e3434",
    "danger_soft": "#2a1717",
    "success": "#5fd49a",
    "success_soft": "#14291f",
    "warning": "#f0c060",
}

_scale = 1.0


def screen_scale(width: int, height: int) -> float:
    """1 up to about 1760x990, then larger with the screen. The system's own display scaling
    is already in width and height."""
    return max(1.0, min(3.0, width / 1760, height / 990))


def set_scale(scale: float) -> None:
    global _scale
    _scale = scale


def px(size: float) -> int:
    return max(1, round(size * _scale))


def color(name: str) -> str:
    return COLORS[name]


def styled(template: str) -> str:
    """The stylesheet with ``$name`` as colours and ``@16`` as sizes on this screen."""
    template = re.sub(r"\$(\w+)", lambda match: COLORS[match[1]], template)
    return re.sub(r"@(\d+)", lambda match: f"{px(int(match[1]))}px", template)


STYLE_TEMPLATE = """
QWidget { background: $bg; color: $text; font-family: "Segoe UI", "Noto Sans Thai", "Noto Sans"; font-size: @15; }
QLabel { background: transparent; }
QToolTip { background: $raised; color: $text; border: 1px solid $border; padding: @4 @8; }
QLabel#title { font-size: @28; font-weight: 600; }
QLabel#pageTitle { font-size: @22; font-weight: 600; }
QLabel#muted { color: $muted; }
QLabel#error { color: $danger; font-size: @13; min-height: @20; }
QLabel#success { color: $success; }

QPushButton { background: $raised; border: 1px solid $border; border-radius: @10; padding: @9 @18; }
QPushButton:hover { background: $hover; border-color: $border_strong; }
QPushButton:pressed { background: $field; }
QPushButton:disabled { background: $side; color: $disabled; border-color: $line; }
QPushButton#primary { background: $solid; color: $on_solid; border-color: $solid; font-weight: 600; }
QPushButton#primary:hover { background: $solid_hover; border-color: $solid_hover; }
QPushButton#primary:pressed { background: $solid_pressed; border-color: $solid_pressed; }
QPushButton#primary:disabled { background: $field; color: $disabled; border-color: $field; }
QPushButton#danger { background: $danger_fill; color: white; border-color: $danger_fill; font-weight: 600; }
QPushButton#danger:hover { background: $danger_hover; border-color: $danger_hover; }

QLineEdit, QComboBox { background: $field; border: 1px solid $border; border-radius: @10; padding: @9 @14; min-height: @24; selection-background-color: #555555; selection-color: white; }
QLineEdit:focus, QComboBox:focus { border-color: $text; }
QComboBox QAbstractItemView { background: $raised; color: $text; selection-background-color: $hover; }

QLabel#skillTitle { font-size: @22; font-weight: 600; }
QLabel#skillSubtitle, QLabel#skillEmpty { color: $muted; font-size: @14; }
QPushButton#skillNav { background: transparent; color: $muted; border: none; border-radius: @8; padding: @9 @12; text-align: left; }
QPushButton#skillNav:hover { background: $hover; color: $text; }
QPushButton#skillNav:checked { background: $hover; color: $text; }
QLabel#skillNavCount { color: $muted; font-size: @13; }
QFrame#skillRow { background: transparent; border: none; border-bottom: 1px solid $line; }
QLabel#skillName { font-size: @15; font-weight: 600; }
QLabel#skillDescription { color: $muted; font-size: @14; }
QLabel#skillVersion { color: $muted; font-size: @12; }
QPushButton#small { background: transparent; border-radius: @8; padding: @6 @12; font-size: @13; }
QPushButton#small:hover { background: $hover; }
QPushButton#filter { background: $field; border-radius: @8; padding: @6 @12; font-size: @13; }
QPushButton#filter:hover { background: $hover; }
QPushButton#small:disabled { color: $muted; border-color: transparent; }
QPushButton#small[done="true"]:disabled { color: $success; }
QLabel#skillStatus { color: $success; font-size: @13; }
QLabel#skillStatus[error="true"] { color: $danger; }
QPlainTextEdit#promptText { background: $field; border: 1px solid $border; border-radius: @10; padding: @8 @10; selection-background-color: #555555; selection-color: white; }
QPlainTextEdit#promptText:focus { border-color: $text; }

QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: @10; margin: @2; }
QScrollBar::handle:vertical { background: $border; border-radius: @3; min-height: @40; }
QScrollBar::handle:vertical:hover { background: $border_strong; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QMenu { background: $raised; border: 1px solid $border; border-radius: @10; padding: @6; icon-size: @20; }
QMenu::item { background: transparent; padding: @9 @24; border-radius: @6; }
QMenu::item:selected { background: $hover; }
QMenu::separator { height: 1px; background: $line; margin: @6 @8; }

QDialog#popup, QScrollArea#plainScroll, QScrollArea#plainScroll > QWidget { background: transparent; }
QLabel#pageTitle[error="true"] { color: $danger; }
QLabel#fieldLabel { color: $muted; font-size: @14; }
QLabel#fieldRequired { color: $danger; font-size: @14; }
QPushButton#linkButton { background: transparent; color: $muted; border: none; padding: @9 @4; }
QPushButton#linkButton:hover { color: $text; }
QPushButton#linkButton:disabled { color: $disabled; }
QProgressBar { background: $field; border: none; border-radius: @2; }
QProgressBar::chunk { background: $text; border-radius: @2; }

QFrame#sidebar { background: $side; border: none; border-right: 1px solid $line; }
QWidget#plain { background: transparent; }
QLabel#brand { font-size: @15; font-weight: 600; }
QLabel#section { color: $muted; font-size: @12; }
QFrame#sideLine { background: $line; border: none; }
QPushButton#iconButton { background: transparent; border: none; border-radius: @8; padding: 0; }
QPushButton#iconButton:hover { background: $hover; }
QPushButton#sideButton { background: transparent; border: none; border-radius: @8; padding: @8 @12; text-align: left; }
QPushButton#sideButton:hover { background: $hover; }
QPushButton#sideButton[collapsed="true"] { text-align: center; padding: 0; }
QFrame#modeBox { background: $bg; border: none; border-radius: @8; }
QPushButton#modeButton { background: transparent; color: $muted; border: none; border-radius: @6; padding: @5 @4; font-size: @13; }
QPushButton#modeButton:hover { color: $text; }
QPushButton#modeButton:checked { background: $hover; color: $text; }

QLabel#greeting { font-size: @26; font-weight: 600; }
QLabel#greetingHint { color: $muted; font-size: @15; }
QTextEdit { background: transparent; border: none; selection-background-color: #555555; selection-color: white; }
QTextEdit#msgUser { background: $field; border-radius: @14; font-size: @15; }
QLabel#recoveryCode { background: $field; border: 1px solid $border; border-radius: @12; padding: @16; font-family: Consolas, "DejaVu Sans Mono", monospace; font-size: @26; font-weight: 600; }
QTextEdit#notice { color: $muted; font-size: @15; }
QTextEdit#notice QWidget { background: transparent; }
QTextEdit#msgAi { font-size: @16; }
QLabel#msgTime { color: $muted; font-size: @12; }
QLabel#activityStatus { color: $muted; font-size: @13; }
QLabel#activityStatus[error="true"] { color: $danger; }
QPushButton#report { background: $danger_soft; color: $danger; border: 1px solid $danger_line; border-radius: @8; padding: @4 @12; font-size: @13; }
QPushButton#report:hover { background: $danger_line; color: white; }
QFrame#composer { background: $raised; border: 1px solid $border; border-radius: @18; }
QFrame#composer QPlainTextEdit { selection-background-color: #555555; selection-color: white; background: transparent; border: none; padding: 0; font-size: @16; }
QPushButton#micButton { background: transparent; border: 1px solid $border; border-radius: @10; padding: 0; }
QPushButton#micButton:hover { background: $hover; }
QPushButton#micButton:disabled { border-color: $line; }
QPushButton#micButton[recording="true"] { background: $danger_fill; border-color: $danger_fill; }
QPushButton#send { background: $solid; border: none; border-radius: @10; padding: 0; }
QPushButton#send:hover { background: $solid_hover; }
QPushButton#send:pressed { background: $solid_pressed; }
QPushButton#send:disabled { background: $field; }
"""


def build_style() -> str:
    return styled(STYLE_TEMPLATE)
