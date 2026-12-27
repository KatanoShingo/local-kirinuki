# ラデオンでの Whisper 対応 実装計画

> **作業するエージェントへ:** タスクを順に進め、各ステップのチェックボックスを更新する。

**Goal:** 見どころチェッカーの文字起こしを、RX 6000 / 7000 / 9000 系のラデオンでも GPU 処理できるようにする。

**Architecture:** NVIDIA で CUDA が使えるときは今どおり faster-whisper を使う。CUDA が使えず対象ラデオンがあるときは、whisper.cpp の Vulkan 版 `whisper-cli` で文字起こしする。画面の GPU / CPU 選択と内部値 `cuda` / `cpu` はそのまま残し、実行時に経路を振り分ける。

**Tech Stack:** Python 3.11、faster-whisper、whisper.cpp `whisper-cli`（Windows Vulkan / CPU）、Windows `Win32_VideoController`、pytest。

設計書: `docs/superpowers/specs/2026-12-28-radeon-whisper-design.md`

## Global Constraints

- 返答、画面の文言、エラー文、コミットメッセージは日本語。
- コミットは利用者が「コミットして」と言ったときだけ行う。計画の中のコミット手順は実行しない。
- 画面の装置選択は GPU / CPU。内部の GPU 値は `cuda` のまま。
- GPU を選んだ処理が失敗したときは CPU に落とさない。エラー文は「GPUが使えないため、CPUを選んでください」。
- 対象は RX 6000 / 7000 / 9000 系の単体GPU。Windows 10 と Windows 11。
- `setup.bat` は Shift-JIS（cp932）で保存する。
- テストは `.\.venv\Scripts\python.exe -m pytest -q` で実行する。
- この開発PCは NVIDIA GeForce RTX 3060。ラデオン検出と振り分けはテストで模擬する。

## ファイル構成

| ファイル | 役割 |
|---|---|
| `app/whisper_cpp_pins.py` | 配布物の URL と SHA-256 |
| `app/hardware.py` | NVIDIA、ラデオン、Vulkan 可否を調べ、`device` と `backend` を返す |
| `app/whisper_cpp.py` | 実行ファイル確認、取得、JSON 読み取り、`whisper-cli` 実行 |
| `app/transcribe.py` | faster-whisper と whisper.cpp の振り分け |
| `app/estimate.py` | 変更しない。`device == "cuda"` のとき今の GPU 向け予測を使う |
| `app/main.py` | GPU 可否判定はそのまま `detect_runtime()["device"]` を見る |
| `app/static/app.js` | `info.device === "cuda"` の判定はそのまま使える |
| `setup.bat` | ラデオン機のとき whisper.cpp と ggml モデルを入れる |
| `.gitignore` | `tools/` を追加 |
| `README.md` | NVIDIA またはラデオン GPU の説明 |
| `tests/test_whisper_cpp_pins.py` | 固定値 |
| `tests/test_hardware.py` | ラデオン検出 |
| `tests/test_whisper_cpp.py` | JSON、コマンド、取得 |
| `tests/test_device.py` | 振り分けと GPU 失敗 |
| `tests/test_batch_files.py` | `setup.bat` のラデオン処理 |
| `tests/test_transcribe.py` | 区間結合は既存のまま |

`detect_runtime()` の戻り値に `backend` を足す。値は `"faster-whisper"` か `"whisper-cpp"`。`device` は今どおり `"cuda"` か `"cpu"`。

---

### Task 1: 配布物の固定値

**Files:**
- Create: `app/whisper_cpp_pins.py`
- Test: `tests/test_whisper_cpp_pins.py`

**Interfaces:**
- Produces: `WHISPER_CLI_VULKAN_URL`, `WHISPER_CLI_VULKAN_SHA256`, `WHISPER_CLI_CPU_URL`, `WHISPER_CLI_CPU_SHA256`, `GGML_MODEL_URLS`, `GGML_MODEL_SHA256`, `VAD_MODEL_URL`, `VAD_MODEL_SHA256`, `VAD_MODEL_NAME`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_whisper_cpp_pins.py` を新規作成する。

```python
from app.whisper_cpp_pins import (
    GGML_MODEL_SHA256,
    GGML_MODEL_URLS,
    VAD_MODEL_SHA256,
    VAD_MODEL_URL,
    WHISPER_CLI_CPU_SHA256,
    WHISPER_CLI_CPU_URL,
    WHISPER_CLI_VULKAN_SHA256,
    WHISPER_CLI_VULKAN_URL,
)
from app.transcribe import WHISPER_MODELS


