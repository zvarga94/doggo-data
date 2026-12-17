from pathlib import Path

# <repo>/data — where the scraper writes and the cleaner reads.
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
