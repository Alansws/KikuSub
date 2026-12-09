"""AI 提案的服务化接口：读取 / 保存 / 应用（开发文档 §4.2）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_proposal as ap  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "ai-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CUES = [
    {"start": 0.5, "end": 1.5, "text": "おはよう"},
    {"start": 2.0, "end": 3.0, "text": "今日は雨だ"},
    {"start": 3.5, "end": 4.5, "text": "行ってきます"},
]
TEXTS = [c["text"] for c in CUES]


def make_proposal(after=None, texts=None, kind="polish"):
    texts = list(TEXTS if texts is None else texts)
    after = list(texts if after is None else after)
    items = [
        {"i": idx, "before": texts[idx - 1], "after": after[idx - 1], "note": "同音误识"}
        for idx in range(1, len(texts) + 1)
    ]
    return ap.build_proposal(kind=kind, src_lang="ja", texts=texts, items=items, model="test")


@pytest.fixture()
def ctx(tmp_path: Path):
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            # 设置必须落 tmp：默认值指向仓库里的 settings.json，不能污染
            settings_path=tmp_path / "settings.json",
        )
    )
    client = TestClient(app)

    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    res = client.post("/api/cues", headers=AUTH, json={"cues": CUES})
    assert res.status_code == 200, res.text
    return client, tmp_path / "episode.ai-polish.json"


def _texts(client) -> list[str]:
    return [c["text"] for c in client.get("/api/cues", headers=AUTH).json()["cues"]]


# --------------------------------------------------------------------------- 读取 / 保存


def test_get_proposal_returns_409_when_missing(ctx):
    client, _ = ctx
    res = client.get("/api/ai/proposal", headers=AUTH)
    assert res.status_code == 409
    assert "还没有提案文件" in res.json()["detail"]


def test_save_then_get_roundtrip(ctx):
    client, path = ctx
    data = make_proposal()

    saved = client.post("/api/ai/proposal", headers=AUTH, json={"proposal": data})
    assert saved.status_code == 201, saved.text
    assert Path(saved.json()["path"]) == path
    assert path.exists()

    got = client.get("/api/ai/proposal", headers=AUTH)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["ok"] is True
    assert body["digest_match"] is True
    assert body["current_count"] == len(TEXTS)
    assert body["proposal"]["items"] == data["items"]


def test_save_rejects_invalid_proposal_and_writes_nothing(ctx):
    client, path = ctx
    data = make_proposal()
    data["items"] = data["items"][:2]  # 少一条

    res = client.post("/api/ai/proposal", headers=AUTH, json={"proposal": data})
    assert res.status_code == 422
    assert not path.exists()


def test_save_requires_token(ctx):
    client, _ = ctx
    assert client.post("/api/ai/proposal", json={"proposal": make_proposal()}).status_code in (401, 403)


# --------------------------------------------------------------------------- 应用


def test_apply_changes_text_and_keeps_timeline(ctx):
    client, _ = ctx
    data = make_proposal(after=["おはよう", "今日は飴だ", "行ってきます"])

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["changed"] == 1
    assert body["can_undo"] is True

    cues = body["cues"]
    assert [(c["start"], c["end"]) for c in cues] == [(c["start"], c["end"]) for c in CUES]
    assert cues[1]["text"] == "今日は飴だ"


def test_apply_is_single_undo_step(ctx):
    client, _ = ctx
    data = make_proposal(after=["A", "B", "C"])

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data})
    assert res.status_code == 200
    assert res.json()["changed"] == 3
    assert _texts(client) == ["A", "B", "C"]

    undone = client.post("/api/cues/undo", headers=AUTH).json()
    assert [c["text"] for c in undone["cues"]] == TEXTS


def test_apply_rejects_digest_mismatch_and_keeps_cues(ctx):
    client, _ = ctx
    data = make_proposal(texts=["别", "的", "字幕"])  # 为另一版字幕生成

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data})
    assert res.status_code == 409
    assert res.json()["digest_match"] is False
    assert _texts(client) == TEXTS


def test_apply_rejects_missing_item_and_keeps_cues(ctx):
    client, _ = ctx
    data = make_proposal()
    data["items"] = data["items"][:-1]

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data})
    assert res.status_code == 422
    assert _texts(client) == TEXTS


def test_apply_with_empty_accept_is_noop_and_pushes_no_history(ctx):
    client, _ = ctx
    data = make_proposal(after=["A", "B", "C"])
    before = client.get("/api/cues", headers=AUTH).json()["can_undo"]

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data, "accept": []})
    assert res.status_code == 200
    assert res.json()["changed"] == 0
    assert res.json()["can_undo"] == before
    assert _texts(client) == TEXTS


def test_apply_accepts_subset(ctx):
    client, _ = ctx
    data = make_proposal(after=["A", "B", "C"])

    res = client.post("/api/ai/apply", headers=AUTH, json={"proposal": data, "accept": [2]})
    assert res.status_code == 200
    assert res.json()["changed"] == 1
    assert _texts(client) == ["おはよう", "B", "行ってきます"]


def test_apply_edits_override_proposal(ctx):
    client, _ = ctx
    data = make_proposal(after=["A", "B", "C"])

    res = client.post(
        "/api/ai/apply",
        headers=AUTH,
        json={"proposal": data, "accept": [1], "edits": {"1": "手改的"}},
    )
    assert res.status_code == 200, res.text
    assert _texts(client) == ["手改的", "今日は雨だ", "行ってきます"]


def test_apply_falls_back_to_disk_proposal(ctx):
    client, _ = ctx
    data = make_proposal(after=["A", "B", "C"])
    client.post("/api/ai/proposal", headers=AUTH, json={"proposal": data})

    res = client.post("/api/ai/apply", headers=AUTH, json={})
    assert res.status_code == 200, res.text
    assert _texts(client) == ["A", "B", "C"]


def test_apply_rejects_translate_kind_in_m1(ctx):
    client, _ = ctx
    data = make_proposal(kind="translate")
    res = client.post(
        "/api/ai/apply",
        headers=AUTH,
        json={"proposal": data, "kind": "translate", "lang": "zh-Hans"},
    )
    assert res.status_code == 422
    assert _texts(client) == TEXTS


def test_translate_proposal_requires_lang(ctx):
    client, _ = ctx
    res = client.get("/api/ai/proposal?kind=translate", headers=AUTH)
    assert res.status_code == 422


# --------------------------------------------------------------------------- 配置


def test_get_config_has_defaults(ctx):
    client, _ = ctx
    res = client.get("/api/ai/config", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is False
    assert body["base_url"].startswith("http")
    assert body["key_held_by"] == "renderer"
    # Key 本身不能出现；key_optional 只是布尔能力声明，不携带任何密钥。
    safe = {
        k: v
        for k, v in body.items()
        if k not in {"key_held_by", "key_optional", "arbitrate_key_optional"}
    }
    assert "key" not in json.dumps(safe)
    assert body["key_optional"] is False
    assert body["arbitrate_key_optional"] is False


def test_patch_config_persists(ctx):
    client, proposal_path = ctx
    res = client.patch(
        "/api/ai/config",
        headers=AUTH,
        json={"enabled": True, "model": "deepseek-flash", "chunk_cues": 64},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["enabled"] is True and body["chunk_cues"] == 64

    again = client.get("/api/ai/config", headers=AUTH).json()
    assert again["enabled"] is True

    # 真的落到了 tmp 的 settings.json，而不是仓库里那份
    saved = json.loads((proposal_path.parent / "settings.json").read_text(encoding="utf-8"))
    assert saved["ai_enabled"] is True


def test_patch_config_rejects_bad_url(ctx):
    client, _ = ctx
    res = client.patch("/api/ai/config", headers=AUTH, json={"base_url": "ftp://x"})
    assert res.status_code == 422


def test_patch_config_clamps_chunk_size(ctx):
    client, _ = ctx
    res = client.patch("/api/ai/config", headers=AUTH, json={"chunk_cues": 5})
    assert res.json()["chunk_cues"] >= 20


# --------------------------------------------------------------------------- 测试连接


def test_ai_test_uses_header_key_only(ctx, monkeypatch):
    from core import ai_client

    seen = {}

    def fake_test(config):
        seen["key"] = config.api_key
        return {"ok": True, "latency_ms": 12, "model": config.model, "host": "x"}

    monkeypatch.setattr(ai_client, "test_connection", fake_test)
    client, _ = ctx
    res = client.post(
        "/api/ai/test",
        headers={**AUTH, "X-AI-Key": "sk-hidden"},
        json={"base_url": "https://api.example.com/v1", "model": "m"},
    )
    assert res.status_code == 200
    assert seen["key"] == "sk-hidden"
    assert "sk-hidden" not in res.text


def test_ai_test_reports_upstream_failure(ctx, monkeypatch):
    from core import ai_client

    def boom(config):
        raise ai_client.AiError("模型服务暂时不可用（503）", status=503)

    monkeypatch.setattr(ai_client, "test_connection", boom)
    client, _ = ctx
    res = client.post("/api/ai/test", headers={**AUTH, "X-AI-Key": "k"}, json={})
    assert res.status_code == 424


# --------------------------------------------------------------------------- 生成任务


def _enable_ai(client):
    res = client.patch("/api/ai/config", headers=AUTH, json={"enabled": True})
    assert res.status_code == 200


def _wait_job(client, job_id: str, timeout: float = 5.0) -> dict:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if body["status"] in ("done", "error", "cancelled"):
            return body
        time.sleep(0.02)
    raise AssertionError(f"任务没有在 {timeout}s 内结束")


def test_create_ai_job_requires_enabled(ctx):
    client, _ = ctx
    res = client.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "k"}, json={})
    assert res.status_code == 503


def test_create_ai_job_requires_key(ctx):
    client, _ = ctx
    _enable_ai(client)
    res = client.post("/api/ai/jobs", headers=AUTH, json={})
    assert res.status_code == 401


def test_create_ai_job_writes_proposal(ctx, monkeypatch):
    from core import ai_polish, ai_proposal

    def fake_run(texts, config, **kw):
        proposal = ai_proposal.build_proposal(
            kind="polish",
            src_lang="ja",
            texts=texts,
            items=[
                {"i": i, "before": t, "after": t, "note": ""}
                for i, t in enumerate(texts, start=1)
            ],
            model=config.model,
        )
        on_progress = kw.get("on_progress")
        if on_progress:
            on_progress(1.0, "校验提案")
        return proposal, []

    monkeypatch.setattr(ai_polish, "run_polish", fake_run)

    client, _ = ctx
    _enable_ai(client)
    res = client.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "sk-secret"}, json={})
    assert res.status_code == 201, res.text
    job_id = res.json()["id"]

    job = _wait_job(client, job_id)
    assert job["status"] == "done", job
    assert job["result"]["pending_apply"] is True
    assert Path(job["result"]["proposal_path"]).exists()

    # 密钥绝不进任务快照
    assert "sk-secret" not in json.dumps(job)


def test_create_ai_job_conflict_while_busy(ctx, monkeypatch):
    from core import ai_polish, ai_proposal
    import time as _time

    def slow_run(texts, config, **kw):
        _time.sleep(0.3)
        return (
            ai_proposal.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=texts,
                items=[
                    {"i": i, "before": t, "after": t, "note": ""}
                    for i, t in enumerate(texts, start=1)
                ],
            ),
            [],
        )

    monkeypatch.setattr(ai_polish, "run_polish", slow_run)
    client, _ = ctx
    _enable_ai(client)
    first = client.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "k"}, json={})
    assert first.status_code == 201
    second = client.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "k"}, json={})
    assert second.status_code == 409
    _wait_job(client, first.json()["id"])


# --------------------------------------------------------------------------- 手动粘贴通道

SRT_PASTED = """1
00:00:00,500 --> 00:00:01,500
早上好

