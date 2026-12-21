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
