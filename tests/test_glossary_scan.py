"""专名巡检引擎（`core.glossary_scan`）回归。

## 为什么用合成夹具而不是真实工程

调研 Q1 的实测数字来自用户真实音轨，但**逐条台词不进仓库**：那是成人向素材，
而这里要锁死的是**结构性判据**（句式锚点、词边界读音、双引擎分歧加权、句尾语气词
过滤），与素材本身无关。合成夹具按下面 5 类现象各造几条，判据一旦被改坏就立刻红：

1. 自我介绍句式（`私の名前は…`）→ 冷启动必修命中；
2. 敬称呼告（`…ちゃん`）→ 命中，且 `変態さん` 这类非人名称谓降为低优先级；
3. 同音异字别名（`甘夏 / 栞菜 / 栞那`）→ 必须落 exact，**可一键批量替换**；
4. 音近普通词（`こんな konna` / `感覚 kankaku`）→ 只进待审队列，且句尾 `かな`
   这种语气助词必须被滤掉（真实 212 条里 `#109/#165/#210` 三处就是这么混进来的）；
5. 双引擎在同一处给出不同写法 → 提权为 ``dual``。

夹具台词全部是中性占位句（「この耳の話をしよう」这类），不含任何露骨内容。
"""

from __future__ import annotations

import pytest

from core import glossary, glossary_scan, ja_romaji

requires_tokenizer = pytest.mark.skipif(
    not ja_romaji.tokenizer_available(), reason="需要 macOS CoreFoundation 分词器"
)


def _cue(index: int, start: float, text: str) -> dict:
    return {"index": index, "start": start, "end": start + 2.0, "text": text}


#: 主稿（模拟 Qwen 的错法）与副稿（模拟 AnimeWhisper 的另一种错法）。
#: `index` 从 1 开始，与核对台的 `#N` 一致。
PRIMARY = [
    (1, "入れ"),
    (2, "こんばんは"),
    (3, "私の名前は甘夏"),
    (4, "これからよろしく"),
    (5, "私の名前はエリ"),
    (6, "エリちゃんはここにいるよ"),
    (7, "甘夏と同じ部屋なんだね"),
    (8, "そんなことはない"),
    (9, "感覚は相変わらずだな"),
    (10, "こんなの言うと"),
    (11, "かな"),
    (12, "やはり甘夏は強い"),
    (13, "栞菜の言う通り"),
    (14, "栞那も来るかな"),
    (15, "変態さんだね"),
    (16, "こんな　ゆっくりとした夜に"),
    (17, "叶はどこだ"),
    (18, "この部屋は静かだ"),
]

#: 副稿：条数刻意与主稿不同（真实工程里 212 vs 274），只看时间重叠。
SECONDARY = [
    (1, "入れ"),
    (2, "こんばんは"),
    (3, "私の名前は栞菜"),
    (4, "これからよろしく"),
    (5, "私の名前はエリー。"),
    (6, "エリーちゃんはここにいるよ、"),
    (7, "甘夏と同じ部屋なんだね"),
    (8, "そんなことはない"),
    (9, "彼女は相変わらずだな"),
    (10, "こんなの言うと、"),
    (11, "かな"),
    (12, "やはり甘夏は強い"),
    (13, "栞那の言う通り"),
    (14, "栞那も来るかな"),
    (15, "あら、キミ、"),
    (16, "ろうしろ…"),
    (17, "どこだ"),
    (18, "この部屋は静かだ"),
]


def _build(rows: list[tuple[int, str]]) -> list[dict]:
    return [_cue(index, float(index) * 5.0, text) for index, text in rows]


@pytest.fixture()
def cues() -> list[dict]:
    return _build(PRIMARY)


@pytest.fixture()
def alt_cues() -> list[dict]:
    return _build(SECONDARY)


def _entities() -> list[dict]:
    return [
        {
            "id": "ent_kanna",
            "kind": "person",
            "canonical": "カンナ",
            "reading": "かんな",
            "target": "环奈",
            "aliases": ["甘夏", "栞菜", "栞那", "叶"],
        },
        {
            "id": "ent_eri",
            "kind": "person",
            "canonical": "エリ",
            "reading": "えり",
            "target": "艾理",
            "aliases": ["エリー"],
        },
    ]


# --------------------------------------------------------------------------- 冷启动


