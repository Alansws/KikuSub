"""双模式 AI 专名提取器（`core.glossary_extract`）单元测试。"""

from __future__ import annotations

from unittest.mock import patch

from core import ai_client, glossary_extract


def _cues():
    return [
        {"index": 1, "start": 0.0, "end": 2.0, "text": "雪乃先生、おはようございます"},
        {"index": 2, "start": 3.0, "end": 5.0, "text": "孝雄くんも来てたの"},
    ]


def test_build_extract_prompt_includes_alt_diff_and_existing():
    alt = [
        {"index": 1, "start": 0.0, "end": 2.0, "text": "雪野先生、おはようございます"},
        {"index": 2, "start": 3.0, "end": 5.0, "text": "孝雄くんも来てたの"},
    ]
    built = glossary_extract.build_extract_prompt(
        _cues(),
        alt_cues=alt,
        existing=[{"canonical": "孝雄"}],
    )
    assert built["cue_count"] == 2
    assert built["truncated"] is False
    assert "[副稿: 雪野先生、おはようございます]" in built["prompt"]
    assert "已收录专名" in built["prompt"]
    assert "孝雄" in built["prompt"]


def test_build_extract_prompt_truncates_when_over_max_chars():
    many = [{"index": i, "start": float(i), "end": float(i + 1), "text": f"台词第{i}句" * 20} for i in range(1, 50)]
    built = glossary_extract.build_extract_prompt(many, max_chars=400)
    assert built["truncated"] is True
    assert 1 <= built["cue_count"] < 49


def test_parse_extract_reply_handles_fenced_json_and_think_tags():
    raw = """
    <think>思考过程...</think>
    ```json
    [
      {"canonical": "雪野", "reading": "yukino", "target": "雪野", "aliases": ["雪乃", "雪野"], "kind": "person", "note": "古文老师"},
      {"canonical": "孝雄", "reading": "takao", "target": "孝雄", "aliases": ["高尾"], "kind": "person"}
    ]
    ```
    """
    parsed = glossary_extract.parse_extract_reply(raw, existing_canonicals={"孝雄"})
    assert len(parsed) == 2
    assert parsed[0]["canonical"] == "雪野"
    assert parsed[0]["aliases"] == ["雪乃"]
    assert parsed[0]["already_exists"] is False
    assert parsed[1]["canonical"] == "孝雄"
    assert parsed[1]["already_exists"] is True


def test_parse_extract_reply_handles_markdown_table_and_arrow_lines():
    md_table = """
    | 原文 | 译名 | 读音 | 别名 | 备注 |
    | --- | --- | --- | --- | --- |
    | 雪野 | 雪野 | yukino | 雪乃、由乃 | 女主 |
    | 新宿御苑 | 新宿御苑 | shinjuku gyoen | | 地点 |
    """
    parsed_md = glossary_extract.parse_extract_reply(md_table)
    assert len(parsed_md) == 2
    assert parsed_md[0]["aliases"] == ["雪乃", "由乃"]
    assert parsed_md[1]["canonical"] == "新宿御苑"

    arrows = "雪野 -> 雪野 | 古文老师\n孝雄 → 孝雄"
    parsed_arrows = glossary_extract.parse_extract_reply(arrows)
    assert [p["canonical"] for p in parsed_arrows] == ["雪野", "孝雄"]
    assert parsed_arrows[0]["note"] == "古文老师"


def test_extract_entities_via_api_chunks_and_merges():
    long_cues = [
        {"index": i, "start": float(i), "end": float(i + 1), "text": f"雪乃と孝雄の台詞{i}" * 40}
        for i in range(1, 60)
    ]
    calls = []

    def fake_chat_json(cfg, system, user, *, temperature=0.2, cancel=None, **kw):
        assert isinstance(system, str) and system
        assert isinstance(user, str) and user
        calls.append((system, user))
        if len(calls) == 1:
            return {"entities": [{"canonical": "雪野", "reading": "yukino", "target": "雪野", "aliases": ["雪乃"]}]}
        return {"entities": [{"canonical": "雪野", "aliases": ["由乃"], "note": "老师"}, {"canonical": "孝雄", "target": "孝雄"}]}

    cfg = ai_client.AiConfig(base_url="https://api.example.com/v1", model="gpt-4o-mini", api_key="sk-test")
    with patch("core.ai_client.chat_json", side_effect=fake_chat_json):
        items = glossary_extract.extract_entities_via_api(cfg, long_cues, existing=[{"canonical": "孝雄"}])

    assert len(calls) >= 2
    by_name = {item["canonical"]: item for item in items}
    assert by_name["雪野"]["aliases"] == ["雪乃", "由乃"]
    assert by_name["雪野"]["note"] == "老师"
    assert by_name["孝雄"]["already_exists"] is True