def test_whisper_cli_pins_are_https_and_sha256():
    assert WHISPER_CLI_VULKAN_URL.startswith("https://")
    assert WHISPER_CLI_CPU_URL.startswith("https://")
    assert len(WHISPER_CLI_VULKAN_SHA256) == 64
    assert len(WHISPER_CLI_CPU_SHA256) == 64
    assert WHISPER_CLI_VULKAN_SHA256 == "dba378fc25326203b57b41476ecc81c2ab5881bcd46b4b1b2a2e4a184eeeea25"
    assert WHISPER_CLI_CPU_SHA256 == "34743845679c1bc0cd30b87efcc95b3393fdd936a2252e0bfd466e7e02438121"


def test_ggml_pins_cover_whisper_levels():
    assert set(GGML_MODEL_URLS) == set(WHISPER_MODELS)
    assert set(GGML_MODEL_SHA256) == set(WHISPER_MODELS)
    assert GGML_MODEL_URLS["large-v3-turbo"].endswith("/ggml-large-v3-turbo.bin")
    assert GGML_MODEL_SHA256["large-v3-turbo"] == "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69"
    assert VAD_MODEL_URL.endswith("/ggml-silero-v6.2.0.bin")
    assert VAD_MODEL_SHA256 == "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987"
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp_pins.py -q`
Expected: FAIL。`app.whisper_cpp_pins` が無い。

- [ ] **Step 3: 固定値を書く**

`app/whisper_cpp_pins.py` を新規作成する。

```python
from __future__ import annotations

WHISPER_CLI_VULKAN_URL = (
    "https://github.com/phonology024/babelscribe/releases/download/v0.4.0/"
    "whisper-cli-windows-x64-vulkan.zip"
)
WHISPER_CLI_VULKAN_SHA256 = "dba378fc25326203b57b41476ecc81c2ab5881bcd46b4b1b2a2e4a184eeeea25"
WHISPER_CLI_CPU_URL = (
    "https://github.com/phonology024/babelscribe/releases/download/v0.4.0/"
    "whisper-cli-windows-x64-cpu.zip"
)
WHISPER_CLI_CPU_SHA256 = "34743845679c1bc0cd30b87efcc95b3393fdd936a2252e0bfd466e7e02438121"

_GGML_BASE = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
GGML_MODEL_URLS = {
    "tiny": f"{_GGML_BASE}/ggml-tiny.bin",
    "base": f"{_GGML_BASE}/ggml-base.bin",
    "small": f"{_GGML_BASE}/ggml-small.bin",
    "medium": f"{_GGML_BASE}/ggml-medium.bin",
    "large-v3": f"{_GGML_BASE}/ggml-large-v3.bin",
    "large-v3-turbo": f"{_GGML_BASE}/ggml-large-v3-turbo.bin",
}
GGML_MODEL_SHA256 = {
    "tiny": "be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21",
    "base": "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
    "small": "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b",
    "medium": "6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208",
    "large-v3": "64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2",
    "large-v3-turbo": "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
}

VAD_MODEL_NAME = "ggml-silero-v6.2.0.bin"
VAD_MODEL_URL = "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin"
VAD_MODEL_SHA256 = "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987"
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp_pins.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/whisper_cpp_pins.py tests/test_whisper_cpp_pins.py
git commit -m "whisper.cpp の配布物URLとハッシュを固定した"
```

---

### Task 2: ラデオン検出

**Files:**
- Modify: `app/hardware.py`
- Test: `tests/test_hardware.py`

**Interfaces:**
- Consumes: なし
- Produces: `parse_radeon_adapter(adapter: dict) -> dict | None`、`detect_runtime() -> dict`。戻り値は今のキーに加え `backend`（`"faster-whisper"` または `"whisper-cpp"`）。ラデオン GPU が使えるとき `device` は `"cuda"`。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_hardware.py` の先頭 import を次に替える。

```python
from app.estimate import estimate_analysis_seconds, format_eta, remaining_seconds
from app.hardware import detect_runtime, parse_nvidia_smi, parse_radeon_adapter
from app.transcribe import WHISPER_MODELS, normalize_model_name
```

`test_detect_runtime_reports_cpu_when_smi_missing` を次に替える。

