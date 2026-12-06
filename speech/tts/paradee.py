"""MakHam Paradee Thai text-to-speech (pythaitts, INT8 ONNX bundled with the package)."""

import threading

import numpy as np

from speech.tts.config import MAX_CHUNK_PHONEMES, TTS_SPEED, TTS_THREADS


class ParadeeTTS:
    def __init__(self, speed: float = TTS_SPEED) -> None:
        from pythaitts.preprocess import preprocess_text
        from pythaitts.pretrained.makham.paradee_tts import MakHamTTSParadee

        self._preprocess = preprocess_text
        self._model = MakHamTTSParadee(speed=speed, intra_op_threads=TTS_THREADS)
        self._model.generate("ทดสอบระบบ")  # warm-up so the first reply is not slower
        # The Thai frontend keeps shared state, so one request runs at a time.
        self._lock = threading.Lock()

    def _phonemes(self, text: str) -> int:
        return len(self._model._text_to_phonemes(text))

    def split(self, text: str) -> list[str]:
        """Pieces cut at the last space before MAX_CHUNK_PHONEMES phonemes."""
        with self._lock:
            chunks: list[str] = []
            current = ""
            for phrase in self._preprocess(text).split():
                trial = f"{current} {phrase}".strip()
                if current and self._phonemes(trial) > MAX_CHUNK_PHONEMES:
                    chunks.append(current)
                    current = phrase
                else:
                    current = trial
            if current:
                chunks.append(current)
            return chunks

    def synthesize(self, text: str) -> np.ndarray:
        """Float32 mono audio at 24 kHz, empty when the text has nothing to say."""
        with self._lock:
            # A single phrase with no spaces can still be over the model's limit:
            # halve it until every part fits.
            parts, audio = [text], []
            while parts:
                part = parts.pop(0)
                if len(part) > 1 and self._phonemes(part) > self._model.MAX_PHONEMES:
                    middle = len(part) // 2
                    parts[:0] = [part[:middle], part[middle:]]
                    continue
                audio.append(self._model.generate(part))
            return np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32)
