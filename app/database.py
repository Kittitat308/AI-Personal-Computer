import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from core import user_prompts



@dataclass(frozen=True)
class User:
    id: int
    username: str


@dataclass(frozen=True)
class DeviceSettings:
    user_id: int
    microphone_enabled: bool
    camera_enabled: bool
    tts_enabled: bool
    claude_enabled: bool = False
    text_size: int = 0  # 0 normal, 1 large, 2 very large
    accept_shared: bool = False  # other users may send this one skills


@dataclass(frozen=True)
class UserPrompt:
    id: int
    name: str
    text: str
    enabled: bool


USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9]{0,31}$")
USERNAME_START_PATTERN = re.compile(r"^[a-z]")
PASSWORD_PATTERN = re.compile(r"^(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9]{8,}$")
# No I, L, O, 0 or 1: they look alike when the user writes the code down.
RECOVERY_CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RECOVERY_CODE_LENGTH = 12
DEVICE_SETTING_COLUMNS = {
    "microphone": "microphone_enabled",
    "camera": "camera_enabled",
    "tts": "tts_enabled",
    "claude": "claude_enabled",
}


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._hasher = PasswordHasher()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._lock, self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE
                        CHECK (
                            length(username) BETWEEN 1 AND 32
                            AND username GLOB '[a-z]*'
                            AND username NOT GLOB '*[^a-z0-9]*'
                        ),
                    password_hash TEXT NOT NULL,
                    recovery_code_hash TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS face_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    embedding BLOB NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_face_profiles_user_id
                    ON face_profiles(user_id);
                """
            )
            columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "recovery_code_hash" not in columns:
                connection.execute("ALTER TABLE users ADD COLUMN recovery_code_hash TEXT")
            # From when a lost password was recovered by e-mail, and users had a second name.
            for column in ("recovery_gmail", "recovery_gmail_verified", "nickname"):
                if column in columns:
                    connection.execute(f"ALTER TABLE users DROP COLUMN {column}")
            self._enforce_linux_username_rules(connection)
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS device_settings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL UNIQUE,
                    microphone_enabled INTEGER NOT NULL DEFAULT 1 CHECK (microphone_enabled IN (0, 1)),
                    camera_enabled INTEGER NOT NULL DEFAULT 1 CHECK (camera_enabled IN (0, 1)),
                    tts_enabled INTEGER NOT NULL DEFAULT 1 CHECK (tts_enabled IN (0, 1)),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                INSERT OR IGNORE INTO device_settings(user_id)
                SELECT id FROM users;

                -- Each user's own choice for a skill. A skill with no row is
                -- on when it is one of the system's own skills, off otherwise.
                CREATE TABLE IF NOT EXISTS user_skills (
                    user_id INTEGER NOT NULL,
                    skill_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                    PRIMARY KEY (user_id, skill_id),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                -- What each user wrote for the AI to follow or know.
                CREATE TABLE IF NOT EXISTS user_prompts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    text TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_user_prompts_user_id
                    ON user_prompts(user_id);

                -- AI choices and API keys from when other AIs could be picked.
                DROP TABLE IF EXISTS ai_settings;
                DROP TABLE IF EXISTS ai_api_keys;
                DROP TABLE IF EXISTS ai_api_keys_old;
                """
            )
            device_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(device_settings)").fetchall()
            }
            if "claude_enabled" not in device_columns:
                connection.execute(
                    "ALTER TABLE device_settings ADD COLUMN claude_enabled INTEGER NOT NULL "
                    "DEFAULT 0 CHECK (claude_enabled IN (0, 1))"
                )
            if "text_size" not in device_columns:
                connection.execute(
                    "ALTER TABLE device_settings ADD COLUMN text_size INTEGER NOT NULL "
                    "DEFAULT 0 CHECK (text_size IN (0, 1, 2))"
                )
            if "accept_shared" not in device_columns:
                connection.execute(
                    "ALTER TABLE device_settings ADD COLUMN accept_shared INTEGER NOT NULL "
                    "DEFAULT 0 CHECK (accept_shared IN (0, 1))"
                )

    @staticmethod
    def _enforce_linux_username_rules(connection: sqlite3.Connection) -> None:
        duplicate = connection.execute(
            """
            SELECT lower(username) AS normalized
            FROM users
            GROUP BY lower(username)
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        ).fetchone()
        if duplicate is not None:
            raise RuntimeError(
                "มีชื่อผู้ใช้ซ้ำกันเมื่อไม่แยกตัวพิมพ์เล็กและใหญ่ "
                "กรุณาแก้ชื่อผู้ใช้ก่อนเปิดระบบ"
            )

        invalid = connection.execute(
            """
            SELECT username
            FROM users
            WHERE length(username) NOT BETWEEN 1 AND 32
               OR lower(username) NOT GLOB '[a-z]*'
               OR lower(username) GLOB '*[^a-z0-9]*'
            LIMIT 1
            """
        ).fetchone()
        if invalid is not None:
            raise RuntimeError(
                "ชื่อผู้ใช้เดิมไม่ตรงกับกฎของ Linux account: "
                f"{invalid['username']}"
            )

        connection.execute(
            "UPDATE users SET username = lower(username) WHERE username <> lower(username)"
        )
        connection.executescript(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase
                ON users(username COLLATE NOCASE);

            CREATE TRIGGER IF NOT EXISTS validate_users_username_insert
            BEFORE INSERT ON users
            WHEN length(NEW.username) NOT BETWEEN 1 AND 32
              OR NEW.username NOT GLOB '[a-z]*'
              OR NEW.username GLOB '*[^a-z0-9]*'
            BEGIN
                SELECT RAISE(ABORT, 'invalid Linux username');
            END;

            CREATE TRIGGER IF NOT EXISTS validate_users_username_update
            BEFORE UPDATE OF username ON users
            WHEN length(NEW.username) NOT BETWEEN 1 AND 32
              OR NEW.username NOT GLOB '[a-z]*'
              OR NEW.username GLOB '*[^a-z0-9]*'
            BEGIN
                SELECT RAISE(ABORT, 'invalid Linux username');
            END;
            """
        )

    def create_user(
        self,
        username: str,
        password: str,
        embeddings: list[np.ndarray] | None = None,
    ) -> User:
        username = username.strip()
        validation_errors = self.validate_new_user(username, password)
        if validation_errors:
            raise ValueError(next(iter(validation_errors.values())))

        password_hash = self._hasher.hash(password)
        with self._lock, self._connection() as connection:
            try:
                cursor = connection.execute(
                    "INSERT INTO users(username, password_hash) VALUES (?, ?)",
                    (username, password_hash),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError("ชื่อผู้ใช้นี้มีอยู่แล้ว") from error

            user_id = int(cursor.lastrowid)
            connection.execute(
                "INSERT INTO device_settings(user_id) VALUES (?)",
                (user_id,),
            )
            self._replace_embeddings(connection, user_id, embeddings or [])
            return User(user_id, username)

    def get_device_settings(self, user_id: int) -> DeviceSettings:
        with self._lock, self._connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO device_settings(user_id) VALUES (?)",
                (user_id,),
            )
            row = connection.execute(
                """
                SELECT user_id, microphone_enabled, camera_enabled, tts_enabled,
                       claude_enabled, text_size, accept_shared
                FROM device_settings
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
        if row is None:
            raise ValueError("ไม่พบการตั้งค่าอุปกรณ์ของผู้ใช้")
        return DeviceSettings(
            user_id=int(row["user_id"]),
            microphone_enabled=bool(row["microphone_enabled"]),
            camera_enabled=bool(row["camera_enabled"]),
            tts_enabled=bool(row["tts_enabled"]),
            claude_enabled=bool(row["claude_enabled"]),
            text_size=int(row["text_size"]),
            accept_shared=bool(row["accept_shared"]),
        )

    def set_accept_shared(self, user_id: int, accept: bool) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE device_settings SET accept_shared = ? WHERE user_id = ?",
                (int(accept), user_id),
            )

    def set_text_size(self, user_id: int, size: int) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE device_settings SET text_size = ? WHERE user_id = ?",
                (size, user_id),
            )

    def update_device_setting(self, user_id: int, device: str, enabled: bool) -> None:
        column = DEVICE_SETTING_COLUMNS.get(device)
        if column is None:
            raise ValueError("ชื่ออุปกรณ์ไม่ถูกต้อง")
        with self._lock, self._connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO device_settings(user_id) VALUES (?)",
                (user_id,),
            )
            connection.execute(
                f"UPDATE device_settings SET {column} = ? WHERE user_id = ?",
                (int(enabled), user_id),
            )

    def get_skill_choices(self, user_id: int) -> dict[str, bool]:
        """The skills the user turned on or off; others follow the default."""
        with self._lock, self._connection() as connection:
            rows = connection.execute(
                "SELECT skill_id, enabled FROM user_skills WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        return {str(row["skill_id"]): bool(row["enabled"]) for row in rows}

    def set_skill_enabled(self, user_id: int, skill_id: str, enabled: bool) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                """
                INSERT INTO user_skills(user_id, skill_id, enabled) VALUES (?, ?, ?)
                ON CONFLICT(user_id, skill_id) DO UPDATE SET enabled = excluded.enabled
                """,
                (user_id, skill_id, int(enabled)),
            )

    def list_prompts(self, user_id: int) -> list[UserPrompt]:
        with self._lock, self._connection() as connection:
            rows = connection.execute(
                "SELECT id, name, text, enabled FROM user_prompts WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        return [
            UserPrompt(int(row["id"]), str(row["name"]), str(row["text"]), bool(row["enabled"]))
            for row in rows
        ]

    def save_prompt(self, user_id: int, prompt_id: int | None, name: str, text: str) -> None:
        """A new prompt (off) when ``prompt_id`` is None, otherwise the changed one."""
        name, text = user_prompts.check(name, text)
        with self._lock, self._connection() as connection:
            same_name = connection.execute(
                "SELECT 1 FROM user_prompts WHERE user_id = ? AND name = ? AND id IS NOT ?",
                (user_id, name, prompt_id),
            ).fetchone()
            if same_name is not None:
                raise ValueError("มีชื่อนี้อยู่แล้ว กรุณาใช้ชื่ออื่น")
            if prompt_id is None:
                connection.execute(
                    "INSERT INTO user_prompts(user_id, name, text) VALUES (?, ?, ?)",
                    (user_id, name, text),
                )
            else:
                connection.execute(
                    "UPDATE user_prompts SET name = ?, text = ? WHERE id = ? AND user_id = ?",
                    (name, text, prompt_id, user_id),
                )
                self._check_prompts_total(connection, user_id)

    def set_prompt_enabled(self, user_id: int, prompt_id: int, enabled: bool) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE user_prompts SET enabled = ? WHERE id = ? AND user_id = ?",
                (int(enabled), prompt_id, user_id),
            )
            if enabled:
                self._check_prompts_total(connection, user_id)

    @staticmethod
    def _check_prompts_total(connection: sqlite3.Connection, user_id: int) -> None:
        """Undoes the change (by raising inside its transaction) when too much would be on."""
        total = connection.execute(
            "SELECT COALESCE(SUM(LENGTH(text)), 0) FROM user_prompts WHERE user_id = ? AND enabled = 1",
            (user_id,),
        ).fetchone()[0]
        if total > user_prompts.TOTAL_CHARS:
            raise ValueError(f"ที่เปิดอยู่รวมกันเกิน {user_prompts.TOTAL_CHARS} ตัวอักษร")

    def delete_prompt(self, user_id: int, prompt_id: int) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "DELETE FROM user_prompts WHERE id = ? AND user_id = ?", (prompt_id, user_id)
            )

    def authenticate(self, username: str, password: str) -> User | None:
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
        if row is None:
            return None
        try:
            self._hasher.verify(row["password_hash"], password)
        except VerifyMismatchError:
            return None
        if self._hasher.check_needs_rehash(row["password_hash"]):
            with self._lock, self._connection() as connection:
                connection.execute(
                    "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (self._hasher.hash(password), row["id"]),
                )
        return User(int(row["id"]), str(row["username"]))

    def list_face_profiles(self) -> list[tuple[User, np.ndarray]]:
        with self._lock, self._connection() as connection:
            rows = connection.execute(
                """
                SELECT users.id, users.username, face_profiles.embedding
                FROM face_profiles
                JOIN users ON users.id = face_profiles.user_id
                ORDER BY users.id, face_profiles.id
                """
            ).fetchall()
        return [
            (
                User(
                    int(row["id"]),
                    str(row["username"]),
                ),
                np.frombuffer(row["embedding"], dtype=np.float32).copy(),
            )
            for row in rows
        ]

    def replace_face_profiles(
        self, user_id: int, embeddings: list[np.ndarray], take_from: list[int] | None = None
    ) -> None:
        """Save the user's face; the accounts in ``take_from`` lose theirs."""
        if not embeddings:
            raise ValueError("ไม่พบข้อมูลใบหน้าสำหรับบันทึก")
        with self._lock, self._connection() as connection:
            connection.executemany(
                "DELETE FROM face_profiles WHERE user_id = ?",
                [(other,) for other in take_from or []],
            )
            self._replace_embeddings(connection, user_id, embeddings)

    def user_has_face_profiles(self, user_id: int) -> bool:
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM face_profiles WHERE user_id = ? LIMIT 1",
                (user_id,),
            ).fetchone()
        return row is not None

    def get_user(self, user_id: int) -> User | None:
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT id, username FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return User(int(row["id"]), str(row["username"]))

    def list_users(self) -> list[User]:
        """Every account, the first one made first: that one is the admin."""
        with self._lock, self._connection() as connection:
            rows = connection.execute(
                "SELECT id, username FROM users ORDER BY id"
            ).fetchall()
        return [User(int(row["id"]), str(row["username"])) for row in rows]

    def is_admin(self, user_id: int | None) -> bool:
        users = self.list_users()
        return bool(users) and users[0].id == user_id

    def delete_user(self, user_id: int) -> None:
        """The account with its faces, settings and skill choices."""
        with self._lock:
            with self._connection() as connection:
                # Overwritten in the file too, so no face or password hash stays behind.
                connection.execute("PRAGMA secure_delete = ON")
                connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
            # Older copies of a face can still lie in unused parts of the file (SQLite moves
            # rows around), so the file is written again with only what is in use.
            try:
                with self._connection() as connection:
                    connection.execute("VACUUM")
            except sqlite3.Error as error:
                print(f"DATABASE: {error}")  # such as a full disk; the account is gone

    def has_recovery_code(self, user_id: int) -> bool:
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM users WHERE id = ? AND recovery_code_hash IS NOT NULL",
                (user_id,),
            ).fetchone()
        return row is not None

    def new_recovery_code(self, user_id: int) -> str:
        """A new code in place of the old one. Only its hash is kept, so it can be
        shown to the user this once."""
        code = "".join(
            secrets.choice(RECOVERY_CODE_LETTERS) for _ in range(RECOVERY_CODE_LENGTH)
        )
        with self._lock, self._connection() as connection:
            cursor = connection.execute(
                "UPDATE users SET recovery_code_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (self._hasher.hash(code), user_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("ไม่พบบัญชีผู้ใช้")
        return "-".join(code[i:i + 4] for i in range(0, len(code), 4))

    def user_by_recovery_code(self, username: str, code: str) -> User | None:
        """The user when the code is theirs. Case, spaces and dashes do not matter."""
        code = re.sub(r"[\s-]", "", code).upper()
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT id, username, recovery_code_hash FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
        if row is None or row["recovery_code_hash"] is None:
            return None
        try:
            self._hasher.verify(row["recovery_code_hash"], code)
        except VerifyMismatchError:
            return None
        return User(int(row["id"]), str(row["username"]))

    @staticmethod
    def _replace_embeddings(
        connection: sqlite3.Connection,
        user_id: int,
        embeddings: list[np.ndarray],
    ) -> None:
        if not embeddings:
            return
        connection.execute("DELETE FROM face_profiles WHERE user_id = ?", (user_id,))
        connection.executemany(
            "INSERT INTO face_profiles(user_id, embedding) VALUES (?, ?)",
            [
                (user_id, np.asarray(item, dtype=np.float32).tobytes())
                for item in embeddings
            ],
        )

    def update_user(
        self,
        user_id: int,
        username: str,
    ) -> User:
        username = username.strip()
        errors = self.validate_username(username)
        if errors:
            raise ValueError(next(iter(errors.values())))
        with self._lock, self._connection() as connection:
            try:
                connection.execute(
                    """
                    UPDATE users
                    SET username = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (username, user_id),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError("ชื่อผู้ใช้นี้มีอยู่แล้ว") from error
        return User(user_id, username)

    @staticmethod
    def validate_username(username: str) -> dict[str, str]:
        errors: dict[str, str] = {}
        username = username.strip()
        if not username:
            errors["username"] = "กรุณากรอกชื่อผู้ใช้"
        elif USERNAME_START_PATTERN.match(username) is None:
            errors["username"] = (
                "ชื่อผู้ใช้ต้องขึ้นต้นด้วยตัวอักษรภาษาอังกฤษตัวเล็ก"
            )
        elif len(username) > 32:
            errors["username"] = "ชื่อผู้ใช้ต้องไม่เกิน 32 ตัวอักษร"
        elif USERNAME_PATTERN.fullmatch(username) is None:
            errors["username"] = (
                "ใช้ได้เฉพาะตัวอักษรภาษาอังกฤษตัวเล็กกับตัวเลขเท่านั้น"
            )
        return errors

    @staticmethod
    def validate_new_user(
        username: str,
        password: str,
    ) -> dict[str, str]:
        errors = Database.validate_username(username)
        if PASSWORD_PATTERN.fullmatch(password) is None:
            errors["password"] = (
                "รหัสผ่านต้องมีอังกฤษและตัวเลข อย่างน้อย 8 ตัว"
            )
        return errors

    def change_password(self, user_id: int, current: str, new: str) -> None:
        self._validate_password(new, "รหัสผ่านใหม่")
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise ValueError("ไม่พบบัญชีผู้ใช้")
            try:
                self._hasher.verify(row["password_hash"], current)
            except VerifyMismatchError as error:
                raise ValueError("รหัสผ่านปัจจุบันไม่ถูกต้อง") from error
            connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (self._hasher.hash(new), user_id),
            )

    def reset_password(self, user_id: int, new: str) -> None:
        self._validate_password(new, "รหัสผ่านใหม่")
        with self._lock, self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE users
                SET password_hash = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (self._hasher.hash(new), user_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("ไม่พบบัญชีผู้ใช้")

    @staticmethod
    def _validate_password(password: str, label: str = "รหัสผ่าน") -> None:
        if PASSWORD_PATTERN.fullmatch(password) is None:
            raise ValueError(
                f"{label}ต้องมีอังกฤษและตัวเลข อย่างน้อย 8 ตัว"
            )
