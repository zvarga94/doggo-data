"""SQLite storage: raw scraped pages, the cleaned dogs, and their status history."""

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_dogs (
    uid          TEXT PRIMARY KEY,
    page_url     TEXT NOT NULL UNIQUE,
    data         TEXT,
    description  TEXT,
    trait        TEXT,
    behavior     TEXT,
    status_table TEXT,
    image_urls   TEXT NOT NULL DEFAULT '[]',  -- JSON list of downloaded photo URLs
    scraped_at   TEXT                         -- UTC ISO timestamp, NULL if imported
);

CREATE TABLE IF NOT EXISTS dogs (
    uid                       TEXT PRIMARY KEY REFERENCES raw_dogs (uid),
    page_url                  TEXT NOT NULL,
    admission_date            TEXT,
    adoptable_date            TEXT,
    breed                     TEXT,
    age_years                 REAL,
    gender                    TEXT,
    neutered                  INTEGER,  -- booleans: 1 / 0 / NULL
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
    listed_date               TEXT,
    adopted_date              TEXT,
    description               TEXT,
    image_urls                TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS status_history (
    uid    TEXT NOT NULL REFERENCES dogs (uid) ON DELETE CASCADE,
    date   TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS status_history_uid ON status_history (uid);
"""

RAW_COLUMNS = (
    "uid", "page_url", "data", "description", "trait", "behavior",
    "status_table", "image_urls", "scraped_at",
)  # fmt: skip


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def scraped_urls(conn: sqlite3.Connection) -> set[str]:
    return {row["page_url"] for row in conn.execute("SELECT page_url FROM raw_dogs")}


def save_raw_dog(conn: sqlite3.Connection, dog: dict) -> None:
    """Insert or update one scraped dog and commit right away."""
    row = {column: dog.get(column) for column in RAW_COLUMNS}
    row["image_urls"] = json.dumps(dog.get("image_urls", []), ensure_ascii=False)
    columns = ", ".join(RAW_COLUMNS)
    placeholders = ", ".join(f":{column}" for column in RAW_COLUMNS)
    with conn:
        conn.execute(
            f"INSERT OR REPLACE INTO raw_dogs ({columns}) VALUES ({placeholders})", row
        )


def load_raw_dogs(conn: sqlite3.Connection) -> list[dict]:
    dogs = []
    for row in conn.execute("SELECT * FROM raw_dogs ORDER BY rowid"):
        dog = dict(row)
        dog["image_urls"] = json.loads(dog["image_urls"])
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
                "INSERT INTO status_history (uid, date, status) VALUES (?, ?, ?)",
                [(dog["uid"], h["date"], h["status"]) for h in dog["status_history"]],
            )
