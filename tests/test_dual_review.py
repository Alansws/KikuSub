"""双引擎复核的纯函数：时间重叠 + 相似度配对、逐字 diff、边界情况。"""

from __future__ import annotations

from core.dual_review import build_review, char_ops, text_similarity
from core.subtitles import SubtitleCue

C = SubtitleCue


def kinds(review: dict) -> list[str]:
    return [row["kind"] for row in review["rows"]]


def test_identical_lists_are_all_same():
    a = [C(0, 1, "おはよう"), C(1, 2, "今日は雨だ")]
    review = build_review(a, [C(0, 1, "おはよう"), C(1, 2, "今日は雨だ")])
    assert kinds(review) == ["same", "same"]
    assert review["stats"]["diff"] == 0
    assert review["stats"]["badge"] == 0


def test_text_difference_marks_diff_with_char_ops():
    review = build_review([C(0, 1, "今日は雨だ")], [C(0, 1, "今日は飴だ")])
    assert kinds(review) == ["diff"]
    assert review["stats"]["diff"] == 1
    ops = review["rows"][0]["char_ops"]
    assert [op["op"] for op in ops] == ["eq", "del", "ins", "eq"]
    assert any(op["text"] == "雨" for op in ops)
    assert any(op["text"] == "飴" for op in ops)


def test_one_sentence_split_into_two_keeps_the_extra_line_visible():
    """一句被对方拆成两句：只配一句，另一句必须是独立 + 行。"""
    review = build_review(
        [C(0, 4, "おはようございます、今日はいい天気ですね")],
        [C(0, 2, "おはようございます"), C(2, 4, "今日はいい天気ですね")],
    )
    assert len(review["rows"]) == 2
    assert [row["kind"] for row in review["rows"]] == ["diff", "only_b"]
    pair = review["rows"][0]
    assert pair["a_indices"] == [0] and len(pair["b_indices"]) == 1
    assert review["rows"][1]["b_indices"] == [1]
    assert review["stats"]["paired"] == 1
    assert review["stats"]["only_b"] == 1


def test_global_offset_still_pairs():
    review = build_review(
        [C(0.0, 1.0, "abc"), C(1.5, 2.5, "def")],
        [C(0.2, 1.2, "abc"), C(1.7, 2.7, "def")],
    )
    assert kinds(review) == ["same", "same"]


def test_only_a_and_only_b():
    review = build_review([C(0, 1, "A")], [])
    assert kinds(review) == ["only_a"]
    assert review["stats"]["only_a"] == 1
    assert review["stats"]["badge"] == 0

    review = build_review([], [C(0, 1, "B")])
    assert kinds(review) == ["only_b"]
    assert review["stats"]["only_b"] == 1

    review = build_review([], [])
    assert review["rows"] == []
    assert review["stats"]["total"] == 0


def test_missing_line_is_not_paired_with_neighbour():
    review = build_review(
        [C(0, 1, "一"), C(1, 2, "二"), C(2, 3, "三")],
        [C(0, 1, "一"), C(2, 3, "三")],
    )
    assert kinds(review) == ["same", "only_a", "same"]
    assert review["stats"]["only_a"] == 1


def test_stats_never_hide_extra_lines():
    """A/B 条数不同时，必须满足 A=配对+仅A、B=配对+仅B。"""
    a = [C(i * 2.0, i * 2.0 + 1.0, f"A{i}") for i in range(83)]
    b = []
    for i in range(89):
        text = f"A{i}" if i < 83 else f"B{i}"
        b.append(C(i * 1.8, i * 1.8 + 1.0, text))
    review = build_review(a, b, gap=0.1)
    stats = review["stats"]
    assert stats["a_count"] == stats["paired"] + stats["only_a"]
    assert stats["b_count"] == stats["paired"] + stats["only_b"]
    # 每条 row 最多一个 A / 一个 B，不再出现合并行
    assert all(len(row["a_indices"]) <= 1 and len(row["b_indices"]) <= 1 for row in review["rows"])