```python
def test_detect_runtime_reports_cpu_when_smi_missing(monkeypatch):
    monkeypatch.setattr("app.hardware._run_nvidia_smi", lambda: None)
    monkeypatch.setattr("app.hardware._cuda_device_count", lambda: 0)
    monkeypatch.setattr("app.hardware._list_video_controllers", lambda: [])
    runtime = detect_runtime()
    assert runtime["device"] == "cpu"
    assert runtime["gpu_name"] == "CPU"
    assert runtime["backend"] == "faster-whisper"
    assert "CPU" in runtime["label"]
```

同じファイルの末尾に足す。

```python
def test_parse_radeon_adapter_accepts_rx_7000_and_skips_old_cards():
    info = parse_radeon_adapter({"name": "AMD Radeon RX 7800 XT", "adapter_ram": 17163091968})
    assert info["name"] == "AMD Radeon RX 7800 XT"
    assert info["memory_total_mb"] == 16368
    assert parse_radeon_adapter({"name": "AMD Radeon RX 580", "adapter_ram": 8589934592}) is None
    assert parse_radeon_adapter({"name": "AMD Radeon 780M", "adapter_ram": 2147483648}) is None


def test_parse_radeon_adapter_omits_vram_when_windows_caps_it():
    info = parse_radeon_adapter({"name": "AMD Radeon RX 7800 XT", "adapter_ram": 4293918720})
    assert info["memory_total_mb"] is None


def test_detect_runtime_uses_radeon_vulkan_when_cuda_missing(monkeypatch):
    monkeypatch.setattr("app.hardware._run_nvidia_smi", lambda: None)
    monkeypatch.setattr("app.hardware._cuda_device_count", lambda: 0)
    monkeypatch.setattr(
        "app.hardware._list_video_controllers",
        lambda: [{"name": "AMD Radeon RX 7800 XT", "adapter_ram": 17163091968}],
    )
    monkeypatch.setattr("app.hardware._vulkan_whisper_ready", lambda: True)
    runtime = detect_runtime()
    assert runtime["device"] == "cuda"
    assert runtime["backend"] == "whisper-cpp"
    assert runtime["gpu_name"] == "AMD Radeon RX 7800 XT"
    assert runtime["label"] == "AMD Radeon RX 7800 XT / 16GB"


def test_detect_runtime_keeps_radeon_on_cpu_without_vulkan(monkeypatch):
    monkeypatch.setattr("app.hardware._run_nvidia_smi", lambda: None)
    monkeypatch.setattr("app.hardware._cuda_device_count", lambda: 0)
    monkeypatch.setattr(
        "app.hardware._list_video_controllers",
        lambda: [{"name": "AMD Radeon RX 6700 XT", "adapter_ram": 12884901888}],
    )
    monkeypatch.setattr("app.hardware._vulkan_whisper_ready", lambda: False)
    monkeypatch.setattr("app.hardware._whisper_cpp_cpu_ready", lambda: True)
    runtime = detect_runtime()
    assert runtime["device"] == "cpu"
    assert runtime["backend"] == "whisper-cpp"
    assert "CPU" in runtime["label"]


def test_detect_runtime_prefers_nvidia_cuda_over_radeon(monkeypatch):
    monkeypatch.setattr(
        "app.hardware._run_nvidia_smi",
        lambda: "NVIDIA GeForce RTX 3060, 12288, 5401, 596.36\n",
    )
    monkeypatch.setattr("app.hardware._cuda_device_count", lambda: 1)
    monkeypatch.setattr(
        "app.hardware._list_video_controllers",
        lambda: [{"name": "AMD Radeon RX 7800 XT", "adapter_ram": 17163091968}],
    )
    runtime = detect_runtime()
    assert runtime["device"] == "cuda"
    assert runtime["backend"] == "faster-whisper"
    assert runtime["gpu_name"] == "NVIDIA GeForce RTX 3060"
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_hardware.py -q`
Expected: FAIL。`parse_radeon_adapter` が無い。

- [ ] **Step 3: 検出処理を書く**

`app/hardware.py` を次の内容にする。既存の `parse_nvidia_smi`、`_run_nvidia_smi`、`_cuda_device_count` は残す。

