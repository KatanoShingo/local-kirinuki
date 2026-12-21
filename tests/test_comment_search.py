from app.highlights import search_comments
from app.storage import Storage


def test_search_comments_matches_normalized_text():
    comments = [
        {"text": "投稿しただけ コメント", "timestamps": []},
        {"text": "サクラさんの神回 1:30", "timestamps": [90.0]},
        {"text": "関係ない感想", "timestamps": []},
    ]
    hits = search_comments(comments, ["さくら"])
    assert len(hits) == 1
    assert hits[0]["text"].startswith("サクラ")
    assert hits[0]["start"] == 90.0


def test_search_comments_without_timestamp_still_returns_hit():
    hits = search_comments([{"text": "最高でした", "timestamps": []}], ["最高"])
    assert hits[0]["text"] == "最高でした"
    assert hits[0]["start"] is None


def test_storage_saves_full_comments(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "コメント保存",
            "duration": 120.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [{"t": 12.0, "text": "草"}],
            "comments": [{"t": 90.0, "text": "1:30 ここ"}],
            "comment_texts": [
                {"text": "投稿しただけ コメント", "timestamps": []},
                {"text": "1:30 ここ", "timestamps": [90.0]},
            ],
        }
    )
    loaded = store.get_analysis("dQw4w9wgGcQ")
    assert len(loaded["comment_texts"]) == 2
    assert loaded["comment_texts"][0]["text"] == "投稿しただけ コメント"
    assert "author" not in loaded["comment_texts"][0]
