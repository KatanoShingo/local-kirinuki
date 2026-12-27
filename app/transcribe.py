from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from app.config import model_dir
from app.cuda_paths import add_cuda_dll_dirs
from app.errors import AnalysisCancelled
from app.hardware import detect_runtime
from app.whisper_cpp import ensure_ggml_model, ensure_vad_model, transcribe_cpp_chunk

ProgressFn = Callable[..., None]

WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo")
DEFAULT_CUDA_MODEL = "large-v3-turbo"
DEFAULT_CPU_MODEL = "small"
DEVICE_LABELS = {"cuda": "GPU", "cpu": "CPU"}

_MODEL = None
_MODEL_INFO: dict[str, str] = {}


def normalize_model_name(model_name: str | None) -> str:
    name = (model_name or "").strip() or DEFAULT_CUDA_MODEL
    if name not in WHISPER_MODELS:
        raise ValueError("選べるWhisperレベルではありません")
    return name


def normalize_device(device: str | None) -> str | None:
    """空なら None（GPUを試して、だめならCPU）。"""
    name = (device or "").strip().lower()
    if not name:
        return None
    if name not in DEVICE_LABELS:
        raise ValueError("選べる装置はGPUかCPUです")
    return name


def plan_audio_chunks(
    duration: float,
    chunk_sec: float = 180.0,
    overlap_sec: float = 2.0,
) -> list[tuple[float, float]]:
    if duration <= 0:
        return [(0.0, chunk_sec)]
    chunks: list[tuple[float, float]] = []
    start = 0.0
    while start < duration:
        end = min(duration, start + chunk_sec)
        chunks.append((start, end))
        if end >= duration:
            break
        start = max(0.0, end - overlap_sec)
    return chunks


