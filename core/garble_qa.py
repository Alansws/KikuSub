"""乱码哨兵与反脑补提醒（纯函数、零框架依赖、全平台确定性一致）。

设计红线：
- **严禁**依赖 macOS ``CFStringTokenizer`` 或任何平台特定分词器，确保 macOS/Linux CI 完全一致；
- **严禁**硬编码单部作品名、角色名、单句台词或特例词表；
- 仅保留两条客观硬伤 ``error`` 规则（触发 ``propose translate`` 硬拦截）：
  1. ``kana_repeat_4+``：异常同假名 4 连及以上重复（已豁免长音/拖音/笑声/拟声假名）；
  2. ``corrupt_or_foreign_script``：编码损坏/替换符/控制字符或跨语种乱码幻觉。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Sequence

from .nonverbal import is_sfx_text

# 跨行促音拆字警告辅助正则
_TRAILING_PUNCT_RE = re.compile(r"[。、．，,\.…・!！?？\s]+$")
_LEADING_JP_RE = re.compile(r"^[\s「『（(【\[]*[\u3040-\u30ff\u4e00-\u9fff]")

# 规则 1：异常同假名 4 连及以上重复时排除日语正常长音 / 拖音 / 笑声 / 拟声假名。
_KANA_REPEAT_EXEMPT = set(
    "ー〜～っッ"
    "あいうえおん"
    "アイウエオン"
    "ぁぃぅぇぉ"
    "ァィゥェォ"
    "ふはひへほ"
    "フハヒヘホ"
    "るル"
)
_KANA_REPEAT_RE = re.compile(r"([\u3041-\u3096\u30a1-\u30f6])\1{3,}")

# 标点与空白剥离正则（供规则 3 判断异常外语短串使用）。
_STRIP_FOR_ORPHAN_RE = re.compile(
    r"[\s\u3000、。，．,.!！?？…‥・:：;；「」『』（）()【】〔〕“”‘’\"'`\-—―ー〜～♪♫]+"
)

# 规则 3：异常外语脚本（Whisper 跨语种乱码幻觉）Unicode 区间：
# 泰文 / 西里尔 / 阿拉伯 / 天城文 / 谚文。
_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u0400-\u04ff"  # Cyrillic
    r"\u0600-\u06ff"   # Arabic
    r"\u0900-\u097f"   # Devanagari
    r"\u0e00-\u0e7f"   # Thai
    r"\uac00-\ud7af"   # Hangul Syllables
    r"\u1100-\u11ff"   # Hangul Jamo
    r"\u3130-\u318f]"  # Hangul Compatibility Jamo
)
_CJK_OR_KANA_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")

# 译文反脑补检测：去除常见标点与空白后统计实字长度。
_TARGET_CLEAN_RE = re.compile(
    r"[\s\u3000、。，．,.!！?？…‥・:：;；「」『』（）()【】〔〕“”‘’\"'`\-—―ー〜～♪♫]+"
)

MIN_FLUENT_TARGET_LEN = 6


def _has_corrupt_char(text: str) -> bool:
    for ch in text:
        if ch == "\ufffd":
            return True
        if ch in "\n\r\t":
            continue
        if unicodedata.category(ch).startswith("C"):
            return True
    return False


def _has_foreign_script_hallucination(text: str) -> bool:
    foreign = _FOREIGN_SCRIPT_RE.findall(text)
    if not foreign:
        return False
    cjk_kana = _CJK_OR_KANA_RE.findall(text)
    if cjk_kana:
        return True
    stripped = _STRIP_FOR_ORPHAN_RE.sub("", text)
    return len(stripped) <= 12


def has_objective_garble(text: str) -> bool:
    """判定单段文本是否命中客观乱码规则（复用 ``scan_garble_cues`` 同一口径）。"""
    raw = str(text or "")
    if not raw:
        return False
    for m in _KANA_REPEAT_RE.finditer(raw):
        if m.group(1) not in _KANA_REPEAT_EXEMPT:
            return True
    return _has_corrupt_char(raw) or _has_foreign_script_hallucination(raw)


def _range_overlaps(start: float, end: float, ranges: Sequence[tuple[float, float]]) -> bool:
    for raw_s, raw_e in ranges:
        lo, hi = (float(raw_s), float(raw_e))
        if hi < lo:
            lo, hi = hi, lo
        if end >= lo and start <= hi:
            return True
    return False


def _make_item(
    *,
    cue_id: str,
    cue_index: int,
    start: float,
    end: float,
    severity: str,
    kind: str,
    detail: str,
    text: str,
) -> dict:
    return {
        "id": f"{kind}:{cue_id}",
        "cue_id": cue_id,
        "cue_index": cue_index,
        "start": round(float(start), 3),
        "end": round(float(end), 3),
        "severity": severity,
        "kind": kind,
        "detail": detail,
        "text": text,
    }


def scan_garble_cues(
    cues,
    alt_cues=None,
    *,
    edited_ids: Iterable[str] | None = None,
    rescued_ranges: Sequence[tuple[float, float]] | None = None,
    handoff_ranges: Sequence[tuple[float, float]] | None = None,
    dismissed_ids: Iterable[str] | None = None,
    index_map: list[int] | None = None,
    precomputed_review: dict | None = None,
) -> dict:
    """扫描字幕集合中的高置信客观乱码（error）。

    Args:
        cues: 待扫描字幕列表（切片时传入 ``index_map`` 保持 1-based 全局条号）。
        alt_cues: 兼容保留参数（已忽略）。
        edited_ids: 兼容保留参数（已忽略）。
        rescued_ranges: 真实写回的急救/重识区间列表，豁免乱码 ``error``。
        handoff_ranges: 人耳交接区间列表，豁免乱码 ``error``。
        dismissed_ids: 显式放行的 ``cue.id`` 集合，豁免乱码 ``error``。
        index_map: 可选 1-based 全局条号映射（长度与 ``cues`` 一致）。
        precomputed_review: 兼容保留参数（已忽略）。
    """
    _ = (alt_cues, edited_ids, precomputed_review)
    cue_list = list(cues or [])
    dismissed = {str(cid) for cid in (dismissed_ids or []) if cid}
    rescued = list(rescued_ranges or [])
    handoff = list(handoff_ranges or [])

    errors: list[dict] = []
    warnings: list[dict] = []
    exempted = 0

    for local_i, cue in enumerate(cue_list):
        cue_id = str(getattr(cue, "id", "") or f"idx:{local_i + 1}")
        cue_index = (
            int(index_map[local_i])
            if (index_map is not None and local_i < len(index_map))
            else (local_i + 1)
        )
        start = float(getattr(cue, "start", 0.0) or 0.0)
        end = float(getattr(cue, "end", start) or start)
        text = str(getattr(cue, "text", "") or "")

        full_exempt = (
            cue_id in dismissed
            or _range_overlaps(start, end, rescued)
            or _range_overlaps(start, end, handoff)
        )

        # 规则 1：异常同假名 4 连及以上重复
        repeat_hit = None
        for m in _KANA_REPEAT_RE.finditer(text):
            if m.group(1) not in _KANA_REPEAT_EXEMPT:
                repeat_hit = m.group(0)
                break
        if repeat_hit:
            if full_exempt:
                exempted += 1
            else:
                errors.append(
                    _make_item(
                        cue_id=cue_id,
                        cue_index=cue_index,
                        start=start,
                        end=end,
                        severity="error",
                        kind="kana_repeat_4+",
                        detail=f"异常同假名重复：{repeat_hit}",
                        text=text,
                    )
                )

        # 规则 3：损坏控制符 / 跨语种乱码幻觉
        if _has_corrupt_char(text) or _has_foreign_script_hallucination(text):
            if full_exempt:
                exempted += 1
            else:
                detail = "包含替换符或控制字符" if _has_corrupt_char(text) else "疑似混入异常外语脚本乱码"
                errors.append(
                    _make_item(
                        cue_id=cue_id,
                        cue_index=cue_index,
                        start=start,
                        end=end,
                        severity="error",
                        kind="corrupt_or_foreign_script",
                        detail=detail,
                        text=text,
                    )
                )

        # 规则 4（warn）：疑似跨行促音拆字（不入 errors，不阻塞任何门禁）
        if not full_exempt and local_i + 1 < len(cue_list):
            stripped = _TRAILING_PUNCT_RE.sub("", text)
            next_cue = cue_list[local_i + 1]
            if (
                len(stripped) >= 2
                and not is_sfx_text(text)
                and stripped.endswith(("っ", "ッ"))
                and float(getattr(next_cue, "start", 0.0) or 0.0) - end <= 0.05
                and bool(_LEADING_JP_RE.match(str(getattr(next_cue, "text", "") or "")))
            ):
                next_cue_index = (
                    int(index_map[local_i + 1])
                    if (index_map is not None and local_i + 1 < len(index_map))
                    else (local_i + 2)
                )
                warn_item = _make_item(
                    cue_id=cue_id,
                    cue_index=cue_index,
                    start=start,
                    end=end,
                    severity="warn",
                    kind="split_sokuon_boundary",
                    detail="疑似促音处跨行拆字，请检查是否需与下句合并",
                    text=text,
                )
                warn_item["next_cue_index"] = next_cue_index
                warnings.append(warn_item)

    return {
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "error": len(errors),
            "warn": len(warnings),
            "total": len(errors) + len(warnings),
            "exempted": exempted,
        },
    }


def lint_translation_hallucination(
    items: Sequence[dict],
    garble_indices: Iterable[int],
) -> list[dict]:
    """检测「原文疑似乱码但译文却非常流畅」的反脑补提醒（只告警不阻断）。"""
    flagged = {int(i) for i in (garble_indices or [])}
    if not flagged:
        return []
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        raw_i = item.get("i")
        if raw_i is None:
            continue
        idx = int(raw_i)
        if idx not in flagged:
            continue
        after = str(item.get("after") or "")
        if len(_TARGET_CLEAN_RE.sub("", after)) >= MIN_FLUENT_TARGET_LEN:
            out.append(
                {
                    "i": idx,
                    "kind": "source_garble_fluent_target",
                    "message": "原文疑似乱码但译文流畅，请先核查并回修原文",
                }
            )
    return out
