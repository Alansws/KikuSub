"""单句 AI 判定：提示词只含文本、分语种、结果校验。"""

from __future__ import annotations

import pytest

from core import ai_arbitrate as arb


def test_ja_prompt_has_context_and_no_timecodes():
    system, user = arb.build_prompt(
        lang="ja",
        text_a="もっとぐちゅぐちゅになっちゃう",
        text_b="もっとぐもぐもになっちゃう",
        before=["はい、続けます", "もう少し"],
        after=["気持ちいい", "そう"],
    )
    assert "日语" in system
    assert "不要时间码" in system
    assert "もっとぐちゅぐちゅになっちゃう" in user
    assert "もっとぐもぐもになっちゃう" in user
    assert "はい、続けます" in user
    assert "00:" not in user
    assert "-->" not in user


def test_zh_prompt_does_not_use_japanese_grammar_rules():
    system, _ = arb.build_prompt(
        lang="zh", text_a="今天天气不错", text_b="今天天气不好", before=[], after=[]
    )
    assert "中文" in system
    assert "不要按日语语法" in system
    assert "助词" not in system


def test_context_keeps_nearest_three_and_drops_empty():
    before = ["前1", "前2", "前3", "前4", "前5"]
    after = ["后1", "", "后2", "后3", "后4"]
    _, user = arb.build_prompt(
        lang="ja", text_a="A", text_b="B", before=before, after=after
    )
    assert "前1" not in user and "前2" not in user
    assert "前3" in user and "前4" in user and "前5" in user
    assert "后1" in user and "后2" in user and "后3" in user
    assert "后4" not in user


def test_empty_side_is_explained_but_both_empty_is_allowed_to_prompt():
    _, user = arb.build_prompt(lang="ja", text_a="", text_b="B", before=[], after=[])
    assert "没有识别到内容" in user
    assert "B" in user


def test_parse_result_normalizes_text_and_truncates_note():
    out = arb.parse_result({"text": "  もっと\nぐちゅ  ", "note": "理由" * 100})
    assert out["text"] == "もっと ぐちゅ"
    assert len(out["note"]) <= arb.MAX_NOTE_CHARS


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"text": ""},
        {"text": "x" * (arb.MAX_TEXT_CHARS + 1)},
        {"text": "00:01.200 --> 00:02.400"},
        {"text": "もっと", "note": 123},
    ],
)
def test_parse_result_rejects_bad_output(data):
    if data == {"text": "もっと", "note": 123}:
        # note 不是字符串时按空理由处理，文本仍然有效
        assert arb.parse_result(data)["note"] == ""
        return
    with pytest.raises(arb.ArbitrationError):
        arb.parse_result(data)


def test_no_think_appends_qwen_switch():
    _, user = arb.build_prompt(
        lang="ja", text_a="A", text_b="B", before=[], after=[], no_think=True
    )
    assert user.endswith("/no_think")


def test_hint_only_blind_mode_explains_asr_miss():
    system, user = arb.build_prompt(
        lang="ja", text_a="", text_b="", hint="斯国一 / sugoi", before=[], after=[]
    )
    assert "没有识别到内容" in user
    assert "斯国一" in user and "sugoi" in user
    assert "听音线索" in user
    assert "听音线索" in system
    assert "两个 ASR 引擎都没有识别到内容" in system


def test_single_version_prompt_marks_empty_side():
    system, user = arb.build_prompt(
        lang="ja", text_a="", text_b="すごい", before=[], after=[]
    )
    assert "识别结果（B 版）" in user
    assert "另一个引擎没有识别到内容" in user or "这个引擎没有识别到内容" in user
    assert "只有一个 ASR 引擎识别出了文本" in system


def test_history_keeps_recent_six_rounds_and_drops_oldest():
    history = []
    for i in range(1, 9):
        history.append({"role": "user", "text": f"追问{i}"})
        history.append({"role": "assistant", "text": f"答复{i}"})
    _, user = arb.build_prompt(
        lang="ja", text_a="A", text_b="B", history=history, before=[], after=[]
    )
    for i in range(1, 3):
        assert f"追问{i}" not in user
        assert f"答复{i}" not in user
    for i in range(3, 9):
        assert f"追问{i}" in user
        assert f"答复{i}" in user


def test_history_skips_bad_roles_and_keeps_a_leading_assistant():
    history = [
        {"role": "assistant", "text": "先に AI が話す"},
        {"role": "system", "text": "系统提示"},
        {"role": "user", "text": "用户线索"},
        {"role": "assistant", "text": "AI 回答"},
    ]
    _, user = arb.build_prompt(
        lang="ja", text_a="A", text_b="B", history=history, before=[], after=[]
    )
    # 首轮判定可能没有用户线索，那条 AI 结论仍是后续追问的上下文。
    assert "先に AI が話す" in user
    assert "系统提示" not in user
    assert "用户线索" in user and "AI 回答" in user


