import os
from pathlib import Path


SERVICE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SERVICE_DIR.parents[1]
HOST = "127.0.0.1"
# Where skills reach this service; given by the system that starts it.
SERVICE_PORT = int(os.environ.get("SERVICE_PORT", "8790"))
# Kept from the browser skill, so its saved website logins stay.
USER_DATA_DIR = Path(
    os.environ.get("AIPC_BROWSER_DATA_DIR", "").strip()
    or PROJECT_ROOT / "data" / "users" / "default" / "browser_data"
).resolve()
BROWSER_ARGUMENTS = [
    "--disable-blink-features=AutomationControlled",
    # Videos start with sound without needing a click on the page.
    "--autoplay-policy=no-user-gesture-required",
]