2
00:00:02,000 --> 00:00:03,000
今天下雨

3
00:00:03,500 --> 00:00:04,500
路上小心
"""


def test_manual_prompt_contains_current_srt(ctx):
    client, _ = ctx
    res = client.get("/api/ai/prompt?kind=translate&lang=zh-Hans", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == len(TEXTS)
    prompt = body["prompt"]
    # 时间码来自我们自己的 cues_to_srt，与导出完全一致
    assert "00:00:00,500 --> 00:00:01,500" in prompt
    assert "おはよう" in prompt
    assert "翻译为简体中文" in prompt
    assert "<subtitles>" in prompt


def test_manual_prompt_supports_polish(ctx):
    client, _ = ctx
    res = client.get("/api/ai/prompt?kind=polish", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == len(TEXTS)
    assert "校对" in body["prompt"]
    assert "おはよう" in body["prompt"]
    assert "<subtitles>" in body["prompt"]


def test_from_srt_builds_proposal_without_touching_cues(ctx):
    client, _ = ctx
    res = client.post(
        "/api/ai/from-srt",
        headers=AUTH,
        json={"kind": "translate", "lang": "zh-Hans", "text": SRT_PASTED},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == len(TEXTS)
    assert [it["after"] for it in body["proposal"]["items"]] == ["早上好", "今天下雨", "路上小心"]
    assert body["proposal"]["kind"] == "translate"
    # 只解析，不改字幕
    assert _texts(client) == TEXTS


SRT_POLISHED = """1
00:00:00,500 --> 00:00:01,500
おはよう

