"""纯规则字幕结构快速体检（纯内核模块，零 LLM 成本、零 FastAPI/UI 依赖、零正文泄露）。

扫描以下三类高频结构碎片，仅返回条号、时间、时长、间隙与机器类型码（绝不回显字幕正文）：
1. ``zero_gap_fragment``：零间隙（``gap <= 0.15s``）相邻条，前条悬空助词/副词尾/句末孤尾
   或后条有效字数 ``<= 2``，且合并后在 ``<= 24`` 字、``<= 5.2s`` 内；
2. ``adjacent_dup``：紧邻（``gap <= 0.50s``）且归一化文本一致或尾缀/前缀重复；
3. ``sliver_cue``：时长 ``< 0.25s`` 的超短碎片。

同时提供 :func:`build_structure_windows`，把可疑下标聚合为供本地模型局部结构整理
（``kikusub local-llm structure``）消费的短批窗口。
"""

from __future__ import annotations

import re
from typing import Any

from . import dual_review
from .subtitles import SubtitleCue

ISSUE_KINDS = ("zero_gap_fragment", "adjacent_dup", "sliver_cue")

ZERO_GAP_MAX_S = 0.15
MAX_MERGE_CHARS = 24
MAX_MERGE_DUR_S = 5.2
ADJACENT_DUP_MAX_GAP_S = 0.50
SLIVER_MAX_DUR_S = 0.25

DEFAULT_STRUCTURE_BATCH_SIZE = 18
DEFAULT_WINDOW_PAD = 2

DANGLING_PARTICLES = ("の", "を", "に", "で", "へ", "と", "が", "は", "も", "て")
DANGLING_ADVERBS = (
    "もっと",
    "ずっと",
    "きっと",
    "ちょっと",
    "そっと",
    "ふっと",
    "ぱっと",
    "ぎゅっと",
    "じっと",
    "ちゃんと",
    "いつも",
    "とても",
    "どうも",
    "すぐに",
)
PRE_NOUN_DEMONSTRATIVES = ("この", "その", "あの", "どの")
_PAUSE_PUNCT = set("、。！？!?…‥，, ")
_EXTRA_TRIM_RE = re.compile(r"[\s\-~〜～'\"`.,]+")
# 省略号或句末标点后紧跟 1–2 个非标点孤字（如「今すっごい気持ちいい…今」）
_ORPHAN_TAIL_RE = re.compile(
    r"(?:[。！？!?…‥]|\.{2,})([^\s、。！？!?…‥，,.「」『』（）()]{1,2})$"
)


def _clean_key(text: str) -> str:
    """去标点空白 + 片假名折平假名的归一化键。"""
    return _EXTRA_TRIM_RE.sub(
        "",
        dual_review.fold_kana(dual_review.compare_key(text, ignore_punct=True)),
    )


def _ends_pre_noun_demonstrative(text: str) -> bool:
    for word in PRE_NOUN_DEMONSTRATIVES:
        if text.endswith(word):
            start = len(text) - len(word)
            if start == 0 or text[start - 1] in _PAUSE_PUNCT:
                return True
    return False


def _zero_gap_reason(curr_text: str, next_text: str, next_key: str) -> str:
    """命中零间隙碎片规则时返回机器原因码，未命中返回空串。"""
    curr = curr_text.strip()
    if not curr:
        return ""
    if _ORPHAN_TAIL_RE.search(curr):
        return "orphan_tail"
    if curr.endswith(DANGLING_ADVERBS) or _ends_pre_noun_demonstrative(curr):
        return "dangling_adverb"
    if curr[-1] in DANGLING_PARTICLES:
        return "dangling_particle"
    if 1 <= len(next_key) <= 2:
        return "short_tail"
    return ""


def build_structure_windows(
    suspect_indices: list[int],
    *,
    first_i: int = 1,
    last_i: int | None = None,
    batch_size: int = DEFAULT_STRUCTURE_BATCH_SIZE,
    pad: int = DEFAULT_WINDOW_PAD,
) -> list[tuple[int, int]]:
    """将可疑 1 基条号扩展并合并为局部结构整理窗口 ``[(from_i, to_i), ...]``。"""
    if not suspect_indices:
        return []
    lo = max(1, int(first_i))
    hi = int(last_i) if last_i is not None else max(suspect_indices)
    if hi < lo:
        return []
    max_len = max(4, min(30, int(batch_size)))
    pad_n = max(0, int(pad))

    ordered = sorted({int(i) for i in suspect_indices if lo <= int(i) <= hi})
    if not ordered:
        return []

    raw_spans = [(max(lo, i - pad_n), min(hi, i + pad_n)) for i in ordered]
    merged: list[tuple[int, int]] = []
    for s, e in raw_spans:
        if not merged:
            merged.append((s, e))
            continue
        ps, pe = merged[-1]
        if s <= pe + 3 and (max(pe, e) - ps + 1) <= max_len:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))

    # 极端密集时按 max_len 切片，保证单批不撑爆本地 4096 档位
    out: list[tuple[int, int]] = []
    for s, e in merged:
        cur = s
        while cur <= e:
            chunk_end = min(e, cur + max_len - 1)
            out.append((cur, chunk_end))
            cur = chunk_end + 1
    return out


