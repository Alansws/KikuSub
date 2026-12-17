"""AnkiConnect 客户端与服务端接口单测（全部走本地 HTTP Mock，无需启动真 Anki）。"""

from __future__ import annotations

import json
import urllib.error
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import anki_connect
from core import lexicon as lexicon_store
from server.app import create_app
from server.config import ServerConfig

TOKEN = "anki-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class _FakeResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _sample_card(card_id: str = "c1", term: str = "覚悟") -> SimpleNamespace:
    return SimpleNamespace(
        id=card_id,
        term=term,
        romaji="kakugo",
        meaning="觉悟；心理准备",
        note="常用名词",
        tags=["anime", "N2 词汇"],
        examples=[{"jp": "覚悟はできている。", "zh": "我已经做好觉悟了。", "source": "ep01"}],
    )


def test_check_status_online(monkeypatch):
    def fake_urlopen(req, timeout=3.0):
        body = json.loads(req.data.decode("utf-8"))
        action = body["action"]
        if action == "version":
            return _FakeResponse({"result": 6, "error": None})
        if action == "deckNames":
            return _FakeResponse({"result": ["Default", "日本語"], "error": None})
        if action == "modelNames":
            return _FakeResponse({"result": ["Basic", "Japanese"], "error": None})
        raise AssertionError(f"unexpected action: {action}")

    monkeypatch.setattr(anki_connect.urllib.request, "urlopen", fake_urlopen)
    status = anki_connect.check_status()
    assert status["connected"] is True
    assert status["version"] == 6
    assert status["decks"] == ["Default", "日本語"]
    assert status["models"] == ["Basic", "Japanese"]
    assert status["error"] == ""


def test_check_status_offline_returns_graceful_dict(monkeypatch):
    def fake_urlopen(req, timeout=3.0):
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(anki_connect.urllib.request, "urlopen", fake_urlopen)
    status = anki_connect.check_status()
    assert status["connected"] is False
    assert status["decks"] == []
    assert status["models"] == []
    assert "Anki" in status["error"]


def test_card_to_anki_fields_basic_and_structured():
    card = _sample_card()
    basic = anki_connect.card_to_anki_fields(card, ["Front", "Back"])
    assert "覚悟" in basic["Front"]
    assert "kakugo" in basic["Front"]
    assert "觉悟；心理准备" in basic["Back"]
    assert "覚悟はできている。" in basic["Back"]

    structured = anki_connect.card_to_anki_fields(
        card, ["Term", "Reading", "Meaning", "Examples", "Note"]
    )
    assert structured["Term"] == "覚悟"
    assert structured["Reading"] == "kakugo"
    assert structured["Meaning"] == "觉悟；心理准备"
    assert "ep01" in structured["Examples"]
    assert structured["Note"] == "常用名词"


def test_push_cards_counts_added_skipped_and_failed(monkeypatch):
    calls: list[dict] = []

    def fake_urlopen(req, timeout=3.0):
        body = json.loads(req.data.decode("utf-8"))
        action = body["action"]
        if action == "modelFieldNames":
            return _FakeResponse({"result": ["Front", "Back"], "error": None})
        if action == "addNote":
            calls.append(body["params"]["note"])
            front = body["params"]["note"]["fields"]["Front"]
            if "dup" in front:
                return _FakeResponse(
                    {"result": None, "error": "cannot create note because it is a duplicate"}
                )
            if "bad" in front:
                return _FakeResponse({"result": None, "error": "deck was not found"})
            return _FakeResponse({"result": 123456, "error": None})
        raise AssertionError(f"unexpected action: {action}")

    monkeypatch.setattr(anki_connect.urllib.request, "urlopen", fake_urlopen)
    cards = [
        _sample_card("c1", "覚悟"),
        _sample_card("c2", "dup词"),
        _sample_card("c3", "bad词"),
    ]
    res = anki_connect.push_cards(cards, deck_name="日本語", model_name="Basic")
    assert res["total"] == 3
    assert res["added"] == 1
    assert res["skipped"] == 1
    assert len(res["failed"]) == 1
    assert res["failed"][0]["id"] == "c3"
    assert "N2词汇" in calls[0]["tags"]
    assert "kikusub" in calls[0]["tags"]


def test_anki_routes_status_and_push(tmp_path, monkeypatch):
    monkeypatch.setattr(lexicon_store, "load_cards", lambda: [_sample_card("c1", "覚悟")])

    def fake_urlopen(req, timeout=3.0):
        body = json.loads(req.data.decode("utf-8"))
        if body["action"] == "version":
            return _FakeResponse({"result": 6, "error": None})
        if body["action"] == "deckNames":
            return _FakeResponse({"result": ["Default"], "error": None})
        if body["action"] == "modelNames":
            return _FakeResponse({"result": ["Basic"], "error": None})
        if body["action"] == "modelFieldNames":
            return _FakeResponse({"result": ["Front", "Back"], "error": None})
        if body["action"] == "addNote":
            return _FakeResponse({"result": 999, "error": None})
        raise AssertionError(f"unexpected action: {body['action']}")

    monkeypatch.setattr(anki_connect.urllib.request, "urlopen", fake_urlopen)
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    with TestClient(app) as client:
        st = client.get("/api/anki/status", headers=AUTH)
        assert st.status_code == 200
        assert st.json()["connected"] is True

        pushed = client.post(
            "/api/anki/push",
            headers=AUTH,
            json={"card_ids": ["c1"], "deck_name": "Default", "model_name": "Basic"},
        )
        assert pushed.status_code == 200
        assert pushed.json()["added"] == 1

        # 离线时 /api/anki/push 返回 503 友好错误，不崩溃
        def fail_urlopen(req, timeout=3.0):
            raise urllib.error.URLError("Connection refused")

        monkeypatch.setattr(anki_connect.urllib.request, "urlopen", fail_urlopen)
        offline_push = client.post(
            "/api/anki/push",
            headers=AUTH,
            json={"all_cards": True, "deck_name": "Default"},
        )
        assert offline_push.status_code == 503