def merge_chunk_segments(
    chunks: list[tuple[float, list[dict[str, Any]]]],
    overlap_sec: float = 2.0,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for chunk_start, segments in chunks:
        for segment in segments:
            item = {
                "start": float(segment["start"]) + chunk_start,
                "end": float(segment["end"]) + chunk_start,
                "text": str(segment.get("text") or "").strip(),
            }
            if not item["text"]:
                continue
            if merged:
                prev = merged[-1]
                close = abs(item["start"] - prev["start"]) <= overlap_sec + 0.35
                same_text = item["text"] == prev["text"]
                if close and same_text:
                    prev["end"] = max(prev["end"], item["end"])
                    continue
            merged.append(item)
    return merged


def probe_duration(audio_path: str | Path) -> float | None:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        output = subprocess.check_output(command, text=True, stderr=subprocess.STDOUT).strip()
        return float(output)
    except Exception:  # noqa: BLE001
        return None


def _extract_chunk(audio_path: Path, start: float, end: float, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-to",
        f"{end:.3f}",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-vn",
        str(dest),
    ]
    subprocess.check_call(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _load_model(
    progress: ProgressFn | None = None,
    model_name: str | None = None,
    device: str | None = None,
) -> tuple[Any, dict[str, str]]:
    global _MODEL, _MODEL_INFO
    selected = normalize_model_name(model_name)
    wanted = normalize_device(device)
    if (
        _MODEL is not None
        and _MODEL_INFO.get("requested_model") == selected
        and wanted in (None, _MODEL_INFO.get("device"))
    ):
        return _MODEL, _MODEL_INFO
    add_cuda_dll_dirs()
    from faster_whisper import WhisperModel

    attempts = [
        {"model": selected, "device": "cuda", "compute_type": "float16"},
        {"model": selected, "device": "cpu", "compute_type": "int8"},
    ]
    if selected != DEFAULT_CPU_MODEL:
        attempts.append({"model": DEFAULT_CPU_MODEL, "device": "cpu", "compute_type": "int8"})
    if wanted:
        attempts = [attempt for attempt in attempts if attempt["device"] == wanted]
    last_error = None
    for attempt in attempts:
        try:
            if progress:
                progress("model", f"{attempt['model']} を {DEVICE_LABELS[attempt['device']]} で準備しています")
            model = WhisperModel(
                attempt["model"],
                device=attempt["device"],
                compute_type=attempt["compute_type"],
                download_root=str(model_dir()),
            )
            _MODEL = model
            _MODEL_INFO = {
                "model": attempt["model"],
                "requested_model": selected,
                "device": attempt["device"],
                "compute_type": attempt["compute_type"],
                "language": "ja",
            }
            return _MODEL, _MODEL_INFO
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    where = f"{DEVICE_LABELS[wanted]}で" if wanted else ""
    raise RuntimeError(f"Whisperモデルを{where}読み込めませんでした: {last_error}")


def transcribe_audio(
    audio_path: str | Path,
    duration: float | None,
    progress: ProgressFn | None,
    model_info_out: dict[str, str],
    model_name: str | None = None,
    should_cancel=None,
    device: str | None = None,
) -> list[dict[str, Any]]:
    def check_cancel() -> None:
        if should_cancel and should_cancel():
            raise AnalysisCancelled()

    path = Path(audio_path)
    probed = probe_duration(path)
    total = float(duration or probed or 0)
    chunks = plan_audio_chunks(total if total > 0 else 600.0)
    check_cancel()
    runtime = detect_runtime()
    backend = runtime.get("backend") or "faster-whisper"
    wanted = normalize_device(device)
    use_gpu = (wanted or runtime["device"]) == "cuda"
    if wanted == "cuda" and runtime["device"] != "cuda":
        raise RuntimeError("WhisperモデルをGPUで読み込めませんでした")
    if backend == "whisper-cpp":
        selected = normalize_model_name(model_name)
        model_info_out.update(
            {
                "model": selected,
                "requested_model": selected,
                "device": "cuda" if use_gpu else "cpu",
                "compute_type": "whisper.cpp",
                "language": "ja",
            }
        )
        if progress:
            label = DEVICE_LABELS["cuda" if use_gpu else "cpu"]
            progress("model", f"{selected} を {label} で準備しています")
        try:
            ensure_ggml_model(selected)
            ensure_vad_model()
        except AnalysisCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            where = "GPU" if use_gpu else "CPU"
            raise RuntimeError(f"Whisperモデルを{where}で読み込めませんでした: {exc}") from exc
        model = None
        info = dict(model_info_out)
    else:
        model, info = _load_model(progress, model_name, device)
        model_info_out.update(info)
    work = path.parent / "chunks"
    work.mkdir(parents=True, exist_ok=True)
    collected: list[tuple[float, list[dict[str, Any]]]] = []
    for index, (start, end) in enumerate(chunks, start=1):
        check_cancel()
        if progress:
            progress(
                "transcribe",
                f"文字起こし {index}/{len(chunks)}",
                {"processed_audio_sec": start, "total_audio_sec": total, "duration": total},
            )
        chunk_path = work / f"chunk_{index:04d}.wav"
        _extract_chunk(path, start, end, chunk_path)
        check_cancel()
        if backend == "whisper-cpp":
            try:
                chunk_segments = transcribe_cpp_chunk(
                    chunk_path,
                    model_name or DEFAULT_CUDA_MODEL,
                    use_gpu=use_gpu,
                    should_cancel=should_cancel,
                )
            except AnalysisCancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                where = "GPU" if use_gpu else "CPU"
                raise RuntimeError(f"Whisperモデルを{where}で読み込めませんでした: {exc}") from exc
            if progress:
                progress(
                    "transcribe",
                    f"文字起こし {index}/{len(chunks)}",
                    {"processed_audio_sec": end, "total_audio_sec": total, "duration": total},
                )
        else:
            segments, _ = model.transcribe(
                str(chunk_path),
                language="ja",
                task="transcribe",
                vad_filter=True,
                beam_size=5,
            )
            chunk_segments = []
            for segment_index, segment in enumerate(segments, start=1):
                check_cancel()
                chunk_segments.append(
                    {"start": float(segment.start), "end": float(segment.end), "text": segment.text.strip()}
                )
                if progress and segment_index % 4 == 0:
                    processed = start + float(segment.end)
                    progress(
                        "transcribe",
                        f"文字起こし {index}/{len(chunks)}（{segment_index}区間）",
                        {"processed_audio_sec": processed, "total_audio_sec": total, "duration": total},
                    )
        collected.append((start, chunk_segments))
        chunk_path.unlink(missing_ok=True)
    return merge_chunk_segments(collected, overlap_sec=2.0)


def current_model_info() -> dict[str, str]:
    return dict(_MODEL_INFO)
