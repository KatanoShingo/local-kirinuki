from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from app.errors import AnalysisCancelled

TWITCH_HOSTS = {
    "twitch.tv",
    "www.twitch.tv",
    "m.twitch.tv",
    "go.twitch.tv",
    "player.twitch.tv",
}
VOD_ID_RE = re.compile(r"^\d+$")
STORAGE_PREFIX = "twitch-"
GQL_URL = "https://gql.twitch.tv/gql"
GQL_CLIENT_IDS = (
    "ue6666qo983tsx6so1t0vnawi233wa",
    "kd1unb4b3q4t58fwlpcbzcbnm76a8fp",
)
GQL_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
CHEER_RE = re.compile(r"(?:^|\s)(?:cheer|Cheer|CHEER)(\d+)\b")

ProgressFn = Callable[..., None]


def twitch_storage_id(vod_id: str) -> str:
    return f"{STORAGE_PREFIX}{vod_id}"


def is_twitch_storage_id(video_id: str) -> bool:
    return str(video_id or "").startswith(STORAGE_PREFIX)


def twitch_vod_id(video_id: str) -> str:
    raw = str(video_id or "")
    if raw.startswith(STORAGE_PREFIX):
        raw = raw[len(STORAGE_PREFIX) :]
    if raw.startswith("v") and raw[1:].isdigit():
        raw = raw[1:]
    return raw


def extract_twitch_vod_id(url: str) -> str:
    raw = (url or "").strip()
    if VOD_ID_RE.fullmatch(raw):
        return raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host not in TWITCH_HOSTS:
        raise ValueError("TwitchのアーカイブURLを入力してください")
    query_id = parse_qs(parsed.query).get("video", [""])[0]
    if query_id.startswith("v") and query_id[1:].isdigit():
        return query_id[1:]
    if VOD_ID_RE.fullmatch(query_id):
        return query_id
    parts = [part for part in parsed.path.split("/") if part]
    if "clip" in parts or (parts and parts[-1] == "clip"):
        raise ValueError("クリップではなく、終了した配信アーカイブのURLを指定してください")
    if len(parts) >= 2 and parts[0] == "videos" and VOD_ID_RE.fullmatch(parts[1]):
        return parts[1]
    if len(parts) >= 3 and parts[1] in {"v", "video"} and VOD_ID_RE.fullmatch(parts[2]):
        return parts[2]
    if parts and parts[0] not in {"videos"} and len(parts) == 1:
        raise ValueError("配信中のチャンネルではなく、終了したアーカイブのURLを指定してください")
    raise ValueError("TwitchのアーカイブIDを読み取れませんでした")


def format_twitch_offset(seconds: float | None) -> str:
    total = max(0, int(seconds or 0))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return "".join(parts)


def twitch_watch_url(vod_id: str, start_seconds: float | None = None) -> str:
    url = f"https://www.twitch.tv/videos/{twitch_vod_id(vod_id)}"
    if start_seconds is None:
        return url
    return f"{url}?t={format_twitch_offset(start_seconds)}"


def _notify(progress: ProgressFn | None, stage: str, message: str) -> None:
    if progress:
        progress(stage, message)


def _comment_text(node: dict[str, Any]) -> str:
    message = node.get("message") if isinstance(node.get("message"), dict) else {}
    fragments = message.get("fragments") if isinstance(message, dict) else None
    if isinstance(fragments, list):
        text = "".join(str(item.get("text") or "") for item in fragments if isinstance(item, dict))
        if text.strip():
            return text.strip()
    body = message.get("body") if isinstance(message, dict) else None
    return str(body or node.get("text") or "").strip()


