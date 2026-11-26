import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROMPT_DIR = PROJECT_ROOT / "prompts"
SKILL_DIR = PROJECT_ROOT / "skills"
# Tools that several skills share, such as one browser; a skill names the
# ones it needs in skill.json "uses".
SERVICE_DIR = PROJECT_ROOT / "services"
# Untouched copies of the system's own skills. The skills in SKILL_DIR may be
# edited, so these are what a skill is restored from.
DEFAULT_SKILL_DIR = PROJECT_ROOT / "default_skills"
# The version of each skill the user chose to keep, shared by every user.
# It starts as a copy of the system's own skills; the user saves over it.
SAVED_SKILL_DIR = PROJECT_ROOT / "saved_skills"
MODEL_DIR = PROJECT_ROOT / "models"
# One folder per signed-in user for their tokens and browser profile.
USER_DATA_ROOT = PROJECT_ROOT / "data" / "users"
# Each skill folder keeps the local AI's instructions in this file.
SKILL_INSTRUCTION_FILE = "skill.md"

# Project configuration must take precedence over stale values inherited from
# an already-open terminal or parent process.
load_dotenv(PROJECT_ROOT / ".env", override=True)

# File name of the model in models/, so trying another model only means
# changing this one value.
LOCAL_MODEL = os.getenv("LOCAL_MODEL", "").strip()
LLAMA_SERVER_PATH = os.getenv("LLAMA_SERVER_PATH", "").strip()
# true: answers are spoken. false: no speech, and the voice model is never loaded.
TTS_ENABLED = os.getenv("TTS_ENABLED", "false").strip().casefold() == "true"
SERVER_HOST = "127.0.0.1"
SERVER_PORT = int(os.getenv("LLAMA_SERVER_PORT", "8080"))
# File name in models/ of a Thai-to-English translation model. Chat then picks
# skills from the English sentence; the worker still gets the user's own words.
# Empty: no translation.
TRANSLATE_MODEL = os.getenv("TRANSLATE_MODEL", "").strip()
TRANSLATE_PORT = int(os.getenv("TRANSLATE_PORT", str(SERVER_PORT + 1)))
# Tokens of context for each slot (Chat and Worker).
SLOT_CONTEXT = int(os.getenv("LLAMA_CONTEXT", "4096"))
# Worker prompt caches, one file per set of skills. They hold only the fixed
# part of the prompt (tools, worker prompt, skill instructions), never a task.
SLOT_CACHE_DIR = Path(
    os.getenv("LLAMA_SLOT_CACHE_DIR", "").strip() or PROJECT_ROOT / "data" / "llama_slot_cache"
)
# Upper limit for all cache files together; the least recently used go first.
SLOT_CACHE_MAX_MB = int(os.getenv("LLAMA_SLOT_CACHE_MAX_MB", "1024"))
