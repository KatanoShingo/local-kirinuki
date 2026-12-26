import threading
import time
from pathlib import Path

from app.jobs import AnalysisCancelled, reset_jobs, retry_source, run_analysis, start_analysis_job, cancel_job, get_job
from app.sources import SourceResult
from app.storage import Storage


def test_partial_fetch_failure_still_finishes_with_available_sources(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")

    def fake_fetch(video_id, work_dir, progress):
        return {
            "title": "部分取得",
            "duration": 60.0,
            "audio": SourceResult(status="failed", detail="音声を取得できませんでした"),
            "chat": SourceResult(
                status="ok",
                items=[{"t": 20.0 + i * 0.2, "text": "草"} for i in range(16)],
            ),
            "comments": SourceResult(status="failed", detail="コメントを取得できませんでした"),
        }

    monkeypatch.setattr("app.jobs.fetch_from_youtube", fake_fetch)
    result = run_analysis(
        url="https://www.youtube.com/watch?v=dQw4w9wgGcQ",
        store=store,
        work_root=tmp_data / "work",
    )
    assert result["status"] == "done"
    assert result["source_status"]["audio"]["status"] == "failed"
    assert result["source_status"]["chat"]["status"] == "ok"
    assert result["highlights"]
    assert result["transcript"] == []


def test_audio_only_enables_keyword_search(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")

    def fake_fetch(video_id, work_dir, progress):
        audio_path = work_dir / "audio.wav"
        audio_path.write_bytes(b"fake")
        return {
            "title": "音声のみ",
            "duration": 30.0,
            "audio": SourceResult(status="ok", path=str(audio_path)),
            "chat": SourceResult(status="failed", detail="チャットなし"),
            "comments": SourceResult(status="ok", items=[]),
        }

    def fake_transcribe(audio_path, duration, progress, model_info_out, model_name=None, should_cancel=None, device=None):
        model_info_out["model"] = model_name or "fake"
        return [{"start": 5.0, "end": 8.0, "text": "今日のゲストは田中さんです"}]

    monkeypatch.setattr("app.jobs.fetch_from_youtube", fake_fetch)
    monkeypatch.setattr("app.jobs.transcribe_audio", fake_transcribe)
    result = run_analysis(
        url="https://youtu.be/dQw4w9wgGcQ",
        store=store,
        work_root=tmp_data / "work",
        model_name="small",
    )
    assert result["model_info"].startswith("small")
    from app.highlights import search_transcript

    hits = search_transcript(result["transcript"], ["田中"])
    assert hits[0]["start"] == 5.0
    assert result["source_status"]["comments"]["status"] == "ok"
    assert result["comments"] == []
    assert result["platform"] == "youtube"


def test_twitch_analysis_skips_comments_and_saves_platform(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")

    def fake_fetch(video_id, work_dir, progress):
        audio_path = work_dir / "audio.wav"
        audio_path.write_bytes(b"fake")
        return {
            "title": "Twitch配信",
            "duration": 40.0,
            "streamed_at": "2026-12-25",
            "channel": "けんき",
            "audio": SourceResult(status="ok", path=str(audio_path)),
            "chat": SourceResult(
                status="ok",
                items=[{"t": 10.0 + i * 0.2, "text": "草"} for i in range(16)]
                + [{"t": 20.0, "text": "Cheer100 応援", "kind": "superchat", "amount": "100 bits"}],
            ),
            "comments": SourceResult(status="skipped", detail="Twitchではコメント欄を使いません"),
        }

    def fake_transcribe(audio_path, duration, progress, model_info_out, model_name=None, should_cancel=None, device=None):
        model_info_out["model"] = model_name or "fake"
        return [{"start": 8.0, "end": 12.0, "text": "盛り上がってきた"}]

    monkeypatch.setattr("app.jobs.fetch_from_twitch", fake_fetch)
    monkeypatch.setattr("app.jobs.transcribe_audio", fake_transcribe)
    result = run_analysis(
        url="https://www.twitch.tv/videos/1234567890",
        store=store,
        work_root=tmp_data / "work",
        platform="twitch",
    )
    saved = store.get_analysis("twitch-1234567890")
    assert result["platform"] == "twitch"
    assert result["video_id"] == "twitch-1234567890"
    assert result["url"] == "https://www.twitch.tv/videos/1234567890"
    assert result["source_status"]["comments"]["status"] == "skipped"
    assert result["comments"] == []
    assert saved["platform"] == "twitch"
    assert saved["streamed_at"] == "2026-12-25"
    assert saved["channel"] == "けんき"
    assert saved["chat"][-1]["amount"] == "100 bits"


def test_cancel_during_transcribe_does_not_save(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    started = threading.Event()

    def fake_fetch(video_id, work_dir, progress):
        audio_path = work_dir / "audio.wav"
        audio_path.write_bytes(b"fake")
        return {
            "title": "中断対象",
            "duration": 30.0,
            "audio": SourceResult(status="ok", path=str(audio_path)),
            "chat": SourceResult(status="ok", items=[]),
            "comments": SourceResult(status="ok", items=[]),
        }

    def fake_transcribe(audio_path, duration, progress, model_info_out, model_name=None, should_cancel=None, device=None):
        started.set()
        while not (should_cancel and should_cancel()):
            time.sleep(0.05)
        raise AnalysisCancelled()

    monkeypatch.setattr("app.jobs.fetch_from_youtube", fake_fetch)
    monkeypatch.setattr("app.jobs.transcribe_audio", fake_transcribe)
    reset_jobs()
    job_id, _ = start_analysis_job(
        "https://youtu.be/dQw4w9wgGcQ",
        store,
        tmp_data / "work",
        model_name="tiny",
    )
    assert started.wait(2)
    cancel_job(job_id)
    for _ in range(40):
        job = get_job(job_id)
        if job and job["status"] == "cancelled":
            break
        time.sleep(0.05)
    job = get_job(job_id)
    assert job["status"] == "cancelled"
    assert store.get_analysis("dQw4w9wgGcQ") is None
    reset_jobs()


def _save_partial(store, **overrides):
    payload = {
        "video_id": "dQw4w9wgGcQ",
        "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
        "title": "部分成功",
        "duration": 60.0,
        "status": "done",
        "source_status": {
            "audio": {"status": "ok", "detail": "音声を取得しました"},
            "chat": {"status": "failed", "detail": "チャットリプレイが見つかりませんでした"},
            "comments": {"status": "ok", "detail": "通常コメント 1 件"},
            "transcript": {"status": "ok", "detail": "文字起こし 1 区間"},
        },
        "model_info": "small/cpu",
        "highlights": [],
        "transcript": [{"start": 5.0, "end": 8.0, "text": "こんにちは"}],
        "chat": [],
        "comments": [{"t": 12.0, "text": "12:00"}],
        "comment_texts": [{"text": "12:00", "timestamps": [12.0]}],
    }
    payload.update(overrides)
    store.save_analysis(payload)
    return payload


def test_retry_chat_keeps_transcript_and_updates_highlights(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    _save_partial(store)

    def fake_chat(video_id, work_dir, progress=None):
        return SourceResult(
            status="ok",
            items=[{"t": 20.0 + i * 0.2, "text": "草"} for i in range(16)],
            detail="チャット 16 件",
        )

    monkeypatch.setattr("app.jobs.fetch_chat", fake_chat)
    result = retry_source("dQw4w9wgGcQ", "chat", store, tmp_data / "work")
    saved = store.get_analysis("dQw4w9wgGcQ")
    assert result["source_status"]["chat"]["status"] == "ok"
    assert len(saved["chat"]) == 16
    assert saved["transcript"][0]["text"] == "こんにちは"
    assert saved["comments"][0]["text"] == "12:00"
    assert saved["highlights"]


def test_retry_chat_failure_keeps_saved_transcript(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    _save_partial(store)

    def fake_chat(video_id, work_dir, progress=None):
        return SourceResult(status="failed", detail="チャットリプレイが見つかりませんでした")

    monkeypatch.setattr("app.jobs.fetch_chat", fake_chat)
    retry_source("dQw4w9wgGcQ", "chat", store, tmp_data / "work")
    saved = store.get_analysis("dQw4w9wgGcQ")
    assert saved["source_status"]["chat"]["status"] == "failed"
    assert saved["chat"] == []
    assert saved["transcript"][0]["text"] == "こんにちは"


def test_retry_transcript_refetches_audio_and_keeps_chat(tmp_data, monkeypatch):
    store = Storage(tmp_data / "kirinuki.db")
    _save_partial(
        store,
        source_status={
            "audio": {"status": "ok", "detail": "音声を取得しました"},
            "chat": {"status": "ok", "detail": "チャット 2 件"},
            "comments": {"status": "failed", "detail": "コメントなし"},
            "transcript": {"status": "failed", "detail": "文字起こしに失敗しました"},
        },
        chat=[{"t": 3.0, "text": "開始"}],
        transcript=[],
        model_info="",
    )

    def fake_audio(video_id, work_dir, progress=None):
        path = Path(work_dir) / "audio.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake")
        return SourceResult(status="ok", path=str(path), detail="音声を取得しました")

    def fake_transcribe(audio_path, duration, progress, model_info_out, model_name=None, should_cancel=None, device=None):
        model_info_out["model"] = model_name or "small"
        model_info_out["device"] = device or "cpu"
        return [{"start": 1.0, "end": 2.0, "text": "やり直した発言"}]

    monkeypatch.setattr("app.jobs.fetch_audio", fake_audio)
    monkeypatch.setattr("app.jobs.transcribe_audio", fake_transcribe)
    retry_source("dQw4w9wgGcQ", "transcript", store, tmp_data / "work", model_name="small", device="cpu")
    saved = store.get_analysis("dQw4w9wgGcQ")
    assert saved["source_status"]["transcript"]["status"] == "ok"
    assert saved["transcript"][0]["text"] == "やり直した発言"
    assert saved["chat"][0]["text"] == "開始"
