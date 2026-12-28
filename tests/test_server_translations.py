"""译文平行轨的接口：应用 / 撤销 / 删除 / 过期 / 三态导出 / 暂存（开发文档 §6）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_proposal as proposals  # noqa: E402
from core.subtitles import srt_to_cues  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "tr-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CUES = [
    {"start": 0.0, "end": 1.0, "text": "おはよう"},
    {"start": 1.0, "end": 2.0, "text": "今日は雨だ"},
    {"start": 2.0, "end": 3.0, "text": "またね"},
]
TEXTS = [c["text"] for c in CUES]
ZH = ["早上好", "今天下雨", "再见"]


def translate_proposal(after=None, texts=None, dst_lang="zh-Hans"):
    texts = list(TEXTS if texts is None else texts)
    after = list(ZH if after is None else after)
    items = [
        {"i": idx, "before": texts[idx - 1], "after": after[idx - 1], "note": ""}
        for idx in range(1, len(texts) + 1)
    ]
    return proposals.build_proposal(
        kind="translate", src_lang="ja", dst_lang=dst_lang, texts=texts, items=items
    )


@pytest.fixture()
def ctx(tmp_path: Path):
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=tmp_path / "settings.json",
        )
    )
    client = TestClient(app)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    assert client.post("/api/cues", headers=AUTH, json={"cues": CUES}).status_code == 200
    return client, tmp_path


# --------------------------------------------------------------------------- 读写


def test_apply_texts_then_read_back(ctx):
    client, _ = ctx
    res = client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["exists"] is True and body["count"] == 3
    assert body["stale"] == []

    listed = client.get("/api/translations", headers=AUTH).json()
    assert listed["count"] == 1
    assert listed["items"][0]["texts"] == ZH


def test_apply_from_proposal_checks_digest(ctx):
    client, _ = ctx
    ok = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "proposal": translate_proposal()},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["texts"] == ZH

    bad = translate_proposal(texts=["别", "的", "字幕"])
    res = client.post(
        "/api/translations", headers=AUTH, json={"lang": "zh-Hans", "proposal": bad}
    )
    assert res.status_code == 409


def test_apply_rejects_count_mismatch(ctx):
    client, _ = ctx
    res = client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ["只有一条"]})
    assert res.status_code == 422
    assert client.get("/api/translations", headers=AUTH).json()["count"] == 0


def test_apply_rejects_polish_proposal(ctx):
    client, _ = ctx
    polish = proposals.build_proposal(
        kind="polish",
        src_lang="ja",
        texts=TEXTS,
        items=[
            {"i": i, "before": t, "after": t, "note": ""}
            for i, t in enumerate(TEXTS, start=1)
        ],
    )
    res = client.post(
        "/api/translations", headers=AUTH, json={"lang": "zh-Hans", "proposal": polish}
    )
    assert res.status_code == 422


def test_apply_requires_existing_cues(tmp_path: Path):
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "s.json")
    )
    client = TestClient(app)
    media = tmp_path / "e.mkv"
    media.write_bytes(b"x")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    res = client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": []})
    assert res.status_code == 409


# --------------------------------------------------------------------------- 导入


def _write_srt(path: Path, texts: list[str]) -> Path:
    blocks = []
    for i, text in enumerate(texts, start=1):
        blocks.append(
            f"{i}\n00:00:0{i - 1},000 --> 00:00:0{i},000\n{text}\n"
        )
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def test_import_translation_srt_replaces_track_only(ctx, tmp_path: Path):
    client, _ = ctx
    srt = _write_srt(tmp_path / "episode.zh-Hans.srt", ZH)
    res = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(srt), "lang": "zh-Hans"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["texts"] == ZH
    assert res.json()["entry"] == "import"

    # 原文与时间轴不被导入改动
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues] == TEXTS
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["stale"] == []


def test_import_translation_accepts_vtt_and_aligns_partial_export(ctx, tmp_path: Path):
    client, _ = ctx
    vtt = tmp_path / "episode.zh-Hant.vtt"
    vtt.write_text(
        "WEBVTT\n\nNOTE 说明\n随便写\n\n00:00:00.000 --> 00:00:01.000\n早安\n\n"
        "00:00:01.000 --> 00:00:02.000\n今天下雨\n\n"
        "00:00:02.000 --> 00:00:03.000\n再見\n",
        encoding="utf-8",
    )
    ok = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(vtt), "lang": "zh-Hant"},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["texts"] == ["早安", "今天下雨", "再見"]

    # 「仅译文」导出会跳过空译文；按时间挂回去，中间空条保留占位
    partial = tmp_path / "partial.srt"
    partial.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\n早安\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n再見\n",
        encoding="utf-8",
    )
    aligned = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(partial), "lang": "zh-Hans"},
    )
    assert aligned.status_code == 201, aligned.text
    assert aligned.json()["texts"] == ["早安", "", "再見"]

    # 完全落在原文时间轴之外的译文不能硬塞
    elsewhere = tmp_path / "elsewhere.srt"
    elsewhere.write_text(
        "1\n00:00:10,000 --> 00:00:11,000\n不在这一版\n",
        encoding="utf-8",
    )
    bad = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(elsewhere), "lang": "zh-Hans"},
    )
    assert bad.status_code == 422
    assert "无法与当前原文对齐" in bad.json()["detail"]


def test_import_translation_requires_existing_cues(tmp_path: Path):
    client = TestClient(
        create_app(ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "s.json"))
    )
    media = tmp_path / "e.mkv"
    media.write_bytes(b"x")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    srt = _write_srt(tmp_path / "any.zh-Hans.srt", ["早上好"])
    res = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(srt), "lang": "zh-Hans"},
    )
    assert res.status_code == 409


def test_clear_cues_drops_translations_and_source(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    cleared = client.post("/api/cues/clear", headers=AUTH)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cues"] == []
    assert cleared.json()["review_source"] == {}
    assert client.get("/api/translations", headers=AUTH).json()["count"] == 0

    undone = client.post("/api/cues/undo", headers=AUTH)
    assert undone.status_code == 200
    assert [c["text"] for c in undone.json()["cues"]] == TEXTS


# --------------------------------------------------------------------------- 过期


def test_stale_flags_after_source_edit(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.patch("/api/cues/1", headers=AUTH, json={"text": "今日は雪だ"})

    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["stale"] == [1]
    # 摘要里也要能看到，避免前端还得再拉一次全量
    summary = client.get("/api/cues", headers=AUTH).json()["translations"]["zh-Hans"]
    assert summary["stale"] == [1]


def test_delete_cue_removes_same_translation_entry(ctx):
    """删一句原文必须同时删掉同位置的译文，否则后面所有译文整体前移一条。"""
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.delete("/api/cues/1", headers=AUTH)
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["count"] == 2
    assert track["texts"] == ["早上好", "再见"]
    assert track["stale"] == []


def test_delete_cue_undo_restores_translation_alignment(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.delete("/api/cues/1", headers=AUTH)
    undone = client.post("/api/cues/undo", headers=AUTH)
    assert undone.status_code == 200, undone.text
    assert [c["text"] for c in undone.json()["cues"]] == TEXTS
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ZH


def test_split_cue_duplicates_source_and_translation(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.post("/api/cues/0/split", headers=AUTH, json={"at": 0.5})
    assert res.status_code == 200, res.text
    cues = res.json()["cues"]
    assert [c["text"] for c in cues] == ["おはよう", "おはよう", "今日は雨だ", "またね"]
    assert (cues[0]["start"], cues[0]["end"]) == (0.0, 0.5)
    assert (cues[1]["start"], cues[1]["end"]) == (0.5, 1.0)
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ["早上好", "早上好", "今天下雨", "再见"]


def test_merge_cues_joins_source_and_translation(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.post("/api/cues/merge", headers=AUTH, json={"indices": [0, 1]})
    assert res.status_code == 200, res.text
    cues = res.json()["cues"]
    assert len(cues) == 2
    assert cues[0]["text"] == "おはよう今日は雨だ"
    assert (cues[0]["start"], cues[0]["end"]) == (0.0, 2.0)
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ["早上好今天下雨", "再见"]
    assert track["stale"] == []


def test_batch_delete_is_one_history_step(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.post("/api/cues/delete", headers=AUTH, json={"indices": [0, 2]})
    assert res.status_code == 200, res.text
    assert [c["text"] for c in res.json()["cues"]] == ["今日は雨だ"]
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ["今天下雨"]

    undone = client.post("/api/cues/undo", headers=AUTH).json()
    assert [c["text"] for c in undone["cues"]] == TEXTS
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ZH


def test_bind_new_media_clears_review_and_translations(ctx, tmp_path):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    other = tmp_path / "other.mkv"
    other.write_bytes(b"x")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(other)}).json()["id"]
    bound = client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    assert bound.status_code == 200, bound.text
    assert bound.json()["review_cleared"] is True
    assert client.get("/api/cues", headers=AUTH).json()["cues"] == []
    assert client.get("/api/translations", headers=AUTH).json()["count"] == 0


def test_patch_translation_clears_stale_for_that_entry(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.patch("/api/cues/1", headers=AUTH, json={"text": "今日は雪だ"})
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["stale"] == [1]
    client.patch("/api/translations/zh-Hans/1", headers=AUTH, json={"text": "今天下雪"})
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["stale"] == []


# --------------------------------------------------------------------------- 撤销 / 删除


def test_undo_restores_previous_track(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ["A", "B", "C"]})

    undone = client.post("/api/cues/undo", headers=AUTH)
    assert undone.status_code == 200
    items = client.get("/api/translations", headers=AUTH).json()["items"]
    assert next(i for i in items if i["lang"] == "zh-Hans")["texts"] == ZH


def test_undo_without_history_is_noop(ctx):
    client, _ = ctx
    res = client.post("/api/translations/undo", headers=AUTH, json={"lang": "zh-Hans"})
    assert res.status_code in (404, 405)


def test_delete_track(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.delete("/api/translations/zh-Hans", headers=AUTH)
    assert res.json()["removed"] is True
    assert client.get("/api/translations", headers=AUTH).json()["count"] == 0


# --------------------------------------------------------------------------- 导出


def test_export_source_is_unchanged(ctx):
    client, _ = ctx
    data = client.post("/api/cues/export", headers=AUTH, json={"format": "SRT"}).json()
    assert data["track"] == "source"
    assert "おはよう" in Path(data["path"]).read_text(encoding="utf-8")
    assert "早上好" not in Path(data["path"]).read_text(encoding="utf-8")


def test_export_target_only_translation(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.post(
        "/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "target", "lang": "zh-Hans"}
    )
    assert res.status_code == 200, res.text
    path = Path(res.json()["path"])
    assert path.name.endswith(".zh-Hans.srt")
    text = path.read_text(encoding="utf-8")
    assert "早上好" in text and "おはよう" not in text


def test_export_bilingual_writes_one_cue_per_language(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.post(
        "/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "both", "lang": "zh-Hans"}
    )
    path = Path(res.json()["path"])
    assert path.name.endswith(".bilingual.srt")

    cues = srt_to_cues(path.read_text(encoding="utf-8"))
    # 每条 cue 只有一行：原文一条、译文一条，共享同一时间轴（官方双语 SRT 的写法）
    assert len(cues) == 6
    assert [c.text for c in cues] == ["おはよう", "早上好", "今日は雨だ", "今天下雨", "またね", "再见"]
    assert all("\n" not in c.text for c in cues)
    assert [(c.start, c.end) for c in cues] == [
        (0.0, 1.0),
        (0.0, 1.0),
        (1.0, 2.0),
        (1.0, 2.0),
        (2.0, 3.0),
        (2.0, 3.0),
    ]


def test_reimport_bilingual_export_has_single_line_cues(ctx):
    """回归：`.bilingual.srt` 重新导入核对台拆成原文轨 + zh-Hans 译文轨，不再挤成一行或混进同一轨。"""
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    exported = client.post(
        "/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "both", "lang": "zh-Hans"}
    ).json()
    imported = client.post("/api/cues/import", headers=AUTH, json={"path": exported["path"]})
    assert imported.status_code == 200, imported.text
    body = imported.json()
    cues = body["cues"]
    assert len(cues) == 3
    assert [cue["text"] for cue in cues] == TEXTS
    assert body.get("bilingual_imported") is True
    assert body.get("translations") == ["zh-Hans"]
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert len(tracks) == 1
    assert tracks[0]["lang"] == "zh-Hans"
    assert tracks[0]["texts"] == ZH


def test_import_legacy_bilingual_two_line_cue_is_split(ctx, tmp_path):
    """旧版导出把两种语言写在一条 cue 的两行里；导入时拆成原文与译文两轨。"""
    client, tmp_path = ctx
    legacy = tmp_path / "episode.bilingual.srt"
    legacy.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nおはよう\n早上好\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nまたね\n",
        encoding="utf-8",
    )
    res = client.post("/api/cues/import", headers=AUTH, json={"path": str(legacy)})
    assert res.status_code == 200, res.text
    cues = res.json()["cues"]
    assert [c["text"] for c in cues] == ["おはよう", "またね"]
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert tracks[0]["texts"] == ["早上好", ""]


def test_import_plain_multiline_srt_keeps_lines(ctx, tmp_path):
    """同语种折行的普通 SRT 不拆：双语判定看内容，不看文件名（D6/B1）。"""
    client, tmp_path = ctx
    plain = tmp_path / "episode.srt"
    plain.write_text("1\n00:00:00,000 --> 00:00:01,000\n長い行\n折り返し\n", encoding="utf-8")
    res = client.post("/api/cues/import", headers=AUTH, json={"path": str(plain)})
    assert res.status_code == 200, res.text
    assert [c["text"] for c in res.json()["cues"]] == ["長い行\n折り返し"]


def test_export_target_without_track_is_409(ctx):
    client, _ = ctx
    res = client.post(
        "/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "target", "lang": "zh-Hans"}
    )
    assert res.status_code == 409


def test_export_target_requires_lang(ctx):
    client, _ = ctx
    res = client.post("/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "target"})
    assert res.status_code == 422


def test_export_unknown_track_is_422(ctx):
    client, _ = ctx
    res = client.post("/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "sideways"})
    assert res.status_code == 422


# --------------------------------------------------------------------------- 暂存


def test_draft_roundtrip_keeps_translations(ctx):
    """译文与字幕一起进出**同一个**无损快照。

    2026-12 的 K-1 之前这里是「SRT 草稿 + 同名 `.i18n.json`」两文件；
    现在真源是单文件 `.workspace.json`，`.i18n.json` 不再生成（它是有损的那一半）。
    """
    client, tmp_path = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})

    info = client.post("/api/cues/draft", headers=AUTH).json()
    snapshot = Path(info["path"])
    assert snapshot.name == "workspace.json"
    saved = json.loads(snapshot.read_text(encoding="utf-8"))
    assert saved["translations"]["zh-Hans"]["texts"] == ZH
    assert not (tmp_path / "episode.autosave_draft.i18n.json").exists()

    # 清空会话，再从快照恢复
    client.post("/api/cues/clear", headers=AUTH)
    restored = client.post("/api/cues/draft/restore", headers=AUTH).json()
    assert "zh-Hans" in restored["translations"]
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["texts"] == ZH


def test_draft_restore_aligns_mismatched_track(ctx):
    """草稿里的译文条数与字幕对不上时，**按时间锚点对齐**而不是整条丢掉。

    旧行为（整条丢弃 + 只在日志里 warning）是「译文轨静默消失」的根因，
    K-1 明确要求改成「先对齐，再如实报告」。这里只留 1 条字幕、3 条译文：
    对得上 1 条 → 1/1 覆盖率 → 接受，并且真的只保留那一条。
    """
    client, tmp_path = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    info = client.post("/api/cues/draft", headers=AUTH).json()

    # 模拟旧版本「SRT 往返丢掉中间那条空行」：快照里的字幕少一条，但译文仍是 3 条
    snapshot = Path(info["path"])
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["cues"] = [payload["cues"][0], payload["cues"][2]]
    snapshot.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    restored = client.post("/api/cues/draft/restore", headers=AUTH).json()
    assert restored["translations"] == ["zh-Hans"]
    # 2 条字幕、3 条译文 → 对得上 2 条（覆盖率 2/3 ≥ 阈值）→ 接受并报告
    assert restored["workspace"]["aligned"]["zh-Hans"] == {"matched": 2, "total": 3}
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    # 剩下两条字幕各挂回自己的译文（被`丢掉的那条空行`本来就没有字幕可挂）
    assert track["texts"] == ["早上好", "再见"]


# --------------------------------------------------------------------------- 逐条改译文


def test_patch_single_translation(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})

    res = client.patch("/api/translations/zh-Hans/1", headers=AUTH, json={"text": "今天下雪"})
    assert res.status_code == 200, res.text
    assert res.json()["texts"] == ["早上好", "今天下雪", "再见"]
    # 原文与时间轴不动
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues] == TEXTS


def test_patch_is_undoable(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.patch("/api/translations/zh-Hans/0", headers=AUTH, json={"text": "早安"})

    assert client.post("/api/cues/undo", headers=AUTH).status_code == 200
    items = client.get("/api/translations", headers=AUTH).json()["items"]
    assert next(i for i in items if i["lang"] == "zh-Hans")["texts"] == ZH


def test_patch_rejects_missing_track_or_index(ctx):
    client, _ = ctx
    assert client.patch("/api/translations/ja/0", headers=AUTH, json={"text": "x"}).status_code == 404

    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    assert client.patch("/api/translations/zh-Hans/9", headers=AUTH, json={"text": "x"}).status_code == 404


def test_patch_does_not_touch_other_languages(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    client.post("/api/translations", headers=AUTH, json={"lang": "en", "texts": ["a", "b", "c"]})
    client.patch("/api/translations/zh-Hans/0", headers=AUTH, json={"text": "早安"})

    items = {t["lang"]: t for t in client.get("/api/translations", headers=AUTH).json()["items"]}
    assert items["en"]["texts"] == ["a", "b", "c"]
    assert items["zh-Hans"]["texts"][0] == "早安"


# --------------------------------------------------------------------------- 查找替换


def test_replace_translation_texts_bulk(ctx):
    client, _ = ctx
    assert (
        client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH}).status_code
        == 201
    )
    res = client.post(
        "/api/translations/zh-Hans/replace",
        headers=AUTH,
        json={"texts": ["早安", "今天下雨", "再会"]},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["texts"] == ["早安", "今天下雨", "再会"]
    # 批量替换基于当前原文，不应被标成过期
    assert body["stale"] == []
    # 原文时间轴没有被改动
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues] == TEXTS


def test_replace_translation_texts_rejects_count_and_missing_track(ctx):
    client, _ = ctx
    assert (
        client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH}).status_code
        == 201
    )
    bad = client.post(
        "/api/translations/zh-Hans/replace",
        headers=AUTH,
        json={"texts": ["只剩一条"]},
    )
    assert bad.status_code == 422
    missing = client.post(
        "/api/translations/en/replace",
        headers=AUTH,
        json={"texts": ["a", "b", "c"]},
    )
    assert missing.status_code == 404


# ------------------------------------------------- 只动句读的改动不算过期（2026-11-25）


def test_punctuation_clean_rebases_base_and_clears_stale(ctx):
    """批量清理标点（replace-all 同一条路）后，译文轨必须仍是「全部同步」。"""
    client, _ = ctx
    # 真实顺序：带句读的原文 → 生成译文（base 带句读）→ 清理标点
    noisy = [
        {"start": 0.0, "end": 1.0, "text": "…おはよう"},
        {"start": 1.0, "end": 2.0, "text": "今日は雨だ。"},
        {"start": 2.0, "end": 3.0, "text": "またね…"},
    ]
    assert client.post("/api/cues", headers=AUTH, json={"cues": noisy}).status_code == 200
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})

    res = client.post(
        "/api/cues/replace-all",
        headers=AUTH,
        json={"label": "清理标点（3 条）", "cues": CUES},
    )
    assert res.status_code == 200, res.text
    assert res.json()["rebased"] == {"zh-Hans": [0, 1, 2]}

    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["stale"] == []
    assert track["base"] == TEXTS
    # 译文本身一个字没动
    assert track["texts"] == ZH


def test_single_punctuation_edit_rebases_only_that_entry(ctx):
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    res = client.patch("/api/cues/0", headers=AUTH, json={"text": "おはよう。"})
    assert res.status_code == 200
    assert res.json()["rebased"] == {"zh-Hans": [0]}
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["stale"] == []

    # 真改字仍然过期，而且不会有 rebased
    res = client.patch("/api/cues/1", headers=AUTH, json={"text": "今日は雪だ"})
    assert "rebased" not in res.json()
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["stale"] == [1]


def test_draft_restore_clears_legacy_punctuation_noise(ctx):
    """上一版留下的「只动标点」的 base，重开工程时要自己归零。"""
    client, tmp_path = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    info = client.post("/api/cues/draft", headers=AUTH).json()
    # 直接改盘上的快照，模拟旧版本的 base（原文后来被清过标点）
    snapshot = Path(info["path"])
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["translations"]["zh-Hans"]["base"] = ["…おはよう", "今日は雨だ。", "またね…"]
    snapshot.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    res = client.post("/api/cues/draft/restore", headers=AUTH)
    assert res.status_code == 200, res.text
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["stale"] == []
    assert track["base"] == TEXTS


# ------------------------------------------------- 「待译」与「原文已改」分开（2026-11-25）


def test_empty_translation_is_pending_not_stale(ctx):
    client, _ = ctx
    client.post(
        "/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ["早上好", "", "再见"]}
    )
    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["stale"] == []
    assert track["pending"] == 1
    summary = client.get("/api/cues", headers=AUTH).json()["translations"]["zh-Hans"]
    assert summary["stale"] == []


def test_import_legacy_autosave_draft_loads_sibling_i18n(ctx):
    """手动导入**旧版** `*.autosave_draft.srt` 时仍然自动挂上同目录 `.i18n.json`。

    新快照本身不产生这两个文件了，但用户的旧工程还在盘上——这条兼容路径不能断。
    """
    client, tmp_path = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    # 手写一份旧格式草稿（等价于 2026-12 之前的版本留下的东西）
    legacy = tmp_path / "episode.autosave_draft.srt"
    legacy.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nおはよう\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\n今日は雨だ\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\nまたね\n\n",
        encoding="utf-8",
    )
    (tmp_path / "episode.autosave_draft.i18n.json").write_text(
        json.dumps(
            {"version": 1, "tracks": {"zh-Hans": {"lang": "zh-Hans", "texts": ZH, "base": TEXTS}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    client.post("/api/cues/clear", headers=AUTH)
    imported = client.post("/api/cues/import", headers=AUTH, json={"path": str(legacy)})
    assert imported.status_code == 200, imported.text
    assert imported.json().get("translations") == ["zh-Hans"]
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert len(tracks) == 1 and tracks[0]["texts"] == ZH


def test_import_translation_accepts_bilingual_srt(ctx):
    """「导入译文」选中双语 SRT 时自动抽取译文轨，不再 422 拒绝。"""
    client, _ = ctx
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})
    exported = client.post(
        "/api/cues/export", headers=AUTH, json={"format": "SRT", "track": "both", "lang": "zh-Hans"}
    ).json()
    client.delete("/api/translations/zh-Hans", headers=AUTH)

    res = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": exported["path"], "lang": "zh-Hans"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["texts"] == ZH


def test_recent_status_and_relink_migrates_sidecars(ctx, tmp_path: Path):
    """最近状态接口报告草稿/译文进度；重连接口在影片改名/移动后迁移边车。"""
    client, out_dir = ctx
    old_media = tmp_path / "ep01_old.wav"
    old_media.write_bytes(b"RIFF" + b"\x00" * 40)
    # 写一份对应的草稿、译文与带 key 的章节文件
    (out_dir / "ep01_old.autosave_draft.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nおはよう\n", encoding="utf-8"
    )
    (out_dir / "ep01_old.autosave_draft.i18n.json").write_text(
        json.dumps({"version": 1, "tracks": {"zh-Hans": {"texts": ["早上好"], "base": ["おはよう"]}}}),
        encoding="utf-8",
    )

    status_res = client.post(
        "/api/media/recent-status",
        headers=AUTH,
        json={"paths": [str(old_media), str(tmp_path / "missing.mp4")]},
    )
    assert status_res.status_code == 200, status_res.text
    items = status_res.json()["items"]
    assert items[str(old_media)]["exists"] is True
    assert items[str(old_media)]["draft_count"] == 1
    assert items[str(old_media)]["translation_langs"] == ["zh-Hans"]
    assert items[str(tmp_path / "missing.mp4")]["exists"] is False

    new_media = tmp_path / "ep01_moved.wav"
    old_media.rename(new_media)
    relink = client.post(
        "/api/media/relink",
        headers=AUTH,
        json={"old_path": str(old_media), "new_path": str(new_media)},
    )
    assert relink.status_code == 200, relink.text
    assert "ep01_moved.autosave_draft.srt" in relink.json()["migrated"]
    assert (out_dir / "ep01_moved.autosave_draft.srt").is_file()
    assert (out_dir / "ep01_moved.autosave_draft.i18n.json").is_file()
