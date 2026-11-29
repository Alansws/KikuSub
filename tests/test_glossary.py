"""项目级专名词表（core.glossary + /api/glossary + 提示词注入）测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_client, ai_polish, ai_translate, glossary  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "test-token-glossary"


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(cfg))


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_glossary_normalize_dedupe_and_roundtrip(tmp_path: Path):
    m1 = tmp_path / "ep01.mp4"
    m2 = tmp_path / "ep02.mp4"
    m1.write_bytes(b"ep1")
    m2.write_bytes(b"ep2")

    glossary.save_glossary(
        tmp_path,
        m1,
        [
            {"src": "千尋", "dst": "千寻", "note": "女主"},
            {"src": "", "dst": "ignored"},
            {"src": "千尋", "dst": "荻野千寻", "note": "全名"},
            {"src": "ハク", "dst": "白龙"},
        ],
    )
    loaded1 = glossary.load_glossary(tmp_path, m1)
    assert [e.to_dict() for e in loaded1] == [
        {"src": "千尋", "dst": "荻野千寻", "note": "全名"},
        {"src": "ハク", "dst": "白龙", "note": ""},
    ]
    assert glossary.load_glossary(tmp_path, m2) == []


def test_parse_bulk_text_and_merge():
    parsed = glossary.parse_bulk_text(
        """
        # 注释行
        千尋 -> 千寻 | 主角
        ハク = 白龙
        湯婆婆：汤婆婆
        カオナシ\t无脸男\t配角
        """
    )
    assert [(e.src, e.dst, e.note) for e in parsed] == [
        ("千尋", "千寻", "主角"),
        ("ハク", "白龙", ""),
        ("湯婆婆", "汤婆婆", ""),
        ("カオナシ", "无脸男", "配角"),
    ]

    merged = glossary.merge_glossaries(
        [{"src": "千尋", "dst": "荻野千寻"}],
        [{"src": "千尋", "dst": "千寻"}, {"src": "ハク", "dst": "白龙"}],
    )
    assert merged == [
        {"src": "千尋", "dst": "荻野千寻"},
        {"src": "ハク", "dst": "白龙"},
    ]


def test_format_prompt_block():
    assert glossary.format_prompt_block([], kind="translate") == ""
    block_tr = glossary.format_prompt_block([{"src": "ハク", "dst": "白龙", "note": "男主"}], kind="translate")
    assert "【专名词表（译文必须严格统一）】" in block_tr
    assert "- ハク → 白龙（男主）" in block_tr

    block_pol = glossary.format_prompt_block([{"src": "きおう", "dst": "気圧"}], kind="polish")
    assert "【专名词表（人名与术语必须按以下写法统一）】" in block_pol
    assert "- きおう → 気圧" in block_pol


def test_polish_prompt_and_translate_user_glossary():
    chunk = ai_polish.Chunk(index=1, start=0, end=1)
    no_gl = json.loads(ai_polish.build_user_prompt(["テスト"], chunk, 0))
    assert "glossary" not in no_gl

    with_gl = json.loads(
        ai_polish.build_user_prompt(["テスト"], chunk, 0, glossary=[{"src": "a", "dst": "b"}])
    )
    assert with_gl["glossary"] == [{"src": "a", "dst": "b"}]

    cfg = ai_client.AiConfig(base_url="http://localhost", model="mock", api_key="k")
    captured: list[dict] = []

    def fake_chat(_cfg, _sys, user, cancel=None):
        captured.append(json.loads(user))
        return {"items": [{"i": 1, "text": "白龙你好", "note": ""}]}

    with patch("core.ai_client.chat_json", side_effect=fake_chat):
        proposal, warnings, gl = ai_translate.run_translate(
            ["ハクこんにちは"],
            cfg,
            dst_lang="zh-Hans",
            chunk_cues=50,
            user_glossary=[{"src": "ハク", "dst": "白龙"}],
        )
    assert not warnings
    assert gl == [{"src": "ハク", "dst": "白龙"}]
    assert captured[0]["glossary"] == [{"src": "ハク", "dst": "白龙"}]
    assert proposal["items"][0]["after"] == "白龙你好"


def test_glossary_api_and_prompt_injection(client: TestClient, tmp_path: Path):
    headers = _headers()
    r = client.get("/api/glossary", headers=headers)
    assert r.status_code == 200
    assert r.json()["count"] == 0

    r = client.post(
        "/api/glossary",
        headers=headers,
        json={"entries": [{"src": "千尋", "dst": "千寻", "note": "主角"}]},
    )
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["entries"][0]["dst"] == "千寻"

    # 导入两条字幕以便拉提示词
    srt_file = tmp_path / "sample.srt"
    srt_file.write_text(
        "1\n00:00:00,500 --> 00:00:02,000\n千尋、おはよう\n\n2\n00:00:02,500 --> 00:00:04,000\nありがとう\n",
        encoding="utf-8",
    )
    r = client.post("/api/cues/import", headers=headers, json={"path": str(srt_file)})
    assert r.status_code == 200

    for kind in ("translate", "polish"):
        resp = client.get(f"/api/ai/prompt?kind={kind}", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["glossary_count"] == 1
        assert "千尋 → 千寻（主角）" in body["prompt"]

    # 补译稀疏提示词
    resp_gap = client.get("/api/ai/prompt?kind=translate&indices=1", headers=headers)
    assert resp_gap.status_code == 200
    assert "千尋 → 千寻（主角）" in resp_gap.json()["prompt"]

    # 重排润色提示词
    resp_reshape = client.get("/api/ai/reshape/prompt", headers=headers)
    assert resp_reshape.status_code == 200
    assert resp_reshape.json()["glossary_count"] == 1
    assert "千尋 → 千寻（主角）" in resp_reshape.json()["prompt"]
