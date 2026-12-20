"""Phase 5（Step 5.4）：模拟第四次真实长片端到端回归验收（真实 HTTP 服务 + 真实 kikusub CLI）。

覆盖 Step 5.4 全部 5 项 CLI/服务端验收清单（第 6 项无窗口明暗主题截图由 tools/shots/verify_agent_cockpit.mjs 覆核）：
  1. 在含「章节一 291 条已译（draft 来源恢复）」的会话上锁定 `scope set --chapter "章节二"`；
  2. 执行双引擎无 Demucs 转写（`--engine qwen --dual whisper --chapter "章节二" --apply replace_range`），
     核对两引擎均走 `vad_backend=whisperseg`、`separate_vocals=False`，`qa list` 不再 `detached`，
     且 `qa adopt --chapter "章节二" --skip-noisy` 精准采纳章节二 B 轨补漏；
  3. 执行多轮 `retry --apply` 局部补漏，核对 `outputs/` 目录零碎片 SRT/`.missed.json` 文件残留；
  4. 故意裸调 `local-llm translate --all`（无增量/无范围强制覆写）验证被 409 硬护栏拦截；
     带 `--chapter "章节二"` 执行 `local-llm polish` 与 `local-llm translate --only-missing --only-stale`，
     验证章节一 291 条原文与译文逐字节零改动，且批次数仅覆盖章节二；
  5. 核对 `handoff list --chapter "章节二"` 只返回章节二交接项，不含章节一旧记录。
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

import uvicorn  # noqa: E402

from core import ai_client, ai_local_batch, ai_local_model, audit, handoff as handoff_store, memory  # noqa: E402
from core.chapters import ChapterMark  # noqa: E402
from core.pipeline import TranscribeResult  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobManager  # noqa: E402
from server.sessions import TranslationTrack  # noqa: E402
from tools.kikusub import kikusub as cli  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run_cli(runtime_path: Path, argv: list[str], capsys) -> tuple[int, str, str]:
    capsys.readouterr()
    code = cli.main(["--runtime", str(runtime_path), *argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_phase5_end_to_end_fourth_round_acceptance(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    monkeypatch.setattr(memory, "dual_memory_error", lambda: None)

    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "engine": "qwen",
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-local-e2e",
            }
        ),
        encoding="utf-8",
    )

    recorded_requests: list[dict] = []

    def fake_runner(request, *, on_progress=None, cancel_event=None, output_dir=None):
        eng = str(getattr(request, "engine_key", "") or "")
        s0 = float(getattr(request, "start_s", 0.0) or 0.0)
        s1 = float(getattr(request, "end_s", s0 + 10.0) or (s0 + 10.0))
        is_alt = bool(getattr(request, "alt_review", False))
        persist = bool(getattr(request, "persist_files", True))
        sep = bool(getattr(request, "separate_vocals", False))
        qcfg = getattr(request, "qwen_config", None)
        wcfg = getattr(request, "whisper_config", None)
        recorded_requests.append(
            {
                "engine": eng,
                "start_s": s0,
                "end_s": s1,
                "alt_review": is_alt,
                "persist_files": persist,
                "separate_vocals": sep,
                "qwen_vad": getattr(qcfg, "vad_backend", None) if qcfg else None,
                "whisper_vad": getattr(wcfg, "vad_backend", None) if wcfg else None,
            }
        )
        if on_progress:
            on_progress(0.5, "正在识别第 10/20 段")
        # 正式章节二双引擎转写：主稿 Qwen 产 18 条，副稿 Whisper 多产 3 条干净补漏 + 1 条纯拟声
        if s1 - s0 > 100.0:
            if not is_alt:
                cues = [
                    SubtitleCue(6655.0 + i * 20.0, 6658.0 + i * 20.0, f"第二章原文_{i + 1}")
                    for i in range(18)
                ]
            else:
                cues = [
                    SubtitleCue(6655.0 + i * 20.0, 6658.0 + i * 20.0, f"第二章原文_{i + 1}")
                    for i in range(18)
                ] + [
                    SubtitleCue(7100.0, 7102.5, "それは本当ですか"),
                    SubtitleCue(7120.0, 7122.5, "もう少し待ってください"),
                    SubtitleCue(7140.0, 7142.5, "大丈夫ですよ"),
                    SubtitleCue(7160.0, 7161.2, "んっ…あぁっ"),
                ]
        else:
            # 短选区 retry 补漏
            cues = [SubtitleCue(s0 + 0.2, min(s1 - 0.1, s0 + 1.8), "ちゃんと聞こえましたよ")]

        out_path = Path(output_dir or tmp_path) / f"DASS-657-U.{eng}.srt"
        if persist and output_dir is not None and not is_alt:
            out_path.write_text(
                "1\n01:50:55,000 --> 01:50:58,000\n第二章原文_1\n", encoding="utf-8"
            )
        qa_payload = (
            audit.make_audit_payload(
                "DASS-657-U.mp4",
                [],
                {},
                len(cues),
                engine=eng,
                phase="done",
            )
            if bool(getattr(request, "write_audit", False))
            else ""
        )
        return TranscribeResult(
            cues=cues,
            out_path=out_path,
            out_filename=out_path.name,
            elapsed=0.05,
            char_count=sum(len(c.text) for c in cues),
            interrupted=False,
            report_text="",
            audit_payload=qa_payload,
            pending_qa=0,
            status_summary="ok",
            final_progress="done",
            preview="",
        )

    app = create_app(
        ServerConfig(
            token="e2e-token",
            output_dir=tmp_path,
            settings_path=settings_path,
        )
    )
    app.state.jobs = JobManager(output_dir=tmp_path, runner=fake_runner)

    # 准备测试媒体与「章节一 291 条已译（draft 来源）」的初始会话
    media = tmp_path / "DASS-657-U.mp4"
    media.write_bytes(b"fake-dass-video")
    info = app.state.media.register(media)
    session = app.state.sessions.get("e2e-session-1")
    session.media_id = info.id
    session.media_path = str(media)
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=9000.0)
    session.set_chapters(
        [
            ChapterMark(id="ch-1", start=4854.0, end=6638.0, title="章节一"),
            ChapterMark(id="ch-2", start=6652.0, end=8322.0, title="章节二"),
        ],
        label="设置双章",
        duration=9000.0,
    )

    ch1_cues = [
        SubtitleCue(4855.0 + i * 5.0, 4857.0 + i * 5.0, f"CH1_SRC_{i + 1}")
        for i in range(291)
    ]
    ch1_tr = [f"第一章译文_{i + 1}" for i in range(291)]
    ch1_base = [c.text for c in ch1_cues]
    session.replace_review(
        ch1_cues,
        label="恢复自动草稿",
        source={"kind": "draft", "name": "DASS-657-U.autosave_draft.srt", "at": time.time()},
        record=False,
    )
    session.set_translation(
        TranslationTrack(lang="zh-Hans", texts=list(ch1_tr), base=list(ch1_base), entry="local-batch"),
        label="恢复章节一译文",
    )

    # 预置章节一的 2 条历史人耳交接记录，验证章节二不会被污染
    handoff_store.add_handoff(
        tmp_path,
        str(media),
        start=5064.0,
        end=5080.0,
        reason="章节一旧耳语",
        tried_attempts=[{"summary": "whisper+silero"}],
    )
    handoff_store.add_handoff(
        tmp_path,
        str(media),
        start=5218.0,
        end=5233.0,
        reason="章节一旧气声",
        tried_attempts=[{"summary": "threshold=0.05"}],
    )

    # Mock 本地 LM Studio 模型与推理，严格记录送入的条号集合
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda url, model="": {
            "available": True,
            "loaded": True,
            "model": model or "qwen3-local-e2e",
            "context_length": 4096,
            "max_context_length": 32768,
            "vision": False,
        },
    )
    monkeypatch.setattr(
        ai_local_batch,
        "ensure_local_context",
        lambda *_a, **_kw: {"checked": True, "reloaded": False, "context_length": 4096},
    )

    polish_seen_indices: list[int] = []
    translate_seen_indices: list[int] = []

    def fake_chat_json(cfg, system, user_msg, **kwargs):
        body = json.loads(user_msg)
        items = body.get("items") or []
        if "翻译员" in system:
            for row in items:
                translate_seen_indices.append(int(row["i"]))
            return {"items": [[int(row["i"]), f"第二章译文_{row['i']}"] for row in items]}
        for row in items:
            polish_seen_indices.append(int(row["i"]))
        # 仅修改第一条送入的章节二台词，验证稀疏修改与章节一零碰触
        first_row = items[0]
        src_text = first_row.get("a") or first_row.get("text") or first_row.get("t") or ""
        return {"edits": [{"i": int(first_row["i"]), "t": f"{src_text}！", "n": "补标点"}]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat_json)

    # 启动真实本地 uvicorn 服务 + runtime.json
    port = _free_port()
    runtime_path = tmp_path / "runtime.json"
    runtime_path.write_text(
        json.dumps(
            {
                "port": port,
                "token": "e2e-token",
                "pid": os.getpid(),
                "session_id": session.id,
            }
        ),
        encoding="utf-8",
    )

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10.0
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    assert server.started, "uvicorn test server failed to start"

    try:
        # 1) 锁定作用域到「章节二」
        code, out, err = _run_cli(
            runtime_path, ["scope", "set", "--chapter", "章节二", "--json"], capsys
        )
        assert code == 0, err
        scope_res = json.loads(out)
        assert scope_res["active_scope"]["label"] == "章节二"
        assert scope_res["active_scope"]["start_tc"] == "01:50:52"
        assert scope_res["active_scope"]["end_tc"] == "02:18:42"

        # 2) 双引擎无 Demucs 转写章节二（Qwen+WhisperSeg + Whisper+WhisperSeg）
        code, out, err = _run_cli(
            runtime_path,
            [
                "transcribe",
                "--engine",
                "qwen",
                "--dual",
                "whisper",
                "--chapter",
                "章节二",
                "--apply",
                "replace_range",
                "--json",
            ],
            capsys,
        )
        assert code == 0, err
        tr_res = json.loads(out)
        assert tr_res["dual"] is True
        assert tr_res["separate"] is None
        assert tr_res["start_tc"] == "01:50:52"
        assert tr_res["end_tc"] == "02:18:42"
        # 核对默认走 WhisperSeg 且未触发 Demucs
        assert len(recorded_requests) == 2
        assert recorded_requests[0]["engine"] == "qwen"
        assert recorded_requests[0]["qwen_vad"] == "whisperseg"
        assert recorded_requests[0]["separate_vocals"] is False
        assert recorded_requests[1]["engine"] == "whisper"
        assert recorded_requests[1]["whisper_vad"] == "whisperseg"
        assert recorded_requests[1]["separate_vocals"] is False

        # 核对 qa list 不再 detached，且 qa adopt --chapter "章节二" --skip-noisy 正常工作
        code, out, err = _run_cli(
            runtime_path, ["qa", "list", "--chapter", "章节二", "--json"], capsys
        )
        assert code == 0, err
        qa_res = json.loads(out)
        assert not qa_res.get("detached")
        assert len(qa_res.get("items") or []) >= 3
        assert (qa_res.get("counts") or {}).get("by_kind", {}).get("ensemble", 0) >= 3

        code, out, err = _run_cli(
            runtime_path,
            ["qa", "adopt", "--chapter", "章节二", "--skip-noisy", "--json"],
            capsys,
        )
        assert code == 0, err
        adopt_res = json.loads(out)
        assert adopt_res["adopted"] == 3

        # 3) 多轮 retry --apply 补漏，核对 outputs/ 目录零碎片文件残留
        before_files = {p.name for p in tmp_path.iterdir() if p.is_file()}
        for t0, t1 in [(7300.0, 7303.0), (7400.0, 7403.0), (7500.0, 7503.0)]:
            code, out, err = _run_cli(
                runtime_path,
                [
                    "retry",
                    "--from",
                    str(t0),
                    "--to",
                    str(t1),
                    "--engine",
                    "whisper",
                    "--apply",
                    "--json",
                ],
                capsys,
            )
            assert code == 0, err
            r_res = json.loads(out)
            assert r_res["applied"] is True
            assert r_res["start_tc"] and r_res["end_tc"]
        after_files = {p.name for p in tmp_path.iterdir() if p.is_file()}
        new_files = after_files - before_files
        assert not [f for f in new_files if f.endswith(".srt") or f.endswith(".missed.json")], (
            f"retry 残留碎片文件：{new_files}"
        )

        # 4) 故意裸调 local-llm translate --all（不带增量/不带 --force-overwrite）→ 409 硬护栏拦截
        code, out, err = _run_cli(
            runtime_path,
            [
                "local-llm",
                "translate",
                "--all",
                "--lang",
                "zh-Hans",
                "--apply",
                "--no-save",
                "--json",
            ],
            capsys,
        )
        assert code != 0
        assert "409" in err or "已拦截" in err

        # 带 --chapter "章节二" 执行润色与增量翻译，验证章节一 291 条逐字节零改动
        code, out, err = _run_cli(
            runtime_path,
            [
                "local-llm",
                "polish",
                "--chapter",
                "章节二",
                "--batch-size",
                "12",
                "--dual",
                "--apply",
                "--no-save",
                "--json",
            ],
            capsys,
        )
        assert code == 0, err
        pol_res = json.loads(out)
        assert pol_res["applied"] is True
        assert min(polish_seen_indices) == 292
        assert pol_res["batch_count"] == 2  # 章节二共 24 条 → 2 批（绝不跑 676 条）

        code, out, err = _run_cli(
            runtime_path,
            [
                "local-llm",
                "translate",
                "--chapter",
                "章节二",
                "--lang",
                "zh-Hans",
                "--only-missing",
                "--only-stale",
                "--batch-size",
                "12",
                "--apply",
                "--no-save",
                "--json",
            ],
            capsys,
        )
        assert code == 0, err
        tr_llm_res = json.loads(out)
        assert tr_llm_res["applied"] is True
        assert min(translate_seen_indices) == 292
        assert tr_llm_res["batch_count"] == 2

        # 严格逐字节校验章节一 291 条原文与译文零改动！
        assert [c.text for c in session.review_cues[:291]] == [c.text for c in ch1_cues]
        track = session.translations["zh-Hans"]
        assert track.texts[:291] == ch1_tr
        assert track.base[:291] == ch1_base
        # 章节二全部 24 条已完整译出
        ch2_count = len(session.review_cues) - 291
        assert ch2_count == 24
        assert all(t.strip() for t in track.texts[291:])

        # 5) 登记章节二的人耳交接项，核对 handoff list --chapter "章节二" 仅含本章项
        code, out, err = _run_cli(
            runtime_path,
            [
                "handoff",
                "add",
                "--from",
                "1:58:10",
                "--to",
                "1:58:16",
                "--reason",
                "章节二极轻耳语",
                "--tried",
                "whisper+silero",
                "--skip-ear",
                "--json",
            ],
            capsys,
        )
        assert code == 0, err

        code, out, err = _run_cli(
            runtime_path,
            ["handoff", "list", "--chapter", "章节二", "--json"],
            capsys,
        )
        assert code == 0, err
        hf_res = json.loads(out)
        assert hf_res["total_all"] == 3
        assert hf_res["shown"] == 1
        assert len(hf_res["items"]) == 1
        assert hf_res["items"][0]["chapter_title"] == "章节二"
        assert hf_res["items"][0]["start"] >= 6652.0

        # 附加核对：workspace/status 时间线与作用域均完整可见，零正文泄露
        code, out, err = _run_cli(runtime_path, ["status", "--json"], capsys)
        assert code == 0, err
        st = json.loads(out)["workspace"]
        assert st["active_scope"]["label"] == "章节二"
        assert len(st["agent_timeline"]) >= 5
        assert "第二章原文_1" not in json.dumps(st["agent_timeline"], ensure_ascii=False)
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
