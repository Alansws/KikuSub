"""双引擎顺序协同：把副稿里「主稿没有、且可信」的补漏候选筛出来。

P2 的顺序协同不是把两稿直接混在一起，而是：

1. Pass A（主引擎）写主稿；
2. Pass B（副引擎）写只读第二列；
3. 只把 B 的 ``only_b`` 行里**时间对不上主稿、文本也不与主稿任何一句重复**的
   条目，作为 ``ensemble`` 建议送进质检队列，由用户逐条采纳。

这个模块只做第 3 步的纯函数部分（无 IO / 无模型 / 无 UI），对齐复用
``core.dual_review.build_review``——复核页与补漏建议必须看到同一份差异，
不允许再写一套「哪句算漏」的判断。
"""

from __future__ import annotations

import re
import unicodedata

from .dual_review import build_review, compare_key, fold_kana, normalize_text, text_similarity
from .retry_quality import is_sfx_text
from .subtitles import SubtitleCue

#: 少于两个字或短于这个时长的候选，多半是呼吸/切分碎片，不进队列。
MIN_TEXT_CHARS = 2
MIN_DURATION_S = 0.35
#: 单次任务最多送这么多条建议，避免长片把质检队列刷爆。
MAX_SUGGESTIONS = 50
#: 副稿文本在主稿里已有高度相似句时，视为断句差异而非漏句。
DUPLICATE_SIMILARITY = 0.85
#: 只在候选句前后这个邻域里比对主稿相似句：长片里「はい」这类短句会重复出现，
#: 全片比对会把后面真正的新漏句误杀。
LOCAL_DEDUPE_S = 5.0
#: 紧邻主稿前后 2 秒内，若候选归一文本是主稿邻句的尾缀或子串，视为切分漂移重复。
ADJACENT_CONTAIN_S = 2.0
#: 与主稿任何字幕的时间交集达到「候选时长的 20%」或「0.15s」就绝不作为补漏：
#: 否则采纳后会在核对台产生重叠双字幕，应该留在 DualView 里当断句差异看。
PRIMARY_OVERLAP_RATIO = 0.20
PRIMARY_OVERLAP_MIN_S = 0.15
#: 纯发声碎片（喘息/笑声/拟声）不进补漏队列：它们属于 nonverbal 质检，
#: 作为台词插回核对台只会制造噪声。保守地只识别「ん/ふ/っ/ー/…」这类无实义音。
_VOCALIZATION_CHARS = set("んふっッー〜~…、。！？!? 　")
_EXTRA_TRIM_RE = re.compile(r"[\.\-—―~～♪♫\"'`]+")


def _clean_key(text: str) -> str:
    """轻量文本归一：去标点空白 + 片假名转平假名，用于邻句去重与尾缀/子串包含判重。"""
    return _EXTRA_TRIM_RE.sub("", fold_kana(compare_key(text, ignore_punct=True)))


def _content_chars(text: str) -> int:
    """只数字母/数字/假名/汉字；标点、省略号、空白不算「有台词」。"""
    return sum(1 for ch in str(text or "") if unicodedata.category(ch)[0] in {"L", "N"})


def _is_vocalization_only(text: str) -> bool:
    compact = "".join(ch for ch in str(text or "") if not ch.isspace())
    if not compact:
        return True
    if len(compact) <= 4 and all(ch in _VOCALIZATION_CHARS for ch in compact):
        return True
    # 拟声/喘息判定统一复用 core.retry_quality.is_sfx_text，避免维护两份词表漏掉 すー/はー 等喘息。
    return is_sfx_text(text)


def _nearest_text(cue: SubtitleCue, cues: list[SubtitleCue]) -> str:
    """找时间上最近的主稿句子，只用于队列里给用户一个对照。"""
    if not cues:
        return ""
    centre = (cue.start + cue.end) / 2.0
    nearest = min(
        cues,
        key=lambda item: abs((item.start + item.end) / 2.0 - centre),
    )
    return nearest.text


