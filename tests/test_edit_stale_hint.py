"""单条编辑 `patch_cue` 与 `kikusub edit` 译文过期提醒单测。"""

from __future__ import annotations

import argparse

from fastapi.testclient import TestClient

from core.subtitles import SubtitleCue
from server import app as server_app
from server.config import ServerConfig
from server.sessions import TranslationTrack
from tools.kikusub import cmd_cues


def test_patch_cue_and_cmd_edit_stale_translations_hint(tmp_path):
    cfg = ServerConfig(
        output_dir=tmp_path,
        token="tok",
        settings_path=tmp_path / "settings.json",
    )
    app = server_app.create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok"}
    session = app.state.sessions.get(None)
    headers["X-KikuSub-Session"] = session.id

    session.replace_review([SubtitleCue(0.0, 2.0, "こんにちは")], label="initial")
    session.set_translation(
        TranslationTrack(lang="zh-Hans", texts=["你好"], base=["こんにちは"]),
        label="tr",
    )

    # 仅改时间 → 不标 stale
    r_time = client.patch("/api/cues/0", headers=headers, json={"start": 0.1})
    assert r_time.status_code == 200
    assert "stale_translations" not in r_time.json()

    # 仅改标点（rebased 吸收）→ 不标 stale
    r_punct = client.patch("/api/cues/0", headers=headers, json={"text": "こんにちは。"})
    assert r_punct.status_code == 200
    assert "stale_translations" not in r_punct.json()

    # 改原文 → 返回 stale_translations: ["zh-Hans"]
    r_text = client.patch("/api/cues/0", headers=headers, json={"text": "こんばんは"})
    assert r_text.status_code == 200
    assert r_text.json()["stale_translations"] == ["zh-Hans"]

    # cmd_edit Standard / Sensitive hint
    class _StubClient:
        def __init__(self, sensitive: bool):
            self._sens = sensitive

        def is_sensitive(self) -> bool:
            return self._sens

        def patch(self, _path: str, _body: dict):
            return {
                "cues": [{"start": 0.1, "end": 2.0, "text": "こんばんは"}],
                "count": 1,
                "can_undo": True,
                "undo_label": "edit",
                "stale_translations": ["zh-Hans"],
            }

    ns_std = argparse.Namespace(index=1, text="こんばんは", start=None, end=None, label="", json=True)
    out_std = cmd_cues.cmd_edit(_StubClient(False), ns_std)
    assert out_std["stale_translations"] == ["zh-Hans"]
    assert "kikusub translate edit 1 --lang zh-Hans --text" in out_std["hint"]

    ns_sens = argparse.Namespace(index=1, text=None, start=0.2, end=None, label="", json=True)
    out_sens = cmd_cues.cmd_edit(_StubClient(True), ns_sens)
    assert out_sens["stale_translations"] == ["zh-Hans"]
    assert "--text" not in out_sens["hint"]
