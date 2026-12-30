import os
from pathlib import Path


MCP_HOST = "127.0.0.1"
MCP_PORT = int(os.environ.get("MCP_PORT", "8765"))
# The shared browser (services/chromium), given by the system that starts
# this skill because skill.json lists it in "uses".
CHROMIUM_URL = os.environ.get("CHROMIUM_URL", "http://127.0.0.1:8790")
# The websites list in skill.md and the user's own list below
# are the only URLs that may be opened.
WEBSITES_FILE = Path(__file__).resolve().parent / "skill.md"
# The user's own websites, from the links in their system prompts that are on.
USER_WEBSITES_FILE = Path(os.environ.get("AIPC_USER_DATA_DIR", ".")) / "websites.json"
