# doggo-data

Scrapes the dogs of the
[Tappancs shelter](https://www.tappancs.hu/gazdit-keresunk/orokbefogadhato-kutyak)
and turns them into a clean, English, typed SQLite dataset, built for questions
like "do black dogs wait longer to be adopted?".

## Setup

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync                               # create .venv and install everything
uv run playwright install chromium    # browser used by the scraper
uv run pre-commit install             # ruff lint + format on every commit
```

## Usage

```bash
uv run doggo-scrape     # fetch dogs into data/dogs.db (+ photos)
uv run doggo-clean      # rebuild the clean tables in data/dogs.db
uv run pytest           # tests
```

`doggo-scrape` reads four sections of the site:

| section | site page | why |
|---|---|---|
| `adopted` | Archívum › Örökbefogadott tappancsos kutyák | dogs that found an owner |
| `adoptable` | Örökbefogadható kutyák | still waiting: needed so long waits aren't left out |
| `deceased` | Archívum › In memoriam Tappancsos kutyák | died at the shelter |
| `resident` | A Tappancs Tanya örökös lakói | live at the shelter for good |

Dogs are keyed by the site's node id (`nid`), which stays the same when a dog
moves between sections. Adopted and deceased dogs already in the database are
skipped; the other sections are scraped again on every run, since their status
can still change. Each dog is saved as soon as it is scraped, so an interrupted
run loses nothing.

Useful flags: `--max-pages 1` for a quick try (per section), `--sections adopted
adoptable` to pick sections, `--no-images` to skip photos, `--headless` to hide
the browser. The site is behind Cloudflare's JavaScript check, which is why the
scraper drives a real browser instead of plain HTTP requests; a visible browser
is the default because headless ones are more likely to be blocked. Photos go
to `data/images/<nid>/`.

## Data

Everything is in one SQLite file, `data/dogs.db`. The `data/` folder is not
committed: run `doggo-scrape` and `doggo-clean` to build it locally.

```bash
sqlite3 data/dogs.db "SELECT breed, count(*) FROM dogs GROUP BY breed ORDER BY 2 DESC"
```

```python
import sqlite3, pandas as pd

dogs = pd.read_sql("SELECT * FROM dogs", sqlite3.connect("data/dogs.db"))
```

**`raw_dogs`**: what was read from each dog's page, one row per dog: `section`,
`name`, `fields` (JSON `{Hungarian label: value}`, dates as ISO timestamps),
`description`, `owner_candidate`, `status_history` (JSON), `image_urls` (JSON),
the page's `html` (to re-parse without scraping again) and `scraped_at` (UTC).

**`dogs`**: written by `doggo-clean`, one row per dog:

| column | example |
|---|---|
| `nid`, `name`, `page_url` | `4340`, `"Titusz"`, link to the dog's page |
| `section`, `status` | `"adoptable"`, `"looking_for_owner"` / `"found_owner"` |
| `admission_date`, `adoptable_date` | `"2026-12-15"`; adoptable is often later (quarantine) |
| `listed_date`, `adopted_date` | first time looking for an owner, last time adopted |
| `breed`, `mixed` | `"mixed breed"`, `"Hungarian vizsla mix"`; `1` / `NULL` |
| `age_years`, `estimated_birth_date` | `3.0`, `0.58` (7 months); see below |
| `gender` | `"male"` / `"female"` |
| `neutered`, `people_friendly`, `child_friendly`, `friendly_with_male_dogs`, `friendly_with_female_dogs`, `friendly_with_cats`, `owner_candidate` | `1` / `0` |
| `size` | `"medium (10-25 kg)"` |
| `color`, `coat` | `"fawn"`, `"wire"` |
| `recommended_environment` | `"apartment"` / `"apartment or garden"` |
| `heartworm_test` | `"negative"` / `"positive"` |
| `description`, `image_urls` | free text (Hungarian), JSON list of photo links |
| `scraped_at` | when the page was read (UTC) |

**`status_history`**: `nid`, `time` (ISO timestamp), `status`
(`looking_for_owner` / `found_owner`), `comment`, one row per change.

**Age:** the site shows a dog's age on the day the page is viewed, not at
admission. `age_years` is therefore the age on `scraped_at`, and
`estimated_birth_date` is `scraped_at` minus that age: about a month precise for
puppies, about a year for adults. Use it to work out age at admission.

A value missing from a dog's page is `NULL`. A value without an English
translation is kept in Hungarian and logged as a warning when cleaning.