```python
from __future__ import annotations

import ctypes
import json
import subprocess
from typing import Any

from app.config import ROOT
from app.cuda_paths import add_cuda_dll_dirs

_RADEON_MARKERS = ("Radeon RX 6", "Radeon RX 7", "Radeon RX 9")
_ADAPTER_RAM_CAP_BYTES = 4 * 1024 * 1024 * 1024


def parse_nvidia_smi(output: str) -> dict[str, Any] | None:
    line = (output or "").strip().splitlines()
    if not line:
        return None
    parts = [part.strip() for part in line[0].split(",")]
    if len(parts) < 3:
        return None
    try:
        total = int(float(parts[1]))
        used = int(float(parts[2]))
    except ValueError:
        return None
    driver = parts[3] if len(parts) > 3 else ""
    return {
        "name": parts[0],
        "memory_total_mb": total,
        "memory_used_mb": used,
        "driver_version": driver,
    }


def parse_radeon_adapter(adapter: dict[str, Any] | None) -> dict[str, Any] | None:
    if not adapter:
        return None
    name = str(adapter.get("name") or "").strip()
    if not any(marker in name for marker in _RADEON_MARKERS):
        return None
    memory_total_mb = None
    raw = adapter.get("adapter_ram")
    try:
        ram = int(raw)
    except (TypeError, ValueError):
        ram = 0
    if 0 < ram < _ADAPTER_RAM_CAP_BYTES:
        memory_total_mb = ram // (1024 * 1024)
    elif ram >= _ADAPTER_RAM_CAP_BYTES and ram != 4293918720:
        memory_total_mb = ram // (1024 * 1024)
    return {"name": name, "memory_total_mb": memory_total_mb}


def _run_nvidia_smi() -> str | None:
    try:
        return subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,driver_version",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:  # noqa: BLE001
        return None


def _cuda_device_count() -> int:
    add_cuda_dll_dirs()
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception:  # noqa: BLE001
        return 0


def _list_video_controllers() -> list[dict[str, Any]]:
    command = [
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json -Compress",
    ]
    try:
        output = subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL, timeout=8)
    except Exception:  # noqa: BLE001
        return []
    try:
        payload = json.loads(output or "[]")
    except json.JSONDecodeError:
        return []
    rows = payload if isinstance(payload, list) else [payload]
    adapters = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        adapters.append({"name": row.get("Name") or "", "adapter_ram": row.get("AdapterRAM")})
    return adapters


def _vulkan_loader_present() -> bool:
    try:
        ctypes.WinDLL("vulkan-1.dll")
        return True
    except OSError:
        return False


def _whisper_cli_path(kind: str):
    folder = ROOT / "tools" / ("whisper-vulkan" if kind == "vulkan" else "whisper-cpu")
    matches = list(folder.rglob("whisper-cli.exe")) if folder.exists() else []
    return matches[0] if matches else None


def _vulkan_whisper_ready() -> bool:
    return _vulkan_loader_present() and _whisper_cli_path("vulkan") is not None


def _whisper_cpp_cpu_ready() -> bool:
    return _whisper_cli_path("cpu") is not None or _whisper_cli_path("vulkan") is not None


def _radeon_runtime() -> dict[str, Any] | None:
    for adapter in _list_video_controllers():
        parsed = parse_radeon_adapter(adapter)
        if parsed:
            return parsed
    return None


def _cpu_runtime(gpu_name: str, label: str, backend: str, memory_total_mb=None) -> dict[str, Any]:
    return {
        "device": "cpu",
        "backend": backend,
        "gpu_name": gpu_name,
        "memory_total_mb": memory_total_mb,
        "memory_used_mb": None,
        "driver_version": "",
        "label": label,
    }


def detect_runtime() -> dict[str, Any]:
    smi = parse_nvidia_smi(_run_nvidia_smi() or "")
    cuda_count = _cuda_device_count()
    if smi and cuda_count > 0:
        total_gb = smi["memory_total_mb"] / 1024
        label = f"{smi['name']} / {total_gb:.0f}GB"
        return {
            "device": "cuda",
            "backend": "faster-whisper",
            "gpu_name": smi["name"],
            "memory_total_mb": smi["memory_total_mb"],
            "memory_used_mb": smi["memory_used_mb"],
            "driver_version": smi["driver_version"],
            "label": label,
        }
    radeon = _radeon_runtime()
    if radeon and _vulkan_whisper_ready():
        memory = radeon["memory_total_mb"]
        label = radeon["name"] if not memory else f"{radeon['name']} / {memory / 1024:.0f}GB"
        return {
            "device": "cuda",
            "backend": "whisper-cpp",
            "gpu_name": radeon["name"],
            "memory_total_mb": memory,
            "memory_used_mb": None,
            "driver_version": "",
            "label": label,
        }
    if radeon:
        backend = "whisper-cpp" if _whisper_cpp_cpu_ready() else "faster-whisper"
        return _cpu_runtime(
            radeon["name"],
            f"{radeon['name']} を検出、GPUは使えないためCPUで処理します",
            backend,
            radeon["memory_total_mb"],
        )
    if smi:
        return {
            "device": "cpu",
            "backend": "faster-whisper",
            "gpu_name": smi["name"],
            "memory_total_mb": smi["memory_total_mb"],
            "memory_used_mb": smi["memory_used_mb"],
            "driver_version": smi["driver_version"],
            "label": f"{smi['name']} を検出、CUDAは使えないためCPUで処理します",
        }
    return _cpu_runtime("CPU", "GPUなし / CPUで処理します", "faster-whisper")
```

