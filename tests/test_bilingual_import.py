"""双语字幕导入的内容判定（2026-12-13 专项 D6 / B1–B8）。

改造前「双语」靠文件名 `.bilingual` 后缀判定，拆分把「第 1 条 = 原文」写死；KikuSub
自己导出的文件能往返，外部字幕组（中文在上、文件名不带后缀、ASS 两块不相邻、
UTF-16/GBK 编码）就会静默失败或原译倒置。这一组用例逐条锁住八个缺陷：

B1 外部单条双行双语（文件名不带 `.bilingual`，含 `ep01.bilingual (2).srt`）
B2 中文在上、日文在下 —— 自动把日文归为原文
B3 纯日文 ASS 里几条 `\\N` 折行不能判成双语
B4 纯日文里两处双人重叠对白不能判成双语
B5 同时间戳的两条不相邻（前半段中文、后半段日文）也要配对
B6 带换行的双语提示卡往返不能劈成两条原文
B7 目标语种不再硬编码 `zh-Hans`（繁中 / 英文）
B8 UTF-16 / GBK 编码与 `<font>` / `{\\an8}` 标签
"""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest

from core import bilingual_detect as bd
from core.ass import ass_to_bilingual
from core.subtitles import SubtitleCue, cues_from_subtitle_file, split_bilingual_cues

TOKEN = "bi-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _srt(entries: list[tuple[float, float, str]]) -> str:
    out: list[str] = []
    for index, (start, end, text) in enumerate(entries, start=1):
        out.append(str(index))
        out.append(f"{_stamp(start)} --> {_stamp(end)}")
        out.append(text)
        out.append("")
    return "\n".join(out)


def _stamp(seconds: float) -> str:
    total = int(round(seconds * 1000))
    hours, rem = divmod(total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _ass(events: list[tuple[float, float, str, str]]) -> str:
    head = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize",
        "Style: Default,Arial,48",
        "Style: Secondary,Arial,36",
        "Style: CHS,Arial,36",
        "Style: JP,Arial,48",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    body = [
        f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},{style},,0,0,0,,{text}"
        for start, end, style, text in events
    ]
    return "\n".join(head + body) + "\n"


