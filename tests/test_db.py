from contextlib import closing

from doggo_data import db
from doggo_data.clean import clean_db


def test_scraped_dog_round_trip_and_clean(tmp_path):
    path = tmp_path / "dogs.db"
    raw = {
        "uid": "abc12345",
        "page_url": "https://example.org/dog",
        "data": "Kora\n2 éves\nIvar\nkan",
        "trait": "Szín\nzsemleszín",
        "status_table": "Dátum Állapot Megjegyzés\n"
        "2024-01-01 Gazdit keres\n2024-02-01 Gazdira talált",
        "image_urls": ["https://example.org/a.jpg"],
    }
    with closing(db.connect(path)) as conn:
        db.save_raw_dog(conn, raw)
        db.save_raw_dog(conn, raw)  # re-saving the same dog replaces it
        assert db.scraped_urls(conn) == {raw["page_url"]}
        assert db.load_raw_dogs(conn)[0]["image_urls"] == raw["image_urls"]

    clean_db(path)
    clean_db(path)  # rebuilding must not duplicate rows

    with closing(db.connect(path)) as conn:
        dog = dict(conn.execute("SELECT * FROM dogs").fetchone())
        history = conn.execute("SELECT date, status FROM status_history").fetchall()
    assert dog["color"] == "fawn"
    assert dog["age_years"] == 2.0
    assert dog["adopted_date"] == "2024-02-01"
    assert [tuple(h) for h in history] == [
        ("2024-01-01", "looking_for_owner"),
        ("2024-02-01", "found_owner"),
    ]
