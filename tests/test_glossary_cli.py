"""glossary CLI 显式参数、假名译名保留与 entities set --file 兼容性单测。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.kikusub import cmd_ai


class _MemoryGlossaryClient:
    def __init__(self, *, sensitive: bool = False, scope: str = "series"):
        self.sensitive = sensitive
        self.scope = scope
        self.entities: list[dict] = []
        self.last_post_body: dict | None = None

    def is_sensitive(self) -> bool:
        return self.sensitive

    def get(self, path: str):
        assert path == "/api/glossary"
        missing = [e["canonical"] for e in self.entities if not str(e.get("target") or "").strip()]
        out: dict = {
            "entities": [dict(e) for e in self.entities],
            "entries": [{"src": e["canonical"], "dst": e.get("target", ""), "note": e.get("note", "")} for e in self.entities],
            "count": len(self.entities),
            "missing_target_count": len(missing),
            "scope": self.scope,
            "media_path": "/tmp/a.wav",
        }
        if not self.sensitive:
            out["missing_target_canonicals"] = missing
        return out

    def post(self, path: str, body: dict):
        if path == "/api/glossary/upsert":
            from core.glossary import GlossaryEntity, upsert_entity

            self.last_post_body = body
            if "scope" in body and body["scope"]:
                self.scope = body["scope"]
            ents = [GlossaryEntity.from_mapping(e) for e in self.entities]
            updated, meta = upsert_entity(
                ents,
                canonical=body.get("canonical", ""),
                target=body.get("target", ""),
                aliases=body.get("aliases") or [],
                note=body.get("note", ""),
                alias_only=bool(body.get("alias_only", False)),
                match_dst_as_canonical=bool(body.get("match_dst_as_canonical", False)),
            )
            self.entities = [e.to_dict() for e in updated]
            snap = self.get("/api/glossary")
            snap.update(
                {
                    "status": meta["status"],
                    "warning": meta["warning"],
                    "entity": meta["entity"],
                    "conflict_count": sum(1 for e in updated if e.conflict_candidates),
                }
            )
            return snap
        assert path == "/api/glossary"
        self.last_post_body = body
        if "scope" in body:
            self.scope = body["scope"]
        if "entities" in body:
            self.entities = [dict(e) for e in body["entities"]]
        elif "entries" in body:
            self.entities = [
                {"canonical": e["src"], "target": e["dst"], "aliases": [], "note": e.get("note", "")}
                for e in body["entries"]
            ]
        return self.get("/api/glossary")


def test_parser_accepts_canonical_without_positional_args():
    from tools.kikusub import kikusub as cli_main

    parser = cli_main.build_parser()
    args = parser.parse_args(["glossary", "add", "--canonical", "栞那", "--target", "栞那", "--json"])
    assert args.canonical == "栞那"
    assert args.target == "栞那"
    assert args.src == ""
    assert args.dst == ""


def test_glossary_add_kana_dst_does_not_clear_target_and_alias_only():
    client = _MemoryGlossaryClient()
    # 1. --canonical / --target
    res1 = cmd_ai.cmd_glossary(
        client,
        argparse.Namespace(
            glossary_action="add", src="", dst="", canonical="カンナ", target="环奈",
            alias=["甘夏"], alias_only=False, note="女主", json=True,
        ),
    )
    assert res1["entity"]["canonical"] == "カンナ"
    assert res1["entity"]["target"] == "环奈"
    assert res1["entity"]["aliases"] == ["甘夏"]

    # 2. 位置参数含假名 dst 不再静默清空 target
    res2 = cmd_ai.cmd_glossary(
        client,
        argparse.Namespace(
            glossary_action="add", src="メイド", dst="メイド娘", canonical="", target="",
            alias=[], alias_only=False, note="", json=True,
        ),
    )
    assert res2["entity"]["canonical"] == "メイド"
    assert res2["entity"]["target"] == "メイド娘"

    # 3. --alias-only 将 src 合并进 dst 别名且保留原有 target
    res3 = cmd_ai.cmd_glossary(
        client,
        argparse.Namespace(
            glossary_action="add", src="栞菜", dst="カンナ", canonical="", target="",
            alias=[], alias_only=True, note="", json=True,
        ),
    )
    assert res3["entity"]["target"] == "环奈"
    assert "栞菜" in res3["entity"]["aliases"]

    # 4. glossary add X X 保留已有 target
    res4 = cmd_ai.cmd_glossary(
        client,
        argparse.Namespace(
            glossary_action="add", src="カンナ", dst="カンナ", canonical="", target="",
            alias=[], alias_only=False, note="", json=True,
        ),
    )
    assert res4["entity"]["target"] == "环奈"


def test_glossary_set_file_supports_entities_and_preserves_scope(tmp_path: Path):
    client = _MemoryGlossaryClient(scope="media")
    f_ent = tmp_path / "entities.json"
    f_ent.write_text(
        json.dumps(
            {"entities": [{"canonical": "栞那", "target": "", "aliases": ["しおりな"]}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    res = cmd_ai.cmd_glossary(
        client,
        argparse.Namespace(glossary_action="set", file=str(f_ent), json=True),
    )
    assert client.last_post_body is not None
    assert client.last_post_body.get("scope") == "media"
    assert "entities" in client.last_post_body
    assert res["missing_target_count"] == 1
    assert res["missing_target_canonicals"] == ["栞那"]


def test_glossary_discover_reads_anchors_key_in_standard_and_sensitive_modes(capsys):
    class _DiscoverClient:
        def __init__(self, *, sensitive: bool):
            self.sensitive = sensitive

        def is_sensitive(self) -> bool:
            return self.sensitive

        def post(self, path: str, body: dict):
            assert path == "/api/glossary/discover"
            return {
                "anchors": [
                    {"text": "カンナ", "count": 5, "kind": "katakana"},
                    {"text": "シオリ", "count": 3, "kind": "low_priority"},
                ],
                "total_cues": 120,
            }

    # 常规文本输出
    res_std = cmd_ai.cmd_glossary(
        _DiscoverClient(sensitive=False),
        argparse.Namespace(glossary_action="discover", limit=40, repeat=2, json=False),
    )
    out_std = capsys.readouterr().out
    assert "冷启动发现候选：2 项" in out_std
    assert len(res_std["anchors"]) == 2

    # 敏感模式 --json
    res_sens = cmd_ai.cmd_glossary(
        _DiscoverClient(sensitive=True),
        argparse.Namespace(glossary_action="discover", limit=40, repeat=2, json=True),
    )
    raw_sens = capsys.readouterr().out
    assert "カンナ" not in raw_sens
    assert "シオリ" not in raw_sens
    assert res_sens["count"] == 2
    assert res_sens["redacted"] is True


def test_propose_translate_emits_nonblocking_empty_glossary_advisory(tmp_path: Path, capsys):
    import pytest

    class _ProposeClient:
        def __init__(self, *, sensitive: bool, glossary_count: int, garble_errors: list[dict] | None = None):
            self.sensitive = sensitive
            self.glossary_count = glossary_count
            self.garble_errors = garble_errors or []
            self.port = 18080
            self.session_id = "sess-1"
            self.discover_calls = 0

        def is_sensitive(self) -> bool:
            return self.sensitive

        def get(self, path: str):
            if path == "/api/glossary":
                entities = [{"canonical": "栞那", "target": "栞那"}] if self.glossary_count > 0 else []
                return {"count": self.glossary_count, "entities": entities, "entries": entities, "missing_target_count": 0}
            if path.startswith("/api/qa/garble"):
                return {"errors": self.garble_errors, "warnings": []}
            if path == "/api/prompts/render-state":
                return {}
            raise AssertionError(f"Unexpected GET {path}")

        def post(self, path: str, body: dict):
            if path == "/api/ai/proposal":
                return {"path": "/tmp/p.json", "count": 1, "range": "1-1", "warnings": []}
            if path == "/api/style-memory/lint":
                return {"warnings": [], "warning_count": 0}
            if path == "/api/glossary/discover":
                self.discover_calls += 1
                return {"anchors": [{"text": "カンナ", "count": 4}, {"text": "シオリ", "count": 2}]}
            raise AssertionError(f"Unexpected POST {path}")

    f_prop = tmp_path / "translate.json"
    f_prop.write_text(json.dumps({"items": [{"i": 1, "before": "カンナ", "after": "环奈"}]}), encoding="utf-8")

    # 1) 词表为空 + 常规模式：不阻断，且附带 sample_canonicals
    c_std = _ProposeClient(sensitive=False, glossary_count=0)
    res_std = cmd_ai.cmd_propose(
        c_std,
        argparse.Namespace(kind="translate", lang="zh-Hans", file=str(f_prop), apply=False, json=True),
    )
    capsys.readouterr()
    assert c_std.discover_calls == 1
    assert res_std["glossary_empty_advisory"]["candidate_count"] == 2
    assert res_std["glossary_empty_advisory"]["sample_canonicals"] == ["カンナ", "シオリ"]

    # 2) 词表为空 + 敏感模式：脱敏不带 sample_canonicals
    c_sens = _ProposeClient(sensitive=True, glossary_count=0)
    res_sens = cmd_ai.cmd_propose(
        c_sens,
        argparse.Namespace(kind="translate", lang="zh-Hans", file=str(f_prop), apply=False, json=True),
    )
    raw_sens = capsys.readouterr().out
    assert "カンナ" not in raw_sens
    assert c_sens.discover_calls == 1
    assert res_sens["glossary_empty_advisory"]["candidate_count"] == 2
    assert "sample_canonicals" not in res_sens["glossary_empty_advisory"]

    # 3) 词表非空：不额外调 discover
    c_nonempty = _ProposeClient(sensitive=False, glossary_count=1)
    res_nonempty = cmd_ai.cmd_propose(
        c_nonempty,
        argparse.Namespace(kind="translate", lang="zh-Hans", file=str(f_prop), apply=False, json=True),
    )
    capsys.readouterr()
    assert c_nonempty.discover_calls == 0
    assert "glossary_empty_advisory" not in res_nonempty

    # 4) 被 Hard Gate 2 阻断时不额外调 discover
    c_blocked = _ProposeClient(sensitive=False, glossary_count=0, garble_errors=[{"cue_index": 1}])
    with pytest.raises(cmd_ai.CliError):
        cmd_ai.cmd_propose(
            c_blocked,
            argparse.Namespace(kind="translate", lang="zh-Hans", file=str(f_prop), apply=False, json=True),
        )
    assert c_blocked.discover_calls == 0


def test_glossary_apply_aggregates_counts_redacts_and_skips_checkpoint(capsys):
    class _ApplyClient:
        def __init__(self, *, sensitive: bool, response: dict):
            self.sensitive = sensitive
            self.response = response
            self.posts: list[tuple[str, dict]] = []

        def is_sensitive(self) -> bool:
            return self.sensitive

        def post(self, path: str, body: dict):
            self.posts.append((path, body))
            return dict(self.response)

    c_std = _ApplyClient(
        sensitive=False,
        response={"ok": True, "replaced_source": 3, "replaced_target": 2, "cues": [{"text": "秘密"}]},
    )
    res_std = cmd_ai.cmd_glossary(
        c_std,
        argparse.Namespace(glossary_action="apply", entity_ids=[], indices=[], no_targets=False, label="", json=False),
    )
    out_std = capsys.readouterr().out
    assert [p[0] for p in c_std.posts] == ["/api/glossary/apply"]
    assert res_std["changed"] == 5
    assert "变更 5 处" in out_std

    c_zero = _ApplyClient(
        sensitive=False,
        response={"ok": True, "replaced_source": 0, "replaced_target": 0},
    )
    cmd_ai.cmd_glossary(
        c_zero,
        argparse.Namespace(glossary_action="apply", entity_ids=[], indices=[], no_targets=False, label="", json=False),
    )
    assert "专名词表无命中可替换的别名（未修改）" in capsys.readouterr().out

    c_err = _ApplyClient(
        sensitive=True,
        response={"ok": False, "detail": "当前没有字幕", "replaced_source": 0, "replaced_target": 0},
    )
    res_err = cmd_ai.cmd_glossary(
        c_err,
        argparse.Namespace(glossary_action="apply", entity_ids=[], indices=[], no_targets=False, label="", json=True),
    )
    raw_err = capsys.readouterr().out
    assert res_err["ok"] is False
    assert res_err["detail"] == "当前没有字幕"
    assert res_err["redacted"] is True
    assert "当前没有字幕" in raw_err

    c_sens = _ApplyClient(
        sensitive=True,
        response={"ok": True, "replaced_source": 2, "replaced_target": 1, "cues": [{"text": "机密正文"}]},
    )
    res_sens = cmd_ai.cmd_glossary(
        c_sens,
        argparse.Namespace(glossary_action="apply", entity_ids=[], indices=[], no_targets=False, label="", json=True),
    )
    raw_sens = capsys.readouterr().out
    assert "机密正文" not in raw_sens
    assert res_sens == {
        "ok": True,
        "changed": 3,
        "replaced_source": 2,
        "replaced_target": 1,
        "mode": "sensitive",
        "redacted": True,
    }