VRAM 表示の条件: `adapter_ram` が 4GB 未満ならその値を使う。4GB 以上でも `4293918720`（Windows の 32bit 頭打ち値）なら名前だけ出す。テストの `17163091968` は 16GB 相当なので GB 表示になる。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_hardware.py tests/test_api.py -q`
Expected: PASS。既存の NVIDIA テストも通る。

- [ ] **Step 5: Commit**

```bash
git add app/hardware.py tests/test_hardware.py
git commit -m "ラデオンGPUを検出してVulkanが使えるときGPU扱いにした"
```

---

### Task 3: whisper.cpp の JSON とコマンド

**Files:**
- Create: `app/whisper_cpp.py`
- Test: `tests/test_whisper_cpp.py`

**Interfaces:**
- Consumes: `app.whisper_cpp_pins` の URL とハッシュ、`app.config.ROOT` と `model_dir()`
- Produces: `parse_whisper_cpp_json(payload: dict) -> list[dict]`、`whisper_cli_command(exe, model_path, wav_path, vad_path, output_prefix, use_gpu: bool) -> list[str]`、`whisper_cli_exe(use_gpu: bool) -> Path`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_whisper_cpp.py` を新規作成する。

```python
from pathlib import Path

from app.whisper_cpp import parse_whisper_cpp_json, whisper_cli_command


def test_parse_whisper_cpp_json_reads_offsets_as_seconds():
    payload = {
        "transcription": [
            {
                "offsets": {"from": 1200, "to": 3400},
                "text": " こんにちは ",
            },
            {
                "offsets": {"from": 3500, "to": 3600},
                "text": "   ",
            },
        ]
    }
    segments = parse_whisper_cpp_json(payload)
    assert segments == [{"start": 1.2, "end": 3.4, "text": "こんにちは"}]


def test_whisper_cli_command_uses_japanese_vad_and_json(tmp_path):
    exe = tmp_path / "whisper-cli.exe"
    model = tmp_path / "ggml-tiny.bin"
    wav = tmp_path / "chunk.wav"
    vad = tmp_path / "ggml-silero-v6.2.0.bin"
    prefix = tmp_path / "out"
    gpu = whisper_cli_command(exe, model, wav, vad, prefix, use_gpu=True)
    cpu = whisper_cli_command(exe, model, wav, vad, prefix, use_gpu=False)
    assert gpu[:1] == [str(exe)]
    assert "-l" in gpu and gpu[gpu.index("-l") + 1] == "ja"
    assert "--vad" in gpu
    assert "-vm" in gpu and gpu[gpu.index("-vm") + 1] == str(vad)
    assert "-oj" in gpu
    assert "-of" in gpu and gpu[gpu.index("-of") + 1] == str(prefix)
    assert "--no-gpu" not in gpu
    assert "--no-gpu" in cpu
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp.py -q`
Expected: FAIL。`app.whisper_cpp` が無い。

- [ ] **Step 3: 読み取りとコマンド組み立てを書く**

`app/whisper_cpp.py` を新規作成する。このタスクでは次の関数まで入れる。

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import ROOT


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
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/whisper_cpp.py tests/test_whisper_cpp.py
git commit -m "whisper.cpp の結果読み取りと実行コマンドを追加した"
```

---

### Task 4: 配布物とモデルの取得

**Files:**
- Modify: `app/whisper_cpp.py`
- Modify: `.gitignore`
- Test: `tests/test_whisper_cpp.py`

**Interfaces:**
- Consumes: Task 1 の pins、Task 3 の `whisper_cli_exe`
- Produces: `sha256_file(path: Path) -> str`、`ensure_file(url: str, dest: Path, sha256: str) -> Path`、`ensure_ggml_model(model_name: str) -> Path`、`ensure_vad_model() -> Path`、`setup_radeon_runtime() -> None`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_whisper_cpp.py` に足す。

