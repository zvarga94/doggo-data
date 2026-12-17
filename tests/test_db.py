import sqlite3
from contextlib import closing

import pytest

from doggo_data import db
from doggo_data.clean import clean_db

RAW = {
    "nid": 4340,
    "page_url": "https://example.org/adoptable/titusz",
    "section": "adoptable",
    "name": "Titusz",
    "fields": {"Kora": "2 éves", "Ivar": "kan", "Szín": "zsemleszín"},
    "owner_candidate": True,
    "status_history": [
        {"time": "2024-01-01T10:00:00+01:00", "status": "Gazdit keres"},
        {"time": "2024-02-01T10:00:00+01:00", "status": "Gazdira talált"},
    ],
    "image_urls": ["https://example.org/a.jpg"],
    "html": "<article></article>",
    "scraped_at": "2024-03-01T00:00:00+00:00",
}


def test_scraped_dog_round_trip_and_clean(tmp_path):
    path = tmp_path / "dogs.db"
    with closing(db.connect(path)) as conn:
        db.save_raw_dog(conn, RAW)
        db.save_raw_dog(conn, RAW)  # re-saving the same dog replaces it
        assert db.final_urls(conn, {"adopted"}) == set()
        assert db.final_urls(conn, {"adoptable"}) == {RAW["page_url"]}
        loaded = db.load_raw_dogs(conn)[0]
        assert loaded["fields"] == RAW["fields"]
        assert loaded["owner_candidate"] is True

    clean_db(path)
    clean_db(path)  # rebuilding must not duplicate rows

    with closing(db.connect(path)) as conn:
        dog = dict(conn.execute("SELECT * FROM dogs").fetchone())
        history = conn.execute("SELECT time, status FROM status_history").fetchall()
    assert dog["color"] == "fawn"
    assert dog["age_years"] == 2.0
    assert dog["adopted_date"] == "2024-02-01"
    assert dog["owner_candidate"] == 1
    assert [tuple(h) for h in history] == [
        ("2024-01-01T10:00:00+01:00", "looking_for_owner"),
        ("2024-02-01T10:00:00+01:00", "found_owner"),
    ]


def test_moving_section_keeps_one_row_per_dog(tmp_path):
    with closing(db.connect(tmp_path / "dogs.db")) as conn:
        db.save_raw_dog(conn, RAW)
        db.save_raw_dog(
            conn, RAW | {"section": "adopted", "page_url": "https://example.org/x"}
        )
        dogs = db.load_raw_dogs(conn)
    assert [(d["nid"], d["section"]) for d in dogs] == [(4340, "adopted")]


def _old_layout_db(path, rows=0):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE raw_dogs (uid TEXT PRIMARY KEY, page_url TEXT)")
        for i in range(rows):
            conn.execute("INSERT INTO raw_dogs VALUES (?, ?)", (str(i), str(i)))


def test_empty_old_layout_is_replaced(tmp_path):
    path = tmp_path / "dogs.db"
    _old_layout_db(path)
    with closing(db.connect(path)) as conn:
        db.save_raw_dog(conn, RAW)
        assert len(db.load_raw_dogs(conn)) == 1


def test_old_layout_with_data_is_left_alone(tmp_path):
    path = tmp_path / "dogs.db"
    _old_layout_db(path, rows=1)
    with pytest.raises(SystemExit):
        db.connect(path)
