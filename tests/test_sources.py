import json
from pathlib import Path

from app.sources import (
    SourceResult,
    extract_video_id,
    load_chat_file,
    load_comments_file,
    merge_source_results,
    youtube_watch_url,
)


FIXTURES = Path(__file__).parent / "fixtures"


def test_extract_video_id_from_watch_url():
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9wgGcQ") == "dQw4w9wgGcQ"


def test_extract_video_id_from_short_and_live_urls():
    assert extract_video_id("https://youtu.be/dQw4w9wgGcQ") == "dQw4w9wgGcQ"
    assert extract_video_id("https://www.youtube.com/live/dQw4w9wgGcQ") == "dQw4w9wgGcQ"


def test_extract_video_id_rejects_non_youtube():
    try:
        extract_video_id("https://example.com/watch?v=dQw4w9wgGcQ")
    except ValueError as exc:
        assert "YouTube" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_youtube_watch_url_includes_start_seconds():
    assert youtube_watch_url("dQw4w9wgGcQ", 83) == "https://www.youtube.com/watch?v=dQw4w9wgGcQ&t=83s"


def test_load_chat_uses_video_offset_and_drops_authors():
    messages = load_chat_file(FIXTURES / "chat_sample.jsonl")
    assert [m["t"] for m in messages] == [12.5, 18.0, 19.0]
    assert messages[0]["text"] == "きたあああ"
    assert messages[2]["text"] == "ナイス"
    assert "author" not in messages[0]
    assert all("author" not in m for m in messages)


def test_load_chat_marks_superchat_with_amount(tmp_path):
    path = tmp_path / "chat.jsonl"
    rows = [
        {"replayChatItemAction": {"videoOffsetTimeMsec": "30000", "actions": [{"addChatItemAction": {"item": {"liveChatPaidMessageRenderer": {
            "purchaseAmountText": {"simpleText": "¥1,000"},
            "message": {"runs": [{"text": "応援してます"}]},
            "authorName": {"simpleText": "視聴者D"},
        }}}}]}},
        {"replayChatItemAction": {"videoOffsetTimeMsec": "40000", "actions": [{"addChatItemAction": {"item": {"liveChatPaidStickerRenderer": {
            "purchaseAmountText": {"simpleText": "¥200"},
            "authorName": {"simpleText": "視聴者E"},
        }}}}]}},
    ]
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8")
    messages = load_chat_file(path)
    assert messages[0] == {"t": 30.0, "text": "応援してます", "kind": "superchat", "amount": "¥1,000"}
    assert messages[1]["kind"] == "superchat"
    assert messages[1]["amount"] == "¥200"
    assert all("author" not in m for m in messages)


def test_load_chat_fixture_superchat_has_kind():
    messages = load_chat_file(FIXTURES / "chat_sample.jsonl")
    assert messages[2]["kind"] == "superchat"
    assert "kind" not in messages[0]


def test_load_comments_extracts_body_timestamps_not_posted_time():
    mentions = load_comments_file(FIXTURES / "comments_sample.json", duration=3600)
    times = sorted(m["t"] for m in mentions)
    assert times == [90.0, 754.0]
    assert all("author" not in m for m in mentions)


def test_load_comments_drops_out_of_range_timestamps():
    mentions = load_comments_file(FIXTURES / "comments_sample.json", duration=100)
    assert [m["t"] for m in mentions] == [90.0]


def test_load_comment_records_keeps_comments_without_timestamps():
    from app.sources import load_comment_records

    records = load_comment_records(FIXTURES / "comments_sample.json", duration=3600)
    texts = [item["text"] for item in records]
    assert "投稿しただけ コメント" in texts
    assert all("author" not in item for item in records)
    timed = next(item for item in records if "1:30" in item["text"])
    assert timed["timestamps"] == [90.0, 754.0]


def test_merge_keeps_failed_and_empty_distinct():
    fetched = {
        "audio": SourceResult(status="failed", detail="取得できませんでした"),
        "chat": SourceResult(status="ok", items=[]),
        "comments": SourceResult(status="ok", items=[{"t": 10.0, "text": "12:00"}]),
    }
    uploaded = {
        "audio": SourceResult(status="ok", path="clip.wav"),
    }
    merged = merge_source_results(fetched, uploaded)
    assert merged["audio"].status == "ok"
    assert merged["chat"].status == "ok"
    assert merged["chat"].items == []
    assert merged["comments"].status == "ok"


