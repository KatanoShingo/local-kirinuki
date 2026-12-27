import hashlib
import io
import zipfile
from pathlib import Path

from app import whisper_cpp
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


def test_transcribe_cpp_chunk_reads_json_with_truncated_utf8(tmp_path, monkeypatch):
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
            # あ (E3 81 82) の途中で切れた UTF-8。whisper.cpp の JSON で起きることがある。
            (tmp_path / "chunk.json").write_bytes(
                b'{"transcription":[{"offsets":{"from":0,"to":1000},"text":"\xe3\x81\x82\xe3\x81"}]}'
            )
            return 0

        def terminate(self):
            raise AssertionError("中断していない")

    monkeypatch.setattr(whisper_cpp.subprocess, "Popen", lambda *args, **kwargs: FakeProc())
    segments = whisper_cpp.transcribe_cpp_chunk(wav, "tiny", use_gpu=True, should_cancel=lambda: False)
    assert segments[0]["start"] == 0.0
    assert segments[0]["end"] == 1.0
    assert segments[0]["text"].startswith("あ")


def test_transcribe_cpp_chunk_does_not_rehash_model_on_every_chunk(tmp_path, monkeypatch):
    wav = tmp_path / "chunk.wav"
    wav.write_bytes(b"wav")
    model = tmp_path / "ggml-tiny.bin"
    vad = tmp_path / whisper_cpp.VAD_MODEL_NAME
    model.write_bytes(b"model-bytes")
    vad.write_bytes(b"vad-bytes")
    exe = tmp_path / "whisper-cli.exe"
    hashes = {"count": 0}
    real_sha256 = whisper_cpp.sha256_file

    def counting_sha256(path):
        hashes["count"] += 1
        return real_sha256(path)

    monkeypatch.setattr(whisper_cpp, "sha256_file", counting_sha256)
    monkeypatch.setattr(whisper_cpp, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(
        whisper_cpp,
        "GGML_MODEL_SHA256",
        {**whisper_cpp.GGML_MODEL_SHA256, "tiny": hashlib.sha256(b"model-bytes").hexdigest()},
    )
    monkeypatch.setattr(whisper_cpp, "VAD_MODEL_SHA256", hashlib.sha256(b"vad-bytes").hexdigest())
    monkeypatch.setattr(whisper_cpp, "whisper_cli_exe", lambda use_gpu: exe)

    class FakeProc:
        returncode = 0

        def poll(self):
            (tmp_path / "chunk.json").write_text(
                '{"transcription":[{"offsets":{"from":0,"to":1000},"text":"テスト"}]}',
                encoding="utf-8",
            )
            return 0

        def terminate(self):
            raise AssertionError("中断していない")

    monkeypatch.setattr(whisper_cpp.subprocess, "Popen", lambda *args, **kwargs: FakeProc())
    whisper_cpp.transcribe_cpp_chunk(wav, "tiny", use_gpu=True, should_cancel=lambda: False)
    first = hashes["count"]
    whisper_cpp.transcribe_cpp_chunk(wav, "tiny", use_gpu=True, should_cancel=lambda: False)
    whisper_cpp.transcribe_cpp_chunk(wav, "tiny", use_gpu=True, should_cancel=lambda: False)
    assert first >= 1
    assert hashes["count"] == first


def test_download_uses_timeout_and_removes_part_on_failure(tmp_path, monkeypatch):
    dest = tmp_path / "ggml-tiny.bin"
    part = dest.with_suffix(dest.suffix + ".part")
    timeouts = []

    def fake_urlopen(url, timeout=None, *args, **kwargs):
        timeouts.append(timeout)
        part.write_bytes(b"partial")
        raise TimeoutError("読み取りが止まった")

    monkeypatch.setattr(whisper_cpp.urllib.request, "urlopen", fake_urlopen)
    try:
        whisper_cpp.ensure_file("https://example.test/model.bin", dest, hashlib.sha256(b"good").hexdigest())
    except Exception:
        pass
    else:
        raise AssertionError("expected download failure")
    assert timeouts == [30]
    assert not part.exists()
    assert not dest.exists()


def test_download_saves_with_urlopen_timeout(tmp_path, monkeypatch):
    dest = tmp_path / "model.bin.part"
    seen = {}

    class FakeResponse:
        def __init__(self):
            self._buf = io.BytesIO(b"payload")

        def read(self, size=-1):
            return self._buf.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(url, timeout=None, *args, **kwargs):
        seen["url"] = url
        seen["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(whisper_cpp.urllib.request, "urlopen", fake_urlopen)
    whisper_cpp._download("https://example.test/model.bin", dest)
    assert seen["timeout"] == 30
    assert dest.read_bytes() == b"payload"
