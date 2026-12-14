"""风格校准库的**纯本地 0-token 挖矿**：词偏好建议、标点规律、去重体检、置顶推荐。

用户实测的现状（2026-12-13，52 条真实样本）：`term_prefs = 0`、`pinned = 0`、
`reason = 0/52`——不是他不想填，而是「单句采集已经够忙了」。这个模块的价值在于
**把已经躺在样本里的规律挖出来给他点一下确认**，而不是再要求他手工填一遍。

四条能力都不联网、不读模型，纯字符串统计：

1. :func:`mine_term_prefs` —— 从「原文 | ✕ 避免 | ✓ 理想」里找反复出现的用词偏好
   （`気持ちいい → 舒服`、`焦らす → 忍耐`、`やばい → 不行`……），比整句示范
   省 80% token 且 100% 精准命中；
2. :func:`mine_punctuation` —— 标点风格铁律（实测：AI 初译 13/52 条滥用省略号，
   用户精修后只剩 3/52）；
3. :func:`cluster_duplicates` —— 去掉标点与空白后聚类近重复，抓 `#13–#16` 那种
   只差一个「、」的四连变体；
4. :func:`recommend_pins` —— `pinned == 0` 且样本够多时，按「改动区分度 +
   有反例 + 代表长度」推荐 3–5 条黄金置顶。

刻意的克制：挖矿只**建议**，落库一律由用户点「采纳」触发（`requires_review=True`）。
把自动挖出来的东西直接写进库会污染检索——它会持续影响每一次翻译。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from .dual_review import fold_kana

#: 一条建议至少要出现这么多次才值得看一眼（1 次是巧合，2 次还是巧合）。
MIN_SUPPORT = 2
#: 一条偏好建议最多记几条「不要用」的写法。
MAX_AVOID = 4
#: 去重聚类里相似度下限（去标点折叠后）。
DUPLICATE_FLOOR = 0.9
#: 推荐置顶的条数区间。
MIN_PINS = 3
MAX_PINS = 5
#: 建议清单的条数上限（页面上是要人一条条看的，不是导出）。
MAX_SUGGESTIONS = 20

#: 「原文里的实词」候选：汉字连写 2+（日语实词几乎必然含汉字或片假名长串）。
_KANJI_RUN = re.compile(r"[\u4e00-\u9fff々]{2,}")
_KATAKANA_RUN = re.compile(r"[\u30a1-\u30fa\u30fc]{2,}")
#: 中日标点与空白（去重与相似度都先剥掉它们）。
_PUNCT = re.compile(r"[\s、。，．！？!?.,~〜…\-—「」『』（）()\"'“”‘’：:；;]")
#: 省略号的各种写法（标点规律要单独数它）。
_ELLIPSIS = re.compile(r"…+|\.{3,}|。。+|、、+")


def _fold(text: Any) -> str:
    return fold_kana(str(text or "")).strip()


def strip_punct(text: Any) -> str:
    """去掉标点与空白并折叠假名——去重比对用（`やばい、すごい` == `やばい すごい`）。"""
    return _PUNCT.sub("", _fold(text))


def _similarity(left: str, right: str) -> float:
    """字符级相似度（`1 - 编辑距离 / 较长长度`）；空串返回 0。"""
    a, b = strip_punct(left), strip_punct(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    previous = list(range(len(b) + 1))
    for i, ch in enumerate(a, start=1):
        current = [i]
        for j, other in enumerate(b, start=1):
            cost = 0 if ch == other else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return 1.0 - previous[-1] / max(len(a), len(b))


# --------------------------------------------------------------------------- 词偏好


def _is_cjk(text: str) -> bool:
    """这段文字是不是中日文（含汉字 / 假名）——用来把候选片段限制在中文里。"""
    return bool(re.search(r"[\u4e00-\u9fff\u3040-\u30fa]", text or ""))


def _chinese_phrases(text: str) -> set[str]:
    """一句中文里所有 2–6 字的候选片段（去掉标点后滑窗）。"""
    clean = _PUNCT.sub("", str(text or ""))
    out: set[str] = set()
    for size in range(2, 7):
        for start in range(0, max(0, len(clean) - size + 1)):
            piece = clean[start : start + size]
            if any(ch in piece for ch in "的了是在我你他她它"):
                # 含虚词的片段几乎必然是句子碎片，不是「固定译法」。
                continue
            out.add(piece)
    return out


def _longest_common_substring(texts: list[str]) -> str:
    """一组日语原文的**最长公共子串**（≥2 字）。

    为什么不是「取每句的汉字连写」：`気持ちいい` 的汉字连写只有 `気持`，
    拿它当词偏好锚点必然错位。组内公共子串才是「这几句共有的那个日语说法」。
    """
    rows = [str(text or "") for text in texts if str(text or "").strip()]
    if len(rows) < 2:
        return ""
    base = min(rows, key=len)
    best = ""
    for size in range(len(base), 1, -1):
        for start in range(0, len(base) - size + 1):
            piece = base[start : start + size]
            if all(piece in other for other in rows):
                if len(piece) > len(best):
                    best = piece
                break
        if best:
            break
    # 公共子串常带出助词尾巴（`気持ちいい` 里 `いい` 是形容词活用，留着反而更准）；
    # 只有纯假名且长度 < 2 的才丢。
    return best if len(best) >= 2 else ""


def mine_term_prefs(
    examples: Iterable[dict],
    *,
    min_support: int = MIN_SUPPORT,
    limit: int = MAX_SUGGESTIONS,
) -> list[dict]:
    """挖「同一个日语说法 → 我总把它译成 X，并且总在避免 Y」。

    两步，都是确定性字符串统计：

    1. **按理想译法分组**：在每条样本的 `good_zh` 上滑 2–6 字窗口，统计**跨样本**
       出现的片段（`気持ちいい` 的两条样本都含「舒服」→「舒服」得 2 票）；
    2. **组内取日语公共子串**：把撑起这个片段的那几条日语原文取最长公共子串，
       得到「这几句共有的那个说法」（`気持ちいい` / `気持ちいいね` → `気持ちいい`）。

    返回 ``[{jp, prefer, avoid, support, example_ids, requires_review}]``，按票数降序。
    `requires_review=True` 是刻意的：建议要用户点采纳才落库——自动写进去会持续
    影响每一次翻译。
    """
    rows = [
        row
        for row in (examples or ())
        if isinstance(row, dict) and str(row.get("jp") or "").strip()
    ]
    if not rows:
        return []
    # 片段 → 撑起它的那几条样本（用 id 去重，同一句里出现两次只算一票）
    support: dict[str, list[dict]] = {}
    for row in rows:
        good = str(row.get("good_zh") or "").strip()
        if not good or _is_cjk(good) is False:
            continue
        for piece in _chinese_phrases(good):
            support.setdefault(piece, []).append(row)

    candidates = {piece: group for piece, group in support.items() if len(group) >= min_support}
    # 同一组样本撑起的长短片段只留最长的那个（「很舒服」与「舒服」是同一件事）。
    #
    # `merged_ids` 与 `merged` 同步维护：老实现每判一个候选，都把 `merged` 里的**全部**
    # 条目重新求一遍 id 集合（`{...} for key, value in merged.items()` 写在生成器里），
    # 于是总代价是 O(候选数 × 已留数 × 组大小)，样本一多就是几百万次 set 构造——
    # 2026-12 实测点「挖出规律」直接卡死。预计算一次即可。
    merged: dict[str, list[dict]] = {}
    merged_ids: dict[str, set[str]] = {}
    for piece in sorted(candidates, key=lambda item: (-len(item), item)):
        group_ids = {str(row.get("id") or "") for row in candidates[piece]}
        if any(
            existing_ids == group_ids and piece in existing
            for existing, existing_ids in merged_ids.items()
        ):
            continue
        merged[piece] = candidates[piece]
        merged_ids[piece] = group_ids

    suggestions: list[dict] = []
    for piece, group in merged.items():
        jp = _longest_common_substring([str(row.get("jp") or "") for row in group])
        if not jp:
            continue
        avoid = [
            other
            for other in {
                cand
                for row in group
                for cand in _chinese_phrases(str(row.get("bad_zh") or ""))
            }
            if other not in piece and piece not in other
        ]
        # 「不要用」也要有票：只出现在一条样本里的反例是噪声。
        scored_avoid = Counter()
        for row in group:
            for cand in _chinese_phrases(str(row.get("bad_zh") or "")):
                if cand in avoid:
                    scored_avoid[cand] += 1
        avoid_list = [
            cand for cand, count in scored_avoid.most_common(MAX_AVOID) if count >= min_support
        ]
        suggestions.append(
            {
                "jp": jp,
                "prefer": piece,
                "avoid": avoid_list,
                "support": len(group),
                "example_ids": [str(row.get("id") or "") for row in group if row.get("id")][:6],
                "requires_review": True,
            }
        )
    suggestions.sort(key=lambda row: (-row["support"], -len(row["jp"]), row["jp"]))
    return suggestions[:limit]


# --------------------------------------------------------------------------- 标点规律


def mine_punctuation(examples: Iterable[dict]) -> dict:
    """标点风格规律：AI 初译 vs 我精修后的省略号 / 句尾标点使用率。

    用户实测（52 条真实样本）：初译 **13 条（25.0%）**句尾滥用 `……`，精修后只剩
    **3 条（5.8%）**。这个数字本身可以直接当一条规则写进提示词
    （「句尾不要用省略号收尾」）。
    """
    rows = [row for row in (examples or ()) if isinstance(row, dict)]
    total = len(rows)
    if not total:
        return {"total": 0, "bad_ellipsis": 0, "good_ellipsis": 0, "removed_ratio": 0.0}
    bad = sum(1 for row in rows if _ELLIPSIS.search(str(row.get("bad_zh") or "")))
    good = sum(1 for row in rows if _ELLIPSIS.search(str(row.get("good_zh") or "")))
    return {
        "total": total,
        "bad_ellipsis": bad,
        "good_ellipsis": good,
        "bad_ratio": round(bad / total, 4),
        "good_ratio": round(good / total, 4),
        # 「被删掉的比例」：正数说明用户确实在清理省略号。
        "removed_ratio": round(max(0, bad - good) / bad, 4) if bad else 0.0,
        "suggest_rule": bool(bad >= MIN_SUPPORT and bad > good),
    }


def punctuation_rule_text(stats: dict) -> str:
    """把标点统计变成一句可以直接写进 `skill` / 提示词的规则。"""
    if not stats.get("suggest_rule"):
        return ""
    bad = int(stats.get("bad_ellipsis") or 0)
    good = int(stats.get("good_ellipsis") or 0)
    total = int(stats.get("total") or 0)
    pct = round(100 * (bad - good) / bad) if bad else 0
    return (
        f"句尾不要用省略号收尾：我的 {total} 条样本里有 {bad} 条AI初译用了「……」，"
        f"我精修后只剩 {good} 条（删掉 {pct}%）。"
    )


# --------------------------------------------------------------------------- 去重体检


def cluster_duplicates(
    examples: Iterable[dict],
    *,
    floor: float = DUPLICATE_FLOOR,
    limit: int = MAX_SUGGESTIONS,
) -> list[dict]:
    """去掉标点与空白后聚出近重复组（`#13–#16` 那种四连变体）。

    与 `sanitize_store` 的精确去重互补：那边按 `(fold(jp), fold(good_zh))`
    完全相同才合并，这里连「只差一个标点」也算同一组，交给用户决定删哪几条。

    返回 ``[{key, keep_id, remove_ids, terms, similarity}]``：`keep_id` 取组内
    **最早创建**的那条（用户的原始记录），其余列为候选删除。
    """
    rows = [
        row
        for row in (examples or ())
        if isinstance(row, dict) and str(row.get("jp") or "").strip()
    ]
    used: set[int] = set()
    groups: list[dict] = []
    for i, left in enumerate(rows):
        if i in used:
            continue
        members = [left]
        best = 1.0
        for j in range(i + 1, len(rows)):
            if j in used:
                continue
            right = rows[j]
            score = _similarity(left.get("jp", ""), right.get("jp", ""))
            if score < floor:
                continue
            # 译法也要接近：同一句原文两种完全不同的译法是两条有效样本，不是重复。
            if _similarity(left.get("good_zh", ""), right.get("good_zh", "")) < floor:
                continue
            members.append(right)
            used.add(j)
            best = min(best, score)
        if len(members) < 2:
            continue
        members.sort(key=lambda row: float(row.get("created_at") or 0.0))
        groups.append(
            {
                "key": strip_punct(left.get("jp", ""))[:40],
                "keep_id": str(members[0].get("id") or ""),
                "remove_ids": [str(row.get("id") or "") for row in members[1:] if row.get("id")],
                "terms": [str(row.get("jp") or "") for row in members],
                "similarity": round(best, 3),
            }
        )
        if len(groups) >= limit:
            break
    return groups


# --------------------------------------------------------------------------- 黄金置顶推荐


def recommend_pins(
    examples: Iterable[dict],
    *,
    limit: int = MAX_PINS,
) -> list[dict]:
    """在还没有任何置顶时，推荐 3–5 条最值得当「黄金示范」的样本。

    评分口径（全部可从样本本身算出来，不猜）：

    - **有反例**（`bad_zh` 非空）+1.0：能体现「差在哪」，对比才有信息量；
    - **改动区分度**（初译与终稿差得越多越好）+0~1.0：一字不改的样本当示范是浪费；
    - **长度适中**（8–40 字）+0.5：太短没信息，太长占预算；
    - **带备注**（`reason` 非空）+0.3：用户自己写过为什么，含金量最高。
    """
    rows = [
        row
        for row in (examples or ())
        if isinstance(row, dict) and str(row.get("jp") or "").strip()
    ]
    if any(row.get("pinned") for row in rows):
        return []
    if len(rows) < MIN_PINS:
        return []
    scored: list[tuple[float, dict]] = []
    for row in rows:
        good = str(row.get("good_zh") or "").strip()
        bad = str(row.get("bad_zh") or "").strip()
        if not good:
            continue
        score = 0.0
        if bad:
            score += 1.0
            score += round(1.0 - _similarity(bad, good), 3)
        if 8 <= len(good) <= 40:
            score += 0.5
        if str(row.get("reason") or "").strip():
            score += 0.3
        scored.append((score, row))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
    picks = [row for _score, row in scored[: max(MIN_PINS, min(limit, MAX_PINS))]]
    return [
        {
            "id": str(row.get("id") or ""),
            "jp": str(row.get("jp") or ""),
            "good_zh": str(row.get("good_zh") or ""),
            "bad_zh": str(row.get("bad_zh") or ""),
            "reason": str(row.get("reason") or ""),
            "requires_review": True,
        }
        for row in picks
    ]
