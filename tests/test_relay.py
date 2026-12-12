"""Step 3.5：人工外带中转接力（core/relay.py + /api/ai/relay/* + kikusub relay export/import）。"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core import relay
from core.chapters import ChapterMark
from core.subtitles import SubtitleCue

REPO_ROOT = Path(__file__).resolve().parent.parent


def _cues() -> list[SubtitleCue]:
    return [
        SubtitleCue(0.5, 1.8, "秘密セリフ一"),
        SubtitleCue(2.0, 3.4, "秘密セリフ二"),
        SubtitleCue(10.0, 11.5, "秘密セリフ三"),
        SubtitleCue(12.0, 13.6, "秘密セリフ四"),
    ]


# --------------------------------------------------------------------------- core/relay 纯内核


def test_relay_export_by_chapters_and_import_discards_tampered_timestamps(tmp_path: Path):
    cues = _cues()
    chapters = [
        ChapterMark(id="c1", start=0.0, end=5.0, title="序章"),
        ChapterMark(id="c2", start=9.0, end=20.0, title="本篇"),
    ]
    out_dir = tmp_path / "relay_pkg"
    meta = relay.export_relay_bundle(
        out_dir,
        cues,
        kind="translate",
        lang="zh-Hans",
        glossary=[{"src": "秘密", "dst": "机密"}],
        chapters=chapters,
        by_chapters=True,
        batch_size=10,
    )
    assert meta["batch_count"] == 2
    assert meta["batches"][0]["label"] == "序章"
    assert meta["batches"][0]["from"] == 1 and meta["batches"][0]["to"] == 2
    assert meta["batches"][1]["label"] == "本篇"
    assert meta["batches"][1]["from"] == 3 and meta["batches"][1]["to"] == 4
    # 返回元数据绝不包含敏感台词正文
    assert "秘密セリフ" not in json.dumps(meta, ensure_ascii=False)
    assert (out_dir / "manifest.json").exists()
    assert (out_dir / "batch-01-input.txt").exists()
    assert (out_dir / "batch-01-output.txt").read_text("utf-8") == ""
    assert "秘密" in (out_dir / "batch-01-input.txt").read_text("utf-8")

    # 模拟用户在外部平台填回结果（故意包 markdown 围栏并篡改时间码验证 D-1 免疫）
    (out_dir / "batch-01-output.txt").write_text(
        "```srt\n"
        "1\n00:09:59,000 --> 00:09:59,900\n机密台词一\n\n"
        "2\n00:09:59,950 --> 00:10:00,500\n机密台词二\n"
        "```\n",
        encoding="utf-8",
    )
    (out_dir / "batch-02-output.txt").write_text(
        "3\n00:00:10,000 --> 00:00:11,500\n机密台词三\n\n"
        "4\n00:00:12,000 --> 00:00:13,600\n机密台词四\n",
        encoding="utf-8",
    )

    proposal, warnings, imp_meta = relay.import_relay_bundle(out_dir, cues)
    assert imp_meta["changed"] == 4
    assert [it["after"] for it in proposal["items"]] == [
        "机密台词一",
        "机密台词二",
        "机密台词三",
        "机密台词四",
    ]
    # 篡改时间码触发漂移提醒，但提案里零时间码（D-1）
    assert any("时间戳" in w for w in warnings)
    assert all("start" not in it and "end" not in it for it in proposal["items"])


def test_relay_import_blocks_swapped_batch_numbers_and_409_stale_digest(tmp_path: Path):
    cues = _cues()
    out_dir = tmp_path / "relay_err"
    relay.export_relay_bundle(out_dir, cues, kind="polish", batch_size=2)

    # 故意把第 2 批序号 #3–#4 粘贴进第 1 批文件 → 422 拦截
    (out_dir / "batch-01-output.txt").write_text(
        "3\n00:00:00,500 --> 00:00:01,800\n改一\n\n4\n00:00:02,000 --> 00:00:03,400\n改二\n",
        encoding="utf-8",
    )
    (out_dir / "batch-02-output.txt").write_text(
        "3\n00:00:10,000 --> 00:00:11,500\n改三\n\n4\n00:00:12,000 --> 00:00:13,600\n改四\n",
        encoding="utf-8",
    )
    with pytest.raises(relay.RelayError) as info:
        relay.import_relay_bundle(out_dir, cues)
    assert info.value.status == 422
    assert "序号不匹配" in str(info.value)

    # 修改原字幕后尝试导入 → 409 过期拦截
    mutated = [SubtitleCue(c.start, c.end, c.text + "!") for c in cues]
    with pytest.raises(relay.RelayError) as stale:
        relay.import_relay_bundle(out_dir, mutated)
    assert stale.value.status == 409


def test_core_relay_boundary_clean_import():
    code = (
        "import sys, core.relay\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


# --------------------------------------------------------------------------- 端到端 CLI + FastAPI


pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import uvicorn  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from tools.kikusub import kikusub  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_relay_cli_end_to_end_export_import_apply_undo_and_409(tmp_path: Path, capsys, monkeypatch):
    from server import app as server_app

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)
    token = "relay-cli-token"
    app = create_app(
        ServerConfig(
            token=token,
            output_dir=tmp_path / "out",
            settings_path=tmp_path / "settings.json",
        )
    )
    media = tmp_path / "secret_ep.mp4"
    media.write_bytes(b"video")
    rec = app.state.media.register(media)
    session = app.state.sessions.get("relay-session")
    session.media_id = rec.id
    session.media_path = str(media)
    session.sync_mode(media_path=str(media), output_dir=tmp_path / "out", restore=False)
    session.set_mode("sensitive", remember=False)
    orig_cues = _cues()
    session.replace_review(orig_cues, label="初始字幕")

    port = _free_port()
    srv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", log_config=None)
    )
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while not srv.started and time.time() < deadline:
        time.sleep(0.02)

    rt = tmp_path / "runtime.json"
    rt.write_text(
        json.dumps(
            {
                "port": port,
                "token": token,
                "session_id": session.id,
                "pid": 1 if sys.platform == "win32" else __import__("os").getpid(),
                "api_version": "1",
            }
        ),
        encoding="utf-8",
    )

    try:
        # 1) 翻译中转：导出 → 填回 → 导入应用 → 一步撤回
        tr_dir = tmp_path / "relay_tr"
        assert (
            kikusub.main(
                [
                    "relay",
                    "export",
                    "--kind",
                    "translate",
                    "--lang",
                    "zh-Hans",
                    "--batch-size",
                    "2",
                    "--out",
                    str(tr_dir),
                    "--runtime",
                    str(rt),
                ]
            )
            == 0
        )
        out_exp = capsys.readouterr().out
        assert "秘密セリフ" not in out_exp
        assert "共 2 批" in out_exp

        (tr_dir / "batch-01-output.txt").write_text(
            "1\n00:00:00,500 --> 00:00:01,800\n译文一\n\n2\n00:00:02,000 --> 00:00:03,400\n译文二\n",
            encoding="utf-8",
        )
        (tr_dir / "batch-02-output.txt").write_text(
            "3\n00:00:10,000 --> 00:00:11,500\n译文三\n\n4\n00:00:12,000 --> 00:00:13,600\n译文四\n",
            encoding="utf-8",
        )
        assert (
            kikusub.main(["relay", "import", "--dir", str(tr_dir), "--apply", "--json", "--runtime", str(rt)])
            == 0
        )
        out_imp = capsys.readouterr().out
        assert "秘密セリフ" not in out_imp
        assert "译文一" not in out_imp
        imp_data = json.loads(out_imp)
        assert imp_data["applied"] is True
        assert imp_data["applied_changed"] == 4
        assert session.translations["zh-Hans"].texts == ["译文一", "译文二", "译文三", "译文四"]
        # 一步 undo 恢复译文轨为空
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert "zh-Hans" not in session.translations

        # 2) 润色中转：导出 → 填回 → 导入应用 → 一步撤回 → 改稿后再次导入触发 409 拦截
        pol_dir = tmp_path / "relay_pol"
        assert (
            kikusub.main(
                [
                    "relay",
                    "export",
                    "--kind",
                    "polish",
                    "--batch-size",
                    "4",
                    "--out",
                    str(pol_dir),
                    "--json",
                    "--runtime",
                    str(rt),
                ]
            )
            == 0
        )
        out_pol_exp = capsys.readouterr().out
        assert "秘密セリフ" not in out_pol_exp
        (pol_dir / "batch-01-output.txt").write_text(
            "1\n00:00:99,000 --> 00:01:00,000\n润色一\n\n"
            "2\n00:00:02,000 --> 00:00:03,400\n润色二\n\n"
            "3\n00:00:10,000 --> 00:00:11,500\n润色三\n\n"
            "4\n00:00:12,000 --> 00:00:13,600\n润色四\n",
            encoding="utf-8",
        )
        assert (
            kikusub.main(["relay", "import", "--dir", str(pol_dir), "--apply", "--json", "--runtime", str(rt)])
            == 0
        )
        out_pol_imp = capsys.readouterr().out
        assert "润色一" not in out_pol_imp
        assert [c.text for c in session.review_cues] == ["润色一", "润色二", "润色三", "润色四"]
        # 时间轴零篡改（D-1）
        assert [(c.start, c.end) for c in session.review_cues] == [(c.start, c.end) for c in orig_cues]

        # 一步 undo 恢复原稿
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert [c.text for c in session.review_cues] == [c.text for c in orig_cues]

        # 外部改了一句原文后，旧中转包再导入必须 409 拦截且零修改
        session.update_cue(0, orig_cues[0].start, orig_cues[0].end, "改过的首句", label="手工改首句")
        rc = kikusub.main(["relay", "import", "--dir", str(pol_dir), "--apply", "--runtime", str(rt)])
        assert rc == 2
        err = capsys.readouterr().err
        assert "digest" in err or "源指纹" in err
        assert session.review_cues[0].text == "改过的首句"
    finally:
        srv.should_exit = True
        thread.join(timeout=5)
