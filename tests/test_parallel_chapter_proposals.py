"""Phase 2: 并行分章提示词分批、提案隔离落盘、章内润色/翻译写回与里程碑并发锁测试。"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi.testclient import TestClient

from core import ai_proposal as proposals
from core import workspace_history
from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig


def _build_client(tmp_path: Path) -> tuple[TestClient, dict, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "par-prop"}
    session = app.state.sessions.get_or_create_ephemeral("par-prop")
    session.chapters = [
        ChapterMark(id="ch-p1", start=0.0, end=100.0, title="P1"),
        ChapterMark(id="ch-p2", start=100.0, end=300.0, title="P2"),
    ]
    cues = [
        SubtitleCue(start=1.0, end=2.0, text="P1-1"),
        SubtitleCue(start=5.0, end=6.0, text="P1-2"),
    ]
    for i in range(1, 101):
        cues.append(
            SubtitleCue(start=100.0 + i * 1.5, end=100.0 + i * 1.5 + 1.0, text=f"P2-{i}")
        )
    session.review_cues = cues
    return client, headers, session


def test_chapter_prompt_subwindow_keeps_local_indices(tmp_path):
    client, headers, session = _build_client(tmp_path)
    p2_sub = [c.text for c in session.review_cues[2 + 50 : 2 + 100]]
    expected_digest = proposals.source_digest(p2_sub)

    for kind in ("polish", "translate"):
        params = {"chapter": "P2", "kind": kind, "from_index": 51, "to_index": 100}
        if kind == "translate":
            params["lang"] = "zh-Hans"
        resp = client.get("/api/ai/prompt", params=params, headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["chapter"] == "P2"
        assert body["from"] == 51 and body["to"] == 100
        assert body["total"] == 100
        assert body["source_digest"] == expected_digest
        assert "\n51\n" in f"\n{body['prompt']}" or body["prompt"].startswith("51\n")


def test_p2_polish_and_translate_survive_p1_patch_and_isolate_files(tmp_path):
    client, headers, session = _build_client(tmp_path)

    # 先取得 P2 第 51..60 条子窗口润色提案
    p2_slice = [c.text for c in session.review_cues[2 + 50 : 2 + 60]]
    polish_prop = proposals.build_proposal(
        kind="polish",
        src_lang="ja",
        texts=p2_slice,
        items=[{"i": i, "after": f"P2-{i}R"} for i in range(51, 61)],
        cue_span=(51, 60),
    )

    # P1 修改全局条数
    r_p1 = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P1",
            "ops": [{"op": "insert", "start": 10.0, "end": 12.0, "text": "P1-inserted", "after": 0}],
        },
    )
    assert r_p1.status_code == 200
    assert len(session.review_cues) == 103

    # P2 保存润色提案（silent_activity=True）并按章节隔离文件
    r_save = client.post(
        "/api/ai/proposal",
        headers=headers,
        json={"kind": "polish", "chapter": "P2", "proposal": polish_prop, "silent_activity": True},
    )
    assert r_save.status_code == 201
    saved_path = Path(r_save.json()["path"])
    assert "ch-p2" in saved_path.name
    assert saved_path.name != "polish.json"

    # P2 从磁盘按 chapter_id 加载并应用润色提案（仅采纳 51、52， edits 改写 52）
    r_apply = client.post(
        "/api/ai/apply",
        headers=headers,
        json={"kind": "polish", "chapter": "P2", "accept": [51, 52], "edits": {52: "P2-52-EDIT"}},
    )
    assert r_apply.status_code == 200
    assert r_apply.json()["changed"] == 2
    assert r_apply.json()["undo_label"].startswith("[P2]")
    # P1 占 3 条，所以 P2 第 51 条在全局下标 3 + 50 = 53
    assert session.review_cues[53].text == "P2-51R"
    assert session.review_cues[54].text == "P2-52-EDIT"
    assert session.review_cues[55].text == "P2-53"

    # 润色后基于最新章内文本构建翻译提案（再验证 P1 二次改条数后也不误报 409）
    p2_slice_after = [c.text for c in session.review_cues[3 + 50 : 3 + 60]]
    tr_prop = proposals.build_proposal(
        kind="translate",
        src_lang="ja",
        dst_lang="zh-Hans",
        texts=p2_slice_after,
        items=[{"i": i, "after": f"译文-{i}"} for i in range(51, 61)],
        cue_span=(51, 60),
    )
    # P2 应用翻译提案，不影响 P1 译文槽位
    r_tr = client.post(
        "/api/translations",
        headers=headers,
        json={"lang": "zh-Hans", "chapter": "P2", "proposal": tr_prop},
    )
    assert r_tr.status_code == 201
    track = session.translations["zh-Hans"]
    assert len(track.texts) == 103
    assert track.texts[0] == "" and track.texts[52] == ""
    assert track.texts[53] == "译文-51"
    assert track.texts[62] == "译文-60"


def test_concurrent_create_milestone_no_lost_updates(tmp_path):
    out_dir = tmp_path / "ms_out"
    media = tmp_path / "ep01.mp4"
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for j in range(5):
                workspace_history.create_milestone(
                    out_dir,
                    str(media),
                    "k123",
                    title=f"T{idx}-{j}",
                    kind="manual",
                    snapshot={"cues": []},
                )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    items = workspace_history.list_milestones(out_dir, str(media), "k123")
    assert len(items) == 30


def test_parallel_translations_gap_chapter_lease_and_mapping(tmp_path):
    client, headers, session = _build_client(tmp_path)
    # 预先给全片灌一条 zh-Hans 译文轨（长度与 102 条字幕对齐）
    from server.sessions import TranslationTrack

    session.translations["zh-Hans"] = TranslationTrack(
        lang="zh-Hans",
        texts=[f"旧译-{i}" for i in range(1, len(session.review_cues) + 1)],
        base=[c.text for c in session.review_cues],
    )

    r_p1 = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
    assert r_p1.status_code == 200, r_p1.text
    lease_p1 = r_p1.json()["lease_id"]
    r_p2 = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P2"})
    assert r_p2.status_code == 200, r_p2.text
    lease_p2 = r_p2.json()["lease_id"]

    # 1. 无租约 -> 409 PARALLEL_MODE_LOCKED
    r_nol = client.post(
        "/api/translations/gap",
        headers=headers,
        json={"lang": "zh-Hans", "items": [{"i": 1, "before": "P2-1", "after": "新译"}]},
    )
    assert r_nol.status_code == 409
    assert r_nol.json().get("code") == "PARALLEL_MODE_LOCKED"

    # 2. 持 P1 租约写 P2 -> 409 CHAPTER_LEASE_CONFLICT
    r_wrong = client.post(
        "/api/translations/gap",
        headers={**headers, "X-KikuSub-Lease": lease_p1},
        json={
            "lang": "zh-Hans",
            "chapter": "P2",
            "lease": lease_p1,
            "items": [{"i": 1, "before": "P2-1", "after": "越界"}],
        },
    )
    assert r_wrong.status_code == 409
    assert r_wrong.json().get("code") == "CHAPTER_LEASE_CONFLICT"

    # 3. 持 P2 租约用章内条号 i=2 补译 -> 201，只改 P2 第 2 条（全局下标 3）
    r_ok = client.post(
        "/api/translations/gap",
        headers={**headers, "X-KikuSub-Lease": lease_p2},
        json={
            "lang": "zh-Hans",
            "chapter": "P2",
            "lease": lease_p2,
            "items": [{"i": 2, "before": "P2-2", "after": "P2第2条新译"}],
        },
    )
    assert r_ok.status_code == 201, r_ok.text
    body = r_ok.json()
    assert body["gap"] is True
    assert body["applied"] == 1
    assert body["changed"] == 1
    assert body["chapter"] == "P2"
    texts = session.translations["zh-Hans"].texts
    assert texts[0] == "旧译-1"
    assert texts[1] == "旧译-2"
    assert texts[2] == "旧译-3"
    assert texts[3] == "P2第2条新译"
    assert texts[4] == "旧译-5"

    # 4. 越界章内条号 i=999 -> 422
    r_oob = client.post(
        "/api/translations/gap",
        headers={**headers, "X-KikuSub-Lease": lease_p2},
        json={
            "lang": "zh-Hans",
            "chapter": "P2",
            "lease": lease_p2,
            "items": [{"i": 999, "before": "x", "after": "y"}],
        },
    )
    assert r_oob.status_code == 422

    # 5. before 与实时原文不符 -> 409
    r_drift = client.post(
        "/api/translations/gap",
        headers={**headers, "X-KikuSub-Lease": lease_p2},
        json={
            "lang": "zh-Hans",
            "chapter": "P2",
            "lease": lease_p2,
            "items": [{"i": 2, "before": "错误原文", "after": "z"}],
        },
    )
    assert r_drift.status_code == 409


def test_chapter_prompt_injects_style_memory_for_translate_and_sparse(tmp_path, monkeypatch):
    """并行翻译与 sparse 补译均接入风格校准库；off / 省略空串 / polish 不注入。"""
    from core import translation_style as style_store

    style_path = tmp_path / "translation_style.json"
    monkeypatch.setattr(style_store, "default_path", lambda: style_path)
    style_store.save_store(
        {
            "version": 1,
            "active_profile": "default",
            "profiles": [
                {
                    "id": "default",
                    "name": "通用默认",
                    "description": "",
                    "max_inject": 6,
                    "max_pinned": 2,
                }
            ],
            "examples": [
                {
                    "id": "ex-1",
                    "profile": "default",
                    "jp": "P1-1",
                    "good_zh": "P1风格示例译文",
                    "pinned": True,
                }
            ],
            "term_prefs": [
                {
                    "id": "tp-1",
                    "profile": "default",
                    "jp": "P1-1 / P1-ALT",
                    "prefer": "首选词",
                    "avoid": ["禁用词"],
                }
            ],
        },
        path=style_path,
    )

    client, headers, _session = _build_client(tmp_path)

    # 1. 常规翻译显式 style_profile=default
    r_reg = client.get(
        "/api/ai/prompt",
        params={"chapter": "P1", "kind": "translate", "lang": "zh-Hans", "style_profile": "default"},
        headers=headers,
    )
    assert r_reg.status_code == 200, r_reg.text
    b_reg = r_reg.json()
    assert b_reg["style_profile"] == "default"
    assert b_reg["style_count"] >= 1
    assert style_store.STYLE_BLOCK_TITLE in b_reg["prompt"]
    assert "P1风格示例译文" in b_reg["prompt"]
    assert "首选词" in b_reg["prompt"]

    # 2. sparse 补译显式 style_profile=default
    r_sp = client.get(
        "/api/ai/prompt",
        params={
            "chapter": "P1",
            "kind": "translate",
            "lang": "zh-Hans",
            "indices": "1,2",
            "style_profile": "default",
        },
        headers=headers,
    )
    assert r_sp.status_code == 200, r_sp.text
    b_sp = r_sp.json()
    assert b_sp["sparse"] is True
    assert b_sp["style_profile"] == "default"
    assert b_sp["style_count"] >= 1
    assert style_store.STYLE_BLOCK_TITLE in b_sp["prompt"]

    # 3. style_profile=off 与省略空串均关闭注入
    for sp in ("off", ""):
        r_off = client.get(
            "/api/ai/prompt",
            params={"chapter": "P1", "kind": "translate", "lang": "zh-Hans", "style_profile": sp},
            headers=headers,
        )
        assert r_off.status_code == 200, r_off.text
        b_off = r_off.json()
        assert b_off["style_count"] == 0
        assert style_store.STYLE_BLOCK_TITLE not in b_off["prompt"]

    # 4. polish 不注入风格库且不返回 style_count/style_profile
    r_pol = client.get(
        "/api/ai/prompt",
        params={"chapter": "P1", "kind": "polish", "style_profile": "default"},
        headers=headers,
    )
    assert r_pol.status_code == 200, r_pol.text
    b_pol = r_pol.json()
    assert "style_count" not in b_pol
    assert "style_profile" not in b_pol
    assert style_store.STYLE_BLOCK_TITLE not in b_pol["prompt"]

