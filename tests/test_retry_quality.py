"""第四轮 Phase 2 Step 2.3：retry_quality 长音喘息/拉伸幻觉门控与服务端单趟 reject_noisy 回归测试。"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from core import retry_quality
from core.subtitles import SubtitleCue


def test_elongated_breaths_are_detected_as_noisy_sfx():
    """修复 len(part)==1 -> len(base)==1 漏洞：すー…/はー…/ふー…/あー…/うー…/んー… 全部拦截。"""
    for line in ("すー…", "はー…", "ふー…", "ふーっ…", "あー…", "うー…", "んー…", "はぁっ…", "すぅっ…", "スー…"):
        assert retry_quality.is_sfx_text(line) is True, line
        res = retry_quality.assess_retry_cues([{"text": line}])
        assert res["quality_flag"] == "noisy_sfx", (line, res)

    batch_448_450 = retry_quality.assess_retry_cues(
        [
            {"start": 9029.152, "end": 9031.0, "text": "すー…"},
            {"start": 9031.5, "end": 9033.2, "text": "はー…"},
            {"start": 9033.8, "end": 9036.0, "text": "すー…"},
        ]
    )
    assert batch_448_450["sfx_moan_count"] == 3
    assert batch_448_450["quality_flag"] == "noisy_sfx"


def test_fifty_percent_noise_threshold_and_stretched_hallucination():
    """回归 #409-412、#422-423 与单条 5s 拉伸幻觉，同时不误杀真实短句。"""
    # #409-412: 我が / 輪…(5s) / すぅ… / すぅ… -> noise_ratio = 0.50 -> noisy_sfx
    batch_409_412 = retry_quality.assess_retry_cues(
        [
            {"start": 8808.952, "end": 8810.0, "text": "我が"},
            {"start": 8810.5, "end": 8815.5, "text": "輪…"},
            {"start": 8816.0, "end": 8817.0, "text": "すぅ…"},
            {"start": 8818.0, "end": 8819.0, "text": "すぅ…"},
        ]
    )
    assert batch_409_412["sfx_moan_count"] == 2
    assert batch_409_412["stretched_hallucination_count"] == 1
    assert batch_409_412["sfx_moan_ratio"] == 0.5
    assert batch_409_412["quality_flag"] == "noisy_sfx"

    # #422-423: けどね… / んっ… -> noise_ratio = 0.50 -> noisy_sfx
    batch_422_423 = retry_quality.assess_retry_cues(
        [
            {"start": 8862.712, "end": 8863.5, "text": "けどね…"},
            {"start": 8865.0, "end": 8867.45, "text": "んっ…"},
        ]
    )
    assert batch_422_423["quality_flag"] == "noisy_sfx"

    # 单条 <=2 字拉伸 >=2.5s 幻觉 -> weak
    stretched_only = retry_quality.assess_retry_cues(
        [{"start": 100.0, "end": 105.0, "text": "輪…"}]
    )
    assert stretched_only["stretched_hallucination_count"] == 1
    assert stretched_only["quality_flag"] == "weak"

    # 真实短句与全假名正常词（いいよ… / おおきい / ダメ… / 変態…）绝不误杀
    for text in ("いいよ…", "おおきいね", "ここだよ", "変態…", "ダメ…", "なに?", "7"):
        res = retry_quality.assess_retry_cues([{"start": 1.0, "end": 2.2, "text": text}])
        assert res["quality_flag"] == "clean", (text, res)


def test_filter_noisy_cues_drops_sfx_and_stretched_keeps_dialogue():
    cues = [
        SubtitleCue(10.0, 11.0, "すー…"),
        SubtitleCue(12.0, 17.0, "輪…"),
        SubtitleCue(18.0, 19.6, "本当に聞こえてるよ"),
        SubtitleCue(20.0, 21.0, "……"),
    ]
    kept, dropped = retry_quality.filter_noisy_cues(cues)
    assert dropped == 3
    assert [c.text for c in kept] == ["本当に聞こえてるよ"]


def test_assess_retry_cues_garble_and_illegal_onset():
    empty_res = retry_quality.assess_retry_cues([])
    assert empty_res["quality_flag"] == "empty"
    assert empty_res["garble_count"] == 0
    assert empty_res["illegal_onset_count"] == 0

    repeat_res = retry_quality.assess_retry_cues([{"start": 1.0, "end": 2.5, "text": "さみみみみ"}])
    assert repeat_res["quality_flag"] == "weak"
    assert repeat_res["garble_count"] == 1

    corrupt_res = retry_quality.assess_retry_cues([{"start": 1.0, "end": 2.5, "text": "壊れ\ufffd文字"}])
    assert corrupt_res["quality_flag"] == "weak"
    assert corrupt_res["garble_count"] == 1

    onset_single = retry_quality.assess_retry_cues([{"start": 1.0, "end": 2.5, "text": "っという間に"}])
    assert onset_single["quality_flag"] == "weak"
    assert onset_single["illegal_onset_count"] == 1

    onset_partial = retry_quality.assess_retry_cues(
        [
            {"start": 1.0, "end": 2.0, "text": "今日は晴れです"},
            {"start": 2.1, "end": 3.0, "text": "を歩いて帰った"},
        ]
    )
    assert onset_partial["quality_flag"] == "clean"
    assert onset_partial["illegal_onset_count"] == 1


