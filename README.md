# doggo-data

Scrapes the archive of adopted dogs from the
[Tappancs shelter](https://www.tappancs.hu/gazdit-keresunk/archivum/orokbefogadott-tappancsos-kutyak)
and turns it into a clean, English, typed JSON dataset.

## Setup

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync                               # create .venv and install everything
uv run playwright install chromium    # browser used by the scraper
uv run pre-commit install             # ruff lint + format on every commit
```

## Usage

```bash
uv run doggo-scrape     # fetch new dogs into data/dogs_data_raw.json (+ photos)
uv run doggo-clean      # data/dogs_data_raw.json -> data/dogs_data_clean.json
uv run pytest           # tests
```

`doggo-scrape` skips dogs that are already in the raw file, so re-running it only
fetches new ones. Useful flags: `--max-pages 1` for a quick try, `--headless` to
hide the browser. The site is behind Cloudflare's JavaScript check, which is why
the scraper drives a real browser instead of plain HTTP requests; a visible
browser is the default because headless ones are more likely to be blocked. Photos go to `data/images/<uid>/` (not committed).

## Data

`data/dogs_data_raw.json` holds the page texts as scraped (Hungarian).
`data/dogs_data_clean.json` has one record per dog:

| field | example |
|---|---|
| `uid`, `page_url` | `"e4d757e7"`, link to the dog's page |
| `admission_date`, `adoptable_date` | `"2024-07-19"` |
| `breed` | `"mixed breed"`, `"dachshund mix"` |
| `age_years` | `3.0`, `0.58` (7 months) |
| `gender` | `"male"` / `"female"` |
| `neutered`, `people_friendly`, `child_friendly`, `friendly_with_male_dogs`, `friendly_with_female_dogs`, `friendly_with_cats` | `true` / `false` |
| `size` | `"medium (10-25 kg)"` |
| `color`, `coat` | `"fawn"`, `"wire"` |
| `recommended_environment` | `"apartment"` / `"apartment or garden"` |
| `heartworm_test` | `"negative"` / `"positive"` |
| `listed_date`, `adopted_date` | first time looking for an owner, last time adopted |
| `status_history` | `[{"date": "2024-09-19", "status": "looking_for_owner"}, ...]` |
| `description`, `image_urls` | free text (Hungarian), photo links |

A field missing from a dog's page is `null`. A value without an English
translation is kept in Hungarian and logged as a warning when cleaning.
