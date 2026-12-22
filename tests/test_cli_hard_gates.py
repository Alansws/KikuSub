"""CLI 硬门禁、qa garble、qa final 与 prompts render 新鲜度守卫测试。"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import pytest

from tools.kikusub import cmd_ai, cmd_diag
from tools.kikusub.cli_common import CliError


class _FakeClient:
    def __init__(self, routes: dict, *, sensitive: bool = False, port: int = 19999, session_id: str = "sid_test", project_id: str = ""):
        self.routes = routes
        self._sensitive = sensitive
        self.port = port
        self.session_id = session_id
        self.project_id = project_id or session_id
        self.calls: list[tuple[str, str]] = []

    def is_sensitive(self) -> bool:
        return self._sensitive

    def get(self, path: str):
        self.calls.append(("GET", path))
        if path in self.routes:
            val = self.routes[path]
            if isinstance(val, Exception):
                raise val
            return val
        base = path.split("?", 1)[0]
        if base in self.routes:
            val = self.routes[base]
            if isinstance(val, Exception):
                raise val
            return val
        return {}

    def post(self, path: str, body: dict):
        self.calls.append(("POST", path))
        if path in self.routes:
            val = self.routes[path]
            if callable(val):
                return val(body)
            return val
        return {"path": "/tmp/p.json", "count": 1, "warnings": []}


def _write_proposal(tmp_path: Path, items: list[dict]) -> Path:
    p = tmp_path / "prop.json"
    p.write_text(json.dumps({"version": 1, "kind": "translate", "items": items}, ensure_ascii=False), encoding="utf-8")
    return p


def test_propose_translate_blocks_missing_glossary_and_allows_escape(tmp_path):
    prop = _write_proposal(tmp_path, [{"i": 1, "before": "アリス", "after": "爱丽丝"}])
    client = _FakeClient(
        {
            "/api/glossary": {"missing_target_count": 2, "missing_target_canonicals": ["アリス", "ボブ"]},
            "/api/qa/garble": {"errors": [], "warnings": []},
            "/api/qa": {"items": []},
        },
        sensitive=True,
    )
    args = argparse.Namespace(
        kind="translate",
        lang="zh-Hans",
        file=str(prop),
        apply=False,
        json=True,
        allow_missing_glossary=False,
        allow_unreviewed=False,
    )
    with pytest.raises(CliError) as exc_info:
        cmd_ai.cmd_propose(client, args)
    payload = json.loads(str(exc_info.value))
    assert payload["gate"] == "glossary_missing_target"
    assert payload["missing_target_count"] == 2
    assert "missing_target_canonicals" not in payload  # 敏感模式不泄词表原文

    args.allow_missing_glossary = True
    res = cmd_ai.cmd_propose(client, args)
    assert res["kind"] == "translate"


def test_propose_translate_blocks_garble_and_allows_pending_missed(tmp_path):
    prop = _write_proposal(tmp_path, [{"i": 1, "before": "さみみみみ", "after": "今天天气真好啊"}])
    client = _FakeClient(
        {
            "/api/glossary": {"missing_target_count": 0},
            "/api/qa/garble": {"errors": [{"cue_index": 1, "kind": "kana_repeat_4+"}], "warnings": []},
            "/api/qa": {
                "items": [
                    {"kind": "missed", "status": "done", "start": 1.0, "end": 2.0},
                    {"kind": "missed", "status": "pending", "start": 5.0, "end": 7.0},
                ]
            },
        }
    )
    args = argparse.Namespace(
        kind="translate",
        lang="zh-Hans",
        file=str(prop),
        apply=False,
        json=True,
        allow_missing_glossary=False,
        allow_unreviewed=False,
    )
    with pytest.raises(CliError) as exc_info:
        cmd_ai.cmd_propose(client, args)
    err = json.loads(str(exc_info.value))
    assert err["gate"] == "pre_translate_qa"
    assert err["garble_error_indices"] == [1]
    assert "pending_missed_count" not in err
    assert not any(p.startswith("/api/qa?") or p == "/api/qa" for _, p in client.calls)

    # 仅带 pending missed（无 garble error）时不再拦截，且不发起 GET /api/qa
    client_missed_only = _FakeClient(
        {
            "/api/glossary": {"missing_target_count": 0},
            "/api/qa/garble": {"errors": [], "warnings": []},
            "/api/qa": {"items": [{"kind": "missed", "status": "pending", "start": 5.0, "end": 7.0}]},
        }
    )
    res_ok = cmd_ai.cmd_propose(client_missed_only, args)
    assert res_ok["kind"] == "translate"
    assert not any(p.startswith("/api/qa?") or p == "/api/qa" for _, p in client_missed_only.calls)

    # --allow-unreviewed 放行并附带反脑补软提醒
    args.allow_unreviewed = True
    res = cmd_ai.cmd_propose(client, args)
    assert res["source_mismatch_warnings"][0]["kind"] == "source_garble_fluent_target"


def test_prompt_freshness_warning(tmp_path):
    prop = _write_proposal(tmp_path, [{"i": 50, "before": "hello", "after": "你好"}])
    port = 28888
    sid = "sid_fresh"
    state_path = Path(tempfile.gettempdir()) / f"kikusub_prompt_state_{port}_{sid}.json"
    try:
        state_path.write_text(
            json.dumps({"translate": {"kind": "translate", "lang": "zh-Hans", "from": 1, "to": 20, "total": 100, "ts": time.time()}}),
            encoding="utf-8",
        )
        client = _FakeClient(
            {
                "/api/glossary": {"missing_target_count": 0},
                "/api/qa/garble": {"errors": [], "warnings": []},
                "/api/qa": {"items": []},
                "/api/cues": {"cues": [{"text": "x"}] * 100},
            },
            port=port,
            session_id=sid,
        )
        args = argparse.Namespace(
            kind="translate",
            lang="zh-Hans",
            file=str(prop),
            apply=False,
            json=True,
            allow_missing_glossary=False,
            allow_unreviewed=False,
        )
        res = cmd_ai.cmd_propose(client, args)
        assert "无交集" in res.get("prompt_freshness_warning", "")
    finally:
        state_path.unlink(missing_ok=True)


def test_qa_final_all_green_and_blockers():
    green_client = _FakeClient(
        {
            "/api/qa/final": {
                "version": 2,
                "passed": True,
                "source_only": False,
                "scope": None,
                "checks": {
                    "garble": {"passed": True, "error_count": 0, "warn_count": 0},
                    "glossary": {"passed": True, "missing_target_count": 0},
                    "timeline": {"passed": True, "error_count": 0, "warn_count": 0},
                    "translation_and_style": {"passed": True, "skipped": False, "lang": "zh-Hans"},
                    "acoustic_gaps": {"advisory_only": True, "total": 3},
                },
                "blockers": [],
                "blocking_reasons": [],
                "advisories": {"acoustic_gaps_total": 3, "handoff_count": 0},
                "sensitive": False,
                "redacted": False,
            }
        }
    )
    args = argparse.Namespace(
        qa_action="final",
        chapter="",
        start=None,
        end=None,
        all_scopes=False,
        lang="zh-Hans",
        source_only=False,
        json=True,
    )
    res_green = cmd_diag.cmd_qa(green_client, args)
    assert res_green["passed"] is True
    assert res_green["blockers"] == []
    assert len(green_client.calls) == 1
    assert green_client.calls[0][1].startswith("/api/qa/final")

    # source_only 跳过译文与风格验收；声学空档仅进 advisories 不进 blockers
    red_client = _FakeClient(
        {
            "/api/qa/final": {
                "version": 2,
                "passed": False,
                "source_only": True,
                "scope": None,
                "checks": {
                    "garble": {"passed": False, "error_count": 1, "warn_count": 0},
                    "glossary": {"passed": False, "missing_target_count": 1},
                    "timeline": {"passed": False, "error_count": 2, "warn_count": 0},
                    "translation_and_style": {"passed": True, "skipped": True, "lang": "zh-Hans"},
                    "acoustic_gaps": {"advisory_only": True, "total": 5},
                },
                "blockers": [
                    {"check": "garble", "count": 1, "message": "garble", "fix": "fix garble"},
                    {"check": "glossary", "count": 1, "message": "glossary", "fix": "fix glossary"},
                    {"check": "timeline", "count": 2, "message": "timeline", "fix": "fix timeline"},
                ],
                "blocking_reasons": ["garble", "glossary", "timeline"],
                "advisories": {"acoustic_gaps_total": 5, "handoff_count": 1},
                "sensitive": False,
                "redacted": False,
            }
        }
    )
    args.source_only = True
    res_red = cmd_diag.cmd_qa(red_client, args)
    assert res_red["passed"] is False
    assert res_red["checks"]["translation_and_style"]["skipped"] is True
    assert {b["check"] for b in res_red["blockers"]} == {"garble", "glossary", "timeline"}
    assert "high_energy_missed" not in {b["check"] for b in res_red["blockers"]}
    assert res_red["advisories"]["acoustic_gaps_total"] == 5