def _ass_time(seconds: float) -> str:
    total = int(round(seconds * 100))
    hours, rem = divmod(total, 360_000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


# ---------------------------------------------------------------------------
# B1 —— 外部单条双行双语，文件名不带 `.bilingual`
# ---------------------------------------------------------------------------


def test_b1_external_two_line_srt_without_bilingual_suffix() -> None:
    cues = [
        SubtitleCue(0.0, 1.0, "おはよう\n早上好"),
        SubtitleCue(1.0, 2.0, "今日は雨だ\n今天下雨"),
        SubtitleCue(2.0, 3.0, "またね\n再见"),
    ]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    sources, targets = split
    assert [c.text for c in sources] == ["おはよう", "今日は雨だ", "またね"]
    assert targets == ["早上好", "今天下雨", "再见"]


def test_b1_bilingual_name_regex_accepts_duplicate_suffix() -> None:
    assert bd.is_bilingual_name("ep01.bilingual.srt")
    assert bd.is_bilingual_name("ep01.bilingual (2).srt")
    assert bd.is_bilingual_name("ep01.bilingual(3).ass")
    assert not bd.is_bilingual_name("ep01.zh-ja.srt")
    assert not bd.is_bilingual_name("ep01.srt")


def test_b1_single_pair_of_lines_still_split() -> None:
    """全片就 1 条、两行跨语种 —— 也要拆（旧实现要求 ≥2 条或 `.bilingual`）。"""
    cues = [SubtitleCue(0.0, 1.0, "おはよう\n早上好")]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    assert split[1] == ["早上好"]


def test_b1_plain_multiline_japanese_is_not_bilingual() -> None:
    """同一句日文被折成两行 —— 不是双语。"""
    cues = [
        SubtitleCue(0.0, 1.0, "長い行がここで\n折り返される"),
        SubtitleCue(1.0, 2.0, "もう一行\n続きます"),
        SubtitleCue(2.0, 3.0, "終わり"),
    ]
    assert split_bilingual_cues(cues, allow_multiline=False) is None


# ---------------------------------------------------------------------------
# B2 —— 中文在上、日文在下
# ---------------------------------------------------------------------------


def test_b2_chinese_above_japanese_below_is_reordered() -> None:
    cues = [
        SubtitleCue(0.0, 1.0, "早上好\nおはよう"),
        SubtitleCue(1.0, 2.0, "今天下雨\n今日は雨だ"),
        SubtitleCue(2.0, 3.0, "再见\nまたね"),
    ]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    sources, targets = split
    assert [c.text for c in sources] == ["おはよう", "今日は雨だ", "またね"]
    assert targets == ["早上好", "今天下雨", "再见"]


def test_b2_paired_cues_with_chinese_first() -> None:
    """成对排法也可能中文在前：同时间戳两条，中文一条在日文一条之前。"""
    cues = [
        SubtitleCue(0.0, 1.0, "早上好"),
        SubtitleCue(0.0, 1.0, "おはよう"),
        SubtitleCue(1.0, 2.0, "今天下雨"),
        SubtitleCue(1.0, 2.0, "今日は雨だ"),
        SubtitleCue(2.0, 3.0, "再见"),
        SubtitleCue(2.0, 3.0, "またね"),
    ]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    sources, targets = split
    assert [c.text for c in sources] == ["おはよう", "今日は雨だ", "またね"]
    assert targets == ["早上好", "今天下雨", "再见"]


def test_b2_ass_chs_above_jp_below_uses_style_hint() -> None:
    text = _ass(
        [
            (0.0, 1.0, "CHS", "早上好"),
            (0.0, 1.0, "JP", "おはよう"),
            (1.0, 2.0, "CHS", "今天下雨"),
            (1.0, 2.0, "JP", "今日は雨だ"),
        ]
    )
    split = ass_to_bilingual(text)
    assert split is not None
    sources, targets = split
    assert [c.text for c in sources] == ["おはよう", "今日は雨だ"]
    assert targets == ["早上好", "今天下雨"]


# ---------------------------------------------------------------------------
# B3 —— 纯日文 ASS 的 `\N` 折行
# ---------------------------------------------------------------------------


def test_b3_pure_japanese_ass_with_one_wrapped_line_is_not_bilingual() -> None:
    events = [(float(i), float(i) + 0.9, "Default", f"セリフ{i}です") for i in range(8)]
    events[3] = (3.0, 3.9, "Default", r"ここで折り返す\N二行目です")
    assert ass_to_bilingual(_ass(events)) is None


def test_b3_pure_japanese_ass_with_wrapped_lyrics_is_not_bilingual() -> None:
    """歌词型 ASS：几乎每条都有 `\\N`，但两行都是日文。"""
    events = [
        (float(i), float(i) + 0.9, "Default", rf"歌詞の一行目{i}\N歌詞の二行目{i}")
        for i in range(10)
    ]
    assert ass_to_bilingual(_ass(events)) is None


# ---------------------------------------------------------------------------
# B4 —— 纯日文里的双人重叠对白
# ---------------------------------------------------------------------------


def test_b4_pure_japanese_overlapping_dialogue_is_not_bilingual() -> None:
    cues = [SubtitleCue(float(i), float(i) + 1.0, f"セリフ{i}です") for i in range(20)]
    # 两处双人同时说话：起止时间完全相同
    cues[4] = SubtitleCue(4.0, 5.0, "ちょっと待って")
    cues.append(SubtitleCue(4.0, 5.0, "え、なに？"))
    cues[11] = SubtitleCue(11.0, 12.0, "行くよ")
    cues.append(SubtitleCue(11.0, 12.0, "うん、わかった"))
    assert split_bilingual_cues(cues, allow_multiline=False) is None


def test_b4_two_cue_file_with_single_pair_is_bilingual() -> None:
    cues = [SubtitleCue(0.0, 1.0, "おはよう"), SubtitleCue(0.0, 1.0, "早上好")]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    assert [c.text for c in split[0]] == ["おはよう"]
    assert split[1] == ["早上好"]


# ---------------------------------------------------------------------------
# B5 —— 同时间戳但不相邻
# ---------------------------------------------------------------------------


def test_b5_non_adjacent_same_time_pairs_are_matched() -> None:
    """前半段全是日文 Dialogue、后半段全是中文 Dialogue（外部 ASS 常见排法）。"""
    events = [
        (0.0, 1.0, "Default", "おはよう"),
        (1.0, 2.0, "Default", "今日は雨だ"),
        (2.0, 3.0, "Default", "またね"),
        (0.0, 1.0, "Default", "早上好"),
        (1.0, 2.0, "Default", "今天下雨"),
        (2.0, 3.0, "Default", "再见"),
    ]
    split = ass_to_bilingual(_ass(events))
    assert split is not None
    sources, targets = split
    assert [c.text for c in sources] == ["おはよう", "今日は雨だ", "またね"]
    assert targets == ["早上好", "今天下雨", "再见"]


# ---------------------------------------------------------------------------
# B6 —— 带换行的双语提示卡
# ---------------------------------------------------------------------------


def test_b6_paired_cues_with_inner_newlines_survive_roundtrip() -> None:
    """双语提示卡：原文与译文各自都带句内换行，同时间戳成对。"""
    cues = [
        SubtitleCue(0.0, 8.0, "第一行は原文\n二行目も原文"),
        SubtitleCue(0.0, 8.0, "第一行译文\n第二行译文"),
        SubtitleCue(8.0, 9.0, "おはよう"),
        SubtitleCue(8.0, 9.0, "早上好"),
    ]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    sources, targets = split
    assert sources[0].text == "第一行は原文\n二行目も原文"
    assert targets[0] == "第一行译文\n第二行译文"
    assert len(sources) == 2


# ---------------------------------------------------------------------------
# B7 —— 目标语种探测
# ---------------------------------------------------------------------------


def test_b7_detect_target_lang_from_filename() -> None:
    assert bd.detect_target_lang(["hello"], "ep01.en.srt") == "en"
    assert bd.detect_target_lang(["你好"], "ep01.zh-Hant.srt") == "zh-Hant"
    assert bd.detect_target_lang(["你好"], "ep01.zh_Hans.srt") == "zh-Hans"
    assert bd.detect_target_lang(["你好"], "ep01.chs.srt") == "zh-Hans"
    assert bd.detect_target_lang(["你好"], "ep01.cht.srt") == "zh-Hant"


def test_b7_detect_target_lang_from_content() -> None:
    assert bd.detect_target_lang(["hello there", "good morning", "see you"]) == "en"
    trad = ["我們說的這個時候", "會學習國語對後還開關", "發現實際經歷讓從東車"]
    simp = ["我们说的这个时候", "会学习国语对后还开关", "发现实际经历让从东车"]
    assert bd.detect_target_lang(trad) == "zh-Hant"
    assert bd.detect_target_lang(simp) == "zh-Hans"
    assert bd.detect_target_lang([]) == "zh-Hans"


def test_b7_import_bilingual_uses_detected_lang(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})

    path = tmp_path / "ep01.zh-Hant.srt"
    path.write_text(
        _srt(
            [
                (0.0, 1.0, "おはよう\n早上好"),
                (1.0, 2.0, "今日は雨だ\n今天下雨"),
                (2.0, 3.0, "またね\n再見"),
            ]
        ),
        encoding="utf-8",
    )
    body = client.post("/api/cues/import", headers=AUTH, json={"path": str(path)}).json()
    assert body["bilingual_imported"] is True
    assert body["translation_lang"] == "zh-Hant"
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert [t["lang"] for t in tracks] == ["zh-Hant"]
    assert tracks[0]["texts"] == ["早上好", "今天下雨", "再見"]


