"""Step 2.1：POST /api/ai/local-vision/ocr 服务端闭环入轨、译文保序、人耳交接联动与敏感零泄露测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from core import ai_client, evidence_frames, visual_ocr  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "vision-ocr-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


@pytest.fixture()
def ocr_app(tmp_path: Path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-vl-local",
            }
        ),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=settings_file,
        )
    )
    client = TestClient(app)
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"fake-video-bytes")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})

    # 预置两条已有口语字幕 + 一条已同步的中文译文轨（验证插条后译文零错位、零误标 stale）
    cues = [
        {"start": 10.0, "end": 12.0, "text": "おはよう"},
        {"start": 50.0, "end": 53.0, "text": "ありがとう"},
    ]
    r_cues = client.post("/api/cues", headers=AUTH, json={"cues": cues, "label": "导入初始字幕"})
    assert r_cues.status_code == 200, r_cues.text
    r_tr = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["早上好", "谢谢"]},
    )
    assert r_tr.status_code == 201, r_tr.text
    return client


def _mock_ocr_extraction(monkeypatch, *, secret_text: str = "この作品はバイノーラル録音です。"):
    def fake_extract(*args, **kwargs):
        prefix = str(kwargs.get("prefix") or "")
        full_text = f"{prefix}{secret_text}" if prefix else secret_text
        return {
            "mode": "static_plateau",
            "thumbnails_sampled": 40,
            "candidates_detected": 1,
            "candidates_checked": 1,
            "vlm_calls": 1,
            "merged_count": 1,
            "skipped_collisions": 0,
            "segments": [
                {
                    "start": 32.5,
                    "end": 46.4,
                    "text": full_text,
                    "lines": [secret_text],
                    "text_kind": "notice",
                    "language": "ja",
                    "confidence": 0.95,
                    "sample_at": 39.4,
                    "source": "static_plateau",
                    "char_count": len(full_text),
                    "line_count": 1,
                }
            ],
        }

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", fake_extract)


def test_local_vision_ocr_blocks_remote_and_validates_range(ocr_app):
    r_remote = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={
            "start": 28.0,
            "end": 48.0,
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o",
        },
    )
    assert r_remote.status_code == 403

    r_bad = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 40.0, "end": 30.0},
    )
    assert r_bad.status_code == 422

    r_long = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 0.0, "end": 220.0},
    )
    assert r_long.status_code == 422


def test_local_vision_ocr_apply_preserves_translations_resolves_handoff_and_undoes(ocr_app, monkeypatch):
    _mock_ocr_extraction(monkeypatch)

    # 登记两条人耳交接：一条在区间内且原因为画面文字提示，一条为不相关的耳语
    ho_visual = ocr_app.post(
        "/api/handoff",
        headers=AUTH,
        json={
            "start": 28.89,
            "end": 48.84,
            "reason": "静音区检测到画面文字（has_onscreen_text=true），疑似提示卡",
        },
    ).json()["item"]
    ho_other = ocr_app.post(
        "/api/handoff",
        headers=AUTH,
        json={
            "start": 80.0,
            "end": 85.0,
            "reason": "极轻耳语，需人耳听辨",
        },
    ).json()["item"]

    # 先预览（apply=False）：不改字幕、不消 handoff
    r_prev = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 28.89, "end": 48.84, "apply": False},
    )
    assert r_prev.status_code == 200, r_prev.text
    d_prev = r_prev.json()
    assert d_prev["applied"] is False
    assert d_prev["inserted"] == 0
    assert d_prev["found"] == 1
    assert d_prev["segments"][0]["text"] == "この作品はバイノーラル録音です。"
    assert ocr_app.get("/api/cues", headers=AUTH).json()["count"] == 2

    # 正式应用（apply=True）
    r_apply = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 28.89, "end": 48.84, "apply": True},
    )
    assert r_apply.status_code == 200, r_apply.text
    d_apply = r_apply.json()
    assert d_apply["applied"] is True
    assert d_apply["inserted"] == 1
    assert d_apply["cue_count"] == 3
    assert d_apply["segments"][0]["cue_index"] == 2
    assert d_apply["handoff_resolved"] == 1
    assert d_apply["handoff_resolved_ids"] == [ho_visual["id"]]

    # 校验字幕按时间顺序精准插入到第 2 条（index 1），前后口语纹丝不动
    cues_after = ocr_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_after] == [
        "おはよう",
        "この作品はバイノーラル録音です。",
        "ありがとう",
    ]

    # 关键回归点：译文轨必须精准保序（#1=早上好，#2="" 待译，#3=谢谢），且零错位、零误标 stale！
    tr_after = ocr_app.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr_after["texts"] == ["早上好", "", "谢谢"]
    assert tr_after["stale"] == []

    # 校验 handoff 状态：视觉提示项已自动 resolved，耳语项仍 pending
    ho_list = {it["id"]: it for it in ocr_app.get("/api/handoff", headers=AUTH).json()["items"]}
    assert ho_list[ho_visual["id"]]["status"] == "resolved"
    assert "已视觉提取画面文字（1 条）" in ho_list[ho_visual["id"]]["resolution"]
    assert ho_list[ho_other["id"]]["status"] == "pending"

    # 单步 undo 完整撤回字幕与译文轨
    r_undo = ocr_app.post("/api/cues/undo", headers=AUTH)
    assert r_undo.status_code == 200, r_undo.text
    cues_undone = ocr_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_undone] == ["おはよう", "ありがとう"]
    tr_undone = ocr_app.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr_undone["texts"] == ["早上好", "谢谢"]
    assert tr_undone["stale"] == []


def test_local_vision_ocr_sensitive_mode_zero_text_leak_but_local_apply_works(ocr_app, monkeypatch):
    secret = "SECRET_SENSITIVE_CARD_TEXT_9981"
    _mock_ocr_extraction(monkeypatch, secret_text=secret)

    ocr_app.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    r = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 28.89, "end": 48.84, "apply": True},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["sensitive"] is True
    assert data["redacted"] is True
    assert data["applied"] is True
    assert data["inserted"] == 1
    assert data["cue_count"] == 3

    # 严格物理级零泄露断言：HTTP 响应里绝对不能出现正文、lines 键或媒体路径
    assert secret not in r.text
    assert "demo.mp4" not in r.text
    seg = data["segments"][0]
    assert "text" not in seg
    assert "lines" not in seg
    assert seg["text_kind"] == "notice"
    assert seg["char_count"] == len(secret)
    assert seg["line_count"] == 1
    assert seg["cue_index"] == 2

    # 但本机 Sidecar 内部会话字幕轨已经完整入轨（切回 standard 后可核验实际入轨文本）
    ocr_app.post("/api/session/mode", headers=AUTH, json={"mode": "standard", "remember": False})
    cues_now = ocr_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_now] == ["おはよう", secret, "ありがとう"]


def test_local_vision_exposes_ocr_recommended_and_text_frames(ocr_app, monkeypatch):
    monkeypatch.setattr(
        evidence_frames,
        "extract_range_frames",
        lambda *a, **kw: ([30.0, 36.0, 42.0, 47.0], (2, 2), [b"\xff\xd8\xff\xd9"]),
    )
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda *a, **kw: (
            200,
            json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "mouth_moving": False,
                                        "speech_likely": False,
                                        "scene_changed": False,
                                        "has_onscreen_text": True,
                                        "onscreen_text": None,
                                        "text_frames": [2, 3],
                                        "speaker_switched": False,
                                        "confidence": 0.92,
                                    }
                                )
                            }
                        }
                    ]
                }
            ),
        ),
    )

    r = ocr_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={"start": 28.89, "end": 48.84, "frames": 4, "question_kind": "speech_check"},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["has_onscreen_text"] is True
    assert d["speech_likely"] is False
    assert d["text_frames"] == [2, 3]
    assert d["ocr_recommended"] is True


# --------------------------------------------------------------------------- 空占位块原地替换（T1）


@pytest.fixture()
def placeholder_app(tmp_path: Path):
    """预置「首尾口语 + 中间一条覆盖 04:59–05:29 的空占位块」与同步译文轨。"""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-vl-local",
            }
        ),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_file)
    )
    client = TestClient(app)
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"fake-video-bytes")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})

    cues = [
        {"start": 10.0, "end": 12.0, "text": "おはよう"},
        {"start": 299.0, "end": 329.0, "text": ""},
        {"start": 330.0, "end": 333.0, "text": "ありがとう"},
    ]
    r_cues = client.post("/api/cues", headers=AUTH, json={"cues": cues, "label": "导入初始字幕"})
    assert r_cues.status_code == 200, r_cues.text
    r_tr = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["早上好", "", "谢谢"]},
    )
    assert r_tr.status_code == 201, r_tr.text
    return client


def _mock_five_cards(monkeypatch, *, count: int = 5):
    """模拟 30s 内 5 张画面文字卡（间隔 6.5s、每张 5s）。"""
    segments = [
        {
            "start": round(299.75 + i * 6.5, 3),
            "end": round(304.75 + i * 6.5, 3),
            "text": f"カード{i + 1}",
            "lines": [f"カード{i + 1}"],
            "text_kind": "notice",
            "language": "ja",
            "confidence": 0.92,
            "sample_at": round(302.25 + i * 6.5, 3),
            "source": "vision_timeline",
            "char_count": len(f"カード{i + 1}"),
            "line_count": 1,
        }
        for i in range(count)
    ]

    def fake_extract(*args, **kwargs):
        return {
            "mode": "vision_timeline",
            "vision_runs": count,
            "thumbnails_sampled": 60,
            "candidates_detected": count,
            "candidates_checked": count,
            "vlm_calls": count,
            "truncated_by_budget": False,
            "vlm_verified": True,
            "merged_count": count,
            "skipped_collisions": 0,
            "segments": segments,
        }

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", fake_extract)


def test_local_vision_ocr_replaces_empty_placeholder_and_undoes_in_one_step(placeholder_app, monkeypatch):
    _mock_five_cards(monkeypatch)

    r = placeholder_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 299.0, "end": 329.0, "apply": True, "replace_empty_cues": True},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["applied"] is True
    assert data["inserted"] == 5
    assert data["replaced_empty_cues"] == 1
    assert data["mode"] == "vision_timeline"
    assert data["vlm_verified"] is True
    assert data["truncated_by_budget"] is False
    assert data["cue_count"] == 7
    assert [s["cue_index"] for s in data["segments"]] == [2, 3, 4, 5, 6]

    cues_after = placeholder_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_after] == [
        "おはよう",
        "カード1",
        "カード2",
        "カード3",
        "カード4",
        "カード5",
        "ありがとう",
    ]
    # 空块被替换掉，没有留下任何空文本字幕
    assert all(c["text"].strip() for c in cues_after)

    # 译文轨：首尾不漂移，中间 5 条留空待译，且零误标 stale
    tr_after = placeholder_app.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr_after["texts"] == ["早上好", "", "", "", "", "", "谢谢"]
    assert tr_after["stale"] == []

    # 一步 ⌘Z：原 3 条（含空占位块）与译文轨 100% 复原
    r_undo = placeholder_app.post("/api/cues/undo", headers=AUTH)
    assert r_undo.status_code == 200, r_undo.text
    cues_undone = placeholder_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [(c["start"], c["text"]) for c in cues_undone] == [
        (10.0, "おはよう"),
        (299.0, ""),
        (330.0, "ありがとう"),
    ]
    tr_undone = placeholder_app.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr_undone["texts"] == ["早上好", "", "谢谢"]
    assert tr_undone["stale"] == []


def test_local_vision_ocr_keeps_empty_placeholder_when_nothing_found(placeholder_app, monkeypatch):
    _mock_five_cards(monkeypatch, count=0)

    r = placeholder_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 299.0, "end": 329.0, "apply": True},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["found"] == 0
    assert data["replaced_empty_cues"] == 0
    assert data["cue_count"] == 3
    cues_now = placeholder_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_now] == ["おはよう", "", "ありがとう"]


def test_local_vision_ocr_can_opt_out_of_empty_replacement(placeholder_app, monkeypatch):
    _mock_five_cards(monkeypatch)

    r = placeholder_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 299.0, "end": 329.0, "apply": True, "replace_empty_cues": False},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["replaced_empty_cues"] == 0
    assert data["cue_count"] == 8  # 空占位块保留，5 条插在它前后


# --------------------------------------------------------------------------- Apple Vision 默认极速路径 & use_vlm


def test_local_vision_ocr_defaults_to_vision_fast_without_lm_studio(ocr_app, monkeypatch):
    from core import ai_local_model
    from server import routes_ai_local

    monkeypatch.setattr(visual_ocr, "vision_fallback_available", lambda: True)
    seen_kwargs: dict = {}

    def fake_extract(*args, **kwargs):
        seen_kwargs.update(kwargs)
        return {
            "mode": "vision_timeline",
            "vision_runs": 1,
            "thumbnails_sampled": 0,
            "candidates_detected": 1,
            "candidates_checked": 0,
            "vlm_calls": 0,
            "truncated_by_budget": False,
            "vlm_verified": False,
            "merged_count": 1,
            "skipped_collisions": 0,
            "segments": [
                {
                    "start": 32.5,
                    "end": 36.0,
                    "text": "テスト",
                    "lines": ["テスト"],
                    "text_kind": "notice",
                    "language": "unknown",
                    "confidence": 0.9,
                    "sample_at": 34.0,
                    "source": "apple_vision_only",
                    "char_count": 3,
                    "line_count": 1,
                }
            ],
        }

    def _forbid(*a, **kw):
        raise AssertionError("vision_fast 快速路径绝不能探测 LM Studio")

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", fake_extract)
    monkeypatch.setattr(ai_client.AiConfig, "ensure_ready", _forbid)
    monkeypatch.setattr(ai_local_model, "status", _forbid)
    monkeypatch.setattr(routes_ai_local, "release_idle_asr", _forbid)

    r = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 30.0, "end": 40.0, "apply": False},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen_kwargs["use_vlm"] is False
    assert d["model"] == "apple_vision"
    assert d["vlm_verified"] is False
    assert d["vlm_calls"] == 0


def test_local_vision_ocr_maps_vision_ocr_error_to_422(ocr_app, monkeypatch):
    monkeypatch.setattr(visual_ocr, "vision_fallback_available", lambda: True)

    def _boom(*args, **kwargs):
        raise visual_ocr.vision_ocr_mac.VisionOcrError("vision timeout")

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", _boom)
    r = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 30.0, "end": 40.0},
    )
    assert r.status_code == 422
    assert "vision timeout" in r.json()["detail"]


def test_local_vision_ocr_use_vlm_opt_in_checks_local_model(ocr_app, monkeypatch):
    from core import ai_local_model
    from server import routes_ai_local

    monkeypatch.setattr(visual_ocr, "vision_fallback_available", lambda: True)
    released: list[str] = []
    seen_kwargs: dict = {}

    monkeypatch.setattr(ai_local_model, "status", lambda *a, **kw: {"available": False})
    monkeypatch.setattr(routes_ai_local, "release_idle_asr", lambda req, reason: released.append(reason))

    def fake_extract(*args, **kwargs):
        seen_kwargs.update(kwargs)
        return {
            "mode": "static_plateau",
            "thumbnails_sampled": 10,
            "candidates_detected": 1,
            "candidates_checked": 1,
            "vlm_calls": 1,
            "vlm_verified": True,
            "merged_count": 0,
            "skipped_collisions": 0,
            "segments": [],
        }

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", fake_extract)
    r = ocr_app.post(
        "/api/ai/local-vision/ocr",
        headers=AUTH,
        json={"start": 30.0, "end": 40.0, "use_vlm": True},
    )
    assert r.status_code == 200, r.text
    assert seen_kwargs["use_vlm"] is True
    assert r.json()["model"] == "qwen3-vl-local"
    assert len(released) == 1


def test_local_vision_ocr_non_vision_host_falls_back_to_vlm_path(tmp_path: Path, monkeypatch):
    from core import ai_local_model

    monkeypatch.setattr(visual_ocr, "vision_fallback_available", lambda: False)
    monkeypatch.setattr(ai_local_model, "status", lambda *a, **kw: {"available": False})
    seen_kwargs: dict = {}

    def fake_extract(*args, **kwargs):
        seen_kwargs.update(kwargs)
        return {
            "mode": "dynamic_grid",
            "thumbnails_sampled": 10,
            "candidates_detected": 0,
            "candidates_checked": 0,
            "vlm_calls": 1,
            "vlm_verified": True,
            "merged_count": 0,
            "skipped_collisions": 0,
            "segments": [],
        }

    monkeypatch.setattr(visual_ocr, "extract_onscreen_text_segments", fake_extract)

    # 1) 本机地址 → 走慢路径 use_vlm=True
    settings_local = tmp_path / "settings_local.json"
    settings_local.write_text(
        json.dumps({"ai_arbitrate_base_url": "http://127.0.0.1:1234/v1", "ai_arbitrate_model": "qwen3-vl"}),
        encoding="utf-8",
    )
    app_local = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_local))
    c_local = TestClient(app_local)
    media = tmp_path / "nv.mp4"
    media.write_bytes(b"fake")
    mid = c_local.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    c_local.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    r1 = c_local.post("/api/ai/local-vision/ocr", headers=AUTH, json={"start": 0.0, "end": 5.0})
    assert r1.status_code == 200, r1.text
    assert seen_kwargs["use_vlm"] is True

    # 2) settings 默认远程地址且非 vision_fast → 必须 403（R5）
    settings_remote = tmp_path / "settings_remote.json"
    settings_remote.write_text(
        json.dumps({"ai_arbitrate_base_url": "https://api.example.com/v1", "ai_arbitrate_model": "gpt-4o"}),
        encoding="utf-8",
    )
    app_remote = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_remote))
    c_remote = TestClient(app_remote)
    mid2 = c_remote.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    c_remote.post("/api/session/bind", headers=AUTH, json={"media_id": mid2})
    r2 = c_remote.post("/api/ai/local-vision/ocr", headers=AUTH, json={"start": 0.0, "end": 5.0})
    assert r2.status_code == 403
