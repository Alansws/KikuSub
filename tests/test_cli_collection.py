from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tools.kikusub import cmd_cues, kikusub


def _build_parser():
    return kikusub.build_parser()


def test_collection_parser_and_create_payload(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f1 = tmp_path / "1.wav"
    f2 = tmp_path / "2.wav"
    f1.write_bytes(b"RIFF")
    f2.write_bytes(b"RIFF")

    parser = _build_parser()
    args = parser.parse_args(
        [
            "collection",
            "create",
            "--name",
            "RJ01589730",
            "--root-dir",
            str(tmp_path),
            "--new-style-profile",
            "RJ01589730",
            "--inherit-default",
            str(f1),
            str(f2),
            "--json",
        ]
    )
    client = MagicMock()
    client.post.return_value = {
        "collection": {"collection_id": "col_123", "name": "RJ01589730"},
        "created_count": 2,
        "members": [{"project_id": "prj_1"}, {"project_id": "prj_2"}],
    }
    res = args.func(client, args)
    assert res["created_count"] == 2
    client.post.assert_called_once()
    endpoint, payload = client.post.call_args.args
    assert endpoint == "/api/collections"
    assert payload["name"] == "RJ01589730"
    assert payload["create_style_profile"] == {
        "name": "RJ01589730",
        "inherit_default": True,
    }
    assert payload["media_paths"] == [str(f1.resolve()), str(f2.resolve())]
    out = json.loads(capsys.readouterr().out)
    assert out["collection"]["collection_id"] == "col_123"


def test_collection_add_remove_and_project_list_filter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f3 = tmp_path / "3.wav"
    f3.write_bytes(b"RIFF")
    parser = _build_parser()
    client = MagicMock()

    # collection add
    args_add = parser.parse_args(["collection", "add", "col_1", str(f3), "--json"])
    client.post.return_value = {"added_count": 1, "collection": {"collection_id": "col_1"}}
    args_add.func(client, args_add)
    assert client.post.call_args.args[0] == "/api/collections/col_1/members"
    assert json.loads(capsys.readouterr().out)["added_count"] == 1

    # collection remove
    args_rem = parser.parse_args(["collection", "remove", "col_1", "prj_3", "--json"])
    client.delete.return_value = {"ok": True}
    args_rem.func(client, args_rem)
    client.delete.assert_called_with("/api/collections/col_1/members/prj_3")
    capsys.readouterr()

    # project list --collection
    args_plist = parser.parse_args(["project", "list", "--collection", "col_1", "--json"])
    client.get.return_value = {"items": [], "count": 0, "total": 0}
    cmd_cues.cmd_project(client, args_plist)
    assert "collection_id=col_1" in client.get.call_args.args[0]
