"""Phase 3 CLI 测试：翻译风格记忆库 (`style`)、提示词库 (`prompts`) 与专名词表 v2 (`glossary`)。"""

from __future__ import annotations

import json

from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _runtime


def test_style_status_sensitive_redacts_examples(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/style-memory"): lambda h, b: (
            200,
            {
                "active_profile": "p1",
                "profiles": [{"id": "p1", "name": "番剧口语", "max_inject": 8}],
                "examples": [{"id": "e1", "src": "秘密台词原文", "dst": "秘密译文"}],
                "term_prefs": [],
                "stats": {"total": 1},
                "sensitive": True,
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["style", "status", "--json", "--runtime", str(rt)]) == 0
    raw_out = capsys.readouterr().out
    assert "秘密台词原文" not in raw_out
    assert "秘密译文" not in raw_out
    out = json.loads(raw_out)
    assert out["redacted"] is True
    assert out["example_count"] == 1


def test_style_term_pref_blocks_plaintext_in_sensitive_mode(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
    }
    rt = _runtime(tmp_path, server)
    code = kikusub.main(
        ["style", "term-pref", "add", "--jp", "先輩", "--prefer", "学长", "--runtime", str(rt)]
    )
    assert code != 0
    capsys.readouterr()


def test_prompts_select_uses_query_param_and_crud(server, tmp_path, capsys):
    seen_select_paths = []

    class CustomHandler(_Handler):
        def do_POST(self):
            if "/api/prompts/" in self.path and "/select" in self.path:
                seen_select_paths.append(self.path)
            super().do_POST()

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/prompts"): lambda h, b: (200, {"templates": [{"id": "t1", "category": "translate", "name": "默认"}], "selected": {"translate": "t1"}}),
        ("POST", "/api/prompts"): lambda h, b: (201, {"created": "t2", "templates": []}),
        ("POST", "/api/prompts/t2/select"): lambda h, b: (200, {"selected": {"translate": "t2"}}),
    }
    # Use _Handler directly via server fixture
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["prompts", "list", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["selected"]["translate"] == "t1"

    assert kikusub.main(["prompts", "create", "--name", "自定义", "--category", "translate", "--content", "你好", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["created"] == "t2"

    assert kikusub.main(["prompts", "select", "t2", "--category", "translate", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["selected"]["translate"] == "t2"


def test_prompts_render_supports_batch_params_and_sensitive_guard(server, tmp_path, capsys):
    seen_paths = []

    def _handle_render(h, b):
        seen_paths.append(h.path)
        return (
            200,
            {
                "prompt": "【翻译 V2】\n1\n00:00:01,000 --> 00:00:02,000\nおはよう",
                "count": 120,
                "total": 1200,
                "lang": "zh-Hans",
                "chars": 42,
                "glossary_count": 3,
                "style_count": 2,
                "template_id": "v2",
                "template_name": "翻译 V2",
                "category": "translate",
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/ai/prompt"): _handle_render,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "prompts",
                "render",
                "--kind",
                "translate",
                "--lang",
                "zh-Hans",
                "--from",
                "1",
                "--to",
                "120",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["template_name"] == "翻译 V2"
    assert "おはよう" in out["prompt"]
    assert "from_index=1" in seen_paths[0]
    assert "to_index=120" in seen_paths[0]
    assert "kind=translate" in seen_paths[0]

    # 敏感隔离模式：不传 --out 必须被拒，传 --out 才落盘且 stdout 零正文
    _Handler.routes[("GET", "/api/session/mode")] = lambda h, b: (200, {"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["prompts", "render", "--kind", "translate", "--json", "--runtime", str(rt)]) != 0
    capsys.readouterr()

    out_file = tmp_path / "rendered.txt"
    assert (
        kikusub.main(
            ["prompts", "render", "--kind", "translate", "--out", str(out_file), "--json", "--runtime", str(rt)]
        )
        == 0
    )
    raw = capsys.readouterr().out
    assert "おはよう" not in raw
    meta = json.loads(raw)
    assert meta["redacted"] is True
    assert out_file.read_text(encoding="utf-8").startswith("【翻译 V2】")


def test_glossary_v2_discover_scan_apply_and_global(server, tmp_path, capsys):
    calls = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/history/checkpoint"): lambda h, b: (calls.append(("checkpoint", b)), (200, {"ok": True}))[1],
        ("POST", "/api/glossary/discover"): lambda h, b: (200, {"candidates": [{"src": "綾波"}]}),
        ("POST", "/api/glossary/scan"): lambda h, b: (200, {"hits": [{"index": 1}]}),
        ("POST", "/api/glossary/apply"): lambda h, b: (calls.append(("apply", b)), (200, {"changed": 2}))[1],
        ("GET", "/api/glossary/global"): lambda h, b: (200, {"entities": [{"src": "碇シンジ", "dst": "碇真嗣"}]}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["glossary", "discover", "--limit", "20", "--json", "--runtime", str(rt)]) == 0
    assert len(json.loads(capsys.readouterr().out)["candidates"]) == 1

    assert kikusub.main(["glossary", "scan", "--threshold", "0.8", "--json", "--runtime", str(rt)]) == 0
    assert len(json.loads(capsys.readouterr().out)["hits"]) == 1

    assert kikusub.main(["glossary", "apply", "--indices", "1", "2", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["changed"] == 2
    assert any(c[0] == "checkpoint" for c in calls)

    assert kikusub.main(["glossary", "global", "list", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["entities"][0]["dst"] == "碇真嗣"


def test_glossary_add_preserves_existing_v2_translation_entities(server, tmp_path, capsys):
    store = {"entities": []}

    def _get_glossary(h, b):
        # 模拟真实后端：entries(legacy_view) 仅含带 aliases 的纠错卡，不含纯翻译卡
        legacy = []
        for ent in store["entities"]:
            for alias in ent.get("aliases") or []:
                legacy.append({"src": alias, "dst": ent["canonical"], "note": ent.get("note", "")})
        return (200, {"entities": list(store["entities"]), "entries": legacy, "count": len(store["entities"])})

    def _post_glossary(h, b):
        assert "entities" in b, "v2 后端应写回 entities，避免 legacy entries 丢弃翻译卡"
        store["entities"] = [dict(x) for x in b["entities"]]
        return (200, {"entities": list(store["entities"]), "count": len(store["entities"])})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/glossary"): _get_glossary,
        ("POST", "/api/glossary"): _post_glossary,
    }
    rt = _runtime(tmp_path, server)

    # 连续添加 3 条翻译卡 + 1 条纠错卡，全部应累加保留
    assert kikusub.main(["glossary", "add", "エリィちゃん", "艾莉", "--note", "角色", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "栞那", "环奈", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "模範囚", "模范囚犯", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "甘夏", "カンナ", "--json", "--runtime", str(rt)]) == 0
    out = json.loads(capsys.readouterr().out)

    assert out["count"] == 4
    by_canonical = {e["canonical"]: e for e in store["entities"]}
    assert by_canonical["エリィちゃん"]["target"] == "艾莉"
    assert by_canonical["栞那"]["target"] == "环奈"
    assert by_canonical["模範囚"]["target"] == "模范囚犯"
    assert by_canonical["カンナ"]["aliases"] == ["甘夏"]
