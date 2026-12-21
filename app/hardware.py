from __future__ import annotations

import subprocess
from typing import Any

from app.cuda_paths import add_cuda_dll_dirs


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


def detect_runtime() -> dict[str, Any]:
    smi = parse_nvidia_smi(_run_nvidia_smi() or "")
    cuda_count = _cuda_device_count()
    if smi and cuda_count > 0:
        total_gb = smi["memory_total_mb"] / 1024
        label = f"{smi['name']} / {total_gb:.0f}GB"
        return {
            "device": "cuda",
            "gpu_name": smi["name"],
            "memory_total_mb": smi["memory_total_mb"],
            "memory_used_mb": smi["memory_used_mb"],
            "driver_version": smi["driver_version"],
            "label": label,
        }
    if smi:
        return {
            "device": "cpu",
            "gpu_name": smi["name"],
            "memory_total_mb": smi["memory_total_mb"],
            "memory_used_mb": smi["memory_used_mb"],
            "driver_version": smi["driver_version"],
            "label": f"{smi['name']} を検出、CUDAは使えないためCPUで処理します",
        }
    return {
        "device": "cpu",
        "gpu_name": "CPU",
        "memory_total_mb": None,
        "memory_used_mb": None,
        "driver_version": "",
        "label": "GPUなし / CPUで処理します",
    }
