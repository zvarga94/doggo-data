"""Scrape adopted dogs from the Tappancs archive into data/dogs_data_raw.json.

Pages are rendered in a headless browser (Playwright) and read with innerText, so
the panel texts keep the "label\\nvalue" line layout that clean.py parses.
Already scraped dogs are skipped, so re-running only fetches new ones.
"""

import argparse
import hashlib
import json
import logging
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from playwright.sync_api import Page, sync_playwright

from doggo_data import DATA_DIR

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
    "table": "#block-views-block-workflow-block-1 > div > div > div > div",
}
GALLERY_IMAGES = '[id^="slick-media-"][id*="slide-full-width-colorbox-1"] > div img'
WAIT_MS = 10_000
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


def download_images(urls: list[str], folder: Path, client: httpx.Client) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    downloaded = []
    for url in urls:
        target = folder / Path(urlparse(url).path).name
        if not target.exists():
            try:
                response = client.get(url)
                response.raise_for_status()
            except httpx.HTTPError as error:
                logger.warning("Image download failed for %s: %s", url, error)
                continue
            target.write_bytes(response.content)
        downloaded.append(url)
    return downloaded


def scrape_dog(page: Page, url: str, client: httpx.Client, image_dir: Path) -> dict:
    logger.info("Scraping %s", url)
    page.goto(url)
    page.locator("#bootstrap-panel").wait_for(timeout=WAIT_MS)

    dog = {key: text_or_none(page, selector) for key, selector in PANELS.items()}
    image_urls = page.locator(GALLERY_IMAGES).evaluate_all(
        "images => images.map(img => img.src)"
    )
    uid = dog_uid(url)
    dog["downloaded_urls"] = download_images(
        list(dict.fromkeys(filter(None, image_urls))), image_dir / uid, client
    )
    dog["uid"] = uid
    dog["page_url"] = url
    return dog


def scrape(data_dir: Path, headed: bool = False, max_pages: int | None = None) -> None:
    raw_path = data_dir / "dogs_data_raw.json"
    dogs = json.loads(raw_path.read_text("utf-8")) if raw_path.exists() else []
    seen = {dog["page_url"] for dog in dogs}
    logger.info("Loaded %d already scraped dogs", len(dogs))

    with (
        sync_playwright() as playwright,
        httpx.Client(timeout=10, follow_redirects=True) as client,
    ):
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()

        page.goto(f"{ARCHIVE_URL}?page=0")
        page.locator(DOG_LIST).wait_for(timeout=WAIT_MS)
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
                    dogs.append(scrape_dog(page, link, client, data_dir / "images"))
                    seen.add(link)
                except Exception:  # one broken page must not stop the whole run
                    logger.exception("Failed to scrape %s", link)
                time.sleep(DELAY_SECONDS)

            # Save after every archive page, so an interrupted run keeps its progress.
            raw_path.write_text(
                json.dumps(dogs, ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
            )

        browser.close()
    logger.info("Saved %d dogs to %s", len(dogs), raw_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--headed", action="store_true", help="show the browser")
    parser.add_argument("--max-pages", type=int, help="only scrape this many pages")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    scrape(args.data_dir, headed=args.headed, max_pages=args.max_pages)


if __name__ == "__main__":
    main()
