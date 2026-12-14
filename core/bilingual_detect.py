"""双语字幕的**内容判定**、语序校正、语种探测与编码读取（无 torch / UI / FastAPI 依赖）。

为什么需要这个模块（2026-12-13，专项 D6）：

改造前「双语」完全靠文件名后缀 `.bilingual.srt` 判定（`server/payloads.py` 的
`_BILINGUAL_FILE_RE`），而拆分本身把「第 1 条 = 原文、第 2 条 = 译文」写死。结果是
KikuSub 自己导出的文件能往返，一旦换成外部字幕组（中文在上日文在下、文件名不带
`.bilingual`、ASS 两块不相邻、UTF-16/GBK 编码）就会静默失败或原译倒置。

这里把四件事收成一套**只看内容**的实现，`core/subtitles.py`、`core/ass.py`、
`server/routes_cues.py`、`server/routes_translations.py` 全部走同一入口：

1. `read_subtitle_text()` —— BOM / UTF-8 / GB18030 / CP932 的编码兜底读取；
2. `strip_inline_tags()` —— 剥掉 `<font>` / `<i>` / `{\\an8}` 这类样式标签（否则既污染
   核对台正文，也让「文字体系统计」被 `<font color=...>` 里的拉丁字母带偏）；
3. `split_bilingual()` —— 相邻成对、非相邻同时间戳分组、单条多行三条路径统一判定，
   并用**假名密度**做语序校正（中文在上日文在下时自动把日文归为原文）；
4. `detect_target_lang()` —— 译文轨语种（`zh-Hans` / `zh-Hant` / `en` …），不再一律写
   `zh-Hans`。

判定口径的三条硬约束（踩过坑的地方，改之前先看）：

- **纯日文绝不能被劈成双语**：同语种折行（一条日文被切成两行）与双人重叠对白都不构成
  「跨语种」证据。判据是**文字体系**而不是「有没有换行」——这是旧实现 `ml_count >= 1` /
  `paired_count >= 2` 两个阈值 Bug 的根因（B3 / B4）。
- **成对判定必须占全片显著比例**：`paired_count * 2 >= n * 0.35`（或全片就 2 条且成对），
  避免「500 条纯日文里 2 处重叠对白」把整片判成双语。
- **KikuSub 自产文件的优先级最高**：`.bilingual` 文件名、`Default`/`Secondary` 样式名
  都是自家约定，命中时按老口径处理，统计特征只用于外部文件。
"""

from __future__ import annotations

import codecs
import re
from pathlib import Path

from .subtitles import SubtitleCue

# ---------------------------------------------------------------------------
# 文件名：`.bilingual` 显式命名（自家约定，命中即信任）
# ---------------------------------------------------------------------------

# 兼容 `ep01.bilingual.srt` 与防重名生成的 `ep01.bilingual (2).srt`。
# 旧正则要求 `.bilingual` 后面紧跟扩展名，于是「同一天导出两次」产生的第二份文件
# 反而识别不出来（B1 的复现场景之一）。
BILINGUAL_FILE_RE = re.compile(
    r"\.bilingual(?:\s*\(\d+\))?(?=\.(?:srt|vtt|ass|ssa)$)", re.IGNORECASE
)

# 译文轨语种在文件名里的常见写法。按「越具体越优先」排列，`zh-Hant` 必须先于 `zh-Hans`
# 判定，否则 `ep01.zh-Hant.srt` 会被 `zh` 前缀吃掉。
_NAME_LANG_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"zh-?hant|zh-?tw|zh-?hk"), "zh-Hant"),
    (re.compile(r"zh-?hans|zh-?cn|zh-?sg"), "zh-Hans"),
)
_NAME_LANG_TOKENS = {
    "cht": "zh-Hant", "hant": "zh-Hant", "tw": "zh-Hant", "hk": "zh-Hant",
    "chs": "zh-Hans", "hans": "zh-Hans", "cn": "zh-Hans", "sg": "zh-Hans",
    "en": "en", "eng": "en", "english": "en",
    "ja": "ja", "jp": "ja", "jpn": "ja",
    "ko": "ko", "kor": "ko",
}

# ---------------------------------------------------------------------------
# 文字体系：假名密度是「日文」的唯一硬证据
# ---------------------------------------------------------------------------

_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff\uff66-\uff9d]")
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_RE = re.compile(r"[A-Za-z\u00c0-\u024f]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")