def test_badge_counts_review_blocks_not_rows():
    """徽标 = 待复核分歧区段数，不是差异行数（2026-12-12 改口径）。

    一处真分歧 + 一处真漏句，中间隔着几秒一致的字幕 → 两个区段。
    行数（diff=1 / only_a=1 / only_b=1）仍然照实记着，页内统计用它们。
    """
    review = build_review(
        [C(0, 1, "同じ"), C(1, 2, "違う"), C(2, 3, "だけA"), C(7, 8, "おやすみ")],
        [C(0, 1, "同じ"), C(1, 2, "異なる"), C(3, 4, "だけB"), C(7, 8, "さようなら")],
    )
    stats = review["stats"]
    assert stats["diff"] == 2
    assert stats["only_a"] == 1
    assert stats["only_b"] == 1
    # 第一处：diff(1–2s) + only_a(2–3s) + only_b(3–4s) 首尾相接 → 一个区段
    # 第二处：7–8s 隔着 3 秒干净字幕，是另一处独立问题 → 共两个区段
    assert stats["badge"] == 2
    assert stats["block_rows"] == 4
    assert stats["a_count"] == stats["paired"] + stats["only_a"]
    assert stats["b_count"] == stats["paired"] + stats["only_b"]


def test_badge_collapses_one_drift_into_one_block():
    """一段断句漂移拉开十行，只能算**一处**待复核——这是改口径的全部理由。

    用户现场：双引擎在长片里一处错位会连续错二三十行，旧徽标把它们数成
    二三十个「差异」，数字饱和到 76% 的行，既看不出还剩多少活也吓人。
    """
    a = [C(i * 2.0, i * 2.0 + 1.6, f"どうしようもない{i}") for i in range(6)]
    # B 整体晚 1 秒且措辞完全不同：6 行全部 diff，但它们是同一处漂移
    b = [C(i * 2.0 + 1.0, i * 2.0 + 2.6, f"まったく違う話{i}") for i in range(6)]
    stats = build_review(a, b)["stats"]
    assert stats["diff"] == 6
    assert stats["badge"] == 1
    assert stats["block_rows"] == 6


def test_badge_ignores_near_same_and_tiny_rows():
    """近似同一句（相似度 ≥0.85）与一两个字的拟声不占复核名额。

    三行都还是 ``diff``（行级事实不改，页内照旧能看见），但只有第三行值得人耳：
    前两行一个只是加了「ね」、一个只是「あっ」对「んっ」，听一遍也确认不了什么。
    """
    review = build_review(
        [C(0, 2, "おはようございます"), C(2, 4, "あっ"), C(6, 8, "本当にそう思う")],
        [C(0, 2, "おはようございますね"), C(2, 4, "んっ"), C(6, 8, "絶対に違う")],
    )
    stats = review["stats"]
    near = review["rows"][0]
    tiny = review["rows"][1]
    real = review["rows"][2]
    assert stats["diff"] == 3
    assert near["ratio"] >= 0.85, "这一对只是多了个「ね」"
    assert max(len(tiny["a_text"]), len(tiny["b_text"])) < 3, "这类语气词对不承载台词信息"
    assert real["ratio"] < 0.85
    # 只有第三行进池子
    assert stats["badge"] == 1
    assert stats["block_rows"] == 1


def test_badge_keeps_short_gap_rows_in_one_block():
    """间隔不到 2 秒的两行仍算同一处：同一处漂移中间不该被切碎。"""
    review = build_review(
        [C(0, 1, "今日は雨だ"), C(1.5, 3, "明日は晴れだ")],
        [C(0, 1, "今日は飴だ"), C(1.5, 3, "明日は曇りだ")],
    )
    stats = review["stats"]
    assert stats["diff"] == 2
    assert stats["badge"] == 1


