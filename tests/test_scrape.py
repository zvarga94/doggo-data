"""Offline checks of the scraper's page reading against a minimal copy of the
site's structure (as of December 2026). They don't prove the live site still
looks like this: a live run with --max-pages 1 does."""

import pytest
from playwright.sync_api import Error, sync_playwright

from doggo_data.clean import clean_dog
from doggo_data.scrape import EXTRACT_DOG_JS, SECTIONS, dog_links, last_page_index

ADOPTABLE = SECTIONS["adoptable"]

LIST_HTML = f"""
<base href="https://www.tappancs.hu/">
<div id="block-views-block-tappancs-dogs-search-block-1">
  <a href="{ADOPTABLE}/titusz">Titusz (photo)</a>
  <a href="{ADOPTABLE}/titusz">Titusz</a>
  <a href="/gazdit-keresunk/orokbefogadhato-kutyak/szezam">Szezám</a>
  <a href="{ADOPTABLE}?f%5B0%5D=ivar%3Akan">filter: male</a>
  <a href="{SECTIONS["adopted"]}/moka-0">a dog from another section</a>
  <nav><a href="{ADOPTABLE}?page=1">2</a><a href="{ADOPTABLE}?page=9">Last</a></nav>
</div>
<div id="sidebar"><a href="{ADOPTABLE}/outside-the-list">not in the list</a></div>
"""

DOG_HTML = """
<base href="https://www.tappancs.hu/">
<script type="application/json" data-drupal-selector="drupal-settings-json">
{"path": {"currentPath": "node/4340"}}
</script>
<div id="block-tappancs-content"><article class="dog full">
  <div class="field--name-field-pet-image"><div class="slick">
    <div class="slick__slide slick-cloned"><img src="/media/titusz2.jpg"></div>
    <div class="slick__slide"><img src="/media/titusz1.jpg"></div>
    <div class="slick__slide"><img data-src="/media/titusz2.jpg"></div>
  </div></div>
  <h1><span class="field field--name-title">Titusz</span></h1>
  <fieldset><legend><span class="fieldset-legend">Adatok</span></legend>
    <div class="fieldset-wrapper">
      <div class="field field--label-inline"><div class="field__label">Státusz</div>
        <div class="field__item">Gazdit keres</div></div>
      <div class="field field--label-inline">
        <div class="field__label">Befogadás dátuma</div>
        <div class="field__item"><time datetime="2026-12-15T12:00:00Z">
          2026. december 15.</time></div></div>
      <div class="field field--label-inline">
        <div class="field__label">Kutya fajtája</div>
        <div class="field__item">magyar vizsla</div></div>
      <div class="field field--label-inline"><div class="field__label">Keverék</div>
        <div class="field__item">keverék</div></div>
      <div class="field field--label-inline"><div class="field__label">Kora</div>
        <div class="field__item">1 éves</div></div>
    </div></fieldset>
  <fieldset><legend><span class="fieldset-legend">Leírás</span></legend>
    <div class="fieldset-wrapper">
      <div class="owner-candidate"><strong>Van gazdijelöltje.</strong></div>
      <p>Egy fiatal kutya.</p>
    </div></fieldset>
  <fieldset><legend><span class="fieldset-legend">Küllem</span></legend>
    <div class="fieldset-wrapper">
      <div class="field field--label-inline"><div class="field__label">Szín</div>
        <div class="field__item">zsemleszín</div></div>
    </div></fieldset>
</article></div>
<div class="view-workflow"><table><tbody>
  <tr><td></td><td class="views-field-timestamp">
    <time datetime="2026-12-16T09:09:15+01:00">2026-12-16</time></td>
    <td class="views-field-to-sid">Gazdit keres </td>
    <td class="views-field-comment"> </td></tr>
</tbody></table></div>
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


def test_list_page(page):
    page.set_content(LIST_HTML)
    assert last_page_index(page, ADOPTABLE) == 9
    assert dog_links(page, ADOPTABLE) == [f"{ADOPTABLE}/titusz", f"{ADOPTABLE}/szezam"]


def test_dog_page_feeds_the_cleaner(page):
    page.set_content(DOG_HTML)
    raw = page.evaluate(EXTRACT_DOG_JS)
    assert raw["nid"] == 4340
    assert raw["name"] == "Titusz"
    assert raw["fields"]["Befogadás dátuma"] == "2026-12-15T12:00:00Z"
    assert raw["description"] == "Egy fiatal kutya."
    assert raw["owner_candidate"] is True
    assert raw["status_history"] == [
        {"time": "2026-12-16T09:09:15+01:00", "status": "Gazdit keres", "comment": None}
    ]
    assert [url.rsplit("/", 1)[1] for url in raw["image_urls"]] == [
        "titusz1.jpg",
        "titusz2.jpg",
    ]

    dog = clean_dog(
        raw
        | {
            "page_url": "u",
            "section": "adoptable",
            "scraped_at": "2026-12-17T21:00:00+00:00",
        }
    )
    assert dog["status"] == "looking_for_owner"
    assert dog["admission_date"] == "2026-12-15"
    assert dog["breed"] == "Hungarian vizsla mix"
    assert dog["color"] == "fawn"
    assert dog["listed_date"] == "2026-12-16"
