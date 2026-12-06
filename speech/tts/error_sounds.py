"""Fixed spoken messages for errors, made once as sound files and played from them, so the
user hears what happened even without the chat window (and even if speech synthesis fails
later). A file is made again when its text changes, since the text is part of its name."""

import hashlib
import wave
from pathlib import Path

import numpy as np

from speech.tts.config import SAMPLE_RATE

SOUND_DIR = Path(__file__).resolve().parent / "sounds"
MESSAGES = {
    "not_heard": "ไม่ได้ยินครับ ลองพูดอีกครั้งนะครับ",
    "stt_failed": "แปลงเสียงเป็นข้อความไม่สำเร็จครับ",
    "failed": "ทำคำสั่งไม่สำเร็จครับ",  # any error of the AI or a skill
}


def sound_path(key: str) -> Path:
    digest = hashlib.sha1(MESSAGES[key].encode("utf-8")).hexdigest()[:8]
    return SOUND_DIR / f"{key}-{digest}.wav"


def prepare(engine) -> None:
    """Makes the files that are missing with the loaded voice model."""
    SOUND_DIR.mkdir(parents=True, exist_ok=True)
    for key, text in MESSAGES.items():
        path = sound_path(key)
        if path.is_file():
            continue
        for old in SOUND_DIR.glob(f"{key}-*.wav"):  # an older text of this message
            old.unlink()
        audio = np.concatenate([engine.synthesize(part) for part in engine.split(text)])
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes((np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes())


def load(key: str) -> np.ndarray | None:
    path = sound_path(key)
    if not path.is_file():
        return None
    with wave.open(str(path), "rb") as sound:
        data = sound.readframes(sound.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32767
