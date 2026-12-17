import logging
from contextlib import closing

import pytest

from doggo_data import DB_PATH, db
from doggo_data.clean import (
    breed_label,
    clean_dog,
    estimated_birth_date,
    parse_age_years,
    parse_breeds,
    parse_iso_date,
    parse_status_history,
)


def raw_dog(**overrides):
    """A raw dog as scrape.py stores it (labels and values as on the page)."""
    dog = {
        "nid": 4296,
        "page_url": "https://example.org/dog",
        "section": "adopted",
        "name": "Móka",
        "fields": {
            "Státusz": "Gazdira talált",
            "Befogadás dátuma": "2026-10-03T12:00:00Z",
            "Elvihető (előreláthatóan)": "2027-01-01T12:00:00Z",
            "Keverék": "keverék",
            "Kora": "4 hónapos",
            "Ivar": "szuka",
            "Szín": "barna",
            "Szőr": "rövid",
            "Javasolt tartás": "lakásban",
            "Embereket szereti": "igen",
        },
        "description": "Nice dog",
        "owner_candidate": False,
        "status_history": [
            {"time": "2026-12-07T10:00:00+01:00", "status": "Gazdira talált"},
            {"time": "2026-11-02T09:00:00+01:00", "status": "Gazdit keres"},
        ],
        "image_urls": ["https://example.org/a.jpg"],
        "scraped_at": "2026-12-17T21:00:00+00:00",
    }
    return dog | overrides


def test_clean_dog_full_record():
    dog = clean_dog(raw_dog())
    assert dog["nid"] == 4296
    assert dog["name"] == "Móka"
    assert dog["section"] == "adopted"
    assert dog["status"] == "found_owner"
    assert dog["admission_date"] == "2026-10-03"
    assert dog["adoptable_date"] == "2027-01-01"
    assert dog["breed"] == "mixed breed"
    assert dog["mixed"] is True
    assert dog["age_years"] == 0.33
    assert dog["estimated_birth_date"] == "2026-08-18"
    assert dog["gender"] == "female"
    assert dog["color"] == "brown"
    assert dog["coat"] == "short"
    assert dog["recommended_environment"] == "apartment"
    assert dog["people_friendly"] is True
    assert dog["listed_date"] == "2026-11-02"
    assert dog["adopted_date"] == "2026-12-07"
    assert dog["owner_candidate"] is False
    assert dog["image_urls"] == ["https://example.org/a.jpg"]
    assert dog["neutered"] is None  # missing on the page


def test_unknown_label_is_logged_and_ignored(caplog):
    fields = raw_dog()["fields"] | {"Új mező": "x"}
    with caplog.at_level(logging.WARNING):
        dog = clean_dog(raw_dog(fields=fields))
    assert "Új mező" in caplog.text
    assert "Új mező" not in dog


def test_repeated_statuses_keep_full_history():
    rows = [
        {"time": f"2024-0{month}-01T10:00:00+01:00", "status": status}
        for month, status in enumerate(
            ["Gazdit keres", "Gazdira talált", "Gazdit keres", "Gazdira talált"], 1
        )
    ]
    dog = clean_dog(raw_dog(status_history=rows))
    assert len(dog["status_history"]) == 4
    assert dog["listed_date"] == "2024-01-01"
    assert dog["adopted_date"] == "2024-04-01"


def test_status_history_is_sorted_and_skips_empty_rows():
    history = parse_status_history(
        [
            {"time": "2024-02-01T10:00:00+01:00", "status": "Gazdira talált"},
            {"time": None, "status": None},
            {"time": "2024-01-01T10:00:00+01:00", "status": "Gazdit keres"},
        ]
    )
    assert [h["status"] for h in history] == ["looking_for_owner", "found_owner"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3 éves", 3.0), ("6 hónapos", 0.5), ("ismeretlen", None)],
)
def test_parse_age_years(text, expected):
    assert parse_age_years(text) == expected


@pytest.mark.parametrize(
    ("breed", "mixed", "expected"),
    [
        (None, True, "mixed breed"),
        ("dachshund", True, "dachshund mix"),
        ("puli", None, "puli"),
        (None, None, None),
    ],
)
def test_breed_label(breed, mixed, expected):
    assert breed_label(breed, mixed) == expected


def test_parse_breeds():
    assert parse_breeds("komondor; labrador retriever") == (
        "komondor / labrador retriever"
    )


def test_parse_iso_date():
    assert parse_iso_date("2027-02-14T12:00:00Z") == "2027-02-14"
    assert parse_iso_date("2027. február 14.") is None


def test_estimated_birth_date():
    assert estimated_birth_date(1.0, "2026-12-17T21:00:00+00:00") == "2025-12-17"
    assert estimated_birth_date(None, "2026-12-17T21:00:00+00:00") is None


def _local_raw_dogs():
    if not DB_PATH.exists():
        return []
    with closing(db.connect(DB_PATH)) as conn:
        return db.load_raw_dogs(conn)


@pytest.mark.skipif(not _local_raw_dogs(), reason="no scraped dogs in data/dogs.db")
def test_local_raw_data_cleans_without_warnings(caplog):
    """Every value in the scraped data has a translation and a valid format."""
    raw_dogs = _local_raw_dogs()
    with caplog.at_level(logging.WARNING):
        dogs = [clean_dog(raw) for raw in raw_dogs]
    assert [r.getMessage() for r in caplog.records] == []
    assert len({d["nid"] for d in dogs}) == len(raw_dogs)
