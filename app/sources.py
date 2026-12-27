from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from app.errors import AnalysisCancelled
from app.timeutil import extract_comment_timestamps
from app.twitch import (
    extract_twitch_vod_id,
    fetch_twitch_chat,
    is_twitch_storage_id,
    twitch_storage_id,
    twitch_vod_id,
    twitch_watch_url,
)

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}
CHAT_RENDERERS = (
    "liveChatTextMessageRenderer",
    "liveChatPaidMessageRenderer",
    "liveChatPaidStickerRenderer",
    "liveChatMembershipItemRenderer",
)
PAID_RENDERERS = {"liveChatPaidMessageRenderer", "liveChatPaidStickerRenderer"}

ProgressFn = Callable[..., None]


@dataclass
class SourceResult:
    status: str
    detail: str = ""
    path: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)

    def as_status(self) -> dict[str, str]:
        payload = {"status": self.status}
        if self.detail:
            payload["detail"] = self.detail
        return payload


def extract_video_id(url: str) -> str:
    raw = (url or "").strip()
    if VIDEO_ID_RE.fullmatch(raw):
        return raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise ValueError("YouTubeのURLを入力してください")
    if host.endswith("youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
    else:
        query_id = parse_qs(parsed.query).get("v", [""])[0]
        parts = [part for part in parsed.path.split("/") if part]
        candidate = query_id
        if not candidate and parts:
            if parts[0] in {"live", "embed", "shorts", "v"} and len(parts) > 1:
                candidate = parts[1]
            elif VIDEO_ID_RE.fullmatch(parts[-1]):
                candidate = parts[-1]
    if not VIDEO_ID_RE.fullmatch(candidate or ""):
        raise ValueError("YouTubeの動画IDを読み取れませんでした")
    return candidate


def youtube_watch_url(video_id: str, start_seconds: float | None = None) -> str:
    url = f"https://www.youtube.com/watch?v={video_id}"
    if start_seconds is None:
        return url
    return f"{url}&t={max(0, int(start_seconds))}s"


def normalize_platform(platform: str | None) -> str:
    value = (platform or "youtube").strip().lower()
    if value not in {"youtube", "twitch"}:
        raise ValueError("サービスは YouTube か Twitch を選んでください")
    return value


def detect_platform_from_url(url: str) -> str | None:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host in YOUTUBE_HOSTS:
        return "youtube"
    if host.endswith("twitch.tv"):
        return "twitch"
    return None


def resolve_target(url: str, platform: str | None = None) -> dict[str, str]:
    chosen = normalize_platform(platform)
    detected = detect_platform_from_url(url)
    if detected and detected != chosen:
        raise ValueError("選択したサービスとURLが一致しません")
    if chosen == "twitch":
        vod_id = extract_twitch_vod_id(url)
        return {
            "platform": "twitch",
            "video_id": twitch_storage_id(vod_id),
            "native_id": vod_id,
            "url": twitch_watch_url(vod_id),
        }
    video_id = extract_video_id(url)
    return {
        "platform": "youtube",
        "video_id": video_id,
        "native_id": video_id,
        "url": youtube_watch_url(video_id),
    }


def analysis_watch_url(
    video_id: str,
    start_seconds: float | None = None,
    platform: str | None = None,
) -> str:
    chosen = platform or ("twitch" if is_twitch_storage_id(video_id) else "youtube")
    if chosen == "twitch":
        return twitch_watch_url(twitch_vod_id(video_id), start_seconds)
    return youtube_watch_url(video_id, start_seconds)


def _runs_text(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    if message.get("simpleText"):
        return str(message["simpleText"])
    parts: list[str] = []
    for run in message.get("runs") or []:
        if not isinstance(run, dict):
            continue
        if run.get("text"):
            parts.append(str(run["text"]))
            continue
        emoji = run.get("emoji") or {}
        shortcuts = emoji.get("shortcuts") or []
        if shortcuts:
            parts.append(str(shortcuts[0]))
        elif emoji.get("emojiId"):
            parts.append(str(emoji["emojiId"]))
    return "".join(parts)


def _chat_offset_seconds(line: dict[str, Any]) -> float | None:
    replay = line.get("replayChatItemAction") or {}
    raw = replay.get("videoOffsetTimeMsec")
    if raw is None:
        raw = line.get("videoOffsetTimeMsec")
    if raw is None:
        return None
    try:
        return max(0.0, int(raw) / 1000.0)
    except (TypeError, ValueError):
        return None


def parse_chat_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in lines:
        offset = _chat_offset_seconds(line)
        if offset is None:
            continue
        actions = ((line.get("replayChatItemAction") or {}).get("actions")) or line.get("actions") or []
        for action in actions:
            container = action.get("addChatItemAction") if isinstance(action, dict) else None
            item = (container or {}).get("item") if isinstance(container, dict) else None
            if not isinstance(item, dict):
                continue
            for renderer_name in CHAT_RENDERERS:
                renderer = item.get(renderer_name)
                if not isinstance(renderer, dict):
                    continue
                text = _runs_text(renderer.get("message"))
                if not text and renderer_name == "liveChatPaidStickerRenderer":
                    text = "スタンプ"
                if not text and renderer_name == "liveChatPaidMessageRenderer":
                    text = "スーパーチャット"
                if not text:
                    continue
                message: dict[str, Any] = {"t": offset, "text": text}
                if renderer_name in PAID_RENDERERS:
                    message["kind"] = "superchat"
                    message["amount"] = _runs_text(renderer.get("purchaseAmountText"))
                messages.append(message)
    messages.sort(key=lambda item: item["t"])
    return messages


def load_chat_file(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    raw = file_path.read_text(encoding="utf-8")
    stripped = raw.strip()
    if not stripped:
        return []
    if stripped[0] == "[":
        payload = json.loads(stripped)
        if payload and isinstance(payload[0], dict) and "t" in payload[0] and "text" in payload[0]:
            loaded = []
            for item in payload:
                message: dict[str, Any] = {"t": float(item["t"]), "text": str(item["text"])}
                if item.get("kind") == "superchat":
                    message["kind"] = "superchat"
                    message["amount"] = str(item.get("amount") or "")
                loaded.append(message)
            return loaded
        return parse_chat_lines(payload)
    lines = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        lines.append(json.loads(line))
    return parse_chat_lines(lines)


def _comment_entries(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        comments = payload.get("comments")
        if isinstance(comments, list):
            return [item for item in comments if isinstance(item, dict)]
    return []


def parse_comment_records(payload: Any, duration: float | None = None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for comment in _comment_entries(payload):
        text = str(comment.get("text") or "").strip()
        if not text:
            continue
        stamps = []
        for stamp in extract_comment_timestamps(text):
            if stamp < 0:
                continue
            if duration is not None and stamp > float(duration) + 1:
                continue
            stamps.append(stamp)
        records.append({"text": text, "timestamps": stamps})
    return records


def mentions_from_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mentions: list[dict[str, Any]] = []
    for record in records:
        text = str(record.get("text") or "")
        stamps = record.get("timestamps")
        if stamps is None and record.get("t") is not None:
            stamps = [float(record["t"])]
        for stamp in stamps or []:
            mentions.append({"t": float(stamp), "text": text})
    mentions.sort(key=lambda item: item["t"])
    return mentions


def parse_comment_mentions(payload: Any, duration: float | None = None) -> list[dict[str, Any]]:
    return mentions_from_records(parse_comment_records(payload, duration=duration))


def load_comment_records(path: str | Path, duration: float | None = None) -> list[dict[str, Any]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        first = payload[0]
        if "timestamps" in first or ("text" in first and "t" not in first):
            records = []
            for item in payload:
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                stamps = [float(stamp) for stamp in item.get("timestamps") or []]
                if duration is not None:
                    stamps = [stamp for stamp in stamps if stamp <= float(duration) + 1]
                records.append({"text": text, "timestamps": stamps})
            return records
        if "t" in first:
            grouped: dict[str, list[float]] = {}
            for item in payload:
                stamp = float(item["t"])
                if duration is not None and stamp > float(duration) + 1:
                    continue
                text = str(item.get("text") or "")
                grouped.setdefault(text, []).append(stamp)
            return [{"text": text, "timestamps": stamps} for text, stamps in grouped.items()]
    return parse_comment_records(payload, duration=duration)


def load_comments_file(path: str | Path, duration: float | None = None) -> list[dict[str, Any]]:
    return mentions_from_records(load_comment_records(path, duration=duration))


def merge_source_results(
    fetched: dict[str, SourceResult],
    uploaded: dict[str, SourceResult] | None = None,
) -> dict[str, SourceResult]:
    merged = dict(fetched)
    for key, result in (uploaded or {}).items():
        if result.status == "ok":
            merged[key] = result
    return merged


BOT_CHECK_MARKERS = ("confirm you're not a bot", "confirm you’re not a bot", "Sign in to confirm")


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m|\[(?:\d{1,2};)*\d{1,2}m")
AUDIO_FORBIDDEN_CLIENTS = (
    None,
    None,
    ["default", "-visionos"],
)


def _plain_error(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text).strip()


def _is_forbidden(exc: Exception) -> bool:
    text = _plain_error(str(exc))
    return "HTTP Error 403" in text or "403: Forbidden" in text


def describe_fetch_error(label: str, exc: Exception) -> str:
    text = _plain_error(str(exc))
    if any(marker in text for marker in BOT_CHECK_MARKERS):
        return (
            f"{label}を取得できませんでした。YouTubeにボットと判定され、一時的にブロックされています。"
            "短時間に何度も取得すると起きます。しばらく（数十分〜数時間）待ってから再試行してください。"
        )
    if _is_forbidden(exc):
        return (
            f"{label}を取得できませんでした。YouTubeが配信を拒否しました (HTTP 403)。"
            "少し待ってから再取得してください。"
        )
    return f"{label}を取得できませんでした: {text}"


def _ydl_base(work_dir: Path) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "ignoreconfig": True,
        "js_runtimes": {"node": {}},
        "outtmpl": str(work_dir / "%(id)s.%(ext)s"),
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
    }
    return opts


def _notify(progress: ProgressFn | None, stage: str, message: str) -> None:
    if progress:
        progress(stage, message)


def _cancel_hook(progress: ProgressFn | None, stage: str, message: str):
    def hook(_status: dict[str, Any]) -> None:
        _notify(progress, stage, message)

    return hook


def stream_date_from_info(info: dict[str, Any] | None) -> str | None:
    payload = info or {}
    for key in ("release_timestamp", "timestamp"):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d")
        except (OSError, OverflowError, TypeError, ValueError):
            continue
    for key in ("release_date", "upload_date"):
        raw = str(payload.get(key) or "")
        if len(raw) == 8 and raw.isdigit():
            return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    return None


def channel_name_from_info(info: dict[str, Any] | None) -> str | None:
    payload = info or {}
    for key in ("channel", "uploader"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    return None


def fetch_metadata(video_id: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    url = analysis_watch_url(video_id)
    opts = _ydl_base(Path("."))
    opts["skip_download"] = True
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    live_status = info.get("live_status")
    if info.get("is_live") is True:
        live_status = "is_live"
    return {
        "title": info.get("title") or video_id,
        "duration": float(info.get("duration") or 0) or None,
        "live_status": live_status,
        "streamed_at": stream_date_from_info(info),
        "channel": channel_name_from_info(info),
    }


def _audio_files(work_dir: Path) -> list[Path]:
    return [path for path in work_dir.glob("audio.*") if path.suffix.lower() not in {".json", ".part"}]


def _clear_audio_files(work_dir: Path) -> None:
    for path in work_dir.glob("audio.*"):
        if path.is_file():
            path.unlink(missing_ok=True)


def fetch_audio(video_id: str, work_dir: Path, progress: ProgressFn | None = None) -> SourceResult:
    from yt_dlp import YoutubeDL

    _notify(progress, "audio", "音声を取得しています")
    work_dir.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for player_client in AUDIO_FORBIDDEN_CLIENTS:
        _clear_audio_files(work_dir)
        opts = _ydl_base(work_dir)
        opts.update(
            {
                "format": "bestaudio/best",
                "outtmpl": str(work_dir / "audio.%(ext)s"),
                "progress_hooks": [_cancel_hook(progress, "audio", "音声を取得しています")],
            }
        )
        if player_client:
            opts["extractor_args"] = {"youtube": {"player_client": player_client}}
            _notify(progress, "audio", "別の取得方法で音声を取り直しています")
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([analysis_watch_url(video_id)])
        except AnalysisCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if not _is_forbidden(exc):
                return SourceResult(status="failed", detail=describe_fetch_error("音声", exc))
            continue
        files = _audio_files(work_dir)
        if not files:
            return SourceResult(status="failed", detail="音声ファイルが見つかりませんでした")
        return SourceResult(status="ok", path=str(files[0]), detail="音声を取得しました")
    return SourceResult(
        status="failed",
        detail=describe_fetch_error("音声", last_error or Exception("HTTP Error 403: Forbidden")),
    )


def fetch_chat(video_id: str, work_dir: Path, progress: ProgressFn | None = None) -> SourceResult:
    if is_twitch_storage_id(video_id):
        return fetch_twitch_chat(video_id, work_dir, progress)
    from yt_dlp import YoutubeDL

    _notify(progress, "chat", "チャットリプレイを取得しています")
    work_dir.mkdir(parents=True, exist_ok=True)
    opts = _ydl_base(work_dir)
    opts.update(
        {
            "skip_download": True,
            "writesubtitles": True,
            "subtitleslangs": ["live_chat"],
            "outtmpl": str(work_dir / "chat.%(ext)s"),
            "progress_hooks": [_cancel_hook(progress, "chat", "チャットリプレイを取得しています")],
        }
    )
    try:
        with YoutubeDL(opts) as ydl:
            ydl.download([youtube_watch_url(video_id)])
    except AnalysisCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        return SourceResult(status="failed", detail=describe_fetch_error("チャット", exc))
    files = list(work_dir.glob("*.live_chat.json")) + list(work_dir.glob("chat*.json"))
    files = [path for path in files if path.is_file()]
    if not files:
        return SourceResult(status="failed", detail="チャットリプレイが見つかりませんでした")
    try:
        items = load_chat_file(files[0])
    except Exception as exc:  # noqa: BLE001
        return SourceResult(status="failed", detail=f"チャットを読めませんでした: {exc}")
    return SourceResult(status="ok", items=items, path=str(files[0]), detail=f"チャット {len(items)} 件")


def fetch_comments(
    video_id: str,
    work_dir: Path,
    duration: float | None = None,
    progress: ProgressFn | None = None,
) -> SourceResult:
    if is_twitch_storage_id(video_id):
        return SourceResult(status="skipped", detail="Twitchではコメント欄を使いません")
    from yt_dlp import YoutubeDL

    _notify(progress, "comments", "通常コメントを取得しています")
    work_dir.mkdir(parents=True, exist_ok=True)
    opts = _ydl_base(work_dir)
    opts.update(
        {
            "skip_download": True,
            "getcomments": True,
            "writeinfojson": True,
            "extractor_args": {"youtube": {"max_comments": ["3000", "3000", "500", "5", "2"]}},
            "outtmpl": str(work_dir / "comments.%(ext)s"),
            "progress_hooks": [_cancel_hook(progress, "comments", "通常コメントを取得しています")],
        }
    )
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(youtube_watch_url(video_id), download=True)
    except AnalysisCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        return SourceResult(status="failed", detail=describe_fetch_error("コメント", exc))
    comments = info.get("comments") if isinstance(info, dict) else None
    info_files = list(work_dir.glob("*.info.json"))
    payload: Any = {"comments": comments or []}
    if comments is None and info_files:
        payload = json.loads(info_files[0].read_text(encoding="utf-8"))
    try:
        records = parse_comment_records(payload, duration=duration)
        items = mentions_from_records(records)
    except Exception as exc:  # noqa: BLE001
        return SourceResult(status="failed", detail=f"コメントを読めませんでした: {exc}")
    return SourceResult(
        status="ok",
        items=records,
        detail=f"通常コメント {len(records)} 件、時刻付き {len(items)} 件",
    )


def fetch_from_youtube(
    video_id: str,
    work_dir: Path,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    title = video_id
    duration = None
    streamed_at = None
    channel = None
    try:
        meta = fetch_metadata(video_id)
        title = meta["title"]
        duration = meta["duration"]
        streamed_at = meta.get("streamed_at")
        channel = meta.get("channel")
        live_status = meta.get("live_status")
        if live_status == "is_live":
            raise RuntimeError("配信中の動画です。終了したアーカイブのURLを指定してください")
    except AnalysisCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        _notify(progress, "meta", f"動画情報の取得に失敗しました: {exc}")
    audio = fetch_audio(video_id, work_dir / "audio", progress)
    chat = fetch_chat(video_id, work_dir / "chat", progress)
    comments = fetch_comments(video_id, work_dir / "comments", duration, progress)
    return {
        "title": title,
        "duration": duration,
        "streamed_at": streamed_at,
        "channel": channel,
        "audio": audio,
        "chat": chat,
        "comments": comments,
    }


def fetch_from_twitch(
    video_id: str,
    work_dir: Path,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    title = twitch_vod_id(video_id)
    duration = None
    streamed_at = None
    channel = None
    try:
        meta = fetch_metadata(video_id)
        title = meta["title"]
        duration = meta["duration"]
        streamed_at = meta.get("streamed_at")
        channel = meta.get("channel")
        live_status = meta.get("live_status")
        if live_status == "is_live":
            raise RuntimeError("配信中の動画です。終了したアーカイブのURLを指定してください")
    except AnalysisCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        _notify(progress, "meta", f"動画情報の取得に失敗しました: {exc}")
    audio = fetch_audio(video_id, work_dir / "audio", progress)
    chat = fetch_chat(video_id, work_dir / "chat", progress)
    comments = SourceResult(status="skipped", detail="Twitchではコメント欄を使いません")
    return {
        "title": title,
        "duration": duration,
        "streamed_at": streamed_at,
        "channel": channel,
        "audio": audio,
        "chat": chat,
        "comments": comments,
    }


def copy_upload(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return dest