def scan_structure_issues(
    cues: list[SubtitleCue],
    *,
    base_index: int = 1,
    batch_size: int = DEFAULT_STRUCTURE_BATCH_SIZE,
    pad: int = DEFAULT_WINDOW_PAD,
) -> dict[str, Any]:
    """扫描字幕结构问题，返回零正文的结构化体检报告。"""
    items = list(cues or [])
    n = len(items)
    base = max(1, int(base_index))
    counts = {kind: 0 for kind in ISSUE_KINDS}
    issues: list[dict[str, Any]] = []
    suspect_set: set[int] = set()

    keys = [_clean_key(cue.text) for cue in items]

    for pos, cue in enumerate(items):
        gi = base + pos
        dur = max(0.0, float(cue.end) - float(cue.start))
        if dur < SLIVER_MAX_DUR_S:
            counts["sliver_cue"] += 1
            suspect_set.add(gi)
            issues.append(
                {
                    "kind": "sliver_cue",
                    "reason_code": "sliver",
                    "indices": [gi],
                    "start": round(float(cue.start), 3),
                    "end": round(float(cue.end), 3),
                    "duration": round(dur, 3),
                    "gap": None,
                    "char_counts": [len(cue.text.strip())],
                }
            )

        if pos + 1 >= n:
            continue
        nxt = items[pos + 1]
        gi_next = gi + 1
        gap = max(0.0, float(nxt.start) - float(cue.end))
        ck = keys[pos]
        nk = keys[pos + 1]

        dup_reason = ""
        if gap <= ADJACENT_DUP_MAX_GAP_S and ck and nk:
            if ck == nk:
                dup_reason = "exact_dup"
            elif len(nk) >= 3 and ck.endswith(nk):
                dup_reason = "suffix_dup"
            elif len(ck) >= 3 and nk.startswith(ck):
                dup_reason = "prefix_dup"

        if dup_reason:
            counts["adjacent_dup"] += 1
            suspect_set.add(gi)
            suspect_set.add(gi_next)
            issues.append(
                {
                    "kind": "adjacent_dup",
                    "reason_code": dup_reason,
                    "indices": [gi, gi_next],
                    "start": round(float(cue.start), 3),
                    "end": round(float(nxt.end), 3),
                    "duration": round(max(0.0, float(nxt.end) - float(cue.start)), 3),
                    "gap": round(gap, 3),
                    "char_counts": [len(cue.text.strip()), len(nxt.text.strip())],
                }
            )
            continue

        if gap <= ZERO_GAP_MAX_S:
            merged_chars = len(cue.text.strip()) + len(nxt.text.strip())
            merged_dur = max(0.0, float(nxt.end) - float(cue.start))
            if merged_chars <= MAX_MERGE_CHARS and merged_dur <= MAX_MERGE_DUR_S:
                frag_reason = _zero_gap_reason(cue.text, nxt.text, nk)
                if frag_reason:
                    counts["zero_gap_fragment"] += 1
                    suspect_set.add(gi)
                    suspect_set.add(gi_next)
                    issues.append(
                        {
                            "kind": "zero_gap_fragment",
                            "reason_code": frag_reason,
                            "indices": [gi, gi_next],
                            "start": round(float(cue.start), 3),
                            "end": round(float(nxt.end), 3),
                            "duration": round(merged_dur, 3),
                            "gap": round(gap, 3),
                            "char_counts": [len(cue.text.strip()), len(nxt.text.strip())],
                        }
                    )

    suspect_indices = sorted(suspect_set)
    windows = (
        [
            {"from": w_from, "to": w_to}
            for w_from, w_to in build_structure_windows(
                suspect_indices,
                first_i=base,
                last_i=base + n - 1,
                batch_size=batch_size,
                pad=pad,
            )
        ]
        if n > 0
        else []
    )
    return {
        "total_cues": n,
        "issue_count": len(issues),
        "counts": counts,
        "issues": issues,
        "suspect_indices": suspect_indices,
        "windows": windows,
    }
