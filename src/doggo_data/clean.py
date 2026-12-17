"""Turn the raw scraped dog pages into a clean, English, typed JSON dataset."""

import argparse
import json
import logging
import re
from datetime import date
from pathlib import Path

from doggo_data import DATA_DIR

logger = logging.getLogger(__name__)

# The raw panel texts are lines of "label" followed by one or more "value" lines.
TEXT_FIELDS = ("data", "trait", "behavior")

HU_MONTHS = {
    "január": 1, "február": 2, "március": 3, "április": 4, "május": 5, "június": 6,
    "július": 7, "augusztus": 8, "szeptember": 9, "október": 10, "november": 11,
    "december": 12,
}  # fmt: skip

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
}

ENVIRONMENTS = {
    "lakásban": "apartment",
    "lakásban és kertben": "apartment or garden",
}

GENDERS = {"kan": "male", "szuka": "female"}

HEARTWORM = {"negatív": "negative", "pozitív": "positive"}

STATUSES = {"Gazdit keres": "looking_for_owner", "Gazdira talált": "found_owner"}


def parse_hu_date(text: str) -> str | None:
    """'2024. november 18. után bármikor' -> '2024-11-18'."""
    match = re.match(r"(\d{4})\.\s*(\w+)\s+(\d{1,2})\.", text)
    if not match or match[2] not in HU_MONTHS:
        logger.warning("Unparsed date: %r", text)
        return None
    return date(int(match[1]), HU_MONTHS[match[2]], int(match[3])).isoformat()


def parse_age_years(text: str) -> float | None:
    """'3 éves' -> 3.0, '8 hónapos' -> 0.67."""
    match = re.match(r"(\d+)\s+(éves|hónapos)", text)
    if not match:
        logger.warning("Unparsed age: %r", text)
        return None
    number = int(match[1])
    return round(number / 12, 2) if match[2] == "hónapos" else float(number)


def parse_breed(text: str) -> str:
    """'keverék' -> 'mixed breed', 'tacskó keverék' -> 'dachshund mix'."""
    if text == "keverék":
        return "mixed breed"
    base = text.removesuffix(" keverék")
    breed = translate(BREEDS, base)
    return f"{breed} mix" if base != text else breed


def translate(table: dict, value: str):
    if value not in table:
        logger.warning("No translation for %r, keeping it as is", value)
        return value
    return table[value]


def _translator(table: dict):
    return lambda value: translate(table, value)


# Hungarian label -> (output field, value parser)
FIELDS = {
    "Befogadás dátuma": ("admission_date", parse_hu_date),
    "Elvihető (előreláthatóan)": ("adoptable_date", parse_hu_date),
    "Kutya fajtája": ("breed", parse_breed),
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
# Present on every archived page with the same value ("found owner"), so not kept.
IGNORED_LABELS = {"Státusz"}


def parse_labelled_lines(text: str) -> dict[str, str]:
    """Split 'Label\\nvalue\\nLabel\\nvalue…' into {label: value}.

    A value may span several lines (they are joined with a space); a label with
    no value line after it is left out.
    """
    labels = FIELDS.keys() | IGNORED_LABELS
    result: dict[str, list[str]] = {}
    current = None
    for line in filter(None, (line.strip() for line in text.splitlines())):
        if line in labels:
            current = line
        elif current is None:
            logger.warning("Value without a label: %r", line)
        else:
            result.setdefault(current, []).append(line)
    return {label: " ".join(lines) for label, lines in result.items()}


def parse_status_history(table: str) -> list[dict]:
    """Parse the status table ('2024-09-19 Gazdit keres' rows) after its header.

    Cells may be separated by spaces or tabs, depending on how the text was read.
    """
    history = []
    for row in table.splitlines()[1:]:
        if row.strip():
            day, *words = row.split()
            status = translate(STATUSES, " ".join(words))
            history.append({"date": day, "status": status})
    return sorted(history, key=lambda entry: entry["date"])


def clean_dog(raw: dict) -> dict:
    dog = {"uid": raw["uid"], "page_url": raw["page_url"]}
    dog |= {field: None for field, _ in FIELDS.values()}

    for text_field in TEXT_FIELDS:
        for label, value in parse_labelled_lines(raw.get(text_field) or "").items():
            if label in FIELDS:
                field, parse = FIELDS[label]
                dog[field] = parse(value)

    history = parse_status_history(raw.get("table") or "")
    dates = {
        s: [h["date"] for h in history if h["status"] == s] for s in STATUSES.values()
    }
    dog["listed_date"] = min(dates["looking_for_owner"], default=None)
    dog["adopted_date"] = max(dates["found_owner"], default=None)
    dog["status_history"] = history

    dog["description"] = raw.get("description")
    dog["image_urls"] = raw.get("downloaded_urls", [])
    return dog


def clean_file(raw_path: Path, clean_path: Path) -> list[dict]:
    raw_dogs = json.loads(raw_path.read_text(encoding="utf-8"))
    dogs = [clean_dog(raw) for raw in raw_dogs]
    clean_path.write_text(
        json.dumps(dogs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    logger.info("Wrote %d dogs to %s", len(dogs), clean_path)
    return dogs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    clean_file(
        args.data_dir / "dogs_data_raw.json", args.data_dir / "dogs_data_clean.json"
    )


if __name__ == "__main__":
    main()
