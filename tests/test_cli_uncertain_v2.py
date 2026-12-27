"""疑难句工作流 v2（后端 + CLI）与 translate 瘦身/Bug 修复全链路单测（2026-12-20）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import audio_clip  # noqa: E402
from core.sensitive import MODE_SENSITIVE  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from tools.kikusub import kikusub  # noqa: E402

TOKEN = "u-v2-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLI_AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


class _TestClientBridge:
    """把 TestClient 包装成 CLI Client 兼容接口，直接跑真实 FastAPI 路由。"""

    def __init__(self, tc: TestClient) -> None:
        self._tc = tc
        self.command = ""

    def is_sensitive(self) -> bool:
        resp = self._tc.get("/api/session/mode", headers=CLI_AUTH)
        return bool(resp.json().get("sensitive"))

    def get(self, path: str, *, raw: bool = False, timeout: float = 30.0):
        resp = self._tc.get(path, headers=CLI_AUTH)
        if resp.status_code >= 400:
            raise kikusub.CliError(resp.json().get("detail", resp.text), code=1)
        return resp.content if raw else resp.json()

    def post(self, path: str, body: dict | None = None, *, actor_label: str = "", timeout: float = 30.0):
        resp = self._tc.post(path, json=body or {}, headers=CLI_AUTH)
        if resp.status_code >= 400:
            raise kikusub.CliError(resp.json().get("detail", resp.text), code=1)
        return resp.json()

    def patch(self, path: str, body: dict | None = None, *, timeout: float = 30.0):
        resp = self._tc.patch(path, json=body or {}, headers=CLI_AUTH)
        if resp.status_code >= 400:
            raise kikusub.CliError(resp.json().get("detail", resp.text), code=1)
        return resp.json()

    def put(self, path: str, body: dict | None = None, *, timeout: float = 30.0):
        resp = self._tc.put(path, json=body or {}, headers=CLI_AUTH)
        if resp.status_code >= 400:
            raise kikusub.CliError(resp.json().get("detail", resp.text), code=1)
        return resp.json()

    def delete(self, path: str, *, timeout: float = 30.0):
        resp = self._tc.delete(path, headers=CLI_AUTH)
        if resp.status_code >= 400:
            raise kikusub.CliError(resp.json().get("detail", resp.text), code=1)
        return resp.json()


def _setup_app(tmp_path: Path):
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    tc = TestClient(app)
    media = tmp_path / "ep.mkv"
    media.write_bytes(b"fake-video")
    mid = tc.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    app.state.media.get(mid).duration = 60.0
    tc.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    cues_res = tc.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 1.0, "text": "前文"},
                {"start": 1.2, "end": 2.4, "text": "聞き取れない"},
                {"start": 3.0, "end": 4.2, "text": "もう一つ"},
                {"start": 5.0, "end": 6.0, "text": "後文"},
            ],
            "label": "初始化",
        },
    ).json()
    from server.translation_track import TranslationTrack

    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    sess.translations["zh-Hans"] = TranslationTrack(
        lang="zh-Hans",
        texts=["前文译", "听不清译", "另一个译", "后文译"],
        base=["前文", "聞き取れない", "もう一つ", "後文"],
    )
    return app, tc, media, cues_res["cues"]


def _run_cli(monkeypatch, tc: TestClient, argv: list[str]) -> int:
    bridge = _TestClientBridge(tc)
    monkeypatch.setattr(kikusub, "connect", lambda *_a, **_kw: bridge)
    return kikusub.main(argv)


def test_uncertain_list_mark_note_apply_undo_and_accept_reviewed(tmp_path, monkeypatch, capsys):
    _app, tc, media, cues = _setup_app(tmp_path)
    tc.post("/api/glossary", headers=AUTH, json={"entries": [{"src": "桜", "dst": "樱", "note": "人名"}]})

    # mark & note
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--note", "帮听第二字", "--json"]) == 0
    capsys.readouterr()
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "3", "--on", "--json"]) == 0
    capsys.readouterr()
    assert _run_cli(monkeypatch, tc, ["uncertain", "note", "3", "--text", "原文没错看译文", "--json"]) == 0
    capsys.readouterr()

    # list with context + rules
    assert _run_cli(
        monkeypatch,
        tc,
        ["uncertain", "list", "--status", "open", "--with-context", "1", "--include-rules", "--json"],
    ) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 2
    assert listed["by_status"] == {"open": 2, "reviewed": 0, "needs_human": 0}
    assert len(listed["items"]) == 2
    assert listed["items"][0]["note"] == "帮听第二字"
    assert "context_before" not in listed["items"][0]
    assert "context_after" not in listed["items"][0]
    assert listed["items"][0]["window_index"] == 1
    assert listed["items"][1]["window_index"] == 1
    assert len(listed["context_windows"]) == 1
    w0 = listed["context_windows"][0]
    assert w0["window_index"] == 1
    assert w0["from"] == 1
    assert w0["to"] == 4
    assert w0["flagged_indices"] == [2, 3]
    assert w0["cues"][0] == {"i": 1, "text": "前文", "translation": "前文译", "flagged": False}
    assert w0["cues"][1]["flagged"] is True
    assert listed["glossary"][0]["src"] == "桜"
    assert "style_rules" in listed

    # apply: 第 1 句未打旗应整批原子回滚 422
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(
        json.dumps([
            {"i": 2, "ja_after": "聞き取れる", "status": "reviewed", "agent_note": "ok"},
            {"i": 1, "ja_after": "非法", "status": "reviewed"},
        ]),
        encoding="utf-8",
    )
    assert _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(bad_file), "--json"]) == 1
    capsys.readouterr()
    # 原子性：第 2 句没被改写
    cur_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert cur_cues[1]["text"] == "聞き取れない"

    # apply: 合法批量更新（第 2 句改原文+同文译文清 stale；第 3 句标 needs_human）
    good_file = tmp_path / "good.json"
    good_file.write_text(
        json.dumps({
            "items": [
                {
                    "cue_id": cues[1]["id"],
                    "ja_after": "聞き取れた",
                    "zh_after": "听不清译",
                    "status": "reviewed",
                    "agent_note": "已重听确认",
                },
                {
                    "i": 3,
                    "status": "needs_human",
                    "agent_note": "两可，请人工拍板",
                },
            ]
        }),
        encoding="utf-8",
    )
    assert _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(good_file), "--json"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["applied"] == 2
    assert applied["by_status"] == {"open": 0, "reviewed": 1, "needs_human": 1}
    # 同文本 zh_after 强制刷新 base，stale 为空
    tr = tc.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr["stale"] == []

    # clear --only-reviewed：只清绿旗，保留红旗
    assert _run_cli(monkeypatch, tc, ["uncertain", "clear", "--only-reviewed", "--json"]) == 0
    cleared = json.loads(capsys.readouterr().out)
    assert cleared["removed"] == 1
    assert cleared["remaining"] == 1

    # 两次 undo：先退回 clear，再一步退回整批 apply
    assert tc.post("/api/cues/undo", headers=AUTH).status_code == 200
    assert tc.post("/api/cues/undo", headers=AUTH).status_code == 200
    restored = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert restored[1]["text"] == "聞き取れない"


def test_uncertain_sensitive_redaction_and_export_clips(tmp_path, monkeypatch, capsys):
    app, tc, media, _cues = _setup_app(tmp_path)
    tc.post("/api/glossary", headers=AUTH, json={"entries": [{"src": "秘密詞", "dst": "秘密词", "note": "保密"}]})

    # 空旗时 export-clips 正常空返
    assert _run_cli(monkeypatch, tc, ["uncertain", "export-clips", "--out", str(tmp_path / "clips"), "--json"]) == 0
    empty_res = json.loads(capsys.readouterr().out)
    assert empty_res == {"clips": [], "count": 0, "window_count": 0}

    # 打一条旗并 mock ffmpeg 默认导出单轨 MP3
    tc.post("/api/cues/uncertain", headers=AUTH, json={"index": 1, "on": True})
    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)

    def fake_run(cmd, **_kwargs):
        Path(cmd[-1]).write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)
    assert _run_cli(monkeypatch, tc, ["uncertain", "export-clips", "--out", str(tmp_path / "clips"), "--json"]) == 0
    clip_res = json.loads(capsys.readouterr().out)
    assert clip_res["count"] == 1 and clip_res["window_count"] == 1
    assert len(clip_res["clips"][0]["files"]) == 1
    assert clip_res["clips"][0]["files"][0].endswith("_M.mp3")
    assert all(Path(p).is_file() for p in clip_res["clips"][0]["files"])

    # export audio-clip --split-lr --normalize
    assert _run_cli(
        monkeypatch,
        tc,
        ["export", "audio-clip", "--from", "0", "--to", "1", "--split-lr", "--normalize", "--out", str(tmp_path / "single.wav"), "--json"],
    ) == 0
    single_res = json.loads(capsys.readouterr().out)
    assert len(single_res["files"]) == 2

    # 切到敏感模式：list 零正文/零词表泄露，export-clips 与 CLI audio-clip 硬拒 403
    tc.post("/api/session/mode", headers=AUTH, json={"mode": MODE_SENSITIVE})
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--include-rules", "--json"]) == 0
    sec_out = capsys.readouterr().out
    assert "聞き取れない" not in sec_out
    assert "秘密詞" not in sec_out
    sec_data = json.loads(sec_out)
    assert sec_data["redacted"] is True
    assert sec_data["count"] == 1
    assert "glossary" not in sec_data and "style_rules" not in sec_data
    assert sec_data["glossary_count"] == 1

    assert tc.post("/api/cues/uncertain/export-clips", headers=CLI_AUTH, json={"out_dir": str(tmp_path / "c2")}).status_code == 403
    assert tc.post("/api/audio-clip", headers=CLI_AUTH, json={"start": 0, "end": 1}).status_code == 403
    # GUI 本地导出（无 X-Kikusub-Actor: cli）仍被允许
    assert tc.post("/api/audio-clip", headers=AUTH, json={"start": 0, "end": 1}).status_code == 200


def test_translate_list_slice_compact_edit_and_same_text_clears_stale(tmp_path, monkeypatch, capsys):
    _app, tc, _media, _cues = _setup_app(tmp_path)

    # translate list 切片 & 默认剥离 ai_initial
    assert _run_cli(monkeypatch, tc, ["translate", "list", "--indices", "2,4", "--json"]) == 0
    tr_list = json.loads(capsys.readouterr().out)
    item = tr_list["items"][0]
    assert item["indices"] == [2, 4]
    assert item["texts"] == ["听不清译", "后文译"]
    assert "ai_initial" not in item

    # 原文改了导致第 2 句 stale
    tc.patch("/api/cues/1", headers=AUTH, json={"text": "聞き取れない改"})
    stale_tr = tc.get("/api/translations", headers=AUTH).json()["items"][0]
    assert stale_tr["stale"] == [1]

    # translate edit 提交相同译文，不仅返回精简 JSON，且刷新 base 清 stale
    assert _run_cli(monkeypatch, tc, ["translate", "edit", "2", "--lang", "zh-Hans", "--text", "听不清译", "--json"]) == 0
    ed = json.loads(capsys.readouterr().out)
    assert ed["index_1based"] == 2
    assert ed["stale_count"] == 0
    assert "texts" not in ed


def test_uncertain_apply_strict_schema_rejects_unknown_fields(tmp_path, monkeypatch, capsys):
    _app, tc, _media, cues = _setup_app(tmp_path)
    tc.post("/api/cues/uncertain", headers=AUTH, json={"index": 1, "on": True})

    # item 级未知字段 text / translation：HTTP 422 拦截且原句与旗标未变
    resp = tc.post(
        "/api/cues/uncertain/apply",
        headers=AUTH,
        json={"items": [{"i": 2, "text": "误用字段", "translation": "误用译文", "status": "reviewed"}]},
    )
    assert resp.status_code == 422

    bad_item_file = tmp_path / "bad_fields.json"
    bad_item_file.write_text(
        json.dumps({"items": [{"i": 2, "text": "误用字段", "translation": "误用译文", "status": "reviewed"}]}),
        encoding="utf-8",
    )
    assert _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(bad_item_file), "--json"]) == 1
    capsys.readouterr()

    cur_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert cur_cues[1]["text"] == "聞き取れない"
    cur_flags = tc.get("/api/cues/uncertain", headers=AUTH).json()["items"]
    assert len(cur_flags) == 1
    assert cur_flags[0]["status"] == "open"

    # 顶层未知字段 fixes：HTTP 422 拦截
    top_resp = tc.post("/api/cues/uncertain/apply", headers=AUTH, json={"fixes": []})
    assert top_resp.status_code == 422


def test_uncertain_apply_timeline_atomic_and_compact_response(tmp_path, monkeypatch, capsys):
    _app, tc, _media, cues = _setup_app(tmp_path)
    tc.post("/api/cues/uncertain", headers=AUTH, json={"index": 1, "on": True})
    tc.post("/api/cues/uncertain", headers=AUTH, json={"index": 2, "on": True})

    # start >= end：422 且整批回滚（同批合法条目第 3 句也不被写入）
    bad_time_resp = tc.post(
        "/api/cues/uncertain/apply",
        headers=AUTH,
        json={
            "items": [
                {"i": 3, "ja_after": "不应该写入", "status": "reviewed"},
                {"i": 2, "start": 2.5, "end": 2.0, "status": "reviewed"},
            ]
        },
    )
    assert bad_time_resp.status_code == 422
    cur_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert cur_cues[2]["text"] == "もう一つ"
    assert cur_cues[1]["start"] == 1.2 and cur_cues[1]["end"] == 2.4

    # 合法时间轴 + 原文 + 译文原子修改，CLI 走 ?compact=1 精简返回
    ok_file = tmp_path / "ok_time.json"
    ok_file.write_text(
        json.dumps({
            "items": [
                {
                    "i": 2,
                    "start": 1.5,
                    "end": 2.3,
                    "ja_after": "改后",
                    "zh_after": "改后译",
                    "status": "reviewed",
                    "agent_note": "重对齐起点",
                }
            ]
        }),
        encoding="utf-8",
    )
    assert _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(ok_file), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "cues" not in out
    assert out["applied"] == 1
    assert out["edited_cue_ids"] == [cues[1]["id"]]
    assert out["by_status"] == {"open": 1, "reviewed": 1, "needs_human": 0}
    assert out["can_undo"] is True
    assert isinstance(out["undo_label"], str) and out["undo_label"]
    assert len(out["items"]) == 1
    summary_item = out["items"][0]
    assert summary_item["i"] == 2
    assert summary_item["cue_id"] == cues[1]["id"]
    assert summary_item["status"] == "reviewed"
    assert summary_item["changed_fields"] == ["ja", "zh", "time"]
    assert "改后" not in json.dumps(out, ensure_ascii=False)

    # 校验 cue 时间轴与旗标锚点/diff 同步更新
    updated_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert updated_cues[1]["start"] == 1.5
    assert updated_cues[1]["end"] == 2.3
    flags = tc.get("/api/cues/uncertain", headers=AUTH).json()["items"]
    f2 = next(item for item in flags if item["id"] == cues[1]["id"])
    assert f2["start"] == 1.5 and f2["end"] == 2.3
    assert "time_before" in f2["diff"] and "time_after" in f2["diff"]

    # 仅改 start（省略 end）且 start < old_end 合法通过
    only_start_resp = tc.post(
        "/api/cues/uncertain/apply?compact=1",
        headers=AUTH,
        json={"items": [{"i": 2, "start": 1.6, "status": "reviewed"}]},
    )
    assert only_start_resp.status_code == 200
    assert only_start_resp.json()["items"][0]["changed_fields"] == ["time"]
    assert tc.get("/api/cues", headers=AUTH).json()["cues"][1]["start"] == 1.6
    assert tc.get("/api/cues", headers=AUTH).json()["cues"][1]["end"] == 2.3

    # ?compact=1 空入参不报错
    empty_resp = tc.post("/api/cues/uncertain/apply?compact=1", headers=AUTH, json={"items": []})
    assert empty_resp.status_code == 200
    empty_data = empty_resp.json()
    assert empty_data["applied"] == 0
    assert empty_data["items"] == []


def test_uncertain_apply_splits_atomic_and_single_undo(tmp_path, monkeypatch, capsys):
    from core.i18n import stale_indices
    from server.translation_track import TranslationTrack

    app, tc, _media, cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    sess.translations["zh-Hans"].ai_initial = ["旧AI0", "旧AI1", "旧AI2", "旧AI3"]
    sess.translations["zh-Hans"].ai_initial_base = ["前文", "聞き取れない", "もう一つ", "後文"]
    sess.translations["en"] = TranslationTrack(
        lang="en",
        texts=["Pre", "Unheard", "Another", "Post"],
        base=["前文", "聞き取れない", "もう一つ", "後文"],
        ai_initial=["E0", "E1", "E2", "E3"],
        ai_initial_base=["前文", "聞き取れない", "もう一つ", "後文"],
    )

    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "1", "--on", "--note", "需要一拆三", "--json"]) == 0
    capsys.readouterr()
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "3", "--on", "--json"]) == 0
    capsys.readouterr()

    payload_file = tmp_path / "splits.json"
    payload_file.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "i": 1,
                        "status": "reviewed",
                        "agent_note": "拆成三段",
                        "splits": [
                            {"start": 0.0, "end": 0.3, "ja_after": "前", "zh_after": "前译"},
                            {"start": 0.3, "end": 0.7, "ja_after": "文", "zh_after": "文译"},
                            {"start": 0.7, "end": 1.0, "ja_after": "完", "zh_after": "完译"},
                        ],
                    },
                    {
                        "cue_id": cues[2]["id"],
                        "zh_after": "另一个新译",
                        "status": "reviewed",
                        "agent_note": "微调译文",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    assert _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(payload_file), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] == 2
    assert [it["i"] for it in out["items"]] == [1, 2, 3, 5]

    new_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert len(new_cues) == 6
    assert [c["text"] for c in new_cues[:3]] == ["前", "文", "完"]
    assert new_cues[4]["id"] == cues[2]["id"]

    zh_tr = sess.translations["zh-Hans"]
    assert zh_tr.texts[:3] == ["前译", "文译", "完译"]
    assert zh_tr.base[:3] == ["前", "文", "完"]
    assert zh_tr.texts[4] == "另一个新译"
    assert zh_tr.ai_initial[:3] == ["", "", ""]
    assert zh_tr.ai_initial_base[:3] == ["", "", ""]

    en_tr = sess.translations["en"]
    assert en_tr.texts[:3] == ["Pre", "", ""]
    assert en_tr.base[:3] == ["前文", "", ""]
    assert en_tr.ai_initial[:3] == ["", "", ""]
    assert en_tr.ai_initial_base[:3] == ["", "", ""]
    assert 0 in stale_indices(sess.review_cues, en_tr.base, en_tr.texts)

    flags = tc.get("/api/cues/uncertain", headers=AUTH).json()["items"]
    assert len(flags) == 4
    for seg_i in range(3):
        assert flags[seg_i]["status"] == "reviewed"
        assert flags[seg_i]["note"] == "需要一拆三"

    # 整批（含 3 段拆分 + #3 修改）仅占 1 步撤销栈
    assert _run_cli(monkeypatch, tc, ["undo", "--json"]) == 0
    capsys.readouterr()
    reverted = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert len(reverted) == 4
    assert reverted[0]["text"] == "前文"
    assert sess.translations["zh-Hans"].texts[2] == "另一个译"


def test_uncertain_apply_splits_without_zh_preserves_stale(tmp_path, monkeypatch, capsys):
    from core.i18n import stale_indices

    app, tc, _media, cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    sess.translations["zh-Hans"].ai_initial = ["AI0", "AI1", "AI2", "AI3"]
    sess.translations["zh-Hans"].ai_initial_base = ["前文", "聞き取れない", "もう一つ", "後文"]

    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--json"]) == 0
    capsys.readouterr()

    resp = tc.post(
        "/api/cues/uncertain/apply?compact=1",
        headers=AUTH,
        json={
            "items": [
                {
                    "cue_id": cues[1]["id"],
                    "status": "reviewed",
                    "splits": [
                        {"start": 1.2, "end": 1.8, "ja_after": "聞き取"},
                        {"start": 1.8, "end": 2.4, "ja_after": "れない"},
                    ],
                }
            ]
        },
    )
    assert resp.status_code == 200
    zh_tr = sess.translations["zh-Hans"]
    assert zh_tr.texts[1] == "听不清译"
    assert zh_tr.base[1] == "聞き取れない"
    assert zh_tr.texts[2] == ""
    assert zh_tr.base[2] == ""
    assert zh_tr.ai_initial[1:3] == ["", ""]
    assert zh_tr.ai_initial_base[1:3] == ["", ""]
    stale = stale_indices(sess.review_cues, zh_tr.base, zh_tr.texts)
    assert 1 in stale
    assert 2 not in stale


def test_uncertain_apply_splits_validation_rejects_bad_payload(tmp_path, monkeypatch, capsys):
    _app, tc, _media, cues = _setup_app(tmp_path)
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--json"]) == 0
    capsys.readouterr()

    bad_cases = [
        {"cue_id": cues[1]["id"], "splits": [{"start": 1.2, "end": 2.4, "ja_after": "一段"}]},
        {
            "cue_id": cues[1]["id"],
            "splits": [
                {"start": round(1.2 + i * 0.1, 2), "end": round(1.2 + (i + 1) * 0.1, 2), "ja_after": f"段{i}"}
                for i in range(11)
            ],
        },
        {
            "cue_id": cues[1]["id"],
            "ja_after": "混用",
            "splits": [
                {"start": 1.2, "end": 1.8, "ja_after": "A"},
                {"start": 1.8, "end": 2.4, "ja_after": "B"},
            ],
        },
        {
            "cue_id": cues[1]["id"],
            "splits": [
                {"start": 1.2, "end": 1.9, "ja_after": "A"},
                {"start": 1.8, "end": 2.4, "ja_after": "B"},
            ],
        },
        {
            "cue_id": cues[1]["id"],
            "splits": [
                {"start": 1.2, "end": 1.22, "ja_after": "太短"},
                {"start": 1.3, "end": 2.4, "ja_after": "B"},
            ],
        },
        {
            "cue_id": cues[1]["id"],
            "splits": [
                {"start": 1.2, "end": 1.8, "ja_after": "   "},
                {"start": 1.8, "end": 2.4, "ja_after": "B"},
            ],
        },
    ]
    for item in bad_cases:
        resp = tc.post("/api/cues/uncertain/apply?compact=1", headers=AUTH, json={"items": [item]})
        assert resp.status_code == 422

    cur_cues = tc.get("/api/cues", headers=AUTH).json()["cues"]
    assert len(cur_cues) == 4
    assert cur_cues[1]["text"] == "聞き取れない"


def test_uncertain_list_with_context_omits_redundant_uncertain_key(tmp_path, monkeypatch, capsys):
    _app, tc, _media, _cues = _setup_app(tmp_path)
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--json"]) == 0
    capsys.readouterr()

    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--with-context", "1", "--json"]) == 0
    cli_ctx = json.loads(capsys.readouterr().out)
    assert "uncertain" not in cli_ctx
    assert "context_windows" in cli_ctx
    assert "context_before" not in cli_ctx["items"][0]
    assert len(cli_ctx["items"]) == 1

    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--json"]) == 0
    cli_plain = json.loads(capsys.readouterr().out)
    assert "uncertain" in cli_plain

    http_ctx = tc.get("/api/cues/uncertain?with_context=1", headers=AUTH).json()
    assert "uncertain" in http_ctx
    assert "context_windows" in http_ctx
    assert "items" in http_ctx


def test_uncertain_batch_mark_note_unmark_and_undo(tmp_path, monkeypatch, capsys):
    _app, tc, _media, cues = _setup_app(tmp_path)

    # 1) 空列表 / 全无效 ID -> 422
    assert tc.post("/api/cues/uncertain/batch", headers=AUTH, json={"cue_ids": []}).status_code == 422
    assert (
        tc.post("/api/cues/uncertain/batch", headers=AUTH, json={"cue_ids": ["nonexistent"]}).status_code
        == 422
    )

    # 2) 批量打标（含无效 ID 过滤 + 重复去重）
    ids = [cues[0]["id"], cues[2]["id"], "invalid_id", cues[0]["id"]]
    resp = tc.post(
        "/api/cues/uncertain/batch",
        headers=AUTH,
        json={"cue_ids": ids, "on": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["updated"] == 2
    assert body["flagged"] is True
    assert body["cue_ids"] == [cues[0]["id"], cues[2]["id"]]
    assert body["count"] == 2

    # 3) 批量补统一备注（3s 内合并进同一撤销步）
    note_resp = tc.post(
        "/api/cues/uncertain/batch",
        headers=AUTH,
        json={"cue_ids": [cues[0]["id"], cues[2]["id"]], "on": True, "note": "统一待核"},
    )
    assert note_resp.status_code == 200
    notes = {f["id"]: f["note"] for f in note_resp.json()["uncertain"]}
    assert notes[cues[0]["id"]] == "统一待核"
    assert notes[cues[2]["id"]] == "统一待核"

    # 4) 1 步 undo 完全还原到未标记状态
    assert _run_cli(monkeypatch, tc, ["undo", "--json"]) == 0
    capsys.readouterr()
    assert tc.get("/api/cues/uncertain", headers=AUTH).json()["count"] == 0

    # 5) 批量打标后批量取消标记
    assert (
        tc.post(
            "/api/cues/uncertain/batch",
            headers=AUTH,
            json={"cue_ids": [cues[1]["id"], cues[3]["id"]], "on": True, "note": "待听"},
        ).status_code
        == 200
    )
    off_resp = tc.post(
        "/api/cues/uncertain/batch",
        headers=AUTH,
        json={"cue_ids": [cues[1]["id"], cues[3]["id"]], "on": False},
    )
    assert off_resp.status_code == 200
    assert off_resp.json()["flagged"] is False
    assert off_resp.json()["count"] == 0


def test_uncertain_list_include_rules_returns_profile_term_prefs_and_examples(
    tmp_path, monkeypatch, capsys
):
    from core import translation_style as ts

    style_path = tmp_path / "style_memory.json"
    monkeypatch.setattr(ts, "default_path", lambda: style_path)

    ts.upsert_profile({"id": "pf_a", "name": "分组A", "description": "口语自然", "banned_zh": ["禁词X"]}, path=style_path)
    ts.set_active_profile("pf_a", path=style_path)
    ts.upsert_term_pref({"profile": "default", "jp": "先生", "prefer": "默认老师"}, path=style_path)
    ts.upsert_term_pref({"profile": "pf_a", "jp": "聞き取れない", "prefer": "听不清", "avoid": ["听不到"]}, path=style_path)
    ts.upsert_example(
        {"profile": "pf_a", "jp": "聞き取れない", "bad_zh": "听不到", "good_zh": "听不清", "pinned": True},
        path=style_path,
    )

    _app, tc, _media, _cues = _setup_app(tmp_path)
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--json"]) == 0
    capsys.readouterr()

    res = tc.get("/api/cues/uncertain?include_rules=1", headers=AUTH)
    assert res.status_code == 200
    rules = res.json()["style_rules"]
    assert rules["profile_id"] == "pf_a"
    assert rules["profile_name"] == "分组A"
    assert rules["banned_zh"] == ["禁词X"]
    assert "口语自然" in rules["rules"]
    assert [t["jp"] for t in rules["term_prefs"]] == ["聞き取れない"]
    assert rules["term_prefs"][0]["avoid"] == ["听不到"]
    assert len(rules["examples"]) == 1
    assert rules["examples"][0]["good_zh"] == "听不清"

    # Sensitive 模式严格不返回 style_rules 正文
    assert tc.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive"}).status_code == 200
    sens = tc.get("/api/cues/uncertain?include_rules=1", headers=AUTH).json()
    assert sens["redacted"] is True
    assert "style_rules" not in sens


def test_uncertain_list_include_rules_inherit_default(tmp_path, monkeypatch, capsys):
    from core import translation_style as ts

    style_path = tmp_path / "style_memory.json"
    monkeypatch.setattr(ts, "default_path", lambda: style_path)

    ts.upsert_profile(
        {
            "id": "default",
            "name": "通用默认",
            "banned_zh": ["默认禁词", "共享禁词"],
            "forbid_mid_ellipsis": True,
        },
        path=style_path,
    )
    ts.upsert_profile(
        {
            "id": "pf_child",
            "name": "子分组",
            "banned_zh": ["共享禁词", "子禁词"],
            "forbid_mid_ellipsis": False,
            "inherit_default": False,
        },
        path=style_path,
    )
    ts.set_active_profile("pf_child", path=style_path)
    ts.upsert_term_pref({"profile": "default", "jp": "先生", "prefer": "老师"}, path=style_path)
    ts.upsert_term_pref({"profile": "pf_child", "jp": "先輩", "prefer": "前辈"}, path=style_path)

    _app, tc, _media, _cues = _setup_app(tmp_path)
    assert _run_cli(monkeypatch, tc, ["uncertain", "mark", "2", "--on", "--json"]) == 0
    capsys.readouterr()

    # 1. inherit_default=False -> 强隔离，不含 default 禁词、词偏好，且 forbid_mid_ellipsis=False
    res_iso = tc.get("/api/cues/uncertain?include_rules=1", headers=AUTH)
    assert res_iso.status_code == 200
    rules_iso = res_iso.json()["style_rules"]
    assert rules_iso["inherit_default"] is False
    assert rules_iso["forbid_mid_ellipsis"] is False
    assert rules_iso["banned_zh"] == ["共享禁词", "子禁词"]
    assert [t["jp"] for t in rules_iso["term_prefs"]] == ["先輩"]

    # 2. 切换 inherit_default=True -> 自动合并 default 的 banned_zh（去重）、forbid_mid_ellipsis、term_prefs
    ts.upsert_profile({"id": "pf_child", "name": "子分组", "inherit_default": True}, path=style_path)
    res_inh = tc.get("/api/cues/uncertain?include_rules=1", headers=AUTH)
    assert res_inh.status_code == 200
    rules_inh = res_inh.json()["style_rules"]
    assert rules_inh["inherit_default"] is True
    assert rules_inh["forbid_mid_ellipsis"] is True
    assert set(rules_inh["banned_zh"]) == {"默认禁词", "共享禁词", "子禁词"}
    assert len(rules_inh["banned_zh"]) == 3
    assert {t["jp"] for t in rules_inh["term_prefs"]} == {"先生", "先輩"}

    # 3. 本组新增同 jp 覆写规则 -> 仅输出本组规则，不再双发 default 旧规则
    ts.upsert_term_pref(
        {"profile": "pf_child", "jp": "先生", "prefer": "医师", "avoid": ["老师"]},
        path=style_path,
    )
    res_ov = tc.get("/api/cues/uncertain?include_rules=1", headers=AUTH)
    assert res_ov.status_code == 200
    prefs_ov = res_ov.json()["style_rules"]["term_prefs"]
    assert [t["jp"] for t in prefs_ov] == ["先輩", "先生"]
    ov_entry = next(t for t in prefs_ov if t["jp"] == "先生")
    assert ov_entry["prefer"] == "医师"
    assert ov_entry["avoid"] == ["老师"]


def test_uncertain_apply_project_id_mismatch_returns_409(tmp_path, monkeypatch, capsys):
    from tools.kikusub import cmd_uncertain

    app, tc, _media, cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    expected_pid = str(getattr(sess, "project_id", "") or sess.id)
    target_cue = cues[1]

    # 1. GET /api/cues/uncertain 与 CLI uncertain list 均返回非空 project_id（含敏感模式）
    tc.post("/api/cues/uncertain", headers=AUTH, json={"index": 1, "on": True, "note": "核对"})
    http_list = tc.get("/api/cues/uncertain", headers=AUTH).json()
    assert http_list["project_id"] == expected_pid
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--json"]) == 0
    cli_list = json.loads(capsys.readouterr().out)
    assert cli_list["project_id"] == expected_pid

    tc.post("/api/session/mode", headers=AUTH, json={"mode": MODE_SENSITIVE})
    sens_list = tc.get("/api/cues/uncertain", headers=AUTH).json()
    assert sens_list["project_id"] == expected_pid
    tc.post("/api/session/mode", headers=AUTH, json={"mode": "standard"})

    # 2. POST /api/cues/uncertain/apply 传入错误 project_id 返回 HTTP 409 且原字幕/疑难句无损
    bad_resp = tc.post(
        "/api/cues/uncertain/apply",
        headers=CLI_AUTH,
        json={
            "project_id": "proj_other_wrong",
            "items": [{"cue_id": target_cue["id"], "ja_after": "改坏了", "status": "reviewed"}],
        },
    )
    assert bad_resp.status_code == 409
    assert tc.get("/api/cues", headers=AUTH).json()["cues"][1]["text"] == "聞き取れない"
    assert tc.get("/api/cues/uncertain", headers=AUTH).json()["by_status"]["open"] == 1

    # 3. CLI uncertain apply 前置拦截：不触发 auto_checkpoint（零孤儿里程碑）、返回 EXIT_USAGE
    checkpoint_calls = 0

    def _spy_checkpoint(*_args, **_kwargs):
        nonlocal checkpoint_calls
        checkpoint_calls += 1

    monkeypatch.setattr(cmd_uncertain, "auto_checkpoint", _spy_checkpoint)
    bad_file = tmp_path / "bad_apply.json"
    bad_file.write_text(
        json.dumps(
            {
                "project_id": "proj_other_wrong",
                "items": [{"cue_id": target_cue["id"], "ja_after": "改坏了", "status": "reviewed"}],
            }
        ),
        encoding="utf-8",
    )
    rc_bad = _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(bad_file), "--json"])
    assert rc_bad == kikusub.EXIT_USAGE
    assert checkpoint_calls == 0
    assert tc.get("/api/cues", headers=AUTH).json()["cues"][1]["text"] == "聞き取れない"
    capsys.readouterr()

    # 4. 改为正确 project_id 后成功写回
    good_file = tmp_path / "good_apply.json"
    good_file.write_text(
        json.dumps(
            {
                "project_id": expected_pid,
                "items": [{"cue_id": target_cue["id"], "ja_after": "聞き取れた", "status": "reviewed"}],
            }
        ),
        encoding="utf-8",
    )
    rc_good = _run_cli(monkeypatch, tc, ["uncertain", "apply", "--file", str(good_file), "--json"])
    assert rc_good == 0
    assert checkpoint_calls == 1
    assert tc.get("/api/cues", headers=AUTH).json()["cues"][1]["text"] == "聞き取れた"


def test_uncertain_list_context_windows_sparse_dense_empty_and_sensitive(
    tmp_path, monkeypatch, capsys
):
    from server.translation_track import TranslationTrack

    app, tc, _media, _ = _setup_app(tmp_path)
    cues_payload = [
        {"start": float(k), "end": float(k) + 0.8, "text": f"台詞{k + 1}"}
        for k in range(30)
    ]
    cues_res = tc.post("/api/cues", headers=AUTH, json={"cues": cues_payload, "label": "30条"}).json()
    cues30 = cues_res["cues"]
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    sess.translations["zh-Hans"] = TranslationTrack(
        lang="zh-Hans",
        texts=[f"译文{k + 1}" for k in range(30)],
        base=[f"台詞{k + 1}" for k in range(30)],
    )

    # 6. 无命中标旗时 with_context=5 返回 context_windows == []
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--with-context", "5", "--json"]) == 0
    empty_res = json.loads(capsys.readouterr().out)
    assert empty_res["items"] == []
    assert empty_res["context_windows"] == []

    # 打标：密集组 (4, 6) + 稀疏远端 (25)；其中 6 标为 reviewed
    resp = tc.post(
        "/api/cues/uncertain/batch",
        headers=AUTH,
        json={"cue_ids": [cues30[3]["id"], cues30[5]["id"], cues30[24]["id"]], "on": True},
    )
    assert resp.status_code == 200
    assert (
        tc.post(
            "/api/cues/uncertain",
            headers=AUTH,
            json={"index": 5, "on": True, "status": "reviewed"},
        ).status_code
        == 200
    )

    # 1 & 2. 密集合并去重 + 稀疏多窗 + window_index 精确对应
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--with-context", "2", "--json"]) == 0
    all_res = json.loads(capsys.readouterr().out)
    assert len(all_res["context_windows"]) == 2
    w1, w2 = all_res["context_windows"]
    assert (w1["window_index"], w1["from"], w1["to"], w1["flagged_indices"]) == (1, 2, 8, [4, 6])
    assert (w2["window_index"], w2["from"], w2["to"], w2["flagged_indices"]) == (2, 23, 27, [25])
    # 每条字幕在 context_windows 中仅出现 1 次
    seen_i = [c["i"] for w in all_res["context_windows"] for c in w["cues"]]
    assert len(seen_i) == len(set(seen_i))
    by_i_item = {it["i"]: it for it in all_res["items"]}
    assert by_i_item[4]["window_index"] == 1
    assert by_i_item[6]["window_index"] == 1
    assert by_i_item[25]["window_index"] == 2
    assert all("context_before" not in it and "context_after" not in it for it in all_res["items"])

    # 3. --status open 筛选时，同窗内 reviewed 的第 6 句在 cues[] 中 flagged 为 False
    assert (
        _run_cli(monkeypatch, tc, ["uncertain", "list", "--status", "open", "--with-context", "2", "--json"])
        == 0
    )
    open_res = json.loads(capsys.readouterr().out)
    assert open_res["count"] == 2
    assert open_res["by_status"] == {"open": 2, "reviewed": 1, "needs_human": 0}
    assert "uncertain" not in open_res
    assert [it["i"] for it in open_res["items"]] == [4, 25]
    assert open_res["context_windows"][0]["flagged_indices"] == [4]
    cues_w1 = {c["i"]: c for c in open_res["context_windows"][0]["cues"]}
    assert cues_w1[4]["flagged"] is True
    assert cues_w1[6]["flagged"] is False

    # 5. with_context=0 不带 context_windows 与 window_index
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--json"]) == 0
    plain_res = json.loads(capsys.readouterr().out)
    assert "context_windows" not in plain_res
    assert all("window_index" not in it for it in plain_res["items"])

    # 4. 无译文轨时 with_context=2 不崩溃且 translation == ""
    sess.translations.clear()
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--with-context", "2", "--json"]) == 0
    no_tr_res = json.loads(capsys.readouterr().out)
    assert all(c["translation"] == "" for w in no_tr_res["context_windows"] for c in w["cues"])

    # 7. 敏感模式下 HTTP 与 CLI 调用 with_context=5：不含 context_windows、不含 window_index、零正文泄露
    tc.post("/api/session/mode", headers=AUTH, json={"mode": MODE_SENSITIVE})
    http_sens = tc.get("/api/cues/uncertain?with_context=5", headers=AUTH).json()
    assert http_sens["redacted"] is True
    assert "context_windows" not in http_sens
    assert all("window_index" not in it and "text" not in it for it in http_sens["items"])
    assert "台詞" not in json.dumps(http_sens, ensure_ascii=False)

    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--with-context", "5", "--json"]) == 0
    cli_sens = json.loads(capsys.readouterr().out)
    assert cli_sens["redacted"] is True
    assert "context_windows" not in cli_sens
    assert all("window_index" not in it and "text" not in it for it in cli_sens["items"])
    assert "台詞" not in json.dumps(cli_sens, ensure_ascii=False)


def test_uncertain_list_status_filter_excludes_other_statuses_and_omits_redundant_key(
    tmp_path, monkeypatch, capsys
):
    _app, tc, _media, _ = _setup_app(tmp_path)
    cues_payload = [
        {"start": float(k), "end": float(k) + 0.8, "text": f"セリフ{k + 1}"}
        for k in range(5)
    ]
    cues = tc.post("/api/cues", headers=AUTH, json={"cues": cues_payload, "label": "5条"}).json()["cues"]
    assert (
        tc.post(
            "/api/cues/uncertain/batch",
            headers=AUTH,
            json={"cue_ids": [cues[0]["id"], cues[1]["id"], cues[3]["id"]], "on": True},
        ).status_code
        == 200
    )
    assert (
        tc.post(
            "/api/cues/uncertain",
            headers=AUTH,
            json={"index": 1, "on": True, "status": "reviewed"},
        ).status_code
        == 200
    )

    # 1. HTTP GET ?status=open: count == 2, uncertain[] 与 items[] 均不含 reviewed, by_status 全量
    http_open = tc.get("/api/cues/uncertain?status=open", headers=AUTH).json()
    assert http_open["count"] == 2
    assert len(http_open["items"]) == 2
    assert len(http_open["uncertain"]) == 2
    assert all(u.get("status") == "open" for u in http_open["uncertain"])
    assert all(it.get("status") == "open" for it in http_open["items"])
    assert http_open["by_status"] == {"open": 2, "reviewed": 1, "needs_human": 0}

    # 2. CLI uncertain list --status open --json（不带 --with-context）：省略冗余 uncertain 键
    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--status", "open", "--json"]) == 0
    cli_open = json.loads(capsys.readouterr().out)
    assert "uncertain" not in cli_open
    assert cli_open["count"] == 2
    assert len(cli_open["items"]) == 2

    # 3. 非 status 筛选（--from 2 --to 2）：count == 1, by_status 保持全量，CLI 省略 uncertain 键
    http_range = tc.get("/api/cues/uncertain?from=2&to=2", headers=AUTH).json()
    assert http_range["count"] == 1
    assert len(http_range["items"]) == 1
    assert len(http_range["uncertain"]) == 1
    assert http_range["by_status"] == {"open": 2, "reviewed": 1, "needs_human": 0}

    assert _run_cli(monkeypatch, tc, ["uncertain", "list", "--from", "2", "--to", "2", "--json"]) == 0
    cli_range = json.loads(capsys.readouterr().out)
    assert "uncertain" not in cli_range
    assert cli_range["count"] == 1
    assert len(cli_range["items"]) == 1

    # 4. 敏感模式下 ?status=open：redacted is True, count == 2, len(uncertain) == 2 且零正文泄露
    tc.post("/api/session/mode", headers=AUTH, json={"mode": MODE_SENSITIVE})
    http_sens_open = tc.get("/api/cues/uncertain?status=open", headers=AUTH).json()
    assert http_sens_open["redacted"] is True
    assert http_sens_open["count"] == 2
    assert len(http_sens_open["uncertain"]) == 2
    assert "セリフ" not in json.dumps(http_sens_open, ensure_ascii=False)


def test_uncertain_export_clips_smart_channels_auto_and_override(
    tmp_path, monkeypatch, capsys
):
    from core import audio_clip

    _app, tc, _media, _ = _setup_app(tmp_path)
    assert (
        tc.post(
            "/api/cues",
            headers=AUTH,
            json={"cues": [{"start": 1.0, "end": 2.5, "text": "テスト"}], "label": "1条"},
        ).status_code
        == 200
    )
    assert (
        tc.post(
            "/api/cues/uncertain",
            headers=AUTH,
            json={"index": 0, "on": True, "status": "open"},
        ).status_code
        == 200
    )

    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)

    def fake_run(cmd, **_kwargs):
        part = Path(cmd[-1])
        part.write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)

    def _must_not_probe(*_a, **_kw):
        raise AssertionError("probe_clip_stereo_divergence should not be called on explicit override")

    # 0. 默认（未传 --channels）走 mono 仅导出 1 个 _M.mp3 且不调用声道探针
    monkeypatch.setattr(audio_clip, "probe_clip_stereo_divergence", _must_not_probe)
    out0 = tmp_path / "clips_default_mono"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out0), "--json"],
        )
        == 0
    )
    res0 = json.loads(capsys.readouterr().out)
    assert res0["clips"][0]["channel_mode"] == "mono"
    assert len(res0["clips"][0]["files"]) == 1
    assert res0["clips"][0]["files"][0].endswith("_M.mp3")

    # 1. 居中 + 显式 --channels auto -> 仅导出 1 个 _M.mp3 且 channel_mode == "mono"
    monkeypatch.setattr(
        audio_clip,
        "probe_clip_stereo_divergence",
        lambda *_a, **_kw: audio_clip.StereoAnalysis(
            needs_split=False, corr=0.80, db_diff=1.0, panned_ratio=0.0, reason="centered"
        ),
    )
    out1 = tmp_path / "clips_auto_mono"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out1), "--channels", "auto", "--json"],
        )
        == 0
    )
    res1 = json.loads(capsys.readouterr().out)
    assert res1["clips"][0]["channel_mode"] == "mono"
    assert len(res1["clips"][0]["files"]) == 1
    assert res1["clips"][0]["files"][0].endswith("_M.mp3")

    # 2. --channels lr 强制导出 2 个 _L/_R.mp3 且不调用探针
    monkeypatch.setattr(audio_clip, "probe_clip_stereo_divergence", _must_not_probe)
    out2 = tmp_path / "clips_force_lr"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out2), "--channels", "lr", "--json"],
        )
        == 0
    )
    res2 = json.loads(capsys.readouterr().out)
    assert res2["clips"][0]["channel_mode"] == "lr"
    assert len(res2["clips"][0]["files"]) == 2
    assert res2["clips"][0]["files"][0].endswith("_L.mp3")
    assert res2["clips"][0]["files"][1].endswith("_R.mp3")

    # 3. 偏耳 + 显式 --channels auto -> 导出 2 个 _L/_R.mp3 且 channel_mode == "lr"
    monkeypatch.setattr(
        audio_clip,
        "probe_clip_stereo_divergence",
        lambda *_a, **_kw: audio_clip.StereoAnalysis(
            needs_split=True, corr=0.15, db_diff=9.0, panned_ratio=0.8, reason="level_imbalance"
        ),
    )
    out3 = tmp_path / "clips_auto_lr"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out3), "--channels", "auto", "--json"],
        )
        == 0
    )
    res3 = json.loads(capsys.readouterr().out)
    assert res3["clips"][0]["channel_mode"] == "lr"
    assert len(res3["clips"][0]["files"]) == 2

    # 4. --channels mono 强制覆盖导出 1 个 _M.mp3 且不调用探针
    monkeypatch.setattr(audio_clip, "probe_clip_stereo_divergence", _must_not_probe)
    out4 = tmp_path / "clips_force_mono"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out4), "--channels", "mono", "--json"],
        )
        == 0
    )
    res4 = json.loads(capsys.readouterr().out)
    assert res4["clips"][0]["channel_mode"] == "mono"
    assert len(res4["clips"][0]["files"]) == 1
    assert res4["clips"][0]["files"][0].endswith("_M.mp3")

    # 5. 显式 --format wav 切回 WAV
    out5 = tmp_path / "clips_force_wav"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            ["uncertain", "export-clips", "--out", str(out5), "--channels", "mono", "--format", "wav", "--json"],
        )
        == 0
    )
    res5 = json.loads(capsys.readouterr().out)
    assert res5["clips"][0]["files"][0].endswith("_M.wav")


def test_export_windows_pagination_channels_and_sensitive_block(tmp_path, monkeypatch, capsys):
    """kikusub export-windows 分批切窗游标、当窗字幕附带、声道模式与敏感模式 403 硬拦截。"""
    from server.translation_track import TranslationTrack

    app, tc, _media, _cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    session = app.state.sessions.get(sid)
    app.state.media.get(session.media_id).duration = 65.0
    cues_payload = [
        {"start": idx * 10.0 + 1.0, "end": idx * 10.0 + 5.0, "text": f"台詞{idx + 1}"}
        for idx in range(6)
    ]
    assert tc.post("/api/cues", headers=AUTH, json={"cues": cues_payload, "label": "6条"}).status_code == 200
    session.translations["zh-Hans"] = TranslationTrack(
        lang="zh-Hans",
        texts=[f"译文{idx + 1}" for idx in range(6)],
        base=[f"台詞{idx + 1}" for idx in range(6)],
    )

    def _fake_extract(media_path, clip, dest_dir, stem, *, split_lr=True, channel_mode="auto", normalize=True, audio_format="mp3", sample_rate=None):
        dest_dir.mkdir(parents=True, exist_ok=True)
        ext = ".mp3" if audio_format == "mp3" else ".wav"
        if channel_mode == "lr":
            p_l = dest_dir / f"{stem}_L{ext}"
            p_r = dest_dir / f"{stem}_R{ext}"
            p_l.write_bytes(b"ID3" if ext == ".mp3" else b"RIFF")
            p_r.write_bytes(b"ID3" if ext == ".mp3" else b"RIFF")
            return [p_l, p_r]
        if channel_mode == "side":
            p_s = dest_dir / f"{stem}_S{ext}"
            p_s.write_bytes(b"ID3" if ext == ".mp3" else b"RIFF")
            return [p_s]
        p_m = dest_dir / f"{stem}_M{ext}"
        p_m.write_bytes(b"ID3" if ext == ".mp3" else b"RIFF")
        return [p_m]

    monkeypatch.setattr("server.uncertain_ops.extract_wav_variants", _fake_extract)

    out1 = tmp_path / "win_batch1"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            [
                "export-windows",
                "--out",
                str(out1),
                "--from-time",
                "00:00",
                "--window",
                "25",
                "--overlap",
                "0.5",
                "--count",
                "2",
                "--json",
            ],
        )
        == 0
    )
    res1 = json.loads(capsys.readouterr().out)
    assert res1["window_count"] == 2
    assert res1["has_more"] is True
    assert res1["next_from_time"] == 50.0
    assert res1["next_from_tc"] == "00:50"
    assert res1["windows"][0]["channel_mode"] == "mono"
    assert res1["windows"][0]["files"][0].endswith("_M.mp3")
    assert [c["i"] for c in res1["windows"][0]["cues"]] == [1, 2, 3]
    assert [c["i"] for c in res1["windows"][1]["cues"]] == [4, 5]
    assert "translation" in res1["windows"][0]["cues"][0]

    # 第二批从游标 00:50 继续，传 --channels lr 强制双声道
    out2 = tmp_path / "win_batch2"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            [
                "export-windows",
                "--out",
                str(out2),
                "--from-time",
                "00:50",
                "--window",
                "25",
                "--overlap",
                "0.5",
                "--count",
                "3",
                "--channels",
                "lr",
                "--json",
            ],
        )
        == 0
    )
    res2 = json.loads(capsys.readouterr().out)
    assert res2["window_count"] == 1
    assert res2["has_more"] is False
    assert res2["next_from_time"] is None
    assert res2["windows"][0]["channel_mode"] == "lr"
    assert len(res2["windows"][0]["files"]) == 2
    assert res2["windows"][0]["files"][0].endswith("_L.mp3")
    assert [c["i"] for c in res2["windows"][0]["cues"]] == [6]

    # 第三批传 --channels side 侧声道提取
    out3 = tmp_path / "win_batch3"
    assert (
        _run_cli(
            monkeypatch,
            tc,
            [
                "export-windows",
                "--out",
                str(out3),
                "--from-time",
                "00:00",
                "--window",
                "25",
                "--count",
                "1",
                "--channels",
                "side",
                "--json",
            ],
        )
        == 0
    )
    res3 = json.loads(capsys.readouterr().out)
    assert res3["windows"][0]["channel_mode"] == "side"
    assert res3["windows"][0]["files"][0].endswith("_S.mp3")

    # 敏感模式物理 403 拦截
    assert tc.post("/api/session/mode", headers=AUTH, json={"mode": MODE_SENSITIVE}).status_code == 200
    r_sens = tc.post(
        "/api/cues/export-windows",
        headers=CLI_AUTH,
        json={"out_dir": str(tmp_path / "win_sens"), "from_time": 0.0, "count": 1},
    )
    assert r_sens.status_code == 403


def test_cli_vocals_flag_passthrough_and_timeout(tmp_path, monkeypatch, capsys):
    """CLI --vocals 与 --format 透传与 180s 超时校验（三条切片命令）。"""
    recorded: list[tuple[str, dict, float]] = []

    class _SpyClient:
        command = ""

        def post(self, path: str, body: dict | None = None, *, actor_label: str = "", timeout: float = 30.0):
            recorded.append((path, dict(body or {}), float(timeout)))
            if path == "/api/cues/export-windows":
                return {"window_count": 1, "vocals": bool((body or {}).get("vocals")), "vocals_cache_hit": False}
            if path == "/api/cues/uncertain/export-clips":
                return {"window_count": 1, "count": 1, "vocals": bool((body or {}).get("vocals")), "vocals_cache_hit": False}
            return {"path": str(tmp_path / "out.mp3"), "vocals": bool((body or {}).get("vocals")), "vocals_cache_hit": False}

    monkeypatch.setattr(kikusub, "connect", lambda *_a, **_kw: _SpyClient())

    # 1) export-windows --vocals
    assert kikusub.main(["export-windows", "--out", str(tmp_path / "w"), "--vocals", "--json"]) == 0
    capsys.readouterr()
    assert recorded[-1][0] == "/api/cues/export-windows"
    assert recorded[-1][1]["vocals"] is True
    assert recorded[-1][2] == 180.0

    # 2) uncertain export-clips --vocals
    assert kikusub.main(["uncertain", "export-clips", "--out", str(tmp_path / "u"), "--vocals", "--json"]) == 0
    capsys.readouterr()
    assert recorded[-1][0] == "/api/cues/uncertain/export-clips"
    assert recorded[-1][1]["vocals"] is True
    assert recorded[-1][2] == 180.0

    # 3) export audio-clip --vocals --format mp3
    assert (
        kikusub.main(
            ["export", "audio-clip", "--from", "00:10", "--to", "00:25", "--vocals", "--format", "mp3", "--json"]
        )
        == 0
    )
    capsys.readouterr()
    assert recorded[-1][0] == "/api/audio-clip"
    assert recorded[-1][1]["vocals"] is True
    assert recorded[-1][1]["format"] == "mp3"
    assert recorded[-1][2] == 180.0

    # 4) 默认不传 --vocals 时为 False 且维持默认超时
    assert kikusub.main(["export-windows", "--out", str(tmp_path / "w2"), "--json"]) == 0
    capsys.readouterr()
    assert recorded[-1][1]["vocals"] is False
    assert recorded[-1][2] == 120.0


def test_export_windows_attaches_same_source_pending_qa(tmp_path, monkeypatch):
    from core import qa as qa_core
    from core.audit import write_audit_payload
    from server import uncertain_ops

    app, tc, media, _cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)

    # 假装切窗生成文件，专注验证 pending_qa 归集逻辑
    def _fake_extract(src, clip, dest_dir, stem, **_kw):
        p = Path(dest_dir) / f"{stem}.mp3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"mp3")
        return [p]

    monkeypatch.setattr(uncertain_ops, "extract_wav_variants", _fake_extract)

    # 构造主轨字幕，使 ens-offset 被偏移去重滤除
    tc.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 53.0, "end": 54.6, "text": "もっと奥まで来て！"},
            ],
            "label": "init-qa",
        },
    )

    qa_items = [
        {"id": "cov-win1", "kind": "coverage", "start": 10.0, "end": 12.0, "dur": 2.0},
        {"id": "missed-high-edge", "kind": "missed", "start": 24.8, "end": 27.5, "dur": 2.7, "peak": 0.4},
        {"id": "missed-low", "kind": "missed", "start": 15.0, "end": 15.8, "dur": 0.8, "peak": 0.1},
        {
            "id": "ens-clean",
            "kind": "ensemble",
            "start": 30.0,
            "end": 31.5,
            "text": "おいしい、大好き",
            "cues": [{"start": 30.0, "end": 31.5, "text": "おいしい、大好き"}],
        },
        {
            "id": "ens-noisy",
            "kind": "ensemble",
            "start": 35.0,
            "end": 36.5,
            "text": "あーっ、あーっ、あーっ",
            "cues": [{"start": 35.0, "end": 36.5, "text": "あーっ、あーっ、あーっ"}],
        },
        {
            "id": "ens-offset",
            "kind": "ensemble",
            "start": 55.0,
            "end": 56.5,
            "text": "もっと奥まで来て",
            "cues": [{"start": 55.0, "end": 56.5, "text": "もっと奥まで来て"}],
        },
        {"id": "drop-1", "kind": "dropped", "start": 18.0, "end": 19.0, "text": "dropped"},
    ]
    raw_qa = qa_core.make_audit_payload(media.name, qa_items, {}, 1, 0, 1, None, phase="done")
    write_audit_payload(media, raw_qa, project_dir=sess.project_dir or None)
    sess.set_qa_payload(raw_qa, bump=False)

    r = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 0.0, "to_time": 60.0, "window": 25.0, "overlap": 0.5, "count": 3},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["pending_qa_count"] == 3
    w1_ids = [it["id"] for it in data["windows"][0]["pending_qa"]]
    w2_ids = [it["id"] for it in data["windows"][1]["pending_qa"]]
    w3_ids = [it["id"] for it in data["windows"][2]["pending_qa"]]
    # 跨 25.0s 边界的 missed-high-edge 仅归属 w1（24.8 < 25.0），绝不在 w2 重复
    assert w1_ids == ["cov-win1", "missed-high-edge"]
    assert w2_ids == ["ens-clean"]
    assert w3_ids == []

    # 标记 skipped 后立即消失
    r_mark = tc.post(
        "/api/qa/batch",
        headers=AUTH,
        json={"action": "mark", "ids": ["cov-win1"], "status": "skipped", "resolution": "not-speech"},
    )
    assert r_mark.status_code == 200, r_mark.text
    r2 = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 0.0, "to_time": 60.0, "window": 25.0, "overlap": 0.5, "count": 3},
    )
    assert r2.status_code == 200
    assert r2.json()["pending_qa_count"] == 2
    assert [it["id"] for it in r2.json()["windows"][0]["pending_qa"]] == ["missed-high-edge"]

    # detached 会话时 pending_qa 为 []
    sess.review_source = {"kind": "import", "name": "external.srt"}
    r3 = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 0.0, "to_time": 60.0, "window": 25.0, "overlap": 0.5, "count": 3},
    )
    assert r3.status_code == 200
    assert r3.json()["pending_qa_count"] == 0


def test_export_windows_marks_crosses_window_end_only_past_bound(tmp_path, monkeypatch):
    """pending_qa 终点超出本次请求 end_bound 时标记 crosses_window_end=True；等于时不标。"""
    from core import qa as qa_core
    from core.audit import write_audit_payload
    from server import uncertain_ops

    app, tc, media, _cues = _setup_app(tmp_path)
    sid = tc.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sid)
    sess.review_source = {"kind": "transcribe", "name": "asr"}
    app.state.media.get(sess.media_id).duration = 200.0

    def _fake_extract(src, clip, dest_dir, stem, **_kw):
        p = Path(dest_dir) / f"{stem}.mp3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"mp3")
        return [p]

    monkeypatch.setattr(uncertain_ops, "extract_wav_variants", _fake_extract)

    # 单独验证 qa-cross (99.5..101.0) 与 qa-exact (99.0..100.0)，避免互相重叠触发去重
    raw_cross = qa_core.make_audit_payload(
        Path(sess.media_path).name,
        [{"id": "qa-cross", "kind": "coverage", "start": 99.5, "end": 101.0, "text": "cross"}],
        {}, 1, 0, 1, None, phase="done",
    )
    write_audit_payload(Path(sess.media_path), raw_cross, project_dir=sess.project_dir or None)
    sess.set_qa_payload(raw_cross, bump=False)

    r1 = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 75.0, "to_time": 100.0, "window": 25.0, "overlap": 0.5, "count": 1},
    )
    assert r1.status_code == 200, r1.text
    pqa1 = {it["id"]: it for it in r1.json()["windows"][0]["pending_qa"]}
    assert pqa1["qa-cross"].get("crosses_window_end") is True

    r2 = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 100.0, "to_time": 125.0, "window": 25.0, "overlap": 0.5, "count": 1},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["windows"][0]["pending_qa"] == []

    raw_exact = qa_core.make_audit_payload(
        Path(sess.media_path).name,
        [{"id": "qa-exact", "kind": "coverage", "start": 99.0, "end": 100.0, "text": "exact"}],
        {}, 1, 0, 1, None, phase="done",
    )
    write_audit_payload(Path(sess.media_path), raw_exact, project_dir=sess.project_dir or None)
    sess.set_qa_payload(raw_exact, bump=False)

    r3 = tc.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"from_time": 75.0, "to_time": 100.0, "window": 25.0, "overlap": 0.5, "count": 1},
    )
    assert r3.status_code == 200, r3.text
    pqa3 = {it["id"]: it for it in r3.json()["windows"][0]["pending_qa"]}
    assert "crosses_window_end" not in pqa3["qa-exact"]



