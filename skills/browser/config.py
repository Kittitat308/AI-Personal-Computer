import os
from pathlib import Path


MCP_HOST = "127.0.0.1"
MCP_PORT = int(os.environ.get("MCP_PORT", "8765"))
# The shared browser (services/chromium), given by the system that starts
# this skill because skill.json lists it in "uses".
CHROMIUM_URL = os.environ.get("CHROMIUM_URL", "http://127.0.0.1:8790")
# The websites list in skill.md is the only list of URLs that may be opened.
WEBSITES_FILE = Path(__file__).resolve().parent / "skill.md"
