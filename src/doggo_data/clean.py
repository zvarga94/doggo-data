"""Turn the raw scraped dog pages into clean, English, typed tables (dogs,
status_history) in the SQLite database."""

import argparse
import logging
import re
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from doggo_data import DB_PATH, db

logger = logging.getLogger(__name__)

YES_NO = {"igen": True, "nem": False}

BREEDS = {
    "tacskó": "dachshund",
    "német juhász": "German shepherd",
    "ónémet juhász": "old German shepherd",
    "beagle": "beagle",
    "csivava": "chihuahua",
    "malamut": "malamute",
    "basset hound": "basset hound",
    "akita": "akita",
    "golden retriever": "golden retriever",
    "leonbergi": "Leonberger",
    "puli": "puli",
    "labrador retriever": "labrador retriever",
    "foxterrier": "fox terrier",
    "husky": "husky",
    "magyar vizsla": "Hungarian vizsla",
    "shar-pei": "shar pei",
    "berni pásztor": "Bernese mountain dog",
    "komondor": "komondor",
}

COLORS = {
    "barna": "brown",
    "világosbarna": "light brown",
    "zsemleszín": "fawn",
    "fekete": "black",
    "fekete-cser": "black and tan",
    "fekete-fehér": "black and white",
    "fekete-barna": "black and brown",
    "fekete-szürke": "black and gray",
    "barna-fehér": "brown and white",
    "vörös": "red",
    "vörös-fehér": "red and white",
    "fehér": "white",
    "szürke": "gray",
    "ordas": "wolf gray",
    "só-bors": "salt and pepper",
    "trikolor": "tricolor",
    "pöttyös": "spotted",
    "foltos": "patched",
    "rajzos": "patterned",
    "csíkos": "brindle",
}

COATS = {
    "rövid": "short",
    "közepes": "medium",
    "hosszú": "long",
    "szálkás": "wire",
    "zsinóros": "corded",
}

SIZES = {
    "apró (5 kg-ig)": "tiny (up to 5 kg)",
    "kicsi (5-10 kg)": "small (5-10 kg)",
    "közepes (10-25 kg)": "medium (10-25 kg)",
    "nagy (25-40 kg)": "large (25-40 kg)",
    "óriás (40 kg-tól)": "giant (40 kg and up)",
}

ENVIRONMENTS = {
    "lakásban": "apartment",
    "lakásban és kertben": "apartment or garden",
}

GENDERS = {"kan": "male", "szuka": "female"}

HEARTWORM = {"negatív": "negative", "pozitív": "positive"}

STATUSES = {
    "Gazdit keres": "looking_for_owner",
    "Gazdira talált": "found_owner",
    "In memoriam": "deceased",
    "Örökös lakónk": "permanent_resident",
}

MIXED = {"keverék": True}


def parse_iso_date(text: str) -> str | None:
    """'2026-12-15T12:00:00Z' -> '2026-12-15'. Date-only fields are stored at
    noon UTC on the site, so the date part is the shelter's local date."""
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        logger.warning("Unparsed date: %r", text)
        return None


def parse_age_years(text: str) -> float | None:
    """'3 éves' -> 3.0, '8 hónapos' -> 0.67."""
    match = re.match(r"(\d+)\s+(éves|hónapos)", text)
    if not match:
        logger.warning("Unparsed age: %r", text)
        return None
    number = int(match[1])
    return round(number / 12, 2) if match[2] == "hónapos" else float(number)


def translate(table: dict, value: str):
    if value not in table:
        logger.warning("No translation for %r, keeping it as is", value)
        return value
    return table[value]


def parse_breeds(text: str) -> str:
    """'komondor; labrador retriever' -> 'komondor / labrador retriever'."""
    return " / ".join(translate(BREEDS, part) for part in text.split("; "))


def _translator(table: dict):
    return lambda value: translate(table, value)


