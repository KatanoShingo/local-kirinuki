from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    override = os.environ.get("KIRINUKI_DATA_DIR")
    path = Path(override) if override else ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "kirinuki.db"


def work_dir() -> Path:
    path = data_dir() / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_dir() -> Path:
    path = data_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


HOST = "127.0.0.1"
PORT = 8765
CHAT_DELAY_SEC = 8.0
PREVIEW_LEAD_SEC = 15.0
MAX_UTTERANCE_REWIND_SEC = 20.0
