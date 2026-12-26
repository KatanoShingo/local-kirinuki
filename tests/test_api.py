import threading
import time

from fastapi.testclient import TestClient

from app.jobs import reset_jobs
from app.main import create_app
from app.storage import Storage


def test_index_is_served(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    response = client.get("/")
    assert response.status_code == 200
    assert "見どころチェッカー" in response.text
    assert "抜きどころ" not in response.text
    assert "Whisper" in response.text
    assert 'rel="icon" href="/favicon.ico"' in response.text
    assert 'id="platform"' in response.text
    assert 'value="youtube" selected' in response.text
    assert ">Twitch</option>" in response.text
    script = client.get("/static/app.js").text
    assert "サーバーに接続できません" in script
    assert "notePollFailure" in script
    assert "streamed_at" in script
    assert "item.channel" in script
    assert "item.video_id].filter(Boolean)" not in script


def test_favicon_is_served(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/")
    assert response.content[:4] == b"\x00\x00\x01\x00"


def test_system_info_includes_gpu_and_japanese_lock(tmp_data, monkeypatch):
    monkeypatch.setattr(
        "app.main.detect_runtime",
        lambda: {
            "device": "cuda",
            "gpu_name": "NVIDIA GeForce RTX 3060",
            "memory_total_mb": 12288,
            "memory_used_mb": 5401,
            "label": "NVIDIA GeForce RTX 3060 / 12GB",
        },
    )
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    payload = client.get("/api/system").json()
    assert payload["gpu_name"] == "NVIDIA GeForce RTX 3060"
    assert payload["language"] == "ja"
    assert payload["language_label"] == "日本語のみ"
    assert "large-v3-turbo" in payload["models"]


def test_estimate_returns_eta_for_url(tmp_data, monkeypatch):
    monkeypatch.setattr(
        "app.main.detect_runtime",
        lambda: {"device": "cuda", "gpu_name": "NVIDIA GeForce RTX 3060", "label": "RTX 3060"},
    )
    monkeypatch.setattr(
        "app.main.fetch_metadata",
        lambda video_id: {"title": "長い配信", "duration": 3600, "live_status": "was_live"},
    )
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    payload = client.get(
        "/api/estimate",
        params={"url": "https://youtu.be/dQw4w9wgGcQ", "model": "small"},
    ).json()
    assert payload["duration"] == 3600
    assert payload["eta_seconds"] > 0
    assert payload["eta_label"].startswith("約")
    assert payload["model"] == "small"


def test_analyze_rejects_url_that_does_not_match_platform(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    response = client.post(
        "/api/analyze",
        data={"url": "https://www.twitch.tv/videos/1234567890", "platform": "youtube"},
    )
    assert response.status_code == 400
    assert "一致しません" in response.json()["detail"]


def test_search_saved_analysis_without_reanalyze(tmp_data, monkeypatch):
    monkeypatch.setattr(
        "app.main.fetch_metadata",
        lambda video_id: {
            "title": "保存済み",
            "duration": 90,
            "live_status": "was_live",
            "streamed_at": None,
            "channel": None,
        },
    )
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 90.0,
            "status": "done",
            "source_status": {"audio": {"status": "ok"}, "chat": {"status": "failed"}, "comments": {"status": "failed"}},
            "model_info": "fake",
            "highlights": [],
            "transcript": [
                {"start": 11.0, "end": 14.0, "text": "ランキング外のキーワード一致"},
            ],
            "chat": [],
            "comments": [],
        }
    )
    client = TestClient(create_app(store))
    response = client.get("/api/analyses/dQw4w9wgGcQ/search", params={"q": "キーワード"})
    assert response.status_code == 200
    hits = response.json()["hits"]
    assert hits[0]["start"] == 11.0
    listed = client.get("/api/analyses").json()
    assert listed[0]["video_id"] == "dQw4w9wgGcQ"
    assert listed[0]["streamed_at"] is None
    assert listed[0]["channel"] is None


def test_search_comment_scope_returns_comment_hits(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 90.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [{"start": 11.0, "end": 14.0, "text": "文字起こし側の一致ワード"}],
            "chat": [{"t": 20.0, "text": "チャットの一致ワード"}],
            "comments": [],
            "comment_texts": [{"text": "コメント欄の一致ワード 0:20", "timestamps": [20.0]}],
        }
    )
    client = TestClient(create_app(store))
    comments = client.get(
        "/api/analyses/dQw4w9wgGcQ/search",
        params={"q": "一致ワード", "scope": "comments"},
    ).json()
    assert comments["hits"][0]["source"] == "comments"
    assert "コメント欄" in comments["hits"][0]["text"]
    chat = client.get(
        "/api/analyses/dQw4w9wgGcQ/search",
        params={"q": "一致ワード", "scope": "chat"},
    ).json()
    assert chat["hits"][0]["source"] == "chat"
    all_hits = client.get(
        "/api/analyses/dQw4w9wgGcQ/search",
        params={"q": "一致ワード", "scope": "all"},
    ).json()
    sources = {hit["source"] for hit in all_hits["hits"]}
    assert sources == {"transcript", "comments", "chat"}