def test_q4_oral_pu_repeat_and_nasal_whimper_intercepted_without_false_positives():
    """Q4-S1：ちゅぷぷっ / チュププッ 与 くぅん… / くーん / ふぅん 被拦，实词不受伤。"""
    for noisy in (
        "ちゅぷぷっ",
        "ちゅぷぷぷっ",
        "チュププッ",
        "ぢゅぷぷっ",
        "くぅん…",
        "くぅんっ…",
        "くーん…",
        "クゥン…",
        "ふぅん…",
    ):
        assert retry_quality.is_sfx_text(noisy) is True, noisy
        res = retry_quality.assess_retry_cues([{"start": 521.0, "end": 522.2, "text": noisy}])
        assert res["quality_flag"] == "noisy_sfx", (noisy, res)

    kept, dropped = retry_quality.filter_noisy_cues(
        [
            SubtitleCue(521.5, 522.4, "くぅん…"),
            SubtitleCue(635.0, 636.0, "ちゅぷぷっ"),
            SubtitleCue(637.0, 638.5, "くん、こっち見て"),
            SubtitleCue(639.0, 640.5, "くぅんって鳴いたの"),
            SubtitleCue(641.0, 642.5, "ふーん、そうなんだ"),
        ]
    )
    assert dropped == 2
    assert [c.text for c in kept] == [
        "くん、こっち見て",
        "くぅんって鳴いたの",
        "ふーん、そうなんだ",
    ]