# 一行里假名占「假名 + 汉字 + 拉丁字母」的比例。日文台词通常 0.2–0.6；
# 中文台词即使夹了「カラオケ」这种外来语，整行密度也远低于这个线。
# 阈值定在 0.15 是为了让「中文译文里偶尔出现一个片假名词」不被误判成日文（B2）。
JA_DENSITY_THRESHOLD = 0.15

# 同时间戳判定容差：ASS 的厘秒精度 + 导出时的四舍五入，50ms 足够覆盖。
PAIR_TOLERANCE = 0.05

# 成对条目占全片的最低比例（B4）：低于这个比例说明是「偶发重叠对白」而不是双语排法。
PAIR_RATIO_FLOOR = 0.35
# 文件名显式写了 `.bilingual` 时放宽到这个比例（用户已经声明了这是双语文件）。
PAIR_RATIO_FLOOR_TRUSTED = 0.10

# 单条多行判定为双语的最低占比（B1）：至少 2 条命中且占多行条目 40% 以上。
MULTILINE_CROSS_FLOOR = 0.40


# ---------------------------------------------------------------------------
# 编码读取（B8）
# ---------------------------------------------------------------------------

# UTF-32 的 BOM 以 FF FE / FE FF 开头，与 UTF-16 前缀相同，所以必须排在前面先判。
_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def decode_subtitle_bytes(raw: bytes) -> str:
    """按「BOM → 严格 UTF-8 → GB18030 → CP932 → 容错 UTF-8」解码字幕字节。

    外部下载的中文字幕大量是 UTF-16LE 或 GBK，`utf-8-sig + errors="replace"` 会整份
    变成 `锟斤拷`，而乱码文本再过双语判定就只剩误判。这里宁可多试几种编码，也不接受
    一份静默损坏的正文。
    """
    for bom, encoding in _BOMS:
        if raw.startswith(bom):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                break
    # 无 BOM 的 UTF-16：每两个字节就有一个 0x00，特征很明显。
    if raw and raw.count(b"\x00") > len(raw) // 4:
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                text = raw.decode(encoding)
            except UnicodeDecodeError:
                continue
            if "\x00" not in text:
                return text
    for encoding in ("utf-8", "gb18030", "cp932"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_subtitle_text(path: str | Path) -> str:
    """读一份字幕文件的文本（编码兜底见 :func:`decode_subtitle_bytes`）。"""
    return decode_subtitle_bytes(Path(path).read_bytes())


# ---------------------------------------------------------------------------
# 样式标签清理（B8）
# ---------------------------------------------------------------------------

# ASS 覆盖标签：`{\an8}`、`{\pos(1,2)}`、`{\k50}`……只认以反斜杠开头的块，
# 免得把台词里真正的 `{...}`（如 `{笑声}`）也吃掉。
_ASS_OVERRIDE_RE = re.compile(r"\{\\[^}]*\}")
_BR_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(
    r"</?\s*(?:font|i|b|u|s|em|strong|span|ruby|rt|rp|c|v|lang)\b[^>]*>",
    re.IGNORECASE,
)


def strip_inline_tags(text: str) -> str:
    """剥掉字幕正文里的样式标签，只留台词。

    `<br>` 是换行标记，转成 `\\n` 保留分段；其余 `<font color=...>` / `<i>` 与 ASS
    覆盖块直接删除。标签不清理有两个后果：核对台正文里出现 `{\\an8}`，以及
    `<font face="Arial">` 里的拉丁字母把「这一行是什么文字体系」的统计带偏。
    """
    out = _BR_RE.sub("\n", str(text or ""))
    out = _ASS_OVERRIDE_RE.sub("", out)
    return _HTML_TAG_RE.sub("", out)


# ---------------------------------------------------------------------------
# 文字体系与语序
# ---------------------------------------------------------------------------


def kana_density(text: str) -> float:
    """假名占「假名 + 汉字 + 拉丁字母」的比例；没有任何文字字符时返回 0。"""
    raw = str(text or "")
    kana = len(_KANA_RE.findall(raw))
    if not kana:
        return 0.0
    letters = kana + len(_HAN_RE.findall(raw)) + len(_LATIN_RE.findall(raw))
    return kana / letters if letters else 0.0


def script_family(text: str) -> str:
    """把一行文字归到 `ja` / `cjk` / `latin` / `hangul` / `cyrillic` / `other`。

    `ja` 的判据是假名密度而不是「含汉字」：中日文共用汉字，只有假名能把日文认出来。
    """
    raw = str(text or "")
    if kana_density(raw) >= JA_DENSITY_THRESHOLD:
        return "ja"
    if _HAN_RE.search(raw):
        return "cjk"
    if _LATIN_RE.search(raw):
        return "latin"
    if _HANGUL_RE.search(raw):
        return "hangul"
    if _CYRILLIC_RE.search(raw):
        return "cyrillic"
    return "other"


def cross_language(left: str, right: str) -> bool:
    """两行是否属于**不同文字体系**——双语配对唯一的硬证据。

    纯标点 / 纯数字（`other`）不参与判定：日文台词的第二行常常只有一个「!?」，
    那不算跨语种。
    """
    a, b = script_family(left), script_family(right)
    return a != b and "other" not in (a, b)


# 样式名语义：外部字幕组习惯用 `CHS`/`JP`、`CN`/`JA` 区分上下两行。
_SOURCE_STYLE_NAMES = {
    "secondary", "orig", "original", "source", "jp", "ja", "jpn", "japanese", "原文",
}
_TARGET_STYLE_NAMES = {
    "trans", "translation", "target", "zh", "cn", "chs", "cht", "zh-cn", "zh-tw",
    "zh-hans", "zh-hant", "en", "eng", "译文",
}


def _style_hint(style: str | None) -> str:
    """`source` / `target` / 空串。`Default` 在 KikuSub 自产文件里是**译文**，
    但外部文件里毫无语义，所以不给它任何提示，交给假名密度决定。"""
    name = str(style or "").strip().lower()
    if name in _SOURCE_STYLE_NAMES:
        return "source"
    if name in _TARGET_STYLE_NAMES:
        return "target"
    return ""


def _order_pair(
    cues: list[SubtitleCue],
    left: int,
    right: int,
    styles: list[str] | None,
) -> tuple[int, int]:
    """决定一对同时间戳字幕里哪条是原文，返回 `(原文下标, 译文下标)`（B2 的核心）。

    优先级：样式名语义 → 假名密度 → 保持文档顺序（原文在前的老约定）。
    「中文在上、日文在下」的文件就是靠第二级纠正回来的。
    """
    hint_left = _style_hint(styles[left] if styles else None)
    hint_right = _style_hint(styles[right] if styles else None)
    if hint_left != hint_right:
        if hint_left == "source":
            return left, right
        if hint_right == "source":
            return right, left
        return (right, left) if hint_left == "target" else (left, right)
    left_ja = script_family(cues[left].text) == "ja"
    right_ja = script_family(cues[right].text) == "ja"
    if left_ja != right_ja:
        return (left, right) if left_ja else (right, left)
    return left, right


def _ja_share(texts: list[str]) -> float:
    """一轨里「日文行」的占比。用于整轨级别的原译倒置检测。"""
    filled = [t for t in texts if t and t.strip()]
    if not filled:
        return 0.0
    return sum(1 for t in filled if script_family(t) == "ja") / len(filled)


def _inverted(sources: list[SubtitleCue], targets: list[str]) -> bool:
    """原文轨几乎没有假名、译文轨却以日文为主 —— 说明整片拆反了。"""
    src_ja = _ja_share([cue.text for cue in sources])
    tgt_ja = _ja_share(targets)
    return tgt_ja >= 0.35 and src_ja <= 0.15 and tgt_ja >= src_ja * 3


def _swap_tracks(
    sources: list[SubtitleCue], targets: list[str]
) -> tuple[list[SubtitleCue], list[str]]:
    swapped = [
        SubtitleCue(cue.start, cue.end, targets[i] or cue.text) for i, cue in enumerate(sources)
    ]
    return swapped, [cue.text for cue in sources]


# ---------------------------------------------------------------------------
# 配对：相邻 / 非相邻同时间戳 / 单条多行
# ---------------------------------------------------------------------------


def _time_groups(cues: list[SubtitleCue]) -> list[list[int]]:
    """按起始时间把 cue 归组（容差 ±50ms），不要求它们相邻（B5）。

    外部 ASS 常见「前半段全是中文 Dialogue、后半段全是日文 Dialogue」，同时间戳的
    两条隔着几十行，`i` 与 `i+1` 的相邻比较完全失效。先按时间归组，再在组内配对。
    """
    order = sorted(range(len(cues)), key=lambda i: (cues[i].start, cues[i].end, i))
    groups: list[list[int]] = []
    current: list[int] = []
    for index in order:
        if current and cues[index].start - cues[current[0]].start > PAIR_TOLERANCE:
            groups.append(current)
            current = [index]
        else:
            current.append(index)
    if current:
        groups.append(current)
    return groups


def _pair_by_time(
    cues: list[SubtitleCue], styles: list[str] | None
) -> dict[int, int]:
    """返回 `{原文下标: 译文下标}`。只配「同起止时间 + 跨文字体系」的两条。"""
    pairs: dict[int, int] = {}
    for group in _time_groups(cues):
        if len(group) < 2:
            continue
        buckets: list[list[int]] = []
        for index in group:
            for bucket in buckets:
                if abs(cues[index].end - cues[bucket[0]].end) <= PAIR_TOLERANCE:
                    bucket.append(index)
                    break
            else:
                buckets.append([index])
        for bucket in buckets:
            if len(bucket) != 2:
                continue
            left, right = bucket
            if not cross_language(cues[left].text, cues[right].text):
                # 同语种重叠对白（B4）：两条都是日文，绝不当成原文 + 译文。
                continue
            src, tgt = _order_pair(cues, left, right, styles)
            pairs[src] = tgt
    return pairs


def _from_pairs(
    cues: list[SubtitleCue], pairs: dict[int, int]
) -> tuple[list[SubtitleCue], list[str]]:
    targets_of = set(pairs.values())
    sources: list[SubtitleCue] = []
    targets: list[str] = []
    for index, cue in enumerate(cues):
        if index in targets_of:
            continue
        sources.append(SubtitleCue(cue.start, cue.end, cue.text.strip()))
        target = pairs.get(index)
        targets.append(cues[target].text.strip() if target is not None else "")
    return sources, targets


def _split_lines(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _multiline_stats(cues: list[SubtitleCue]) -> tuple[int, int]:
    """返回 `(多行条目数, 其中跨语种条目数)`。"""
    multiline = 0
    crossing = 0
    for cue in cues:
        lines = _split_lines(cue.text)
        if len(lines) < 2:
            continue
        multiline += 1
        if cross_language(lines[0], "".join(lines[1:])):
            crossing += 1
    return multiline, crossing


def _from_multiline(
    cues: list[SubtitleCue], *, split_all: bool
) -> tuple[list[SubtitleCue], list[str]]:
    sources: list[SubtitleCue] = []
    targets: list[str] = []
    for cue in cues:
        lines = _split_lines(cue.text)
        if len(lines) < 2:
            sources.append(SubtitleCue(cue.start, cue.end, lines[0] if lines else ""))
            targets.append("")
            continue
        head, rest = lines[0], lines[1:]
        # `split_all` 只给「文件名已声明双语」的文件用：那里每一行都是刻意的两种语言。
        if not split_all and not cross_language(head, "".join(rest)):
            sources.append(SubtitleCue(cue.start, cue.end, "\n".join(lines)))
            targets.append("")
            continue
        if script_family(head) == "ja" or not any(script_family(r) == "ja" for r in rest):
            sources.append(SubtitleCue(cue.start, cue.end, head))
            targets.append(" ".join(rest))
        else:
            # 中文在上、日文在下（B2）：把日文那一行提回原文。
            sources.append(SubtitleCue(cue.start, cue.end, " ".join(rest)))
            targets.append(head)
    return sources, targets


def split_bilingual(
    cues: list[SubtitleCue],
    *,
    styles: list[str] | None = None,
    trusted_name: bool = False,
) -> tuple[list[SubtitleCue], list[str]] | None:
    """把双语字幕拆成「原文 cue 列表 + 等长译文列表」；不是双语则返回 ``None``。

    ``styles`` 是 ASS 每条 Dialogue 的样式名（长度须与 ``cues`` 一致），
    ``trusted_name`` 表示文件名已显式声明 `.bilingual`（放宽比例门槛、保留旧口径）。
    """
    if not cues:
        return None
    if styles is not None and len(styles) != len(cues):
        styles = None

    total = len(cues)
    pairs = _pair_by_time(cues, styles)
    paired = len(pairs)
    if paired:
        ratio = paired * 2 / total
        floor = PAIR_RATIO_FLOOR_TRUSTED if trusted_name else PAIR_RATIO_FLOOR
        if ratio >= floor or (total == 2 and paired == 1):
            sources, targets = _from_pairs(cues, pairs)
            if _inverted(sources, targets):
                sources, targets = _swap_tracks(sources, targets)
            if any(t for t in targets):
                return sources, targets

    multiline, crossing = _multiline_stats(cues)
    if multiline:
        enough = crossing >= 2 and crossing >= multiline * MULTILINE_CROSS_FLOOR
        tiny = total <= 2 and crossing == multiline
        if trusted_name or enough or tiny:
            sources, targets = _from_multiline(cues, split_all=trusted_name)
            if _inverted(sources, targets):
                sources, targets = _swap_tracks(sources, targets)
            if any(t for t in targets):
                return sources, targets
    return None


def is_bilingual_name(name: str) -> bool:
    """文件名是否显式声明为双语交付文件。"""
    return bool(BILINGUAL_FILE_RE.search(Path(name).name))


def split_bilingual_file(
    path: str | Path,
    cues: list[SubtitleCue] | None = None,
) -> tuple[list[SubtitleCue], list[str]] | None:
    """统一入口：按路径读文件（含 ASS 样式名）并尝试拆分双语。

    ``cues`` 可传入调用方已经解析好的结果，省一次 SRT 解析；ASS 因为要样式名，
    这里会自己重读一次（同一份文本，结果与 ``cues_from_subtitle_file`` 一致）。
    """
    file = Path(path)
    trusted = is_bilingual_name(file.name)
    if file.suffix.lower() in {".ass", ".ssa"}:
        from .ass import parse_ass_events

        events = parse_ass_events(read_subtitle_text(file))
        if not events:
            return None
        return split_bilingual(
            [cue for cue, _style in events],
            styles=[style for _cue, style in events],
            trusted_name=trusted,
        )
    if cues is None:
        from .subtitles import cues_from_subtitle_file

        cues = cues_from_subtitle_file(file)
    return split_bilingual(cues, trusted_name=trusted)


# ---------------------------------------------------------------------------
# 译文语种探测（B7）
# ---------------------------------------------------------------------------

# 只在一侧高频出现的字形，用来给简繁打分。故意挑「简体/繁体字形不同且日常高频」的字，
# 避免用「一 / 的」这种两边都一样的字把分数摊平。
_TRAD_ONLY = "們說這個時會學國語對後還開關點聲為與發現實經歷讓從東車書寫讀聽麼嗎沒來個"
_SIMP_ONLY = "们说这个时会学国语对后还开关点声为与发现实经历让从东车书写读听么吗没来个"


def _name_lang(name: str) -> str:
    stem = re.sub(r"\.(?:srt|vtt|ass|ssa)$", "", Path(name).name.lower())
    for pattern, lang in _NAME_LANG_PATTERNS:
        if pattern.search(stem):
            return lang
    for token in re.split(r"[^a-z0-9]+", stem):
        if token in _NAME_LANG_TOKENS:
            return _NAME_LANG_TOKENS[token]
    return ""


def detect_target_lang(texts: list[str], filename: str = "") -> str:
    """推断译文轨的语种：文件名标记 → 正文特征 → 兜底 `zh-Hans`。

    旧实现把 `zh-Hans` 写死在 `server/routes_cues.py` 里，导入「日 + 繁中」或
    「日 + 英」双语字幕会得到一条语种标签错误的译文轨，后续翻译、导出命名、
    「双语」渲染的字体选择全部跟着错。
    """
    from_name = _name_lang(filename)
    if from_name:
        return from_name
    joined = "".join(t for t in texts if t)
    if not joined:
        return "zh-Hans"
    latin = sum(1 for ch in joined if ch.isascii() and ch.isalpha())
    letters = latin + len(_HAN_RE.findall(joined)) + len(_KANA_RE.findall(joined))
    if letters and latin / letters > 0.7:
        return "en"
    trad = sum(joined.count(ch) for ch in _TRAD_ONLY)
    simp = sum(joined.count(ch) for ch in _SIMP_ONLY)
    if trad >= 3 and trad >= simp * 1.5:
        return "zh-Hant"
    return "zh-Hans"
