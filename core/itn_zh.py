"""纯 Python 中文逆文本归一化（ITN）：将口播汉字数字规整为阿拉伯数字。

为什么自己写纯函数而不引第三方 FST 库：
- 第三方库（如 WeTextProcessing / pynini）在 macOS PyInstaller sidecar 打包极其脆弱；
- 字幕场景最怕误伤「一个」「一下」「一般」「一直」「第一」「万一」「十分」等高频词。
  本模块只针对**高置信度语境**做替换（百分比、时刻、年份/月日、数字+单位/英文字母），
  绝不盲目替换孤立的「一 / 二 / 两 / 十」。
"""

from __future__ import annotations

import re

_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
_NUM_CHARS = "零〇一二两三四五六七八九十百千万"


def _cn_int(token: str) -> int | None:
    """将常见中文整数（0~99999）转为 int；无效或纯数字外字符返回 None。"""
    s = (token or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    # 逐位读法（如 二零二六 / 零二）
    if len(s) >= 2 and all(ch in _DIGITS for ch in s):
        val = 0
        for ch in s:
            val = val * 10 + _DIGITS[ch]
        return val
    if not all(ch in _NUM_CHARS for ch in s):
        return None

    total = 0
    section = 0
    num = 0
    has_unit = False
    for ch in s:
        if ch in _DIGITS:
            num = _DIGITS[ch]
        elif ch == "万":
            has_unit = True
            section = (section + num) if (section + num) > 0 else 1
            total += section * 10000
            section = 0
            num = 0
        elif ch in _UNITS:
            has_unit = True
            unit = _UNITS[ch]
            if num == 0 and ch == "十" and section == 0:
                num = 1
            section += num * unit
            num = 0
    if not has_unit and len(s) == 1 and s in _DIGITS:
        return _DIGITS[s]
    return total + section + num


def _cn_decimal(token: str) -> str | None:
    """将中文数字（可含「点」）转为阿拉伯数字字符串。"""
    s = (token or "").strip()
    if not s:
        return None
    if "点" not in s:
        val = _cn_int(s)
        return str(val) if val is not None else None
    left, right = s.split("点", 1)
    if not left or not right or "点" in right:
        return None
    int_val = _cn_int(left)
    if int_val is None:
        return None
    frac_chars = []
    for ch in right:
        if ch in _DIGITS:
            frac_chars.append(str(_DIGITS[ch]))
        elif ch.isdigit():
            frac_chars.append(ch)
        else:
            return None
    return f"{int_val}.{''.join(frac_chars)}"


# 1. 百分比：百分之九 / 百分之九十 / 百分之九十八 / 百分之零 / 百分之三点五
_PCT_RE = re.compile(rf"百分之([{_NUM_CHARS}]+(?:点[{_NUM_CHARS}]+)?)")

# 2. 时刻：十一点三十九分 / 十一点三十九 / 十二点零二 / 十二点十四
#    保护：不能把「一点意思」「三点半以后」错改；仅当「点」后紧跟 2 位式分钟或「零X」时转 HH:MM
_TIME_HHMM_RE = re.compile(
    r"(?<![一二两三四五六七八九十零〇\d])"
    r"(二十[一二三]|二十|十[一二三四五六七八九]|[一二两三四五六七八九十零〇])"
    r"点"
    r"(零[一二三四五六七八九]|[一二三四五]十[一二三四五六七八九]?|十[一二三四五六七八九]?)"
    r"分?"
)

# 3. 年份：二零二六年
_YEAR_RE = re.compile(r"([一二三四五六七八九零〇]{4})年")

# 4. 月日：十月三号 / 十二月四日
_DATE_MD_RE = re.compile(
    r"(?<![一二两三四五六七八九十零〇\d])"
    r"(十[一二]|[一二三四五六七八九十])月"
    r"(三十[一]?|[一二]?十[一二三四五六七八九]?|[一二三四五六七八九])([日号])"
)

# 5. 数字 + 英文单位/大写字母（如 三十九 K -> 39K，二十 GB -> 20GB，十个 K -> 不改）
_NUM_ASCII_UNIT_RE = re.compile(
    rf"(?<![{_NUM_CHARS}\d])([{_NUM_CHARS}]+)\s*([KkMmGgTt][Bb]?|[Kk])(?![A-Za-z])"
)

# 6. 数字 + 明确时间/货币/倍数单位（排除「一」「两」单字在高频口语词里的歧义，如「一下」「一般」「一直」「一点」「两个」）：
#    - 多字数字（如 五小时、十五分钟、二十倍、三百块、三十九）或 ≥3 的单字数字 + 明确单位
_UNITS_SAFE = r"(?:小时|分钟|秒|毫秒|天|周|个月|倍|块|元|块钱|米|厘米|公里|公斤|斤|克|帧|条|页|次|层)"
_NUM_UNIT_RE = re.compile(
    rf"(?<![{_NUM_CHARS}万千百十\d])"
    rf"(十[一二三四五六七八九]?|[二三四五六七八九]?十[{_NUM_CHARS}]*|[一二两三四五六七八九][百千万][{_NUM_CHARS}]*|[三四五六七八九])"
    rf"({_UNITS_SAFE})"
)

# 7. 独立常见 5 小时 / 7 天等（含五、七、八、九与「五小时」「七天」「一周」里保持「一周」不改，改「五小时」「七天」）
_SMALL_HOUR_DAY_RE = re.compile(
    r"(?<![一二两三四五六七八九十零〇\d])([二三四五六七八九])(小时|天|倍|分钟|秒|块|元|帧|页)"
)

# 8. FireRed 常见英文拆分规范化
_ESIM_RE = re.compile(r"\b[Ee]\s+[Ss][Ii][Mm]\b")


def _replace_pct(match: re.Match[str]) -> str:
    val = _cn_decimal(match.group(1))
    return f"{val}%" if val is not None else match.group(0)


def _replace_time(match: re.Match[str]) -> str:
    h = _cn_int(match.group(1))
    m = _cn_int(match.group(2))
    if h is None or m is None or not (0 <= h <= 23 and 0 <= m <= 59):
        return match.group(0)
    return f"{h}:{m:02d}"


def _replace_year(match: re.Match[str]) -> str:
    y = _cn_int(match.group(1))
    return f"{y}年" if y is not None else match.group(0)


def _replace_date(match: re.Match[str]) -> str:
    mo = _cn_int(match.group(1))
    da = _cn_int(match.group(2))
    if mo is None or da is None or not (1 <= mo <= 12 and 1 <= da <= 31):
        return match.group(0)
    return f"{mo}月{da}{match.group(3)}"


def _replace_ascii_unit(match: re.Match[str]) -> str:
    raw_num = match.group(1)
    # 保护单字「一」「两」后接单字母（极少见，防止误伤）
    if raw_num in {"一", "两"}:
        return match.group(0)
    val = _cn_int(raw_num)
    if val is None:
        return match.group(0)
    return f"{val}{match.group(2)}"


def _replace_num_unit(match: re.Match[str]) -> str:
    raw_num = match.group(1)
    unit = match.group(2)
    # 保护「十分」「一天」「一次」「一般」「一直」等单字高频口语词
    if raw_num in {"一", "两"}:
        return match.group(0)
    val = _cn_int(raw_num)
    if val is None:
        return match.group(0)
    return f"{val}{unit}"


def _replace_small_hd(match: re.Match[str]) -> str:
    val = _cn_int(match.group(1))
    if val is None:
        return match.group(0)
    return f"{val}{match.group(2)}"


def normalize_zh_text(text: str) -> str:
    """将中文口播文本中的高置信度数字表达转为阿拉伯数字，并保留上下文与防误伤。"""
    s = str(text or "")
    if not s:
        return s
    s = _PCT_RE.sub(_replace_pct, s)
    s = _YEAR_RE.sub(_replace_year, s)
    s = _DATE_MD_RE.sub(_replace_date, s)
    s = _TIME_HHMM_RE.sub(_replace_time, s)
    s = _NUM_ASCII_UNIT_RE.sub(_replace_ascii_unit, s)
    s = _NUM_UNIT_RE.sub(_replace_num_unit, s)
    s = _SMALL_HOUR_DAY_RE.sub(_replace_small_hd, s)
    s = _ESIM_RE.sub("eSIM", s)
    return s
