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

from .dual_review import fold_kana

_PUNCT_SPACE_RE = re.compile(r"[\s…\.\-—―~～、。，．！？!?♪♫・『』「」()（）【】\"'`]+")
# 连续重复 2–4 个假名音节（如 れろれろれろ、ぴくぴく、カリカリカリ、しこしこしこ、はぁはぁ）
# 或单假名重复 ≥3 次（如 あああ、んんんっ），且尾部仅允许拖长音/促音，避免误伤「いいよ」「おおきい」「ここだよ」。
_KANA_LOOP_RE = re.compile(
    r"^(?:([ぁ-んァ-ヶーっッ]{2,4})\1+|([ぁ-んァ-ヶ])\2{2,})[ーっッぁぃぅぇぉァィゥェォ]*$"
)
_TAIL_ELONG_RE = re.compile(r"[ーっッぁぃぅぇぉァィゥェォ]+$")
_SINGLE_KANA_FILLER = frozenset("んあいうえおはふうすっぁぃぅぇぉンアイウエオハフウスッ")
_KANJI_OR_DIGIT_RE = re.compile(r"[\u4e00-\u9fff0-9０-９]")
# 常见纯拟声/喘息/气声短词（去标点后完全匹配或以空格/逗号拼接）
_SFX_TOKENS = frozenset(
    {
        "ん",
        "んん",
        "んっ",
        "んー",
        "んむ",
        "んむぅ",
        "んんっ",
        "んふ",
        "んふっ",
        "あ",
        "あっ",
        "あぁ",
        "ああ",
        "あー",
        "あむ",
        "あむぅ",
        "はぁ",
        "はぁっ",
        "はあ",
        "はっ",
        "はー",
        "はむ",
        "はむぅ",
        "ふぅ",
        "ふぅっ",
        "ふう",
        "ふっ",
        "ふー",
        "すぅ",
        "すぅっ",
        "すう",
        "すっ",
        "すー",
        "ちゅ",
        "ちゅっ",
        "ちゅぅ",
        "ちゅう",
        "ちゅぱ",
        "ちゅぷ",
        "ちゅぷっ",
        "ちゅる",
        "ちゅるっ",
        "ちゅるる",
        "ちゅるるっ",
        "くちゅ",
        "ぐちゅ",
        "ぷちゅ",
        "ぷちゅっ",
        "ぬちゅ",
        "ぬちゅっ",
        "ずぷ",
        "ずぷっ",
        "ぴちゃ",
        "びちゃ",
        "ぴく",
        "れろ",
        "れろっ",
        "れろぉ",
        "ぺろ",
        "ぺろっ",
        "ぱく",
        "ぱくっ",
        "ごく",
        "ごくっ",
        "じゅる",
        "じゅるっ",
        "じゅるる",
        "じゅるるっ",
        "ぢゅぷ",
        "ぢゅぷっ",
        "ぢゅる",
        "ぢゅるる",
        "ぢゅるるっ",
        "くちゅる",
        "くちゅるっ",
        "しこ",
        "しゅこ",
        "かり",
        "カリ",
        "クリ",
        "えっ",
        "うっ",
        "うぅ",
        "うー",
        "くっ",
        "ひゃっ",
        "やっ",
    }
)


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


def _clean_text(text: str) -> str:
    return _PUNCT_SPACE_RE.sub("", str(text or "")).strip()


def _is_stretched_hallucination(cleaned: str, dur: float | None) -> bool:
    """单条非拟声文本 <=2 字却拉伸 >=2.5s，属典型 Whisper 长静音幻觉（如 #410「輪…」5s）。"""
    return bool(cleaned) and dur is not None and len(cleaned) <= 2 and dur >= 2.5


def _is_sfx_part(part: str) -> bool:
    if not part:
        return True
    folded = fold_kana(part)
    if part in _SFX_TOKENS or folded in _SFX_TOKENS or bool(_KANA_LOOP_RE.match(part)):
        return True
    base = _TAIL_ELONG_RE.sub("", part)
    base_folded = fold_kana(base)
    if base and (
        base in _SFX_TOKENS
        or base_folded in _SFX_TOKENS
        or bool(_KANA_LOOP_RE.match(base))
    ):
        return True
    # 仅将单个假名语气/气声（含拖长音如 すー / はー / ふーっ）视作拟声，
    # 绝不误伤 2 字真实短词（如 なに? / ダメ… / いい）
    if len(base) == 1 and base in _SINGLE_KANA_FILLER:
        return True
    if len(part) == 1 and part in _SINGLE_KANA_FILLER:
        return True
    return False


def _is_sfx_or_moan(raw_text: str, cleaned: str) -> bool:
    if not cleaned:
        return True
    if _is_sfx_part(cleaned):
        return True
    # 按标点切段后若每一小段都是拟声/假名循环，无论总字数多长均判为纯拟声
    parts = [p for p in _PUNCT_SPACE_RE.split(raw_text) if p]
    if parts and all(_is_sfx_part(p) for p in parts):
        return True
    return False


def is_sfx_text(text: str) -> bool:
    """判断单句文本是否属于纯拟声词/喘息/空白。"""
    cleaned = _clean_text(text)
    return _is_sfx_or_moan(str(text or ""), cleaned)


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
            "quality_flag": "empty",
        }

    effective_chars = 0
    punct_only = 0
    short_cues = 0
    sfx_moans = 0
    stretched = 0
    dup_adjacent = 0
    lexical_hits = 0
    prev_clean = ""

    for cue in cue_list:
        raw = _cue_text(cue)
        cleaned = _clean_text(raw)
        dur = _cue_duration(cue)
        effective_chars += len(cleaned)
        if not cleaned:
            punct_only += 1
        else:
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
        "quality_flag": flag,
    }
