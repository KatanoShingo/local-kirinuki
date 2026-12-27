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