def test_discover_finds_both_protagonists_without_prior(cues, alt_cues):
    """冷启动不靠任何先验人名，必须把两个主角都摆出来。"""
    anchors = glossary_scan.discover_anchors(cues, alt_cues=alt_cues)
    texts = [a["text"] for a in anchors if a["kind"] == "person"]

    assert "甘夏" in texts
    assert "エリ" in texts
    # 副稿在同一句里给出的另一种写法必须**作为别名候选**摊在用户面前，
    # 否则「一眼看穿 ASR 把カンナ听成甘夏」这件事就不成立。
    kanna = next(a for a in anchors if a["text"] == "甘夏")
    assert "栞菜" in kanna["suggested"]["aliases"]
    eri = next(a for a in anchors if a["text"] == "エリ")
    assert "エリー" in eri["suggested"]["aliases"]


def test_discover_marks_non_person_honorifics_as_low_priority(cues, alt_cues):
    anchors = glossary_scan.discover_anchors(cues, alt_cues=alt_cues)
    low = [a for a in anchors if a["kind"] == "low_priority"]
    assert any("変態" in a["text"] for a in low)
    # 低优先级**照常返回**（不要静默丢弃），只是排在后面。
    kinds = [a["kind"] for a in anchors]
    assert kinds == sorted(kinds, key=lambda k: k != "person")


