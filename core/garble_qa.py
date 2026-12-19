"""双层乱码哨兵与反脑补提醒（纯函数、零框架依赖、全平台确定性一致）。

设计红线：
- **严禁**依赖 macOS ``CFStringTokenizer`` 或任何平台特定分词器，确保 macOS/Linux CI 完全一致；
- **严禁**硬编码单部作品名、角色名、单句台词或特例词表；
- 双轨分歧检测**直接复用** :func:`core.dual_review.build_review` 的时间轴 1:1 对齐结果，
  绝不按 0-based 下标硬比 ``cues[i]`` 与 ``alt_cues[i]``；
- 严格区分 ``error``（高置信、近零误报，触发 ``propose translate`` 硬拦截）与
  ``warn``（软提醒，不阻断）。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Sequence

from .dual_review import build_review, compare_key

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

# 规则 2：孤立 1 字非汉字碎片白名单（日语单字语气/应答/拟声）。
_ORPHAN_EXEMPT_HIRA = set("あいうえおんねよわさなかはふへちっぁぃぅぇぉ")
_ORPHAN_EXEMPT_KATA = {chr(ord(ch) + 0x60) for ch in _ORPHAN_EXEMPT_HIRA if "\u3041" <= ch <= "\u3096"}
_ORPHAN_EXEMPT = _ORPHAN_EXEMPT_HIRA | _ORPHAN_EXEMPT_KATA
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

EXTREME_AB_RATIO = 0.22
MODERATE_AB_RATIO = 0.42
MIN_AB_COMPARE_LEN = 6
MIN_FLUENT_TARGET_LEN = 6


def _is_han_or_alnum(ch: str) -> bool:
    code = ord(ch)
    if 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF:
        return True
    if "0" <= ch <= "9" or "a" <= ch.lower() <= "z":
        return True
    return ch.isdigit()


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
    """扫描字幕集合中的高置信乱码（error）与中度双轨分歧（warn）。

    Args:
        cues: 待扫描字幕列表（切片时传入 ``index_map`` 保持 1-based 全局条号）。
        alt_cues: 可选副引擎字幕，通过 :func:`core.dual_review.build_review` 时间轴 1:1 对齐。
        edited_ids: 实质改写过的 ``cue.id`` 集合，仅豁免 ``extreme_ab_diff``。
        rescued_ranges: 真实写回的急救/重识区间列表，豁免全部 4 类 ``error``。
        handoff_ranges: 人耳交接区间列表，豁免全部 4 类 ``error``。
        dismissed_ids: 显式放行的 ``cue.id`` 集合，豁免全部 4 类 ``error``。
        index_map: 可选 1-based 全局条号映射（长度与 ``cues`` 一致）。
        precomputed_review: 可选已计算好的 ``dual_review.build_review`` 结果
            （要求局部 0 基 ``a_indices``，不可提前传 ``a_map``），传入时直接复用避免重复比对。
    """
    cue_list = list(cues or [])
    edited = {str(cid) for cid in (edited_ids or []) if cid}
    dismissed = {str(cid) for cid in (dismissed_ids or []) if cid}
    rescued = list(rescued_ranges or [])
    handoff = list(handoff_ranges or [])

    ab_diff_by_local_idx: dict[int, dict] = {}
    if precomputed_review is not None:
        review = precomputed_review
    elif alt_cues:
        review = build_review(cue_list, list(alt_cues), ignore_punct=True)
    else:
        review = None
    if review is not None:
        for row in review.get("rows") or []:
            if row.get("kind") != "diff":
                continue
            if row.get("kana_only"):
                continue
            a_indices = row.get("a_indices") or []
            if not a_indices:
                continue
            ab_diff_by_local_idx[int(a_indices[0])] = row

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

        # 规则 2：孤立 1 字非汉字碎片
        stripped = _STRIP_FOR_ORPHAN_RE.sub("", text)
        if len(stripped) == 1:
            ch = stripped[0]
            if not _is_han_or_alnum(ch) and ch not in _ORPHAN_EXEMPT:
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
                            kind="orphan_1char",
                            detail=f"孤立单字碎片：{ch}",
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

        # 规则 4 / warn：双轨分歧（复用 build_review 时间轴 1:1 对齐结果）
        diff_row = ab_diff_by_local_idx.get(local_i)
        if diff_row is not None:
            key_len = len(compare_key(text, ignore_punct=True))
            ratio = float(diff_row.get("ratio") or 0.0)
            if key_len >= MIN_AB_COMPARE_LEN:
                if ratio < EXTREME_AB_RATIO:
                    if full_exempt or cue_id in edited:
                        exempted += 1
                    else:
                        errors.append(
                            _make_item(
                                cue_id=cue_id,
                                cue_index=cue_index,
                                start=start,
                                end=end,
                                severity="error",
                                kind="extreme_ab_diff",
                                detail=f"双轨极端分歧（ratio={ratio:.2f}）",
                                text=text,
                            )
                        )
                elif ratio < MODERATE_AB_RATIO:
                    warnings.append(
                        _make_item(
                            cue_id=cue_id,
                            cue_index=cue_index,
                            start=start,
                            end=end,
                            severity="warn",
                            kind="moderate_ab_diff",
                            detail=f"双轨中度分歧（ratio={ratio:.2f}）",
                            text=text,
                        )
                    )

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
