"""Qwen3-ASR 日语 CTC 断句、停顿权重与残片缝合的纯函数回归测试（第四轮 Phase 1）。"""

from __future__ import annotations

import pytest

pytest.importorskip("torch")

from core.qwen_ctc import (  # noqa: E402
    AlignedChar,
    BREAK_COMMA,
    BREAK_FORBIDDEN,
    BREAK_GENITIVE_NO,
    BREAK_KANJI_KANA_PHRASE,
    BREAK_MID_PHRASE,
    BREAK_PARTICLE,
    BREAK_SENTENCE_END,
    FoldedText,
    _apply_pauses,
    _break_costs,
    _heal_broken_cues,
    _is_zero_width,
    partition_cues,
)
from core.subtitles import SubtitleCue  # noqa: E402
from core.transcribe import forbidden_cut_positions  # noqa: E402


def _simulate_alignment(
    text: str,
    pauses_after_char_idx: dict[int, float] | None = None,
    char_dur: float = 0.16,
) -> tuple[FoldedText, list[AlignedChar], list[tuple[float, float]]]:
    """构造与真实 CTC 对齐同构的 AlignedChar 与 pauses（跳过零宽标点）。

    `pauses_after_char_idx` 的键是 `folded.folded` 中的字符下标（含标点）：
    在该下标对应的字符之后插入指定秒数的静音停顿。
    """
    folded = FoldedText(text)
    pauses_map = pauses_after_char_idx or {}
    chars: list[AlignedChar] = []
    pauses: list[tuple[float, float]] = []
    t = 0.0
    pending_pause_start: float | None = None
    for pos, ch in enumerate(folded.folded):
        if not _is_zero_width(ch):
            if pending_pause_start is not None and t > pending_pause_start:
                pauses.append((pending_pause_start, t))
                pending_pause_start = None
            chars.append(AlignedChar(pos=pos, char=ch, start=t, end=t + char_dur))
            t += char_dur
        gap = pauses_map.get(pos, 0.0)
        if gap > 0.0:
            if pending_pause_start is None:
                pending_pause_start = t
            t += gap
    return folded, chars, pauses


def _segment_texts(
    text: str,
    pauses_after_char_idx: dict[int, float] | None = None,
    *,
    char_dur: float = 0.18,
    min_pause: float = 0.12,
    max_dur: float = 4.3,
    max_chars: int = 21,
    hard_max_dur: float = 5.2,
    soft_max_dur: float = 3.8,
) -> list[str]:
    folded, chars, pauses = _simulate_alignment(text, pauses_after_char_idx, char_dur=char_dur)
    positions = [c.pos for c in chars]
    costs = _break_costs(folded, positions)
    _apply_pauses(costs, chars, pauses, min_pause)
    groups = partition_cues(chars, costs, max_dur, max_chars, hard_max_dur, soft_max_dur)
    out: list[str] = []
    for group in groups:
        first, last = chars[group[0]], chars[group[-1]]
        tail = last.pos + 1
        while tail < len(folded) and _is_zero_width(folded.folded[tail]):
            tail += 1
        out.append(folded.slice(first.pos, tail))
    return out


# ---------------------------------------------------------------------------
# Step 1.1: _apply_pauses 分层停顿奖励
# ---------------------------------------------------------------------------


def test_apply_pauses_stacks_reward_on_comma_and_sentence_end():
    chars = [
        AlignedChar(0, "あ", 0.0, 0.2),
        AlignedChar(1, "い", 0.2, 0.4),
        AlignedChar(3, "う", 0.9, 1.1),   # 前有 0.5s 停顿（逗号后，左右各 >= 2 字）
        AlignedChar(4, "え", 1.1, 1.3),
        AlignedChar(6, "お", 1.8, 2.0),   # 前有 0.5s 停顿（句末标点后）
    ]
    costs = [
        BREAK_MID_PHRASE,
        BREAK_FORBIDDEN,
        BREAK_COMMA,
        BREAK_FORBIDDEN,
        BREAK_SENTENCE_END,
        BREAK_MID_PHRASE,
    ]
    _apply_pauses(costs, chars, [(0.4, 0.9), (1.3, 1.8)], min_pause=0.12)
    assert costs[2] == pytest.approx(BREAK_COMMA - 1.0)
    assert costs[4] == pytest.approx(BREAK_SENTENCE_END - 1.0)


