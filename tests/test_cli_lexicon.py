"""`kikusub lexicon` 深度整理 / 词族 / 标签 / 原声切条 CLI 单测。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.kikusub import cli_common, kikusub  # noqa: E402


class _FakeClient:
    def __init__(self, *, sensitive: bool = False, routes=None) -> None:
        self._sensitive = sensitive
        self.calls: list[tuple[str, str, dict | None]] = []
        self._routes = routes or {}

    def is_sensitive(self) -> bool:
        return self._sensitive

    def get(self, path: str, timeout: int = 30) -> dict:
        self.calls.append(("GET", path, None))
        handler = self._routes.get(("GET", path))
        if callable(handler):
            return handler(None)
        if handler is not None:
            return handler
        if path == "/api/lexicon":
            return {
                "cards": [
                    {
                        "id": "c1",
                        "term": "我慢汁",
                        "reading": "がまんじる",
                        "tags": ["old"],
                        "examples": [{"jp": "我慢汁出た", "zh": "流出来了", "source": "EP1"}],
                    },
                    {
                        "id": "c2",
                        "term": "ぎんぎん",
                        "reading": "ぎんぎん",
                        "tags": ["old"],
                        "examples": [{"jp": "ぎんぎんだ", "zh": "硬邦邦", "source": "EP1"}],
                    },
                ]
            }
        if path == "/api/cues":
            return {
                "cues": [
                    {"start": 10.0, "end": 12.5, "text": "我慢汁出た"},
                    {"start": 20.0, "end": 23.0, "text": "ぎんぎんだ"},
                ]
            }
        return {"ok": True}

    def post(self, path: str, body: dict | None = None, timeout: int = 30) -> dict:
        self.calls.append(("POST", path, body))
        handler = self._routes.get(("POST", path))
        if callable(handler):
            return handler(body)
        if handler is not None:
            return handler
        if path == "/api/lexicon/capture-clip":
            return {"ok": True, "audio_clip": f"clip_{body['card_id']}.ogg"}
        if path == "/api/lexicon/cards":
            return {"ok": True, "written": len((body or {}).get("cards") or []), "count": 2}
        if path == "/api/lexicon/batch-delete":
            return {"ok": True, "deleted": len((body or {}).get("ids") or [])}
        if path == "/api/lexicon/backfill-romaji":
            return {"ok": True, "updated": 3, "missing": 1}
        if path == "/api/lexicon/near-forms":
            return {"items": [{"a": "c1", "b": "c2"}], "count": 1}
        return {"ok": True}

    def delete(self, path: str, timeout: int = 30) -> dict:
        self.calls.append(("DELETE", path, None))
        return {"ok": True}


def _run(argv: list[str], client: _FakeClient) -> dict:
    parser = kikusub.build_parser()
    args = parser.parse_args(argv)
    return args.func(client, args)


def test_lexicon_update_dry_run_and_apply(tmp_path: Path):
    upd_file = tmp_path / "updates.json"
    upd_file.write_text(
        json.dumps([{"id": "c1", "meaning": "前列腺液"}], ensure_ascii=False),
        encoding="utf-8",
    )
    client = _FakeClient()
    dry = _run(["lexicon", "update", "--file", str(upd_file), "--dry-run", "--json"], client)
    assert dry["dry_run"] is True
    assert dry["diffs"] == [{"id": "c1", "changed_fields": ["meaning"]}]
    assert all(method != "POST" for method, _p, _b in client.calls)

    applied = _run(["lexicon", "update", "--file", str(upd_file), "--json"], client)
    assert applied["written"] == 1
    post_calls = [body for method, path, body in client.calls if method == "POST" and path == "/api/lexicon/cards"]
    assert post_calls == [{"cards": [{"id": "c1", "term": "我慢汁", "meaning": "前列腺液"}]}]


def test_lexicon_update_rejects_term_conflict(tmp_path: Path):
    upd_file = tmp_path / "conflict.json"
    upd_file.write_text(
        json.dumps([{"id": "c1", "term": "ぎんぎん"}], ensure_ascii=False),
        encoding="utf-8",
    )
    client = _FakeClient()
    with pytest.raises(cli_common.CliError, match="冲突"):
        _run(["lexicon", "update", "--file", str(upd_file)], client)


def test_lexicon_add_dry_run(tmp_path: Path):
    cards_file = tmp_path / "cards.json"
    cards_file.write_text(
        json.dumps([{"term": "我慢汁"}, {"term": "新词"}, {"meaning": "无term"}], ensure_ascii=False),
        encoding="utf-8",
    )
    client = _FakeClient()
    out = _run(["lexicon", "add", "--file", str(cards_file), "--dry-run", "--json"], client)
    assert out["new_estimate"] == 1
    assert out["duplicate_estimate"] == 1
    assert out["missing_term"] == 1
    assert all(method != "POST" for method, _p, _b in client.calls)


def test_lexicon_batch_tag_payload_contract():
    client = _FakeClient()
    _run(["lexicon", "batch-tag", "--ids", "c1", "c2", "--tags", "t1,t2", "--mode", "add", "--json"], client)
    assert client.calls[-1] == (
        "POST",
        "/api/lexicon/batch-tag",
        {"ids": ["c1", "c2"], "add_tags": ["t1", "t2"], "remove_tags": []},
    )
    _run(["lexicon", "batch-tag", "--ids", "c1", "--tags", "t1", "--mode", "remove", "--json"], client)
    assert client.calls[-1] == (
        "POST",
        "/api/lexicon/batch-tag",
        {"ids": ["c1"], "add_tags": [], "remove_tags": ["t1"]},
    )
    with pytest.raises(cli_common.CliError, match="update --file"):
        _run(["lexicon", "batch-tag", "--ids", "c1", "--tags", "t1", "--mode", "set"], client)


def test_lexicon_batch_delete_tags_family_near_forms_romaji():
    client = _FakeClient()
    _run(["lexicon", "batch-delete", "--ids", "c1", "c2", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/batch-delete", {"ids": ["c1", "c2"]})

    _run(["lexicon", "tags", "rename", "--from", "old", "--to", "new", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/tags/rename", {"old_tag": "old", "new_tag": "new"})

    _run(["lexicon", "tags", "delete", "--tag", "old", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/tags/delete", {"tag": "old"})

    _run(["lexicon", "tags", "migrate-brackets", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/migrate-bracket-tags", {})

    _run(["lexicon", "family", "link", "--parent", "c1", "--child", "c2", "--json"], client)
    assert client.calls[-1] == (
        "POST",
        "/api/lexicon/family-link",
        {"action": "parent", "a_id": "c2", "b_id": "c1"},
    )

    _run(["lexicon", "family", "ignore", "--a", "c1", "--b", "c2", "--json"], client)
    assert client.calls[-1] == (
        "POST",
        "/api/lexicon/family-ignore",
        {"left_id": "c1", "right_id": "c2"},
    )

    _run(["lexicon", "family", "ignore-all", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/family-ignore-all", {})

    _run(["lexicon", "near-forms", "--limit", "15", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/near-forms", {"limit": 15})

    _run(["lexicon", "backfill-romaji", "--json"], client)
    assert client.calls[-1] == ("POST", "/api/lexicon/backfill-romaji", {})


def test_lexicon_capture_clip_cue_and_batch_lossless_bind(tmp_path: Path):
    client = _FakeClient(
        routes={
            ("GET", "/api/lexicon"): {
                "cards": [
                    {
                        "id": "c1",
                        "term": "我慢汁",
                        "examples": [
                            {"jp": "ex0", "zh": "z0", "source": "EP1"},
                            {"jp": "ex1", "zh": "z1", "source": "EP2"},
                        ],
                    }
                ]
            }
        }
    )
    out = _run(["lexicon", "capture-clip", "--card-id", "c1", "--cue", "1", "--example-index", "1", "--json"], client)
    assert out["succeeded"] == 1
    assert out["bound"] == 1
    clip_calls = [b for m, p, b in client.calls if m == "POST" and p == "/api/lexicon/capture-clip"]
    assert clip_calls == [{"card_id": "c1", "start": 10.0, "end": 12.5}]
    card_calls = [b for m, p, b in client.calls if m == "POST" and p == "/api/lexicon/cards"]
    assert len(card_calls) == 1
    written_examples = card_calls[0]["cards"][0]["examples"]
    assert len(written_examples) == 2
    assert written_examples[0]["jp"] == "ex0"
    assert written_examples[1]["audio_clip"] == "clip_c1.ogg"

    manifest = tmp_path / "clips.json"
    manifest.write_text(json.dumps([{"card_id": "c1", "start": 1.0, "end": 3.5}]), encoding="utf-8")
    client2 = _FakeClient()
    out2 = _run(["lexicon", "capture-clip", "--file", str(manifest), "--no-bind", "--json"], client2)
    assert out2["succeeded"] == 1
    assert out2["bound"] == 0
    assert all(p != "/api/lexicon/cards" for _m, p, _b in client2.calls)


def test_lexicon_sensitive_mode_blocks_plaintext_and_redacts():
    client = _FakeClient(sensitive=True)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "tags", "rename", "--from", "a", "--to", "b"], client)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "tags", "delete", "--tag", "a"], client)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "batch-tag", "--ids", "c1", "--tags", "secret"], client)

    nf = _run(["lexicon", "near-forms", "--json"], client)
    assert nf["redacted"] is True
    assert "items" not in nf


def test_lexicon_add_file_returns_added_ids_and_redacts_in_sensitive(tmp_path: Path):
    src = tmp_path / "cards.json"
    src.write_text(
        json.dumps([{"term": "手応え", "meaning": "手感"}, {"term": "我慢", "meaning": "忍耐"}], ensure_ascii=False),
        encoding="utf-8",
    )
    resp = {
        "imported": 2,
        "skipped": 0,
        "count": 5,
        "added": [{"id": "c_101", "term": "手応え"}, {"id": "c_102", "term": "我慢"}],
    }
    std_client = _FakeClient(routes={("POST", "/api/lexicon/import"): resp})
    std_out = _run(["lexicon", "add", "--file", str(src), "--json"], std_client)
    assert std_out["added"] == [{"id": "c_101", "term": "手応え"}, {"id": "c_102", "term": "我慢"}]
    assert "added_ids" not in std_out

    sens_client = _FakeClient(sensitive=True, routes={("POST", "/api/lexicon/import"): resp})
    sens_out = _run(["lexicon", "add", "--file", str(src), "--json"], sens_client)
    assert sens_out["redacted"] is True
    assert sens_out["added_ids"] == ["c_101", "c_102"]
    assert "added" not in sens_out
    assert "手応え" not in json.dumps(sens_out, ensure_ascii=False)
    assert "我慢" not in json.dumps(sens_out, ensure_ascii=False)


def test_lexicon_stats_audit_and_get_with_sensitive_redaction(tmp_path: Path):
    audit_resp = {
        "ok": True,
        "summary": {"total": 2, "missing_meaning": 0, "missing_romaji": 0, "bracket_tag_cards": 1},
        "integrity": {"healthy": True, "asymmetric_related": []},
        "issues": {"near_form_count": 1, "near_forms": [{"left_id": "c1", "right_id": "c2", "left_term": "秘密"}]},
        "tags": [{"tag": "日常", "count": 2}],
        "top_sources": [{"source": "SECRET-001", "count": 2}],
        "audio": {"clips": 1, "total_bytes": 100, "referenced": 1, "orphans": 0},
        "history": {"can_undo": False},
    }
    client = _FakeClient(
        routes={
            ("GET", "/api/lexicon/audit?near_form_limit=0&include_suggestions=false"): audit_resp,
            ("GET", "/api/lexicon/audit?near_form_limit=50&include_suggestions=true"): audit_resp,
            ("GET", "/api/lexicon/cards/c1"): {
                "ok": True,
                "card": {
                    "id": "c1",
                    "term": "我慢汁",
                    "romaji": "gamanjiru",
                    "meaning": "秘密释义",
                    "kind": "chunk",
                    "tags": ["日常"],
                    "examples": [{"jp": "例句"}],
                    "parent_id": "",
                    "relation_notes": {"c2": "秘密备注"},
                },
                "relations": {"parent": None, "children": [], "related": [{"id": "c2", "note": "秘密备注"}]},
            },
        }
    )
    stats = _run(["lexicon", "stats", "--json"], client)
    assert stats["summary"]["total"] == 2
    assert stats["integrity"] == {"healthy": True}

    out_audit = tmp_path / "audit.json"
    audit = _run(["lexicon", "audit", "--out", str(out_audit), "--json"], client)
    assert audit["out_file"] == str(out_audit.resolve())
    assert (out_audit.stat().st_mode & 0o777) == 0o600

    sens = _FakeClient(
        sensitive=True,
        routes={
            ("GET", "/api/lexicon/audit?near_form_limit=50&include_suggestions=true"): audit_resp,
            ("GET", "/api/lexicon/cards/c1"): {
                "ok": True,
                "card": {
                    "id": "c1",
                    "term": "我慢汁",
                    "meaning": "秘密释义",
                    "kind": "chunk",
                    "tags": ["日常"],
                    "examples": [{"jp": "例句"}],
                    "parent_id": "p0",
                    "relation_notes": {"c2": "秘密备注"},
                },
                "relations": {"parent": {"id": "p0"}, "children": [{"id": "k1"}], "related": [{"id": "c2", "note": "秘密备注"}]},
            },
        },
    )
    s_audit = _run(["lexicon", "audit", "--json"], sens)
    assert s_audit["redacted"] is True
    assert s_audit["tags"] == [] and s_audit["tag_count"] == 1
    assert s_audit["top_sources"] == []
    assert s_audit["issues"]["near_forms"] == []

    out_card = tmp_path / "card.json"
    s_get = _run(["lexicon", "get", "c1", "--out", str(out_card), "--json"], sens)
    dumped = json.dumps(s_get, ensure_ascii=False)
    assert "我慢汁" not in dumped and "秘密" not in dumped
    assert s_get["id"] == "c1"
    assert s_get["parent_id"] == "p0"
    assert s_get["children_ids"] == ["k1"]
    assert s_get["related_ids"] == ["c2"]
    assert s_get["relation_notes_count"] == 1
    assert (out_card.stat().st_mode & 0o777) == 0o600


def test_lexicon_search_romaji_audio_export_routing(tmp_path: Path):
    client = _FakeClient(
        routes={
            ("POST", "/api/lexicon/search"): {"items": [], "total": 0},
            ("POST", "/api/lexicon/romaji"): {"ok": True, "romaji": "gaman"},
            ("GET", "/api/lexicon/audio-stats"): {"clips": 2, "referenced": 1, "orphans": 1},
            ("POST", "/api/lexicon/audio-sweep"): {"marked": 1, "removed": 0, "kept": 1},
            ("POST", "/api/lexicon/export"): {"path": str(tmp_path / "a.md"), "format": "md", "count": 2, "bytes": 10},
        }
    )
    _run(["lexicon", "search", "我慢", "--tags", "t1,t2", "--sort", "romaji_asc", "--json"], client)
    assert client.calls[-1] == (
        "POST",
        "/api/lexicon/search",
        {"query": "我慢", "kind": "", "limit": 0, "tags": ["t1", "t2"], "sort": "romaji_asc"},
    )

    sens = _FakeClient(sensitive=True)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "search", "--tags", "secret"], sens)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "romaji", "我慢"], sens)

    assert _run(["lexicon", "romaji", "我慢", "--json"], client)["romaji"] == "gaman"
    assert _run(["lexicon", "audio", "stats", "--json"], client)["orphans"] == 1
    assert _run(["lexicon", "audio", "sweep", "--json"], client)["marked"] == 1

    # 默认 json/csv 保留走 GET /api/lexicon/export
    _run(["lexicon", "export", "--out", str(tmp_path / "a.json"), "--json"], client)
    assert client.calls[-1][0] == "GET"
    assert client.calls[-1][1].startswith("/api/lexicon/export?")

    # 扩展格式 / 子集 / theme / no-embed-audio 走 POST /api/lexicon/export
    _run(
        ["lexicon", "export", "--out", str(tmp_path / "a.md"), "--format", "md", "--ids", "c1", "c2", "--no-embed-audio", "--json"],
        client,
    )
    assert client.calls[-1][0] == "POST"
    assert client.calls[-1][1] == "/api/lexicon/export"
    assert client.calls[-1][2]["card_ids"] == ["c1", "c2"]
    assert client.calls[-1][2]["embed_audio"] is False


def test_lexicon_update_blocks_relation_fields(tmp_path: Path):
    for key in ("parent_id", "related_ids", "relation_notes"):
        f = tmp_path / f"bad_{key}.json"
        f.write_text(json.dumps([{"id": "c1", key: "x"}], ensure_ascii=False), encoding="utf-8")
        client = _FakeClient()
        with pytest.raises(cli_common.CliError, match="family link --file"):
            _run(["lexicon", "update", "--file", str(f)], client)


def test_lexicon_merge_dry_run_overflow_and_sensitive_redaction():
    cards = [{"id": "keep", "term": "K", "tags": ["a"], "examples": [], "related_ids": [f"r{i}" for i in range(10)]}]
    cards.append({"id": "drop", "term": "D", "tags": ["b"], "examples": [], "related_ids": ["r10", "r11", "r12"]})
    for i in range(13):
        cards.append({"id": f"r{i}", "term": f"R{i}", "related_ids": ["keep" if i < 10 else "drop"]})

    client = _FakeClient(
        routes={
            ("GET", "/api/lexicon"): {"cards": cards},
            ("POST", "/api/lexicon/merge"): {"ok": True, "card": {"id": "keep", "term": "机密词"}},
        }
    )
    dry = _run(["lexicon", "merge", "keep", "drop", "--dry-run", "--json"], client)
    assert dry["related_union_count"] == 13
    assert dry["related_overflow_count"] == 1
    assert dry["related_overflow_ids"] == ["r12"]

    sens = _FakeClient(
        sensitive=True,
        routes={("POST", "/api/lexicon/merge"): {"ok": True, "card": {"id": "keep", "term": "机密词"}}},
    )
    merged = _run(["lexicon", "merge", "keep", "drop", "--json"], sens)
    assert merged["redacted"] is True
    assert "results" not in merged
    assert "机密词" not in json.dumps(merged, ensure_ascii=False)


def test_lexicon_family_tree_suggest_and_link_matrix(tmp_path: Path):
    client = _FakeClient(
        routes={
            ("GET", "/api/lexicon/family-tree"): {"roots": [{"id": "p1"}], "ungrouped": ["u1", "u2"]},
            ("POST", "/api/lexicon/family-suggestions"): {"clusters": [{"parent_id": "p1"}], "pairs": [{}, {}], "count": 2},
            ("POST", "/api/lexicon/family-link"): {"ok": True, "cards": [{"id": "c1"}, {"id": "c2"}], "history": {}},
            ("POST", "/api/lexicon/family-link/batch"): {
                "ok": True,
                "dry_run": False,
                "applied": 2,
                "counts": {"related": 2},
                "results": [{"index": 1, "note": "秘密备注"}],
                "history": {},
            },
        }
    )
    sens = _FakeClient(sensitive=True, routes=client._routes)
    tree = _run(["lexicon", "family", "tree", "--json"], sens)
    assert tree["roots_count"] == 1 and tree["ungrouped_count"] == 2
    sug = _run(["lexicon", "family", "suggest", "--json"], sens)
    assert sug["count"] == 2 and sug["clusters_count"] == 1

    # 单条 link 不回整库 cards[]
    lk = _run(["lexicon", "family", "link", "--a", "c1", "--b", "c2", "--action", "related", "--note", "搭配", "--json"], client)
    assert "cards" not in lk and lk["count"] == 2
    assert client.calls[-1][2] == {"action": "related", "a_id": "c1", "b_id": "c2", "note": "搭配"}

    # --clear-note 显式传空串
    _run(["lexicon", "family", "link", "--a", "c1", "--b", "c2", "--action", "related", "--clear-note", "--json"], client)
    assert client.calls[-1][2]["note"] == ""

    # unparent 只需 --child
    _run(["lexicon", "family", "link", "--child", "c1", "--action", "unparent", "--json"], client)
    assert client.calls[-1][2] == {"action": "unparent", "a_id": "c1", "b_id": ""}

    # batch --parent --children
    _run(["lexicon", "family", "link", "--parent", "p1", "--children", "c1", "c2", "--action", "batch", "--json"], client)
    assert client.calls[-1][2] == {"action": "batch", "parent_id": "p1", "child_ids": ["c1", "c2"]}

    # 互斥与安全守卫
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "family", "link", "--parent", "p1", "--child", "c1", "--dry-run"], client)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "family", "link", "--a", "c1", "--b", "c2", "--note", "secret"], sens)

    ops_file = tmp_path / "rels.json"
    ops_file.write_text(json.dumps([{"action": "related", "a_id": "c1", "b_id": "c2", "note": "秘密备注"}]), encoding="utf-8")
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "family", "link", "--file", str(ops_file), "--parent", "p1"], client)

    batch_sens = _run(["lexicon", "family", "link", "--file", str(ops_file), "--json"], sens)
    assert batch_sens["redacted"] is True
    assert batch_sens["applied"] == 2
    assert "results" not in batch_sens
    assert "秘密备注" not in json.dumps(batch_sens, ensure_ascii=False)


def test_lexicon_review_queue_and_grade_int_mapping():
    client = _FakeClient(
        routes={
            ("POST", "/api/lexicon/review/queue"): {"items": []},
            ("POST", "/api/lexicon/review/grade"): {"ok": True, "card": {"id": "c1", "term": "秘密词"}, "history": {}},
        }
    )
    _run(
        ["lexicon", "review-queue", "--scope", "tag", "--tag", "日常", "--source", "EP1", "--family-id", "p1", "--limit", "10", "--json"],
        client,
    )
    assert client.calls[-1][2] == {"scope": "tag", "limit": 10, "tag": "日常", "source": "EP1", "family_id": "p1"}

    for raw, expected in [("again", 1), ("hard", 2), ("good", 3), ("easy", 4), ("3", 3)]:
        _run(["lexicon", "review-grade", "c1", raw, "--json"], client)
        assert client.calls[-1][2] == {"card_id": "c1", "grade": expected}

    sens = _FakeClient(sensitive=True, routes=client._routes)
    with pytest.raises(cli_common.CliError):
        _run(["lexicon", "review-queue", "--tag", "secret"], sens)
    graded = _run(["lexicon", "review-grade", "c1", "good", "--json"], sens)
    assert graded["redacted"] is True and graded["grade"] == 3
    assert "card" not in graded
    assert "秘密词" not in json.dumps(graded, ensure_ascii=False)
