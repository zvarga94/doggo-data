"""Scrape the Tappancs shelter's dog pages into the raw_dogs table of
data/dogs.db, and their photos into data/images/<nid>/.

Four sections are scraped: adopted dogs (the archive), dogs still looking for an
owner, dogs that died at the shelter, and the shelter's permanent residents.
The last three matter for time-to-adoption analyses: leaving them out would
drop exactly the dogs that waited longest.

The site sits behind a Cloudflare "Just a moment..." JavaScript check, so plain
HTTP requests get a 403: pages are rendered in a real browser (Playwright),
visible by default and without the flags that announce automation.

Dogs are keyed by their Drupal node id, which stays the same when a dog moves
from one section to another (its URL does not). Dogs in a final section (adopted,
died) that are already in the database are skipped; dogs in the other sections
are scraped again on every run, because their status can still change.
"""

import argparse
import logging
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.sync_api import APIRequestContext, Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from doggo_data import DB_PATH, db

logger = logging.getLogger(__name__)

BASE_URL = "https://www.tappancs.hu/gazdit-keresunk"
ARCHIVE_URL = f"{BASE_URL}/archivum/orokbefogadott-tappancsos-kutyak"
# section name -> list URL. Dog pages live under "<list URL>/<slug>".
SECTIONS = {
    "adopted": ARCHIVE_URL,
    "adoptable": f"{BASE_URL}/orokbefogadhato-kutyak",
    "deceased": f"{BASE_URL}/archivum/in-memoriam-tappancsos-kutyak",
    "resident": f"{BASE_URL}/a-tappancs-tanya-orokos-lakoi",
}
FINAL_SECTIONS = {"adopted", "deceased"}  # a scraped dog here won't change any more

DOG_LIST = '[id^="block-views-block-tappancs-dogs"]'
DOG_ARTICLE = "#block-tappancs-content article"
WAIT_MS = 60_000  # generous: a load may include the Cloudflare check
DELAY_SECONDS = 2  # pause between page loads, to be polite to the shelter's site

# Reads one dog page into plain data. Labelled fields become {label: value};
# date fields use the ISO "datetime" attribute rather than the Hungarian text.
EXTRACT_DOG_JS = """
() => {
  const article = document.querySelector('#block-tappancs-content article');
  const text = el => (el ? el.innerText.trim() : null);
  const settings = document.querySelector(
    'script[data-drupal-selector="drupal-settings-json"]');
  const path = settings ? JSON.parse(settings.textContent).path.currentPath : '';

  const fields = {};
  for (const field of article.querySelectorAll('.field--label-inline')) {
    const label = text(field.querySelector('.field__label'));
    if (!label) continue;
    const values = [...field.querySelectorAll('.field__item')].map(item => {
      const time = item.querySelector('time[datetime]');
      return time ? time.getAttribute('datetime') : item.innerText.trim();
    });
    fields[label] = values.filter(Boolean).join('; ');
  }

  let description = null;
  for (const fieldset of article.querySelectorAll('fieldset')) {
    if (text(fieldset.querySelector('legend')) !== 'Leírás') continue;
    const body = fieldset.querySelector('.fieldset-wrapper').cloneNode(true);
    body.querySelectorAll('.owner-candidate').forEach(el => el.remove());
    description = body.innerText.trim() || null;
  }

  const history = [...document.querySelectorAll('.view-workflow tbody tr')].map(
    row => ({
      time: row.querySelector('time[datetime]')?.getAttribute('datetime') ?? null,
      status: text(row.querySelector('.views-field-to-sid')),
      comment: text(row.querySelector('.views-field-comment')) || null,
    }));

  const images = [...article.querySelectorAll(
    '.field--name-field-pet-image .slick__slide:not(.slick-cloned) img')]
    .map(img => img.getAttribute('src') || img.getAttribute('data-src'))
    .filter(Boolean)
    .map(src => new URL(src, document.baseURI).href);

  const workflow = document.querySelector('.view-workflow');
  return {
    nid: Number((path.match(/^node\\/(\\d+)$/) || [])[1]) || null,
    name: text(article.querySelector('.field--name-title'))
      ?? text(document.querySelector('h1')),
    fields,
    description,
    owner_candidate: article.querySelector('.owner-candidate') !== null,
    status_history: history,
    image_urls: [...new Set(images)],
    html: article.outerHTML + (workflow ? workflow.outerHTML : ''),
  };
}
"""


