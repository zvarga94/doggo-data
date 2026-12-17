"""SQLite storage: raw scraped pages, the cleaned dogs, and their status history."""

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_dogs (
    nid             INTEGER PRIMARY KEY,  -- the site's node id, stable across sections
    page_url        TEXT NOT NULL,
    section         TEXT NOT NULL,        -- adopted / adoptable / deceased / resident
    name            TEXT,
    fields          TEXT NOT NULL,        -- JSON {Hungarian label: value}
    description     TEXT,
    owner_candidate INTEGER NOT NULL,     -- "Van gazdijelöltje" note shown: 1 / 0
    status_history  TEXT NOT NULL,        -- JSON [{time, status, comment}]
    image_urls      TEXT NOT NULL,        -- JSON list of photo URLs
    html            TEXT,                 -- the dog's article, to re-parse later
    scraped_at      TEXT NOT NULL         -- UTC ISO timestamp
);

CREATE TABLE IF NOT EXISTS dogs (
    nid                       INTEGER PRIMARY KEY REFERENCES raw_dogs (nid),
    name                      TEXT,
    page_url                  TEXT NOT NULL,
    section                   TEXT NOT NULL,
    status                    TEXT,
    admission_date            TEXT,
    adoptable_date            TEXT,
    listed_date               TEXT,
    adopted_date              TEXT,
    breed                     TEXT,
    mixed                     INTEGER,  -- booleans: 1 / 0 / NULL
    age_years                 REAL,     -- age on scraped_at, not at admission
    estimated_birth_date      TEXT,
    gender                    TEXT,
    neutered                  INTEGER,
    size                      TEXT,
    color                     TEXT,
    coat                      TEXT,
    recommended_environment   TEXT,
    people_friendly           INTEGER,
    child_friendly            INTEGER,
    friendly_with_male_dogs   INTEGER,
    friendly_with_female_dogs INTEGER,
    friendly_with_cats        INTEGER,
    heartworm_test            TEXT,
    owner_candidate           INTEGER,
    description               TEXT,
    image_urls                TEXT NOT NULL DEFAULT '[]',
    scraped_at                TEXT
);

CREATE TABLE IF NOT EXISTS status_history (
    nid     INTEGER NOT NULL REFERENCES dogs (nid) ON DELETE CASCADE,
    time    TEXT NOT NULL,  -- ISO timestamp with the site's UTC offset
    status  TEXT NOT NULL,
    comment TEXT
);
CREATE INDEX IF NOT EXISTS status_history_nid ON status_history (nid);
"""

RAW_COLUMNS = (
    "nid", "page_url", "section", "name", "fields", "description",
    "owner_candidate", "status_history", "image_urls", "html", "scraped_at",
)  # fmt: skip
JSON_COLUMNS = ("fields", "status_history", "image_urls")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _drop_old_empty_schema(conn)
    conn.executescript(SCHEMA)
    return conn


def _drop_old_empty_schema(conn: sqlite3.Connection) -> None:
    """The first SQLite layout keyed dogs by a URL hash ("uid"). Replace it if it
    holds no data; refuse to touch it otherwise."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(raw_dogs)")}
    if "uid" not in columns:
        return
    if conn.execute("SELECT count(*) FROM raw_dogs").fetchone()[0]:
        raise SystemExit(
            "This database uses the old layout and has data in it: move it aside "
            "and scrape again into a new one."
        )
    with conn:
        conn.executescript(
            "DROP TABLE IF EXISTS status_history; DROP TABLE IF EXISTS dogs; "
            "DROP TABLE IF EXISTS raw_dogs;"
        )


def final_urls(conn: sqlite3.Connection, sections: set[str]) -> set[str]:
    """Page URLs of scraped dogs whose section won't change any more."""
    marks = ", ".join("?" * len(sections))
    rows = conn.execute(
        f"SELECT page_url FROM raw_dogs WHERE section IN ({marks})", sorted(sections)
    )
    return {row["page_url"] for row in rows}


def save_raw_dog(conn: sqlite3.Connection, dog: dict) -> None:
    """Insert or update one scraped dog and commit right away."""
    row = {column: dog.get(column) for column in RAW_COLUMNS}
    for column in JSON_COLUMNS:
        row[column] = json.dumps(dog.get(column) or [], ensure_ascii=False)
    row["fields"] = json.dumps(dog.get("fields") or {}, ensure_ascii=False)
    row["owner_candidate"] = int(bool(dog.get("owner_candidate")))
    columns = ", ".join(RAW_COLUMNS)
    placeholders = ", ".join(f":{column}" for column in RAW_COLUMNS)
    with conn:
        conn.execute(
            f"INSERT OR REPLACE INTO raw_dogs ({columns}) VALUES ({placeholders})", row
        )


def load_raw_dogs(conn: sqlite3.Connection) -> list[dict]:
    dogs = []
    for row in conn.execute("SELECT * FROM raw_dogs ORDER BY nid"):
        dog = dict(row)
        for column in JSON_COLUMNS:
            dog[column] = json.loads(dog[column])
        dog["owner_candidate"] = bool(dog["owner_candidate"])
        dogs.append(dog)
    return dogs


def replace_clean_dogs(conn: sqlite3.Connection, dogs: list[dict]) -> None:
    """Rebuild the dogs and status_history tables from scratch, in one transaction."""
    with conn:
        conn.execute("DELETE FROM dogs")  # cascades to status_history
        for dog in dogs:
            row = {k: v for k, v in dog.items() if k != "status_history"}
            row["image_urls"] = json.dumps(row["image_urls"], ensure_ascii=False)
            columns = ", ".join(row)
            placeholders = ", ".join(f":{column}" for column in row)
            conn.execute(f"INSERT INTO dogs ({columns}) VALUES ({placeholders})", row)
            conn.executemany(
                "INSERT INTO status_history (nid, time, status, comment) "
                "VALUES (?, ?, ?, ?)",
                [
                    (dog["nid"], h["time"], h["status"], h["comment"])
                    for h in dog["status_history"]
                ],
            )
