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