```python
import hashlib
import io
import zipfile

from app import whisper_cpp


def test_ensure_file_keeps_matching_file(tmp_path, monkeypatch):
    dest = tmp_path / "model.bin"
    dest.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()

    def fail_download(*args, **kwargs):
        raise AssertionError("再取得してはいけない")

    monkeypatch.setattr(whisper_cpp, "_download", fail_download)
    assert whisper_cpp.ensure_file("https://example.test/model.bin", dest, digest) == dest


def test_ensure_file_rejects_wrong_hash(tmp_path, monkeypatch):
    dest = tmp_path / "model.bin"

    def fake_download(url, path):
        path.write_bytes(b"bad")

    monkeypatch.setattr(whisper_cpp, "_download", fake_download)
    try:
        whisper_cpp.ensure_file("https://example.test/model.bin", dest, hashlib.sha256(b"good").hexdigest())
    except RuntimeError as exc:
        assert "ハッシュ" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
    assert not dest.exists()


def test_setup_radeon_runtime_extracts_vulkan_zip(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(whisper_cpp, "ROOT", tmp_path)
    monkeypatch.setattr(whisper_cpp, "model_dir", lambda: models)

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("whisper-cli.exe", b"exe")
    payload = archive.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(whisper_cpp, "WHISPER_CLI_VULKAN_SHA256", digest)
    monkeypatch.setattr(whisper_cpp, "WHISPER_CLI_CPU_SHA256", digest)

    def fake_download(url, path):
        path.write_bytes(payload)

    monkeypatch.setattr(whisper_cpp, "_download", fake_download)
    monkeypatch.setattr(whisper_cpp, "ensure_ggml_model", lambda name: models / f"ggml-{name}.bin")
    monkeypatch.setattr(whisper_cpp, "ensure_vad_model", lambda: models / "ggml-silero-v6.2.0.bin")
    whisper_cpp.setup_radeon_runtime()
    assert (tools / "whisper-vulkan" / "whisper-cli.exe").is_file()
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp.py -q`
Expected: FAIL。`ensure_file` が無い。

- [ ] **Step 3: 取得処理を書く**

`app/whisper_cpp.py` の import を次にする。

```python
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
```

同じファイルの末尾に足す。

```python
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)


def ensure_file(url: str, dest: Path, sha256: str) -> Path:
    if dest.is_file() and sha256_file(dest) == sha256:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    if tmp.exists():
        tmp.unlink()
    _download(url, tmp)
    if sha256_file(tmp) != sha256:
        tmp.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} のハッシュが一致しません")
    tmp.replace(dest)
    return dest


def ensure_ggml_model(model_name: str) -> Path:
    selected = (model_name or "").strip() or "large-v3-turbo"
    if selected not in GGML_MODEL_URLS:
        raise ValueError("選べるWhisperレベルではありません")
    dest = model_dir() / f"ggml-{selected}.bin"
    return ensure_file(GGML_MODEL_URLS[selected], dest, GGML_MODEL_SHA256[selected])


def ensure_vad_model() -> Path:
    dest = model_dir() / VAD_MODEL_NAME
    return ensure_file(VAD_MODEL_URL, dest, VAD_MODEL_SHA256)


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
```

`.gitignore` の末尾に `tools/` を足す。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_whisper_cpp.py tests/test_portable_paths.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/whisper_cpp.py tests/test_whisper_cpp.py .gitignore
git commit -m "ラデオン用の whisper.cpp と ggml モデルをハッシュ確認付きで取得するようにした"
```

---

### Task 5: 文字起こしの振り分け

**Files:**
- Modify: `app/transcribe.py`
- Modify: `app/whisper_cpp.py`
- Test: `tests/test_device.py`
- Test: `tests/test_whisper_cpp.py`

**Interfaces:**
- Consumes: `detect_runtime()["backend"]`、`parse_whisper_cpp_json`、`whisper_cli_command`、`whisper_cli_exe`、`ensure_ggml_model`、`ensure_vad_model`
- Produces: `transcribe_cpp_chunk(wav_path, model_name, use_gpu, should_cancel) -> list[dict]`。`transcribe_audio` はラデオン経路でも今と同じ `{start, end, text}` の一覧を返す。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_device.py` に足す。

