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
uv run doggo-scrape     # fetch new dogs into data/dogs.db (+ photos)
uv run doggo-clean      # rebuild the clean tables in data/dogs.db
uv run pytest           # tests
```

`doggo-scrape` skips dogs that are already in the database and saves each new dog
as soon as it is scraped, so an interrupted run loses nothing. Useful flags:
`--max-pages 1` for a quick try, `--headless` to hide the browser. The site is
behind Cloudflare's JavaScript check, which is why the scraper drives a real
browser instead of plain HTTP requests; a visible browser is the default because
headless ones are more likely to be blocked. Photos go to `data/images/<uid>/`
(not committed).

## Data

Everything is in one SQLite file, `data/dogs.db`:

```bash
sqlite3 data/dogs.db "SELECT breed, count(*) FROM dogs GROUP BY breed ORDER BY 2 DESC"
```

```python
import sqlite3, pandas as pd
dogs = pd.read_sql("SELECT * FROM dogs", sqlite3.connect("data/dogs.db"))
```

**`raw_dogs`**: the page texts as scraped (Hungarian), one row per dog, with
`image_urls` as a JSON list and `scraped_at` (UTC; empty for dogs imported from
the old JSON files).

**`dogs`**: written by `doggo-clean`, one row per dog:

| column | example |
|---|---|
| `uid`, `page_url` | `"e4d757e7"`, link to the dog's page |
| `admission_date`, `adoptable_date` | `"2024-07-19"` |
| `breed` | `"mixed breed"`, `"dachshund mix"` |
| `age_years` | `3.0`, `0.58` (7 months) |
| `gender` | `"male"` / `"female"` |
| `neutered`, `people_friendly`, `child_friendly`, `friendly_with_male_dogs`, `friendly_with_female_dogs`, `friendly_with_cats` | `1` / `0` |
| `size` | `"medium (10-25 kg)"` |
| `color`, `coat` | `"fawn"`, `"wire"` |
| `recommended_environment` | `"apartment"` / `"apartment or garden"` |
| `heartworm_test` | `"negative"` / `"positive"` |
| `listed_date`, `adopted_date` | first time looking for an owner, last time adopted |
| `description`, `image_urls` | free text (Hungarian), JSON list of photo links |

**`status_history`**: `uid`, `date`, `status` (`looking_for_owner` /
`found_owner`), one row per change.

A value missing from a dog's page is `NULL`. A value without an English
translation is kept in Hungarian and logged as a warning when cleaning.

To see readable diffs of the database in git, run once:

```bash
git config diff.sqlite3.textconv "sqlite3 -batch -readonly \$1 .dump"
```
