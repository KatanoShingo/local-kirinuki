from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from app.config import ROOT
from app.highlights import (
    align_highlight_starts,
    chat_timeline,
    is_reaction,
    search_chat,
    search_comments,
    search_transcript,
    split_queries,
)
from app.sources import analysis_watch_url
from app.storage import Storage
from app.timeutil import format_timestamp

MAX_LIST = 100
MAX_HITS = 50
MAX_RANGE_SEC = 600.0
MAX_CHAT = 200
MAX_BINS = 240
SEARCH_LEAD_SEC = 8.0
WATCH_LEAD_SEC = 15.0
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

mcp = MCPServer(
    "midokoro-checker",
    instructions=(
        "見どころチェッカーの解析結果を読む道具です。まず list_analyses で配信を選び、"
        "話題を探すときは search、前後の流れを見るときは get_range を使ってください。"
        "答えには get_watch_url か各結果の watch_url を付けてください。"
    ),
)


def _db_file() -> Path:
    override = os.environ.get("KIRINUKI_DATA_DIR")
    return (Path(override) if override else ROOT / "data") / "kirinuki.db"


def _store() -> Storage:
    try:
        return Storage(_db_file(), readonly=True)
    except FileNotFoundError as exc:
        raise ToolError("解析結果がまだありません。先に見どころチェッカーで解析してください。") from exc


def _analysis(video_id: str) -> dict[str, Any]:
    payload = _store().get_analysis(video_id)
    if not payload:
        raise ToolError("その配信の解析結果がありません。list_analyses で一覧を確認してください。")
    return payload


def _stamp(seconds: float | None) -> dict[str, Any]:
    if seconds is None:
        return {"start": None, "label": "時刻なし"}
    return {"start": round(float(seconds), 2), "label": format_timestamp(float(seconds))}


@mcp.tool(annotations=READ_ONLY)
def list_analyses() -> dict[str, Any]:
    """解析済みの配信の一覧を新しい順に返す。"""
    rows = _store().list_analyses()[:MAX_LIST]
    return {
        "analyses": [
            {
                "video_id": row["video_id"],
                "platform": row.get("platform") or "youtube",
                "title": row["title"],
                "duration": row["duration"],
                "duration_label": format_timestamp(float(row["duration"] or 0)),
                "streamed_at": row.get("streamed_at"),
                "channel": row.get("channel"),
                "updated_at": row["updated_at"],
                "sources": {
                    key: (row["source_status"].get(key) or {}).get("status") == "ok"
                    for key in ("transcript", "chat", "comments")
                },
            }
            for row in rows
        ]
    }


@mcp.tool(annotations=READ_ONLY)
def search(
    video_id: str,
    query: str,
    scope: Literal["all", "transcript", "comments", "chat"] = "all",
) -> dict[str, Any]:
    """文字起こし・コメント欄・チャットからキーワードを探す。複数のキーワードはカンマで区切る。"""
    payload = _analysis(video_id)
    queries = split_queries(query)
    if not queries:
        raise ToolError("探すキーワードを入れてください。")
    hits: list[dict[str, Any]] = []
    note = ""
    if scope in {"all", "transcript"}:
        hits.extend(search_transcript(payload["transcript"], queries))
    if scope in {"all", "comments"}:
        records = payload.get("comment_texts") or [
            {"text": item["text"], "timestamps": [item["t"]]} for item in payload.get("comments") or []
        ]
        if not payload.get("comment_texts"):
            note = "コメント欄全体は保存されていないため、時刻付きコメントだけを探しました。"
        hits.extend(search_comments(records, queries))
    if scope in {"all", "chat"}:
        hits.extend(search_chat(payload.get("chat") or [], queries))
    results = []
    for hit in hits[:MAX_HITS]:
        start = hit.get("start")
        results.append(
            {
                "source": hit["source"],
                **_stamp(start),
                "text": hit["text"],
                "queries": hit["queries"],
                "watch_url": analysis_watch_url(
                    video_id,
                    max(0.0, start - SEARCH_LEAD_SEC) if start is not None else None,
                    platform=payload.get("platform"),
                ),
            }
        )
    return {"hits": results, "total": len(hits), "truncated": len(hits) > MAX_HITS, "note": note}


