import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

# Multiplies the speaking speed of the voice (1.0 keeps the voice's own pace).
TTS_SPEED = float(os.getenv("TTS_SPEED", "").strip() or 1.0)
# One thread already synthesizes ~15x faster than speech; 2+ threads saved under 0.1 s.
TTS_THREADS = int(os.getenv("TTS_THREADS", "").strip() or 1)

SAMPLE_RATE = 24_000
# Paradee accepts at most 510 phonemes per call. Long replies are cut at the last
# space before this many phonemes, so each piece is a long natural stretch and
# the first piece plays while the next one is still being generated.
MAX_CHUNK_PHONEMES = 480
# Silence between pieces, in seconds.
CHUNK_PAUSE = 0.2
