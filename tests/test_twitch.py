from app.sources import analysis_watch_url, resolve_target
from app.storage import Storage
from app.twitch import (
    extract_twitch_vod_id,
    parse_twitch_comments,
    twitch_watch_url,
)


def test_extract_twitch_vod_id_from_archive_urls():
    assert extract_twitch_vod_id("https://www.twitch.tv/videos/1234567890") == "1234567890"
    assert extract_twitch_vod_id("https://www.twitch.tv/foo/v/1234567890") == "1234567890"
    assert extract_twitch_vod_id("https://player.twitch.tv/?video=v1234567890") == "1234567890"


def test_extract_twitch_vod_id_rejects_clips_and_channels():
    for url in (
        "https://www.twitch.tv/foo/clip/SomeClip",
        "https://clips.twitch.tv/SomeClip",
        "https://www.twitch.tv/foo",
    ):
        try:
            extract_twitch_vod_id(url)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {url}")


def test_resolve_target_uses_platform_and_storage_key():
    youtube = resolve_target("https://youtu.be/dQw4w9wgGcQ", "youtube")
    twitch = resolve_target("https://www.twitch.tv/videos/1234567890", "twitch")
    assert youtube["video_id"] == "dQw4w9wgGcQ"
    assert twitch["video_id"] == "twitch-1234567890"
    assert twitch["url"] == "https://www.twitch.tv/videos/1234567890"


def test_resolve_target_rejects_mismatched_platform():
    try:
        resolve_target("https://www.twitch.tv/videos/1234567890", "youtube")
    except ValueError as exc:
        assert "一致しません" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_twitch_watch_url_uses_hour_minute_second():
    assert twitch_watch_url("123", 3723) == "https://www.twitch.tv/videos/123?t=1h2m3s"
    assert analysis_watch_url("twitch-123", 83) == "https://www.twitch.tv/videos/123?t=1m23s"


def test_parse_twitch_comments_marks_bits_and_drops_authors():
    messages = parse_twitch_comments(
        [
            {
                "id": "a",
                "contentOffsetSeconds": 12,
                "commenter": {"displayName": "viewer"},
                "message": {"fragments": [{"text": "きたあああ"}]},
            },
            {
                "id": "b",
                "contentOffsetSeconds": 30,
                "commenter": {"displayName": "cheer"},
                "message": {
                    "bits": 100,
                    "fragments": [{"text": "Cheer100 "}, {"text": "応援"}],
                },
            },
        ]
    )
    assert messages[0] == {"t": 12.0, "text": "きたあああ"}
    assert messages[1]["kind"] == "superchat"
    assert messages[1]["amount"] == "100 bits"
    assert all("author" not in item and "commenter" not in item for item in messages)


def test_storage_saves_twitch_platform(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "twitch-123",
            "platform": "twitch",
            "url": "https://www.twitch.tv/videos/123",
            "title": "Twitch配信",
            "duration": 60.0,
            "status": "done",
            "source_status": {"comments": {"status": "skipped"}},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [{"t": 1.0, "text": "草"}],
            "comments": [],
        }
    )
    loaded = store.get_analysis("twitch-123")
    listed = store.list_analyses()
    assert loaded["platform"] == "twitch"
    assert listed[0]["platform"] == "twitch"
