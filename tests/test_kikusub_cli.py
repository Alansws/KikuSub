"""`kikusub` CLI 拆分测试（自 test_kikusub_cli.py 按命令族无损迁出）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tools.kikusub import kikusub
from tests.cli_test_helpers import (
    _Handler,
    _assert_auth,
    _cues,
    _runtime,
)

def test_project_json(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/config"): lambda h, b: (
            200,
            {
                "version": "9.9.9",
                "output_dir": str(tmp_path),
                "export_dir": str(tmp_path),
                "engines": [
                    {
                        "key": "qwen",
                        "label": "Qwen3-ASR",
                        "languages": ["ja"],
                        "enabled": True,
                        "installed": True,
                        "reviewable": True,
                        "description": "extra-ignored",
                    }
                ],
            },
        ),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {
                "media": {"id": "m1", "path": str(tmp_path / "episode.mkv"), "duration": 120.0},
                "review_source": {"engine": "AnimeWhisper"},
            },
        ),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("GET", "/api/proposals/status"): lambda h, b: (
            200,
            {"items": [{"kind": "polish", "lang": "", "path": "/x.ai-polish.json"}], "revision": "r1"},
        ),
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(["project", "--json", "--runtime", str(path)])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cues"]["count"] == 2
    assert out["cues"]["digest"] == "d" * 64
    assert out["app"]["version"] == "9.9.9"
    assert out["proposals"][0]["kind"] == "polish"
    assert out["engines"] == [
        {
            "key": "qwen",
            "label": "Qwen3-ASR",
            "languages": ["ja"],
            "enabled": True,
            "installed": True,
            "reviewable": True,
        }
    ]


def test_connect_rejects_dead_pid(tmp_path, capsys, monkeypatch):
    from tools.kikusub import cli_common

    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"port": 1, "token": "t", "pid": 999999, "session_id": "x"}), "utf-8")
    # 只留显式候选：本机若真开着 KikuSub，connect 会按设计回退到运行中的实例，
    # 让这条「旧 pid」断言失效（测试不该依赖用户桌面上有没有开 App）。
    monkeypatch.setattr(kikusub, "runtime_candidates", lambda explicit=None: [path])
    monkeypatch.setattr(cli_common, "runtime_candidates", lambda explicit=None: [path])
    code = kikusub.main(["project", "--runtime", str(path)])
    assert code == 3
    assert "已退出" in capsys.readouterr().err


def test_runtime_candidates_put_explicit_first(tmp_path):
    candidates = kikusub.runtime_candidates(str(tmp_path / "x.json"))
    assert candidates[0] == tmp_path / "x.json"


def test_default_runtime_path_matches_packaged_app(monkeypatch):
    """打包态写入的 runtime.json 必须就是终端默认查找的第一个候选。

    主进程（desktop/main/main.cjs）打包后把 KIKUSUB_OUTPUT_DIR 设为
    `<appData>/KikuSub/outputs`；macOS 的 appData 是 `~/Library/Application Support`。
    这里锁死那条路径与排列顺序：用户直接敲 `kikusub` 时不需要再传 --runtime。
    """
    if sys.platform != "darwin":
        pytest.skip("runtime.json 的打包路径是 macOS 约定")
    monkeypatch.delenv("KIKUSUB_RUNTIME", raising=False)
    packed = (
        Path.home()
        / "Library"
        / "Application Support"
        / "KikuSub"
        / "outputs"
        / "runtime.json"
    )
    candidates = kikusub.runtime_candidates()
    assert packed in candidates
    assert candidates[0] == packed


def test_table_truncates_cjk_by_display_width():
    text = kikusub.table(["文本"], [["很长的中日文文本"]], max_widths=[8])
    assert "…" in text


def test_mode_get_and_set(server, tmp_path, capsys):
    seen = {}

    def get_mode(headers, body):
        _assert_auth(headers)
        return 200, {"mode": "standard", "sensitive": False, "remembered": False}

    def post_mode(headers, body):
        _assert_auth(headers)
        seen["body"] = body
        return 200, {
            "mode": body["mode"],
            "sensitive": body["mode"] == "sensitive",
            "remembered": bool(body.get("remember")),
            "workspace_revision": 4,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): get_mode,
        ("POST", "/api/session/mode"): post_mode,
    }
    path = _runtime(tmp_path, server)
    assert kikusub.main(["mode", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "standard"

    assert kikusub.main(["mode", "sensitive", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "sensitive"
    assert out["sensitive"] is True
    assert seen["body"] == {"mode": "sensitive", "remember": True}

    assert kikusub.main(["mode", "standard", "--no-remember", "--runtime", str(path)]) == 0
    assert seen["body"] == {"mode": "standard", "remember": False}
    assert "常规模式" in capsys.readouterr().out


def test_checkpoint_undo_redo_and_history(server, tmp_path, capsys):
    calls: list[tuple[str, dict | None]] = []

    def post_checkpoint(headers, body):
        _assert_auth(headers)
        calls.append(("checkpoint", body))
        return 200, {
            "count": 12,
            "can_undo": True,
            "can_redo": False,
            "undo_label": body["label"],
            "redo_label": "",
        }

    def post_undo(headers, body):
        _assert_auth(headers)
        calls.append(("undo", body))
        return 200, {
            "undone": "批改前备份",
            "count": 12,
            "can_undo": False,
            "can_redo": True,
            "undo_label": "",
            "redo_label": "批改前备份",
        }

    def post_redo(headers, body):
        _assert_auth(headers)
        calls.append(("redo", body))
        return 200, {
            "redone": "批改前备份",
            "count": 12,
            "can_undo": True,
            "can_redo": False,
            "undo_label": "批改前备份",
            "redo_label": "",
        }

    def get_history(headers, body):
        _assert_auth(headers)
        return 200, {
            "cursor": 1,
            "can_undo": True,
            "can_redo": False,
            "items": [
                {"id": 0, "label": "起始状态", "at": 1.0, "state": "past", "cue_count": 12},
                {"id": 1, "label": "批改前备份", "at": 2.0, "state": "current", "cue_count": 12},
            ],
        }

    def post_jump(headers, body):
        _assert_auth(headers)
        calls.append(("jump", body))
        return 200, {"index": body["index"], "label": "起始状态", "count": 12, "can_undo": False, "can_redo": True}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/history/checkpoint"): post_checkpoint,
        ("POST", "/api/cues/undo"): post_undo,
        ("POST", "/api/cues/redo"): post_redo,
        ("GET", "/api/cues/history"): get_history,
        ("POST", "/api/cues/history/jump"): post_jump,
    }
    path = _runtime(tmp_path, server)

    assert kikusub.main(["checkpoint", "批改前备份", "--json", "--runtime", str(path)]) == 0
    cp = json.loads(capsys.readouterr().out)
    assert cp["label"] == "批改前备份"
    assert cp["can_undo"] is True

    assert kikusub.main(["undo", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["undone"] == "批改前备份"

    assert kikusub.main(["redo", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["redone"] == "批改前备份"

    assert kikusub.main(["history", "--json", "--runtime", str(path)]) == 0
    hist = json.loads(capsys.readouterr().out)
    assert hist["total"] == 2
    assert hist["items"][1]["state"] == "current"

    assert kikusub.main(["history", "--jump", "0", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["jumped_to"] == 0
    assert ("jump", {"index": 0}) in calls


def test_auto_checkpoint_helper_respects_enabled_flag(server, tmp_path):
    hit = {"count": 0, "body": None}

    def post_cp(headers, body):
        _assert_auth(headers)
        hit["count"] += 1
        hit["body"] = body
        return 200, {"item": {"id": "ms_1", "title": body.get("title", "")}, "count": 1}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/cues/milestones"): post_cp,
    }
    client = kikusub.connect(str(_runtime(tmp_path, server)))
    assert kikusub.auto_checkpoint(client, "不记录", enabled=False) is None
    assert hit["count"] == 0
    snap = kikusub.auto_checkpoint(client, "前置保护", enabled=True)
    assert snap is not None and snap["item"]["id"] == "ms_1"
    assert hit["count"] == 1
    assert hit["body"]["kind"] == "auto"
    assert hit["body"]["silent_timeline"] is True


def test_open_imports_binds_and_redacts_sensitive_bookmark(server, tmp_path, capsys):
    seen: list[tuple[str, dict]] = []
    media_file = tmp_path / "episode01.mp4"
    media_file.write_bytes(b"fake")

    def post_media(headers, body):
        _assert_auth(headers)
        seen.append(("media", body))
        return 200, {
            "id": "m-42",
            "name": "episode01.mp4",
            "path": body["path"],
            "duration": 1425.0,
        }

    def post_open(headers, body):
        _assert_auth(headers)
        seen.append(("open", body))
        return 200, {
            "id": "prj_test00000001",
            "project_id": "prj_test00000001",
            "media": {
                "id": "m-42",
                "name": "episode01.mp4",
                "path": str(media_file.resolve()),
                "duration": 1425.0,
            },
            "workspace": {"cues": 12},
            "review_cleared": True,
            "alt_review": {"has": True, "count": 120, "engine": "qwen"},
            "bookmark": {"time": 32.5, "cue_index": 5, "text": "秘密台词不应该泄露"},
            "mode": "sensitive",
            "sensitive": True,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/projects/open"): post_open,
    }
    rt = _runtime(tmp_path, server)

    code = kikusub.main(["open", str(media_file), "--json", "--runtime", str(rt)])
    assert code == 0
    raw_out = capsys.readouterr().out
    assert "秘密台词不应该泄露" not in raw_out
    out = json.loads(raw_out)
    assert out["project_id"] == "prj_test00000001"
    assert out["media"]["id"] == "m-42"
    assert out["review_cleared"] is True
    assert out["mode"] == "sensitive"
    assert out["redacted"] is True
    assert "text" not in out["bookmark"]
    assert out["bookmark"]["char_count"] == len("秘密台词不应该泄露")
    assert seen[0] == ("open", {"path": str(media_file.resolve()), "focus_gui": False})

    # 人类可读输出
    assert kikusub.main(["open", str(media_file), "--runtime", str(rt)]) == 0
    txt = capsys.readouterr().out
    assert "episode01.mp4" in txt
    assert "敏感零泄露隔离" in txt
    assert "秘密台词不应该泄露" not in txt


def test_chapters_list_and_set(server, tmp_path, capsys):
    store = {
        "marks": [
            {"id": "c1", "start": 0.0, "end": 90.0, "title": "OP"},
            {"id": "c2", "start": 90.0, "end": None, "title": "A Part"},
        ]
    }
    posted: list[dict] = []

    def get_chapters(headers, body):
        _assert_auth(headers)
        return 200, {
            "marks": store["marks"],
            "chapters": [
                {"start": 0.0, "end": 90.0, "start_ms": 0, "end_ms": 90000, "title": "OP"},
                {"start": 90.0, "end": 600.0, "start_ms": 90000, "end_ms": 600000, "title": "A Part"},
            ],
            "count": len(store["marks"]),
            "duration": 600.0,
            "media_path": "/tmp/ep.mp4",
        }

    def post_chapters(headers, body):
        _assert_auth(headers)
        posted.append(body)
        store["marks"] = body["marks"]
        return 200, {
            "marks": store["marks"],
            "chapters": [],
            "count": len(store["marks"]),
            "duration": 600.0,
            "media_path": "/tmp/ep.mp4",
            "can_undo": True,
            "can_redo": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/chapters"): get_chapters,
        ("POST", "/api/chapters"): post_chapters,
    }
    rt = _runtime(tmp_path, server)

    out_file = tmp_path / "chapters_dump.json"
    assert kikusub.main(["chapters", "list", "--out", str(out_file), "--json", "--runtime", str(rt)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 2
    assert listed["marks"][0]["title"] == "OP"
    assert out_file.exists()
    dumped = json.loads(out_file.read_text("utf-8"))
    assert len(dumped["marks"]) == 2

    # 文本列表
    assert kikusub.main(["chapters", "list", "--runtime", str(rt)]) == 0
    txt = capsys.readouterr().out
    assert "OP" in txt and "时刻点" in txt

    # 从 JSON 文件整表保存
    new_file = tmp_path / "chapters_new.json"
    new_file.write_text(
        json.dumps([{"start": 0, "end": 120, "title": "第一章"}, {"start": 120, "title": "第二章"}]),
        "utf-8",
    )
    assert (
        kikusub.main(
            ["chapters", "set", "--file", str(new_file), "--label", "导入章节", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    saved = json.loads(capsys.readouterr().out)
    assert saved["count"] == 2
    assert saved["can_undo"] is True
    assert posted[0]["label"] == "导入章节"
    assert posted[0]["marks"][1]["end"] is None


def test_glossary_standard_and_sensitive_file_isolation(server, tmp_path, capsys):
    state = {
        "sensitive": False,
        "entries": [{"src": "ミカサ", "dst": "三笠", "note": "人名"}],
    }

    def get_mode(headers, body):
        return 200, {
            "mode": "sensitive" if state["sensitive"] else "standard",
            "sensitive": state["sensitive"],
        }

    def get_glossary(headers, body):
        _assert_auth(headers)
        return 200, {
            "entries": list(state["entries"]),
            "count": len(state["entries"]),
            "media_path": "/tmp/ep.mp4",
        }

    def post_glossary(headers, body):
        _assert_auth(headers)
        state["entries"] = list(body.get("entries") or [])
        return 200, {
            "entries": list(state["entries"]),
            "count": len(state["entries"]),
            "media_path": "/tmp/ep.mp4",
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): get_mode,
        ("GET", "/api/glossary"): get_glossary,
        ("POST", "/api/glossary"): post_glossary,
    }
    rt = _runtime(tmp_path, server)

    # 常规模式：list & add
    assert kikusub.main(["glossary", "list", "--json", "--runtime", str(rt)]) == 0
    g1 = json.loads(capsys.readouterr().out)
    assert g1["count"] == 1 and g1["entries"][0]["dst"] == "三笠"

    assert kikusub.main(["glossary", "add", "エレン", "艾伦", "--note", "主角", "--json", "--runtime", str(rt)]) == 0
    g2 = json.loads(capsys.readouterr().out)
    assert g2["count"] == 2 and g2["added"] is True

    # 敏感模式：写入含敏感词的词表文件 → stdout 零回显；list --out 导出到文件且 stdout 零回显；add 被禁止
    state["sensitive"] = True
    secret_term = "極秘ワードXYZ"
    secret_dst = "绝密译词XYZ"
    in_file = tmp_path / "secret_glossary.json"
    in_file.write_text(
        json.dumps({"entries": [{"src": secret_term, "dst": secret_dst, "note": "内部"}]}, ensure_ascii=False),
        "utf-8",
    )
    assert kikusub.main(["glossary", "set", "--file", str(in_file), "--json", "--runtime", str(rt)]) == 0
    set_out = capsys.readouterr().out
    assert secret_term not in set_out and secret_dst not in set_out
    parsed_set = json.loads(set_out)
    assert parsed_set["count"] == 1 and parsed_set["redacted"] is True
    assert "entries" not in parsed_set

    export_file = tmp_path / "exported_glossary.json"
    assert (
        kikusub.main(["glossary", "list", "--out", str(export_file), "--json", "--runtime", str(rt)])
        == 0
    )
    list_out = capsys.readouterr().out
    assert secret_term not in list_out and secret_dst not in list_out
    parsed_list = json.loads(list_out)
    assert parsed_list["count"] == 1 and parsed_list["redacted"] is True
    assert parsed_list["out_file"] == str(export_file.resolve())
    # 本地文件里完整保存了词表供本机脚本使用
    file_data = json.loads(export_file.read_text("utf-8"))
    assert file_data["entries"][0]["src"] == secret_term

    # 敏感模式下禁止命令行明文 add
    assert kikusub.main(["glossary", "add", "a", "b", "--runtime", str(rt)]) == 2
    assert "敏感隔离模式" in capsys.readouterr().err