def last_page_index(page: Page, list_url: str) -> int:
    """Highest ?page=N linked for this list (0 if there is no pager)."""
    hrefs = page.locator("a[href]").evaluate_all("links => links.map(a => a.href)")
    numbers = [
        int(parse_qs(urlparse(href).query)["page"][0])
        for href in hrefs
        if href.split("?")[0] == list_url and "page" in parse_qs(urlparse(href).query)
    ]
    return max(numbers, default=0)


def dog_links(page: Page, list_url: str) -> list[str]:
    """Dog pages linked from the list block, in page order."""
    hrefs = page.locator(f"{DOG_LIST} a[href]").evaluate_all(
        "links => links.map(a => a.href)"
    )
    links = (urljoin(list_url, h).split("?")[0].split("#")[0] for h in hrefs)
    return list(dict.fromkeys(h for h in links if h.startswith(list_url + "/")))


def load(page: Page, url: str, selector: str) -> None:
    """Open url and wait for selector; explain a Cloudflare block clearly."""
    page.goto(url)
    try:
        # "attached", not visible: some lists are hidden while the page settles.
        page.locator(selector).first.wait_for(state="attached", timeout=WAIT_MS)
    except PlaywrightTimeout:
        title = page.title()
        if "Just a moment" in title:
            raise SystemExit(
                f"Cloudflare's bot check did not pass on {url}. Run without "
                "--headless, and wait a while if it keeps failing: repeated "
                "blocked attempts make Cloudflare stricter."
            ) from None
        raise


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


def scrape_dog(page: Page, url: str, section: str, image_dir: Path | None) -> dict:
    logger.info("Scraping %s", url)
    load(page, url, DOG_ARTICLE)
    # After a Cloudflare check the article can show up before the rest of the
    # page is parsed, including the settings script that holds the node id.
    page.wait_for_load_state("domcontentloaded", timeout=WAIT_MS)
    dog = page.evaluate(EXTRACT_DOG_JS)
    if dog["nid"] is None:
        raise ValueError(f"No node id on {url}")
    if image_dir is not None:
        dog["image_urls"] = download_images(
            dog["image_urls"], image_dir / str(dog["nid"]), page.request
        )
    dog["page_url"] = url
    dog["section"] = section
    dog["scraped_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return dog


def scrape(
    db_path: Path,
    headless: bool = False,
    max_pages: int | None = None,
    sections: list[str] | None = None,
    images: bool = True,
) -> None:
    image_dir = db_path.parent / "images" if images else None
    with closing(db.connect(db_path)) as conn, sync_playwright() as playwright:
        done = db.final_urls(conn, FINAL_SECTIONS)
        logger.info("%d dogs in final sections already in %s", len(done), db_path)
        saved = 0
        # Don't advertise automation: drop the --enable-automation flag and the
        # navigator.webdriver hint that Cloudflare's check looks for.
        browser = playwright.chromium.launch(
            headless=headless,
            ignore_default_args=["--enable-automation"],
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = browser.new_page()

        for section in sections or SECTIONS:
            list_url = SECTIONS[section]
            load(page, f"{list_url}?page=0", DOG_LIST)
            last_page = last_page_index(page, list_url)
            if max_pages is not None:
                last_page = min(last_page, max_pages - 1)

            for index in range(last_page + 1):
                if index:
                    time.sleep(DELAY_SECONDS)
                    load(page, f"{list_url}?page={index}", DOG_LIST)
                links = [link for link in dog_links(page, list_url) if link not in done]
                logger.info(
                    "%s page %d/%d: %d dogs to scrape",
                    section, index, last_page, len(links),
                )  # fmt: skip
                for link in links:
                    time.sleep(DELAY_SECONDS)
                    try:
                        # Saved and committed per dog, so an interrupted run keeps them.
                        dog = scrape_dog(page, link, section, image_dir)
                        db.save_raw_dog(conn, dog)
                        saved += 1
                    except SystemExit:
                        raise
                    except Exception:  # one broken page must not stop the whole run
                        logger.exception("Failed to scrape %s", link)

        browser.close()
    logger.info("Saved %d dogs to %s", saved, db_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH, help="SQLite file")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="hide the browser (Cloudflare may block headless browsers)",
    )
    parser.add_argument(
        "--max-pages", type=int, help="only scrape this many list pages per section"
    )
    parser.add_argument(
        "--sections",
        nargs="+",
        choices=SECTIONS,
        help="only scrape these sections (default: all)",
    )
    parser.add_argument(
        "--no-images", action="store_true", help="don't download the photos"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    scrape(
        args.db,
        headless=args.headless,
        max_pages=args.max_pages,
        sections=args.sections,
        images=not args.no_images,
    )


if __name__ == "__main__":
    main()
