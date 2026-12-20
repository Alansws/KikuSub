"""Phase 4 Step 4.2：POST /api/cues/clean-punct 与 CLI `kikusub clean-punct` 回归测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "clean-punct-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


@pytest.fixture(autouse=True)
def _isolate_style_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "style.json"))


def _seed_app(tmp_path: Path) -> TestClient:
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 2.0, "text": "第一章、残しておく…"},
                {"start": 2.1, "end": 4.0, "text": "燃えちゃうぅぅ…!"},
                {"start": 10.0, "end": 12.0, "text": "吐いて、もう一回…"},
                {"start": 12.1, "end": 14.0, "text": "そうか——"},
                {"start": 14.1, "end": 16.0, "text": "本当に……？"},
            ]
        },
    )
    r_tr = client.post(
        "/api/translations",
        headers=AUTH,
        json={
            "lang": "zh-Hans",
            "texts": [
                "第一章，原样保留。",
                "要烧起来了…!",
                "呼…刚刚好舒服。",
                "来，乖乖把手指含进嘴里。",
                "真的吗……？",
            ],
        },
    )
    assert r_tr.status_code == 201, r_tr.text
    r_ch = client.post(
        "/api/chapters",
        headers=AUTH,
        json={
            "marks": [
                {"id": "ch1", "start": 0.0, "end": 5.0, "title": "章节一"},
                {"id": "ch2", "start": 9.0, "end": 20.0, "title": "章节二"},
            ]
        },
    )
    assert r_ch.status_code == 200, r_ch.text
    return client


def test_clean_punct_auto_follows_forbid_mid_ellipsis_and_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json

    style_path = tmp_path / "style_forbid.json"
    style_path.write_text(
        json.dumps(
            {
                "version": 1,
                "active_profile": "default",
                "profiles": [{"id": "default", "name": "默认", "forbid_mid_ellipsis": True}],
                "term_prefs": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(style_path))
    client = _seed_app(tmp_path)

    r_auto = client.post("/api/cues/clean-punct", headers=AUTH, json={"tracks": "target"})
    assert r_auto.status_code == 200, r_auto.text
    assert r_auto.json()["options"]["target_ellipsis"] == "pause"
    assert _tr_texts(client)[2] == "呼 刚刚好舒服"

    # 显式传 trailing 覆盖 auto
    client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["第一章", "要烧起来了", "呼…刚刚好舒服。", "来", "真的吗"]},
    )
    r_ov = client.post(
        "/api/cues/clean-punct", headers=AUTH, json={"tracks": "target", "target_ellipsis": "trailing"}
    )
    assert r_ov.status_code == 200, r_ov.text
    assert r_ov.json()["options"]["target_ellipsis"] == "trailing"
    assert _tr_texts(client)[2] == "呼……刚刚好舒服"

    # 非法 target_ellipsis 返回 422
    r_bad = client.post(
        "/api/cues/clean-punct", headers=AUTH, json={"tracks": "target", "target_ellipsis": "bogus"}
    )
    assert r_bad.status_code == 422


def _tr_texts(client: TestClient, lang: str = "zh-Hans") -> list[str]:
    items = client.get("/api/translations", headers=AUTH).json()["items"]
    for item in items:
        if item["lang"] == lang:
            return item["texts"]
    raise AssertionError(f"missing translation track {lang}")


def test_clean_punct_both_tracks_zero_stale_and_single_undo(tmp_path: Path):
    client = _seed_app(tmp_path)
    hist_before = client.get("/api/cues/history", headers=AUTH).json()["cursor"]

    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "lang": "zh-Hans", "target_pause": "half"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["applied"] is True
    assert data["tracks"] == "both"
    assert data["changed_source"] == 5
    assert data["changed_target"] == 5
    assert data["stale_count"] == 0
    assert data["rebased_count"] == 5
    assert data["sensitive"] is False
    assert data["redacted"] is False
    assert len(data["samples"]) > 0

    cues_snap = client.get("/api/cues", headers=AUTH).json()
    assert [c["text"] for c in cues_snap["cues"]] == [
        "第一章残しておく",
        "燃えちゃうぅぅ!",
        "吐いてもう一回",
        "そうか",
        "本当に？",
    ]
    # 关键验收：双轨清理后译文轨 stale 必须为 0
    assert cues_snap["translations"]["zh-Hans"]["stale"] == []

    assert _tr_texts(client, "zh-Hans") == [
        "第一章 原样保留",
        "要烧起来了！",
        "呼……刚刚好舒服",
        "来 乖乖把手指含进嘴里",
        "真的吗？",
    ]

    # 关键验收：双轨清理只压 1 步统一历史栈，单次 undo 同时退回双轨
    hist_after = client.get("/api/cues/history", headers=AUTH).json()
    assert hist_after["cursor"] == hist_before + 1
    assert "清理标点" in hist_after["undo_label"]

    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200
    assert [c["text"] for c in undo_res.json()["cues"]] == [
        "第一章、残しておく…",
        "燃えちゃうぅぅ…!",
        "吐いて、もう一回…",
        "そうか——",
        "本当に……？",
    ]
    tr_reverted = _tr_texts(client, "zh-Hans")
    assert tr_reverted[1] == "要烧起来了…!"
    assert tr_reverted[3] == "来，乖乖把手指含进嘴里。"


def test_clean_punct_chapter_scope_and_pause_styles(tmp_path: Path):
    client = _seed_app(tmp_path)

    # 仅清理「章节二」（第 3–5 条），使用 wide 双全角空格
    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"chapter": "章节二", "tracks": "both", "target_pause": "wide"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["range"] == {"from": 3, "to": 5}
    assert data["total_in_scope"] == 3
    assert data["changed_source"] == 3
    assert data["changed_target"] == 3
    assert data["stale_count"] == 0

    cues_after = [c["text"] for c in client.get("/api/cues", headers=AUTH).json()["cues"]]
    # 章节一（#1-#2）完全不受影响
    assert cues_after[0] == "第一章、残しておく…"
    assert cues_after[1] == "燃えちゃうぅぅ…!"
    # 章节二（#3-#5）已清理
    assert cues_after[2:] == ["吐いてもう一回", "そうか", "本当に？"]

    tr_after = _tr_texts(client, "zh-Hans")
    assert tr_after[0] == "第一章，原样保留。"
    assert tr_after[1] == "要烧起来了…!"
    assert tr_after[2] == "呼……刚刚好舒服"
    assert tr_after[3] == "来\u3000\u3000乖乖把手指含进嘴里"
    assert tr_after[4] == "真的吗？"


def test_clean_punct_preserves_preexisting_real_stale(tmp_path: Path):
    client = _seed_app(tmp_path)
    # 先把第 1 条原文真正改字，使其成为真实 stale
    client.patch("/api/cues/0", headers=AUTH, json={"text": "第一章、別の内容…"})
    assert client.get("/api/cues", headers=AUTH).json()["translations"]["zh-Hans"]["stale"] == [0]

    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "lang": "zh-Hans"},
    )
    assert res.status_code == 200
    # 第 1 条原本真正改字导致的 stale 不应被标点清理抹掉；第 2–5 条仍保持同步
    assert client.get("/api/cues", headers=AUTH).json()["translations"]["zh-Hans"]["stale"] == [0]
    assert res.json()["stale_count"] == 1


def test_clean_punct_dry_run_does_not_mutate_or_push_history(tmp_path: Path):
    client = _seed_app(tmp_path)
    hist_before = client.get("/api/cues/history", headers=AUTH).json()["cursor"]
    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "dry_run": True},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["applied"] is False
    assert data["dry_run"] is True
    assert data["changed_source"] == 5
    assert data["changed_target"] == 5
    assert client.get("/api/cues/history", headers=AUTH).json()["cursor"] == hist_before
    assert client.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "第一章、残しておく…"


def test_clean_punct_sensitive_mode_zero_text_leak(tmp_path: Path):
    client = _seed_app(tmp_path)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "dry_run": False},
    )
    assert res.status_code == 200, res.text
    raw_text = res.text
    for forbidden in ("第一章", "燃えちゃう", "吐いて", "乖乖", "要烧起来", "刚刚好舒服"):
        assert forbidden not in raw_text
    data = res.json()
    assert data["sensitive"] is True
    assert data["redacted"] is True
    assert "samples" not in data
    assert data["changed_source"] == 5
    assert data["changed_target"] == 5
    assert data["stale_count"] == 0


def test_clean_punct_source_fallback_when_no_translation(tmp_path: Path):
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    client.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "吸って…"}]})
    res = client.post("/api/cues/clean-punct", headers=AUTH, json={"tracks": "both"})
    assert res.status_code == 200
    data = res.json()
    assert data["tracks"] == "source"
    assert data["changed_source"] == 1
    assert data["changed_target"] == 0

    # 显式仅要求 target 且无译文轨时返回 404
    res_err = client.post("/api/cues/clean-punct", headers=AUTH, json={"tracks": "target"})
    assert res_err.status_code == 404


def test_cli_clean_punct_parser_and_command():
    from tools.kikusub import kikusub as cli

    parser = cli.build_parser()
    # 默认 --pause 为 half，未传 --apply 时默认 dry_run=True
    ns_preview = parser.parse_args(["clean-punct", "--chapter", "章节三", "--json"])
    assert ns_preview.func is cli.cmd_clean_punct
    assert ns_preview.chapter == "章节三"
    assert ns_preview.tracks == "both"
    assert ns_preview.pause == "half"
    assert ns_preview.apply is False

    ns_apply = parser.parse_args(
        [
            "clean-punct",
            "--chapter",
            "章节三",
            "--tracks",
            "both",
            "--lang",
            "zh-Hans",
            "--pause",
            "wide",
            "--apply",
            "--json",
        ]
    )
    assert ns_apply.apply is True
    assert ns_apply.pause == "wide"

    class _StubClient:
        def __init__(self):
            self.calls = []

        def post(self, path, body, timeout=60):
            self.calls.append((path, body))
            return {
                "applied": not body["dry_run"],
                "dry_run": body["dry_run"],
                "tracks": body["tracks"],
                "lang": body["lang"] or "zh-Hans",
                "options": {"target_pause": body["target_pause"]},
                "range": {"from": 1, "to": 10},
                "total_in_scope": 10,
                "changed_source": 4,
                "changed_target": 5,
                "end_marks": 6,
                "mid_marks": 3,
                "skipped": 0,
                "stale_count": 0,
                "sensitive": True,
                "redacted": True,
            }

    stub = _StubClient()
    res1 = cli.cmd_clean_punct(stub, ns_preview)
    assert res1["dry_run"] is True
    assert stub.calls[0][0] == "/api/cues/clean-punct"
    assert stub.calls[0][1]["target_pause"] == "half"
    assert stub.calls[0][1]["dry_run"] is True

    res2 = cli.cmd_clean_punct(stub, ns_apply)
    assert res2["applied"] is True
    assert stub.calls[1][1]["target_pause"] == "wide"
    assert stub.calls[1][1]["dry_run"] is False

    # --dry-run 与 --apply 互斥
    ns_bad = parser.parse_args(["clean-punct", "--dry-run", "--apply"])
    with pytest.raises(cli.CliError):
        cli.cmd_clean_punct(stub, ns_bad)

    # --flatten-newlines 与 --include-long-cards 透传
    ns_flat = parser.parse_args(
        ["clean-punct", "--flatten-newlines", "--include-long-cards", "--apply", "--json"]
    )
    cli.cmd_clean_punct(stub, ns_flat)
    assert stub.calls[-1][1]["flatten_newlines"] is True
    assert stub.calls[-1][1]["skip_long_cards"] is False


def test_clean_punct_flatten_newlines_skips_long_cards_and_keeps_zero_stale(tmp_path: Path):
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 10.5, "text": "作品タイトル\nバイノーラル録音"},
                {"start": 12.0, "end": 15.0, "text": "脳みそが気持ちいいこと\n求め出してる"},
            ]
        },
    )
    client.post(
        "/api/translations",
        headers=AUTH,
        json={
            "lang": "zh-Hans",
            "texts": ["作品标题\n双声道录音", "我要让你\n变得更舒服哦"],
        },
    )
    res = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "flatten_newlines": True, "skip_long_cards": True},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["applied"] is True
    assert data["changed_source"] == 1
    assert data["changed_target"] == 1
    assert data["newlines"] == 2
    assert data["stale_count"] == 0

    cues_snap = client.get("/api/cues", headers=AUTH).json()
    assert cues_snap["cues"][0]["text"] == "作品タイトル\nバイノーラル録音"
    assert cues_snap["cues"][1]["text"] == "脳みそが気持ちいいこと求め出してる"
    assert _tr_texts(client, "zh-Hans") == ["作品标题\n双声道录音", "我要让你变得更舒服哦"]

    # 关闭 skip_long_cards 时连 >7s 提示卡也合行
    res_all = client.post(
        "/api/cues/clean-punct",
        headers=AUTH,
        json={"tracks": "both", "flatten_newlines": True, "skip_long_cards": False},
    )
    assert res_all.status_code == 200
    assert client.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "作品タイトルバイノーラル録音"
    assert _tr_texts(client, "zh-Hans")[0] == "作品标题双声道录音"

