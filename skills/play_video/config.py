import os
from pathlib import Path

from dotenv import load_dotenv


SKILL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SKILL_DIR.parents[1]
load_dotenv(PROJECT_ROOT / ".env")

MCP_HOST = "127.0.0.1"
MCP_PORT = int(os.environ.get("MCP_PORT", "8768"))
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
# The shared browser (services/chromium), given by the system that starts
# this skill because skill.json lists it in "uses".
CHROMIUM_URL = os.environ.get("CHROMIUM_URL", "http://127.0.0.1:8790")