def _overlaps_primary(cue: SubtitleCue, primary: list[SubtitleCue]) -> bool:
    """候选是否与主稿字幕有明显时间交集。

    这类候选多半只是两边断句点不同；一旦作为补漏插回，就会和主稿那条叠在一起。
    """
    duration = max(0.0, float(cue.end) - float(cue.start))
    if duration <= 0:
        return False
    for other in primary:
        overlap = min(float(cue.end), float(other.end)) - max(
            float(cue.start), float(other.start)
        )
        if overlap <= 0:
            continue
        if overlap / duration >= PRIMARY_OVERLAP_RATIO or overlap >= PRIMARY_OVERLAP_MIN_S:
            return True
    return False


def _similar_nearby_in_primary(
    text: str,
    cue: SubtitleCue,
    primary: list[SubtitleCue],
    *,
    window_s: float = LOCAL_DEDUPE_S,
    contain_window_s: float = ADJACENT_CONTAIN_S,
) -> bool:
    """只在候选句 ±window_s 内找主稿相似句，并在 ±contain_window_s 内拦截尾缀/子串漂移重复。"""
    target = normalize_text(text)
    target_key = _clean_key(text)
    if not target or not target_key:
        return True
    cue_s = float(cue.start)
    cue_e = float(cue.end)
    for other in primary:
        other_s = float(other.start)
        other_e = float(other.end)
        if other_e < cue_s - window_s:
            continue
        if other_s > cue_e + window_s:
            continue
        other_key = _clean_key(other.text)
        if (
            text_similarity(target, other.text) >= DUPLICATE_SIMILARITY
            or (other_key and text_similarity(target_key, other_key) >= DUPLICATE_SIMILARITY)
        ):
            return True
        gap = max(0.0, cue_s - other_e, other_s - cue_e)
        if gap <= contain_window_s and len(target_key) >= 2 and other_key and target_key in other_key:
            return True
    return False


def build_ensemble_suggestions(
    primary: list[SubtitleCue],
    secondary: list[SubtitleCue],
    *,
    engine: str = "",
    limit: int = MAX_SUGGESTIONS,
) -> list[dict]:
    """返回可直接当作 ``ensemble`` 质检项的补漏候选（按时间排序）。

    每个 item 的字段与 ``core.audit`` 的 item 对齐：
    ``start / end / text / engine / reason / nearest_a / duration``。
    """
    primary = list(primary or [])
    secondary = list(secondary or [])
    if not secondary or limit <= 0:
        return []

    review = build_review(primary, secondary)
    out: list[dict] = []
    recent: list[tuple[float, str]] = []
    for row in review["rows"]:
        if row["kind"] != "only_b":
            continue
        indices = row.get("b_indices") or []
        if not indices:
            continue
        cue = secondary[int(indices[0])]
        text = str(cue.text or "").strip()
        normalized = _clean_key(text) or normalize_text(text)
        duration = max(0.0, float(cue.end) - float(cue.start))
        if (
            _content_chars(text) < MIN_TEXT_CHARS
            or duration < MIN_DURATION_S
            or _is_vocalization_only(text)
        ):
            continue
        if _overlaps_primary(cue, primary):
            continue
        if _similar_nearby_in_primary(text, cue, primary):
            continue
        # 副稿自身只在 ±LOCAL_DEDUPE_S 内去重：远距离同文重复是正常台词。
        if any(
            abs(float(cue.start) - start) <= LOCAL_DEDUPE_S and normalized == seen_text
            for start, seen_text in recent
        ):
            continue
        recent.append((float(cue.start), normalized))
        out.append({
            "start": round(float(cue.start), 3),
            "end": round(float(cue.end), 3),
            "duration": round(duration, 2),
            "text": text,
            "engine": str(engine or ""),
            "reason": "only_b",
            "nearest_a": _nearest_text(cue, primary),
        })

    out.sort(key=lambda item: (item["start"], item["end"]))
    return out[:limit]
