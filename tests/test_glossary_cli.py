"""glossary CLI 显式参数、假名译名保留与 entities set --file 兼容性单测。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.kikusub import cmd_ai, cmd_parser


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
