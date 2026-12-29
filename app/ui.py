"""Public UI facade kept for backwards-compatible imports."""

from app.ui_common import (
    CameraView,
    FaceCameraPreview,
    MessageInput,
    ProfileButton,
    ToggleSwitch,
    clear_layout,
    make_icon,
    make_menu_icon,
)
from app.ui_dialogs import (
    ConfirmDialog,
    FaceScanDialog,
    FormDialog,
    LoadingDialog,
    LockPage,
    LoginPage,
    NoticeDialog,
    RecoveryCodeDialog,
)
from app.ui_pages import ChatPage, MainWindow, SkillsDialog, UsersDialog, numpy_to_pixmap

__all__ = [
    "CameraView",
    "ConfirmDialog",
    "ChatPage",
    "FaceCameraPreview",
    "FaceScanDialog",
    "FormDialog",
    "LoadingDialog",
    "LockPage",
    "LoginPage",
    "MainWindow",
    "MessageInput",
    "NoticeDialog",
    "ProfileButton",
    "RecoveryCodeDialog",
    "SkillsDialog",
    "ToggleSwitch",
    "UsersDialog",
    "clear_layout",
    "make_icon",
    "make_menu_icon",
    "numpy_to_pixmap",
]
