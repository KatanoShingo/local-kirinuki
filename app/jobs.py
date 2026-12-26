from __future__ import annotations

import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.errors import AnalysisCancelled
from app.highlights import find_highlights
from app.sources import (
    SourceResult,
    analysis_watch_url,
    fetch_audio,
    fetch_chat,
    fetch_comments,
    fetch_from_twitch,
    fetch_from_youtube,
    load_chat_file,
    load_comment_records,
    mentions_from_records,
    merge_source_results,
    resolve_target,
)
from app.estimate import estimate_analysis_seconds, format_eta, remaining_seconds
from app.hardware import detect_runtime
from app.storage import Storage
from app.transcribe import normalize_model_name, probe_duration, transcribe_audio

_JOBS: dict[str, dict[str, Any]] = {}
_CANCEL_EVENTS: dict[str, threading.Event] = {}
_LOCK = threading.Lock()
_WORKER = threading.Lock()
_ACTIVE_JOB_ID: str | None = None


def reset_jobs() -> None:
    global _ACTIVE_JOB_ID
    with _LOCK:
        for event in _CANCEL_EVENTS.values():
            event.set()
        _JOBS.clear()
        _CANCEL_EVENTS.clear()
        _ACTIVE_JOB_ID = None


def get_job(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


def get_active_job() -> dict[str, Any] | None:
    with _LOCK:
        if not _ACTIVE_JOB_ID:
            return None
        job = _JOBS.get(_ACTIVE_JOB_ID)
        if not job or job.get("status") not in {"queued", "running", "cancelling"}:
            return None
        payload = dict(job)
        payload["job_id"] = job["id"]
        return payload


def _update(job_id: str, **fields: Any) -> None:
    with _LOCK:
        job = _JOBS.setdefault(job_id, {"id": job_id})
        job.update(fields)


def _is_cancelled(job_id: str) -> bool:
    event = _CANCEL_EVENTS.get(job_id)
    return bool(event and event.is_set())


def cancel_job(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        if job.get("status") in {"done", "error", "cancelled"}:
            payload = dict(job)
            payload["job_id"] = job["id"]
            return payload
        event = _CANCEL_EVENTS.get(job_id)
        if event:
            event.set()
        job.update(status="cancelling", stage="cancelling", message="解析を中断しています")
        payload = dict(job)
        payload["job_id"] = job["id"]
        return payload


def _progress_for(job_id: str, model_name: str, device: str | None = None):
    started = time.time()
    device = device or detect_runtime()["device"]
    state = {"duration": 0.0, "processed": 0.0, "eta_total": 0}

    def progress(stage: str, message: str, detail: dict[str, Any] | None = None) -> None:
        if _is_cancelled(job_id):
            raise AnalysisCancelled()
        detail = detail or {}
        if detail.get("duration"):
            state["duration"] = float(detail["duration"])
            state["eta_total"] = estimate_analysis_seconds(
                state["duration"], model_name, device
            )
        if detail.get("processed_audio_sec") is not None:
            state["processed"] = float(detail["processed_audio_sec"])
        elapsed = time.time() - started
        remain = remaining_seconds(
            elapsed,
            state["processed"],
            state["duration"],
            state["eta_total"] or estimate_analysis_seconds(state["duration"] or 600, model_name, device),
        )
        eta_label = format_eta(remain)
        display = message
        if stage not in {"done", "error"}:
            display = f"{message} / 残り{eta_label}"
        _update(
            job_id,
            stage=stage,
            message=display,
            remaining_seconds=remain,
            eta_label=eta_label,
            eta_total_seconds=state["eta_total"],
        )

    return progress


def _status_map(sources: dict[str, SourceResult]) -> dict[str, dict[str, str]]:
    return {key: value.as_status() for key, value in sources.items()}


def run_analysis(
    url: str,
    store: Storage,
    work_root: Path,
    uploads: dict[str, Path] | None = None,
    progress=None,
    model_name: str | None = None,
    should_cancel=None,
    device: str | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    model_name = normalize_model_name(model_name)
    target = resolve_target(url, platform)
    video_id = target["video_id"]
    work_dir = Path(work_root) / video_id
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_notify = progress or (lambda stage, message, detail=None: None)

    def cancelled() -> bool:
        return bool(should_cancel and should_cancel())

    def notify(stage: str, message: str, detail: dict[str, Any] | None = None) -> None:
        if cancelled():
            raise AnalysisCancelled()
        raw_notify(stage, message, detail)
        if cancelled():
            raise AnalysisCancelled()

    try:
        return _run_analysis_body(
            url,
            store,
            work_dir,
            video_id,
            uploads,
            notify,
            model_name,
            cancelled,
            device,
            target["platform"],
        )
    except AnalysisCancelled:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise


def _run_analysis_body(
    url: str,
    store: Storage,
    work_dir: Path,
    video_id: str,
    uploads: dict[str, Path] | None,
    notify,
    model_name: str,
    cancelled,
    device: str | None = None,
    platform: str = "youtube",
) -> dict[str, Any]:
    source_name = "Twitch" if platform == "twitch" else "YouTube"
    notify("fetch", f"{source_name}からデータを取得しています")
    fetched_raw = (
        fetch_from_twitch(video_id, work_dir, notify)
        if platform == "twitch"
        else fetch_from_youtube(video_id, work_dir, notify)
    )
    fetched = {
        "audio": fetched_raw["audio"],
        "chat": fetched_raw["chat"],
        "comments": fetched_raw["comments"],
    }
    uploaded: dict[str, SourceResult] = {}
    duration = fetched_raw.get("duration")
    uploads = uploads or {}
    if uploads.get("audio"):
        uploaded["audio"] = SourceResult(status="ok", path=str(uploads["audio"]), detail="手元の音声を使います")
    if uploads.get("chat"):
        items = load_chat_file(uploads["chat"])
        uploaded["chat"] = SourceResult(status="ok", items=items, detail=f"手元のチャット {len(items)} 件")
    if platform != "twitch" and uploads.get("comments"):
        records = load_comment_records(uploads["comments"], duration=duration)
        uploaded["comments"] = SourceResult(
            status="ok",
            items=records,
            detail=f"手元のコメント {len(records)} 件",
        )
    sources = merge_source_results(fetched, uploaded)
    audio = sources["audio"]
    if not duration and audio.status == "ok" and audio.path:
        duration = probe_duration(audio.path)
    if duration:
        notify("fetch", "動画の長さを確認しました", {"duration": duration})

    transcript: list[dict[str, Any]] = []
    model_info: dict[str, str] = {}
    if audio.status == "ok" and audio.path:
        notify("transcribe", "Whisperで文字起こししています")
        try:
            transcript = transcribe_audio(
                audio.path,
                duration,
                notify,
                model_info,
                model_name,
                should_cancel=cancelled,
                device=device,
            )
            sources["transcript"] = SourceResult(status="ok", detail=f"文字起こし {len(transcript)} 区間")
        except AnalysisCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            sources["transcript"] = SourceResult(status="failed", detail=f"文字起こしに失敗しました: {exc}")
    else:
        sources["transcript"] = SourceResult(status="failed", detail="音声がないため文字起こしできません")

    chat_items = sources["chat"].items if sources["chat"].status == "ok" else []
    comment_records = sources["comments"].items if sources["comments"].status == "ok" else []
    comment_items = mentions_from_records(comment_records)
    if duration:
        chat_items = [item for item in chat_items if float(item["t"]) <= float(duration) + 1]
        comment_items = [item for item in comment_items if float(item["t"]) <= float(duration) + 1]
    notify("analyze", "見どころを集計しています")
    highlights = find_highlights(chat_items, comment_items, transcript, duration)
    payload = {
        "video_id": video_id,
        "platform": platform,
        "url": analysis_watch_url(video_id, platform=platform),
        "title": fetched_raw.get("title") or video_id,
        "duration": duration,
        "streamed_at": fetched_raw.get("streamed_at"),
        "channel": fetched_raw.get("channel"),
        "status": "done",
        "source_status": _status_map(sources),
        "model_info": "/".join(part for part in [model_info.get("model"), model_info.get("device")] if part),
        "highlights": highlights,
        "transcript": transcript,
        "chat": chat_items,
        "comments": comment_items,
        "comment_texts": comment_records,
        "superchat_checked": True,
    }
    if cancelled():
        raise AnalysisCancelled()
    store.save_analysis(payload)
    shutil.rmtree(work_dir, ignore_errors=True)
    notify("done", "解析が完了しました")
    return payload


RETRY_SOURCES = {"audio", "chat", "comments", "transcript"}
RETRY_LABELS = {
    "audio": "音声",
    "chat": "チャット",
    "comments": "通常コメント",
    "transcript": "文字起こし",
}


def _saved_model_device(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    raw = str(payload.get("model_info") or "")
    model, _, device = raw.partition("/")
    return (model or None), (device or None)


def _refresh_highlights(payload: dict[str, Any]) -> None:
    payload["highlights"] = find_highlights(
        payload.get("chat") or [],
        payload.get("comments") or [],
        payload.get("transcript") or [],
        payload.get("duration"),
    )


def retry_source(
    video_id: str,
    source: str,
    store: Storage,
    work_root: Path,
    progress=None,
    model_name: str | None = None,
    should_cancel=None,
    device: str | None = None,
) -> dict[str, Any]:
    if source not in RETRY_SOURCES:
        raise ValueError("再取得できる項目ではありません")
    payload = store.get_analysis(video_id)
    if not payload:
        raise ValueError("解析結果がありません")
    if source == "comments" and (payload.get("platform") or "youtube") == "twitch":
        raise ValueError("Twitchではコメント欄を使いません")

    work_dir = Path(work_root) / video_id / f"retry-{source}"
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_notify = progress or (lambda stage, message, detail=None: None)

    def cancelled() -> bool:
        return bool(should_cancel and should_cancel())

    def notify(stage: str, message: str, detail: dict[str, Any] | None = None) -> None:
        if cancelled():
            raise AnalysisCancelled()
        raw_notify(stage, message, detail)
        if cancelled():
            raise AnalysisCancelled()

    saved_model, saved_device = _saved_model_device(payload)
    model_name = normalize_model_name(model_name or saved_model)
    device = device or saved_device
    source_status = dict(payload.get("source_status") or {})
    duration = payload.get("duration")
    label = RETRY_LABELS[source]

    try:
        notify("fetch", f"{label}を再取得しています")
        if source == "chat":
            result = fetch_chat(video_id, work_dir / "chat", notify)
            source_status["chat"] = result.as_status()
            if result.status == "ok":
                items = result.items
                if duration:
                    items = [item for item in items if float(item["t"]) <= float(duration) + 1]
                payload["chat"] = items
                payload["superchat_checked"] = True
        elif source == "comments":
            if (payload.get("platform") or "youtube") == "twitch":
                raise ValueError("Twitchではコメント欄を使いません")
            result = fetch_comments(video_id, work_dir / "comments", duration, notify)
            source_status["comments"] = result.as_status()
            if result.status == "ok":
                records = result.items
                mentions = mentions_from_records(records)
                if duration:
                    mentions = [item for item in mentions if float(item["t"]) <= float(duration) + 1]
                payload["comment_texts"] = records
                payload["comments"] = mentions
        else:
            audio = fetch_audio(video_id, work_dir / "audio", notify)
            source_status["audio"] = audio.as_status()
            if audio.status == "ok" and audio.path:
                if not duration:
                    duration = probe_duration(audio.path)
                    payload["duration"] = duration
                notify("transcribe", "Whisperで文字起こししています")
                model_info: dict[str, str] = {}
                try:
                    transcript = transcribe_audio(
                        audio.path,
                        duration,
                        notify,
                        model_info,
                        model_name,
                        should_cancel=cancelled,
                        device=device,
                    )
                    payload["transcript"] = transcript
                    payload["model_info"] = "/".join(
                        part for part in [model_info.get("model"), model_info.get("device")] if part
                    )
                    source_status["transcript"] = {
                        "status": "ok",
                        "detail": f"文字起こし {len(transcript)} 区間",
                    }
                except AnalysisCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    source_status["transcript"] = {
                        "status": "failed",
                        "detail": f"文字起こしに失敗しました: {exc}",
                    }
            elif source == "transcript":
                source_status["transcript"] = {
                    "status": "failed",
                    "detail": "音声がないため文字起こしできません",
                }

        payload["source_status"] = source_status
        _refresh_highlights(payload)
        if cancelled():
            raise AnalysisCancelled()
        store.save_analysis(payload)
        failed = (source_status.get(source) or {}).get("status") != "ok"
        if source in {"audio", "transcript"} and (source_status.get("transcript") or {}).get("status") != "ok":
            failed = True
        notify("done", f"{label}を再取得できませんでした" if failed else f"{label}を再取得しました")
        return payload
    except AnalysisCancelled:
        raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def start_retry_job(
    video_id: str,
    source: str,
    store: Storage,
    work_root: Path,
    model_name: str | None = None,
    device: str | None = None,
) -> tuple[str, bool]:
    if source not in RETRY_SOURCES:
        raise ValueError("再取得できる項目ではありません")
    global _ACTIVE_JOB_ID
    with _LOCK:
        if _ACTIVE_JOB_ID:
            active = _JOBS.get(_ACTIVE_JOB_ID)
            if active and active.get("status") in {"queued", "running", "cancelling"}:
                return _ACTIVE_JOB_ID, True
        job_id = uuid.uuid4().hex
        _JOBS[job_id] = {
            "id": job_id,
            "status": "queued",
            "stage": "queued",
            "message": f"{RETRY_LABELS[source]}を再取得しています",
            "video_id": video_id,
            "source": source,
            "model": model_name,
            "device": device,
        }
        _CANCEL_EVENTS[job_id] = threading.Event()
        _ACTIVE_JOB_ID = job_id

    saved = store.get_analysis(video_id) or {}
    saved_model, saved_device = _saved_model_device(saved)
    progress_model = normalize_model_name(model_name or saved_model)
    progress_device = device or saved_device

    def worker() -> None:
        global _ACTIVE_JOB_ID
        with _WORKER:
            try:
                if _is_cancelled(job_id):
                    _update(job_id, status="cancelled", stage="cancelled", message="再取得を中断しました")
                else:
                    _update(job_id, status="running", stage="start", message="再取得を開始しました")
                    try:
                        result = retry_source(
                            video_id,
                            source,
                            store,
                            work_root,
                            _progress_for(job_id, progress_model, progress_device),
                            model_name,
                            should_cancel=lambda: _is_cancelled(job_id),
                            device=device,
                        )
                        if _is_cancelled(job_id):
                            raise AnalysisCancelled()
                        status = (result.get("source_status") or {}).get(source) or {}
                        ok = status.get("status") == "ok"
                        if source in {"audio", "transcript"}:
                            ok = ((result.get("source_status") or {}).get("transcript") or {}).get("status") == "ok"
                        _update(
                            job_id,
                            status="done",
                            stage="done",
                            message=(
                                f"{RETRY_LABELS[source]}を再取得しました"
                                if ok
                                else status.get("detail") or f"{RETRY_LABELS[source]}を再取得できませんでした"
                            ),
                            video_id=video_id,
                            result=result,
                        )
                    except AnalysisCancelled:
                        _update(job_id, status="cancelled", stage="cancelled", message="再取得を中断しました")
                    except Exception as exc:  # noqa: BLE001
                        if _is_cancelled(job_id):
                            _update(job_id, status="cancelled", stage="cancelled", message="再取得を中断しました")
                        else:
                            _update(job_id, status="error", stage="error", message=str(exc), error=str(exc))
            finally:
                with _LOCK:
                    _CANCEL_EVENTS.pop(job_id, None)
                    if _ACTIVE_JOB_ID == job_id:
                        _ACTIVE_JOB_ID = None

    threading.Thread(target=worker, daemon=True).start()
    return job_id, False


def start_analysis_job(
    url: str,
    store: Storage,
    work_root: Path,
    uploads: dict[str, Path] | None = None,
    model_name: str | None = None,
    device: str | None = None,
    platform: str | None = None,
) -> tuple[str, bool]:
    model_name = normalize_model_name(model_name)
    global _ACTIVE_JOB_ID
    with _LOCK:
        if _ACTIVE_JOB_ID:
            active = _JOBS.get(_ACTIVE_JOB_ID)
            if active and active.get("status") in {"queued", "running", "cancelling"}:
                return _ACTIVE_JOB_ID, True
        job_id = uuid.uuid4().hex
        _JOBS[job_id] = {
            "id": job_id,
            "status": "queued",
            "stage": "queued",
            "message": "解析を開始しています",
            "url": url,
            "platform": platform or "youtube",
            "model": model_name,
            "device": device,
        }
        _CANCEL_EVENTS[job_id] = threading.Event()
        _ACTIVE_JOB_ID = job_id

    def worker() -> None:
        global _ACTIVE_JOB_ID
        with _WORKER:
            try:
                if _is_cancelled(job_id):
                    _update(job_id, status="cancelled", stage="cancelled", message="解析を中断しました")
                else:
                    _update(job_id, status="running", stage="start", message="解析を開始しました")
                    try:
                        result = run_analysis(
                            url,
                            store,
                            work_root,
                            uploads,
                            _progress_for(job_id, model_name, device),
                            model_name,
                            should_cancel=lambda: _is_cancelled(job_id),
                            device=device,
                            platform=platform,
                        )
                        if _is_cancelled(job_id):
                            raise AnalysisCancelled()
                        _update(
                            job_id,
                            status="done",
                            stage="done",
                            message="解析が完了しました",
                            video_id=result["video_id"],
                            result=result,
                        )
                    except AnalysisCancelled:
                        _update(job_id, status="cancelled", stage="cancelled", message="解析を中断しました")
                    except Exception as exc:  # noqa: BLE001
                        if _is_cancelled(job_id):
                            _update(job_id, status="cancelled", stage="cancelled", message="解析を中断しました")
                        else:
                            _update(job_id, status="error", stage="error", message=str(exc), error=str(exc))
            finally:
                for path in (uploads or {}).values():
                    parent = Path(path).parent
                    if parent.name.startswith("upload-"):
                        shutil.rmtree(parent, ignore_errors=True)
                with _LOCK:
                    _CANCEL_EVENTS.pop(job_id, None)
                    if _ACTIVE_JOB_ID == job_id:
                        _ACTIVE_JOB_ID = None

    threading.Thread(target=worker, daemon=True).start()
    return job_id, False
