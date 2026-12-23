import asyncio

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from app import mcp_server
from app.storage import Storage

VIDEO = "dQw4w9wgGcQ"


@pytest.fixture
def saved(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": VIDEO,
            "url": f"https://www.youtube.com/watch?v={VIDEO}",
            "title": "テスト配信",
            "duration": 1200.0,
            "status": "done",
            "source_status": {
                "transcript": {"status": "ok"},
                "chat": {"status": "ok"},
                "comments": {"status": "failed"},
            },
            "model_info": "small/cpu",
            "highlights": [
                {"rank": 1, "peak": 300.0, "start": 285.0, "end": 320.0, "label": "5:00", "reasons": ["チャットが急増"]}
            ],
            "transcript": [
                {"start": 10.0, "end": 14.0, "text": "今日は新しいゲームの話をします"},
                {"start": 300.0, "end": 304.0, "text": "ここでボスが出てきます"},
            ],
            "chat": [{"t": float(t), "text": "草" if t % 2 else "こんにちは"} for t in range(0, 1200, 5)],
            "comments": [{"t": 300.0, "text": "5:00 ボス戦"}],
            "comment_texts": [{"text": "ボス戦よかった", "timestamps": [300.0]}],
        }
    )
    return store


def test_list_analyses_shows_saved_stream(saved):
    result = mcp_server.list_analyses()
    assert result["analyses"][0]["video_id"] == VIDEO
    assert result["analyses"][0]["title"] == "テスト配信"
    assert result["analyses"][0]["sources"] == {"transcript": True, "chat": True, "comments": False}


def test_search_returns_hits_with_watch_links(saved):
    result = mcp_server.search(VIDEO, "ボス")
    sources = {hit["source"] for hit in result["hits"]}
    assert sources == {"transcript", "comments"}
    transcript_hit = next(hit for hit in result["hits"] if hit["source"] == "transcript")
    assert transcript_hit["label"] == "5:00"
    assert transcript_hit["watch_url"].endswith("&t=292s")


def test_search_stops_at_fifty_hits(saved):
    saved_payload = saved.get_analysis(VIDEO)
    saved_payload["transcript"] = [{"start": float(i), "end": i + 0.5, "text": "共通の言葉"} for i in range(60)]
    saved.save_analysis(saved_payload)
    result = mcp_server.search(VIDEO, "共通の言葉", "transcript")
    assert len(result["hits"]) == 50
    assert result["truncated"] is True


def test_highlights_link_to_their_start(saved):
    result = mcp_server.get_highlights(VIDEO)
    assert result["highlights"][0]["watch_url"].endswith("&t=285s")
    assert result["highlights"][0]["reasons"] == ["チャットが急増"]


def test_watch_url_starts_fifteen_seconds_early(saved):
    assert mcp_server.get_watch_url(VIDEO, 5)["watch_url"].endswith("&t=0s")
    assert mcp_server.get_watch_url(VIDEO, 100)["watch_url"].endswith("&t=85s")


def test_unknown_video_gives_japanese_error(saved):
    with pytest.raises(ToolError, match="list_analyses"):
        mcp_server.get_highlights("xxxxxxxxxxx")


def test_missing_database_gives_japanese_error(tmp_data):
    with pytest.raises(ToolError, match="解析結果がまだありません"):
        mcp_server.list_analyses()


def test_tools_do_not_change_the_database(saved, tmp_data):
    path = tmp_data / "kirinuki.db"
    before = path.read_bytes()
    mcp_server.list_analyses()
    mcp_server.search(VIDEO, "ボス")
    mcp_server.get_highlights(VIDEO)
    assert path.read_bytes() == before


def test_server_exposes_six_read_only_tools(saved):
    async def run():
        async with Client(mcp_server.mcp, raise_exceptions=True) as client:
            tools = (await client.list_tools()).tools
            result = await client.call_tool("get_watch_url", {"video_id": VIDEO, "seconds": 100})
            return tools, result

    tools, result = asyncio.run(run())
    assert {tool.name for tool in tools} == {
        "list_analyses", "search", "get_range", "get_highlights", "get_chat_activity", "get_watch_url"
    }
    assert all(tool.annotations.read_only_hint for tool in tools)
    assert result.is_error is False


def test_range_returns_transcript_chat_and_comments(saved):
    result = mcp_server.get_range(VIDEO, 295, 310)
    assert [item["text"] for item in result["transcript"]] == ["ここでボスが出てきます"]
    assert result["chat_count"] == 4
    assert result["chat_truncated"] is False
    assert result["comments"][0]["text"] == "ボス戦よかった"


def test_range_longer_than_ten_minutes_is_rejected(saved):
    with pytest.raises(ToolError, match="10分"):
        mcp_server.get_range(VIDEO, 0, 601)


def test_range_with_too_much_chat_returns_counts_only(saved):
    payload = saved.get_analysis(VIDEO)
    payload["chat"] = [{"t": 100 + i * 0.5, "text": "草"} for i in range(250)]
    saved.save_analysis(payload)
    result = mcp_server.get_range(VIDEO, 100, 300)
    assert result["chat"] == []
    assert result["chat_count"] == 250
    assert result["reaction_count"] == 250
    assert result["chat_truncated"] is True


def test_chat_activity_uses_requested_interval(saved):
    result = mcp_server.get_chat_activity(VIDEO, 60)
    assert result["interval_sec"] == 60
    assert len(result["bins"]) == 20
    assert result["bins"][0] == {"t": 0.0, "label": "0:00", "count": 12, "reactions": 6}


def test_chat_activity_rejects_too_many_bins(saved):
    with pytest.raises(ToolError, match="interval_sec"):
        mcp_server.get_chat_activity(VIDEO, 1)


def test_range_and_activity_do_not_change_the_database(saved, tmp_data):
    path = tmp_data / "kirinuki.db"
    before = path.read_bytes()
    mcp_server.get_range(VIDEO, 0, 60)
    mcp_server.get_chat_activity(VIDEO)
    mcp_server.get_watch_url(VIDEO, 30)
    assert path.read_bytes() == before
