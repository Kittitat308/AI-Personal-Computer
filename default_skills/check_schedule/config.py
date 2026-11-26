import os
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SKILL_DIR.parents[1]
MCP_HOST = "127.0.0.1"
MCP_PORT = int(os.environ.get("MCP_PORT", "8767"))
USER_DATA_DIR = Path(
    os.environ.get("AIPC_USER_DATA_DIR", "").strip()
    or PROJECT_ROOT / "data" / "users" / "default"
).resolve()
TOKEN_PATH = USER_DATA_DIR / "calendar_token.json"
