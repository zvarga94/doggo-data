import logging
from contextlib import closing

import pytest

from doggo_data import DB_PATH, db
from doggo_data.clean import (
    clean_dog,
    parse_age_years,
    parse_breed,
    parse_hu_date,
    parse_labelled_lines,
    parse_status_history,
)


def raw_dog(**overrides):
    dog = {
        "uid": "abc12345",
        "page_url": "https://example.org/dog",
        "data": "Státusz\nGazdira talált\nBefogadás dátuma\n2024. július 19.\n"
        "Elvihető (előreláthatóan)\n2024. november 18. után bármikor\n"
        "Kutya fajtája\nkeverék\nKora\n7 hónapos\nIvar\nszuka",
        "description": "Nice dog",
        "trait": "Szín\nbarna\nSzőr\nrövid",
        "behavior": "Javasolt tartás\nlakásban\nEmbereket szereti\nigen",
        "status_table": "Dátum Állapot Megjegyzés\n"
        "2024-09-19 Gazdit keres\n2024-10-28 Gazdira talált",
        "image_urls": ["https://example.org/a.jpg"],
    }
    return dog | overrides


def test_clean_dog_full_record():
    dog = clean_dog(raw_dog())
    assert dog["admission_date"] == "2024-07-19"
    assert dog["adoptable_date"] == "2024-11-18"
    assert dog["breed"] == "mixed breed"
    assert dog["age_years"] == 0.58
    assert dog["gender"] == "female"
    assert dog["color"] == "brown"
    assert dog["coat"] == "short"
    assert dog["recommended_environment"] == "apartment"
    assert dog["people_friendly"] is True
    assert dog["listed_date"] == "2024-09-19"
    assert dog["adopted_date"] == "2024-10-28"
    assert dog["image_urls"] == ["https://example.org/a.jpg"]
    assert dog["neutered"] is None  # missing on the page


def test_value_containing_a_label_does_not_shift_fields():
    # Regression: "zsemleszín" contains the label "Szín"; the old regex split on it
    # and pushed every following value into the wrong field.
    trait = (
        "Ivartalanított\nigen\nMéret\nközepes (10-25 kg)\nSzín\nzsemleszín\n"
        "Szőr\nszálkás\nSzívféregteszt\nnegatív"
    )
    dog = clean_dog(raw_dog(trait=trait))
    assert dog["color"] == "fawn"
    assert dog["coat"] == "wire"
    assert dog["heartworm_test"] == "negative"
    assert dog["size"] == "medium (10-25 kg)"
    assert dog["neutered"] is True


def test_multiline_value_is_joined():
    assert parse_labelled_lines("Kutya fajtája\ntacskó\nkeverék\nKora\n2 éves") == {
        "Kutya fajtája": "tacskó keverék",
        "Kora": "2 éves",
    }


def test_repeated_statuses_keep_full_history():
    table = (
        "Dátum Állapot Megjegyzés\n2024-01-02 Gazdit keres\n"
        "2024-02-01 Gazdira talált\n2024-03-01 Gazdit keres\n2024-04-01 Gazdira talált"
    )
    dog = clean_dog(raw_dog(status_table=table))
    assert len(dog["status_history"]) == 4
    assert dog["listed_date"] == "2024-01-02"
    assert dog["adopted_date"] == "2024-04-01"


def test_status_history_is_sorted():
    history = parse_status_history(
        "h\n2024-02-01 Gazdira talált\n2024-01-01 Gazdit keres"
    )
    assert [h["status"] for h in history] == ["looking_for_owner", "found_owner"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3 éves", 3.0), ("6 hónapos", 0.5), ("ismeretlen", None)],
)
def test_parse_age_years(text, expected):
    assert parse_age_years(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("keverék", "mixed breed"),
        ("tacskó keverék", "dachshund mix"),
        ("leonbergi", "Leonberger"),
    ],
)
def test_parse_breed(text, expected):
    assert parse_breed(text) == expected


def test_parse_hu_date():
    assert parse_hu_date("2025. január 3. után bármikor") == "2025-01-03"
    assert parse_hu_date("valamikor") is None


@pytest.mark.skipif(not DB_PATH.exists(), reason="no local data/dogs.db yet")
def test_local_raw_data_cleans_without_warnings(caplog):
    """Every value in the scraped data has a translation and a valid format."""
    with closing(db.connect(DB_PATH)) as conn:
        raw_dogs = db.load_raw_dogs(conn)
    assert raw_dogs
    with caplog.at_level(logging.WARNING):
        dogs = [clean_dog(raw) for raw in raw_dogs]
    assert caplog.records == []
    assert len({d["uid"] for d in dogs}) == len(raw_dogs)
