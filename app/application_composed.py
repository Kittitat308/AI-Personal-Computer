"""Composition root for the desktop application implementation."""

from app.application_support import *

from app.application_accounts import AccountMixin
from app.application_chat import ChatMixin
from app.application_lifecycle import LifecycleMixin
from app.application_lock import LockMixin
from app.application_prompts import PromptsMixin
from app.application_voice import VoiceDeviceMixin


class ThreadBridge(QObject):
    utterance = Signal(object)
    voice_error = Signal(str)
    push_to_talk_pressed = Signal()
    push_to_talk_released = Signal()
    stop_requested = Signal()


class DesktopApplication(
    LifecycleMixin,
    LockMixin,
    AccountMixin,
    ChatMixin,
    PromptsMixin,
    VoiceDeviceMixin,
):
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.state = RuntimeState()
        self.database = Database(project_root / "data" / "ai_personal_computer.db")
        self.face = FaceService(self.database)
        self.controller = GUIController()
        self.ai_start: asyncio.Task | None = None
        # The last request and its answers, kept until the next request so the
        # user can report it.
        self.last_turn: dict | None = None
        self.skill_builder_task: asyncio.Task | None = None
        # Whose skills Claude is working on, until its changes are in use.
        self.claude_fixing: int | None = None
        # The signed-in user's own skill choices; a skill with none is on when
        # it is one of the system's own skills.
        self.skill_choices: dict[str, bool] = {}
        self.skills_dialog: SkillsDialog | None = None
        self.prompts_dialog: PromptsDialog | None = None
        self.prompts_task: asyncio.Task | None = None
        self.prompts_lock = asyncio.Lock()
        self.prompts_reading: set[int] = set()  # changed, and the AI has not read it yet
        self.prompts_failed: set[int] = set()
        self.controller.skill_enabled = self._skill_enabled
        self.stt = GUISTTService()
        self.stt_ready = False
        self.audio_queue = AudioQueue()
        self.tts_ready = False
        self.window = MainWindow()
        self.bridge = ThreadBridge()
        self.hotkeys = PushToTalkHotkey(
            on_talk_pressed=self.bridge.push_to_talk_pressed.emit,
            on_talk_released=self.bridge.push_to_talk_released.emit,
            on_stop_pressed=self.bridge.stop_requested.emit,
        )
        self.voice_listener: VoiceListener | None = None
        self.manual_recorder = ManualRecorder()
        self.push_to_talk_held = False
        self.push_to_talk_recording = False
        self.resume_voice_listener_after_push = False
        self.current_operation: asyncio.Task | None = None
        self.room_task: asyncio.Task | None = None  # a new AI session being made
        self.making_room = False
        self.stt_in_progress = False
        self.operation_canceling = False
        self.session_lock = asyncio.Lock()
        self.latest_frame = None
        self.last_picture = None
        self.camera_lost_since: float | None = None
        self.camera_next_try = 0.0
        self.camera_reopening = False
        self.login_face_count = 0
        self.face_check_running = False
        self.presence_check_running = False
        self.presence_missing_count = 0
        self.locked_since = 0.0
        self.lock_next_scan = 0.0
        self.lock_check_running = False
        self.lock_wait_for_owner = False
        self.lock_face_seen = 0.0
        self.lock_other_user = None
        self.lock_other_seen = 0.0
        self.registration_dialog: FaceScanDialog | None = None
        self.registration_embeddings: list[np.ndarray] = []
        self.registration_scan_running = False
        self.recovery_dialog: FaceScanDialog | None = None
        self.recovery_face_count = 0
        self.recovery_scan_running = False
        self.recovery_target_user_id: int | None = None
        self.recovery_confirmed = None
        self.account_dialog_open = False
        self.logout_in_progress = False
        self.shutdown_started = False
        self.closed = False
        self.startup_errors: list[str] = []

        self.preview_timer = QTimer()
        self.preview_timer.setInterval(80)
        self.preview_timer.timeout.connect(self._update_camera_preview)
        # The AI saves a turn after its answer is shown, so the size is looked at regularly.
        self.context_timer = QTimer()
        self.context_timer.setInterval(500)
        self.context_timer.timeout.connect(self._show_context)
        self.context_timer.start()
        self.login_timer = QTimer()
        self.login_timer.setInterval(1_000)
        self.login_timer.timeout.connect(self._schedule_login_face_check)
        self.presence_timer = QTimer()
        self.presence_timer.setInterval(60_000)
        self.presence_timer.timeout.connect(self._schedule_presence_check)
        self.lock_timer = QTimer()
        self.lock_timer.setInterval(1_000)
        self.lock_timer.timeout.connect(self._lock_tick)
        self.registration_timer = QTimer()
        self.registration_timer.setInterval(700)
        self.registration_timer.timeout.connect(self._schedule_registration_scan)
        self.recovery_timer = QTimer()
        self.recovery_timer.setInterval(700)
        self.recovery_timer.timeout.connect(self._schedule_recovery_scan)

        self.bridge.utterance.connect(self._on_utterance)
        self.bridge.voice_error.connect(self._on_voice_error)
        self.bridge.push_to_talk_pressed.connect(self._on_push_to_talk_pressed)
        self.bridge.push_to_talk_released.connect(self._on_push_to_talk_released)
        self.bridge.stop_requested.connect(self.stop_current_operation)
        self.window.login.sign_in_requested.connect(self.open_sign_in)
        self.window.login.register_requested.connect(self.open_registration_without_face)
        self.window.lock.password_submitted.connect(self._unlock_with_password)
        self.window.lock.input_used.connect(self._on_lock_input)
        self.window.lock.forgot_requested.connect(self._lock_forgot_password)
        self.window.lock.switch_requested.connect(self._switch_user)
        self.window.lock.other_user_requested.connect(self._switch_to_other_user)
        self.window.close_requested.connect(self._request_shutdown)
        self.window.chat.message_submitted.connect(self._on_typed_message)
        self.window.chat.profile_requested.connect(self.open_profile_menu)
        self.window.chat.toggle_requested.connect(self._on_toggle_requested)
        self.window.chat.voice_mode_changed.connect(self._on_voice_mode_changed)
        self.window.chat.manual_mic_requested.connect(self._on_manual_mic_requested)
        self.window.chat.stop_requested.connect(self.stop_current_operation)
        self.window.chat.report_requested.connect(self.report_last_turn)
        self.window.chat.skills_requested.connect(self.open_skills)
        self.window.chat.prompts_requested.connect(self.open_prompts)