def _bits_amount(node: dict[str, Any], text: str) -> int:
    message = node.get("message") if isinstance(node.get("message"), dict) else {}
    for source in (node, message):
        if not isinstance(source, dict):
            continue
        for key in ("bits", "bitsAmount", "bits_amount"):
            value = source.get(key)
            if value in (None, "", 0, "0"):
                continue
            try:
                amount = int(value)
            except (TypeError, ValueError):
                continue
            if amount > 0:
                return amount
    matches = [int(item) for item in CHEER_RE.findall(text)]
    return sum(matches)


def parse_twitch_comments(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        comment_id = str(node.get("id") or "")
        if comment_id:
            if comment_id in seen:
                continue
            seen.add(comment_id)
        offset = node.get("contentOffsetSeconds")
        if offset is None:
            continue
        text = _comment_text(node)
        if not text:
            continue
        item: dict[str, Any] = {"t": float(offset), "text": text}
        bits = _bits_amount(node, text)
        if bits:
            item["kind"] = "superchat"
            item["amount"] = f"{bits} bits"
        messages.append(item)
    messages.sort(key=lambda item: item["t"])
    return messages


def _gql_page(vod_id: str, offset: int, client_id: str) -> dict[str, Any]:
    payload = [
        {
            "operationName": "VideoCommentsByOffsetOrCursor",
            "variables": {"videoID": vod_id, "contentOffsetSeconds": offset},
            "extensions": {"persistedQuery": {"version": 1, "sha256Hash": GQL_HASH}},
        }
    ]
    request = urllib.request.Request(
        GQL_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Client-ID": client_id,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.loads(response.read().decode("utf-8"))
    if isinstance(body, list):
        body = body[0] if body else {}
    if not isinstance(body, dict):
        raise RuntimeError("チャットの応答を読めませんでした")
    if body.get("errors"):
        raise RuntimeError(str(body["errors"][0].get("message") or body["errors"]))
    return body


def fetch_twitch_chat(
    vod_id: str,
    work_dir: Path,
    progress: ProgressFn | None = None,
) -> SourceResult:
    native_id = twitch_vod_id(vod_id)
    _notify(progress, "chat", "チャットリプレイを取得しています")
    work_dir.mkdir(parents=True, exist_ok=True)
    nodes: list[dict[str, Any]] = []
    last_error: Exception | None = None
    for client_id in GQL_CLIENT_IDS:
        nodes = []
        offset = 0
        seen_offsets: set[int] = set()
        try:
            while True:
                _notify(progress, "chat", "チャットリプレイを取得しています")
                page = _gql_page(native_id, offset, client_id)
                video = ((page.get("data") or {}).get("video")) if isinstance(page.get("data"), dict) else None
                comments = (video or {}).get("comments") if isinstance(video, dict) else None
                if comments is None:
                    break
                edges = comments.get("edges") if isinstance(comments, dict) else None
                if not edges:
                    break
                page_nodes = []
                last_offset = offset
                for edge in edges:
                    node = edge.get("node") if isinstance(edge, dict) else None
                    if isinstance(node, dict):
                        page_nodes.append(node)
                        stamp = node.get("contentOffsetSeconds")
                        if stamp is not None:
                            last_offset = max(last_offset, int(stamp))
                nodes.extend(page_nodes)
                has_next = bool(((comments.get("pageInfo") or {}) if isinstance(comments, dict) else {}).get("hasNextPage"))
                next_offset = last_offset + 1 if last_offset >= offset else offset + 1
                if not has_next or next_offset in seen_offsets or next_offset <= offset:
                    break
                seen_offsets.add(offset)
                offset = next_offset
            last_error = None
            break
        except AnalysisCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    from app.sources import SourceResult, describe_fetch_error

    if last_error and not nodes:
        return SourceResult(status="failed", detail=describe_fetch_error("チャット", last_error))
    items = parse_twitch_comments(nodes)
    path = work_dir / "chat.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    if not items:
        return SourceResult(status="failed", detail="チャットリプレイが見つかりませんでした")
    return SourceResult(status="ok", items=items, path=str(path), detail=f"チャット {len(items)} 件")