def test_badge_splits_blocks_across_a_clean_stretch():
    """中间隔着整段一致的字幕（>2s）→ 两处独立问题，不许并成一个。"""
    review = build_review(
        [C(0, 1, "今日は雨だ"), C(2, 3, "おはよう"), C(6, 7, "明日は晴れだ")],
        [C(0, 1, "今日は飴だ"), C(2, 3, "おはよう"), C(6, 7, "明日は曇りだ")],
    )
    stats = review["stats"]
    assert stats["diff"] == 2
    assert stats["badge"] == 2


def test_char_ops_for_insert_delete():
    ops = char_ops("abc", "axc")
    assert [op["op"] for op in ops] == ["eq", "del", "ins", "eq"]
    assert text_similarity("abc", "abc") == 1.0
    assert text_similarity("", "x") == 0.0


# ---------------------------------------------------------------------------
# ignore_punct（2026-11-21 界面重构 Step 2）
#
# 两个引擎的标点取舍不是听写分歧：默认把它们判为一致，只留真正「听不同」的行。
# 守护三个方向：默认滤掉、关掉还原、真差异（含数字里的 . ）绝不能被滤掉。
# ---------------------------------------------------------------------------


def test_ignore_punct_hides_punct_only_difference():
    """计划里那条：んんっ だーめ vs んんっ、だーめ 默认算一致。"""
    a = [C(0.0, 2.0, "んんっ だーめ")]
    b = [C(0.0, 2.0, "んんっ、だーめ")]

    review = build_review(a, b)
    assert kinds(review) == ["same"]
    stats = review["stats"]
    assert stats["diff"] == 0
    assert stats["badge"] == 0
    assert stats["same"] == 1
    assert stats["punct_only"] == 1
    # 行上留了标记，界面能解释「为什么它变成了 = 」
    assert review["rows"][0]["punct_only"] is True
    assert review["rows"][0]["a_text"] == "んんっ だーめ"  # 原始文本不被改写


def test_ignore_punct_off_restores_strict_compare():
    a = [C(0.0, 2.0, "んんっ だーめ")]
    b = [C(0.0, 2.0, "んんっ、だーめ")]

    review = build_review(a, b, ignore_punct=False)
    assert kinds(review) == ["diff"]
    stats = review["stats"]
    assert stats["diff"] == 1
    assert stats["punct_only"] == 0
    assert "punct_only" not in review["rows"][0]
    assert review["rows"][0]["char_ops"]
    # 2026-12-12：徽标换成「分歧区段数」，严格比对下的标点差异相似度 0.92，
    # 判为「近似同一句」不占复核名额——行还在（diff=1），只是不值得人耳听。
    assert stats["badge"] == 0


def test_ignore_punct_keeps_real_text_difference():
    """真听写差异（雨 / 飴）不能被过滤掉，哪怕两边标点也不同。"""
    review = build_review(
        [C(0, 1, "今日は雨だ。")],
        [C(0, 1, "今日は飴だ")],
    )
    assert kinds(review) == ["diff"]
    assert review["stats"]["diff"] == 1
    assert review["stats"]["punct_only"] == 0


def test_ignore_punct_does_not_strip_ascii_dots_in_numbers():
    """``.`` / ``,`` 故意不在忽略表里：1.5 与 15 是两个数，滤掉就成了藏错。"""
    review = build_review([C(0, 1, "残り 1.5 秒")], [C(0, 1, "残り 15 秒")])
    assert kinds(review) == ["diff"]
    assert review["stats"]["diff"] == 1


def test_ignore_punct_keeps_counts_invariant():
    """过滤只改 same/diff 的归属，不改配对：A=配对+仅A、B=配对+仅B 仍成立。"""
    a = [C(0, 1, "あ。"), C(1, 2, "い、"), C(2, 3, "う")]
    b = [C(0, 1, "あ"), C(1, 2, "い。"), C(2, 3, "ゔ")]
    review = build_review(a, b)
    stats = review["stats"]
    assert stats["a_count"] == stats["paired"] + stats["only_a"]
    assert stats["b_count"] == stats["paired"] + stats["only_b"]
    assert stats["punct_only"] == 2
    assert stats["diff"] == 1