@mcp.tool(annotations=READ_ONLY)
def get_highlights(video_id: str) -> dict[str, Any]:
    """解析で見つかった見どころ候補を、理由と再生リンク付きで返す。"""
    payload = _analysis(video_id)
    highlights = align_highlight_starts(payload.get("highlights") or [], payload.get("transcript") or [])
    return {
        "highlights": [
            {
                "rank": item.get("rank"),
                "peak": item.get("peak"),
                **_stamp(item.get("start")),
                "reasons": item.get("reasons") or [],
                "watch_url": analysis_watch_url(video_id, item.get("start"), platform=payload.get("platform")),
            }
            for item in highlights
        ]
    }


@mcp.tool(annotations=READ_ONLY)
def get_watch_url(video_id: str, seconds: float) -> dict[str, Any]:
    """指定した秒数の15秒前から開く視聴リンクを返す。"""
    payload = _analysis(video_id)
    start = max(0.0, float(seconds) - WATCH_LEAD_SEC)
    return {"watch_url": analysis_watch_url(video_id, start, platform=payload.get("platform")), **_stamp(start)}


@mcp.tool(annotations=READ_ONLY)
def get_range(video_id: str, start: float, end: float) -> dict[str, Any]:
    """指定した時間帯（最大10分）の文字起こし、チャット、コメントを返す。"""
    if end <= start:
        raise ToolError("end は start より後にしてください。")
    if end - start > MAX_RANGE_SEC:
        raise ToolError("一度に見られるのは10分までです。10分以内に分けて呼んでください。")
    payload = _analysis(video_id)
    chat = [item for item in payload.get("chat") or [] if start <= float(item["t"]) <= end]
    truncated = len(chat) > MAX_CHAT
    comments = [
        {"text": record["text"], "timestamps": record.get("timestamps") or []}
        for record in payload.get("comment_texts") or []
        if any(start <= float(stamp) <= end for stamp in record.get("timestamps") or [])
    ]
    if not payload.get("comment_texts"):
        comments = [
            {"text": item["text"], "timestamps": [item["t"]]}
            for item in payload.get("comments") or []
            if start <= float(item["t"]) <= end
        ]
    return {
        "start": start,
        "end": end,
        "transcript": [
            {**_stamp(item["start"]), "end": item["end"], "text": item["text"]}
            for item in payload.get("transcript") or []
            if float(item["end"]) >= start and float(item["start"]) <= end
        ],
        "chat": [] if truncated else [{"t": item["t"], "label": format_timestamp(float(item["t"])), "text": item["text"]} for item in chat],
        "chat_count": len(chat),
        "reaction_count": sum(is_reaction(str(item.get("text") or "")) for item in chat),
        "chat_truncated": truncated,
        "comments": comments,
    }


@mcp.tool(annotations=READ_ONLY)
def get_chat_activity(video_id: str, interval_sec: int | None = None) -> dict[str, Any]:
    """チャットの件数と反応の数を、指定した秒数ごと（省略時は自動）に返す。"""
    if interval_sec is not None and interval_sec < 1:
        raise ToolError("interval_sec は1以上にしてください。")
    payload = _analysis(video_id)
    timeline = chat_timeline(payload.get("chat") or [], payload.get("duration"), interval_sec)
    if len(timeline["bins"]) > MAX_BINS:
        raise ToolError("区間が多すぎます。interval_sec を大きくしてください。")
    return {
        "interval_sec": timeline["bin_sec"],
        "bins": [{**item, "label": format_timestamp(item["t"])} for item in timeline["bins"]],
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
