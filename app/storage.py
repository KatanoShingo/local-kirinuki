from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path: str | Path, readonly: bool = False):
        self.path = Path(path)
        self.readonly = readonly
        if readonly:
            if not self.path.exists():
                raise FileNotFoundError(self.path)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        if self.readonly:
            conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    video_id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT,
                    duration REAL,
                    created_at TEXT,
                    updated_at TEXT,
                    status TEXT,
                    source_status TEXT,
                    model_info TEXT,
                    highlights TEXT
                );
                CREATE TABLE IF NOT EXISTS transcripts (
                    video_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    start REAL NOT NULL,
                    end REAL NOT NULL,
                    text TEXT NOT NULL,
                    PRIMARY KEY (video_id, idx)
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    video_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    t REAL NOT NULL,
                    text TEXT NOT NULL,
                    kind TEXT,
                    amount TEXT,
                    PRIMARY KEY (video_id, idx)
                );
                CREATE TABLE IF NOT EXISTS comment_mentions (
                    video_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    t REAL NOT NULL,
                    text TEXT NOT NULL,
                    PRIMARY KEY (video_id, idx)
                );
                CREATE TABLE IF NOT EXISTS comment_texts (
                    video_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    timestamps TEXT NOT NULL,
                    PRIMARY KEY (video_id, idx)
                );
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_messages)")}
            for column in ("kind", "amount"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE chat_messages ADD COLUMN {column} TEXT")
            analysis_columns = {row["name"] for row in conn.execute("PRAGMA table_info(analyses)")}
            if "superchat_checked" not in analysis_columns:
                conn.execute("ALTER TABLE analyses ADD COLUMN superchat_checked INTEGER NOT NULL DEFAULT 0")
            if "platform" not in analysis_columns:
                conn.execute("ALTER TABLE analyses ADD COLUMN platform TEXT NOT NULL DEFAULT 'youtube'")
            if "streamed_at" not in analysis_columns:
                conn.execute("ALTER TABLE analyses ADD COLUMN streamed_at TEXT")
            if "channel" not in analysis_columns:
                conn.execute("ALTER TABLE analyses ADD COLUMN channel TEXT")

    def save_analysis(self, payload: dict[str, Any]) -> None:
        video_id = payload["video_id"]
        now = _now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM analyses WHERE video_id = ?",
                (video_id,),
            ).fetchone()
            created = existing["created_at"] if existing else now
            conn.execute("DELETE FROM transcripts WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM chat_messages WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM comment_mentions WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM comment_texts WHERE video_id = ?", (video_id,))
            conn.execute(
                """
                INSERT OR REPLACE INTO analyses (
                    video_id, url, title, duration, created_at, updated_at,
                    status, source_status, model_info, highlights, superchat_checked, platform, streamed_at, channel
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video_id,
                    payload.get("url") or "",
                    payload.get("title") or video_id,
                    payload.get("duration"),
                    created,
                    now,
                    payload.get("status") or "done",
                    json.dumps(payload.get("source_status") or {}, ensure_ascii=False),
                    payload.get("model_info") or "",
                    json.dumps(payload.get("highlights") or [], ensure_ascii=False),
                    1 if payload.get("superchat_checked") else 0,
                    payload.get("platform") or "youtube",
                    payload.get("streamed_at"),
                    payload.get("channel"),
                ),
            )
            for idx, segment in enumerate(payload.get("transcript") or []):
                conn.execute(
                    "INSERT INTO transcripts (video_id, idx, start, end, text) VALUES (?, ?, ?, ?, ?)",
                    (video_id, idx, float(segment["start"]), float(segment["end"]), str(segment.get("text") or "")),
                )
            for idx, message in enumerate(payload.get("chat") or []):
                conn.execute(
                    "INSERT INTO chat_messages (video_id, idx, t, text, kind, amount) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        video_id,
                        idx,
                        float(message["t"]),
                        str(message.get("text") or ""),
                        message.get("kind"),
                        message.get("amount"),
                    ),
                )
            for idx, mention in enumerate(payload.get("comments") or []):
                conn.execute(
                    "INSERT INTO comment_mentions (video_id, idx, t, text) VALUES (?, ?, ?, ?)",
                    (video_id, idx, float(mention["t"]), str(mention.get("text") or "")),
                )
            for idx, record in enumerate(payload.get("comment_texts") or []):
                conn.execute(
                    "INSERT INTO comment_texts (video_id, idx, text, timestamps) VALUES (?, ?, ?, ?)",
                    (
                        video_id,
                        idx,
                        str(record.get("text") or ""),
                        json.dumps(record.get("timestamps") or [], ensure_ascii=False),
                    ),
                )

    def get_analysis(self, video_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM analyses WHERE video_id = ?", (video_id,)).fetchone()
            if not row:
                return None
            transcript = [
                {"start": item["start"], "end": item["end"], "text": item["text"]}
                for item in conn.execute(
                    "SELECT start, end, text FROM transcripts WHERE video_id = ? ORDER BY idx",
                    (video_id,),
                )
            ]
            chat = []
            for item in conn.execute(
                "SELECT t, text, kind, amount FROM chat_messages WHERE video_id = ? ORDER BY idx",
                (video_id,),
            ):
                message: dict[str, Any] = {"t": item["t"], "text": item["text"]}
                if item["kind"] == "superchat":
                    message["kind"] = "superchat"
                    message["amount"] = item["amount"] or ""
                chat.append(message)
            comments = [
                {"t": item["t"], "text": item["text"]}
                for item in conn.execute(
                    "SELECT t, text FROM comment_mentions WHERE video_id = ? ORDER BY idx",
                    (video_id,),
                )
            ]
            comment_texts = [
                {"text": item["text"], "timestamps": json.loads(item["timestamps"] or "[]")}
                for item in conn.execute(
                    "SELECT text, timestamps FROM comment_texts WHERE video_id = ? ORDER BY idx",
                    (video_id,),
                )
            ]
        return {
            "video_id": row["video_id"],
            "platform": row["platform"] if "platform" in row.keys() and row["platform"] else "youtube",
            "url": row["url"],
            "title": row["title"],
            "duration": row["duration"],
            "streamed_at": row["streamed_at"] if "streamed_at" in row.keys() else None,
            "channel": row["channel"] if "channel" in row.keys() else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "status": row["status"],
            "source_status": json.loads(row["source_status"] or "{}"),
            "model_info": row["model_info"],
            "highlights": json.loads(row["highlights"] or "[]"),
            "superchat_checked": bool(row["superchat_checked"]),
            "transcript": transcript,
            "chat": chat,
            "comments": comments,
            "comment_texts": comment_texts,
        }

    def list_analyses(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analyses ORDER BY updated_at DESC"
            ).fetchall()
        return [
            {
                "video_id": row["video_id"],
                "platform": row["platform"] if "platform" in row.keys() and row["platform"] else "youtube",
                "url": row["url"],
                "title": row["title"],
                "duration": row["duration"],
                "streamed_at": row["streamed_at"] if "streamed_at" in row.keys() else None,
                "channel": row["channel"] if "channel" in row.keys() else None,
                "updated_at": row["updated_at"],
                "status": row["status"],
                "source_status": json.loads(row["source_status"] or "{}"),
            }
            for row in rows
        ]

    def set_streamed_at(self, video_id: str, streamed_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE analyses SET streamed_at = ? WHERE video_id = ?",
                (streamed_at, video_id),
            )

    def set_channel(self, video_id: str, channel: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE analyses SET channel = ? WHERE video_id = ?",
                (channel, video_id),
            )

    def delete_analysis(self, video_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM transcripts WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM chat_messages WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM comment_mentions WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM comment_texts WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM analyses WHERE video_id = ?", (video_id,))
