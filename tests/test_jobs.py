import threading
import time

from app.jobs import AnalysisCancelled, reset_jobs, run_analysis, start_analysis_job, cancel_job, get_job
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
