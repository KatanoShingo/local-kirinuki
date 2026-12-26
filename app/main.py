from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import HOST, ROOT, data_dir, db_path, work_dir
from app.estimate import estimate_analysis_seconds, format_eta
from app.hardware import detect_runtime
from app.highlights import (
    align_highlight_starts,
    chat_timeline,
    find_highlights,
    search_chat,
    search_comments,
    search_transcript,
    split_queries,
)
from app.jobs import cancel_job, get_active_job, get_job, start_analysis_job, start_retry_job
from app.listen import APP_ID
from app.mcp_config import mcp_client_config
from app.sources import (
    analysis_watch_url,
    describe_fetch_error,
    fetch_chat,
    fetch_comments,
    fetch_metadata,
    mentions_from_records,
    resolve_target,
)
from app.storage import Storage
from app.timeutil import format_timestamp
from app.transcribe import (
    DEFAULT_CPU_MODEL,
    DEFAULT_CUDA_MODEL,
    WHISPER_MODELS,
    normalize_device,
    normalize_model_name,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(store: Storage | None = None) -> FastAPI:
    storage = store or Storage(db_path())
    app = FastAPI(title="見どころチェッカー", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(STATIC_DIR / "favicon.ico")

    @app.get("/api/health")
    def health(request: Request):
        return {
            "ok": True,
            "app": APP_ID,
            "root": str(ROOT),
            "host": request.url.hostname or HOST,
            "port": request.url.port,
        }

    @app.get("/api/mcp-config")
    def mcp_config():
        return mcp_client_config()

    @app.get("/api/system")
    def system_info():
        runtime = detect_runtime()
        default_model = DEFAULT_CUDA_MODEL if runtime["device"] == "cuda" else DEFAULT_CPU_MODEL
        return {
            **runtime,
            "language": "ja",
            "language_label": "日本語のみ",
            "models": list(WHISPER_MODELS),
            "default_model": default_model,
        }

    @app.get("/api/estimate")
    def estimate(url: str, model: str = "", device: str = "", platform: str = "youtube"):
        try:
            target = resolve_target(url, platform)
            video_id = target["video_id"]
            model_name = normalize_model_name(model or None)
            device_name = normalize_device(device)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        runtime = detect_runtime()
        try:
            meta = fetch_metadata(video_id)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=describe_fetch_error("動画情報", exc)) from exc
        duration = float(meta.get("duration") or 0)
        device_name = device_name or runtime["device"]
        eta_seconds = estimate_analysis_seconds(duration, model_name, device_name)
        return {
            "video_id": video_id,
            "platform": target["platform"],
            "title": meta.get("title") or video_id,
            "duration": duration,
            "model": model_name,
            "device": device_name,
            "eta_seconds": eta_seconds,
            "eta_label": format_eta(eta_seconds),
        }

    @app.get("/api/analyses")
    def list_analyses():
        rows = storage.list_analyses()
        if storage.readonly:
            return rows
        for row in rows:
            if row.get("streamed_at") and row.get("channel"):
                continue
            try:
                meta = fetch_metadata(row["video_id"])
            except Exception:  # noqa: BLE001
                continue
            streamed_at = meta.get("streamed_at")
            if streamed_at and not row.get("streamed_at"):
                storage.set_streamed_at(row["video_id"], streamed_at)
                row["streamed_at"] = streamed_at
            channel = meta.get("channel")
            if channel and not row.get("channel"):
                storage.set_channel(row["video_id"], channel)
                row["channel"] = channel
        return rows

    @app.get("/api/analyses/{video_id}")
    def get_analysis(video_id: str, bin_sec: int | None = Query(None, ge=10, le=3600)):
        payload = storage.get_analysis(video_id)
        if not payload:
            raise HTTPException(status_code=404, detail="解析結果がありません")
        payload["watch_url"] = analysis_watch_url(video_id, platform=payload.get("platform"))
        chat = payload.get("chat") or []
        transcript = payload.get("transcript") or []
        duration = payload.get("duration")
        if bin_sec and chat:
            payload["highlights"] = find_highlights(
                chat, payload.get("comments") or [], transcript, duration, bin_sec
            )
        else:
            payload["highlights"] = align_highlight_starts(payload.get("highlights") or [], transcript)
        payload["chat_timeline"] = chat_timeline(chat, duration, bin_sec)
        payload["superchats"] = [
            {"t": item["t"], "text": item["text"], "amount": item.get("amount") or ""}
            for item in payload.get("chat") or []
            if item.get("kind") == "superchat"
        ]
        return payload

    @app.delete("/api/analyses/{video_id}")
    def delete_analysis(video_id: str):
        storage.delete_analysis(video_id)
        return {"ok": True}

    @app.get("/api/analyses/{video_id}/search")
    def search_analysis(video_id: str, q: str = "", scope: str = "all"):
        payload = storage.get_analysis(video_id)
        if not payload:
            raise HTTPException(status_code=404, detail="解析結果がありません")
        queries = split_queries(q)
        hits: list[dict] = []
        if scope in {"all", "transcript"}:
            hits.extend(search_transcript(payload["transcript"], queries))
        if scope in {"all", "comments"}:
            records = payload.get("comment_texts") or [
                {"text": item["text"], "timestamps": [item["t"]]} for item in payload.get("comments") or []
            ]
            hits.extend(search_comments(records, queries))
        if scope in {"all", "chat"}:
            hits.extend(search_chat(payload.get("chat") or [], queries))
        for hit in hits:
            start = hit.get("start")
            hit["watch_url"] = analysis_watch_url(
                video_id,
                max(0, start - 8) if start is not None else None,
                platform=payload.get("platform"),
            )
            if start is not None:
                hit["label"] = format_timestamp(start)
        return {
            "video_id": video_id,
            "query": q,
            "scope": scope,
            "hits": hits,
            "comment_texts_saved": bool(payload.get("comment_texts")),
        }

    @app.post("/api/analyses/{video_id}/chat/refresh")
    def refresh_chat(video_id: str):
        payload = storage.get_analysis(video_id)
        if not payload:
            raise HTTPException(status_code=404, detail="解析結果がありません")
        chat_dir = work_dir() / video_id / "chat-refresh"
        result = fetch_chat(video_id, chat_dir)
        shutil.rmtree(chat_dir, ignore_errors=True)
        if result.status != "ok":
            raise HTTPException(status_code=502, detail=result.detail or "チャットを取得できませんでした")
        items = result.items
        duration = payload.get("duration")
        if duration:
            items = [item for item in items if float(item["t"]) <= float(duration) + 1]
        payload["chat"] = items
        payload["superchat_checked"] = True
        source_status = payload.get("source_status") or {}
        source_status["chat"] = result.as_status()
        payload["source_status"] = source_status
        storage.save_analysis(payload)
        count = sum(1 for item in items if item.get("kind") == "superchat")
        label = "ビッツ" if (payload.get("platform") or "youtube") == "twitch" else "スーパーチャット"
        return {"ok": True, "count": count, "detail": f"{label} {count} 件"}

    @app.post("/api/analyses/{video_id}/comments/refresh")
    def refresh_comments(video_id: str):
        payload = storage.get_analysis(video_id)
        if not payload:
            raise HTTPException(status_code=404, detail="解析結果がありません")
        if (payload.get("platform") or "youtube") == "twitch":
            raise HTTPException(status_code=400, detail="Twitchではコメント欄を使いません")
        result = fetch_comments(video_id, work_dir() / video_id / "comments", payload.get("duration"))
        if result.status != "ok":
            raise HTTPException(status_code=502, detail=result.detail or "コメントを取得できませんでした")
        records = result.items
        mentions = mentions_from_records(records)
        payload["comment_texts"] = records
        payload["comments"] = mentions
        source_status = payload.get("source_status") or {}
        source_status["comments"] = result.as_status()
        payload["source_status"] = source_status
        storage.save_analysis(payload)
        return {"ok": True, "count": len(records), "detail": result.detail}

    @app.post("/api/analyses/{video_id}/retry")
    def retry_analysis(
        video_id: str,
        source: str = Form(...),
        model: str = Form(""),
        device: str = Form(""),
    ):
        payload = storage.get_analysis(video_id)
        if not payload:
            raise HTTPException(status_code=404, detail="解析結果がありません")
        try:
            model_name = normalize_model_name(model) if model else None
            device_name = normalize_device(device)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if device_name == "cuda" and detect_runtime()["device"] != "cuda":
            raise HTTPException(status_code=400, detail="GPUが使えないため、CPUを選んでください")
        active = get_active_job()
        if active:
            return {
                "job_id": active["job_id"],
                "video_id": active.get("video_id") or video_id,
                "already_running": True,
                "message": active.get("message") or "解析中です",
            }
        try:
            job_id, already_running = start_retry_job(
                video_id,
                source,
                storage,
                work_dir(),
                model_name,
                device=device_name,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job_id": job_id, "video_id": video_id, "already_running": already_running}

    @app.post("/api/analyze")
    async def analyze(
        url: str = Form(...),
        model: str = Form("large-v3-turbo"),
        device: str = Form(""),
        platform: str = Form("youtube"),
        audio: UploadFile | None = File(None),
        chat: UploadFile | None = File(None),
        comments: UploadFile | None = File(None),
    ):
        try:
            target = resolve_target(url, platform)
            video_id = target["video_id"]
            model_name = normalize_model_name(model)
            device_name = normalize_device(device)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if device_name == "cuda" and detect_runtime()["device"] != "cuda":
            raise HTTPException(status_code=400, detail="GPUが使えないため、CPUを選んでください")
        active = get_active_job()
        if active:
            return {
                "job_id": active["job_id"],
                "video_id": active.get("video_id") or video_id,
                "already_running": True,
                "message": active.get("message") or "解析中です",
            }
        upload_dir = work_dir() / f"upload-{video_id}"
        if upload_dir.exists():
            shutil.rmtree(upload_dir, ignore_errors=True)
        upload_dir.mkdir(parents=True, exist_ok=True)
        uploads: dict[str, Path] = {}
        upload_keys = {"audio": audio, "chat": chat}
        if target["platform"] != "twitch":
            upload_keys["comments"] = comments
        for key, uploaded in upload_keys.items():
            if uploaded is None or not uploaded.filename:
                continue
            dest = upload_dir / uploaded.filename
            dest.write_bytes(await uploaded.read())
            uploads[key] = dest
        job_id, already_running = start_analysis_job(
            url,
            storage,
            work_dir(),
            uploads or None,
            model_name,
            device=device_name,
            platform=target["platform"],
        )
        return {"job_id": job_id, "video_id": video_id, "already_running": already_running}

    @app.get("/api/jobs/active")
    def active_job():
        job = get_active_job()
        if not job:
            return {"job_id": None}
        job.pop("result", None)
        return job

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="ジョブがありません")
        job.pop("result", None)
        return job

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_analysis(job_id: str):
        job = cancel_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="ジョブがありません")
        job.pop("result", None)
        return job

    return app


app = create_app()


def main() -> None:
    import threading
    import time
    import webbrowser

    import uvicorn

    from app.config import PORT
    from app.listen import find_running_url, listen_url, pick_listen_port

    data_dir()
    running = find_running_url()
    if running:
        print("すでに起動しています。ブラウザを開きます。")
        print(running)
        webbrowser.open(running)
        return

    port, already_running = pick_listen_port()
    url = listen_url(port)
    if already_running:
        print("すでに起動しています。ブラウザを開きます。")
        print(url)
        webbrowser.open(url)
        return
    if port != PORT:
        print(f"{PORT}番は別のアプリが使っているので、{url} で起動します。")
    else:
        print(f"{url} で起動します。")

    def open_when_ready() -> None:
        deadline = time.time() + 20
        while time.time() < deadline:
            if find_running_url(start_port=port, span=1):
                webbrowser.open(url)
                return
            time.sleep(0.2)
        webbrowser.open(url)

    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=port, reload=False)
    print("サーバーを終了しました。")


if __name__ == "__main__":
    main()