def test_apply_pauses_does_not_split_single_char_comma_fragment():
    # 「し、か…」左右仅各 1 字，即使逗号处有 0.6s 停顿也不应拆成「し」+「か…」
    pieces = _segment_texts("し、か…", {1: 0.6}, char_dur=0.25)
    assert pieces == ["し、か…"]


def test_apply_pauses_protects_mid_phrase_and_kanji_kana_from_micro_pauses():
    chars = [
        AlignedChar(0, "ツ", 0.0, 0.2),
        AlignedChar(1, "穿", 0.4, 0.6),   # 0.2s 微停顿（< 0.35s）
        AlignedChar(2, "今", 0.6, 0.8),
        AlignedChar(3, "す", 1.1, 1.3),   # 0.3s 停顿，汉字->假名
        AlignedChar(4, "は", 1.3, 1.5),
        AlignedChar(5, "動", 2.0, 2.2),   # 0.5s 停顿，助词后
        AlignedChar(6, "音", 2.2, 2.4),
        AlignedChar(7, "る", 3.2, 3.4),   # 1.0s 停顿，禁切位
    ]
    costs = [
        BREAK_MID_PHRASE,
        BREAK_MID_PHRASE,        # 1: ツ|穿
        BREAK_MID_PHRASE,        # 2
        BREAK_KANJI_KANA_PHRASE, # 3: 今|す
        BREAK_FORBIDDEN,         # 4
        BREAK_PARTICLE,          # 5: は|動
        BREAK_MID_PHRASE,        # 6
        BREAK_FORBIDDEN,         # 7: 音|る
        BREAK_MID_PHRASE,
    ]
    _apply_pauses(
        costs,
        chars,
        [(0.2, 0.4), (0.8, 1.1), (1.5, 2.0), (2.4, 3.2)],
        min_pause=0.12,
    )
    # 微停顿绝不降 BREAK_MID_PHRASE
    assert costs[1] == BREAK_MID_PHRASE
    # 汉字->假名停顿扣减后仍保持正值，不会压过邻近 0.0 的逗号/省略号
    assert 0.0 < costs[3] < BREAK_KANJI_KANA_PHRASE
    # 助词后 0.5s 停顿：扣减后仍远大于逗号 0.0，绝不反超标点切点
    assert costs[5] == pytest.approx(BREAK_PARTICLE - 1.0)
    # 禁切位永远保持 BREAK_FORBIDDEN
    assert costs[7] == BREAK_FORBIDDEN


def test_case_306_307_prefers_comma_over_pants_mid_phrase_micro_pause():
    # DASS-657 #306-307: こんな変態パンツ穿いて、興奮して待ってたの…
    # 即使「パンツ|穿」有 0.25s 微停顿，也必须在「穿いて、|興奮」处断句
    text = "こんな変態パンツ穿いて、興奮して待ってたの…"
    idx_tsu = text.index("ツ")
    idx_comma = text.index("、")
    pieces = _segment_texts(
        text,
        {idx_tsu: 0.25, idx_comma: 0.20},
        char_dur=0.22,
    )
    assert pieces == ["こんな変態パンツ穿いて、", "興奮して待ってたの…"]


def test_case_312_313_prefers_comma_over_particle_to_micro_pause():
    # DASS-657 #312-313: 私の声と動きに合わせて、ちんぽしごいて…
    # 即使「声と|動」有 0.25s 微停顿、逗号处几乎无停顿，也应优先切在「合わせて、|ちんぽ」
    text = "私の声と動きに合わせて、ちんぽしごいて…"
    idx_to = text.index("と")
    pieces = _segment_texts(
        text,
        {idx_to: 0.25},
        char_dur=0.22,
    )
    assert pieces == ["私の声と動きに合わせて、", "ちんぽしごいて…"]


