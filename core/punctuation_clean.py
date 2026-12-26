"""标点清理纯函数内核（无 FastAPI / UI / torch 依赖）。

与桌面端 `desktop/renderer/src/lib/punctuation.ts` 共用同一份语义规则与
黄金测试集（`tests/fixtures/punctuation_golden.json`），作为服务端与 CLI 的
唯一实现。

两套独立规则（绝不互相套用）：
- `ja`（原文轨，日语）：行首/行尾清句读、行首/行尾省略号（含行尾 `！？!?` 与收尾括号前）、
  行尾破折号；句中 `、，。．｡､,.` 默认直接删掉（紧邻英文/数字补半角空格），保护数字/英文
  小数点与千分位；保留日语原感叹/问号风格。
- `target`（译文轨，中文/英文）：行首/行尾清句读、省略号（含行尾 `！？!?` 与收尾括号前）
  与破折号；中文档把半角 `?`/`!` 规范为全角 `？`/`！`、句中孤立单字符 `…` 规范为 `……`
  （或 `ellipsis="all"` 时全清）、句中停顿逗号按 `pause="half"|"wide"|"keep"`（默认 `"half"`
  单半角空格，对齐官方 SRT 风格）替换；保护千分位、小数与英文格式。

兜底铁律：清完若不含任何字母/数字/假名/汉字，一律回退原文，绝不产出空行或空引号。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

MidStyle = Literal["delete", "half", "full"]
EllipsisMode = Literal["trailing", "all", "keep"]
TargetEllipsisMode = Literal["trailing", "pause", "all", "keep"]
Flavor = Literal["ja", "target"]
PauseStyle = Literal["half", "wide", "keep"]

HALF_PAUSE = " "
FULL_SPACE = "\u3000"
WIDE_PAUSE = "\u3000\u3000"
#: 超过该秒数的多行字幕视为静态画面提示卡（如片头标题/双声道提示），批量合行默认跳过。
LONG_CARD_DURATION = 7.0

FULL_MARKS = "、，。．｡､"
FULL_MARK_CLASS = f"[{FULL_MARKS}]"

ELLIPSIS_RUN = re.compile(r"(?:…+|⋯+|‥+|\.{3,})")

# Unicode 私用区内部占位符，避免保护规则与替换规则互相踩踏。
_S_ELL = "\uE000"
_S_ELL_END = "\uE001"
_S_DOT = "\uE002"
_S_COMMA = "\uE003"
_S_SPACE = "\uE004"

_CLOSERS = "」』）】》〉】"
_CLOSER_CLASS = f"[{_CLOSERS}]"

_HEAD_ONLY = re.compile(r"^[ \u3000]*$")
# 行尾省略号判定：后面只剩空白、收尾括号、待清句读或行尾感叹/问号。
_TAIL_ONLY = re.compile(r"^[ \u3000]*(?:[」』）】》〉、，。．｡､,.…⋯‥！？!?])*[ \u3000]*$")

_ALNUM = re.compile(r"[0-9A-Za-z]")
_ALNUM_DOT = re.compile(r"(?<=[0-9A-Za-z])[,.]|[,.](?=[0-9A-Za-z])")
_JA_KANA = re.compile(r"[\u3041-\u3096\u30A1-\u30FA]")
_JA_CHAR = re.compile(r"[\u3041-\u3096\u30A1-\u30FA\u4E00-\u9FFF]")
_JA_STUTTER_PREV = frozenset(" \u3000「『（(【[")

_JA_MARK_BEFORE_ELL = re.compile(
    rf"(?:{FULL_MARK_CLASS})+[ \u3000]*(?={_S_ELL}\d+{_S_ELL_END})"
)
_JA_EDGE = rf"(?:{FULL_MARK_CLASS}|[,.]|{_S_SPACE}|[ \u3000])"
_JA_LEAD = re.compile(rf"^(?:{_JA_EDGE})+")
_JA_TAIL = re.compile(rf"(?:{_JA_EDGE})+$")
_JA_DASH_TAIL = re.compile(r"(?:[ \u3000]*[—―–]+)+[ \u3000]*$")
_JA_BEFORE_CLOSER = re.compile(
    rf"(?:{FULL_MARK_CLASS}|{_S_SPACE})[ \u3000]*(?={_CLOSER_CLASS})"
)
_JA_MID_FULL = re.compile(rf"([ \u3000]*)(?:{FULL_MARK_CLASS})+([ \u3000]*)")
_JA_MID_HALF = re.compile(r"([ \u3000]*)[,.]([ \u3000]*)")
_JA_SPACES_RUN = re.compile(rf"(?:{_S_SPACE}|[ \u3000])+")
_TRIM_EDGE_SPACES = re.compile(r"^[ \u3000]+|[ \u3000]+$")
_RESTORE_ELL = re.compile(rf"{_S_ELL}(\d+){_S_ELL_END}")

# ---------------------------------------------------------------------------
# 译文轨（target）正则与占位符
# ---------------------------------------------------------------------------

_TARGET_EDGE = "。，、；：,.;:"
_TARGET_EDGE_CLASS = f"[{_TARGET_EDGE}]"
_TARGET_LEAD = re.compile(rf"^[ \u3000]*(?:{_TARGET_EDGE_CLASS}+[ \u3000]*)+")
_TARGET_TAIL = re.compile(rf"(?:[ \u3000]*{_TARGET_EDGE_CLASS})+[ \u3000]*$")
_TARGET_ELL_LEAD = re.compile(r"^[ \u3000]*(?:(?:…+|⋯+|‥+|\.{3,})[ \u3000]*)+")
# 行尾省略号（含紧贴行尾 `！？!?` 与收尾括号之前）
_TARGET_ELL_TAIL = re.compile(
    r"[ \u3000]*(?:…+|⋯+|‥+|\.{3,})[ \u3000]*(?=(?:[！？!?」』）】》〉][ \u3000]*)*$)"
)
_TARGET_DUP = re.compile(rf"({_TARGET_EDGE_CLASS})\1+")
_TARGET_ACRONYM_TAIL = re.compile(r"(?:[A-Za-z]\.){2,}$")
_TARGET_DASH_TAIL = re.compile(r"(?:[ \u3000]*[—―–]+[ \u3000]*)+$")
_TARGET_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_TARGET_HALF_EXCLAIM_Q = re.compile(r"[?!](?![A-Za-z0-9_=])")
_TARGET_TAIL_AFTER_EXCLAIM = re.compile(r"^[ \u3000！？!?」』）】》〉。，、；：,.;:…⋯‥]*$")
_TARGET_CJK_ELLIPSIS = re.compile(r"(?:…+|⋯+|‥+)")
_THREE_DOTS = re.compile(r"\.{3,}")

_T_ACRONYM = "\uE010"
_T_DOTS = "\uE011"
_T_DOTS_END = "\uE012"
_T_PAUSE = "\uE020"
_T_PAUSE_END = "\uE021"
_T_WIDE = "\uE022"
_T_WIDE_END = "\uE023"

_RESTORE_T_DOTS = re.compile(rf"{_T_DOTS}(\d+){_T_DOTS_END}")
_RESTORE_T_PAUSE = re.compile(rf"{_T_PAUSE}(\d+){_T_PAUSE_END}")
_RESTORE_T_WIDE = re.compile(rf"{_T_WIDE}(\d+){_T_WIDE_END}")
_THOUSANDS_COMMA = re.compile(r"(?<=[0-9])[,，](?=[0-9]{3}(?:[^0-9]|$))")
_FULL_COMMA_RUN = re.compile(r"[ \u3000]*，[ \u3000]*")
_HALF_COMMA_RUN = re.compile(r"(?<![0-9A-Za-z])[ \u3000]*,[ \u3000]*(?![0-9A-Za-z])")
_WIDE_RUN = re.compile(r"\u3000{2,}")
_MULTI_SPACE = re.compile(r"[ \u3000]{2,}")
_MULTI_HALF_SPACE = re.compile(r" {2,}")


@dataclass(frozen=True)
class CleanedLine:
    text: str
    end: int = 0
    mid: int = 0
    reverted: bool = False
    newlines: int = 0


@dataclass(frozen=True)
class CleanPlan:
    texts: list[str]
    changed: list[int]
    skipped: list[int]
    end_marks: int
    mid_marks: int
    newlines: int = 0


def _needs_join_space(left: str, right: str) -> bool:
    """判断合并行内换行时，前后两段之间是否需要补单个半角空格。

    - 紧邻英文字母 / 数字（`Thank you\\nまたね`、`はい\\nOK`、`Hello\\nworld`）：补空格；
    - 两侧均为 ASCII 可见字符（`Hello!\\n"Wait"`）：补空格；
    - 后段以双人对话破折号 `- ` 开头：补空格；
    - 其余 CJK / 假名 / 汉字 / 全角标点之间直接拼接，不留怪异空格。
    """
    if not left or not right:
        return False
    lc = left[-1]
    rc = right[0]
    if _ALNUM.match(lc) or _ALNUM.match(rc):
        return True
    if ord(lc) < 0x80 and ord(rc) < 0x80:
        return True
    if right.startswith("- "):
        return True
    return False


def flatten_newlines(text: str) -> tuple[str, int]:
    """把单条字幕内的硬换行合并为单行，返回 ``(合并后文本, 折叠的换行数)``。

    纯函数，与前端 `desktop/renderer/src/lib/punctuation.ts::flattenNewlines` 保持逐字一致。
    空串或仅含空白/换行的输入原样返回，避免抹掉内容。
    """
    raw = str(text or "")
    if "\n" not in raw and "\r" not in raw:
        return raw, 0
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    breaks = normalized.count("\n")
    if breaks <= 0:
        return raw, 0
    parts = [part.strip(" \t\u3000") for part in normalized.split("\n")]
    non_empty = [part for part in parts if part]
    if not non_empty:
        return raw, 0
    acc = non_empty[0]
    for part in non_empty[1:]:
        acc = f"{acc} {part}" if _needs_join_space(acc, part) else f"{acc}{part}"
    return acc, breaks


def _has_content(text: str) -> bool:
    """是否存在至少一个 Unicode 字母或数字（等价于 JS `/[\\p{L}\\p{N}]/u`）。"""
    for ch in text:
        cat = unicodedata.category(ch)
        if cat and cat[0] in ("L", "N"):
            return True
    return False


def _count_ja_marks(chunk: str) -> int:
    return sum(1 for ch in chunk if ch in FULL_MARKS or ch in (",", ".", _S_SPACE))


def _count_target_marks(chunk: str) -> int:
    return sum(1 for ch in chunk if ch in _TARGET_EDGE)


def normalize_target_ellipsis(value: TargetEllipsisMode | str | bool | None) -> TargetEllipsisMode:
    if value is None or value is True:
        return "trailing"
    if value is False:
        return "keep"
    s = str(value).strip().lower()
    if s in ("trailing", "pause", "all", "keep"):
        return s  # type: ignore[return-value]
    return "trailing"


def resolve_target_ellipsis(
    value: TargetEllipsisMode | str | bool | None,
    *,
    forbid_mid_ellipsis: bool = False,
) -> TargetEllipsisMode:
    """校验并解析 ``target_ellipsis``；``"auto"`` 时按活跃风格库对齐 ``pause`` / ``trailing``。"""
    if value is None or value is True:
        return "pause" if forbid_mid_ellipsis else "trailing"
    if value is False:
        return "keep"
    s = str(value).strip().lower()
    if s == "auto":
        return "pause" if forbid_mid_ellipsis else "trailing"
    if s in ("trailing", "pause", "all", "keep"):
        return s  # type: ignore[return-value]
    raise ValueError(f"无效的 target_ellipsis 参数：{value}")


def normalize_pause_style(value: PauseStyle | bool | None) -> PauseStyle:
    if value is None or value is True:
        return "half"
    if value is False:
        return "keep"
    s = str(value).strip().lower()
    if s in ("half", "wide", "keep"):
        return s  # type: ignore[return-value]
    return "half"


def _pause_commas(text: str, sep: str) -> tuple[str, int]:
    saved: list[str] = []

    def _save_thousands(m: re.Match[str]) -> str:
        saved.append(m.group(0))
        return f"{_T_PAUSE}{len(saved) - 1}{_T_PAUSE_END}"

    s = _THOUSANDS_COMMA.sub(_save_thousands, text)
    count = 0

    def _rep_comma(_m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return sep

    s = _FULL_COMMA_RUN.sub(_rep_comma, s)
    s = _HALF_COMMA_RUN.sub(_rep_comma, s)
    if sep == HALF_PAUSE:
        s = _MULTI_HALF_SPACE.sub(HALF_PAUSE, s)
    if saved:
        s = _RESTORE_T_PAUSE.sub(lambda m: saved[int(m.group(1))], s)
    return s, count


def _strip_target_tail(
    line: str, *, ell_mode: TargetEllipsisMode, english: bool
) -> tuple[str, int]:
    s = line
    removed = 0
    for _ in range(3):
        before = s
        kept_dots: list[str] = []
        if ell_mode != "keep":

            def _drop_ell(_m: re.Match[str]) -> str:
                nonlocal removed
                removed += 1
                return ""

            s = _TARGET_ELL_TAIL.sub(_drop_ell, s)
        else:

            def _save_dots(m: re.Match[str]) -> str:
                kept_dots.append(m.group(0))
                return f"{_T_DOTS}{len(kept_dots) - 1}{_T_DOTS_END}"

            s = _THREE_DOTS.sub(_save_dots, s)

        guard = ""
        if english:
            m_acr = _TARGET_ACRONYM_TAIL.search(s)
            if m_acr:
                guard = m_acr.group(0)
                s = s[: len(s) - len(guard)] + _T_ACRONYM

        def _drop_tail(m: re.Match[str]) -> str:
            nonlocal removed
            removed += _count_target_marks(m.group(0))
            return ""

        s = _TARGET_TAIL.sub(_drop_tail, s)

        def _drop_dash(_m: re.Match[str]) -> str:
            nonlocal removed
            removed += 1
            return ""

        s = _TARGET_DASH_TAIL.sub(_drop_dash, s)

        if guard:
            s = s.replace(_T_ACRONYM, guard)
        if kept_dots:
            s = _RESTORE_T_DOTS.sub(lambda m: kept_dots[int(m.group(1))], s)
        if s == before:
            break
    return s, removed


def _clean_target_line(
    line: str,
    *,
    lang: str = "",
    target_ellipsis: TargetEllipsisMode | bool = "trailing",
    target_collapse: bool = True,
    target_pause: PauseStyle | bool = "half",
) -> CleanedLine:
    original = line
    if not line.strip():
        return CleanedLine(text=line, end=0, mid=0, reverted=False)

    english = str(lang or "").strip().lower().startswith("en")
    ell_mode = normalize_target_ellipsis(target_ellipsis)
    collapse = bool(target_collapse)
    pause_style = normalize_pause_style(target_pause)

    s = line
    end = 0
    mid = 0

    # 1. 行首省略号 + 行首句读（两轮防交错）
    for _ in range(2):
        before = s
        if ell_mode != "keep":

            def _drop_lead_ell(_m: re.Match[str]) -> str:
                nonlocal end
                end += 1
                return ""

            s = _TARGET_ELL_LEAD.sub(_drop_lead_ell, s)

        def _drop_lead(m: re.Match[str]) -> str:
            nonlocal end
            end += _count_target_marks(m.group(0))
            return ""

        s = _TARGET_LEAD.sub(_drop_lead, s)
        if s == before:
            break

    # 2. 中文译文半角 ?/! 规范化为全角 ？/！
    if not english and _TARGET_CJK.search(s):
        whole_t2 = s

        def _norm_exclaim_q(m: re.Match[str]) -> str:
            nonlocal end, mid
            ch = m.group(0)
            after = whole_t2[m.end() :]
            if _TARGET_TAIL_AFTER_EXCLAIM.match(after):
                end += 1
            else:
                mid += 1
            return "？" if ch == "?" else "！"

        s = _TARGET_HALF_EXCLAIM_Q.sub(_norm_exclaim_q, s)

    # 3. 行尾清理（含行尾 ！？!? 与收尾括号前省略号）
    s, tail_removed = _strip_target_tail(s, ell_mode=ell_mode, english=english)
    end += tail_removed

    # 4. 句中省略号：all 全清；pause 替换为停顿空格；trailing 在中文行将单字符 … / ⋯ / ‥ 或超长串规范为 ……
    if ell_mode == "all":

        def _drop_mid_ell(_m: re.Match[str]) -> str:
            nonlocal mid
            mid += 1
            return ""

        s = ELLIPSIS_RUN.sub(_drop_mid_ell, s)
    elif ell_mode == "pause":
        pause_sep = HALF_PAUSE if english else (WIDE_PAUSE if pause_style == "wide" else HALF_PAUSE)

        def _pause_mid_ell(_m: re.Match[str]) -> str:
            nonlocal mid
            mid += 1
            return pause_sep

        s = ELLIPSIS_RUN.sub(_pause_mid_ell, s)
    elif ell_mode == "trailing" and not english and _TARGET_CJK.search(s):

        def _norm_cjk_ell(m: re.Match[str]) -> str:
            nonlocal mid
            run = m.group(0)
            if run == "……":
                return run
            mid += 1
            return "……"

        s = _TARGET_CJK_ELLIPSIS.sub(_norm_cjk_ell, s)

    # 5. 连续重复标点折叠
    if collapse:
        dots: list[str] = []

        def _save_dots(m: re.Match[str]) -> str:
            dots.append(m.group(0))
            return f"{_T_DOTS}{len(dots) - 1}{_T_DOTS_END}"

        s = _THREE_DOTS.sub(_save_dots, s)

        def _collapse_dup(m: re.Match[str]) -> str:
            nonlocal mid
            run = m.group(0)
            mid += len(run) - 1
            return m.group(1)

        s = _TARGET_DUP.sub(_collapse_dup, s)
        if dots:
            s = _RESTORE_T_DOTS.sub(lambda m: dots[int(m.group(1))], s)

    # 6. 空白归一（保留已存在的双全角空格以保证幂等）
    wide_runs: list[str] = []

    def _save_wide(_m: re.Match[str]) -> str:
        wide_runs.append(WIDE_PAUSE)
        return f"{_T_WIDE}{len(wide_runs) - 1}{_T_WIDE_END}"

    s = _WIDE_RUN.sub(_save_wide, s)

    def _collapse_space(_m: re.Match[str]) -> str:
        nonlocal mid
        mid += 1
        return HALF_PAUSE

    s = _MULTI_SPACE.sub(_collapse_space, s)
    s = _TRIM_EDGE_SPACES.sub("", s)
    if wide_runs:
        s = _RESTORE_T_WIDE.sub(lambda m: wide_runs[int(m.group(1))], s)

    # 7. 句中停顿逗号替换（half 单半角空格 / wide 双全角空格 / keep 保留）
    if pause_style != "keep" and not english and _TARGET_CJK.search(s):
        sep = WIDE_PAUSE if pause_style == "wide" else HALF_PAUSE
        s, pause_count = _pause_commas(s, sep)
        s = _TRIM_EDGE_SPACES.sub("", s)
        mid += pause_count

    # 8. 兜底铁律：无实义内容回退原文
    if not s.strip() or not _has_content(s):
        reverted = s != original or end > 0 or mid > 0
        return CleanedLine(text=original, end=0, mid=0, reverted=reverted)

    return CleanedLine(text=s, end=end, mid=mid, reverted=False)


def clean_line(
    line: str,
    *,
    mid: MidStyle = "delete",
    ellipsis: EllipsisMode = "trailing",
    flavor: Flavor = "ja",
    lang: str = "",
    target_ellipsis: TargetEllipsisMode | bool = "trailing",
    target_collapse: bool = True,
    target_pause: PauseStyle | bool = "half",
) -> CleanedLine:
    """清理单行字幕。"""
    if flavor == "target":
        return _clean_target_line(
            line,
            lang=lang,
            target_ellipsis=target_ellipsis,
            target_collapse=target_collapse,
            target_pause=target_pause,
        )

    original = line
    if not line.strip():
        return CleanedLine(text=line, end=0, mid=0, reverted=False)

    mid_style: MidStyle = mid if mid in ("delete", "half", "full") else "delete"
    ell_mode: EllipsisMode = ellipsis if ellipsis in ("trailing", "all", "keep") else "trailing"
    end_count = 0
    mid_count = 0
    s = line

    # 1. 省略号：行首/行尾（含行尾 ！？!? 与收尾括号前）清掉，句中保留
    kept: list[str] = []
    whole_1 = s

    def _handle_ell(m: re.Match[str]) -> str:
        nonlocal end_count, mid_count
        at_tail = bool(_TAIL_ONLY.match(whole_1[m.end() :]))
        at_head = bool(_HEAD_ONLY.match(whole_1[: m.start()]))
        if ell_mode == "all" or (ell_mode == "trailing" and (at_tail or at_head)):
            if at_tail or at_head:
                end_count += 1
            else:
                mid_count += 1
            return ""
        kept.append(m.group(0))
        return f"{_S_ELL}{len(kept) - 1}{_S_ELL_END}"

    s = ELLIPSIS_RUN.sub(_handle_ell, s)

    # 2. 紧贴保留省略号的 、。 直接删
    if ell_mode != "all":

        def _drop_before_ell(m: re.Match[str]) -> str:
            nonlocal mid_count
            mid_count += _count_ja_marks(m.group(0))
            return ""

        s = _JA_MARK_BEFORE_ELL.sub(_drop_before_ell, s)

    # 3. 行首/行尾句读
    def _drop_edge(m: re.Match[str]) -> str:
        nonlocal end_count
        end_count += _count_ja_marks(m.group(0))
        return ""

    s = _JA_LEAD.sub(_drop_edge, s)
    s = _JA_TAIL.sub(_drop_edge, s)

    # 3.5 行尾破折号
    def _drop_dash(_m: re.Match[str]) -> str:
        nonlocal end_count
        end_count += 1
        return ""

    s = _JA_DASH_TAIL.sub(_drop_dash, s)

    # 4. 收尾括号前标点
    def _drop_before_closer(m: re.Match[str]) -> str:
        nonlocal mid_count
        mid_count += _count_ja_marks(m.group(0))
        return ""

    s = _JA_BEFORE_CLOSER.sub(_drop_before_closer, s)

    # 5. 数字/英文上下文中的半角 . 和 , 保护
    s = _ALNUM_DOT.sub(lambda m: _S_DOT if m.group(0) == "." else _S_COMMA, s)

    # 6. 句中标记
    def _drop_or_join(whole: str, m: re.Match[str]) -> str:
        nonlocal mid_count
        marks = m.group(0).strip()
        mid_count += len(marks)
        if mid_style != "delete":
            return _S_SPACE
        before = whole[m.start() - 1] if m.start() > 0 else ""
        after = whole[m.end()] if m.end() < len(whole) else ""
        if (before and _ALNUM.match(before)) or (after and _ALNUM.match(after)):
            return _S_SPACE
        # 句首或引号/空白后的单假名停顿（如「た、助けて!」「や、やめて」「「い、勇者？」」），
        # 改用半角空格分隔，避免硬删单个顿号后粘连成错字。
        if (
            marks in ("、", "､", "，")
            and before
            and after
            and _JA_KANA.match(before)
            and _JA_CHAR.match(after)
            and (m.start() == 1 or whole[m.start() - 2] in _JA_STUTTER_PREV)
        ):
            return _S_SPACE
        return ""

    whole_6a = s
    s = _JA_MID_FULL.sub(lambda m: _drop_or_join(whole_6a, m), s)
    whole_6b = s
    s = _JA_MID_HALF.sub(lambda m: _drop_or_join(whole_6b, m), s)

    # 7. 空白归一
    join_with = FULL_SPACE if mid_style == "full" else HALF_PAUSE

    def _norm_space(m: re.Match[str]) -> str:
        run = m.group(0)
        if _S_SPACE in run:
            return join_with
        return FULL_SPACE if run.startswith(FULL_SPACE) else HALF_PAUSE

    s = _JA_SPACES_RUN.sub(_norm_space, s)
    s = _TRIM_EDGE_SPACES.sub("", s)

    # 8. 还原占位符
    if kept:
        s = _RESTORE_ELL.sub(lambda m: kept[int(m.group(1))], s)
    s = s.replace(_S_DOT, ".").replace(_S_COMMA, ",")

    # 9. 保底铁律：无实义内容回退原文
    if not s.strip() or not _has_content(s):
        reverted = s != original or end_count > 0 or mid_count > 0
        return CleanedLine(text=original, end=0, mid=0, reverted=reverted)

    return CleanedLine(text=s, end=end_count, mid=mid_count, reverted=False)


def clean_cue_text(
    text: str,
    *,
    mid: MidStyle = "delete",
    ellipsis: EllipsisMode = "trailing",
    flavor: Flavor = "ja",
    lang: str = "",
    target_ellipsis: TargetEllipsisMode | bool = "trailing",
    target_collapse: bool = True,
    target_pause: PauseStyle | bool = "half",
    flatten_newlines_opt: bool = False,
) -> CleanedLine:
    """清理一条字幕（默认逐行处理并保留 `\\n`；``flatten_newlines_opt=True`` 时先合为单行再清理）。"""
    if flatten_newlines_opt and ("\n" in text or "\r" in text):
        flat, breaks = flatten_newlines(text)
        one = clean_line(
            flat,
            mid=mid,
            ellipsis=ellipsis,
            flavor=flavor,
            lang=lang,
            target_ellipsis=target_ellipsis,
            target_collapse=target_collapse,
            target_pause=target_pause,
        )
        if one.reverted:
            return CleanedLine(text=text, end=0, mid=0, reverted=True, newlines=0)
        return CleanedLine(
            text=one.text,
            end=one.end,
            mid=one.mid,
            reverted=False,
            newlines=breaks,
        )
    if "\n" not in text:
        return clean_line(
            text,
            mid=mid,
            ellipsis=ellipsis,
            flavor=flavor,
            lang=lang,
            target_ellipsis=target_ellipsis,
            target_collapse=target_collapse,
            target_pause=target_pause,
        )
    parts = text.split("\n")
    out: list[str] = []
    end_total = 0
    mid_total = 0
    reverted = False
    for part in parts:
        one = clean_line(
            part,
            mid=mid,
            ellipsis=ellipsis,
            flavor=flavor,
            lang=lang,
            target_ellipsis=target_ellipsis,
            target_collapse=target_collapse,
            target_pause=target_pause,
        )
        out.append(one.text)
        end_total += one.end
        mid_total += one.mid
        if one.reverted:
            reverted = True
    return CleanedLine(text="\n".join(out), end=end_total, mid=mid_total, reverted=reverted)


def plan_clean(
    texts: list[str],
    *,
    mid: MidStyle = "delete",
    ellipsis: EllipsisMode = "trailing",
    flavor: Flavor = "ja",
    lang: str = "",
    target_ellipsis: TargetEllipsisMode | bool = "trailing",
    target_collapse: bool = True,
    target_pause: PauseStyle | bool = "half",
    flatten_newlines_opt: bool = False,
) -> CleanPlan:
    """整轨预演：逐条计算清理结果与统计数字（纯计算，不改入参）。"""
    out: list[str] = []
    changed: list[int] = []
    skipped: list[int] = []
    end_marks = 0
    mid_marks = 0
    newlines = 0
    for index, text in enumerate(texts):
        one = clean_cue_text(
            text,
            mid=mid,
            ellipsis=ellipsis,
            flavor=flavor,
            lang=lang,
            target_ellipsis=target_ellipsis,
            target_collapse=target_collapse,
            target_pause=target_pause,
            flatten_newlines_opt=flatten_newlines_opt,
        )
        out.append(one.text)
        end_marks += one.end
        mid_marks += one.mid
        newlines += one.newlines
        if one.reverted:
            skipped.append(index)
        elif one.text != text:
            changed.append(index)
    return CleanPlan(
        texts=out,
        changed=changed,
        skipped=skipped,
        end_marks=end_marks,
        mid_marks=mid_marks,
        newlines=newlines,
    )
