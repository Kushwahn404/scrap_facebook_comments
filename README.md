# Facebook Comment Bot

Python browser bot for exporting visible comments from public Facebook posts and public reels.

## Safety Rules

- Scrape only public Facebook posts/reels that you can access manually in your browser.
- Do not bypass login, CAPTCHA, rate limits, private content, or anti-bot protection.
- If login is required, the bot opens Chromium and waits for manual login only.
- After manual login, the bot saves `session.json` and a persistent `browser_profile/` for future runs.
- The bot uses slow scrolling/clicking delays to avoid aggressive automation.
- The bot tries installed Google Chrome first, then Microsoft Edge, then Playwright Chromium. Chrome/Edge usually play Facebook reels more reliably than bundled Chromium.
- CAPTCHA, robot checks, and Facebook security prompts must be completed manually.

## Output Fields

- `source_url`
- `commenter_name`
- `comment_text`
- `comment_time`
- `profile_link`
- `scraped_at`

## Setup

Run these commands from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install --upgrade pip
pip install -r requirements.txt
playwright install
python main.py
```

`python --version` should print Python 3.12.x. If `py -3.12` is not found, install Python 3.12 from python.org, then close and reopen PowerShell.

## Run A Specific Reel

From VS Code Terminal:

```powershell
cd C:\Users\admin\Documents\scrap_facebook_comments\facebook_comment_bot
.\.venv\Scripts\Activate.ps1
python main.py "https://www.facebook.com/reel/REEL_ID"
```

You can also run `python main.py` and paste the reel URL when asked.

Before pressing Enter to start scraping:

- Make sure the reel URL is open in the browser.
- Open the comments panel manually.
- Choose `All comments` if Facebook shows that option.
- Scroll once manually inside the comments panel if Facebook has not loaded comments yet.

## How It Works

1. Paste a Facebook public post or reel URL.
2. Chromium opens through Playwright.
3. If `session.json` exists, it is reused.
4. If login is required, log in manually in the opened browser window.
5. The bot saves the browser session after login.
6. The bot opens the target URL.
7. It waits for you to confirm the post/reel and comments are visible.
8. It slowly scrolls and clicks visible comment expansion controls such as `View more comments`, `See more`, and comment sorting controls when available.
9. It extracts visible commenter names, comment text, comment time, and profile links.
10. It removes duplicate comments.
11. It writes CSV and Excel files into `exports/`.
12. It keeps Chromium open until you press Enter in PowerShell.

## Notes

Facebook changes its page markup often, so extraction quality can vary by post, reel, locale, and account state. This bot only reads content that is loaded and visible in the browser session. It does not bypass restrictions or access private content.

To reset login state, close the browser and delete `session.json` plus the `browser_profile/` folder.

If Chromium opens and closes quickly, check the PowerShell error output. By default, `KEEP_BROWSER_OPEN_ON_FINISH = True` keeps the browser open until you press Enter.
