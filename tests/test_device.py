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
