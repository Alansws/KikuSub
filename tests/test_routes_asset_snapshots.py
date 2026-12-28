"""全局资产快照路由（`server.routes_asset_snapshots`）与 CLI `kikusub backup` 测试。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import asset_snapshots as snaps  # noqa: E402
from core import glossary, lexicon, lexicon_history, prompts  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from tools.kikusub import cli_common, cmd_backup, cmd_parser, cmd_registry  # noqa: E402

TOKEN = "test-token-asset-snapshots"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "translation_style.json"))
    monkeypatch.setenv(snaps.ENV_SNAPSHOTS_DIR, str(tmp_path / "asset_snapshots"))
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    client = TestClient(create_app(cfg))
    return client, tmp_path, cfg


def test_routes_auth_and_validation(env):
    client, _tmp, _cfg = env
    assert client.get("/api/assets/snapshots").status_code == 401
    assert client.get("/api/assets/snapshots?domain=bad", headers=_headers()).status_code == 422
    assert client.post("/api/assets/snapshots/bad/snap_1/restore", headers=_headers()).status_code == 422
    assert client.delete("/api/assets/snapshots/lexicon/missing", headers=_headers()).status_code == 404
    assert client.post("/api/assets/snapshots/lexicon/missing/restore", headers=_headers()).status_code == 404


def test_routes_create_all_list_restore_and_delete(env):
    client, tmp_path, cfg = env

    lex_path = lexicon.default_path()
    lex_path.write_text(
        json.dumps({"version": 1, "cards": [{"id": "c1", "term": "テスト"}], "fillers": {"extra": [], "muted": []}}),
        encoding="utf-8",
    )
    prompts.save_library({"templates": [{"id": "t1", "name": "默认", "content": "{{SRT}}", "category": "translate"}]}, path=tmp_path / "prompts.json")
    glossary.save_global_glossary(cfg.output_dir, [{"canonical": "高橋", "target": "高桥"}])

    # domain=all 手动打点
    r = client.post("/api/assets/snapshots", headers=_headers(), json={"domain": "all", "label": "批量前"})
    assert r.status_code == 200
    created = r.json()["created"]
    assert {item["domain"] for item in created} == {"lexicon", "prompts", "glossary_global"}

    # 压一条内存 undo 栈，修改词库
    lexicon_history.push(lex_path, {"cards": []}, "dummy")
    assert lexicon_history.state(lex_path)["can_undo"] is True
    lex_path.write_text(
        json.dumps({"version": 1, "cards": [{"id": "c1", "term": "テスト"}, {"id": "c2", "term": "追加"}], "fillers": {"extra": [], "muted": []}}),
        encoding="utf-8",
    )

    # 通过 latest 恢复
    rr = client.post("/api/assets/snapshots/lexicon/latest/restore", headers=_headers())
    assert rr.status_code == 200
    body = rr.json()
    assert body["ok"] is True
    assert body["pre_restore_id"] is not None
    # 恢复后清空旧内存 undo 栈，且不触发二次 auto 快照
    assert lexicon_history.state(lex_path)["can_undo"] is False
    lex_snaps = client.get("/api/assets/snapshots?domain=lexicon", headers=_headers()).json()["items"]
    assert all(item["source"] != "auto" for item in lex_snaps)

    # 删除刚才创建的 pre_restore 快照
    dr = client.delete(f"/api/assets/snapshots/lexicon/{body['pre_restore_id']}", headers=_headers())
    assert dr.status_code == 200
    assert dr.json()["deleted"] == body["pre_restore_id"]


def test_cli_parser_and_cmd_backup_safety(capsys):
    # 构造包含全部 cmd_* 的最小 cmds 字典
    dummy_cmds: dict = {}
    for mod in cmd_registry.CMD_MODULES:
        for attr in dir(mod):
            if attr.startswith("cmd_"):
                dummy_cmds[attr] = getattr(mod, attr)
    dummy_cmds["cmd_backup"] = cmd_backup.cmd_backup
    # 补齐 build_parser 可能引用的其它名字
    parser = cmd_parser.build_parser(
        _DefaultDict(dummy_cmds),
        lambda s: float(s),
        60.0,
        lambda *a, **kw: None,
    )

    args_list = parser.parse_args(["backup", "list", "--domain", "lexicon", "--limit", "10", "--json"])
    assert args_list.backup_action == "list"
    assert args_list.domain == "lexicon"
    assert args_list.limit == 10
    assert args_list.json is True

    args_create = parser.parse_args(["backup", "create", "--domain", "all", "--label", "前基线", "--json"])
    assert args_create.backup_action == "create"
    assert args_create.label == "前基线"

    args_restore = parser.parse_args(["backup", "restore", "lexicon", "latest"])
    assert args_restore.backup_action == "restore"
    assert args_restore.yes is False

    mock_client = MagicMock()
    # 未传 --yes 拒绝恢复/删除
    with pytest.raises(cli_common.CliError):
        cmd_backup.cmd_backup(mock_client, args_restore)

    args_del_no_yes = parser.parse_args(["backup", "delete", "lexicon", "snap_1"])
    with pytest.raises(cli_common.CliError):
        cmd_backup.cmd_backup(mock_client, args_del_no_yes)

    # 传入 --yes 与 --json 正常调用 client(client, args) 签名
    mock_client.post.return_value = {"ok": True, "domain": "lexicon", "restored_id": "snap_1", "pre_restore_id": "snap_2"}
    args_restore_yes = argparse.Namespace(backup_action="restore", domain="lexicon", snapshot_id="latest", yes=True, json=True)
    out = cmd_backup.cmd_backup(mock_client, args_restore_yes)
    assert out["ok"] is True
    mock_client.post.assert_called_once_with("/api/assets/snapshots/lexicon/latest/restore", {})
    assert json.loads(capsys.readouterr().out)["restored_id"] == "snap_1"


class _DefaultDict(dict):
    def __missing__(self, key):
        return lambda *a, **kw: None


def test_route_restore_succeeds_when_live_lexicon_is_corrupted(env):
    client, _tmp_path, _cfg = env
    lex_path = lexicon.default_path()
    lex_path.write_text(
        json.dumps({"version": 1, "cards": [{"id": "c1", "term": "テスト"}], "fillers": {"extra": [], "muted": []}}),
        encoding="utf-8",
    )
    created = client.post("/api/assets/snapshots", headers=_headers(), json={"domain": "lexicon", "label": "基线"})
    assert created.status_code == 200

    # 写坏现网词库文件后通过路由恢复（走 apply_fn）
    lex_path.write_text("{corrupted lexicon", encoding="utf-8")
    rr = client.post("/api/assets/snapshots/lexicon/latest/restore", headers=_headers())
    assert rr.status_code == 200
    body = rr.json()
    assert body["ok"] is True
    assert body["pre_restore_id"] is None
    restored = json.loads(lex_path.read_text(encoding="utf-8"))
    assert [c["id"] for c in restored["cards"]] == ["c1"]
