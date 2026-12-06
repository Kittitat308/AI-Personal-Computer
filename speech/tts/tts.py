import asyncio
import re
import time
import unicodedata

import numpy as np
import sounddevice as sd

from speech.tts import error_sounds
from speech.tts.config import CHUNK_PAUSE, SAMPLE_RATE


class TTSService:
    def __init__(self) -> None:
        self._engine = None

    async def start(self) -> None:
        if self._engine is not None:
            return

        started = time.perf_counter()
        print("กำลังโหลดโมเดลเสียงพูด MakHam Paradee ด้วย CPU...")
        self._engine = await asyncio.to_thread(self._load_engine)
        print(f"โหลดโมเดลเสียงพูดสำเร็จ: {time.perf_counter() - started:.2f} วินาที")
        try:
            await asyncio.to_thread(error_sounds.prepare, self._engine)
        except Exception as error:
            print(f"TTS ERROR: เตรียมเสียงแจ้งข้อผิดพลาดไม่สำเร็จ: {error}")

    @staticmethod
    def _load_engine():
        # Importing the speech libraries takes several seconds, so it happens
        # here, off the event loop, and only when speech is turned on.
        from speech.tts.paradee import ParadeeTTS

        return ParadeeTTS()

    async def speak(self, text: str, synthesized: asyncio.Future | None = None) -> bool:
        """``synthesized`` is set once the last chunk is made, before it has
        finished playing, or at once when nothing is spoken."""
        cleaned_text = self.clean_text(text)

        if not cleaned_text:
            self._mark(synthesized)
            return False

        if self._engine is None:
            self._mark(synthesized)
            print("\nTTS ERROR:\nระบบเสียงพูดยังไม่ได้เริ่มทำงาน\n")
            return False

        chunks = await asyncio.to_thread(self._engine.split, cleaned_text)
        if not chunks:
            self._mark(synthesized)
            return False
        started = time.perf_counter()
        upcoming = asyncio.create_task(asyncio.to_thread(self._engine.synthesize, chunks[0]))

        try:
            for index in range(len(chunks)):
                audio = await upcoming
                upcoming = None
                if index + 1 == len(chunks):
                    self._mark(synthesized)
                if index + 1 < len(chunks):
                    upcoming = asyncio.create_task(
                        asyncio.to_thread(self._engine.synthesize, chunks[index + 1])
                    )
                if audio.size:
                    if index + 1 < len(chunks):
                        audio = np.concatenate([audio, np.zeros(int(SAMPLE_RATE * CHUNK_PAUSE), dtype=np.float32)])
                    await asyncio.to_thread(self._play_blocking, audio)
            print(f"TTS TOTAL: {time.perf_counter() - started:.2f} s")
            return True
        except Exception as error:
            print(f"\nTTS ERROR:\n{error}\n")
            self._mark(synthesized)
            return False
        finally:
            if upcoming is not None:
                upcoming.cancel()

    @staticmethod
    def _mark(synthesized: asyncio.Future | None) -> None:
        if synthesized is not None and not synthesized.done():
            synthesized.set_result(None)

    async def play_error(self, key: str) -> bool:
        """Plays a ready-made error message (see error_sounds)."""
        audio = error_sounds.load(key)
        if audio is None:
            return await self.speak(error_sounds.MESSAGES[key])
        try:
            await asyncio.to_thread(self._play_blocking, audio)
            return True
        except Exception as error:
            print(f"TTS ERROR: {error}")
            return False

    async def close(self) -> None:
        self._engine = None

    @staticmethod
    def clean_text(text: str) -> str:
        text = str(text).strip()
        text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"^\s*[-+•▪◦]\s+", "", text, flags=re.MULTILINE)
        text = re.sub(r"[`*_~#>]", "", text)
        text = "".join(
            character
            for character in text
            if unicodedata.category(character) not in {"So", "Sk", "Cs"}
            and character not in {"️", "‍"}
        )
        return " ".join(text.split())

    @staticmethod
    def _play_blocking(audio: np.ndarray) -> None:
        sd.play(audio.reshape(-1, 1), SAMPLE_RATE)
        sd.wait()
