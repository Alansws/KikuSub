"""零正文候选字幕质量评估（供敏感模式盲操 `retry` 识别拟声词/喘息/复读幻觉）。

纯内核模块，零 FastAPI / UI / 模型依赖：
- 仅返回纯数值与枚举标签（``quality_flag``），**绝不回传任何台词正文**；
- 解决敏感零泄露模式下 Agent 只能看到 ``cue_count / char_count``、无法分辨
  Whisper 补漏吐出的是真台词还是 ``れろれろ… / すぅ… / くちゅ / くれて… x6``
  这类拟声喘息与复读循环幻觉的痛点。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .garble_qa import has_objective_garble
from .nonverbal import (
    clean_nonverbal_text as _clean_text,
    is_sfx_text,
)

_KANJI_OR_DIGIT_RE = re.compile(r"[\u4e00-\u9fff0-9０-９]")
# 日语正字法中绝不会合法位于句首/词首的假名（平/片假名小假名、促音、を/ヲ、长音符，截断残片特征）
_ILLEGAL_ONSET_RE = re.compile(r"^[をっゃゅょぁぃぅぇぉヲッャュョァィゥェォー]")


def _cue_text(cue: Any) -> str:
    if isinstance(cue, str):
        return cue
    if isinstance(cue, dict):
        return str(cue.get("text") or "")
    return str(getattr(cue, "text", "") or "")


def _cue_duration(cue: Any) -> float | None:
    if isinstance(cue, dict):
        s, e = cue.get("start"), cue.get("end")
    else:
        s, e = getattr(cue, "start", None), getattr(cue, "end", None)
    if s is None or e is None:
        return None
    try:
        return max(0.0, float(e) - float(s))
    except (TypeError, ValueError):
        return None


def _is_stretched_hallucination(cleaned: str, dur: float | None) -> bool:
    """单条非拟声文本 <=2 字却拉伸 >=2.5s，属典型 Whisper 长静音幻觉（如 #410「輪…」5s）。"""
    return bool(cleaned) and dur is not None and len(cleaned) <= 2 and dur >= 2.5


def _is_sfx_or_moan(raw_text: str, cleaned: str) -> bool:
    if not cleaned:
        return True
    return is_sfx_text(raw_text)


def _has_lexical_anchor(cleaned: str) -> bool:
    """是否包含汉字、数字（如倒计时）或 ≥2 字的非拟声词。"""
    if not cleaned:
        return False
    if _KANJI_OR_DIGIT_RE.search(cleaned):
        return True
    return len(cleaned) >= 2


