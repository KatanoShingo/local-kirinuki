import sys
import types

import pytest
from fastapi.testclient import TestClient

from app import transcribe
from app.main import create_app
from app.storage import Storage

URL = "https://youtu.be/dQw4w9wgGcQ"


def _fake_whisper(monkeypatch, fail_device=None):
    tried = []

    class FakeModel:
        def __init__(self, model, device, compute_type, download_root):
            tried.append((model, device))
            if device == fail_device:
                raise RuntimeError("読み込み失敗")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(transcribe, "_MODEL", None)
    monkeypatch.setattr(transcribe, "_MODEL_INFO", {})
    return tried


def test_gpu_choice_does_not_fall_back_to_cpu(tmp_data, monkeypatch):
    tried = _fake_whisper(monkeypatch, fail_device="cuda")
    with pytest.raises(RuntimeError, match="GPU"):
        transcribe._load_model(model_name="large-v3", device="cuda")
    assert tried == [("large-v3", "cuda")]


def test_cpu_choice_never_touches_gpu_even_after_gpu_model_was_cached(tmp_data, monkeypatch):
    tried = _fake_whisper(monkeypatch)
    transcribe._load_model(model_name="small", device="cuda")
    _, info = transcribe._load_model(model_name="small", device="cpu")
    assert info["device"] == "cpu"
    assert tried == [("small", "cuda"), ("small", "cpu")]


def _client(tmp_data, monkeypatch, runtime_device="cuda"):
    monkeypatch.setattr("app.main.detect_runtime", lambda: {"device": runtime_device, "gpu_name": "RTX 3060"})
    monkeypatch.setattr("app.main.fetch_metadata", lambda video_id: {"title": "配信", "duration": 3600})
    return TestClient(create_app(Storage(tmp_data / "kirinuki.db")))


def test_estimate_follows_chosen_device(tmp_data, monkeypatch):
    client = _client(tmp_data, monkeypatch)
    params = {"url": URL, "model": "small"}
    gpu = client.get("/api/estimate", params={**params, "device": "cuda"}).json()
    cpu = client.get("/api/estimate", params={**params, "device": "cpu"}).json()
    assert (gpu["device"], cpu["device"]) == ("cuda", "cpu")
    assert cpu["eta_seconds"] > gpu["eta_seconds"]
    assert client.get("/api/estimate", params={**params, "device": "tpu"}).status_code == 400


def test_analyze_passes_chosen_device_to_job(tmp_data, monkeypatch):
    calls = []

    def fake_start(*args, **kwargs):
        calls.append(kwargs.get("device"))
        return "job", False

    monkeypatch.setattr("app.main.start_analysis_job", fake_start)
    monkeypatch.setattr("app.main.get_active_job", lambda: None)
    client = _client(tmp_data, monkeypatch)
    assert client.post("/api/analyze", data={"url": URL, "device": "cpu"}).status_code == 200
    assert calls == ["cpu"]


def test_analyze_rejects_gpu_when_unavailable(tmp_data, monkeypatch):
    monkeypatch.setattr("app.main.start_analysis_job", lambda *args, **kwargs: ("job", False))
    monkeypatch.setattr("app.main.get_active_job", lambda: None)
    client = _client(tmp_data, monkeypatch, runtime_device="cpu")
    response = client.post("/api/analyze", data={"url": URL, "device": "cuda"})
    assert response.status_code == 400
    assert "CPU" in response.json()["detail"]


def test_index_has_device_dropdown(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    html = client.get("/").text
    assert 'id="device"' in html
    assert 'value="cuda"' in html and 'value="cpu"' in html


def test_radeon_gpu_choice_does_not_fall_back_to_cpu(tmp_data, monkeypatch):
    monkeypatch.setattr(
        "app.transcribe.detect_runtime",
        lambda: {"device": "cuda", "backend": "whisper-cpp", "gpu_name": "AMD Radeon RX 7800 XT"},
    )

    def fail_cpp(*args, **kwargs):
        raise RuntimeError("Vulkan失敗")

    monkeypatch.setattr("app.transcribe.transcribe_cpp_chunk", fail_cpp)
    monkeypatch.setattr(transcribe, "ensure_ggml_model", lambda name: tmp_data / "ggml-tiny.bin")
    monkeypatch.setattr(transcribe, "ensure_vad_model", lambda: tmp_data / "vad.bin")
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


def test_whisper_cpp_prepares_model_before_chunk_loop(tmp_data, monkeypatch):
    events = []

    monkeypatch.setattr(
        "app.transcribe.detect_runtime",
        lambda: {"device": "cuda", "backend": "whisper-cpp", "gpu_name": "AMD Radeon RX 7800 XT"},
    )

    def fake_ensure_ggml(name):
        events.append(("ensure_ggml", name))
        return tmp_data / f"ggml-{name}.bin"

    def fake_ensure_vad():
        events.append(("ensure_vad",))
        return tmp_data / "vad.bin"

    def fake_chunk(*args, **kwargs):
        events.append(("chunk",))
        return [{"start": 0.0, "end": 1.0, "text": "テスト"}]

    def progress(stage, message, extra=None):
        events.append(("progress", stage, message))

    monkeypatch.setattr(transcribe, "ensure_ggml_model", fake_ensure_ggml)
    monkeypatch.setattr(transcribe, "ensure_vad_model", fake_ensure_vad)
    monkeypatch.setattr("app.transcribe.transcribe_cpp_chunk", fake_chunk)
    monkeypatch.setattr(transcribe, "_MODEL", None)
    monkeypatch.setattr(transcribe, "_MODEL_INFO", {})
    audio = tmp_data / "clip.wav"
    audio.write_bytes(b"wav")
    monkeypatch.setattr(transcribe, "probe_duration", lambda path: 400.0)
    monkeypatch.setattr(transcribe, "_extract_chunk", lambda *args, **kwargs: None)
    transcribe.transcribe_audio(audio, 400.0, progress, {}, model_name="tiny", device="cuda")
    progress_events = [item for item in events if item[0] == "progress"]
    assert progress_events[0][1] == "model"
    assert progress_events[0][2] == "tiny を GPU で準備しています"
    chunk_index = events.index(("chunk",))
    assert events.index(("ensure_ggml", "tiny")) < chunk_index
    assert events.index(("ensure_vad",)) < chunk_index
    assert events.index(("progress", "model", "tiny を GPU で準備しています")) < chunk_index
    first_transcribe = next(i for i, item in enumerate(events) if item[0] == "progress" and item[1] == "transcribe")
    assert first_transcribe > events.index(("progress", "model", "tiny を GPU で準備しています"))