def test_bot_check_error_is_explained_in_japanese():
    from app.sources import describe_fetch_error

    message = describe_fetch_error(
        "チャット",
        Exception("ERROR: [youtube] abc: Sign in to confirm you're not a bot. This helps protect our community."),
    )
    assert "ボット" in message
    assert "待って" in message
    assert "Sign in" not in message


def test_other_fetch_errors_keep_detail():
    from app.sources import describe_fetch_error

    assert describe_fetch_error("音声", Exception("boom")) == "音声を取得できませんでした: boom"


def test_fetch_error_strips_terminal_color_codes():
    from app.sources import describe_fetch_error

    message = describe_fetch_error(
        "音声",
        Exception("\x1b[0;31mERROR:\x1b[0m unable to download video data: network down"),
    )
    assert "\x1b" not in message
    assert "[0;31m" not in message
    assert "network down" in message


def _audio_out_path(opts) -> Path:
    return Path(str(opts["outtmpl"]).replace("%(ext)s", "webm"))


def test_fetch_audio_retries_after_youtube_403(tmp_path, monkeypatch):
    from app.sources import fetch_audio

    calls = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            if len(calls) == 1:
                raise Exception("unable to download video data: HTTP Error 403: Forbidden")
            _audio_out_path(self.opts).write_bytes(b"audio")

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    result = fetch_audio("dQw4w9wgGcQ", tmp_path)

    assert result.status == "ok"
    assert Path(result.path).read_bytes() == b"audio"
    assert len(calls) == 2


def test_fetch_audio_falls_back_when_default_client_keeps_returning_403(tmp_path, monkeypatch):
    from app.sources import fetch_audio

    calls = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            clients = ((self.opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client")
            if clients != ["default", "-visionos"]:
                raise Exception("unable to download video data: HTTP Error 403: Forbidden")
            _audio_out_path(self.opts).write_bytes(b"fallback")

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    result = fetch_audio("dQw4w9wgGcQ", tmp_path)

    assert result.status == "ok"
    assert Path(result.path).read_bytes() == b"fallback"
    assert ((calls[-1].get("extractor_args") or {}).get("youtube") or {}).get("player_client") == [
        "default",
        "-visionos",
    ]


def test_fetch_audio_403_is_explained_in_japanese(tmp_path, monkeypatch):
    from app.sources import fetch_audio

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            raise Exception("\x1b[0;31mERROR:\x1b[0m unable to download video data: HTTP Error 403: Forbidden")

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    result = fetch_audio("dQw4w9wgGcQ", tmp_path)

    assert result.status == "failed"
    assert "403" in result.detail
    assert "再取得" in result.detail
    assert "\x1b" not in result.detail
    assert "[0;31m" not in result.detail


def test_fetch_audio_does_not_retry_other_errors(tmp_path, monkeypatch):
    from app.sources import fetch_audio

    calls = []

    class FakeYDL:
        def __init__(self, opts):
            calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            raise Exception("network down")

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    result = fetch_audio("dQw4w9wgGcQ", tmp_path)

    assert result.status == "failed"
    assert result.detail == "音声を取得できませんでした: network down"
    assert len(calls) == 1


def test_stream_date_prefers_release_timestamp_then_timestamp_then_upload_date():
    from datetime import datetime

    from app.sources import stream_date_from_info

    release = 1798262997
    started = 1798197566
    assert stream_date_from_info(
        {"release_timestamp": release, "timestamp": started, "upload_date": "20200101"}
    ) == datetime.fromtimestamp(release).strftime("%Y-%m-%d")
    assert stream_date_from_info({"timestamp": started, "upload_date": "20200101"}) == datetime.fromtimestamp(
        started
    ).strftime("%Y-%m-%d")
    assert stream_date_from_info({"upload_date": "20261225"}) == "2026-12-25"
    assert stream_date_from_info({}) is None


def test_channel_name_prefers_channel_then_uploader():
    from app.sources import channel_name_from_info

    assert channel_name_from_info({"channel": "在レ くるう", "uploader": "別名"}) == "在レ くるう"
    assert channel_name_from_info({"uploader": "けんき"}) == "けんき"
    assert channel_name_from_info({}) is None
