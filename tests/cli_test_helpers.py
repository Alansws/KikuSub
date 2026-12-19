"""`kikusub` CLI 测试共享 HTTP 桩与夹具。"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

TOKEN = "cli-token"
SESSION = "cli-session"

class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}

    def log_message(self, *args):  # noqa: D401 - 静音
        return

    def _reply(self, status: int, payload, extra_headers: dict | None = None) -> None:
        if isinstance(payload, (bytes, bytearray)):
            body = bytes(payload)
            content_type = (extra_headers or {}).get("Content-Type", "application/octet-stream")
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (extra_headers or {}).items():
            if key.lower() != "content-type":
                self.send_header(key, str(value))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _dispatch(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
        key = (method, self.path.split("?")[0])
        handler = self.routes.get(key)
        if handler is None:
            self._reply(404, {"detail": "not found"})
            return
        self.last_query = self.path.split("?", 1)[1] if "?" in self.path else ""
        type(self).last_path = self.path
        result = handler(self.headers, body)
        if isinstance(result, tuple) and len(result) == 3:
            status, payload, extra_headers = result
            self._reply(status, payload, extra_headers)
        else:
            status, payload = result
            self._reply(status, payload)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    _Handler.routes = {}
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _runtime(tmp_path: Path, httpd: ThreadingHTTPServer, *, pid: int | None = None) -> Path:
    path = tmp_path / "runtime.json"
    path.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": httpd.server_address[1],
                "token": TOKEN,
                "pid": os.getpid() if pid is None else pid,
                "session_id": SESSION,
                "api_version": "9.9.9",
            }
        ),
        "utf-8",
    )
    return path


def _cues(count: int = 2):
    return {
        "count": count,
        "digest": "d" * 64,
        "cues": [
            {"start": 0.0, "end": 1.0, "text": "おはよう"},
            {"start": 2.0, "end": 3.0, "text": "今日は雨だ"},
        ],
        "review_source": {"engine": "AnimeWhisper", "name": "episode.AnimeWhisper.srt"},
    }


def _assert_auth(headers) -> None:
    assert headers.get("Authorization") == f"Bearer {TOKEN}"
    assert headers.get("X-Kikusub-Session") == SESSION
    assert headers.get("X-Kikusub-Actor") == "cli"