def _near_duplicate(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= 2 and short in long_ and (len(short) / max(1, len(long_))) >= 0.6:
        return True
    return False


def filter_noisy_cues(cues: Iterable[Any]) -> tuple[list[Any], int]:
    """按条筛除纯标点、纯拟声/喘息与长静音拉伸幻觉，返回 ``(保留列表, 丢弃条数)``。"""
    kept: list[Any] = []
    dropped = 0
    for cue in cues or []:
        raw = _cue_text(cue)
        cleaned = _clean_text(raw)
        dur = _cue_duration(cue)
        if not cleaned or _is_sfx_or_moan(raw, cleaned) or _is_stretched_hallucination(cleaned, dur):
            dropped += 1
            continue
        kept.append(cue)
    return kept, dropped


def assess_retry_cues(cues: Iterable[Any]) -> dict[str, Any]:
    """对候选重识字幕计算零正文质量指标。"""
    cue_list = list(cues or [])
    total = len(cue_list)
    if total == 0:
        return {
            "cue_count": 0,
            "effective_char_count": 0,
            "punct_only_count": 0,
            "short_cue_count": 0,
            "sfx_moan_count": 0,
            "sfx_moan_ratio": 0.0,
            "stretched_hallucination_count": 0,
            "dup_adjacent_count": 0,
            "repeat_cue_ratio": 0.0,
            "garble_count": 0,
            "illegal_onset_count": 0,
            "quality_flag": "empty",
        }

    effective_chars = 0
    punct_only = 0
    short_cues = 0
    sfx_moans = 0
    stretched = 0
    dup_adjacent = 0
    lexical_hits = 0
    garble_hits = 0
    illegal_onset_hits = 0
    prev_clean = ""

    for cue in cue_list:
        raw = _cue_text(cue)
        cleaned = _clean_text(raw)
        dur = _cue_duration(cue)
        effective_chars += len(cleaned)
        if has_objective_garble(raw):
            garble_hits += 1
        if not cleaned:
            punct_only += 1
        else:
            if _ILLEGAL_ONSET_RE.match(cleaned):
                illegal_onset_hits += 1
            if len(cleaned) <= 2:
                short_cues += 1
            is_sfx = _is_sfx_or_moan(raw, cleaned)
            if is_sfx:
                sfx_moans += 1
            elif _is_stretched_hallucination(cleaned, dur):
                stretched += 1
            elif _has_lexical_anchor(cleaned):
                lexical_hits += 1
            if prev_clean and _near_duplicate(prev_clean, cleaned):
                dup_adjacent += 1
            prev_clean = cleaned

    noise_ratio = round((punct_only + sfx_moans) / total, 3)
    bad_ratio = round((punct_only + sfx_moans + stretched) / total, 3)
    repeat_ratio = round(dup_adjacent / total, 3)

    if effective_chars == 0 or punct_only == total:
        flag = "weak"
    elif (total >= 3 and repeat_ratio >= 0.35) or dup_adjacent >= 3:
        flag = "repetitive"
    elif (total >= 2 and noise_ratio >= 0.50) or (total == 1 and sfx_moans == 1):
        # 无论长短，单条或 >=50% 为纯拟声/喘息一律标 noisy_sfx
        flag = "noisy_sfx"
    elif stretched > 0 and (lexical_hits == 0 or (total >= 2 and bad_ratio >= 0.50)):
        # Whisper 长静音拉伸幻觉（如 <=2 字拉伸 >=2.5s）：混杂拟声标 noisy_sfx，否则标 weak
        flag = "noisy_sfx" if sfx_moans > 0 else "weak"
    elif lexical_hits == 0 and effective_chars < 4:
        # 仅在无汉字/数字/有效短词且极短时才判 weak，不误杀「変態…」「ダメ…」「なに?」「7」
        flag = "weak"
    elif garble_hits > 0 or (total > 0 and illegal_onset_hits == total):
        # 含客观乱码或全部候选均以非法句首假名开头（截断残片）：降级 weak 以稳定触发 Tier 3
        flag = "weak"
    else:
        flag = "clean"

    return {
        "cue_count": total,
        "effective_char_count": effective_chars,
        "punct_only_count": punct_only,
        "short_cue_count": short_cues,
        "sfx_moan_count": sfx_moans,
        "sfx_moan_ratio": noise_ratio,
        "stretched_hallucination_count": stretched,
        "dup_adjacent_count": dup_adjacent,
        "repeat_cue_ratio": repeat_ratio,
        "garble_count": garble_hits,
        "illegal_onset_count": illegal_onset_hits,
        "quality_flag": flag,
    }


def is_auto_adoptable_ensemble(cues: Iterable[Any]) -> bool:
    """判断双引擎补漏候选是否足够可靠、允许 `qa triage --auto-adopt` 无人值守自动采纳。

    在 `assess_retry_cues(cues)["quality_flag"] == "clean"` 的基础上，额外拦截
    无汉字/数字且有效字数 <= 6 的单条纯假名短碎片（如 `どう`、`すーのくせに、`），避免无上下文误插；
    这类条目保留在 `pending` 队列中，供 Agent 在 `cues --with-b` 窗口内结合上下文人工判定。
    """
    cue_list = list(cues or [])
    if not cue_list:
        return False
    assess = assess_retry_cues(cue_list)
    if str(assess.get("quality_flag") or "") != "clean":
        return False
    if len(cue_list) == 1:
        cleaned = _clean_text(_cue_text(cue_list[0]))
        if _ILLEGAL_ONSET_RE.match(cleaned):
            return False
        if len(cleaned) <= 6 and not _KANJI_OR_DIGIT_RE.search(cleaned):
            return False
    return True
