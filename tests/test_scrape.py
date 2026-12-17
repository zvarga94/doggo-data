"""Offline checks of the scraper's selectors against a minimal copy of the page
structure. They don't prove the live site still looks like this."""

import pytest
from playwright.sync_api import Error, sync_playwright

from doggo_data.clean import clean_dog
from doggo_data.scrape import (
    ARCHIVE_URL,
    GALLERY_IMAGES,
    PANELS,
    dog_links,
    last_page_index,
    text_or_none,
)

ARCHIVE_HTML = f"""
<div id="block-views-block-tappancs-dogs-block-5">
  <a href="{ARCHIVE_URL}/niki-0">Niki</a>
  <a href="{ARCHIVE_URL}/niki-0">Niki (photo link)</a>
  <a href="{ARCHIVE_URL}/ropi/maya">Maya</a>
  <a href="/kapcsolat">Contact</a>
  <nav><ul>
    <li><a href="{ARCHIVE_URL}?page=1">2</a></li>
    <li><a href="{ARCHIVE_URL}?page=24">Last</a></li>
  </ul></nav>
</div>
"""

DOG_HTML = """
<div id="bootstrap-panel"><div>Adatok</div><div>
  <div>Státusz</div><div>Gazdira talált</div>
  <div>Kutya fajtája</div><div><a>tacskó</a><br><a>keverék</a></div>
  <div>Ivar</div><div>kan</div>
</div></div>
<div id="bootstrap-panel--2"><div>Leírás</div><div><p>Nice dog</p></div></div>
<div id="bootstrap-panel--3"><div>Külső</div><div>
  <div>Szín</div><div>zsemleszín</div>
</div></div>
<div id="block-views-block-workflow-block-1"><div><div><div><div>
  <table><tr><th>Dátum</th><th>Állapot</th><th>Megjegyzés</th></tr>
  <tr><td>2024-09-19</td><td>Gazdit keres</td><td></td></tr></table>
</div></div></div></div></div>
<div id="slick-media-1-slide-full-width-colorbox-1">
  <div><img src="https://example.org/a.jpg"></div>
  <div><img src="https://example.org/b.jpg"></div>
  <div class="slick-cloned"><img src="https://example.org/a.jpg"></div>
</div>
"""


@pytest.fixture(scope="module")
def page():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"No Chromium for Playwright: {error}")
        page = browser.new_page()
        page.route("http*://**", lambda route: route.abort())  # stay offline
        yield page
        browser.close()


def test_archive_page(page):
    page.set_content(ARCHIVE_HTML)
    assert last_page_index(page) == 24
    assert dog_links(page) == [f"{ARCHIVE_URL}/niki-0", f"{ARCHIVE_URL}/ropi/maya"]


def test_dog_page_text_feeds_the_cleaner(page):
    page.set_content(DOG_HTML)
    raw = {key: text_or_none(page, selector) for key, selector in PANELS.items()}
    assert raw["behavior"] is None
    images = page.locator(GALLERY_IMAGES).evaluate_all("els => els.map(e => e.src)")
    assert list(dict.fromkeys(images)) == [
        "https://example.org/a.jpg",
        "https://example.org/b.jpg",
    ]

    dog = clean_dog(raw | {"uid": "x", "page_url": "u", "downloaded_urls": []})
    assert dog["breed"] == "dachshund mix"
    assert dog["gender"] == "male"
    assert dog["color"] == "fawn"
    assert dog["listed_date"] == "2024-09-19"
