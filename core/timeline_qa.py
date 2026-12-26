"""时间轴物理可读性与专名/漏翻/单行过长质检纯函数内核（零框架依赖）。

与前端 ``desktop/renderer/src/lib/timelineQa.ts`` 保持 100% 同口径：
- 完整覆盖全部 11 类规则：``cps`` / ``flash`` / ``ghost`` / ``overlap`` / ``gap`` /
  ``newline`` / ``charset`` / ``omit`` / ``glossary`` / ``untranslated`` / ``cpl``；
- 统一采用 **DLsite 官方规范**作为唯一默认体检标准（全 11 类启用、`1.0s–12.0s`、
  多人对白 ``- `` 换行豁免），保留 ``preset`` 入参与 ``LANG_PROFILES`` 常量向后兼容；
- 舍入统一采用 ``int(math.floor(x + 0.5))`` 对齐 JS ``Math.round``（避免 Python 银行家舍入
  在 ``*.5`` 边界差 1ms 导致前后端 ``id`` 或 ``deltaMs`` 漂移）；
- 仅依赖标准库与 :class:`core.subtitles.SubtitleCue`，冷导入零 torch / FastAPI 依赖。
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from core.subtitles import SubtitleCue

ALL_KINDS: tuple[str, ...] = (
    "cps",
    "flash",
    "ghost",
    "overlap",
    "gap",
    "newline",
    "charset",
    "omit",
    "glossary",
    "untranslated",
    "cpl",
)


@dataclass(frozen=True)
class LangProfile:
    cps: float
    cps_hard: float
    min_dur: float
    min_dur_hard: float
    max_dur: float
    label: str


LANG_PROFILES: dict[str, LangProfile] = {
    "zh": LangProfile(cps=12.0, cps_hard=16.0, min_dur=0.7, min_dur_hard=0.35, max_dur=7.0, label="中文"),
    "ja": LangProfile(cps=10.0, cps_hard=13.0, min_dur=0.35, min_dur_hard=0.2, max_dur=7.0, label="日文"),
    "en": LangProfile(cps=22.0, cps_hard=28.0, min_dur=0.7, min_dur_hard=0.35, max_dur=7.0, label="英文"),
}

DLSITE_LANG_PROFILES: dict[str, LangProfile] = {
    "zh": LangProfile(cps=12.0, cps_hard=16.0, min_dur=1.0, min_dur_hard=0.25, max_dur=12.0, label="中文"),
    "ja": LangProfile(cps=10.0, cps_hard=13.0, min_dur=1.0, min_dur_hard=0.25, max_dur=12.0, label="日文"),
    "en": LangProfile(cps=22.0, cps_hard=28.0, min_dur=1.0, min_dur_hard=0.25, max_dur=12.0, label="英文"),
}

CPL_LIMITS: dict[str, int] = {
    "zh": 26,
    "ja": 28,
    "en": 52,
}

LATIN_WORD_WEIGHT = 2.5
DIGIT_WEIGHT = 0.5
MIN_CPS_DURATION = 0.001
APOSTROPHES = {"'", "\u2019"}

_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HAN_RE = re.compile(r"[\u3400-\u9fff]")
_CJK_OR_KANA_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]")
_ASS_OVERRIDE_RE = re.compile(r"\{[^}]*\}")
_STYLE_TAG_RE = re.compile(r"</?[ibu]>", re.IGNORECASE)
_MULTI_SPEAKER_LINE_RE = re.compile(r"^\s*(?:[-－—]|ー\s)")
_CTRL_CHARS_RE = re.compile(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]")
_ASS_OVERRIDE_STRICT_RE = re.compile(r"\{\\[^}]+\}")
_HTML_TAG_RE = re.compile(r"</?(?:i|b|u|font|span|br)\b[^>]*>", re.IGNORECASE)
_SIGNATURE_RE = re.compile(
    r"\btranslated\s+by\b|译者\s*[:：]|翻译\s*[:：]\s*\S+|訳\s*[:：]",
    re.IGNORECASE,
)
_EN_BAD_PUNCT_RE = re.compile(r"[“”‘’＂＇，。！？；：（）【】]")
_OMIT_WHOLE_RE = re.compile(
    r"^(?:[\s（(【\[「『]*(?:以下略|同上|略|省略|同前|略同|ditto|same as above)[\s）)】\]」』。\.…]*)+$",
    re.IGNORECASE,
)
_OMIT_INLINE_RE = re.compile(r"(?:（|\(|【|\[)\s*(?:以下略|同上|省略)\s*(?:）|\)|】|\])")
_ASCII_ALNUM_ONLY_RE = re.compile(r"^[A-Za-z0-9]+$")
_KANA_LETTER_RUN_RE = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]{2,}")


def _js_round(value: float) -> int:
    """对齐 JS ``Math.round``（半向 +∞ 舍入，避免 Python 银行家舍入在 *.5 处漂移）。"""
    return int(math.floor(float(value) + 0.5))


def _round3(value: float) -> float:
    return _js_round(float(value) * 1000.0) / 1000.0


def _fmt_num(value: float) -> str:
    """对齐 JS ``String(round3(v))``，确保前后端 ``id`` 完全一致。"""
    v = _round3(value)
    if v == 0.0:
        return "0"
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _cue_fields(cue: SubtitleCue | Mapping[str, Any]) -> tuple[float, float, str]:
    if isinstance(cue, Mapping):
        return (
            float(cue.get("start", 0.0) or 0.0),
            float(cue.get("end", 0.0) or 0.0),
            str(cue.get("text") or ""),
        )
    return (float(cue.start), float(cue.end), str(cue.text or ""))


def _entity_fields(ent: Any) -> tuple[str, str, list[str]]:
    if isinstance(ent, Mapping):
        canonical = str(ent.get("canonical") or "").strip()
        target = str(ent.get("target") or "").strip()
        raw_aliases = ent.get("aliases") or []
    else:
        canonical = str(getattr(ent, "canonical", "") or "").strip()
        target = str(getattr(ent, "target", "") or "").strip()
        raw_aliases = getattr(ent, "aliases", None) or []
    aliases = [str(a).strip() for a in raw_aliases if str(a or "").strip()]
    return canonical, target, aliases


def detect_lang(text: str) -> str:
    value = str(text or "")
    if _KANA_RE.search(value):
        return "ja"
    if _HAN_RE.search(value):
        return "zh"
    if _CJK_OR_KANA_RE.search(value):
        return "ja"
    return "en"


def detect_track_lang(text: str, hint: str | None = None) -> str:
    h = str(hint or "").lower()
    value = str(text or "")
    if h.startswith("zh") and _HAN_RE.search(value) and not _KANA_RE.search(value):
        return "zh"
    if h.startswith("ja") and _CJK_OR_KANA_RE.search(value):
        return "ja"
    if h.startswith("en") and not _CJK_OR_KANA_RE.search(value):
        return "en"
    return detect_lang(value)


def visible_text(text: str) -> str:
    value = str(text or "").replace("\\N", "\n")
    value = _ASS_OVERRIDE_RE.sub("", value)
    value = _STYLE_TAG_RE.sub("", value)
    return value


def plain_length(text: str) -> int:
    return len(str(text or ""))


def weighted_length(text: str) -> float:
    """严格对齐 ``timelineQa.ts::weightedLength``（纯标点返回 0.0，不回退纯字符数）。"""
    value = str(text or "")
    total = 0.0
    in_word = False
    n = len(value)

    for i, ch in enumerate(value):
        code = ord(ch)
        is_latin = (65 <= code <= 90) or (97 <= code <= 122)
        if is_latin:
            in_word = True
            continue
        if in_word and ch in APOSTROPHES and i + 1 < n:
            nxt = ord(value[i + 1])
            if (65 <= nxt <= 90) or (97 <= nxt <= 122):
                continue
        if in_word:
            total += LATIN_WORD_WEIGHT
            in_word = False
        if 48 <= code <= 57:
            total += DIGIT_WEIGHT
            continue
        if code <= 0x7F:
            continue
        if ch.isspace() or code <= 0x1F or code == 0x7F:
            continue
        cat = unicodedata.category(ch)
        if cat and cat[0] in ("L", "N"):
            total += 1.0

    if in_word:
        total += LATIN_WORD_WEIGHT
    return total


def min_gap_ms(fps: float | None = None) -> int:
    try:
        rate = float(fps) if fps is not None else 24.0
    except (TypeError, ValueError):
        rate = 24.0
    use = rate if (math.isfinite(rate) and 1.0 <= rate <= 240.0) else 24.0
    return max(1, _js_round((2.0 * 1000.0) / use))


def _has_inline_newline(text: str) -> bool:
    trimmed = str(text or "").strip()
    return bool(trimmed) and ("\n" in trimmed or "\r" in trimmed)


def is_multi_speaker_newline(text: str) -> bool:
    lines = [
        line
        for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if line.strip()
    ]
    if len(lines) < 2:
        return False
    return all(_MULTI_SPEAKER_LINE_RE.search(line) for line in lines)


def detect_charset_issues(text: str, lang_hint: str | None = None) -> list[dict[str, Any]]:
    raw = str(text or "")
    if not raw:
        return []
    findings: list[dict[str, Any]] = []
    if "\uFFFD" in raw:
        findings.append({"code": "replacement", "label": "含替换乱码符", "fixable": True})
    if _CTRL_CHARS_RE.search(raw):
        findings.append({"code": "control", "label": "含非法控制字符", "fixable": True})
    if _ASS_OVERRIDE_STRICT_RE.search(raw) or _HTML_TAG_RE.search(raw):
        findings.append({"code": "tag", "label": "残留样式标签", "fixable": True})
    if _SIGNATURE_RE.search(raw):
        findings.append({"code": "signature", "label": "疑似译者署名泄露（需人工删改）", "fixable": False})
    if detect_track_lang(raw, lang_hint) == "en" and _EN_BAD_PUNCT_RE.search(raw):
        findings.append({"code": "en-punct", "label": "英文行混入全角标点 / 弯引号", "fixable": True})
    return findings


def detect_omission_placeholder(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    return bool(_OMIT_WHOLE_RE.search(raw) or _OMIT_INLINE_RE.search(raw))


def detect_glossary_issues(
    src_text: str,
    tr_text: str | None,
    entities: Sequence[Any] | None,
) -> list[dict[str, str]]:
    if not entities:
        return []
    src_visible = visible_text(src_text)
    tr_visible = visible_text(tr_text or "")
    src_trim = src_visible.strip()
    tr_trim = tr_visible.strip()
    if not src_trim and not tr_trim:
        return []

    parsed = [_entity_fields(ent) for ent in entities]
    canonicals = sorted({c for c, _, _ in parsed if c}, key=len, reverse=True)
    masked_src = src_visible
    for canonical in canonicals:
        masked_src = masked_src.replace(canonical, "\u0000")

    findings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def push(track: str, detail: str, sample: str) -> None:
        key = (track, detail)
        if key in seen:
            return
        seen.add(key)
        findings.append({"track": track, "detail": detail, "sample": sample})

    for canonical, target, aliases in parsed:
        if not canonical:
            continue
        if src_trim and aliases:
            for alias in aliases:
                if not alias or alias == canonical or plain_length(alias) < 2:
                    continue
                if _ASCII_ALNUM_ONLY_RE.match(alias):
                    matched = bool(
                        re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", masked_src)
                    )
                else:
                    matched = alias in masked_src
                if matched:
                    push("source", f"原文残留专名错写「{alias}」（规范：{canonical}）", src_trim)
        if tr_trim and target and (canonical in src_visible) and (target not in tr_visible):
            push("target", f"译文未命中固定译名「{target}」（对应原文：{canonical}）", tr_trim)

    return findings


def detect_untranslated_issues(
    src_text: str,
    tr_text: str | None,
    target_lang: str | None = None,
) -> dict[str, str] | None:
    src_visible = visible_text(src_text)
    tr_visible = visible_text(tr_text or "")
    tr_trim = tr_visible.strip()
    if weighted_length(src_visible) > 0 and not tr_trim:
        return {"detail": "译文为空（疑似漏翻）", "sample": src_visible.strip()}
    if (
        tr_trim
        and str(target_lang or "").lower().startswith("zh")
        and _KANA_LETTER_RUN_RE.search(tr_visible)
    ):
        return {"detail": "中文译文残留假名（疑似未翻译）", "sample": tr_trim}
    return None


def detect_cpl_issues(raw_text: str, lang_hint: str | None = None) -> dict[str, Any] | None:
    lines = [
        line.strip()
        for line in re.split(r"\r?\n", visible_text(raw_text))
        if line.strip()
    ]
    best: dict[str, Any] | None = None
    for line in lines:
        length = plain_length(line)
        lang = detect_track_lang(line, lang_hint)
        limit = CPL_LIMITS[lang]
        if length <= limit:
            continue
        ratio = length / limit
        if best is None or ratio > best["ratio"] or (ratio == best["ratio"] and length > best["length"]):
            best = {
                "length": length,
                "limit": limit,
                "ratio": ratio,
                "lang": lang,
                "sample": line,
            }
    return best


def _time_blocks(cues: Sequence[SubtitleCue | Mapping[str, Any]]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    by_key: dict[tuple[float, float], dict[str, Any]] = {}
    for index, cue in enumerate(cues):
        raw_s, raw_e, _ = _cue_fields(cue)
        start = _round3(raw_s)
        end = _round3(raw_e)
        key = (start, end)
        found = by_key.get(key)
        if found is not None:
            found["indices"].append(index)
            continue
        block = {"start": start, "end": end, "indices": [index]}
        by_key[key] = block
        blocks.append(block)
    blocks.sort(key=lambda b: (b["start"], b["end"]))
    return blocks


def _text_of(cues: Sequence[SubtitleCue | Mapping[str, Any]], indices: Sequence[int]) -> str:
    for idx in indices:
        _, _, txt = _cue_fields(cues[idx])
        trimmed = txt.strip()
        if trimmed:
            return trimmed
    return ""


IN_PROGRESS_TAIL_MIN = 10


def evaluate_timeline_qa(
    cues: Sequence[SubtitleCue | Mapping[str, Any]],
    *,
    translations: Sequence[str] | None = None,
    target_lang: str = "zh-Hans",
    fps: float | None = 24.0,
    preset: str = "dlsite",
    glossary_entities: Sequence[Any] | None = None,
    check_newlines: bool = True,
    skip_long_cards_for_newline: bool = True,
) -> list[dict[str, Any]]:
    """一次算出全部 11 类时间轴与文本规范告警，按时间排序（唯一默认 DLsite 规范）。"""
    if not cues:
        return []
    issues: list[dict[str, Any]] = []
    gap_limit = min_gap_ms(fps)
    # 唯一默认 DLsite 官方规范：保留 preset 参数签名向后兼容，非空旧值（含 "standard"）统一归一。
    _ = preset
    is_dlsite = True
    profiles = DLSITE_LANG_PROFILES
    blocks = _time_blocks(cues)

    last_translated_idx = -1
    trailing_blank_indices: list[int] = []
    if translations is not None:
        limit = min(len(cues), len(translations))
        for i in range(limit):
            if visible_text(str(translations[i] or "")).strip():
                last_translated_idx = i
        if last_translated_idx >= 0:
            for i in range(last_translated_idx + 1, limit):
                _, _, src_raw = _cue_fields(cues[i])
                if weighted_length(visible_text(src_raw)) <= 0:
                    continue
                if not visible_text(str(translations[i] or "")).strip():
                    trailing_blank_indices.append(i)
    collapse_trailing_blanks = (
        last_translated_idx >= 0 and len(trailing_blank_indices) >= IN_PROGRESS_TAIL_MIN
    )

    for block in blocks:
        b_start: float = block["start"]
        b_end: float = block["end"]
        b_indices: list[int] = block["indices"]
        start_id = _fmt_num(b_start)
        end_id = _fmt_num(b_end)
        duration = max(0.0, b_end - b_start)
        text = _text_of(cues, b_indices)
        profile = profiles[detect_lang(text)]

        best_cps = 0.0
        best_ratio = 0.0
        best_text = ""
        best_lang = "zh"
        best_track = "source"

        def eval_row(raw: str, track: str, hint: str | None = None) -> None:
            nonlocal best_cps, best_ratio, best_text, best_lang, best_track
            row_text = visible_text(raw).strip()
            if not row_text:
                return
            row_lang = detect_track_lang(row_text, hint)
            row_profile = profiles[row_lang]
            reading = float(plain_length(row_text)) if row_lang == "en" else weighted_length(row_text)
            val = reading / max(duration, MIN_CPS_DURATION)
            ratio = val / row_profile.cps
            if ratio > best_ratio or (ratio == best_ratio and val > best_cps):
                best_cps = val
                best_ratio = ratio
                best_text = row_text
                best_lang = row_lang
                best_track = track

        for idx in b_indices:
            _, _, src_raw = _cue_fields(cues[idx])
            eval_row(src_raw, "source")
            if translations is not None and idx < len(translations) and translations[idx]:
                eval_row(str(translations[idx]), "target", target_lang)

        cps_profile = profiles[best_lang]
        if best_text and best_cps > cps_profile.cps:
            severity = "error" if best_cps > cps_profile.cps_hard else "warn"
            prefix = "译文 · " if best_track == "target" else ""
            issues.append(
                {
                    "id": f"cps:{start_id}:{end_id}",
                    "kind": "cps",
                    "severity": severity,
                    "start": b_start,
                    "end": b_end,
                    "cue_index": b_indices[0],
                    "indices": list(b_indices),
                    "prev_indices": [],
                    "next_indices": [],
                    "text": best_text,
                    "detail": f"{prefix}{best_cps:.1f} 字/秒 · {cps_profile.label}上限 {int(cps_profile.cps)}（明显超速 {int(cps_profile.cps_hard)}）",
                    "track": best_track,
                    "fix": None,
                    "dismissible": True,
                }
            )

        if text and duration > 0.0 and duration < profile.min_dur:
            dur_ms = _js_round(duration * 1000.0)
            min_ms = _js_round(profile.min_dur * 1000.0)
            issues.append(
                {
                    "id": f"flash:{start_id}:{end_id}",
                    "kind": "flash",
                    "severity": "error" if duration < profile.min_dur_hard else "warn",
                    "start": b_start,
                    "end": b_end,
                    "cue_index": b_indices[0],
                    "indices": list(b_indices),
                    "prev_indices": [],
                    "next_indices": [],
                    "text": text,
                    "detail": (
                        f"只有 {dur_ms}ms · DLsite 规范建议 ≥ {min_ms}ms"
                        if is_dlsite
                        else f"只有 {dur_ms}ms · {profile.label}建议 ≥ {min_ms}ms"
                    ),
                    "fix": None,
                    "dismissible": True,
                }
            )

        if text and duration > profile.max_dur:
            static_hint = _has_inline_newline(text) or best_cps <= 6.0
            max_dur_s = int(profile.max_dur)
            issues.append(
                {
                    "id": f"ghost:{start_id}:{end_id}",
                    "kind": "ghost",
                    "severity": "warn",
                    "start": b_start,
                    "end": b_end,
                    "cue_index": b_indices[0],
                    "indices": list(b_indices),
                    "prev_indices": [],
                    "next_indices": [],
                    "text": text,
                    "detail": (
                        f"{duration:.2f}s · 超过 {max_dur_s}s（DLsite 规范上限）"
                        if is_dlsite
                        else (
                            f"{duration:.2f}s · 超过 {max_dur_s}s（若是静态画面提示卡可直接忽略，否则建议切分）"
                            if static_hint
                            else f"{duration:.2f}s · 超过 {max_dur_s}s（建议在播放头切分成两条）"
                        )
                    ),
                    "fix": None,
                    "dismissible": True,
                }
            )

        if check_newlines and not (skip_long_cards_for_newline and duration > profile.max_dur):
            src_has_nl = False
            tr_has_nl = False
            tr_sample = ""
            for idx in b_indices:
                _, _, src_raw = _cue_fields(cues[idx])
                if _has_inline_newline(src_raw) and not (is_dlsite and is_multi_speaker_newline(src_raw)):
                    src_has_nl = True
                if translations is not None and idx < len(translations):
                    tr_raw = str(translations[idx] or "")
                    if _has_inline_newline(tr_raw) and not (is_dlsite and is_multi_speaker_newline(tr_raw)):
                        tr_has_nl = True
                        if not tr_sample:
                            tr_sample = tr_raw.strip()
            if src_has_nl or tr_has_nl:
                nl_track = "both" if (src_has_nl and tr_has_nl) else ("source" if src_has_nl else "target")
                if is_dlsite:
                    nl_detail = 'DLsite 规范原则禁止换行（仅多人同条对话以 "- " 开头时允许）'
                elif nl_track == "both":
                    nl_detail = "原文与译文含句内硬换行 · 建议合为单行（播放器与烧录器会自动折行）"
                elif nl_track == "source":
                    nl_detail = "原文含句内硬换行 · 建议合为单行（长句请拆条而非回车折行）"
                else:
                    nl_detail = "译文含句内硬换行 · 建议合为单行"
                issues.append(
                    {
                        "id": f"newline:{start_id}:{end_id}",
                        "kind": "newline",
                        "severity": "warn",
                        "start": b_start,
                        "end": b_end,
                        "cue_index": b_indices[0],
                        "indices": list(b_indices),
                        "prev_indices": [],
                        "next_indices": [],
                        "text": text if src_has_nl else tr_sample,
                        "detail": nl_detail,
                        "track": nl_track,
                        "fix": "flatten",
                        "dismissible": True,
                    }
                )

        if is_dlsite:
            charset_rows: list[dict[str, Any]] = []
            charset_fixable = False
            omit_tracks: list[str] = []
            omit_sample = ""
            for idx in b_indices:
                _, _, src_raw = _cue_fields(cues[idx])
                rows: list[tuple[str, str, str | None]] = [("source", src_raw, None)]
                if translations is not None and idx < len(translations) and translations[idx]:
                    rows.append(("target", str(translations[idx]), target_lang))
                for r_track, r_raw, r_hint in rows:
                    if not r_raw.strip():
                        continue
                    findings = detect_charset_issues(r_raw, r_hint)
                    if findings:
                        labels: list[str] = []
                        for f in findings:
                            if f["fixable"]:
                                charset_fixable = True
                            if f["label"] not in labels:
                                labels.append(f["label"])
                        existing = next((item for item in charset_rows if item["track"] == r_track), None)
                        if existing is not None:
                            for lbl in labels:
                                if lbl not in existing["labels"]:
                                    existing["labels"].append(lbl)
                        else:
                            charset_rows.append({"track": r_track, "labels": labels, "sample": r_raw.strip()})
                    if detect_omission_placeholder(r_raw):
                        if r_track not in omit_tracks:
                            omit_tracks.append(r_track)
                        if not omit_sample:
                            omit_sample = r_raw.strip()
            if charset_rows:
                has_src = any(r["track"] == "source" for r in charset_rows)
                has_tr = any(r["track"] == "target" for r in charset_rows)
                c_track = "both" if (has_src and has_tr) else ("source" if has_src else "target")
                parts = [
                    f"{'译文' if r['track'] == 'target' else '原文'}：{'、'.join(r['labels'])}"
                    for r in charset_rows
                ]
                if not charset_fixable:
                    parts.append("需人工删改")
                issues.append(
                    {
                        "id": f"charset:{start_id}:{end_id}",
                        "kind": "charset",
                        "severity": "warn",
                        "start": b_start,
                        "end": b_end,
                        "cue_index": b_indices[0],
                        "indices": list(b_indices),
                        "prev_indices": [],
                        "next_indices": [],
                        "text": charset_rows[0]["sample"],
                        "detail": "；".join(parts),
                        "track": c_track,
                        "fix": "sanitize" if charset_fixable else None,
                        "dismissible": True,
                    }
                )
            if omit_tracks:
                o_track = "both" if len(omit_tracks) > 1 else omit_tracks[0]
                issues.append(
                    {
                        "id": f"omit:{start_id}:{end_id}",
                        "kind": "omit",
                        "severity": "warn",
                        "start": b_start,
                        "end": b_end,
                        "cue_index": b_indices[0],
                        "indices": list(b_indices),
                        "prev_indices": [],
                        "next_indices": [],
                        "text": omit_sample or text,
                        "detail": "疑似省略占位词（DLsite 规范要求重复台词也需完整翻译，不可写「以下略/同上」）",
                        "track": o_track,
                        "fix": None,
                        "dismissible": True,
                    }
                )

        # 专名一致性、漏翻/残留假名、单行过长（standard 与 dlsite 预设均启用）
        if glossary_entities:
            has_src = False
            has_tr = False
            gl_details: list[str] = []
            gl_sample = ""
            for idx in b_indices:
                _, _, src_raw = _cue_fields(cues[idx])
                tr_raw = (
                    str(translations[idx] or "")
                    if (translations is not None and idx < len(translations))
                    else None
                )
                for finding in detect_glossary_issues(src_raw, tr_raw, glossary_entities):
                    if finding["track"] == "source":
                        has_src = True
                    else:
                        has_tr = True
                    if finding["detail"] not in gl_details:
                        gl_details.append(finding["detail"])
                    if not gl_sample and finding["sample"]:
                        gl_sample = finding["sample"]
            if gl_details:
                gl_track = "both" if (has_src and has_tr) else ("source" if has_src else "target")
                issues.append(
                    {
                        "id": f"glossary:{start_id}:{end_id}",
                        "kind": "glossary",
                        "severity": "warn",
                        "start": b_start,
                        "end": b_end,
                        "cue_index": b_indices[0],
                        "indices": list(b_indices),
                        "prev_indices": [],
                        "next_indices": [],
                        "text": gl_sample or text,
                        "detail": "；".join(gl_details),
                        "track": gl_track,
                        "fix": None,
                        "dismissible": True,
                    }
                )

        if translations is not None:
            ut_details: list[str] = []
            ut_sample = ""
            for idx in b_indices:
                if idx >= len(translations):
                    continue
                _, _, src_raw = _cue_fields(cues[idx])
                tr_raw = str(translations[idx] or "")
                if collapse_trailing_blanks and idx > last_translated_idx and not visible_text(tr_raw).strip():
                    continue
                ut = detect_untranslated_issues(src_raw, tr_raw, target_lang)
                if ut is not None:
                    if ut["detail"] not in ut_details:
                        ut_details.append(ut["detail"])
                    if not ut_sample and ut["sample"]:
                        ut_sample = ut["sample"]
            if ut_details:
                issues.append(
                    {
                        "id": f"untranslated:{start_id}:{end_id}",
                        "kind": "untranslated",
                        "severity": "warn",
                        "start": b_start,
                        "end": b_end,
                        "cue_index": b_indices[0],
                        "indices": list(b_indices),
                        "prev_indices": [],
                        "next_indices": [],
                        "text": ut_sample or text,
                        "detail": "；".join(ut_details),
                        "track": "target",
                        "fix": None,
                        "dismissible": True,
                    }
                )

        best_cpl: dict[str, Any] | None = None

        def consider_cpl(raw: str, track: str, hint: str | None = None) -> None:
            nonlocal best_cpl
            finding = detect_cpl_issues(raw, hint)
            if finding is None:
                return
            if (
                best_cpl is None
                or finding["ratio"] > best_cpl["ratio"]
                or (finding["ratio"] == best_cpl["ratio"] and finding["length"] > best_cpl["length"])
            ):
                best_cpl = {**finding, "track": track}

        for idx in b_indices:
            _, _, src_raw = _cue_fields(cues[idx])
            consider_cpl(src_raw, "source")
            if translations is not None and idx < len(translations) and translations[idx]:
                consider_cpl(str(translations[idx]), "target", target_lang)

        if best_cpl is not None:
            prefix = "译文 · " if best_cpl["track"] == "target" else ""
            issues.append(
                {
                    "id": f"cpl:{start_id}:{end_id}",
                    "kind": "cpl",
                    "severity": "warn",
                    "start": b_start,
                    "end": b_end,
                    "cue_index": b_indices[0],
                    "indices": list(b_indices),
                    "prev_indices": [],
                    "next_indices": [],
                    "text": best_cpl["sample"],
                    "detail": (
                        f"{prefix}单行过长（{best_cpl['length']} 字 · "
                        f"上限 {best_cpl['limit']}，建议切分以防多行遮挡）"
                    ),
                    "track": best_cpl["track"],
                    "fix": None,
                    "dismissible": True,
                }
            )

    for i in range(1, len(blocks)):
        prev_b = blocks[i - 1]
        next_b = blocks[i]
        delta_ms = _js_round((next_b["start"] - prev_b["end"]) * 1000.0)
        if delta_ms < 0:
            issues.append(
                {
                    "id": f"overlap:{_fmt_num(prev_b['start'])}:{_fmt_num(next_b['start'])}",
                    "kind": "overlap",
                    "severity": "error",
                    "start": next_b["start"],
                    "end": prev_b["end"],
                    "cue_index": next_b["indices"][0],
                    "indices": [*prev_b["indices"], *next_b["indices"]],
                    "prev_indices": list(prev_b["indices"]),
                    "next_indices": list(next_b["indices"]),
                    "text": f"{_text_of(cues, prev_b['indices'])[:24]} ／ {_text_of(cues, next_b['indices'])[:24]}",
                    "detail": f"重叠 {abs(delta_ms)}ms · 后一条比前一条早开始",
                    "fix": "align",
                    "dismissible": False,
                }
            )
        elif 0 < delta_ms < gap_limit:
            issues.append(
                {
                    "id": f"gap:{_fmt_num(prev_b['end'])}:{_fmt_num(next_b['start'])}",
                    "kind": "gap",
                    "severity": "warn",
                    "start": prev_b["end"],
                    "end": next_b["start"],
                    "cue_index": next_b["indices"][0],
                    "indices": [*prev_b["indices"], *next_b["indices"]],
                    "prev_indices": list(prev_b["indices"]),
                    "next_indices": list(next_b["indices"]),
                    "text": f"{_text_of(cues, prev_b['indices'])[:24]} ／ {_text_of(cues, next_b['indices'])[:24]}",
                    "detail": (
                        f"间隙仅 {delta_ms}ms · 建议贴齐为 0ms 无缝衔接"
                        if is_dlsite
                        else f"间隙只有 {delta_ms}ms · 短于 2 帧（{gap_limit}ms），播放器容易闪"
                    ),
                    "fix": "align",
                    "dismissible": True,
                }
            )

    if collapse_trailing_blanks:
        first_idx = trailing_blank_indices[0]
        last_idx = trailing_blank_indices[-1]
        f_start, f_end, f_text = _cue_fields(cues[first_idx])
        issues.append(
            {
                "id": f"untranslated:tail:{first_idx}:{last_idx}",
                "kind": "untranslated",
                "severity": "warn",
                "start": f_start,
                "end": f_end,
                "cue_index": first_idx,
                "indices": list(trailing_blank_indices),
                "prev_indices": [],
                "next_indices": [],
                "text": visible_text(f_text).strip(),
                "detail": f"尾部连续 {len(trailing_blank_indices)} 条尚未翻译（#{first_idx + 1}–#{last_idx + 1}）",
                "track": "target",
                "fix": None,
                "dismissible": True,
                "trailing_untranslated_count": len(trailing_blank_indices),
            }
        )

    issues.sort(key=lambda item: (item["start"], item["kind"]))
    return issues


def plan_align_fixes(
    cues: Sequence[SubtitleCue | Mapping[str, Any]],
    *,
    fps: float | None = 24.0,
    scope_start: float | None = None,
    scope_end: float | None = None,
    owner_start_only: bool = False,
) -> dict[str, Any]:
    """顺序扫描相邻块，一次性消除可自动收拢的重叠与极短间隙（0ms 无缝衔接）。

    当传入 ``scope_start`` / ``scope_end`` 时，仅修改全部下标均落在作用域内的块，
    确保 ``fixed_overlaps`` / ``fixed_gaps`` / ``skipped`` 与 ``changes`` 100% 一致，
    不越界改动作用域外字幕。
    """
    if len(cues) < 2:
        return {"changes": [], "fixed_overlaps": 0, "fixed_gaps": 0, "skipped": 0}

    gap_limit = min_gap_ms(fps)
    min_keep = 0.2
    scoped_indices: set[int] | None = None
    if scope_start is not None and scope_end is not None:
        lo = float(scope_start)
        hi = float(scope_end)
        if owner_start_only:
            scoped_indices = {
                idx
                for idx, cue in enumerate(cues)
                if lo <= _cue_fields(cue)[0] < hi
            }
        else:
            scoped_indices = {
                idx
                for idx, cue in enumerate(cues)
                if _cue_fields(cue)[1] > lo and _cue_fields(cue)[0] < hi
            }

    def _block_in_scope(indices: Sequence[int]) -> bool:
        if scoped_indices is None:
            return True
        return all(idx in scoped_indices for idx in indices)

    def _pair_touches_scope(prev_idx: Sequence[int], next_idx: Sequence[int]) -> bool:
        if scoped_indices is None:
            return True
        return any(idx in scoped_indices for idx in prev_idx) or any(
            idx in scoped_indices for idx in next_idx
        )

    working = [
        {"start": b["start"], "end": b["end"], "indices": list(b["indices"])}
        for b in _time_blocks(cues)
    ]

    fixed_overlaps = 0
    fixed_gaps = 0
    skipped = 0

    for i in range(1, len(working)):
        prev_b = working[i - 1]
        next_b = working[i]
        delta_ms = _js_round((next_b["start"] - prev_b["end"]) * 1000.0)
        if 0 < delta_ms < gap_limit:
            if _block_in_scope(prev_b["indices"]):
                prev_b["end"] = next_b["start"]
                fixed_gaps += 1
        elif delta_ms < 0:
            can_shrink_prev = (next_b["start"] - prev_b["start"]) >= min_keep
            can_shrink_next = (next_b["end"] - prev_b["end"]) >= min_keep
            if can_shrink_prev and _block_in_scope(prev_b["indices"]):
                prev_b["end"] = next_b["start"]
                fixed_overlaps += 1
            elif can_shrink_next and _block_in_scope(next_b["indices"]):
                next_b["start"] = prev_b["end"]
                fixed_overlaps += 1
            elif _pair_touches_scope(prev_b["indices"], next_b["indices"]):
                skipped += 1

    by_index: dict[int, dict[str, Any]] = {}
    for block in working:
        next_start = _round3(block["start"])
        next_end = _round3(block["end"])
        for idx in block["indices"]:
            orig_s, orig_e, _ = _cue_fields(cues[idx])
            if abs(orig_s - next_start) < 1e-6 and abs(orig_e - next_end) < 1e-6:
                continue
            by_index[idx] = {"index": idx, "start": next_start, "end": next_end}

    changes = [by_index[idx] for idx in sorted(by_index)]
    return {
        "changes": changes,
        "fixed_overlaps": fixed_overlaps,
        "fixed_gaps": fixed_gaps,
        "skipped": skipped,
    }


def summarize_timeline_qa(issues: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {"total": len(issues), **{k: 0 for k in ALL_KINDS}}
    errors = 0
    warnings = 0
    trailing_untranslated_count = 0
    for issue in issues:
        kind = str(issue.get("kind") or "")
        if kind in counts:
            counts[kind] += 1
        if issue.get("severity") == "error":
            errors += 1
        else:
            warnings += 1
        tc = issue.get("trailing_untranslated_count")
        if isinstance(tc, int) and tc > 0:
            trailing_untranslated_count += tc
    return {
        "total": len(issues),
        "errors": errors,
        "warnings": warnings,
        "counts": counts,
        "trailing_untranslated_count": trailing_untranslated_count,
    }
