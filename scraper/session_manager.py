from __future__ import annotations

import logging
from pathlib import Path

from playwright.sync_api import BrowserContext, Error, Playwright

from config import BROWSER_CHANNELS, BROWSER_HEADLESS, BROWSER_PROFILE_DIR, SESSION_FILE


class SessionManager:
    def __init__(
        self,
        session_file: Path = SESSION_FILE,
        browser_profile_dir: Path = BROWSER_PROFILE_DIR,
    ) -> None:
        self.session_file = session_file
        self.browser_profile_dir = browser_profile_dir

    @property
    def has_saved_session(self) -> bool:
        return self.session_file.exists() and self.session_file.stat().st_size > 0

    @property
    def has_browser_profile(self) -> bool:
        return self.browser_profile_dir.exists()

    def create_context(self, playwright: Playwright) -> BrowserContext:
        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)

        if self.has_browser_profile:
            logging.info("Using persistent browser profile at %s", self.browser_profile_dir)
        else:
            logging.info("Creating persistent browser profile at %s", self.browser_profile_dir)

        base_launch_options = {
            "headless": BROWSER_HEADLESS,
            "slow_mo": 120,
            "args": ["--autoplay-policy=no-user-gesture-required"],
        }

        if self.has_saved_session:
            logging.info("Found saved storage state at %s", self.session_file)

        last_error: Exception | None = None
        for channel in BROWSER_CHANNELS:
            launch_options = dict(base_launch_options)
            if channel:
                launch_options["channel"] = channel

            try:
                label = channel or "playwright chromium"
                logging.info("Opening browser with %s.", label)
                return playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.browser_profile_dir),
                    **launch_options,
                )
            except Error as exc:
                last_error = exc
                logging.warning("Could not open %s: %s", channel or "playwright chromium", exc)

        raise RuntimeError("Unable to open Chrome, Edge, or Playwright Chromium.") from last_error

    def save(self, context: BrowserContext) -> None:
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(self.session_file))
        logging.info("Saved browser session to %s and profile to %s", self.session_file, self.browser_profile_dir)