2
00:00:02,000 --> 00:00:03,000
今日は雨だ

3
00:00:03,500 --> 00:00:04,500
行ってきます
"""


def test_from_srt_builds_polish_proposal(ctx):
    client, _ = ctx
    res = client.post(
        "/api/ai/from-srt",
        headers=AUTH,
        json={"kind": "polish", "lang": "", "text": SRT_POLISHED},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == len(TEXTS)
    assert body["proposal"]["kind"] == "polish"
    assert [it["after"] for it in body["proposal"]["items"]] == TEXTS
    # 手动粘贴没有逐条理由：note 全为空，来源只看 entry
    assert body["proposal"]["entry"] == "manual"
    assert all(it["note"] == "" for it in body["proposal"]["items"])
    # 只解析，不改字幕
    assert _texts(client) == TEXTS


def test_pasted_polish_proposal_can_be_applied_inline(ctx):
    """前端把解析结果随 apply 一起带上时，不依赖磁盘上已有提案文件。"""
    client, path = ctx
    changed_srt = SRT_POLISHED.replace("今日は雨だ", "今日は飴だ")
    proposal = client.post(
        "/api/ai/from-srt",
        headers=AUTH,
        json={"kind": "polish", "lang": "", "text": changed_srt},
    ).json()["proposal"]
    assert not path.exists()

    applied = client.post(
        "/api/ai/apply",
        headers=AUTH,
        json={"kind": "polish", "proposal": proposal},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["changed"] == 1
    assert [c["text"] for c in applied.json()["cues"]] == [
        "おはよう",
        "今日は飴だ",
        "行ってきます",
    ]
    # 时间码逐条不变
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [(c["start"], c["end"]) for c in cues] == [
        (c["start"], c["end"]) for c in CUES
    ]


def test_pasted_proposal_can_be_applied(ctx):
    client, _ = ctx
    proposal = client.post(
        "/api/ai/from-srt",
        headers=AUTH,
        json={"kind": "translate", "lang": "zh-Hans", "text": SRT_PASTED},
    ).json()["proposal"]

    applied = client.post(
        "/api/translations", headers=AUTH, json={"lang": "zh-Hans", "proposal": proposal}
    )
    assert applied.status_code == 201, applied.text
    assert applied.json()["texts"] == ["早上好", "今天下雨", "路上小心"]
    # 原文与时间轴不动
    assert _texts(client) == TEXTS
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [(c["start"], c["end"]) for c in cues] == [(c["start"], c["end"]) for c in CUES]


def test_from_srt_count_mismatch_is_422(ctx):
    client, _ = ctx
    short = SRT_PASTED.replace("\n3\n00:00:03,500 --> 00:00:04,500\n路上小心\n", "")
    res = client.post(
        "/api/ai/from-srt", headers=AUTH, json={"kind": "translate", "lang": "zh-Hans", "text": short}
    )
    assert res.status_code == 422
    assert "条数对不上" in res.json()["detail"]


# --------------------------------------------------------------------------- 丢弃提案


def test_delete_proposal_removes_file(ctx):
    client, path = ctx
    assert client.post("/api/ai/proposal", headers=AUTH, json={"proposal": make_proposal()}).status_code == 201
    assert path.exists()

    res = client.delete("/api/ai/proposal", headers=AUTH)
    assert res.status_code == 200, res.text
    assert res.json()["removed"] is True
    assert not path.exists()
    # 删完之后读，必须是"还没有提案"
    assert client.get("/api/ai/proposal", headers=AUTH).status_code == 409


def test_delete_proposal_is_idempotent(ctx):
    client, _ = ctx
    res = client.delete("/api/ai/proposal", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["removed"] is False


def test_delete_translate_proposal_uses_lang_path(ctx):
    client, polish_path = ctx
    data = make_proposal(kind="translate")
    assert client.post(
        "/api/ai/proposal", headers=AUTH, json={"proposal": data, "kind": "translate", "lang": "zh-Hans"}
    ).status_code == 201
    target = polish_path.parent / "episode.zh-Hans.ai-translate.json"
    assert target.exists()

    assert client.delete("/api/ai/proposal?kind=translate&lang=zh-Hans", headers=AUTH).json()["removed"] is True
    assert not target.exists()


# --------------------------------------------------------------------------- 单句判定


def _set_local_ai(client, *, override: bool = False):
    _enable_ai(client)
    payload = {"base_url": "https://api.deepseek.com", "model": "deepseek-chat"}
    if override:
        payload.update(
            {
                "arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "arbitrate_model": "qwen-local",
            }
        )
    else:
        payload.update(
            {"base_url": "http://127.0.0.1:1234/v1", "model": "qwen-local"}
        )
    res = client.patch("/api/ai/config", headers=AUTH, json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_config_payload_has_arbitrate_override(ctx):
    client, _ = ctx
    body = client.get("/api/ai/config", headers=AUTH).json()
    assert body["arbitrate_base_url"] == ""
    assert body["arbitrate_model"] == ""
    assert body["key_optional"] is False
    assert body["arbitrate_key_optional"] is False

    local = _set_local_ai(client)
    assert local["key_optional"] is True
    assert local["arbitrate_key_optional"] is True


def test_patch_arbitrate_override_can_clear(ctx):
    client, _ = ctx
    _set_local_ai(client, override=True)
    res = client.patch(
        "/api/ai/config",
        headers=AUTH,
        json={"arbitrate_base_url": "", "arbitrate_model": ""},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["arbitrate_base_url"] == ""
    assert body["arbitrate_model"] == ""


def test_arbitrate_requires_enabled(ctx):
    client, _ = ctx
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={"text_a": "A", "text_b": "B", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 503


def test_arbitrate_remote_without_key_is_401(ctx):
    client, _ = ctx
    _enable_ai(client)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={"text_a": "A", "text_b": "B", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 401


def test_arbitrate_requires_some_material(ctx):
    client, _ = ctx
    _enable_ai(client)
    empty = client.post(
        "/api/ai/arbitrate",
        headers={**AUTH, "X-AI-Key": "k"},
        json={"text_a": "", "text_b": "", "before": [], "after": [], "lang": "ja"},
    )
    assert empty.status_code == 422
    # 只有空白上下文 / 空白线索同样算“没有材料”
    blank = client.post(
        "/api/ai/arbitrate",
        headers={**AUTH, "X-AI-Key": "k"},
        json={
            "text_a": " ",
            "text_b": "",
            "before": [""],
            "after": ["  "],
            "hint": " ",
            "history": [{"role": "user", "text": " "}],
            "lang": "ja",
        },
    )
    assert blank.status_code == 422


def test_arbitrate_allows_identical_versions_with_context(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen["user"] = user
        return {"text": "同じ", "note": ""}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={
            "text_a": "同じ",
            "text_b": "同じ",
            "before": ["前のセリフ"],
            "after": [],
            "lang": "ja",
        },
    )
    assert res.status_code == 200, res.text
    assert "前のセリフ" in seen["user"]


def test_arbitrate_hint_only_uses_listening_clue(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen["system"] = system
        seen["user"] = user
        return {"text": "すごい", "note": "按听音线索还原"}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={"hint": "斯国一，听起来像 sugoi", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["text"] == "すごい"
    assert "斯国一" in seen["user"] and "sugoi" in seen["user"]
    assert "听音线索" in seen["user"]
    assert "没有完整听清" in seen["system"]
    assert "00:" not in seen["user"] and "-->" not in seen["user"]


def test_arbitrate_history_only_and_keeps_recent_rounds(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen["system"] = system
        seen["user"] = user
        return {"text": "もう一回", "note": ""}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={
            "before": [],
            "history": [
                {"role": "user", "text": "听起来像 one more"},
                {"role": "assistant", "text": "もう一回"},
                {"role": "tool", "text": "被忽略的角色"},
            ],
            "lang": "ja",
        },
    )
    assert res.status_code == 200, res.text
    assert "もう一回" in seen["user"]
    assert "one more" in seen["user"]
    assert "被忽略的角色" not in seen["user"]
    assert "多轮追问" in seen["system"]


def test_arbitrate_rejects_overlong_hint(ctx):
    client, _ = ctx
    _enable_ai(client)
    res = client.post(
        "/api/ai/arbitrate",
        headers={**AUTH, "X-AI-Key": "k"},
        json={"hint": "あ" * 401, "lang": "ja"},
    )
    assert res.status_code == 422


def test_arbitrate_local_without_key_and_no_history(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen["base_url"] = config.base_url
        seen["model"] = config.model
        seen["key"] = config.api_key
        seen["has_timecode"] = "00:00" in user or "-->" in user
        seen["prefill"] = kw.get("assistant_prefill")
        return {"text": "今日は雨だ", "note": "同音字修正"}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    before = _texts(client)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={
            "text_a": "今日は飴だ",
            "text_b": "今日は雨だ",
            "before": ["おはよう"],
            "after": ["行ってきます"],
            "lang": "ja",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["text"] == "今日は雨だ"
    assert body["note"] == "同音字修正"
    assert body["model"] == "qwen-local"
    assert seen["key"] == ""
    assert seen["has_timecode"] is False
    assert seen["prefill"] == '{"text": "'
    assert _texts(client) == before


def test_arbitrate_uses_override_model_and_key(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client, override=True)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen.update(base_url=config.base_url, model=config.model, key=config.api_key)
        return {"text": "A 修正", "note": ""}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers={**AUTH, "X-AI-Arbitrate-Key": "arb-key", "X-AI-Key": "global-key"},
        json={"text_a": "A", "text_b": "B", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 200, res.text
    assert seen["base_url"] == "http://127.0.0.1:1234/v1"
    assert seen["model"] == "qwen-local"
    assert seen["key"] == "arb-key"


def test_arbitrate_retries_once_on_bad_output_then_502(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    calls = {"n": 0}

    def fake_chat(config, system, user, **kw):
        calls["n"] += 1
        return {"wrong": True}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers=AUTH,
        json={"text_a": "A", "text_b": "B", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 502
    assert calls["n"] == 2


def test_arbitrate_local_override_does_not_forward_global_key(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client, override=True)
    seen = {}

    def fake_chat(config, system, user, **kw):
        seen["key"] = config.api_key
        return {"text": "A 修正", "note": ""}

    monkeypatch.setattr("core.ai_client.chat_json", fake_chat)
    res = client.post(
        "/api/ai/arbitrate",
        headers={**AUTH, "X-AI-Key": "global-key"},
        json={"text_a": "A", "text_b": "B", "before": [], "after": [], "lang": "ja"},
    )
    assert res.status_code == 200, res.text
    assert seen["key"] == ""


# --------------------------------------------------------------------------- 本地上下文档位 / 自动判定


def test_config_local_context_and_auto_defaults(ctx):
    client, _ = ctx
    body = client.get("/api/ai/config", headers=AUTH).json()
    assert body["local_context"] == 2048
    assert body["auto_arbitrate"] is False
    assert body["arbitrate_loopback"] is False


def test_patch_local_context_and_auto(ctx):
    client, _ = ctx
    res = client.patch(
        "/api/ai/config",
        headers=AUTH,
        json={"local_context": 4096, "auto_arbitrate": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["local_context"] == 4096
    assert body["auto_arbitrate"] is True

    bad = client.patch("/api/ai/config", headers=AUTH, json={"local_context": 1024})
    assert bad.status_code == 422


def test_local_status_route(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client)
    seen = {}

    def fake_status(base_url, model):
        seen.update(base_url=base_url, model=model)
        return {"available": True, "loaded": True, "context_length": 2048}

    monkeypatch.setattr("core.ai_local_model.status", fake_status)
    res = client.get("/api/ai/local-model/status", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["context_length"] == 2048
    assert seen["base_url"] == "http://127.0.0.1:1234/v1"
    assert seen["model"] == "qwen-local"


def test_local_load_route(ctx, monkeypatch):
    client, _ = ctx
    _set_local_ai(client, override=True)
    seen = {}

    def fake_load(base_url, model, context):
        seen.update(base_url=base_url, model=model, context=context)
        return {"ok": True, "reloaded": True, "model": model, "context_length": context}

    monkeypatch.setattr("core.ai_local_model.load", fake_load)
    res = client.post(
        "/api/ai/local-model/load", headers=AUTH, json={"context": 4096}
    )
    assert res.status_code == 200, res.text
    assert res.json()["context_length"] == 4096
    assert seen["context"] == 4096
    assert seen["model"] == "qwen-local"

    bad = client.post("/api/ai/local-model/load", headers=AUTH, json={"context": 1234})
    assert bad.status_code == 422


# --------------------------------------------------------------------------- 单句补译


def _enable_ai_with_model(client):
    res = client.patch(
        "/api/ai/config",
        headers=AUTH,
        json={
            "enabled": True,
            "base_url": "https://api.example.com/v1",
            "model": "m",
            "arbitrate_base_url": "http://127.0.0.1:1234/v1",
            "arbitrate_model": "qwen-local",
        },
    )
    assert res.status_code == 200, res.text


def test_translate_cue_returns_text_and_writes_nothing(ctx, monkeypatch):
    from core import ai_client

    seen = {}

    def fake_chat_json(config, system, user, **kwargs):
        seen["model"] = config.model
        seen["user"] = user
        return {"text": "今天下雨", "note": ""}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat_json)
    client, _ = ctx
    _enable_ai_with_model(client)

    before = client.get("/api/cues", headers=AUTH).json()["cues"]
    res = client.post(
        "/api/ai/translate-cue",
        headers={**AUTH, "X-AI-Arbitrate-Key": ""},
        json={"index": 1, "lang": "zh-Hans"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["text"] == "今天下雨"
    assert body["lang"] == "zh-Hans"
    assert body["model"] == "qwen-local"
    # 上下文里有前后原文；只读：字幕一个字节都没动
    assert "おはよう" in seen["user"] and "行ってきます" in seen["user"]
    assert client.get("/api/cues", headers=AUTH).json()["cues"] == before
    assert client.get("/api/translations", headers=AUTH).json()["count"] == 0


def test_translate_cue_rejects_unknown_index_and_blank_text(ctx, monkeypatch):
    from core import ai_client

    monkeypatch.setattr(
        ai_client, "chat_json", lambda *a, **k: pytest.fail("不该调用模型")
    )
    client, _ = ctx
    _enable_ai_with_model(client)
    assert (
        client.post("/api/ai/translate-cue", headers=AUTH, json={"index": 9}).status_code
        == 404
    )
    client.patch("/api/cues/0", headers=AUTH, json={"text": ""})
    res = client.post("/api/ai/translate-cue", headers=AUTH, json={"index": 0})
    assert res.status_code == 422


def test_translate_cue_requires_ai_enabled(ctx):
    client, _ = ctx
    res = client.post("/api/ai/translate-cue", headers=AUTH, json={"index": 0})
    assert res.status_code == 503


def test_translate_cue_maps_upstream_error_to_502(ctx, monkeypatch):
    from core import ai_client

    def boom(*args, **kwargs):
        raise ai_client.AiError("模型服务暂时不可用（503）", status=503)

    monkeypatch.setattr(ai_client, "chat_json", boom)
    client, _ = ctx
    _enable_ai_with_model(client)
    res = client.post("/api/ai/translate-cue", headers=AUTH, json={"index": 0})
    assert res.status_code == 502


# --------------------------------------------------------------------------- 个人词库注入（2026-12-09）
#
# 三个硬要求（执行方案 §2.6）：默认不注入、只注入本批次命中的那几条、
# sensitive 模式只注入 `wrong_forms` / `term`（把 `meaning` / `examples` 发到云端
# 等于把台词内容漏出去）。

GINGIN = {
    "term": "ギンギン",
    "romaji": "gingin",
    "meaning": "硬邦邦的",
    "preferred_zh": "涨得好硬",
    "wrong_forms": ["kingking", "キンキン"],
    "examples": [
        {"jp": "変態ちんぽ　ギンギンしてる", "zh": "变态鸡巴 涨得好硬", "source": "DASS-657 01:23:41"}
    ],
}

#: 命中 GINGIN 的两句（`kingking` 错写 + `ギンギン` 正确写法各一次）。
LEXICON_CUES = [
    {"start": 0.5, "end": 1.5, "text": "あの kingking やばい"},
    {"start": 2.0, "end": 3.0, "text": "ギンギンしてる"},
    {"start": 3.5, "end": 4.5, "text": "関係ない話"},
]


@pytest.fixture()
def lexicon_ctx(tmp_path: Path, monkeypatch):
    """带词库的会话：字幕里真的出现 `kingking`，所以 match 会命中。"""
    from core import lexicon

    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    lexicon._HIT_DELTAS.clear()
    lexicon.upsert_card(GINGIN)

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
    assert client.post("/api/cues", headers=AUTH, json={"cues": LEXICON_CUES}).status_code == 200
    return client


def _set_inject(client, mode: str) -> None:
    res = client.patch("/api/settings", headers=AUTH, json={"lexicon_inject": mode})
    assert res.status_code == 200, res.text


def test_settings_defaults_to_lexicon_inject_off(ctx):
    client, _ = ctx
    assert client.get("/api/settings", headers=AUTH).json()["settings"]["lexicon_inject"] == "off"


def test_settings_rejects_lexicon_inject_all(ctx):
    client, _ = ctx
    res = client.patch("/api/settings", headers=AUTH, json={"lexicon_inject": "all"})
    assert res.status_code == 422
    assert "off / polish" in res.json()["detail"]
    assert client.get("/api/settings", headers=AUTH).json()["settings"]["lexicon_inject"] == "off"


def test_manual_prompt_has_no_lexicon_by_default(lexicon_ctx):
    """默认 `off`：哪怕字幕里真有错写，提示词里也不许出现个人词库。"""
    res = lexicon_ctx.get("/api/ai/prompt?kind=polish", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert "个人词库" not in body["prompt"]
    assert body["lexicon_count"] == 0


def test_manual_prompt_injects_matched_cards_only(lexicon_ctx):
    _set_inject(lexicon_ctx, "polish")
    body = lexicon_ctx.get("/api/ai/prompt?kind=polish", headers=AUTH).json()
    prompt = body["prompt"]
    assert "【个人词库（本片命中，仅供参考" in prompt
    assert "kingking" in prompt and "ギンギン" in prompt
    assert "硬邦邦的" in prompt  # 常规模式带上释义
    assert body["lexicon_count"] == 1
    # 与 glossary 的块分开命名
    assert "【专名词表" not in prompt


def test_manual_prompt_respects_range(lexicon_ctx):
    """只处理第 3 条（没有命中的那句）时不该注入——注入是「本批次命中」。"""
    _set_inject(lexicon_ctx, "polish")
    body = lexicon_ctx.get(
        "/api/ai/prompt?kind=polish&range_from=3&range_to=3", headers=AUTH
    ).json()
    assert "个人词库" not in body["prompt"]
    assert body["lexicon_count"] == 0


def test_manual_prompt_never_injects_for_translate(lexicon_ctx):
    """翻译不注入（D-3：翻译最怕串题材），即使开关是 polish。"""
    _set_inject(lexicon_ctx, "polish")
    body = lexicon_ctx.get("/api/ai/prompt?kind=translate&lang=zh-Hans", headers=AUTH).json()
    assert "个人词库" not in body["prompt"]


def test_manual_prompt_sensitive_keeps_only_wrong_forms(lexicon_ctx):
    """sensitive 模式：只发「错写 → 正确写法」，不发音义 / 释义 / 例句。"""
    _set_inject(lexicon_ctx, "polish")
    lexicon_ctx.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    body = lexicon_ctx.get("/api/ai/prompt?kind=polish", headers=AUTH).json()
    prompt = body["prompt"]
    assert "kingking" in prompt and "ギンギン" in prompt
    assert "硬邦邦" not in prompt
    assert "涨得好硬" not in prompt
    assert "変態ちんぽ" not in prompt
    assert "变态鸡巴" not in prompt


def test_auto_polish_job_injects_lexicon_block(lexicon_ctx, monkeypatch):
    """自动润色（/api/ai/jobs）也按当前批次命中注入。"""
    from core import ai_polish, ai_proposal

    seen: dict = {}

    def fake_run(texts, config, **kw):
        seen["lexicon"] = kw.get("lexicon")
        proposal = ai_proposal.build_proposal(
            kind="polish",
            src_lang="ja",
            texts=texts,
            items=[{"i": i, "before": t, "after": t, "note": ""} for i, t in enumerate(texts, 1)],
            model=config.model,
        )
        return proposal, []

    monkeypatch.setattr(ai_polish, "run_polish", fake_run)
    _enable_ai(lexicon_ctx)
    _set_inject(lexicon_ctx, "polish")
    res = lexicon_ctx.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "sk"}, json={})
    assert res.status_code == 201, res.text
    job = _wait_job(lexicon_ctx, res.json()["id"])
    assert job["status"] == "done", job
    assert "个人词库" in (seen["lexicon"] or "")
    assert "kingking" in (seen["lexicon"] or "")


def test_auto_polish_job_omits_lexicon_when_off(lexicon_ctx, monkeypatch):
    from core import ai_polish, ai_proposal

    seen: dict = {}

    def fake_run(texts, config, **kw):
        seen["lexicon"] = kw.get("lexicon")
        return (
            ai_proposal.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=texts,
                items=[
                    {"i": i, "before": t, "after": t, "note": ""}
                    for i, t in enumerate(texts, 1)
                ],
                model=config.model,
            ),
            [],
        )

    monkeypatch.setattr(ai_polish, "run_polish", fake_run)
    _enable_ai(lexicon_ctx)
    res = lexicon_ctx.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "sk"}, json={})
    assert res.status_code == 201, res.text
    job = _wait_job(lexicon_ctx, res.json()["id"])
    assert job["status"] == "done", job
    assert (seen["lexicon"] or "") == ""


def test_auto_polish_job_sensitive_block_drops_semantics(lexicon_ctx, monkeypatch):
    from core import ai_polish, ai_proposal

    seen: dict = {}

    def fake_run(texts, config, **kw):
        seen["lexicon"] = kw.get("lexicon") or ""
        return (
            ai_proposal.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=texts,
                items=[
                    {"i": i, "before": t, "after": t, "note": ""}
                    for i, t in enumerate(texts, 1)
                ],
                model=config.model,
            ),
            [],
        )

    monkeypatch.setattr(ai_polish, "run_polish", fake_run)
    _enable_ai(lexicon_ctx)
    _set_inject(lexicon_ctx, "polish")
    lexicon_ctx.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    res = lexicon_ctx.post("/api/ai/jobs", headers={**AUTH, "X-AI-Key": "sk"}, json={})
    job = _wait_job(lexicon_ctx, res.json()["id"])
    assert job["status"] == "done", job
    assert "kingking" in seen["lexicon"]
    for forbidden in ("硬邦邦", "涨得好硬", "変態ちんぽ", "变态鸡巴"):
        assert forbidden not in seen["lexicon"]
