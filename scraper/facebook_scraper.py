from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import pandas as pd
from playwright.sync_api import BrowserContext, Page, Playwright, TimeoutError, sync_playwright

from config import (
    CLICK_PAUSE_SECONDS,
    DEFAULT_TIMEOUT_MS,
    EXPORT_COLUMNS,
    EXPORTS_DIR,
    KEEP_BROWSER_OPEN_ON_FINISH,
    MANUAL_LOGIN_TIMEOUT_SECONDS,
    MAX_BUTTON_CLICK_ROUNDS,
    MAX_SCROLL_ROUNDS,
    SCROLL_PIXELS,
    SCROLL_PAUSE_SECONDS,
    STABLE_SCROLL_ROUNDS,
    WAIT_FOR_MANUAL_PAGE_READY,
)
from scraper.session_manager import SessionManager


@dataclass(frozen=True)
class CommentRecord:
    source_url: str
    commenter_name: str
    comment_text: str
    comment_time: str
    profile_link: str
    scraped_at: str


class FacebookCommentScraper:
    def __init__(self) -> None:
        self.playwright: Playwright | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.session_manager = SessionManager()

    def __enter__(self) -> "FacebookCommentScraper":
        self.playwright = sync_playwright().start()
        self.context = self.session_manager.create_context(self.playwright)
        self.context.set_default_timeout(DEFAULT_TIMEOUT_MS)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if KEEP_BROWSER_OPEN_ON_FINISH and self.page and not self.page.is_closed():
            print()
            print("Browser is still open for you to inspect.")
            input("Press Enter here when you want to close Chromium...")

        if self.context:
            self.context.close()
        if self.playwright:
            self.playwright.stop()

    def scrape(self, source_url: str) -> list[dict[str, str]]:
        page = self._require_page()

        self._ensure_logged_in(page)

        logging.info("Opening target URL.")
        page.goto(source_url, wait_until="domcontentloaded")
        page.bring_to_front()
        self._human_pause(3.0)
        self._dismiss_optional_popups(page)
        self._wait_if_target_requires_login(page)

        if WAIT_FOR_MANUAL_PAGE_READY:
            print()
            print("Target page is open in Chromium.")
            print("If Facebook shows a popup, login screen, muted reel, or comments panel, handle it manually.")
            input("When the post/reel and comments are visible, press Enter here to start scraping...")
            self.session_manager.save(self._require_context())

        self._select_all_comments_if_available(page)
        records = self._load_comments(page, source_url)
        deduped = self._dedupe(records)
        logging.info("Extracted %s comments before dedupe, %s after dedupe.", len(records), len(deduped))
        return [asdict(record) for record in deduped]

    def export(self, records: list[dict[str, str]], source_url: str) -> tuple[Path, Path]:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = self._safe_slug(source_url)
        csv_path = EXPORTS_DIR / f"facebook_comments_{slug}_{timestamp}.csv"
        excel_path = EXPORTS_DIR / f"facebook_comments_{slug}_{timestamp}.xlsx"

        df = pd.DataFrame(records, columns=EXPORT_COLUMNS)
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        df.to_excel(excel_path, index=False, engine="openpyxl")

        return csv_path, excel_path

    def _ensure_logged_in(self, page: Page) -> None:
        logging.info("Checking Facebook access.")
        page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
        self._human_pause(2.0)

        if not self._needs_manual_account_action(page):
            logging.info("Facebook session appears active.")
            self.session_manager.save(self._require_context())
            return

        logging.info("Manual Facebook account action appears required.")
        print()
        print("A browser window is open. Log in or complete Facebook's security check manually.")
        print("The bot will not bypass CAPTCHA, robot checks, or account protections.")
        print(f"Waiting up to {MANUAL_LOGIN_TIMEOUT_SECONDS} seconds...")

        deadline = time.monotonic() + MANUAL_LOGIN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self._human_pause(3.0)
            if not self._needs_manual_account_action(page):
                self.session_manager.save(self._require_context())
                logging.info("Manual account action completed and session saved.")
                return

        raise TimeoutError("Manual login/security check was not completed before the timeout.")

    def _wait_if_target_requires_login(self, page: Page) -> None:
        if not self._needs_manual_account_action(page):
            return

        print()
        print("Facebook is asking for login or a security check on the target page.")
        print("Please complete it manually in the browser. The bot will not bypass any protection.")
        print(f"Waiting up to {MANUAL_LOGIN_TIMEOUT_SECONDS} seconds...")

        deadline = time.monotonic() + MANUAL_LOGIN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self._human_pause(3.0)
            if not self._needs_manual_account_action(page):
                self.session_manager.save(self._require_context())
                logging.info("Target page account action completed and session saved.")
                return

        raise TimeoutError("Target page still required login/security check after the timeout.")

    def _looks_like_login_page(self, page: Page) -> bool:
        try:
            url = page.url.lower()
            if "login" in url or "checkpoint" in url:
                return True

            password_fields = page.locator("input[type='password']")
            login_buttons = page.get_by_role("button", name=re.compile("log in|login", re.I))
            return password_fields.count() > 0 and login_buttons.count() > 0
        except Exception:
            return False

    def _needs_manual_account_action(self, page: Page) -> bool:
        try:
            body_text = page.locator("body").inner_text(timeout=2_000).lower()
        except Exception:
            body_text = ""

        security_phrases = [
            "check if you are a robot",
            "checking if you are a robot",
            "not a robot",
            "security check",
            "captcha",
            "checkpoint",
            "confirm your identity",
            "temporarily blocked",
        ]

        return self._looks_like_login_page(page) or any(phrase in body_text for phrase in security_phrases)

    def _dismiss_optional_popups(self, page: Page) -> None:
        labels = [
            "Not now",
            "Close",
            "Dismiss",
            "Allow all cookies",
            "Only allow essential cookies",
        ]
        for label in labels:
            try:
                locator = page.get_by_role("button", name=re.compile(f"^{re.escape(label)}$", re.I))
                if locator.count() > 0 and locator.first.is_visible():
                    locator.first.click()
                    self._human_pause(CLICK_PAUSE_SECONDS)
            except Exception:
                continue

    def _select_all_comments_if_available(self, page: Page) -> None:
        option_patterns = [
            r"Most relevant",
            r"All comments",
            r"Newest",
        ]

        for pattern in option_patterns:
            try:
                control = page.get_by_text(re.compile(pattern, re.I)).first
                if control.count() > 0 and control.is_visible():
                    control.click()
                    self._human_pause(CLICK_PAUSE_SECONDS)
                    break
            except Exception:
                continue

        try:
            all_comments = page.get_by_text(re.compile(r"All comments", re.I)).first
            if all_comments.count() > 0 and all_comments.is_visible():
                all_comments.click()
                self._human_pause(CLICK_PAUSE_SECONDS)
        except Exception:
            pass

    def _load_comments(self, page: Page, source_url: str) -> list[CommentRecord]:
        logging.info("Slowly loading comments.")
        previous_unique_count = 0
        stable_rounds = 0
        accumulated: list[CommentRecord] = []

        for round_number in range(1, MAX_SCROLL_ROUNDS + 1):
            clicked = self._click_comment_expanders(page)
            accumulated.extend(self._extract_comments(page, source_url, log=False))

            scroll_state = self._scroll_comment_area(page)
            self._human_pause(SCROLL_PAUSE_SECONDS)
            accumulated.extend(self._extract_comments(page, source_url, log=False))

            unique_so_far = len(self._dedupe(accumulated))
            logging.info(
                "Scroll round %s/%s complete. Unique comments so far: %s. Scroll target: %s.",
                round_number,
                MAX_SCROLL_ROUNDS,
                unique_so_far,
                scroll_state,
            )

            if unique_so_far == previous_unique_count and not clicked:
                stable_rounds += 1
            else:
                stable_rounds = 0

            if stable_rounds >= STABLE_SCROLL_ROUNDS:
                logging.info("No additional content appeared after several slow scrolls.")
                break

            previous_unique_count = unique_so_far

        accumulated.extend(self._extract_comments(page, source_url, log=False))
        return accumulated

    def _scroll_comment_area(self, page: Page) -> str:
        target = page.evaluate(
            """
            (scrollPixels) => {
                const visible = (el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.display !== 'none' &&
                        style.visibility !== 'hidden' &&
                        rect.width > 120 &&
                        rect.height > 120;
                };

                const candidates = Array.from(document.querySelectorAll('div, [role="dialog"], [role="main"]'))
                    .filter((el) => visible(el) && el.scrollHeight > el.clientHeight + 200)
                    .map((el) => {
                        const rect = el.getBoundingClientRect();
                        const text = (el.innerText || '').toLowerCase();
                        let score = el.scrollHeight - el.clientHeight;

                        if (text.includes('reply')) score += 20000;
                        if (text.includes('like')) score += 12000;
                        if (text.includes('comment')) score += 12000;
                        if (el.getAttribute('role') === 'dialog') score += 10000;
                        if (rect.left > window.innerWidth * 0.35) score += 3000;
                        if (rect.height > window.innerHeight * 0.45) score += 3000;

                        return {
                            index: 0,
                            score,
                            top: rect.top,
                            left: rect.left,
                            width: rect.width,
                            height: rect.height,
                            scrollTop: el.scrollTop,
                            scrollHeight: el.scrollHeight,
                            clientHeight: el.clientHeight,
                        };
                    })
                    .sort((a, b) => b.score - a.score);

                const target = candidates[0];
                if (target) {
                    return {
                        found: true,
                        x: Math.max(20, Math.min(window.innerWidth - 20, target.left + target.width / 2)),
                        y: Math.max(20, Math.min(window.innerHeight - 20, target.top + target.height / 2)),
                        state: `${Math.round(target.scrollTop)}/${Math.round(target.scrollHeight)} score=${Math.round(target.score)}`,
                    };
                }

                return {
                    found: false,
                    x: Math.round(window.innerWidth / 2),
                    y: Math.round(window.innerHeight / 2),
                    state: `${Math.round(window.scrollY)}/${Math.round(document.body.scrollHeight)}`,
                };
            }
            """,
            SCROLL_PIXELS,
        )

        page.mouse.move(target["x"], target["y"])
        page.mouse.wheel(0, SCROLL_PIXELS)
        return target["state"]

    def _click_comment_expanders(self, page: Page) -> bool:
        patterns = [
            r"View all comments",
            r"View more comments",
            r"View previous comments",
            r"View \d+ more comments?",
            r"View \d+ previous comments?",
            r"View \d+ repl(?:y|ies)",
            r"View more repl(?:y|ies)",
            r"View previous repl(?:y|ies)",
            r"Show more repl(?:y|ies)",
            r"See more comments?",
            r"See more",
            r"More comments",
            r"Load more",
        ]

        clicked_any = False
        for _ in range(MAX_BUTTON_CLICK_ROUNDS):
            clicked_this_round = False
            for pattern in patterns:
                try:
                    locator = page.get_by_text(re.compile(pattern, re.I))
                    count = min(locator.count(), 8)
                    for index in range(count):
                        item = locator.nth(index)
                        if item.is_visible():
                            item.click()
                            clicked_any = True
                            clicked_this_round = True
                            self._human_pause(CLICK_PAUSE_SECONDS)
                except Exception:
                    continue
            if not clicked_this_round:
                break

        return clicked_any

    def _extract_comments(self, page: Page, source_url: str, log: bool = True) -> list[CommentRecord]:
        if log:
            logging.info("Extracting visible comments from loaded page.")
        scraped_at = datetime.now(timezone.utc).isoformat()

        raw_comments = page.evaluate(
            """
            () => {
                const timePattern = /^(just now|yesterday|\\d+\\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days|w|week|weeks|mo|month|months|y|yr|yrs|year|years))\\.?$/i;
                const datePattern = /(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\\d{1,2}[/-]\\d{1,2}|\\d{4}|at \\d{1,2}:\\d{2})/i;

                const clean = (value) => (value || '').replace(/\\s+/g, ' ').trim();

                const isTimeText = (value) => {
                    const text = clean(value);
                    if (!text || text.length > 120) return false;
                    return timePattern.test(text) || datePattern.test(text);
                };

                const findCommentTime = (block) => {
                    const exactCandidates = [];
                    const relativeCandidates = [];
                    const nodes = Array.from(block.querySelectorAll('a, span, abbr, time, [aria-label], [title]'));

                    for (const node of nodes) {
                        const text = clean(node.innerText || node.textContent);
                        const aria = clean(node.getAttribute('aria-label'));
                        const title = clean(node.getAttribute('title'));
                        const href = node.getAttribute('href') || '';

                        for (const value of [aria, title, text]) {
                            if (!isTimeText(value)) continue;
                            if (datePattern.test(value)) {
                                exactCandidates.push(value);
                            } else {
                                relativeCandidates.push(value);
                            }
                        }

                        if (/comment_id|reply_comment_id|comment_tracking|ufi\\/reaction/.test(href) && text) {
                            relativeCandidates.push(text);
                        }
                    }

                    return exactCandidates.find(isTimeText) || relativeCandidates.find(isTimeText) || '';
                };

                const findCommentBlock = (anchor) => {
                    const article = anchor.closest('[role="article"], [aria-label*="Comment"]');
                    if (article) return article;

                    let node = anchor.parentElement;
                    let best = null;

                    for (let depth = 0; node && depth < 10; depth += 1) {
                        const text = clean(node.innerText);
                        const lower = text.toLowerCase();
                        const hasActions = lower.includes('like') && lower.includes('reply');
                        const hasName = text.includes(clean(anchor.innerText));
                        const usefulSize = text.length > clean(anchor.innerText).length + 3 && text.length < 3000;

                        if (hasName && usefulSize) best = node;
                        if (hasName && usefulSize && hasActions) return node;

                        node = node.parentElement;
                    }

                    return best;
                };

                const anchors = Array.from(document.querySelectorAll('a[href]'));
                const profileAnchors = anchors.filter((a) => {
                    const href = a.href || '';
                    const text = clean(a.innerText);
                    if (!text || text.length > 120) return false;
                    return href.includes('facebook.com') &&
                        !href.includes('/posts/') &&
                        !href.includes('/reel/') &&
                        !href.includes('/watch/') &&
                        !href.includes('/groups/') &&
                        !href.includes('/photo') &&
                        !href.includes('/login') &&
                        !href.includes('/privacy');
                });

                const seenBlocks = new Set();
                const results = [];

                for (const anchor of profileAnchors) {
                    const block = findCommentBlock(anchor);
                    if (!block || seenBlocks.has(block)) continue;
                    seenBlocks.add(block);

                    const lines = (block.innerText || '')
                        .split('\\n')
                        .map((line) => line.trim())
                        .filter(Boolean);

                    if (lines.length < 2) continue;

                    const name = (anchor.innerText || '').trim();
                    const profile = anchor.href || '';
                    const lowerName = name.toLowerCase();
                    const filtered = lines.filter((line) => {
                        const lower = line.toLowerCase();
                        if (lower === lowerName) return false;
                        if (/^(like|reply|share|edited|author|top fan)$/i.test(line)) return false;
                        if (isTimeText(line)) return false;
                        return true;
                    });

                    const timeLine = findCommentTime(block) || lines.find(isTimeText) || '';

                    const text = filtered
                        .filter((line) => line !== timeLine)
                        .join(' ')
                        .replace(/\\s+/g, ' ')
                        .trim();

                    if (!name || !text) continue;

                    results.push({
                        commenter_name: name,
                        comment_text: text,
                        comment_time: timeLine,
                        profile_link: profile,
                    });
                }

                return results;
            }
            """
        )

        records = []
        for item in raw_comments:
            comment_time = self._clean_text(item.get("comment_time", ""))
            records.append(
                CommentRecord(
                    source_url=source_url,
                    commenter_name=self._clean_text(item.get("commenter_name", "")),
                    comment_text=self._clean_text(item.get("comment_text", "")),
                    comment_time=self._normalize_comment_time(comment_time, scraped_at),
                    profile_link=item.get("profile_link", ""),
                    scraped_at=scraped_at,
                )
            )

        return records

    def _dedupe(self, records: Iterable[CommentRecord]) -> list[CommentRecord]:
        seen: set[tuple[str, str, str]] = set()
        unique_records = []

        for record in records:
            key = (
                record.profile_link.strip().lower(),
                record.commenter_name.strip().lower(),
                record.comment_text.strip().lower(),
            )
            if key in seen:
                continue
            seen.add(key)
            unique_records.append(record)

        return unique_records

    def _require_page(self) -> Page:
        if not self.page:
            raise RuntimeError("Browser page has not been initialized.")
        return self.page

    def _require_context(self) -> BrowserContext:
        if not self.context:
            raise RuntimeError("Browser context has not been initialized.")
        return self.context

    def _human_pause(self, seconds: float) -> None:
        time.sleep(seconds)

    def _safe_slug(self, source_url: str) -> str:
        quoted = quote_plus(source_url)
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", quoted).strip("_").lower()
        return slug[:60] or "facebook"

    def _clean_text(self, value: str) -> str:
        return re.sub(r"\s+", " ", value or "").strip()

    def _normalize_comment_time(self, value: str, scraped_at: str) -> str:
        text = self._clean_text(value)
        if not text:
            return ""

        match = re.fullmatch(
            r"(?i)(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days|w|week|weeks|mo|month|months|y|yr|yrs|year|years)\.?",
            text,
        )
        if not match:
            return text

        amount = int(match.group(1))
        unit = match.group(2).lower()
        local_zone = ZoneInfo("Asia/Kolkata")
        scraped_dt = datetime.fromisoformat(scraped_at).astimezone(local_zone)

        if unit.startswith(("s", "sec")):
            delta = timedelta(seconds=amount)
        elif unit.startswith("mo"):
            delta = timedelta(days=30 * amount)
        elif unit.startswith(("m", "min")):
            delta = timedelta(minutes=amount)
        elif unit.startswith(("h", "hr")):
            delta = timedelta(hours=amount)
        elif unit.startswith("d"):
            delta = timedelta(days=amount)
        elif unit.startswith("w"):
            delta = timedelta(weeks=amount)
        else:
            delta = timedelta(days=365 * amount)

        approx_time = scraped_dt - delta
        return f"{approx_time.strftime('%Y-%m-%d %H:%M:%S %Z')} (calculated from {text})"
