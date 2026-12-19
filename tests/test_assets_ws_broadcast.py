"""全局资产写操作 WebSocket 广播与磁盘指纹端点测试。"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import asset_snapshots as snaps  # noqa: E402
from core import glossary, lexicon, prompts, translation_style  # noqa: E402
from server.app import _asset_domain_for_mutation, create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "test-token-assets-ws-broadcast"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "translation_style.json"))
    monkeypatch.setenv(snaps.ENV_SNAPSHOTS_DIR, str(tmp_path / "asset_snapshots"))
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    return client, app, tmp_path, cfg


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", "/api/lexicon/cards", "lexicon"),
        ("PATCH", "/api/lexicon/cards/c1", "lexicon"),
        ("DELETE", "/api/lexicon/cards/c1", "lexicon"),
        ("POST", "/api/lexicon/import/", "lexicon"),
        ("POST", "/api/style-memory/examples", "style"),
        ("PATCH", "/api/style-memory/examples/e1", "style"),
        ("DELETE", "/api/style-memory/examples/e1", "style"),
        ("POST", "/api/prompts", "prompts"),
        ("PATCH", "/api/prompts/p1", "prompts"),
        ("DELETE", "/api/prompts/p1", "prompts"),
        ("POST", "/api/prompts/p1/select", "prompts"),
        ("POST", "/api/prompts/p1/reset", "prompts"),
        ("POST", "/api/glossary/global", "glossary_global"),
        ("POST", "/api/glossary/global/promote", "glossary_global"),
        ("POST", "/api/assets/snapshots/lexicon/snap_1/restore", "lexicon"),
        ("POST", "/api/assets/snapshots/style/snap_2/restore", "style"),
        ("POST", "/api/assets/snapshots/prompts/snap_3/restore", "prompts"),
        ("POST", "/api/assets/snapshots/glossary_global/snap_4/restore", "glossary_global"),
    ],
)
def test_asset_domain_for_mutation_writes(method: str, path: str, expected: str):
    assert _asset_domain_for_mutation(method, path) == expected


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/lexicon/cards"),
        ("GET", "/api/style-memory"),
        ("GET", "/api/prompts"),
        ("POST", "/api/lexicon/search"),
        ("POST", "/api/lexicon/match"),
        ("POST", "/api/lexicon/review/queue"),
        ("POST", "/api/lexicon/near-forms"),
        ("POST", "/api/lexicon/romaji"),
        ("POST", "/api/lexicon/family-suggestions"),
        ("POST", "/api/lexicon/export"),
        ("POST", "/api/lexicon/autofill"),
        ("POST", "/api/lexicon/capture-clip"),
        ("POST", "/api/style-memory/preview-match"),
        ("POST", "/api/style-memory/lint"),
        ("POST", "/api/style-memory/distill-prompt"),
        ("POST", "/api/style-memory/distill-local"),
        ("POST", "/api/style-memory/mine"),
        ("POST", "/api/glossary/global/match"),
        ("POST", "/api/glossary"),
        ("POST", "/api/assets/snapshots/invalid_domain/snap_1/restore"),
        ("POST", "/api/assets/snapshots/lexicon/snap_1/other"),
        ("POST", "/api/assets/snapshots/lexicon"),
        ("DELETE", "/api/assets/snapshots/lexicon/snap_1"),
    ],
)
def test_asset_domain_for_mutation_excludes_non_writes(method: str, path: str):
    assert _asset_domain_for_mutation(method, path) is None


def test_asset_versions_auth_and_fingerprint_change(env):
    client, _app, tmp_path, cfg = env
    assert client.get("/api/assets/versions").status_code == 401

    resp = client.get("/api/assets/versions", headers=_headers())
    assert resp.status_code == 200
    versions_before = resp.json()["versions"]
    assert set(versions_before.keys()) == {"lexicon", "style", "prompts", "glossary_global"}
    assert versions_before["lexicon"] == "missing"

    lex_path = lexicon.default_path()
    lex_path.write_text(
        json.dumps({"version": 1, "cards": [{"id": "c1", "term": "言葉"}], "fillers": {"extra": [], "muted": []}}),
        encoding="utf-8",
    )
    style_path = translation_style.default_path()
    style_path.write_text(json.dumps({"version": 1, "examples": []}), encoding="utf-8")
    prompts.save_library(
        {"templates": [{"id": "t1", "name": "默认", "content": "{{SRT}}", "category": "translate"}]},
        path=tmp_path / "prompts.json",
    )
    g_path = glossary.global_store_path(cfg.output_dir)
    g_path.parent.mkdir(parents=True, exist_ok=True)
    g_path.write_text(json.dumps({"version": 1, "entries": []}), encoding="utf-8")

    versions_after = client.get("/api/assets/versions", headers=_headers()).json()["versions"]
    assert versions_after["lexicon"] != versions_before["lexicon"]
    assert versions_after["style"] != versions_before["style"]
    assert versions_after["prompts"] != versions_before["prompts"]
    assert versions_after["glossary_global"] != versions_before["glossary_global"]

    time.sleep(0.01)
    lex_path.write_text(
        json.dumps({"version": 1, "cards": [{"id": "c1", "term": "言葉"}, {"id": "c2", "term": "世界"}], "fillers": {"extra": [], "muted": []}}),
        encoding="utf-8",
    )
    versions_next = client.get("/api/assets/versions", headers=_headers()).json()["versions"]
    assert versions_next["lexicon"] != versions_after["lexicon"]
    assert versions_next["style"] == versions_after["style"]


def test_ws_broadcasts_assets_changed_on_write_and_skips_readonly_post(env):
    client, app, _tmp, _cfg = env
    events: list[dict] = []
    app.state.ws_hub.publish = lambda payload: events.append(dict(payload))

    # 只读 POST 不广播
    r_search = client.post("/api/lexicon/search", json={"query": "テスト"}, headers=_headers())
    assert r_search.status_code == 200
    assert not any(ev.get("type") == "assets_changed" for ev in events)

    # 词库写入广播 lexicon
    r_add = client.post(
        "/api/lexicon/cards",
        json={"card": {"term": "朝焼け", "reading": "あさやけ", "meaning": "朝霞"}},
        headers={**_headers(), "X-Kikusub-Actor": "cli"},
    )
    assert r_add.status_code == 200
    asset_events = [ev for ev in events if ev.get("type") == "assets_changed"]
    assert len(asset_events) == 1
    assert asset_events[0]["domain"] == "lexicon"
    assert asset_events[0]["source"] == "cli"
    assert asset_events[0]["path"] == "/api/lexicon/cards"

    # 全局专名总库写入广播 glossary_global
    r_gl = client.post(
        "/api/glossary/global",
        json={"entities": [{"canonical": "桜木", "target": "樱木", "kind": "person"}]},
        headers=_headers(),
    )
    assert r_gl.status_code == 200
    asset_events = [ev for ev in events if ev.get("type") == "assets_changed"]
    assert len(asset_events) == 2
    assert asset_events[1]["domain"] == "glossary_global"