def test_case_342_343_prefers_ellipsis_over_kanji_kana_ima_su():
    # DASS-657 #342-343: 今すっごい気持ちいい…今すっごい射精したい…
    # 即使「気持|ち」与第二个「今|す」处各有 0.25s 停顿，也必须切在「…|今」，绝不把「今」挂在前句尾
    text = "今すっごい気持ちいい…今すっごい射精したい…"
    idx_motsu = text.index("持")
    idx_ima2 = text.rindex("今")
    pieces = _segment_texts(
        text,
        {idx_motsu: 0.25, idx_ima2: 0.25},
        char_dur=0.22,
    )
    assert pieces == ["今すっごい気持ちいい…", "今すっごい射精したい…"]


# ---------------------------------------------------------------------------
# Step 1.2: 属格の、副词尾、复合助词前禁切与遮罩符防劈
# ---------------------------------------------------------------------------


def test_genitive_no_uses_higher_cost_than_topic_particle():
    folded = FoldedText("キルスレの音")
    costs = _break_costs(folded, list(range(len(folded.folded))))
    # キルスレの|音：属格「の」走 BREAK_GENITIVE_NO (6.0)，不再与话题助词共用 1.2
    idx_oto = folded.folded.index("音")
    assert costs[idx_oto] == BREAK_GENITIVE_NO
    assert BREAK_GENITIVE_NO > BREAK_PARTICLE


def test_case_359_360_does_not_split_after_motto_adverb():
    # DASS-657 #359-360: このパンツ、もっとパンパンになっちゃったね…
    text = "このパンツ、もっとパンパンになっちゃったね…"
    folded = FoldedText(text)
    costs = _break_costs(folded, list(range(len(folded.folded))))
    # もっと|パンパン 绝不拿 BREAK_PARTICLE，而是禁切
    idx_pan = text.rindex("パ")
    idx_pa1 = text.index("パンパン")
    assert costs[idx_pa1] == BREAK_FORBIDDEN
    assert idx_pan > idx_pa1  # sanity check

    idx_to = text.index("と")
    pieces = _segment_texts(text, {idx_to: 0.25}, char_dur=0.22)
    assert pieces == ["このパンツ、", "もっとパンパンになっちゃったね…"]


def test_pre_noun_demonstrative_kono_not_split_but_omanko_no_still_genitive():
    # 「、この|マゾ」不按助词切；「おまんこの|中」不受「この」连体词规则误伤
    text1 = "マンコに、このマゾ"
    folded1 = FoldedText(text1)
    costs1 = _break_costs(folded1, list(range(len(folded1.folded))))
    assert costs1[text1.index("マゾ")] == BREAK_FORBIDDEN

    text2 = "おまんこの中"
    folded2 = FoldedText(text2)
    costs2 = _break_costs(folded2, list(range(len(folded2.folded))))
    assert costs2[text2.index("中")] == BREAK_GENITIVE_NO


def test_case_420_421_forbids_cut_before_compound_particles_like_demo():
    # DASS-657 #420-421: 私のおまんこの中でも、よしよししないとね
    text = "私のおまんこの中でも、よしよししないとね"
    folded = FoldedText(text)
    costs = _break_costs(folded, list(range(len(folded.folded))))
    assert costs[text.index("でも")] == BREAK_FORBIDDEN

    # 同样拦截 ても / には / では / とは / にも / のに / のは / のが / のか / のを
    for sample, token in [
        ("ここには無い", "には"),
        ("それでは行く", "では"),
        ("それとは違う", "とは"),
        ("私にも見せて", "にも"),
        ("好きなのに", "のに"),
        ("私のはこれ", "のは"),
        ("行くのが早い", "のが"),
        ("本当なのか", "のか"),
        ("良いのを選ぶ", "のを"),
        ("見てもいい", "ても"),
    ]:
        f = FoldedText(sample)
        c = _break_costs(f, list(range(len(f.folded))))
        assert c[sample.index(token)] == BREAK_FORBIDDEN, sample

    # 句首或标点后的「でも」仍保持标点切点（BREAK_COMMA）
    punct_sample = "辛いもんね…でも、遠いから…"
    f2, chars2, _ = _simulate_alignment(punct_sample)
    c2 = _break_costs(f2, [ch.pos for ch in chars2])
    demo_char_idx = next(i for i, ch in enumerate(chars2) if ch.char == "で")
    assert c2[demo_char_idx] == BREAK_COMMA


