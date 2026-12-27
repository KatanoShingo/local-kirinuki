from app.estimate import estimate_analysis_seconds, format_eta, remaining_seconds
from app.hardware import detect_runtime, parse_nvidia_smi, parse_radeon_adapter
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
    monkeypatch.setattr("app.hardware._list_video_controllers", lambda: [])
    runtime = detect_runtime()
    assert runtime["device"] == "cpu"
    assert runtime["gpu_name"] == "CPU"
    assert runtime["backend"] == "faster-whisper"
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
