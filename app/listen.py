from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

from app.config import HOST, PORT, ROOT

APP_ID = "midokoro-checker"
PORT_SPAN = 100


def listen_url(port: int, host: str = HOST) -> str:
    return f"http://{host}:{port}"


def _same_root(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        return Path(value).resolve() == ROOT.resolve()
    except OSError:
        return False


def port_in_use(port: int, host: str = HOST) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def health_payload(port: int, host: str = HOST) -> dict | None:
    request = urllib.request.Request(listen_url(port, host) + "/api/health")
    try:
        with urllib.request.urlopen(request, timeout=0.4) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def is_this_app(port: int, host: str = HOST) -> bool:
    payload = health_payload(port, host)
    if not payload:
        return False
    return payload.get("ok") is True and payload.get("app") == APP_ID and _same_root(payload.get("root"))


def find_running_port(host: str = HOST, start_port: int = PORT, span: int = PORT_SPAN) -> int | None:
    for port in range(start_port, start_port + span):
        if port_in_use(port, host) and is_this_app(port, host):
            return port
    return None


def find_running_url(host: str = HOST, start_port: int = PORT, span: int = PORT_SPAN) -> str | None:
    port = find_running_port(host, start_port, span)
    if port is None:
        return None
    return listen_url(port, host)


def pick_listen_port(host: str = HOST, start_port: int = PORT, span: int = PORT_SPAN) -> tuple[int, bool]:
    running = find_running_port(host, start_port, span)
    if running is not None:
        return running, True
    for port in range(start_port, start_port + span):
        if not port_in_use(port, host):
            return port, False
    raise RuntimeError("空きポートが見つかりません。ほかのアプリを止めてから、もう一度 start.bat を実行してください。")
