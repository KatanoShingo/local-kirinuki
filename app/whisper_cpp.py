from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from app.config import ROOT, model_dir
from app.whisper_cpp_pins import (
    GGML_MODEL_SHA256,
    GGML_MODEL_URLS,
    VAD_MODEL_NAME,
    VAD_MODEL_SHA256,
    VAD_MODEL_URL,
    WHISPER_CLI_CPU_SHA256,
    WHISPER_CLI_CPU_URL,
    WHISPER_CLI_VULKAN_SHA256,
    WHISPER_CLI_VULKAN_URL,
)

DOWNLOAD_TIMEOUT_SEC = 30
_VERIFIED_FILES: dict[str, tuple[int, int, str]] = {}


def read_whisper_cpp_json(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        # whisper.cpp は日本語の途中で切れた UTF-8 を JSON に書くことがある。
        text = raw.decode("utf-8", errors="replace")
    payload = json.loads(text)
    return payload if isinstance(payload, dict) else {}


def parse_whisper_cpp_json(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    for item in (payload or {}).get("transcription") or []:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        offsets = item.get("offsets") or {}
        segments.append(
            {
                "start": float(offsets.get("from") or 0) / 1000.0,
                "end": float(offsets.get("to") or 0) / 1000.0,
                "text": text,
            }
        )
    return segments


def whisper_cli_command(
    exe: Path,
    model_path: Path,
    wav_path: Path,
    vad_path: Path,
    output_prefix: Path,
    use_gpu: bool,
) -> list[str]:
    command = [
        str(exe),
        "-m",
        str(model_path),
        "-f",
        str(wav_path),
        "-l",
        "ja",
        "--vad",
        "-vm",
        str(vad_path),
        "-oj",
        "-of",
        str(output_prefix),
        "-bs",
        "5",
    ]
    if not use_gpu:
        command.append("--no-gpu")
    return command


def whisper_cli_exe(use_gpu: bool) -> Path:
    folders = ["whisper-vulkan"] if use_gpu else ["whisper-cpu", "whisper-vulkan"]
    for name in folders:
        folder = ROOT / "tools" / name
        if not folder.exists():
            continue
        matches = list(folder.rglob("whisper-cli.exe"))
        if matches:
            return matches[0]
    raise RuntimeError("whisper.cpp の実行ファイルがありません。setup.bat を実行してください")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_SEC) as response, dest.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def _file_stamp(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return (stat.st_size, int(stat.st_mtime_ns))


def _remember_verified(path: Path, sha256: str) -> None:
    size, mtime_ns = _file_stamp(path)
    _VERIFIED_FILES[str(path.resolve())] = (size, mtime_ns, sha256)


def _is_verified_unchanged(path: Path, sha256: str) -> bool:
    cached = _VERIFIED_FILES.get(str(path.resolve()))
    if not cached:
        return False
    size, mtime_ns = _file_stamp(path)
    return cached == (size, mtime_ns, sha256)


def ensure_file(url: str, dest: Path, sha256: str) -> Path:
    if dest.is_file() and _is_verified_unchanged(dest, sha256):
        return dest
    if dest.is_file() and sha256_file(dest) == sha256:
        _remember_verified(dest, sha256)
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    if tmp.exists():
        tmp.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        _download(url, tmp)
        if sha256_file(tmp) != sha256:
            tmp.unlink(missing_ok=True)
            dest.unlink(missing_ok=True)
            raise RuntimeError(f"{dest.name} のハッシュが一致しません")
        tmp.replace(dest)
        _remember_verified(dest, sha256)
        return dest
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def ensure_ggml_model(model_name: str) -> Path:
    selected = (model_name or "").strip() or "large-v3-turbo"
    if selected not in GGML_MODEL_URLS:
        raise ValueError("選べるWhisperレベルではありません")
    dest = model_dir() / f"ggml-{selected}.bin"
    return ensure_file(GGML_MODEL_URLS[selected], dest, GGML_MODEL_SHA256[selected])


def ensure_vad_model() -> Path:
    dest = model_dir() / VAD_MODEL_NAME
    return ensure_file(VAD_MODEL_URL, dest, VAD_MODEL_SHA256)


def transcribe_cpp_chunk(
    wav_path: Path,
    model_name: str,
    use_gpu: bool,
    should_cancel=None,
) -> list[dict[str, Any]]:
    exe = whisper_cli_exe(use_gpu)
    model_path = ensure_ggml_model(model_name)
    vad_path = ensure_vad_model()
    output_prefix = wav_path.with_suffix("")
    json_path = Path(str(output_prefix) + ".json")
    command = whisper_cli_command(exe, model_path, wav_path, vad_path, output_prefix, use_gpu)
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while process.poll() is None:
        if should_cancel and should_cancel():
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            from app.errors import AnalysisCancelled

            raise AnalysisCancelled()
        try:
            process.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            continue
    if process.returncode != 0:
        raise RuntimeError("WhisperモデルをGPUで読み込めませんでした" if use_gpu else "WhisperモデルをCPUで読み込めませんでした")
    payload = read_whisper_cpp_json(json_path)
    json_path.unlink(missing_ok=True)
    return parse_whisper_cpp_json(payload)


def _extract_cli_zip(archive: Path, dest_dir: Path) -> None:
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(dest_dir)
    if not list(dest_dir.rglob("whisper-cli.exe")):
        raise RuntimeError("whisper-cli.exe が配布物にありません")


def setup_radeon_runtime() -> None:
    vulkan_zip = ROOT / "tools" / "whisper-cli-windows-x64-vulkan.zip"
    cpu_zip = ROOT / "tools" / "whisper-cli-windows-x64-cpu.zip"
    try:
        ensure_file(WHISPER_CLI_VULKAN_URL, vulkan_zip, WHISPER_CLI_VULKAN_SHA256)
        _extract_cli_zip(vulkan_zip, ROOT / "tools" / "whisper-vulkan")
    except Exception:
        ensure_file(WHISPER_CLI_CPU_URL, cpu_zip, WHISPER_CLI_CPU_SHA256)
        _extract_cli_zip(cpu_zip, ROOT / "tools" / "whisper-cpu")
    ensure_ggml_model("large-v3-turbo")
    ensure_vad_model()