def test_b7_bilingual_import_drops_stale_track_of_same_length(tmp_path: Path) -> None:
    """旧实现只在条数不符时丢轨：同条数的旧译文会静默留下来。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "おはよう"}]},
    )
    client.post("/api/translations", headers=AUTH, json={"lang": "en", "texts": ["old"]})

    path = tmp_path / "ep01.srt"
    path.write_text(_srt([(0.0, 1.0, "おはよう\n早上好")]), encoding="utf-8")
    body = client.post("/api/cues/import", headers=AUTH, json={"path": str(path)}).json()
    assert body["bilingual_imported"] is True
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert [t["lang"] for t in tracks] == ["zh-Hans"]


# ---------------------------------------------------------------------------
# B8 —— 编码与标签
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "encoding",
    ["utf-16", "utf-16-le", "utf-16-be", "gb18030", "utf-8-sig"],
)
def test_b8_read_subtitle_text_survives_external_encodings(
    tmp_path: Path, encoding: str
) -> None:
    path = tmp_path / f"ep01-{encoding}.srt"
    text = _srt([(0.0, 1.0, "おはよう\n早上好")])
    raw = text.encode(encoding)
    if encoding == "utf-16-le":
        raw = codecs.BOM_UTF16_LE + raw
    if encoding == "utf-16-be":
        raw = codecs.BOM_UTF16_BE + raw
    path.write_bytes(raw)
    assert "早上好" in bd.read_subtitle_text(path)
    cues = cues_from_subtitle_file(path)
    assert cues and cues[0].text == "おはよう\n早上好"


def test_b8_strips_font_and_override_tags() -> None:
    assert bd.strip_inline_tags('<font color="#ff0000">早上好</font>') == "早上好"
    assert bd.strip_inline_tags(r"{\an8}你好") == "你好"
    assert bd.strip_inline_tags("<i>斜体</i><br>第二行") == "斜体\n第二行"
    assert bd.strip_inline_tags("正常的{笑声}括号") == "正常的{笑声}括号"


def test_b8_tags_do_not_break_script_detection(tmp_path: Path) -> None:
    """`<font face="Arial">` 里的拉丁字母不能把「这一行是中文」判成英文。"""
    path = tmp_path / "ep01.srt"
    path.write_text(
        _srt(
            [
                (0.0, 1.0, 'おはよう\n<font face="Arial">早上好</font>'),
                (1.0, 2.0, '今日は雨だ\n<font face="Arial">今天下雨</font>'),
            ]
        ),
        encoding="utf-8",
    )
    cues = cues_from_subtitle_file(path)
    assert [c.text for c in cues] == ["おはよう\n早上好", "今日は雨だ\n今天下雨"]
    split = split_bilingual_cues(cues, allow_multiline=False)
    assert split is not None
    assert [c.text for c in split[0]] == ["おはよう", "今日は雨だ"]
    assert split[1] == ["早上好", "今天下雨"]
