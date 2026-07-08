from __future__ import annotations

import logging
import sys

from scraper.facebook_scraper import FacebookCommentScraper


def configure_logging() -> None:
    log_format = "%(asctime)s | %(levelname)-8s | %(message)s"
    logging.basicConfig(level=logging.INFO, format=log_format)


def validate_facebook_url(url: str) -> str:
    url = url.strip()

    if not url:
        raise ValueError("A Facebook URL is required.")

    if "facebook.com" not in url and "fb.watch" not in url:
        raise ValueError("Please provide a Facebook post/reel URL.")

    return url


def get_source_url() -> str:
    if len(sys.argv) > 1:
        return validate_facebook_url(sys.argv[1])

    print("Paste a public Facebook post or reel URL.")
    print("Only use content you can open manually in your browser.")
    return validate_facebook_url(input("Facebook URL: "))


def main() -> int:
    configure_logging()

    if sys.version_info[:2] != (3, 12):
        logging.error(
            "This project is intended for Python 3.12. Current interpreter: %s",
            sys.version.split()[0],
        )
        logging.error("Install Python 3.12, recreate .venv, then run python main.py again.")
        return 1

    try:
        source_url = get_source_url()
        with FacebookCommentScraper() as scraper:
            records = scraper.scrape(source_url)
            csv_path, excel_path = scraper.export(records, source_url)

        logging.info("Finished. Exported %s unique comments.", len(records))
        logging.info("CSV: %s", csv_path)
        logging.info("Excel: %s", excel_path)
        return 0
    except KeyboardInterrupt:
        logging.warning("Stopped by user.")
        return 130
    except Exception as exc:
        logging.exception("Unable to complete scrape: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
