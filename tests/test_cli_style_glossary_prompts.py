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

    assert kikusub.main(["prompts", "create", "--name", "自定义", "--category", "translate", "--content", "你好\n{{SRT}}", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["created"] == "t2"

    assert kikusub.main(["prompts", "select", "t2", "--category", "translate", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["selected"]["translate"] == "t2"


def test_prompts_render_supports_batch_params_and_sensitive_guard(server, tmp_path, capsys):
    seen_paths = []

    def _handle_render(h, b):
        seen_paths.append(_Handler.last_path)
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
        ("POST", "/api/cues/milestones"): lambda h, b: (calls.append(("checkpoint", b)), (200, {"item": {"id": "ms_1"}, "count": 1}))[1],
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
    assert not any(c[0] == "checkpoint" for c in calls)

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

    def _post_glossary_upsert(h, b):
        from core.glossary import GlossaryEntity, upsert_entity

        ents = [GlossaryEntity.from_mapping(e) for e in store["entities"]]
        updated, meta = upsert_entity(
            ents,
            canonical=b.get("canonical", ""),
            target=b.get("target", ""),
            aliases=b.get("aliases") or [],
            note=b.get("note", ""),
            alias_only=bool(b.get("alias_only", False)),
            match_dst_as_canonical=bool(b.get("match_dst_as_canonical", False)),
        )
        store["entities"] = [e.to_dict() for e in updated]
        return (
            200,
            {
                "status": meta["status"],
                "warning": meta["warning"],
                "entity": meta["entity"],
                "count": len(store["entities"]),
                "conflict_count": sum(1 for e in updated if e.conflict_candidates),
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/glossary"): _get_glossary,
        ("POST", "/api/glossary"): _post_glossary,
        ("POST", "/api/glossary/upsert"): _post_glossary_upsert,
    }
    rt = _runtime(tmp_path, server)

    # 连续添加 3 条翻译卡 + 1 条纠错卡，全部应累加保留
    assert kikusub.main(["glossary", "add", "エリィちゃん", "艾莉", "--note", "角色", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "栞那", "环奈", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "模範囚", "模范囚犯", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert kikusub.main(["glossary", "add", "甘夏", "カンナ", "--alias-only", "--json", "--runtime", str(rt)]) == 0
    out = json.loads(capsys.readouterr().out)

    assert out["count"] == 4
    by_canonical = {e["canonical"]: e for e in store["entities"]}
    assert by_canonical["エリィちゃん"]["target"] == "艾莉"
    assert by_canonical["栞那"]["target"] == "环奈"
    assert by_canonical["模範囚"]["target"] == "模范囚犯"
    assert by_canonical["カンナ"]["aliases"] == ["甘夏"]


def test_style_export_profiles_import_batch_move_pin_and_candidates(server, tmp_path, capsys):
    seen: list[tuple[str, dict | None]] = []

    def _cap(path: str, resp: dict):
        def _fn(h, b):
            seen.append((path, b))
            return (200, resp)
        return _fn

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/style-memory"): lambda h, b: (
            200,
            {
                "version": 1,
                "active_profile": "p1",
                "profiles": [{"id": "p1"}, {"id": "p2"}, {"id": "p3"}],
                "examples": [
                    {"id": "e1", "profile": "p1", "jp": "a", "good_zh": "A"},
                    {"id": "e2", "profile": "p2", "jp": "b", "good_zh": "B"},
                    {"id": "e3", "profile": "p3", "jp": "c", "good_zh": "C"},
                ],
                "term_prefs": [
                    {"id": "t1", "profile": "p1", "jp": "x"},
                    {"id": "t3", "profile": "p3", "jp": "z"},
                ],
            },
        ),
        ("POST", "/api/style-memory/import"): _cap("import", {"ok": True, "imported": 1}),
        ("POST", "/api/style-memory/batch-move"): _cap("batch-move", {"ok": True, "copied": 2}),
        ("POST", "/api/style-memory/batch-pin"): _cap("batch-pin", {"ok": True}),
        ("GET", "/api/style-memory/candidates"): lambda h, b: (
            200,
            {"candidates": [], "skipped_source_changed": 3, "lang": "zh-Hans"},
        ),
    }
    rt = _runtime(tmp_path, server)
    out_json = tmp_path / "merged.json"
    assert kikusub.main(["style", "export", "--profiles", "p1,p2", "--out", str(out_json), "--json", "--runtime", str(rt)]) == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["example_count"] == 2
    assert meta["term_pref_count"] == 1
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert [p["id"] for p in data["profiles"]] == ["p1", "p2"]
    assert [e["id"] for e in data["examples"]] == ["e1", "e2"]

    # non-json refused with --profiles
    assert kikusub.main(["style", "export", "--profiles", "p1", "--format", "md", "--out", str(tmp_path / "x.md"), "--runtime", str(rt)]) != 0
    capsys.readouterr()

    imp_file = tmp_path / "imp.json"
    imp_file.write_text(json.dumps([{"jp": "hi", "good_zh": "嗨"}]), encoding="utf-8")
    assert kikusub.main(["style", "import", "--file", str(imp_file), "--profile", "p1", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen[-1] == ("import", {"profile": "p1", "rows": [{"jp": "hi", "good_zh": "嗨"}]})

    assert kikusub.main(["style", "batch-move", "--ids", "e1", "e2", "--to", "p3", "--copy", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen[-1] == ("batch-move", {"ids": ["e1", "e2"], "profile": "p3", "mode": "copy"})

    assert kikusub.main(["style", "batch-pin", "--ids", "e1", "--unpin", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen[-1] == ("batch-pin", {"ids": ["e1"], "pinned": False})

    assert kikusub.main(["style", "candidates", "--runtime", str(rt)]) == 0
    assert "已自动跳过 3 条" in capsys.readouterr().out


def test_prompts_placeholder_guard_and_dry_run(server, tmp_path, capsys):
    writes: list[str] = []

    def _post(h, b):
        writes.append("POST")
        return (201, {"created": "t_new"})

    def _patch(h, b):
        writes.append("PATCH")
        return (200, {"ok": True})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/prompts"): lambda h, b: (
            200,
            {"templates": [{"id": "d1", "category": "polish_dual", "name": "双轨"}]},
        ),
        ("POST", "/api/prompts"): _post,
        ("PATCH", "/api/prompts/d1"): _patch,
    }
    rt = _runtime(tmp_path, server)

    # create missing {{SRT}} blocked
    assert kikusub.main(["prompts", "create", "--name", "bad", "--category", "translate", "--content", "no placeholder", "--runtime", str(rt)]) != 0
    capsys.readouterr()
    assert writes == []

    # dry-run with valid placeholder does not write
    assert kikusub.main(["prompts", "create", "--name", "ok", "--category", "translate", "--content", "翻:\n{{SRT}}", "--dry-run", "--json", "--runtime", str(rt)]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True and "{{SRT}}" in dry["placeholders"]
    assert writes == []

    # allow-missing-placeholder bypasses
    assert kikusub.main(["prompts", "create", "--name", "force", "--category", "translate", "--content", "x", "--allow-missing-placeholder", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert writes == ["POST"]

    # update checks polish_dual category from GET /api/prompts
    assert kikusub.main(["prompts", "update", "d1", "--content", "only {{SRT_A}}", "--runtime", str(rt)]) != 0
    capsys.readouterr()
    assert writes == ["POST"]

    assert kikusub.main(["prompts", "update", "d1", "--content", "{{SRT_A}}\n{{SRT_B}}", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert writes == ["POST", "PATCH"]


def test_prompts_render_defaults_style_profile_auto_and_off(server, tmp_path, capsys):
    seen_paths: list[str] = []

    def _prompt(h, b):
        seen_paths.append(_Handler.last_path)
        return (200, {"prompt": "ok", "count": 1, "chars": 2, "style_count": 1, "style_profile": "pf_auto"})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/ai/prompt"): _prompt,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["prompts", "render", "--kind", "translate", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert "style_profile=auto" in seen_paths[-1]

    assert kikusub.main(["prompts", "render", "--kind", "translate", "--style-profile", "off", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert "style_profile=off" in seen_paths[-1]


def test_style_profiles_update_banned_zh_partial(server, tmp_path, capsys):
    seen_bodies: list[dict] = []

    def _save(h, b):
        seen_bodies.append(b)
        return (200, {"ok": True, "active_profile": "pf_rj01"})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/style-memory/profiles"): _save,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(
        [
            "style", "profiles", "update",
            "--id", "pf_rj01",
            "--banned-zh", "猛,爽，咱们",
            "--forbid-mid-ellipsis",
            "--json",
            "--runtime", str(rt),
        ]
    ) == 0
    capsys.readouterr()
    assert seen_bodies[-1] == {
        "activate": False,
        "id": "pf_rj01",
        "banned_zh": ["猛", "爽", "咱们"],
        "forbid_mid_ellipsis": True,
    }


def test_style_profiles_inherit_default_cli(server, tmp_path, capsys):
    seen_bodies: list[dict] = []
    sensitive_flag = [False]

    def _save(h, b):
        seen_bodies.append(b)
        inherit_val = bool(b.get("inherit_default", False))
        return (
            200,
            {
                "ok": True,
                "active_profile": b.get("id") or "pf_x",
                "profiles": [
                    {
                        "id": "default",
                        "name": "通用默认",
                        "max_inject": 10,
                        "inherit_default": False,
                        "banned_zh": ["绝密禁词"],
                    },
                    {
                        "id": b.get("id") or "pf_x",
                        "name": b.get("name") or "测试分组",
                        "max_inject": 10,
                        "inherit_default": inherit_val,
                        "banned_zh": ["绝密禁词2"],
                    },
                ],
                "examples": [{"id": "sty_1", "jp": "秘密", "good_zh": "保密"}],
                "term_prefs": [{"id": "tp_1", "jp": "秘密", "prefer": "保密"}],
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (
            200,
            {"mode": "sensitive" if sensitive_flag[0] else "standard", "sensitive": sensitive_flag[0]},
        ),
        ("POST", "/api/style-memory/profiles"): _save,
    }
    rt = _runtime(tmp_path, server)

    # 1. create --inherit-default -> inherit_default=True
    assert kikusub.main(
        ["style", "profiles", "create", "--name", "测试分组", "--inherit-default", "--json", "--runtime", str(rt)]
    ) == 0
    capsys.readouterr()
    assert seen_bodies[-1] == {"activate": False, "name": "测试分组", "inherit_default": True}

    # 2. update --inherit-default -> inherit_default=True
    assert kikusub.main(
        ["style", "profiles", "update", "--id", "pf_x", "--inherit-default", "--json", "--runtime", str(rt)]
    ) == 0
    capsys.readouterr()
    assert seen_bodies[-1] == {"activate": False, "id": "pf_x", "inherit_default": True}

    # 3. update --no-inherit-default -> inherit_default=False
    assert kikusub.main(
        ["style", "profiles", "update", "--id", "pf_x", "--no-inherit-default", "--json", "--runtime", str(rt)]
    ) == 0
    capsys.readouterr()
    assert seen_bodies[-1] == {"activate": False, "id": "pf_x", "inherit_default": False}

    # 4. update without --inherit-default / --no-inherit-default -> key omitted
    assert kikusub.main(
        ["style", "profiles", "update", "--id", "pf_x", "--max-inject", "12", "--json", "--runtime", str(rt)]
    ) == 0
    capsys.readouterr()
    assert seen_bodies[-1] == {"activate": False, "id": "pf_x", "max_inject": 12}
    assert "inherit_default" not in seen_bodies[-1]

    # 5. sensitive mode preserves inherit_default boolean in redacted profiles[] without leaking text
    sensitive_flag[0] = True
    assert kikusub.main(
        ["style", "profiles", "update", "--id", "pf_x", "--inherit-default", "--json", "--runtime", str(rt)]
    ) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["redacted"] is True
    assert "examples" not in out
    assert "term_prefs" not in out
    pf_x = next(p for p in out["profiles"] if p["id"] == "pf_x")
    assert pf_x["inherit_default"] is True
    assert "banned_zh" not in pf_x


def test_style_batch_move_mixed_ids_cli(server, tmp_path, capsys):
    seen_bodies: list[dict] = []

    def _move(h, b):
        seen_bodies.append(b)
        mode = b.get("mode", "move")
        return (
            200,
            {
                "ok": True,
                "mode": mode,
                "moved": 2 if mode == "move" else 0,
                "copied": 2 if mode == "copy" else 0,
                "skipped": 0,
                "moved_examples": 1 if mode == "move" else 0,
                "moved_term_prefs": 1 if mode == "move" else 0,
                "copied_examples": 1 if mode == "copy" else 0,
                "copied_term_prefs": 1 if mode == "copy" else 0,
                "profile": b["profile"],
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/style-memory/batch-move"): _move,
    }
    rt = _runtime(tmp_path, server)

    assert (
        kikusub.main(
            [
                "style",
                "batch-move",
                "--ids",
                "sty_1",
                "tp_1",
                "--to",
                "pf_dst",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "已批量移动 2 条风格条目 → pf_dst" in out
    assert seen_bodies[-1] == {"ids": ["sty_1", "tp_1"], "profile": "pf_dst", "mode": "move"}

    assert (
        kikusub.main(
            [
                "style",
                "batch-move",
                "--ids",
                "sty_1",
                "tp_1",
                "--to",
                "pf_dst",
                "--copy",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    copied_out = json.loads(capsys.readouterr().out)
    assert copied_out["copied"] == 2
    assert copied_out["copied_term_prefs"] == 1
    assert seen_bodies[-1]["mode"] == "copy"


def test_style_status_profile_filter_standard_and_sensitive(server, tmp_path, capsys):
    store_data = {
        "active_profile": "pf_a",
        "profiles": [
            {"id": "default", "name": "通用默认", "max_inject": 8},
            {"id": "pf_a", "name": "ASMR 组", "max_inject": 6},
        ],
        "examples": [
            {"id": "sty_1", "profile": "default", "jp": "A", "good_zh": "甲"},
            {"id": "sty_2", "profile": "pf_a", "jp": "B", "good_zh": "乙"},
        ],
        "term_prefs": [
            {"id": "tp_1", "profile": "default", "jp": "X", "prefer": "1"},
            {"id": "tp_2", "profile": "pf_a", "jp": "Y", "prefer": "2"},
        ],
        "stats": {"total": 2},
        "history": {},
    }
    mode_state = {"mode": "standard", "sensitive": False}
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, mode_state),
        ("GET", "/api/style-memory"): lambda h, b: (200, store_data),
    }
    rt = _runtime(tmp_path, server)

    # Standard 模式：active / 名称 / ID 同时过滤 examples 和 term_prefs
    assert kikusub.main(["style", "status", "--profile", "active", "--json", "--runtime", str(rt)]) == 0
    out_active = json.loads(capsys.readouterr().out)
    assert out_active["filtered_profile"] == "pf_a"
    assert [e["id"] for e in out_active["examples"]] == ["sty_2"]
    assert [t["id"] for t in out_active["term_prefs"]] == ["tp_2"]

    assert kikusub.main(["style", "status", "--profile", "通用默认", "--json", "--runtime", str(rt)]) == 0
    out_name = json.loads(capsys.readouterr().out)
    assert out_name["filtered_profile"] == "default"
    assert [e["id"] for e in out_name["examples"]] == ["sty_1"]
    assert [t["id"] for t in out_name["term_prefs"]] == ["tp_1"]

    # 不存在的分组报错
    assert kikusub.main(["style", "status", "--profile", "nope", "--json", "--runtime", str(rt)]) == 2
    capsys.readouterr()

    # Sensitive 模式：仍校验分组，返回 filtered_profile 与计数且不泄露正文
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["style", "status", "--profile", "pf_a", "--json", "--runtime", str(rt)]) == 0
    out_sens = json.loads(capsys.readouterr().out)
    assert out_sens["redacted"] is True
    assert out_sens["filtered_profile"] == "pf_a"
    assert out_sens["example_count"] == 1
    assert out_sens["term_pref_count"] == 1
    assert "examples" not in out_sens
    assert "term_prefs" not in out_sens


def test_style_update_standard_and_sensitive(server, tmp_path, capsys):
    seen: list[tuple[str, dict]] = []
    mode_state = {"mode": "standard", "sensitive": False}

    def _patch_ex(h, b):
        seen.append(b)
        return (200, {"ok": True, "example": {"id": "sty_1", **b}, "stats": {"total": 1}})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, mode_state),
        ("PATCH", "/api/style-memory/examples/sty_1"): _patch_ex,
    }
    rt = _runtime(tmp_path, server)

    # 无参数报错
    assert kikusub.main(["style", "update", "sty_1", "--runtime", str(rt)]) == 2
    capsys.readouterr()

    # Standard 模式原地更新
    assert (
        kikusub.main(
            [
                "style",
                "update",
                "sty_1",
                "--good-zh",
                "新译文",
                "--pinned",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    res = json.loads(capsys.readouterr().out)
    assert res["example"]["good_zh"] == "新译文"
    assert seen[-1] == {"good_zh": "新译文", "pinned": True}

    # Sensitive 模式拦截明文参数，允许 --file
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["style", "update", "sty_1", "--good-zh", "明文", "--runtime", str(rt)]) == 2
    capsys.readouterr()

    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps({"good_zh": "脱敏文件更新"}), "utf-8")
    assert (
        kikusub.main(["style", "update", "sty_1", "--file", str(patch_file), "--json", "--runtime", str(rt)])
        == 0
    )
    sens_res = json.loads(capsys.readouterr().out)
    assert sens_res["redacted"] is True
    assert "example" not in sens_res


def test_style_add_batch_array_and_term_pref_compact(server, tmp_path, capsys):
    seen_imports: list[dict] = []

    def _imp(h, b):
        seen_imports.append(b)
        return (200, {"ok": True, "imported": len(b.get("rows") or []), "stats": {"total": 2}})

    def _tp(h, b):
        return (
            200,
            {
                "ok": True,
                "item": {"id": "tp_new", "profile": "default", "jp": b["jp"], "prefer": b["prefer"]},
                "term_prefs": [{"id": "tp_old"}, {"id": "tp_new"}],
                "stats": {"total": 2},
                "history": {"can_undo": True},
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/style-memory/import"): _imp,
        ("POST", "/api/style-memory/term-prefs"): _tp,
    }
    rt = _runtime(tmp_path, server)

    arr_file = tmp_path / "batch.json"
    arr_file.write_text(json.dumps([{"jp": "A", "good_zh": "甲"}, {"jp": "B", "good_zh": "乙"}]), "utf-8")
    assert (
        kikusub.main(["style", "add", "--file", str(arr_file), "--profile", "pf_a", "--json", "--runtime", str(rt)])
        == 0
    )
    imp_out = json.loads(capsys.readouterr().out)
    assert imp_out["imported"] == 2
    assert seen_imports[-1]["profile"] == "pf_a"

    # term-pref add 默认精简输出，--full 返回全表
    assert (
        kikusub.main(["style", "term-pref", "add", "--jp", "先生", "--prefer", "老师", "--json", "--runtime", str(rt)])
        == 0
    )
    compact_tp = json.loads(capsys.readouterr().out)
    assert compact_tp["item"]["id"] == "tp_new"
    assert "term_prefs" not in compact_tp

    assert (
        kikusub.main(
            ["style", "term-pref", "add", "--jp", "先生", "--prefer", "老师", "--full", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    full_tp = json.loads(capsys.readouterr().out)
    assert len(full_tp["term_prefs"]) == 2


def test_style_term_pref_add_file_standard_and_sensitive(server, tmp_path, capsys):
    seen_batches: list[dict] = []
    mode_state = {"mode": "standard", "sensitive": False}

    def _batch(h, b):
        seen_batches.append(b)
        return (
            200,
            {
                "ok": True,
                "imported": len(b.get("items") or []),
                "skipped": 0,
                "items": [
                    {"id": f"tp_{idx + 1}", "profile": b.get("profile") or "default", **row}
                    for idx, row in enumerate(b.get("items") or [])
                ],
                "stats": {"term_prefs": len(b.get("items") or [])},
                "history": {"can_undo": True},
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("POST", "/api/style-memory/term-prefs/batch"): _batch,
    }
    rt = _runtime(tmp_path, server)

    arr_f = tmp_path / "tp_arr.json"
    arr_f.write_text(json.dumps([{"jp": "先輩", "prefer": "前辈"}, {"jp": "雑魚", "prefer": "杂鱼"}]), "utf-8")
    assert (
        kikusub.main(
            ["style", "term-pref", "add", "--file", str(arr_f), "--profile", "p1", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    out_arr = json.loads(capsys.readouterr().out)
    assert out_arr["imported"] == 2
    assert len(out_arr["items"]) == 2
    assert seen_batches[-1]["profile"] == "p1"

    obj_f = tmp_path / "tp_obj.json"
    obj_f.write_text(json.dumps({"term_prefs": [{"jp": "兄", "prefer": "哥哥"}]}), "utf-8")
    assert kikusub.main(["style", "term-pref", "add", "--file", str(obj_f), "--json", "--runtime", str(rt)]) == 0
    out_obj = json.loads(capsys.readouterr().out)
    assert out_obj["imported"] == 1

    single_f = tmp_path / "tp_single.json"
    single_f.write_text(json.dumps({"jp": "妹", "prefer": "妹妹"}), "utf-8")
    assert kikusub.main(["style", "term-pref", "add", "--file", str(single_f), "--json", "--runtime", str(rt)]) == 0
    out_single = json.loads(capsys.readouterr().out)
    assert out_single["imported"] == 1

    # Sensitive mode: blocks plaintext args even with --file; --file alone returns redacted ids only
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert (
        kikusub.main(
            ["style", "term-pref", "add", "--file", str(arr_f), "--jp", "明文", "--runtime", str(rt)]
        )
        == 2
    )
    capsys.readouterr()

    assert (
        kikusub.main(
            ["style", "term-pref", "add", "--file", str(arr_f), "--profile", "p1", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    raw_sens = capsys.readouterr().out
    sens_out = json.loads(raw_sens)
    assert sens_out["redacted"] is True
    assert sens_out["ids"] == ["tp_1", "tp_2"]
    assert "items" not in sens_out
    assert "先輩" not in raw_sens
    assert "前辈" not in raw_sens


def test_style_status_no_examples_and_search(server, tmp_path, capsys):
    mode_state = {"mode": "standard", "sensitive": False}
    store = {
        "version": 1,
        "active_profile": "pf_work",
        "profiles": [
            {
                "id": "default",
                "name": "通用默认",
                "inherit_default": True,
                "banned_zh": ["晾着", "浓精"],
            },
            {
                "id": "pf_work",
                "name": "dksb-060",
                "inherit_default": False,
                "banned_zh": [],
            },
        ],
        "term_prefs": [
            {
                "id": "tp_1",
                "profile": "default",
                "jp": "ぐちょぐちょ / グチョグチョ",
                "prefer": "噗嗤噗嗤",
                "avoid": ["咕啾咕啾"],
            },
            {
                "id": "tp_2",
                "profile": "pf_work",
                "jp": "指示",
                "prefer": "要求",
                "avoid": ["吩咐"],
            },
        ],
        "examples": [
            {
                "id": "sty_1",
                "profile": "default",
                "jp": "ぐちょぐちょ言ってる",
                "bad_zh": "咕啾咕啾响",
                "good_zh": "噗嗤噗嗤响",
                "reason": "拟声词自然化",
                "terms": ["ぐちょぐちょ"],
            },
            {
                "id": "sty_2",
                "profile": "pf_work",
                "jp": "先生のこと待たせて",
                "bad_zh": "晾着老师",
                "good_zh": "让老师等这么久",
                "reason": "避开全局禁词晾着",
                "terms": ["待たせて"],
            },
        ],
        "stats": {"examples": 2, "term_prefs": 2},
        "history": {"can_undo": False},
    }
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/style-memory"): lambda h, b: (200, dict(store)),
    }
    rt = _runtime(tmp_path, server)

    # 1. style status --no-examples omits examples array but keeps profiles & term_prefs
    assert kikusub.main(["style", "status", "--no-examples", "--json", "--runtime", str(rt)]) == 0
    st = json.loads(capsys.readouterr().out)
    assert "examples" not in st
    assert st["examples_omitted"] is True
    assert st["example_count"] == 2
    assert len(st["term_prefs"]) == 2
    assert len(st["profiles"]) == 2

    # 2. style status --profile default --no-examples filters term_prefs & example_count
    assert (
        kikusub.main(["style", "status", "--profile", "default", "--no-examples", "--json", "--runtime", str(rt)])
        == 0
    )
    st_def = json.loads(capsys.readouterr().out)
    assert st_def["filtered_profile"] == "default"
    assert st_def["example_count"] == 1
    assert [t["id"] for t in st_def["term_prefs"]] == ["tp_1"]

    # 3. style search crosses profiles (finds default banned_zh & pf_work example)
    assert kikusub.main(["style", "search", "晾着", "--json", "--runtime", str(rt)]) == 0
    sr1 = json.loads(capsys.readouterr().out)
    assert sr1["counts"]["banned_zh"] == 1
    assert sr1["banned_zh_hits"][0]["profile"] == "default"
    assert sr1["counts"]["examples"] == 1
    assert sr1["examples"][0]["id"] == "sty_2"

    # 4. style search matches term_prefs & examples and respects --limit and --profile
    assert kikusub.main(["style", "search", "ぐちょ", "--limit", "1", "--json", "--runtime", str(rt)]) == 0
    sr2 = json.loads(capsys.readouterr().out)
    assert [t["id"] for t in sr2["term_prefs"]] == ["tp_1"]
    assert [e["id"] for e in sr2["examples"]] == ["sty_1"]

    assert (
        kikusub.main(["style", "search", "ぐちょ", "--profile", "dksb-060", "--json", "--runtime", str(rt)])
        == 0
    )
    sr3 = json.loads(capsys.readouterr().out)
    assert sr3["filtered_profile"] == "pf_work"
    assert sr3["counts"]["total"] == 0

    # 5. Sensitive mode: style search returns redacted counts only, zero plaintext leak
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["style", "search", "晾着", "--json", "--runtime", str(rt)]) == 0
    raw_sens = capsys.readouterr().out
    sr_sens = json.loads(raw_sens)
    assert sr_sens["redacted"] is True
    assert sr_sens["counts"]["banned_zh"] == 1
    assert sr_sens["counts"]["examples"] == 1
    assert "晾着" not in raw_sens
    assert "banned_zh_hits" not in sr_sens
    assert "examples" not in sr_sens




def test_style_dedupe_batch_delete_film_metrics_and_mine_preview_counts(server, tmp_path, capsys):
    mode_state = {"mode": "standard", "sensitive": False}
    captured = {}

    def _rec(name):
        def _fn(h, b):
            captured[name] = b
            if name == "dedupe":
                return (
                    200,
                    {
                        "ok": True,
                        "deleted": len(b.get("remove_ids") or []),
                        "stats": {"examples": 1, "recent_pass_rates": [{"media_name": "secret.mp4", "pass_rate": 0.9, "recorded_at": 1.0}]},
                        "history": {"can_undo": True},
                    },
                )
            if name == "batch-delete":
                return (
                    200,
                    {
                        "ok": True,
                        "deleted": len(b.get("ids") or []),
                        "stats": {"examples": 0, "recent_pass_rates": [{"media_name": "secret.mp4", "pass_rate": 0.9, "recorded_at": 1.0}]},
                        "history": {"can_undo": True},
                    },
                )
            if name == "film-metrics":
                return (
                    200,
                    {
                        "ok": True,
                        "stats": {"films": 1, "recent_pass_rates": [{"media_name": "secret.mp4", "pass_rate": 0.8, "recorded_at": 2.0}]},
                    },
                )
            if name == "preview":
                return (
                    200,
                    {
                        "preview": {"profile": b.get("profile") or "default", "count": 3, "term_prefs": 2},
                        "block": "STYLE BLOCK SECRET",
                    },
                )
            if name == "mine":
                return (
                    200,
                    {
                        "term_prefs": [{"jp": "秘1"}],
                        "duplicates": [{"keep_id": "sty_1"}, {"keep_id": "sty_2"}],
                        "suggested_pins": [{"id": "sty_3"}],
                    },
                )
            return (200, {"ok": True})

        return _fn

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("POST", "/api/style-memory/dedupe"): _rec("dedupe"),
        ("POST", "/api/style-memory/batch-delete"): _rec("batch-delete"),
        ("POST", "/api/style-memory/film-metrics"): _rec("film-metrics"),
        ("POST", "/api/style-memory/preview-match"): _rec("preview"),
        ("POST", "/api/style-memory/mine"): _rec("mine"),
    }
    rt = _runtime(tmp_path, server)

    # dedupe empty --remove-ids -> exit 2
    assert kikusub.main(["style", "dedupe", "--runtime", str(rt)]) == 2
    capsys.readouterr()

    # dedupe standard text output
    assert kikusub.main(["style", "dedupe", "--remove-ids", "sty_1", "sty_2", "--runtime", str(rt)]) == 0
    assert "已删除 2 条重复样本" in capsys.readouterr().out

    # preview --indices (1-based -> 0-based) & mutex
    assert (
        kikusub.main(
            [
                "style",
                "preview",
                "--indices",
                "1,3-5",
                "--max-total",
                "4",
                "--max-chars",
                "800",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert captured["preview"]["indices"] == [0, 2, 3, 4]
    assert captured["preview"]["max_total"] == 4
    assert captured["preview"]["max_chars"] == 800
    assert (
        kikusub.main(["style", "preview", "--indices", "1", "--from", "1", "--runtime", str(rt)]) == 2
    )
    capsys.readouterr()

    # film-metrics maps --accepted -> ai_accepted_as_is
    assert (
        kikusub.main(
            ["style", "film-metrics", "--total-cues", "10", "--accepted", "7", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    capsys.readouterr()
    assert captured["film-metrics"]["ai_accepted_as_is"] == 7

    # sensitive mode checks
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["style", "dedupe", "--remove-ids", "sty_1", "--json", "--runtime", str(rt)]) == 0
    dd_raw = capsys.readouterr().out
    dd = json.loads(dd_raw)
    assert dd["deleted"] == 1
    assert dd["redacted"] is True
    assert "secret.mp4" not in dd_raw

    assert kikusub.main(["style", "batch-delete", "--ids", "sty_1", "sty_2", "--json", "--runtime", str(rt)]) == 0
    bd_raw = capsys.readouterr().out
    assert json.loads(bd_raw)["deleted"] == 2
    assert "secret.mp4" not in bd_raw

    assert kikusub.main(["style", "preview", "--json", "--runtime", str(rt)]) == 0
    pv_raw = capsys.readouterr().out
    pv = json.loads(pv_raw)
    assert pv["count"] == 3
    assert pv["term_prefs"] == 2
    assert "STYLE BLOCK SECRET" not in pv_raw

    assert kikusub.main(["style", "mine", "--json", "--runtime", str(rt)]) == 0
    mn_raw = capsys.readouterr().out
    mn = json.loads(mn_raw)
    assert mn["counts"] == {"term_prefs": 1, "duplicates": 2, "suggested_pins": 1}
    assert "秘1" not in mn_raw

    assert kikusub.main(["style", "film-metrics", "--total-cues", "10", "--accepted", "8", "--json", "--runtime", str(rt)]) == 0
    fm_raw = capsys.readouterr().out
    assert "secret.mp4" not in fm_raw


def test_style_profiles_banned_file_delta_max_pinned_and_sensitive(server, tmp_path, capsys):
    mode_state = {"mode": "standard", "sensitive": False}
    store = {
        "active_profile": "pf_1",
        "profiles": [
            {"id": "default", "name": "通用默认", "banned_zh": ["旧默认"], "max_pinned": 5},
            {"id": "pf_1", "name": "专案组", "banned_zh": ["旧禁词", "保留词"], "max_pinned": 3},
        ],
        "examples": [],
        "term_prefs": [],
        "stats": {"examples": 0, "recent_pass_rates": [{"media_name": "leak.mp4", "pass_rate": 0.5, "recorded_at": 1.0}]},
        "history": {"can_undo": False},
    }
    captured = {}

    def _post_prof(h, b):
        captured["profile_body"] = b
        return (
            200,
            {
                "ok": True,
                "profile": {**store["profiles"][1], **b},
                "profiles": store["profiles"],
                "active_profile": "pf_1",
                "stats": store["stats"],
                "history": {"can_undo": True},
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/style-memory"): lambda h, b: (200, dict(store)),
        ("POST", "/api/style-memory/profiles"): _post_prof,
    }
    rt = _runtime(tmp_path, server)

    # create with same folded name and delta file preserves existing banned_zh & passes id
    delta_file = tmp_path / "banned_delta.json"
    delta_file.write_text(json.dumps({"remove": ["旧禁词"], "add": ["新禁词"]}, ensure_ascii=False), encoding="utf-8")
    assert (
        kikusub.main(
            [
                "style",
                "profiles",
                "create",
                "--name",
                "专案组",
                "--max-pinned",
                "0",
                "--banned-zh-file",
                str(delta_file),
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert captured["profile_body"]["id"] == "pf_1"
    assert captured["profile_body"]["max_pinned"] == 0
    assert captured["profile_body"]["banned_zh"] == ["保留词", "新禁词"]

    # sensitive mode: blocks --add-banned-zh, allows --banned-zh-file without leaking words
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert (
        kikusub.main(
            ["style", "profiles", "update", "--id", "pf_1", "--add-banned-zh", "明文禁词", "--runtime", str(rt)]
        )
        == 2
    )
    capsys.readouterr()

    assert (
        kikusub.main(
            ["style", "profiles", "update", "--id", "pf_1", "--banned-zh-file", str(delta_file), "--json", "--runtime", str(rt)]
        )
        == 0
    )
    out_raw = capsys.readouterr().out
    out = json.loads(out_raw)
    assert out["profile"]["banned_zh_count"] == 2
    for sentinel in ("保留词", "新禁词", "旧禁词", "leak.mp4"):
        assert sentinel not in out_raw


def test_style_audit_status_resolved_batch_update_lint_distill_and_batch_move_sen(server, tmp_path, capsys):
    mode_state = {"mode": "standard", "sensitive": False}
    store = {
        "active_profile": "pf_1",
        "profiles": [
            {"id": "default", "name": "通用默认", "max_pinned": 5},
            {"id": "pf_1", "name": "专案组", "max_pinned": 2, "inherit_default": True},
        ],
        "examples": [{"id": "sty_1", "profile": "pf_1", "jp": "秘密原", "good_zh": "秘密译"}],
        "term_prefs": [],
        "stats": {"examples": 1, "recent_pass_rates": [{"media_name": "secret.mp4", "pass_rate": 0.9, "recorded_at": 1.0}]},
        "history": {"can_undo": False},
    }
    audit_report = {
        "ok": True,
        "profile": "pf_1",
        "summary": {"total_examples": 1, "scoped_examples": 1, "orphan_examples": 0, "duplicate_cluster_count": 0, "banned_pref_conflict_count": 0, "over_pinned_profile_count": 0},
        "integrity": {"healthy": True, "reasons": []},
        "orphan_examples": {"missing_terms_ids": [], "missing_reason_ids": [], "orphan_ids": []},
        "low_info_examples": {"missing_bad_zh_ids": [], "same_bad_good_ids": []},
        "pinned_quota": {"profiles": [], "over_pinned_profiles": []},
        "duplicate_clusters": [],
        "banned_pref_conflicts": [],
        "dangling_profile_term_prefs": [],
        "duplicate_term_pref_groups": [],
        "cross_profile_term_overrides": [],
        "effective_view": {
            "profile": "pf_1",
            "inherit_default": True,
            "effective_forbid_mid_ellipsis": False,
            "effective_term_prefs": [{"id": "tp_1", "jp": "秘密词", "prefer": "秘密偏好"}],
            "effective_banned_zh": ["秘密禁词"],
            "counts": {"own_term_prefs": 1, "inherited_term_prefs": 0, "overridden_default_term_prefs": 0, "own_banned_zh": 1, "inherited_banned_zh": 0, "effective_banned_zh": 1, "banned_zh_overflow": 0},
        },
        "sensitive": False,
        "redacted": False,
    }
    captured = {}

    def _audit(h, b):
        return (200, dict(audit_report))

    def _batch_patch(h, b):
        captured["batch_patch"] = b
        return (
            200,
            {
                "ok": True,
                "dry_run": bool(b.get("dry_run")),
                "updated": 1,
                "unchanged": 0,
                "ids": ["sty_1"],
                "results": [{"id": "sty_1", "changed_fields": ["reason"], "updated": True}],
                "stats": store["stats"],
                "history": {"can_undo": not bool(b.get("dry_run"))},
            },
        )

    def _lint(h, b):
        captured["lint"] = b
        return (
            200,
            {
                "profile": b.get("profile", "default"),
                "warning_count": 1,
                "warnings": [{"i": 1, "kind": "banned_word", "detail": "命中秘密", "matched": "秘密"}],
                "counts": {"banned_word": 1},
                **({"lang": "zh-Hans", "cue_count": 2} if b.get("source") == "track" else {}),
            },
        )

    def _distill(h, b):
        captured["distill"] = b
        return (200, {"prompt": "SECRET DISTILL PROMPT", "count": 1})

    def _batch_move(h, b):
        return (
            200,
            {
                "ok": True,
                "mode": "copy",
                "moved": 0,
                "copied": 1,
                "skipped": 0,
                "moved_examples": 0,
                "moved_term_prefs": 0,
                "copied_examples": 1,
                "copied_term_prefs": 0,
                "skipped_examples": 0,
                "skipped_term_prefs": 0,
                "profile": "pf_1",
                "stats": store["stats"],
                "history": {"can_undo": True},
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/style-memory"): lambda h, b: (200, dict(store)),
        ("GET", "/api/style-memory/audit"): _audit,
        ("POST", "/api/style-memory/examples/batch-patch"): _batch_patch,
        ("POST", "/api/style-memory/lint"): _lint,
        ("POST", "/api/style-memory/distill-prompt"): _distill,
        ("POST", "/api/style-memory/batch-move"): _batch_move,
    }
    rt = _runtime(tmp_path, server)

    # lint --file maps jp/zh and allows empty after
    lint_file = tmp_path / "lint_items.json"
    lint_file.write_text(json.dumps([{"jp": "原文", "zh": ""}], ensure_ascii=False), encoding="utf-8")
    assert kikusub.main(["style", "lint", "--file", str(lint_file), "--profile", "专案组", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert captured["lint"]["items"] == [{"i": 1, "before": "原文", "after": ""}]
    assert captured["lint"]["profile"] == "pf_1"

    # lint track mode
    assert kikusub.main(["style", "lint", "--from", "1", "--to", "2", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert captured["lint"]["source"] == "track"
    assert captured["lint"]["from_index"] == 1
    assert captured["lint"]["to_index"] == 2

    # batch update dry-run & real
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps([{"id": "sty_1", "reason": "ok"}], ensure_ascii=False), encoding="utf-8")
    assert kikusub.main(["style", "update", "--file", str(patch_file), "--dry-run", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert captured["batch_patch"]["dry_run"] is True
    # single-item rejects --dry-run
    assert kikusub.main(["style", "update", "sty_1", "--file", str(patch_file), "--dry-run", "--runtime", str(rt)]) == 2
    capsys.readouterr()

    # distill flags
    distill_out = tmp_path / "distill.txt"
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert (
        kikusub.main(
            [
                "style",
                "distill",
                "--include-default",
                "--no-base-prompt",
                "--out",
                str(distill_out),
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert captured["distill"]["include_default"] is True
    assert captured["distill"]["include_base_prompt"] is False
    assert (distill_out.stat().st_mode & 0o777) == 0o600

    # audit --out 0600 + sensitive defensive redaction
    audit_out = tmp_path / "audit.json"
    assert kikusub.main(["style", "audit", "--profile", "专案组", "--out", str(audit_out), "--json", "--runtime", str(rt)]) == 0
    aud_raw = capsys.readouterr().out
    assert (audit_out.stat().st_mode & 0o777) == 0o600
    for sentinel in ("秘密词", "秘密偏好", "秘密禁词"):
        assert sentinel not in aud_raw
        assert sentinel not in audit_out.read_text(encoding="utf-8")

    # status --resolved sensitive
    assert kikusub.main(["style", "status", "--resolved", "--no-examples", "--json", "--runtime", str(rt)]) == 0
    st_raw = capsys.readouterr().out
    st = json.loads(st_raw)
    assert "effective_term_prefs" not in st["resolved_view"]
    assert "effective_banned_zh" not in st["resolved_view"]
    assert "secret.mp4" not in st_raw

    # batch-move sensitive keeps operation + mode="sensitive"
    assert kikusub.main(["style", "batch-move", "--ids", "sty_1", "--to", "pf_1", "--copy", "--json", "--runtime", str(rt)]) == 0
    bm_raw = capsys.readouterr().out
    bm = json.loads(bm_raw)
    assert bm["operation"] == "copy"
    assert bm["mode"] == "sensitive"
    assert bm["copied"] == 1
    assert "secret.mp4" not in bm_raw
