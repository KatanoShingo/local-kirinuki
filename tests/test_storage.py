from app.storage import Storage


def test_save_and_reload_analysis(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "テスト配信",
            "duration": 120.0,
            "status": "done",
            "source_status": {"audio": {"status": "ok"}, "chat": {"status": "failed"}},
            "model_info": "large-v3-turbo/cuda",
            "highlights": [{"peak": 12.0, "reasons": ["チャット急増"]}],
            "transcript": [{"start": 10.0, "end": 14.0, "text": "こんにちは"}],
            "chat": [{"t": 12.0, "text": "草"}],
            "comments": [{"t": 12.0, "text": "0:12"}],
        }
    )
    loaded = store.get_analysis("dQw4w9wgGcQ")
    assert loaded["title"] == "テスト配信"
    assert loaded["platform"] == "youtube"
    assert loaded["streamed_at"] is None
    assert loaded["channel"] is None
    assert loaded["transcript"][0]["text"] == "こんにちは"
    assert loaded["chat"][0]["text"] == "草"
    assert "author" not in loaded["chat"][0]


def test_list_and_delete(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "aaaaaaaaaaa",
            "url": "https://youtu.be/aaaaaaaaaaa",
            "title": "A",
            "duration": 10,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [],
            "comments": [],
        }
    )
    listed = store.list_analyses()
    assert len(listed) == 1
    assert listed[0]["streamed_at"] is None
    assert listed[0]["channel"] is None
    store.delete_analysis("aaaaaaaaaaa")
    assert store.get_analysis("aaaaaaaaaaa") is None
    assert store.list_analyses() == []


def test_save_and_list_streamed_at(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "テスト配信",
            "duration": 120.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [],
            "comments": [],
            "streamed_at": "2026-12-25",
        }
    )
    assert store.get_analysis("dQw4w9wgGcQ")["streamed_at"] == "2026-12-25"
    assert store.list_analyses()[0]["streamed_at"] == "2026-12-25"
    store.set_streamed_at("dQw4w9wgGcQ", "2026-12-26")
    assert store.list_analyses()[0]["streamed_at"] == "2026-12-26"


def test_save_and_list_channel(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "テスト配信",
            "duration": 120.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [],
            "comments": [],
            "channel": "在レ くるう",
        }
    )
    assert store.get_analysis("dQw4w9wgGcQ")["channel"] == "在レ くるう"
    assert store.list_analyses()[0]["channel"] == "在レ くるう"
    store.set_channel("dQw4w9wgGcQ", "けんき")
    assert store.list_analyses()[0]["channel"] == "けんき"


def test_readonly_storage_reads_but_cannot_write(tmp_path):
    import sqlite3

    import pytest

    path = tmp_path / "kirinuki.db"
    writer = Storage(path)
    writer.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 60.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [{"start": 1.0, "end": 2.0, "text": "こんにちは"}],
            "chat": [],
            "comments": [],
        }
    )
    reader = Storage(path, readonly=True)
    assert reader.get_analysis("dQw4w9wgGcQ")["transcript"][0]["text"] == "こんにちは"
    with pytest.raises(sqlite3.OperationalError):
        reader.delete_analysis("dQw4w9wgGcQ")
    with pytest.raises(FileNotFoundError):
        Storage(tmp_path / "missing.db", readonly=True)
