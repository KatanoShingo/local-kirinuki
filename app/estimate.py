from __future__ import annotations

# 音声1秒あたりの処理秒。RTX 3060 で他アプリがGPUを使っている場合を見込んだ控えめな値。
CUDA_SPEED = {
    "tiny": 35.0,
    "base": 25.0,
    "small": 16.0,
    "medium": 7.0,
    "large-v3": 3.5,
    "large-v3-turbo": 8.0,
}
CPU_SPEED = {
    "tiny": 5.0,
    "base": 3.5,
    "small": 2.0,
    "medium": 0.7,
    "large-v3": 0.25,
    "large-v3-turbo": 0.45,
}
FETCH_OVERHEAD_SEC = 45.0


def speed_for(model: str, device: str) -> float:
    table = CUDA_SPEED if device == "cuda" else CPU_SPEED
    return table.get(model, table["small"])


def estimate_analysis_seconds(duration: float, model: str, device: str) -> int:
    audio = max(0.0, float(duration or 0))
    transcribe = audio / max(speed_for(model, device), 0.05)
    return int(round(FETCH_OVERHEAD_SEC + transcribe + 8))


def remaining_seconds(
    elapsed_sec: float,
    processed_audio_sec: float,
    total_audio_sec: float,
    fallback_total_sec: float,
) -> int:
    if processed_audio_sec >= 15 and elapsed_sec > 0 and total_audio_sec > 0:
        speed = processed_audio_sec / elapsed_sec
        remain_audio = max(0.0, total_audio_sec - processed_audio_sec)
        return int(round(remain_audio / max(speed, 0.05)))
    remain = max(0.0, float(fallback_total_sec) - float(elapsed_sec))
    return int(round(remain))


def format_eta(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"約{total}秒"
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours:
        if minutes:
            return f"約{hours}時間{minutes}分"
        return f"約{hours}時間"
    return f"約{minutes}分"
