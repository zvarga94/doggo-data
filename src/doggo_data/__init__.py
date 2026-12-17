from pathlib import Path

# <repo>/data — the SQLite database and downloaded photos live here.
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DB_PATH = DATA_DIR / "dogs.db"
