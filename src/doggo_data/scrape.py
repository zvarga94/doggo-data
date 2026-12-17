"""Scrape adopted dogs from the Tappancs archive into the raw_dogs table of
data/dogs.db, and their photos into data/images/<uid>/.

The site sits behind a Cloudflare "Just a moment..." JavaScript check, so plain
HTTP requests get a 403: pages are rendered in a real browser (Playwright),
visible by default, and read with innerText, so
the panel texts keep the "label\\nvalue" line layout that clean.py parses.
Already scraped dogs are skipped, so re-running only fetches new ones.
"""

import argparse
import hashlib
import logging
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import (
    APIRequestContext,
    Page,
    sync_playwright,
)
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from doggo_data import DB_PATH, db

logger = logging.getLogger(__name__)

ARCHIVE_URL = (
    "https://www.tappancs.hu/gazdit-keresunk/archivum/orokbefogadott-tappancsos-kutyak"
)
DOG_LIST = "#block-views-block-tappancs-dogs-block-5"
PANELS = {
    "data": "#bootstrap-panel > div:nth-of-type(2)",
    "description": "#bootstrap-panel--2 > div:nth-of-type(2)",
    "trait": "#bootstrap-panel--3 > div:nth-of-type(2)",
    "behavior": "#bootstrap-panel--4 > div:nth-of-type(2)",
    "status_table": "#block-views-block-workflow-block-1 > div > div > div > div",
}
GALLERY_IMAGES = '[id^="slick-media-"][id*="slide-full-width-colorbox-1"] > div img'
WAIT_MS = 30_000  # generous: the first load includes the Cloudflare check
DELAY_SECONDS = 2  # pause between dog pages, to be polite to the shelter's site


def dog_uid(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:8]


def last_page_index(page: Page) -> int:
    """Highest ?page=N linked from the archive's pager (0 if there is no pager)."""
    hrefs = page.locator(f'{DOG_LIST} a[href*="page="]').evaluate_all(
        "links => links.map(a => a.href)"
    )
    numbers = [int(parse_qs(urlparse(h).query)["page"][0]) for h in hrefs]
    return max(numbers, default=0)


def dog_links(page: Page) -> list[str]:
    hrefs = page.locator(f"{DOG_LIST} a[href]").evaluate_all(
        "links => links.map(a => a.href)"
    )
    links = (h.split("?")[0] for h in hrefs if h.startswith(ARCHIVE_URL + "/"))
    return list(dict.fromkeys(links))  # dedupe, keep page order


def text_or_none(page: Page, selector: str) -> str | None:
    element = page.locator(selector).first
    if element.count() == 0:
        logger.warning("Missing %s on %s", selector, page.url)
        return None
    return element.inner_text()


def download_images(
    urls: list[str], folder: Path, request: APIRequestContext
) -> list[str]:
    """Save images via the browser's own session, so Cloudflare cookies apply."""
    folder.mkdir(parents=True, exist_ok=True)
    downloaded = []
    for url in urls:
        target = folder / Path(urlparse(url).path).name
        if not target.exists():
            response = request.get(url)
            if not response.ok:
                logger.warning("Image download failed (%s): %s", response.status, url)
                continue
            target.write_bytes(response.body())
        downloaded.append(url)
    return downloaded


def scrape_dog(page: Page, url: str, image_dir: Path) -> dict:
    logger.info("Scraping %s", url)
    page.goto(url)
    page.locator("#bootstrap-panel").wait_for(timeout=WAIT_MS)

    dog = {key: text_or_none(page, selector) for key, selector in PANELS.items()}
    image_urls = page.locator(GALLERY_IMAGES).evaluate_all(
        "images => images.map(img => img.src)"
    )
    uid = dog_uid(url)
    dog["image_urls"] = download_images(
        list(dict.fromkeys(filter(None, image_urls))), image_dir / uid, page.request
    )
    dog["uid"] = uid
    dog["page_url"] = url
    dog["scraped_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return dog


def scrape(db_path: Path, headless: bool = False, max_pages: int | None = None) -> None:
    image_dir = db_path.parent / "images"
    with closing(db.connect(db_path)) as conn, sync_playwright() as playwright:
        seen = db.scraped_urls(conn)
        logger.info("%d dogs already in %s", len(seen), db_path)
        new_count = 0
        browser = playwright.chromium.launch(headless=headless)
        page = browser.new_page()

        page.goto(f"{ARCHIVE_URL}?page=0")
        try:
            page.locator(DOG_LIST).wait_for(timeout=WAIT_MS)
        except PlaywrightTimeout:
            raise SystemExit(
                f"The archive did not load (page title: {page.title()!r}). If that is "
                "Cloudflare's 'Just a moment...', its bot check did not pass: run "
                "without --headless, from a home connection rather than a server."
            ) from None
        last_page = last_page_index(page)
        if max_pages is not None:
            last_page = min(last_page, max_pages - 1)

        for index in range(last_page + 1):
            page.goto(f"{ARCHIVE_URL}?page={index}")
            page.locator(DOG_LIST).wait_for(timeout=WAIT_MS)
            new_links = [link for link in dog_links(page) if link not in seen]
            logger.info(
                "Archive page %d/%d: %d new dogs", index, last_page, len(new_links)
            )

            for link in new_links:
                try:
                    # Saved and committed per dog, so an interrupted run keeps them.
                    db.save_raw_dog(conn, scrape_dog(page, link, image_dir))
                    seen.add(link)
                    new_count += 1
                except Exception:  # one broken page must not stop the whole run
                    logger.exception("Failed to scrape %s", link)
                time.sleep(DELAY_SECONDS)

        browser.close()
    logger.info("Added %d new dogs to %s", new_count, db_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH, help="SQLite file")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="hide the browser (Cloudflare may block headless browsers)",
    )
    parser.add_argument("--max-pages", type=int, help="only scrape this many pages")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    scrape(args.db, headless=args.headless, max_pages=args.max_pages)


if __name__ == "__main__":
    main()