def test_discover_candidate_volume_stays_small(cues, alt_cues):
    """212 条 → 4 条那类「压到个位数百分比」的效果必须保住。"""
    anchors = glossary_scan.discover_anchors(cues, alt_cues=alt_cues)
    assert len(anchors) <= max(2, len(cues) // 4)


# --------------------------------------------------------------------------- 热启动巡检


def test_scan_exact_hits_aliases_and_is_replaceable(cues, alt_cues):
    result = glossary_scan.scan_entities(cues, _entities(), alt_cues=alt_cues)
    exact = {(hit["cue_index"], hit["span"]) for hit in result["exact"]}
    assert (3, "甘夏") in exact
    assert (7, "甘夏") in exact
    assert (13, "栞菜") in exact
    assert (14, "栞那") in exact
    assert (17, "叶") in exact
    # 明确命中必须是 `exact`，不是待审——否则一键批量替换就无从谈起。
    assert all(hit["tier"] == "exact" for hit in result["exact"])


@requires_tokenizer
def test_scan_phonetic_queue_keeps_similar_ordinary_words(cues, alt_cues):
    """音近普通词只进待审队列（Tier 2），绝不与 exact 混在一起。"""
    result = glossary_scan.scan_entities(cues, _entities(), alt_cues=alt_cues)
    phonetic = {(hit["cue_index"], hit["span"]) for hit in result["phonetic"]}
    assert (10, "こんな") in phonetic
    assert (16, "こんな") in phonetic


@requires_tokenizer
def test_scan_weights_dual_engine_disagreement(cues, alt_cues):
    """主稿 `感覚` vs 副稿 `彼女`：两条稿子都不可信时提权进队列。"""
    result = glossary_scan.scan_entities(cues, _entities(), alt_cues=alt_cues)
    hit = next((h for h in result["phonetic"] if h["cue_index"] == 9), None)
    assert hit is not None
    assert hit["span"] == "感覚"
    assert hit["tier"] == "dual"
    assert "双引擎分歧" in hit["reason"] or "首音节" in hit["reason"]


@requires_tokenizer
def test_scan_never_flags_the_canonical_spelling_itself():
    """`私の名前はエリ` 里的 `エリ` 就是规范写法：**不是**疑似误听。

    实测踩过：这条会被自己的读音 1.0 命中，白占一条待审队列。
    队列一旦混进「本来就是对」的句子，用户就再也不会相信它。
    """
    cues = [_cue(1, 0.0, "私の名前はエリ"), _cue(2, 5.0, "エリちゃんはここだ")]
    result = glossary_scan.scan_entities(cues, _entities())
    assert result["phonetic"] == [], result["phonetic"]


@requires_tokenizer
def test_scan_drops_trailing_grammar_particles(cues, alt_cues):
    """句尾 `かな` 的读音与 `かんな` 只差 0.05：不滤就把正常句子全捞进来。"""
    result = glossary_scan.scan_entities(cues, _entities(), alt_cues=alt_cues)
    spans = {hit["span"] for hit in result["phonetic"]}
    assert "かな" not in spans


@requires_tokenizer
def test_scan_candidate_ratio_stays_below_ten_percent():
    """真实素材上的关键指标：212 条只压出十几条待审（实测 7.5%）。

    夹具里 18 条有 5 条就是角色本人在自我介绍，密度远高于真片，所以比率用例
    单独造一份「长片 + 少量锚点」的规模夹具，避免拿密度给判据打分。
    """
    filler = [
        (100 + i, f"この耳の話をしよう、静かな夜に{i}番目の合図")
        for i in range(200)
    ]
    cues = _build(filler + [(1, "入れ")] + PRIMARY[2:6] + [(2, "甘夏と同じ部屋")])
    alt = _build(filler + [(1, "入れ")] + [(3, "私の名前は栞菜"), (5, "私の名前はエリー。")] + [
        (6, "エリーちゃんはここにいるよ、")
    ] + [(7, "甘夏と同じ部屋")])
    result = glossary_scan.scan_entities(cues, _entities(), alt_cues=alt)
    assert result["summary"]["ratio"] <= 0.10, result["summary"]
    assert len(result["exact"]) >= 1


def test_scan_without_alt_still_works(cues):
    """只有一台引擎（没有副稿）时不能崩，只是少了分歧加权。"""
    result = glossary_scan.scan_entities(cues, _entities())
    assert result["summary"]["entities"] == 2
    assert any(hit["cue_index"] == 3 for hit in result["exact"])


@requires_tokenizer
def test_scan_does_not_match_across_word_boundaries(cues):
    """跨词滑窗会把 `時間なら (jikan nara)` 拼成 `kanna`——这条必须永不复活。"""
    tricky = [_cue(1, 0.0, "時間なら大丈夫"), _cue(2, 5.0, "機嫌ならいい")]
    result = glossary_scan.scan_entities(tricky, _entities())
    assert result["phonetic"] == [], result["phonetic"]


# --------------------------------------------------------------------------- 批量替换计划


def test_plan_apply_replaces_only_selected_cues(cues):
    plan = glossary_scan.plan_apply(cues, _entities(), cue_indices=[3, 7])
    texts = plan.texts
    assert texts[2].startswith("私の名前はカンナ")
    assert texts[6].startswith("カンナと同じ部屋")
    # 未勾选的句子一个字都不许动。
    assert texts[12] == "栞菜の言う通り"
    assert plan.replaced_source == 2
    assert plan.touched == [3, 7]


def test_plan_apply_maps_translations_and_keeps_length(cues):
    translations = [f"第{i}句" for i in range(1, len(cues) + 1)]
    translations[2] = "我叫甘夏"
    translations[12] = "栞菜说得对"
    plan = glossary_scan.plan_apply(
        cues, _entities(), translations=translations, cue_indices=[3, 13]
    )
    assert plan.translations[2] == "我叫环奈"
    assert plan.translations[12] == "环奈说得对"
    # 整表长度不变：`/api/cues/replace-all` 要求两份数组等长。
    assert len(plan.translations) == len(cues)
    assert len(plan.texts) == len(cues)


def test_plan_apply_can_limit_back_to_one_entity(cues):
    plan = glossary_scan.plan_apply(cues, _entities(), entity_ids=["ent_eri"])
    assert "エリ" in plan.texts[4]
    # 没选中的实体其别名必须原样保留。
    assert plan.texts[2] == "私の名前は甘夏"
    assert plan.replaced_source == 0


def test_plan_apply_reports_aliases_absent_from_film(cues):
    plan = glossary_scan.plan_apply(cues, _entities())
    # 别名 `叶` 在夹具里出现过，所以不该报未命中；这条锁的是「如实报告」这件事。
    assert "甘夏" not in plan.unmatched


# --------------------------------------------------------------------------- 与词表的接口


def test_readings_fall_back_to_auto_romaji():
    entity = glossary.GlossaryEntity(canonical="カンナ")
    assert glossary_scan.reading_of(entity) == "かんな"
    named = glossary.GlossaryEntity(canonical="甘夏", reading="かんな")
    assert glossary_scan.reading_of(named) == "かんな"


def test_similarity_is_symmetric_and_bounded():
    assert glossary_scan.similarity("kanna", "kanna") == 1.0
    assert glossary_scan.similarity("kanna", "kanna ") < 1.0
    assert glossary_scan.similarity("kanna", "kankaku") == pytest.approx(
        glossary_scan.similarity("kankaku", "kanna")
    )
    assert glossary_scan.similarity("", "kanna") == 0.0