# ---------------------------------------------------------------------------
# Phase 3 Step 3.1：片/平假名归一化与 kana_only 标记（根治 #368 假 0.00 冲突）
# ---------------------------------------------------------------------------


def test_fold_kana_and_text_similarity_katakana_vs_hiragana():
    """#368 现场：シコシコシコシコ… vs しこしこ、しこしこ… 相似度应恢复为 1.00。"""
    from core.dual_review import fold_kana

    assert fold_kana("シコシコ、アーッ") == "しこしこ、あーっ"
    assert text_similarity("シコシコシコシコ…", "しこしこ、しこしこ…") == 1.0
    # 显式关闭假名折叠时回到字面比对
    assert text_similarity("シコシコ", "しこしこ", fold_kana_script=False) == 0.0


def test_build_review_marks_kana_only_and_keeps_ratio_high():
    a = [
        C(0.0, 2.0, "シコシコシコシコ…"),
        C(2.5, 4.0, "今日は雨だ"),
    ]
    b = [
        C(0.0, 2.0, "しこしこ、しこしこ…"),
        C(2.5, 4.0, "今日は飴だ"),
    ]
    review = build_review(a, b)
    row_368, row_real = review["rows"]
    assert row_368["kind"] == "diff"
    assert row_368["ratio"] == 1.0
    assert row_368["kana_only"] is True
    assert row_real["kind"] == "diff"
    assert "kana_only" not in row_real
    assert review["stats"]["kana_only"] == 1
    assert review["stats"]["a_count"] == review["stats"]["paired"] + review["stats"]["only_a"]
    assert review["stats"]["b_count"] == review["stats"]["paired"] + review["stats"]["only_b"]

    # ignore_punct=False 严格比对时不打 kana_only
    strict = build_review(a[:1], b[:1], ignore_punct=False)
    assert "kana_only" not in strict["rows"][0]
    assert strict["stats"]["kana_only"] == 0


def test_build_review_marks_asymmetric_divergence_without_noise():
    a = [
        C(0.0, 2.0, "ちんぽ"),
        C(3.0, 5.0, "ごめん"),
        C(6.0, 8.0, "……"),
        C(9.0, 11.0, "うん"),
        C(12.0, 14.0, "あっ"),
        C(15.0, 17.0, "今日は本当にいい天気だね"),
    ]
    b = [
        C(0.0, 2.0, "そのお嬢様さまがすぐ抜けちゃう、"),
        C(3.0, 5.0, "ごにょろにょろきなよ…"),
        C(6.0, 8.0, "ちゃんと聞こえてるよ"),
        C(9.0, 11.0, "うんわかったよ"),
        C(12.0, 14.0, "ぐぅっ、ぐぷっ、ぐぽっ、ぐっぽぐぽっ!"),
        C(15.0, 17.0, "今日はとてもいい天気だね"),
    ]
    review = build_review(a, b)
    rows = review["rows"]
    # #1 ちんぽ vs そのお嬢様さまがすぐ抜けちゃう、 -> 命中
    assert rows[0]["b_flag"] == "asymmetric_diff"
    # #2 ごめん vs ごにょろにょろきなよ… -> 命中
    assert rows[1]["b_flag"] == "asymmetric_diff"
    # #3 …… vs ちゃんと聞こえてるよ -> 命中（纯标点 A 不被 "" in b_f 误豁免）
    assert rows[2]["b_flag"] == "asymmetric_diff"
    # #4 子串包含 -> 不命中
    assert "b_flag" not in rows[3]
    # #5 B 为纯拟声 -> 不命中
    assert "b_flag" not in rows[4]
    # #6 高相似度 -> 不命中
    assert "b_flag" not in rows[5]