def test_latest_hint_comes_after_history():
    _, user = arb.build_prompt(
        lang="ja",
        text_a="A",
        text_b="B",
        hint="最新的线索",
        history=[
            {"role": "user", "text": "旧线索"},
            {"role": "assistant", "text": "旧回答"},
        ],
    )
    assert user.index("旧回答") < user.index("最新的线索")


def test_prompt_stays_within_local_2048_budget():
    """最坏材料组合也不能超过给 2048 context 留的字符预算。"""
    history = []
    for i in range(12):
        history.append({"role": "user", "text": "听" * 400})
        history.append({"role": "assistant", "text": "答" * 400})
    system, user = arb.build_prompt(
        lang="ja",
        text_a="あ" * 500,
        text_b="い" * 500,
        hint="う" * 500,
        before=["前" * 300 for _ in range(5)],
        after=["後" * 300 for _ in range(5)],
        history=history,
    )
    assert len(user) <= arb.MAX_USER_CHARS
    assert len(system) + len(user) <= 1900


def test_hint_is_capped_in_prompt():
    _, user = arb.build_prompt(
        lang="ja", text_a="A", text_b="B", hint="あ" * 800, before=[], after=[]
    )
    assert "あ" * (arb.MAX_HINT_CHARS + 1) not in user
    assert "あ" * arb.MAX_HINT_CHARS in user


def test_dual_prompt_includes_same_sound_no_hallucination_guard():
    system, _ = arb.build_prompt(
        lang="ja",
        text_a="シコシコシコシコ…",
        text_b="しこしこ、しこしこ…",
        before=["このまま続けて"],
        after=["気持ちいい"],
    )
    assert "读音基本一致" in system
    assert "严禁脱离 A/B 原读音改写成其他词句" in system
    assert "不得凭前文惯性编造" in system


# ---------------------------------------------------------------------------
# 空耳 / 罗马音线索 → 日语表记（2026-12-09 用户报障）
#
# 报障现象：核对台「纠偏助手」里给罗马音线索，模型原样回吐
# `Hola, Kong Na Ji Su Lu No`，采纳后污染 A 版，下一轮更改不动。
# 根因三处：前端把注册表展示名「日语」当 lang 发出去 → normalize_lang 判成
# generic；提示词没定义「读音 → 表记」这个任务；parse_result 没有文字系统闸门。
# ---------------------------------------------------------------------------


def test_engine_display_name_maps_to_japanese_branch():
    """注册表把语种写成展示名「日语」，不能再掉进通用模板。"""
    assert arb.normalize_lang("日语") == "ja"
    assert arb.normalize_lang("中文") == "zh"
    assert arb.normalize_lang("ja") == "ja"
    assert arb.normalize_lang("zh-Hans") == "zh"
    assert arb.normalize_lang("英语") == "generic"

    system, _ = arb.build_prompt(lang="日语", text_a="", text_b="", hint="sugoi")
    assert "日语字幕校对员" in system
    assert "只输出这一句的日语文本" in system
    assert "与材料相同语言" not in system


def test_romaji_hint_defines_soundalike_task_and_forbids_latin():
    """线索是读音时，必须明确「还原成日语表记」并禁止拉丁/中文出现在输出里。"""
    system, user = arb.build_prompt(
        lang="ja",
        text_a="",
        text_b="",
        before=["舌を出して"],
        after=["ほらほら もっと出してほら"],
        hint="hola kong na ji su lu no",
    )
    assert "读音线索" in system
    assert "绝不能出现在输出里" in system
    assert "严禁" in system and "拉丁字母" in system
    assert "罗马音机械切出的假名候选" in user
    # 确定性候选必须真的给出来，否则「受限改写」退化回开放生成。
    assert "ほらこんなじするの" in user


def test_zh_material_does_not_get_japanese_script_rule():
    """中文稿不套「必须输出假名」的规则，避免反伤中文车道。"""
    system, user = arb.build_prompt(
        lang="zh", text_a="", text_b="", hint="si guo yi", before=[], after=[]
    )
    assert "简体中文" in system
    assert "假名候选" not in user


def test_polluted_latin_a_version_unlocks_whole_sentence_rewrite():
    """A 版被上一轮拉丁串污染时，「以已识别版本为骨架」必须让位。

    否则正确还原（ほら、こんなに…）相对污染文本就是「整句重写」，被自家规则拦住。
    """
    clean_system, _ = arb.build_prompt(
        lang="ja", text_a="ほら、こんなに", text_b="", before=[], after=[]
    )
    assert "以已识别到的一版为骨架" in clean_system

    dirty_system, _ = arb.build_prompt(
        lang="ja", text_a="Hola, Kong Na Ji Su Lu No", text_b="", before=[], after=[]
    )
    assert "以已识别到的一版为骨架" not in dirty_system
    assert "整句还原成日语" in dirty_system


