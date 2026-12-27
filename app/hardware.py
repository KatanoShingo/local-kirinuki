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
    if ram == 4293918720:
        memory_total_mb = None
    elif 0 < ram < _ADAPTER_RAM_CAP_BYTES:
        memory_total_mb = ram // (1024 * 1024)
    elif ram >= _ADAPTER_RAM_CAP_BYTES:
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