```python
def test_radeon_gpu_choice_does_not_fall_back_to_cpu(tmp_data, monkeypatch):
    monkeypatch.setattr(
        "app.transcribe.detect_runtime",
        lambda: {"device": "cuda", "backend": "whisper-cpp", "gpu_name": "AMD Radeon RX 7800 XT"},
    )

    def fail_cpp(*args, **kwargs):
        raise RuntimeError("Vulkan失敗")

    monkeypatch.setattr("app.transcribe.transcribe_cpp_chunk", fail_cpp)
    monkeypatch.setattr(transcribe, "_MODEL", None)
    monkeypatch.setattr(transcribe, "_MODEL_INFO", {})
    audio = tmp_data / "clip.wav"
    audio.write_bytes(b"wav")
    monkeypatch.setattr(transcribe, "probe_duration", lambda path: 1.0)
    monkeypatch.setattr(transcribe, "_extract_chunk", lambda *args, **kwargs: None)
    try:
        transcribe.transcribe_audio(audio, 1.0, None, {}, model_name="tiny", device="cuda")
    except RuntimeError as exc:
        assert "GPU" in str(exc) or "Vulkan" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
```

`tests/test_whisper_cpp.py` に足す。

```python
def test_transcribe_cpp_chunk_reads_json_and_stops_when_cancelled(tmp_path, monkeypatch):
    wav = tmp_path / "chunk.wav"
    wav.write_bytes(b"wav")
    model = tmp_path / "ggml-tiny.bin"
    vad = tmp_path / "vad.bin"
    exe = tmp_path / "whisper-cli.exe"
    monkeypatch.setattr(whisper_cpp, "ensure_ggml_model", lambda name: model)
    monkeypatch.setattr(whisper_cpp, "ensure_vad_model", lambda: vad)
    monkeypatch.setattr(whisper_cpp, "whisper_cli_exe", lambda use_gpu: exe)

    class FakeProc:
        returncode = 0

        def poll(self):
            prefix = tmp_path / "chunk"
            (tmp_path / "chunk.json").write_text(
                '{"transcription":[{"offsets":{"from":0,"to":1000},"text":"テスト"}]}',
                encoding="utf-8",
            )
            return 0

        def terminate(self):
            raise AssertionError("中断していない")

    monkeypatch.setattr(whisper_cpp.subprocess, "Popen", lambda *args, **kwargs: FakeProc())
    segments = whisper_cpp.transcribe_cpp_chunk(wav, "tiny", use_gpu=True, should_cancel=lambda: False)
    assert segments == [{"start": 0.0, "end": 1.0, "text": "テスト"}]
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_device.py tests/test_whisper_cpp.py -q`
Expected: FAIL。`transcribe_cpp_chunk` が無い。

- [ ] **Step 3: 実行と振り分けを書く**

`app/whisper_cpp.py` に足す。

```python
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
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    json_path.unlink(missing_ok=True)
    return parse_whisper_cpp_json(payload)
```

`app/transcribe.py` の import に次を足す。

```python
from app.hardware import detect_runtime
from app.whisper_cpp import transcribe_cpp_chunk
```

`transcribe_audio` のチャンクループを、backend で分岐する。`_load_model` は faster-whisper のときだけ呼ぶ。

```python
    runtime = detect_runtime()
    backend = runtime.get("backend") or "faster-whisper"
    wanted = normalize_device(device)
    use_gpu = (wanted or runtime["device"]) == "cuda"
    if wanted == "cuda" and runtime["device"] != "cuda":
        raise RuntimeError("WhisperモデルをGPUで読み込めませんでした")
    if backend == "whisper-cpp":
        model_info_out.update(
            {
                "model": normalize_model_name(model_name),
                "requested_model": normalize_model_name(model_name),
                "device": "cuda" if use_gpu else "cpu",
                "compute_type": "whisper.cpp",
                "language": "ja",
            }
        )
        model = None
        info = dict(model_info_out)
    else:
        model, info = _load_model(progress, model_name, device)
        model_info_out.update(info)
```

ループ内の文字起こしを次にする。

```python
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
```

