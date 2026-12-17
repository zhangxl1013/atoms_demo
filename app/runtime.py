"""Process-wide singletons (storage instance). Kept out of main.py to avoid
circular imports between main and routes."""
import os
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
_storage = None


def get_storage():
    global _storage
    if _storage is None:
        from app.storage import Storage

        # Serverless (Vercel): the deployment dir is read-only; /tmp is the
        # only writable location (ephemeral per function instance). Local runs
        # keep the project-relative data/ dir (persistent SQLite).
        data_dir = Path("/tmp/atoms_data") if _is_serverless() else DATA_DIR
        data_dir.mkdir(parents=True, exist_ok=True)
        _storage = Storage(data_dir / "apps.db")
    return _storage


def _is_serverless() -> bool:
    return os.environ.get("VERCEL") == "1"