def test_saved_highlight_playback_rewinds_to_sentence_start(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 180.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [
                {
                    "rank": 1,
                    "peak": 112.0,
                    "start": 97.0,
                    "end": 132.0,
                    "label": "1:52",
                    "reasons": [],
                    "transcript": [],
                }
            ],
            "transcript": [{"start": 94.0, "end": 100.5, "text": "ここが見どころの発言です"}],
            "chat": [],
            "comments": [],
        }
    )
    client = TestClient(create_app(store))
    payload = client.get("/api/analyses/dQw4w9wgGcQ").json()
    assert payload["highlights"][0]["start"] == 94.0


def test_second_analyze_while_running_keeps_active_job(tmp_data, monkeypatch):
    reset_jobs()
    started = threading.Event()
    release = threading.Event()

    def slow_run(url, store, work_root, uploads=None, progress=None, model_name=None, should_cancel=None, device=None, platform=None):
        if progress:
            progress("transcribe", "文字起こし 6/67")
        started.set()
        release.wait(5)
        return {
            "video_id": "dQw4w9wgGcQ",
            "url": url,
            "title": "slow",
            "duration": 10,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [],
            "comments": [],
        }

    monkeypatch.setattr("app.jobs.run_analysis", slow_run)
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    first = client.post("/api/analyze", data={"url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ"})
    assert first.status_code == 200
    assert started.wait(2)
    second = client.post("/api/analyze", data={"url": "https://youtu.be/dBaPU3hdWvs"})
    assert second.status_code == 200
    payload = second.json()
    assert payload["already_running"] is True
    assert payload["job_id"] == first.json()["job_id"]
    active = client.get("/api/jobs/active").json()
    assert active["job_id"] == first.json()["job_id"]
    assert "6/67" in active["message"]
    release.set()
    for _ in range(20):
        job = client.get(f"/api/jobs/{payload['job_id']}").json()
        if job["status"] == "done":
            break
        time.sleep(0.1)
    reset_jobs()


def test_index_has_cancel_controls(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    html = client.get("/").text
    assert "中断" in html
    assert "cancel-dialog" in html


def test_analysis_interval_updates_chart_and_highlights_without_saving(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    chat = [{"t": float(t), "text": f"雑談{t}"} for t in range(0, 1800, 10)]
    chat += [{"t": 905 + i * 0.1, "text": f"盛り上がり{i}"} for i in range(40)]
    saved = {"rank": 1, "peak": 50.0, "start": 35.0, "end": 70.0, "label": "0:50", "reasons": ["保存済み"]}
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 1800.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [saved],
            "transcript": [],
            "chat": chat,
            "comments": [],
        }
    )
    client = TestClient(create_app(store))
    url = "/api/analyses/dQw4w9wgGcQ"
    changed = client.get(url, params={"bin_sec": 180}).json()
    assert changed["chat_timeline"]["bin_sec"] == 180
    assert len(changed["highlights"]) == 1
    assert 890 <= changed["highlights"][0]["peak"] <= 910
    auto = client.get(url).json()
    assert auto["highlights"][0]["reasons"] == ["保存済み"]
    assert client.get(url, params={"bin_sec": 0}).status_code == 422
    assert client.get(url, params={"bin_sec": 3601}).status_code == 422