既存の faster-whisper ループは、上の `else` に移す。`check_cancel()` はチャンク開始時に今どおり呼ぶ。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_device.py tests/test_whisper_cpp.py tests/test_transcribe.py tests/test_jobs.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/transcribe.py app/whisper_cpp.py tests/test_device.py tests/test_whisper_cpp.py
git commit -m "ラデオンでは whisper.cpp で文字起こしするようにした"
```

---

### Task 6: setup.bat と README

**Files:**
- Modify: `setup.bat`
- Modify: `README.md`
- Test: `tests/test_batch_files.py`

**Interfaces:**
- Consumes: `setup_radeon_runtime()`、`detect_runtime()`
- Produces: ラデオン機で `setup.bat` を実行すると `tools/` と ggml モデルが入る

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_batch_files.py` の `test_setup_bat_is_shift_jis_and_installs_missing_tools` に次を足す。

```python
    assert "ラデオン" in text
    assert "setup_radeon_runtime" in text
    assert "_cuda_device_count" in text
    assert "whisper-cli-windows-x64-vulkan.zip" not in text
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_batch_files.py::test_setup_bat_is_shift_jis_and_installs_missing_tools -q`
Expected: FAIL。`ラデオン` が無い。

- [ ] **Step 3: setup.bat と README を直す**

`setup.bat` のモデル準備部分を次に替える。ファイルは cp932 で保存する。

```bat
echo Whisperモデルを準備しています。初回は時間がかかります。
".venv\Scripts\python.exe" -c "from app.hardware import _cuda_device_count, _list_video_controllers, _run_nvidia_smi, parse_nvidia_smi, parse_radeon_adapter; nvidia=bool(parse_nvidia_smi(_run_nvidia_smi() or '') and _cuda_device_count()>0); radeon=any(parse_radeon_adapter(item) for item in _list_video_controllers()); import sys; sys.exit(0 if radeon and not nvidia else 1)"
if not errorlevel 1 (
  echo ラデオン向けの Whisper を準備しています。
  ".venv\Scripts\python.exe" -c "from app.whisper_cpp import setup_radeon_runtime; setup_radeon_runtime()"
  if errorlevel 1 (
    echo ラデオン向けの準備に失敗しました。CPUでの処理を試します。
  )
)
".venv\Scripts\python.exe" -c "from app.hardware import detect_runtime; runtime=detect_runtime(); import sys; sys.exit(0 if runtime.get('backend')=='whisper-cpp' else 1)"
if errorlevel 1 (
  ".venv\Scripts\python.exe" -c "from app.cuda_paths import add_cuda_dll_dirs; add_cuda_dll_dirs(); from app.transcribe import _load_model; _load_model(model_name='large-v3-turbo')"
  if errorlevel 1 (
    echo モデル準備に失敗しました。あとから start.bat 実行時に再試行できます。
  )
)
```

`README.md` の必要環境の GPU 行を次に替える。

```markdown
- できれば NVIDIA GPU またはラデオン GPU（RX 6000 / 7000 / 9000 系）。画面に検出したGPUを表示します。Whisperのレベルと、文字起こしに使う装置（GPU / CPU）は画面で選べます。文字起こしは日本語のみです。解析前と解析中に完了予測時間を出します。NVIDIA で CUDA が使えない場合、またはラデオンで Vulkan が使えない場合は CPU を使います。ラデオンで使うときは、以前セットアップした環境でも `setup.bat` をもう一度実行してください
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_batch_files.py -q`
Expected: PASS

- [ ] **Step 5: 全体テストを実行する**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: すべて PASS

- [ ] **Step 6: Commit**

```bash
git add setup.bat README.md tests/test_batch_files.py
git commit -m "setup.bat がラデオン向けの Whisper を準備するようにした"
```

---

## Self-Review

設計書の対応:

- NVIDIA は faster-whisper、ラデオンは whisper.cpp Vulkan: Task 2, 5
- 画面の GPU / CPU と内部値 `cuda`: Task 2, 5。`app.js` は `device === "cuda"` のまま
- GPU 失敗時に CPU へ落とさない: Task 5
- 対象ラデオンの検出と VRAM 頭打ち: Task 2
- setup.bat の自動導入、ハッシュ照合、失敗時 CPU 版: Task 4, 6
- ggml モデルと VAD: Task 1, 4
- 3分チャンク、日本語、JSON、中断: Task 5。チャンク分割は既存 `transcribe_audio` を使う
- README: Task 6
- 対象外項目は実装しない

型の一致: `detect_runtime()["backend"]`、`transcribe_cpp_chunk`、`setup_radeon_runtime` は Task 2 以降で同じ名前を使う。