def test_case_416_417_censor_mark_is_forbidden_and_healed():
    # DASS-657 #416-417: 優秀な、可愛いマゾチ○ポ…んっ
    for mark in ("○", "〇", "◯"):
        word = f"マゾチ{mark}ポ"
        blocked = forbidden_cut_positions(word)
        pos_mark = word.index(mark)
        assert blocked[pos_mark] == 1       # チ|○
        assert blocked[pos_mark + 1] == 1   # ○|ポ

        # 真实 CTC 路径下 ○/◯ 是零宽字符会被跳过，_break_costs 跨零宽仍必须禁切
        folded, chars, _ = _simulate_alignment(word)
        costs = _break_costs(folded, [ch.pos for ch in chars])
        po_idx = next(i for i, ch in enumerate(chars) if ch.char == "ポ")
        assert costs[po_idx] == BREAK_FORBIDDEN

    # 即使上游漏网劈成两半，_heal_broken_cues 也能在零间隙下缝合
    healed = _heal_broken_cues(
        [
            SubtitleCue(0.0, 2.5, "優秀な、可愛いマゾチ○"),
            SubtitleCue(2.5, 4.1, "ポ…んっ"),
        ]
    )
    assert len(healed) == 1
    assert healed[0].text == "優秀な、可愛いマゾチ○ポ…んっ"


# ---------------------------------------------------------------------------
# Step 1.3: _heal_broken_cues 零间隙残片缝合与孤尾回迁
# ---------------------------------------------------------------------------


def test_heal_relocates_dangling_tail_after_ellipsis():
    # DASS-657 #342-343 兜底：若上游仍产生「…今」|「すっごい射精したい…」零间隙残片，
    # 应将「今」回迁到下一条开头并按比例微调边界时间
    healed = _heal_broken_cues(
        [
            SubtitleCue(0.0, 4.2, "今すっごい気持ちいい…今"),
            SubtitleCue(4.2, 6.5, "すっごい射精したい…"),
        ]
    )
    assert len(healed) == 2
    assert healed[0].text == "今すっごい気持ちいい…"
    assert healed[1].text == "今すっごい射精したい…"
    assert healed[0].end == healed[1].start
    assert 3.5 < healed[0].end < 4.2


def test_heal_dangling_tail_respects_gap_and_leading_ellipsis_guards():
    # 间隙 > HEAL_MAX_GAP_S 时绝不回迁；句首省略号「…今」或终助词「…ね」不回迁
    cues_gap = [
        SubtitleCue(0.0, 2.0, "今すっごい気持ちいい…今"),
        SubtitleCue(2.5, 4.0, "すっごい射精したい…"),
    ]
    assert [c.text for c in _heal_broken_cues(cues_gap)] == [
        "今すっごい気持ちいい…今",
        "すっごい射精したい…",
    ]

    cues_leading = [
        SubtitleCue(0.0, 1.2, "…今"),
        SubtitleCue(1.2, 3.0, "すっごい"),
    ]
    assert [c.text for c in _heal_broken_cues(cues_leading)] == ["…今", "すっごい"]

    cues_final_particle = [
        SubtitleCue(0.0, 2.0, "いいよ…ね"),
        SubtitleCue(2.0, 3.5, "すごい"),
    ]
    assert [c.text for c in _heal_broken_cues(cues_final_particle)] == ["いいよ…ね", "すごい"]


def test_heal_merges_dangling_genitive_no_with_short_noun():
    # DASS-657 #318-319: この、やらしいキルスレの | 音…
    healed = _heal_broken_cues(
        [
            SubtitleCue(2.0, 4.3, "この、やらしいキルスレの"),
            SubtitleCue(4.3, 4.95, "音…"),
        ]
    )
    assert len(healed) == 1
    assert healed[0].text == "この、やらしいキルスレの音…"
    assert healed[0].start == 2.0
    assert healed[0].end == 4.95

    # 有明显停顿（> 0.15s）时不合并
    gapped = _heal_broken_cues(
        [
            SubtitleCue(2.0, 4.3, "この、やらしいキルスレの"),
            SubtitleCue(4.8, 5.5, "音…"),
        ]
    )
    assert len(gapped) == 2


