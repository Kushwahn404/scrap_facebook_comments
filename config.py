from __future__ import annotations

from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
EXPORTS_DIR = BASE_DIR / "exports"
SESSION_FILE = BASE_DIR / "session.json"
BROWSER_PROFILE_DIR = BASE_DIR / "browser_profile"

BROWSER_HEADLESS = False
BROWSER_CHANNELS = ["chrome", "msedge", None]
DEFAULT_TIMEOUT_MS = 30_000
KEEP_BROWSER_OPEN_ON_FINISH = True
WAIT_FOR_MANUAL_PAGE_READY = True

SCROLL_PAUSE_SECONDS = 0.8
CLICK_PAUSE_SECONDS = 0.5
MANUAL_LOGIN_TIMEOUT_SECONDS = 300
MAX_SCROLL_ROUNDS = 500
MAX_BUTTON_CLICK_ROUNDS = 2
SCROLL_PIXELS = 4200
STABLE_SCROLL_ROUNDS = 25

EXPORT_COLUMNS = [
    "source_url",
    "commenter_name",
    "comment_text",
    "comment_time",
    "profile_link",
    "scraped_at",
]
