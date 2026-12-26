import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import ROOT
from app.listen import APP_ID, find_running_url, pick_listen_port
from app.main import create_app
from app.storage import Storage


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _occupy(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", port))
    sock.listen(1)
    return sock


class _HealthHandler(BaseHTTPRequestHandler):
    payload = {}

    def do_GET(self):
        body = json.dumps(self.payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def _serve_health(port: int, payload: dict) -> ThreadingHTTPServer:
    handler = type("Handler", (_HealthHandler,), {"payload": payload})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_health_identifies_this_app(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    payload = client.get("/api/health").json()
    assert payload["ok"] is True
    assert payload["app"] == APP_ID
    assert Path(payload["root"]).resolve() == ROOT.resolve()


def test_pick_listen_port_uses_start_port_when_free():
    start = _free_port()
    port, already_running = pick_listen_port(start_port=start, span=5)
    assert already_running is False
    assert port == start


def test_pick_listen_port_skips_other_local_server():
    start = _free_port()
    occupied = _occupy(start)
    try:
        began = time.perf_counter()
        port, already_running = pick_listen_port(start_port=start, span=20)
        elapsed = time.perf_counter() - began
        assert already_running is False
        assert port != start
        assert start < port <= start + 19
        assert elapsed < 2
    finally:
        occupied.close()


def test_find_running_url_reuses_same_app():
    start = _free_port()
    server = _serve_health(
        start,
        {"ok": True, "app": APP_ID, "root": str(ROOT), "host": "127.0.0.1", "port": start},
    )
    try:
        assert find_running_url(start_port=start, span=5) == f"http://127.0.0.1:{start}"
        port, already_running = pick_listen_port(start_port=start, span=5)
        assert already_running is True
        assert port == start
    finally:
        server.shutdown()
        server.server_close()


def test_find_running_url_ignores_other_app_on_same_port():
    start = _free_port()
    server = _serve_health(start, {"ok": True, "app": "someone-else", "root": "C:/other"})
    try:
        assert find_running_url(start_port=start, span=5) is None
        port, already_running = pick_listen_port(start_port=start, span=20)
        assert already_running is False
        assert port != start
    finally:
        server.shutdown()
        server.server_close()


def test_find_running_url_ignores_another_copy_of_this_app():
    start = _free_port()
    server = _serve_health(
        start,
        {"ok": True, "app": APP_ID, "root": str(ROOT / "other-copy"), "host": "127.0.0.1", "port": start},
    )
    try:
        assert find_running_url(start_port=start, span=5) is None
        port, already_running = pick_listen_port(start_port=start, span=20)
        assert already_running is False
        assert port != start
    finally:
        server.shutdown()
        server.server_close()