def test_history_marks_ai_reply_as_unconfirmed_draft():
    """上一轮 AI 结论不能以「事实」身份回灌，否则模型会自我确认。"""
    _, user = arb.build_prompt(
        lang="ja",
        text_a="",
        text_b="",
        hint="我给的是日语罗马音",
        history=[
            {"role": "user", "text": "按照空耳推断:hola kongnajisuluno"},
            {"role": "assistant", "text": "Hola, con la jissu luno"},
        ],
    )
    assert "AI（未确认草稿）：Hola, con la jissu luno" in user
    assert "\nAI：Hola" not in user


def test_parse_result_rejects_romaji_echo_when_hint_was_a_reading():
    """闸门：用户给了读音线索却把读音回吐成结果，必须判失败。"""
    for lang in ("ja", "日语"):
        with pytest.raises(arb.ScriptMismatch):
            arb.parse_result(
                {"text": "Hola, Kong Na Ji Su Lu No"},
                lang=lang,
                hint="hola kong na ji su lu no",
            )
        with pytest.raises(arb.ScriptMismatch):
            arb.parse_result(
                {"text": "Kong Na Ji Su Lu No"},
                lang=lang,
                hint="斯国一",
            )

    # 正常日语表记、带短拉丁词但含假名的句子都要放行。
    assert arb.parse_result(
        {"text": "ほら、こんなに…するの"}, lang="ja", hint="hola kong na ji su lu no"
    )["text"]
    assert arb.parse_result(
        {"text": "ほら、SEX するの"}, lang="ja", hint="hola kong na ji su lu no"
    )["text"]


def test_parse_result_allows_english_lines_without_reading_hint():
    """日语片里整句是英文是真实场景（OP 歌词 / 喊 OK），没给读音线索时不许误伤。"""
    assert arb.parse_result({"text": "OK"}, lang="ja")["text"]
    assert arb.parse_result({"text": "Let me go"}, lang="ja", text_a="Let me go")["text"]
    # 有 A/B 但没读音线索时同样放行。
    assert arb.parse_result(
        {"text": "STOP"}, lang="ja", text_a="STOP", text_b=""
    )["text"]


def test_parse_result_script_gate_is_japanese_only():
    """非日语车道不受这条闸门影响（英文稿、中文稿都可能有拉丁字母）。"""
    reading = "si guo yi"
    assert arb.parse_result({"text": "today is fine"}, lang="zh", hint=reading)["text"]
    assert arb.parse_result({"text": "today is fine"}, lang="", hint=reading)["text"]


def test_no_think_and_budget_still_hold_with_candidate():
    """加了候选段之后，2048 档位的字符预算与 /no_think 仍然成立。"""
    history = [
        {"role": "user", "text": "听" * 400},
        {"role": "assistant", "text": "答" * 400},
    ] * 6
    system, user = arb.build_prompt(
        lang="ja",
        text_a="",
        text_b="",
        hint="hola kong na ji su lu no",
        before=["前" * 300 for _ in range(5)],
        after=["後" * 300 for _ in range(5)],
        history=history,
        no_think=True,
    )
    assert len(user) <= arb.MAX_USER_CHARS
    assert len(system) + len(user) <= 1900
    assert user.endswith("/no_think")


def test_hint_unlocks_skeleton_and_distinguishes_mixed_clue_with_note_first():
    """有线索时解除 single/dual 骨架锁，混合线索不误当纯读音，note_first 先输出 note 且不超预算。"""
    single_sys, _ = arb.build_prompt(
        lang="ja",
        text_a="全く関係ない幻聴",
        text_b="",
        hint="这里听起来像 konnani suru no，是在问要这么做吗",
        note_first=True,
    )
    assert "以已识别到的一版为骨架" not in single_sys
    assert "允许整句推翻重写" in single_sys
    assert "混合听音线索" in single_sys
    assert single_sys.index('"note"') < single_sys.index('"text"')

    dual_sys, dual_user = arb.build_prompt(
        lang="ja",
        text_a="全く同じ幻聴",
        text_b="全くおなじ幻聴",
        hint="这里听起来像 konnani suru no，是在问要这么做吗",
        before=["前" * 300 for _ in range(5)],
        after=["後" * 300 for _ in range(5)],
        no_think=True,
        note_first=True,
    )
    assert "只许择一写法" not in dual_sys or "不受‘以已识别版本为骨架’或‘只许择一写法’的限制" in dual_sys
    assert "用户线索（发音提示 / 语义推测）" in dual_user
    assert "こんなにするの" in dual_user
    assert len(dual_user) <= arb.MAX_USER_CHARS
    assert len(dual_sys) + len(dual_user) <= 1900
    assert dual_user.endswith("/no_think")
