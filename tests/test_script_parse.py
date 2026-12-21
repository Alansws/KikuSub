"""台本解析与规则清洗（`core/script_parse.py`）单测。"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from core.script_parse import (
    CleanedScript,
    ScriptCleanOptions,
    ScriptLine,
    clean_script_text,
    read_script_file,
    split_script_lines,
)


def _make_docx(path: Path, paragraphs: list[str]) -> Path:
    """动态生成最小合法 .docx（仅含 word/document.xml，零第三方依赖）。"""
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f"<w:p><w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"
        for text in paragraphs
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", xml)
    return path


def test_read_txt_utf8_and_utf16(tmp_path):
    utf8 = tmp_path / "utf8.txt"
    utf8.write_text("こんにちは\n元気ですか\n", encoding="utf-8")
    assert read_script_file(utf8) == "こんにちは\n元気ですか\n"

    utf16 = tmp_path / "utf16.txt"
    utf16.write_text("こんにちは\n元気ですか\n", encoding="utf-16")
    assert read_script_file(utf16) == "こんにちは\n元気ですか\n"


def test_read_txt_cp932_and_gb18030(tmp_path):
    cp932 = tmp_path / "ja.txt"
    cp932.write_bytes("おはようございます\r\nまたね\r\n".encode("cp932"))
    assert read_script_file(cp932) == "おはようございます\nまたね\n"

    gb = tmp_path / "zh.txt"
    gb.write_bytes("你好，今天天气不错。\n明天见。\n".encode("gb18030"))
    assert read_script_file(gb) == "你好，今天天气不错。\n明天见。\n"


def test_read_docx_zero_dependency(tmp_path):
    path = _make_docx(tmp_path / "script.docx", ["第一行台词", "第二行台词"])
    assert read_script_file(path) == "第一行台词\n第二行台词"


def test_read_missing_or_unsupported(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_script_file(tmp_path / "missing.txt")
    bad = tmp_path / "script.pdf"
    bad.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError):
        read_script_file(bad)
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")
    with pytest.raises(ValueError):
        read_script_file(broken)


def test_clean_keeps_real_bracketed_dialogue_and_strips_directions():
    raw = "\n".join(
        [
            "（ドアを開ける）",  # 整行动作指示 → 剔除
            "（照れて）うん、そうだよ",  # 句首动作指示 → 只摘括号
            "（本当に？）",  # 整行带句末标点 → 真实括号台词，保留
            "「（小声で）ごめんね」",  # 引号内动作指示 → 摘掉括号段
            "（大好きだよ！）",  # 真实括号台词
            "【SE: ドアノック】",  # 整行括号 + SE → 剔除
        ]
    )
    cleaned = clean_script_text(raw)
    assert isinstance(cleaned, CleanedScript)
    texts = [(line.line_no, line.text) for line in cleaned.lines]
    assert texts == [
        (2, "うん、そうだよ"),
        (3, "（本当に？）"),
        (4, "「ごめんね」"),
        (5, "（大好きだよ！）"),
    ]
    assert cleaned.stats.removed_annotations == 2
    assert cleaned.stats.stripped_brackets == 2
    # 被剔除行留空占位：清洗文本行数不变
    assert len(cleaned.text.split("\n")) == 6
    assert cleaned.text.split("\n")[0] == ""


def test_clean_sfx_separators_and_speaker_lines():
    raw = "\n".join(
        [
            "SE: 雨音",
            "BGM：静かなピアノ",
            "※ここは演出メモ",
            "----------------",
            "♪♪♪",
            "太郎：",
            "「おはよう」",
            "花子:",
            "「おはようございます」",
        ]
    )
    cleaned = clean_script_text(raw)
    assert [(line.line_no, line.text) for line in cleaned.lines] == [
        (7, "「おはよう」"),
        (9, "「おはようございます」"),
    ]
    assert cleaned.stats.removed_sfx == 3
    assert cleaned.stats.removed_separators == 2
    assert cleaned.stats.removed_speakers == 2
    assert cleaned.stats.kept_lines == 2
    assert cleaned.stats.total_lines == 9


def test_clean_options_can_disable_rules():
    raw = "（ドアを開ける）\nSE: 足音\n太郎：\n-----\n「セリフ」"
    cleaned = clean_script_text(
        raw,
        ScriptCleanOptions(
            strip_brackets=False,
            strip_sfx=False,
            strip_speakers=False,
            strip_separators=False,
        ),
    )
    assert [line.text for line in cleaned.lines] == [
        "（ドアを開ける）",
        "SE: 足音",
        "太郎：",
        "-----",
        "「セリフ」",
    ]
    assert cleaned.stats.removed_lines == 0


def test_split_script_lines_accepts_text_or_cleaned():
    cleaned = clean_script_text("（動作）\n「あ」\n\n「い」")
    lines = split_script_lines(cleaned)
    assert lines == [ScriptLine(2, "「あ」"), ScriptLine(4, "「い」")]
    raw_lines = split_script_lines("「あ」\n\n「い」")
    assert raw_lines == [ScriptLine(1, "「あ」"), ScriptLine(3, "「い」")]


def test_clean_inline_speaker_prefix_and_guards():
    raw = "\n".join(
        [
            "ユイ：おはよう",
            "ユイ：（小声で）おはよう",
            "ユイ：（ドアを開ける）",
            "12:30 集合",
            "https://example.com",
            "mailto:a@b.com",
            "SE: 足音",
        ]
    )
    cleaned = clean_script_text(raw)
    assert [(line.line_no, line.text) for line in cleaned.lines] == [
        (1, "おはよう"),
        (2, "おはよう"),
        (4, "12:30 集合"),
        (5, "https://example.com"),
        (6, "mailto:a@b.com"),
    ]
    assert cleaned.stats.removed_speakers == 3
    assert cleaned.stats.removed_sfx == 1

    # strip_sfx=False 时也不把 SE: 误当作角色名剥离
    keep_sfx = clean_script_text("SE: 足音\nユイ：おはよう", ScriptCleanOptions(strip_sfx=False))
    assert [line.text for line in keep_sfx.lines] == ["SE: 足音", "おはよう"]
