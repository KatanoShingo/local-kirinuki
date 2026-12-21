from app.estimate import estimate_analysis_seconds, format_eta, remaining_seconds
from app.hardware import detect_runtime, parse_nvidia_smi
from app.transcribe import WHISPER_MODELS, normalize_model_name


def test_parse_nvidia_smi_reads_name_and_memory():
    info = parse_nvidia_smi("NVIDIA GeForce RTX 3060, 12288, 5401, 596.36\n")
    assert info["name"] == "NVIDIA GeForce RTX 3060"
    assert info["memory_total_mb"] == 12288
    assert info["memory_used_mb"] == 5401
    assert info["driver_version"] == "596.36"


def test_detect_runtime_reports_cpu_when_smi_missing(monkeypatch):
    monkeypatch.setattr("app.hardware._run_nvidia_smi", lambda: None)
    monkeypatch.setattr("app.hardware._cuda_device_count", lambda: 0)
    runtime = detect_runtime()
    assert runtime["device"] == "cpu"
    assert runtime["gpu_name"] == "CPU"
    assert "CPU" in runtime["label"]


def test_normalize_model_name_accepts_known_levels():
    assert normalize_model_name("large-v3-turbo") == "large-v3-turbo"
    assert "tiny" in WHISPER_MODELS
    try:
        normalize_model_name("large-v2")
    except ValueError as exc:
        assert "Whisper" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_estimate_is_longer_for_heavier_model():
    fast = estimate_analysis_seconds(duration=3600, model="tiny", device="cuda")
    slow = estimate_analysis_seconds(duration=3600, model="large-v3", device="cuda")
    assert slow > fast
    assert fast > 0


def test_remaining_seconds_uses_observed_speed():
    remain = remaining_seconds(
        elapsed_sec=60,
        processed_audio_sec=600,
        total_audio_sec=1800,
        fallback_total_sec=900,
    )
    assert 100 <= remain <= 140


def test_format_eta_japanese():
    assert format_eta(45) == "約45秒"
    assert format_eta(125) == "約2分"
    assert format_eta(3720) == "約1時間2分"