# Hungarian label on the dog page -> (output field, value parser)
FIELDS = {
    "Státusz": ("status", _translator(STATUSES)),
    "Befogadás dátuma": ("admission_date", parse_iso_date),
    "Elvihető (előreláthatóan)": ("adoptable_date", parse_iso_date),
    "Kutya fajtája": ("breed", parse_breeds),
    "Keverék": ("mixed", _translator(MIXED)),
    "Kora": ("age_years", parse_age_years),
    "Ivar": ("gender", _translator(GENDERS)),
    "Ivartalanított": ("neutered", _translator(YES_NO)),
    "Méret": ("size", _translator(SIZES)),
    "Szín": ("color", _translator(COLORS)),
    "Szőr": ("coat", _translator(COATS)),
    "Javasolt tartás": ("recommended_environment", _translator(ENVIRONMENTS)),
    "Embereket szereti": ("people_friendly", _translator(YES_NO)),
    "Gyerekeket szereti": ("child_friendly", _translator(YES_NO)),
    "Kan kutyákkal barátságos": ("friendly_with_male_dogs", _translator(YES_NO)),
    "Szuka kutyákkal barátságos": ("friendly_with_female_dogs", _translator(YES_NO)),
    "Macskákkal barátságos": ("friendly_with_cats", _translator(YES_NO)),
    "Szívféregteszt": ("heartworm_test", _translator(HEARTWORM)),
}


def breed_label(breed: str | None, mixed: bool | None) -> str | None:
    """Combine breed and mixed flag: 'dachshund mix', 'mixed breed', 'puli'."""
    if mixed is True:
        return f"{breed} mix" if breed else "mixed breed"
    return breed


def estimated_birth_date(age_years: float | None, scraped_at: str | None) -> str | None:
    """The page shows the age on the day it is viewed, so birth = scrape - age.
    Only as precise as the age: a month for puppies, a year for adults."""
    if age_years is None or not scraped_at:
        return None
    scraped = date.fromisoformat(scraped_at[:10])
    return (scraped - timedelta(days=round(age_years * 365.25))).isoformat()


def parse_status_history(rows: list[dict]) -> list[dict]:
    history = [
        {
            "time": row["time"],
            "status": translate(STATUSES, row["status"]),
            "comment": row.get("comment"),
        }
        for row in rows
        if row.get("time") and row.get("status")
    ]
    return sorted(history, key=lambda entry: entry["time"])


def clean_dog(raw: dict) -> dict:
    dog = {
        "nid": raw["nid"],
        "name": raw.get("name"),
        "page_url": raw["page_url"],
        "section": raw["section"],
    }
    dog |= {field: None for field, _ in FIELDS.values()}

    for label, value in (raw.get("fields") or {}).items():
        if label not in FIELDS:
            logger.warning("Unknown field %r on %s", label, raw["page_url"])
        elif value:
            field, parse = FIELDS[label]
            dog[field] = parse(value)

    dog["breed"] = breed_label(dog["breed"], dog["mixed"])
    dog["estimated_birth_date"] = estimated_birth_date(
        dog["age_years"], raw.get("scraped_at")
    )

    history = parse_status_history(raw.get("status_history") or [])
    days = {
        s: [h["time"][:10] for h in history if h["status"] == s]
        for s in STATUSES.values()
    }
    dog["listed_date"] = min(days["looking_for_owner"], default=None)
    dog["adopted_date"] = max(days["found_owner"], default=None)
    dog["status_history"] = history

    dog["owner_candidate"] = raw.get("owner_candidate")
    dog["description"] = raw.get("description")
    dog["image_urls"] = raw.get("image_urls", [])
    dog["scraped_at"] = raw.get("scraped_at")
    return dog


def clean_db(db_path: Path) -> list[dict]:
    with closing(db.connect(db_path)) as conn:
        dogs = [clean_dog(raw) for raw in db.load_raw_dogs(conn)]
        db.replace_clean_dogs(conn, dogs)
    logger.info("Cleaned %d dogs into %s", len(dogs), db_path)
    return dogs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH, help="SQLite file")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    clean_db(args.db)


if __name__ == "__main__":
    main()