def test_heal_merges_dangling_adverb_and_demonstrative():
    # DASS-657 #359-360 兜底：悬空副词尾「もっと」+ 下一条
    healed_adv = _heal_broken_cues(
        [
            SubtitleCue(0.0, 1.5, "このパンツ、もっと"),
            SubtitleCue(1.5, 2.7, "パンパンになっちゃったね…"),
        ]
    )
    assert len(healed_adv) == 1
    assert healed_adv[0].text == "このパンツ、もっとパンパンになっちゃったね…"

    # 句中逗号后悬空连体词「、この」+ 名词
    healed_dem = _heal_broken_cues(
        [
            SubtitleCue(0.0, 2.5, "私のマンコに、この"),
            SubtitleCue(2.5, 4.2, "マゾちんぽ…"),
        ]
    )
    assert len(healed_dem) == 1
    assert healed_dem[0].text == "私のマンコに、このマゾちんぽ…"


def test_heal_merges_consecutive_zero_gap_short_onomatopoeia():
    # DASS-657 #326-329: 「しかしか」×4 零间隙高频闪烁合并为 1 条
    healed = _heal_broken_cues(
        [
            SubtitleCue(0.0, 1.24, "しかしか"),
            SubtitleCue(1.24, 2.48, "しかしか"),
            SubtitleCue(2.48, 3.56, "しかしか"),
            SubtitleCue(3.56, 5.05, "しかしか…"),
        ]
    )
    assert len(healed) == 1
    assert healed[0].text == "しかしかしかしかしかしかしかしか…"
    assert healed[0].start == 0.0
    assert healed[0].end == 5.05

    # 有停顿（> 0.15s）时不合并
    gapped = _heal_broken_cues(
        [
            SubtitleCue(0.0, 1.2, "しかしか"),
            SubtitleCue(1.8, 3.0, "しかしか…"),
        ]
    )
    assert len(gapped) == 2


# ---------------------------------------------------------------------------
# 通用断句回归：防助词悬尾吸尾与合理意群合并
# ---------------------------------------------------------------------------


def test_long_clause_prefers_comma_over_dangling_object_particle():
    # 逗号后子句略长（~26字）时，绝不为了凑字数放弃逗号而在助词「を」后悬尾硬切
    text = "現実味がないことはわかってるけど、ただ靴の形を考えたり、作ったりすることが好きなんです"
    idx_kedo_comma = text.index("、")
    pieces = _segment_texts(
        text,
        {idx_kedo_comma: 0.25},
        char_dur=0.15,
        max_dur=4.8,
        max_chars=26,
        hard_max_dur=5.8,
        soft_max_dur=4.2,
    )
    # 无论切在「けど、」还是「考えたり、」，都必须落在真实逗号边界，绝不悬在「を」「ただ」尾巴
    assert len(pieces) == 2
    assert pieces[0].endswith("、")
    assert not pieces[0].endswith(("を", "ただ"))


def test_fluent_22char_sentence_not_split_after_compound_particle():
    # 22 字、~4.4s 的流畅单句不应在助词「には」后零间隙硬劈成两半
    text = "雨の朝はよく地下鉄には乗り換えずに改札を出る"
    pieces = _segment_texts(
        text,
        {},
        char_dur=0.20,
        max_dur=4.8,
        max_chars=26,
        hard_max_dur=5.8,
        soft_max_dur=4.2,
    )
    assert pieces == [text]


def test_short_related_clauses_stay_merged_under_default_cost():
    # 短小连贯双子句（~16字、~2.8s）不应被微停顿切碎
    text = "部屋決めてきた、来月、出てくから"
    pieces = _segment_texts(
        text,
        {text.index("、"): 0.15},
        char_dur=0.17,
        max_dur=4.8,
        max_chars=26,
        hard_max_dur=5.8,
        soft_max_dur=4.2,
    )
    assert pieces == [text]