def test_index_has_chart_interval_controls(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    html = client.get("/").text
    assert 'id="interval-minutes"' in html
    assert 'id="interval-auto"' in html


def test_index_has_closed_transcript_panel_with_controls(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    html = client.get("/").text
    assert 'id="transcript-toggle"' in html
    assert 'id="transcript-close"' in html
    assert '<aside id="transcript-panel" class="transcript" aria-label="文字起こし全文" hidden>' in html
    assert 'data-transcript-mode="play"' in html
    assert 'data-transcript-mode="copy"' in html
    assert '<textarea id="transcript-text" readonly' in html


def test_cancel_running_job(tmp_data, monkeypatch):
    reset_jobs()
    started = threading.Event()

    def slow_run(url, store, work_root, uploads=None, progress=None, model_name=None, should_cancel=None, device=None, platform=None):
        if progress:
            progress("transcribe", "文字起こし 6/67")
        started.set()
        while not (should_cancel and should_cancel()):
            time.sleep(0.05)
        from app.jobs import AnalysisCancelled

        raise AnalysisCancelled()

    monkeypatch.setattr("app.jobs.run_analysis", slow_run)
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    first = client.post("/api/analyze", data={"url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ"})
    assert first.status_code == 200
    job_id = first.json()["job_id"]
    assert started.wait(2)
    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200
    for _ in range(40):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] == "cancelled":
            break
        time.sleep(0.05)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "cancelled"
    assert "中断" in job["message"]
    active = client.get("/api/jobs/active").json()
    assert active["job_id"] is None
    reset_jobs()


def test_cancel_unknown_job_returns_404(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    response = client.post("/api/jobs/missing-job/cancel")
    assert response.status_code == 404


def test_analysis_includes_chat_timeline(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 60.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [{"t": 1.0, "text": "a"}, {"t": 2.0, "text": "草"}, {"t": 45.0, "text": "b"}],
            "comments": [],
        }
    )
    client = TestClient(create_app(store))
    timeline = client.get("/api/analyses/dQw4w9wgGcQ").json()["chat_timeline"]
    assert timeline["bin_sec"] == 10
    assert timeline["bins"][0] == {"t": 0.0, "count": 2, "reactions": 1}
    assert timeline["bins"][4]["count"] == 1


def test_analysis_returns_superchats(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 60.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [
                {"t": 1.0, "text": "a"},
                {"t": 20.0, "text": "応援", "kind": "superchat", "amount": "¥500"},
            ],
            "comments": [],
        }
    )
    client = TestClient(create_app(store))
    payload = client.get("/api/analyses/dQw4w9wgGcQ").json()
    assert payload["superchats"] == [{"t": 20.0, "text": "応援", "amount": "¥500"}]
    assert "スーパーチャット" in client.get("/").text


def test_mcp_config_and_settings_panel_are_served(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    config = client.get("/api/mcp-config").json()
    assert config["args"][0].endswith("mcp_server.py")
    assert "midokoro-checker" in config["codex_toml"]
    html = client.get("/").text
    assert 'id="settings-open"' in html
    assert 'id="settings-panel"' in html
    assert 'id="mcp-chatgpt-command"' in html
    script = client.get("/static/app.js").text
    assert 'data-retry="' in script or "data-retry=" in script


def test_retry_starts_a_job_for_saved_analysis(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 30.0,
            "status": "done",
            "source_status": {"chat": {"status": "failed", "detail": "チャットなし"}},
            "model_info": "",
            "highlights": [],
            "transcript": [{"start": 1.0, "end": 2.0, "text": "残す"}],
            "chat": [],
            "comments": [],
        }
    )

    def fake_retry(video_id, source, store, work_root, progress=None, model_name=None, should_cancel=None, device=None):
        payload = store.get_analysis(video_id)
        payload["chat"] = [{"t": 4.0, "text": "草"}]
        payload["source_status"] = {"chat": {"status": "ok", "detail": "チャット 1 件"}}
        store.save_analysis(payload)
        return payload

    monkeypatch.setattr("app.jobs.retry_source", fake_retry)
    reset_jobs()
    client = TestClient(create_app(store))
    response = client.post("/api/analyses/dQw4w9wgGcQ/retry", data={"source": "chat"})
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    for _ in range(40):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job.get("status") in {"done", "error"}:
            break
        time.sleep(0.05)
    assert job["status"] == "done"
    saved = client.get("/api/analyses/dQw4w9wgGcQ").json()
    assert saved["chat"][0]["text"] == "草"
    assert saved["transcript"][0]["text"] == "残す"
    reset_jobs()


def test_history_backfills_missing_stream_date(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 90.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [],
            "chat": [],
            "comments": [],
        }
    )
    monkeypatch.setattr(
        "app.main.fetch_metadata",
        lambda video_id: {
            "title": "保存済み",
            "duration": 90,
            "live_status": "was_live",
            "streamed_at": "2026-12-25",
            "channel": "在レ くるう",
        },
    )
    client = TestClient(create_app(store))
    listed = client.get("/api/analyses").json()
    assert listed[0]["streamed_at"] == "2026-12-25"
    assert listed[0]["channel"] == "在レ くるう"
    assert store.list_analyses()[0]["streamed_at"] == "2026-12-25"
    assert store.list_analyses()[0]["channel"] == "在レ くるう"