def test_server_single_pass_reject_noisy_and_cli_no_double_inference(
    tmp_path: Path, capsys, monkeypatch
):
    """验证服务端单趟 reject_noisy / drop_noisy_cues，且 CLI retry --apply --reject-noisy 只跑 1 遍 ASR。"""
    pytest.importorskip("fastapi")
    import uvicorn

    from core.pipeline import TranscribeResult
    from server import app as server_app
    from server.app import create_app
    from server.config import ServerConfig
    from server.jobs import JobManager
    from tools.kikusub import kikusub

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)

    runner_calls: list[dict] = []
    next_cues: list[SubtitleCue] = []

    class _CountingRunner:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            runner_calls.append(
                {
                    "engine": request.engine_key,
                    "start": request.start_s,
                    "end": request.end_s,
                }
            )
            out = tmp_path / "retry.srt"
            out.write_text("", encoding="utf-8")
            return TranscribeResult(
                cues=list(next_cues),
                out_path=out,
                out_filename=out.name,
                elapsed=0.05,
                char_count=sum(len(c.text) for c in next_cues),
                interrupted=False,
                report_text="",
                audit_payload="{}",
                pending_qa=0,
                status_summary="ok",
                final_progress="ok",
                preview="",
                table=[],
            )

    token = "rq-token"
    sid = "rq-session"
    app = create_app(ServerConfig(token=token, output_dir=tmp_path))
    app.state.jobs = JobManager(tmp_path, runner=_CountingRunner())
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video")
    info = app.state.media.register(media)
    session = app.state.sessions.get(sid)
    session.media_id = info.id
    session.media_path = str(info.path)
    session.replace_review([SubtitleCue(1.0, 2.5, "最初の台詞")], label="初始")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if srv.started:
                break
            time.sleep(0.05)

        rt = tmp_path / "runtime.json"
        rt.write_text(
            json.dumps(
                {
                    "app": "KikuSub",
                    "port": port,
                    "token": token,
                    "pid": os.getpid(),
                    "session_id": sid,
                }
            ),
            "utf-8",
        )

        # 1) 噪声结果：--apply --reject-noisy 只调用 1 次 ASR，自动退化为 dry_run 不写回
        next_cues[:] = [
            SubtitleCue(10.0, 11.2, "すー…"),
            SubtitleCue(11.5, 13.0, "はー…"),
        ]
        rev_before = session.workspace_revision
        code = kikusub.main(
            [
                "retry",
                "--from",
                "10",
                "--to",
                "14",
                "--engine",
                "whisper",
                "--apply",
                "--reject-noisy",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        assert code == 0
        out1 = json.loads(capsys.readouterr().out)
        assert len(runner_calls) == 1
        assert out1["applied"] is False
        assert out1["apply_mode"] == "dry_run"
        assert out1["rejected_reason"] == "noisy_sfx"
        assert len(session.review_cues) == 1
        assert session.workspace_revision == rev_before

        # 2) 干净结果：--apply --reject-noisy 也只调用 1 次 ASR（彻底消除双次推理！）且直接落盘
        next_cues[:] = [SubtitleCue(10.2, 12.6, "ちゃんと聞こえてるよ")]
        code = kikusub.main(
            [
                "retry",
                "--from",
                "10",
                "--to",
                "14",
                "--engine",
                "whisper",
                "--apply",
                "--reject-noisy",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        assert code == 0
        out2 = json.loads(capsys.readouterr().out)
        assert len(runner_calls) == 2  # 累计 2 次（上次 1 次 + 本次 1 次），绝不是 3 次
        assert out2["applied"] is True
        assert out2["apply_mode"] == "replace_range"
        assert "rejected_reason" not in out2
        assert [c.text for c in session.review_cues] == ["最初の台詞", "ちゃんと聞こえてるよ"]

        # 3) --drop-noisy：混杂纯喘息 + 真台词时，筛掉纯喘息后干净写入
        next_cues[:] = [
            SubtitleCue(20.0, 21.0, "すー…"),
            SubtitleCue(21.2, 23.0, "もう一回言って"),
        ]
        code = kikusub.main(
            [
                "retry",
                "--from",
                "20",
                "--to",
                "24",
                "--engine",
                "whisper",
                "--apply",
                "--reject-noisy",
                "--drop-noisy",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        assert code == 0
        out3 = json.loads(capsys.readouterr().out)
        assert len(runner_calls) == 3
        assert out3["applied"] is True
        assert out3["dropped_noisy"] == 1
        assert [c.text for c in session.review_cues] == [
            "最初の台詞",
            "ちゃんと聞こえてるよ",
            "もう一回言って",
        ]
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


def test_water_sfx_tokens_and_auto_adopt_two_char_kana_gate():
    """验证新增水声词根与 is_auto_adoptable_ensemble() 门禁（不破坏 assess_retry_cues 原契约）。"""
    for water_sfx in (
        "ぐぅっ、ぐぷっ、ぐぽっ、ぐっぽぐぽっ!",
        "くぽっ…",
        "ちゅぽっ、じゅるるるるっ、",
        "くちゅくちゅっ、ぴちゅぴっ、",
    ):
        assert retry_quality.is_sfx_text(water_sfx) is True, water_sfx
        res = retry_quality.assess_retry_cues([{"start": 10.0, "end": 11.2, "text": water_sfx}])
        assert res["quality_flag"] == "noisy_sfx", (water_sfx, res)
        assert retry_quality.is_auto_adoptable_ensemble([{"text": water_sfx}]) is False

    # 实词不被误伤（assess_retry_cues 契约不变）
    for real_word in ("責めて…", "もっと見せて…", "こっちまでおいでよ"):
        assert retry_quality.is_sfx_text(real_word) is False, real_word
        assert retry_quality.is_auto_adoptable_ensemble([{"text": real_word}]) is True, real_word
    assert retry_quality.is_sfx_text("きちゃう…") is False
    assert retry_quality.assess_retry_cues([{"text": "きちゃう…"}])["quality_flag"] == "clean"
    assert retry_quality.is_sfx_text("くそ…") is False
    assert retry_quality.assess_retry_cues([{"text": "くそ…"}])["quality_flag"] == "clean"

    # 单条 <=6 字纯假名碎片（如 どう、きちゃう…、すーのくせに、）与非法词首截断碎片在 auto-adopt 门禁被拦下，
    # 但 assess_retry_cues 原契约不变
    assert retry_quality.assess_retry_cues([{"text": "ダメ…"}])["quality_flag"] == "clean"
    assert retry_quality.assess_retry_cues([{"text": "いいよ…"}])["quality_flag"] == "clean"
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "どう"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "ダメ…"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "これか…"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "きちゃう…"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "すーのくせに、"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "っわかる…"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "ッわかる…"}]) is False
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "を教えて"}]) is False
    # 含汉字/数字的单条短句（且非非法词首）正常放行
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "5"}]) is True
    assert retry_quality.is_auto_adoptable_ensemble([{"text": "変態…"}]) is True


def test_chained_oral_sfx_flagged_as_noisy_sfx():
    for sfx in (
        "んじゅるっじゅるるるるるっぐぷっぐぽっぐっぽぐっぽぐぽぐぽっ!",
        "ぺろっじゅるっ",
        "れろれろぐっぽぐぽっ",
    ):
        assert retry_quality.is_sfx_text(sfx) is True, sfx
        res = retry_quality.assess_retry_cues([{"start": 1.0, "end": 2.5, "text": sfx}])
        assert res["quality_flag"] == "noisy_sfx", (sfx, res)
