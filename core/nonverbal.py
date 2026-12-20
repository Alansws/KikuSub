"""纯拟声 / 喘息 / 笑声分级过滤的单一真源（纯函数，无 IO / 无模型 / 无 UI 依赖）。

本模块统一原先分散在 ``core/transcribe.py``（主转写端）与 ``core/retry_quality.py``
（补漏质量评估与 ``core/ensemble.py`` 副稿补漏筛选）的两套词表，按误伤风险严格分级：

- **Tier A（主转写安全静默过滤）**：
  - A1 笑声 / 喘息主词（``ふふ / えへへ / くすくす / はぁ / ふぅ / んー`` 等）；
  - A2 绝对非台词口腔 / 舔舐 / 吮吸 / 亲吻 / 水声拟声词（``れろ / ぺろ / じゅる / ぢゅる /
    ぢゅぷ / ちゅっ / ちゅぱ / ちゅぷ / ちゅる / ぷちゅ / ぬちゅ / くちゅ / ぐちゅ / ぴちゃ /
    びちゃ / ずぷ`` 及其片假名、尾音拖长与连续重复形态）。
  - **硬安全护栏**：仅剔除「整条去标点后仅剩 Tier A 拟声」的独立条，或「紧邻句首/句尾
    标点、空白或字符串边界」的附着词；句中角色亲口说出的拟声台词（如 ``カリッてするの``、
    ``ぺろっと食べた``）、带问号的疑问感叹（``はぁ？何それ``）、单字感叹（``あっ / んっ /
    えっ``）绝不静默删除。

- **Tier B（补漏质量门控 / 副稿补漏严格筛查）**：
  - 覆盖 Tier A 全部词条 + 呼吸 / 呻吟 / 短气声 / 摩擦刮擦拟声（``すー / はー / あっ / んっ /
    かり / がり / しこ`` 等）+ 连续假名复读循环（含多组拼接循环如 ``りんかりんかりかりかり…``），
    仅供 ``core/retry_quality.py`` 与 ``core/ensemble.py`` 过滤补漏噪声，绝不直接作用于主转写。
"""

from __future__ import annotations

import re

from .dual_review import fold_kana

#: 将平假名转为片假名（用于自动派生片假名正则，避免手写双份漂移）。
def _hira_to_kata(text: str) -> str:
    return "".join(
        chr(ord(ch) + 0x60) if "\u3041" <= ch <= "\u3096" else ch for ch in text
    )


#: Tier A2：绝对非台词口腔/舔舐/吮吸/水声纯拟声词根（平假名真源）。
#: 每一项均经人工审计，不含任何日常日语实词；仅在独立整条或句首尾标点边界处生效。
TIER_A_ORAL_STEMS: tuple[str, ...] = (
    "れろ",
    "ぺろ",
    "じゅる",
    "ぢゅる",
    "ぢゅぷ",
    "ちゅぱ",
    "ちゅぷ",
    "ちゅる",
    "ぷちゅ",
    "ぬちゅ",
    "くちゅ",
    "ぐちゅ",
    "ぴちゃ",
    "びちゃ",
    "ずぷ",
)

# 支持尾假名自然叠字连读的词根（じゅるる / ぢゅるる / ちゅるる / ちゅぷぷ / ぢゅぷぷ）
_TAIL_REPEAT_STEMS = frozenset({"じゅる", "ぢゅる", "ちゅる", "ちゅぷ", "ぢゅぷ"})
_OPT_RU_STEMS = frozenset({"くちゅ", "ぐちゅ"})

_ORAL_TAIL_ELONG = r"[ぁぃぅぇぉァィゥェォー~〜っッ]*"


def _compile_oral_atom_pattern() -> str:
    parts: list[str] = []
    for stem in TIER_A_ORAL_STEMS:
        kata = _hira_to_kata(stem)
        if stem in _TAIL_REPEAT_STEMS:
            # じゅる+ / ちゅぷ+（涵盖 じゅるる / ちゅぷぷ / チュププ 等尾假名自然叠字）
            hira_pat = stem[:-1] + stem[-1] + "+"
            kata_pat = kata[:-1] + kata[-1] + "+"
        elif stem in _OPT_RU_STEMS:
            # くちゅる* / クチュル*（涵盖 くちゅ / くちゅる / くちゅるる）
            hira_pat = stem + "る*"
            kata_pat = kata + "ル*"
        else:
            hira_pat = stem
            kata_pat = kata
        parts.append(f"{hira_pat}|{kata_pat}")
    # 亲吻声要求带促音/小元音（ちゅっ / ちゅぅ / チュッ），绝不匹配裸「ちゅ / ちゅう / チュー」
    kiss_pat = r"(?:ちゅ|チュ)[っッぅゥ]+"
    stem_union = "|".join(parts)
    # 允许同一块内连续重复（如 れろれろ… / ぺろぺろっ / れろっぺろっ / ちゅっちゅっ）
    return rf"(?:(?:(?:{stem_union})|{kiss_pat}){_ORAL_TAIL_ELONG})+"


_TIER_A_ORAL_UNIT = _compile_oral_atom_pattern()

# 非台词发声（Tier A1 笑声/喘气 + Tier A2 口腔/舔舐/亲吻声）。
# 2026-12 安全护栏：
# 1. 不允许 `[ふはへほひ]{2,}` 跨假名混拼（防止误删「ひふが痛い」等正常词）；
# 2. 句首/句尾均要求紧邻标点、空白或字符串边界（防止误删「ははが来た」「ほほを染める」
#    「ほほえむ」「ぺろっと食べた」「ぺろぺろキャンディ」）；
# 3. 保护带问号的独立感叹（如「はぁ？何それ」「はぁ！？」「んー？」表示疑问，不当喘气删）。
_TIER_A_LAUGH_BREATH_UNIT = (
    r"(?:ん|ン)?(?:ふ{2,}|フ{2,}|は{2,}|ハ{2,}|へ{2,}|ヘ{2,}|ほ{2,}|ホ{2,}|ひ{2,}|ヒ{2,})"
    r"|[あア][はハ]{2,}|[うウ][ふフ]{2,}|[えエ][へヘ]{2,}|[おオ][ほホ]{2,}|[いイ][ひヒ]{2,}"
    r"|くすくす|クスクス|はぁ|ハァ|ふぅ|フゥ|んー+|ンー+|ふー+|フー+"
)

_NONVERBAL_UNIT = rf"(?:{_TIER_A_LAUGH_BREATH_UNIT}|{_TIER_A_ORAL_UNIT})"

_QUESTION_GUARD = r"(?![ぁぃぅぇぉァィゥェォー~〜っッ！!…‥\s]*[？?])"

_LEAD_NONVERBAL_BLOCK = (
    r"[、。…‥！!ー~〜っッ♪♫♡♥\s]*"
    r"(?:" + _NONVERBAL_UNIT + r")"
    + _QUESTION_GUARD
    + r"[ぁぃぅぇぉァィゥェォー~〜っッ]*"
    r"(?:[、。…‥！!♪♫♡♥\s]+|$)"
)
_EDGE_LEAD_RE = re.compile(r"^(?:" + _LEAD_NONVERBAL_BLOCK + r")+")

_TAIL_NONVERBAL_BLOCK = (
    r"(?:(?<=^)|(?<=[、。…‥！？!?ー~〜っッ♪♫♡♥\s]))"
    r"(?:" + _NONVERBAL_UNIT + r")"
    + _QUESTION_GUARD
    + r"[、。…‥！!ぁぃぅぇぉァィゥェォー~〜っッ♪♫♡♥\s]*"
)
_EDGE_TAIL_RE = re.compile(r"(?:" + _TAIL_NONVERBAL_BLOCK + r")+$")

#: 整条只剩发声/标点装饰符号时按「无实义」处理。
MEANINGLESS_CHARS = frozenset("っッー〜~・、。…‥！？!?♪♫♡♥「」『』（）() 　")
_OUTER_WRAP_CHARS = "「」『』（）() 　"

# ==============================================================================
# Tier B：补漏质量评估（retry_quality）与双引擎补漏筛选（ensemble）严格词表
# ==============================================================================

PUNCT_SPACE_RE = re.compile(
    r"[\s…‥\.\-—―~～、。，．！？!?♪♫♡♥・『』「」()（）【】\"'`]+"
)

# 连续重复 2–4 个假名音节（含多组连续循环如「りんかりんかりかりかり…」「れろれろぺろぺろ」）
# 或单假名重复 ≥3 次（如「あああ」「んんんっ」），且尾部仅允许拖长音/促音/小元音，
# 避免误伤「いいよ」「おおきい」「ここだよ」。
_KANA_LOOP_RE = re.compile(
    r"^(?:(?:([ぁ-んァ-ヶーっッ]{2,4})\1+|([ぁ-んァ-ヶ])\2{2,})[ーっッぁぃぅぇぉァィゥェォ]*)+$"
)
_KANA_ONLY_RE = re.compile(r"^[ぁ-んァ-ヶーっッ]+$")
_TAIL_ELONG_RE = re.compile(r"[ーっッぁぃぅぇぉァィゥェォ]+$")
_SINGLE_KANA_FILLER = frozenset("んあいうえおはふうすっぁぃぅぇぉンアイウエオハフウスッ")


def _build_tier_b_tokens() -> frozenset[str]:
    tokens: set[str] = {
        # 单字/短喘息、呻吟、气声、摩擦/刮擦拟声（仅用于补漏/质检严格筛查，不作用于主转写）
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
        "ぱく",
        "ぱくっ",
        "ごく",
        "ごくっ",
        "ぴく",
        "しこ",
        "しゅこ",
        "かり",
        "かりっ",
        "がり",
        "がりっ",
        "カリ",
        "クリ",
        "えっ",
        "うっ",
        "うぅ",
        "うー",
        "くっ",
        "くぅ",
        "くぅっ",
        "くぅん",
        "くぅんっ",
        "くーん",
        "くーんっ",
        "ふぅん",
        "ふぅんっ",
        "はぅ",
        "はぅっ",
        "はぅん",
        "んぅ",
        "んぅっ",
        "ひゃっ",
        "やっ",
        "ぐぅ",
        "ぐぅっ",
        "ぐぷ",
        "ぐぷっ",
        "ぐぽ",
        "ぐぽっ",
        "ぐっぽ",
        "ぐっぽっ",
        "ぐっぽぐぽ",
        "ぐっぽぐぽっ",
        "くぽ",
        "くぽっ",
        "ちゅぽ",
        "ちゅぽっ",
        "ぴちゅ",
        "ぴちゅっ",
        "ぴちゅぴ",
        "ぴちゅぴっ",
    }
    # 自动并入全部 Tier A 口腔/舔舐词根与常见延展形态，保证单一真源零漂移
    for stem in TIER_A_ORAL_STEMS:
        tokens.add(stem)
        tokens.add(stem + "っ")
        if stem in _TAIL_REPEAT_STEMS:
            tokens.add(stem + stem[-1])
            tokens.add(stem + stem[-1] + "っ")
        elif stem in _OPT_RU_STEMS:
            tokens.add(stem + "る")
            tokens.add(stem + "るっ")
    tokens.add("れろぉ")
    return frozenset(tokens)


TIER_B_SFX_TOKENS: frozenset[str] = _build_tier_b_tokens()

_CHAINED_SFX_TAIL_ELONG = r"[ーっぁぃぅぇぉ]*"
_CHAINED_SFX_CONNECTORS = frozenset("んあうはふ")


def _build_chained_sfx_core_patterns() -> tuple[re.Pattern[str], ...]:
    """构建专用于 Tier B 黏连切分的平假名拟声核心原语（不含高频实词短词根）。"""
    stems: list[str] = []
    for stem in TIER_A_ORAL_STEMS:
        if stem in _TAIL_REPEAT_STEMS:
            stems.append(stem[:-1] + stem[-1] + "+")
        elif stem in _OPT_RU_STEMS:
            stems.append(stem + "る*")
        else:
            stems.append(stem)
    stems.extend(
        (
            "ぐぷ",
            "ぐぽ",
            "ぐっぽ",
            "くぽ",
            "ちゅぽ",
            "ぴちゅ",
            "ちゅ",
            "ぐぅ",
            "くぅ",
            "ふぅ",
            "はぁ",
            "すぅ",
            "んふ",
            "んむ",
        )
    )
    return tuple(re.compile(rf"(?:{pat}){_CHAINED_SFX_TAIL_ELONG}") for pat in stems)


_CHAINED_SFX_CORE_PATTERNS: tuple[re.Pattern[str], ...] = _build_chained_sfx_core_patterns()


def _is_chained_sfx_kana(folded: str) -> bool:
    """判断纯假名串（已折平假名）是否可完全切分为 >=2 个核心口腔/喘息原语与少量衔接假名。"""
    n = len(folded)
    if n < 4 or not _KANA_ONLY_RE.match(folded):
        return False
    dp = [-1] * (n + 1)
    dp[0] = 0
    for i in range(n):
        cur = dp[i]
        if cur < 0:
            continue
        if folded[i] in _CHAINED_SFX_CONNECTORS and cur > dp[i + 1]:
            dp[i + 1] = cur
        for pat in _CHAINED_SFX_CORE_PATTERNS:
            m = pat.match(folded, i)
            if m:
                j = m.end()
                if cur + 1 > dp[j]:
                    dp[j] = cur + 1
    return dp[n] >= 2


# ==============================================================================
# Tier A 公开接口（主转写管线调用）
# ==============================================================================


def strip_edge_nonverbal(text: str) -> str:
    """删掉句首/句尾的 Tier A 非台词发声（笑声、喘气、口腔/舔舐/亲吻声），句中一律不动。"""
    return strip_edge_nonverbal_ex(text)[0]


def strip_edge_nonverbal_ex(text: str) -> tuple[str, bool, bool]:
    """同 ``strip_edge_nonverbal``，另外返回 ``(cleaned, head_removed, tail_removed)``。

    两个布尔供时间轴收口使用：删掉句首的 ``んふふ / れろっ`` 后，调用方据此把起点挪到
    真正开始说话的位置，避免观众先看到一段空字幕。
    """
    if not text:
        return text, False, False
    lead = _EDGE_LEAD_RE.sub("", text)
    head_removed = len(lead) != len(text)
    out = _EDGE_TAIL_RE.sub("", lead)
    tail_removed = len(out) != len(lead)
    # 只清掉句读与空白；句尾的「…」是语义，不能跟着发声一起删
    return out.strip("、。 　"), head_removed, tail_removed


def is_nonverbal_only(text: str, dur_s: float = 0.0) -> bool:
    """整条只剩 Tier A 非台词发声或纯符号碎片时返回 ``True``。

    安全护栏：
    - 单个假名台词/感叹（``え？``、``ん…``、``あっ``、``んっ``、``えっ``）不算碎片；
      仅当单假名被拉长超过 2.0s 时视作 VAD 误切杂音。
    - 带问号的独立感叹（``はぁ？``、``んー？``）受问号护栏保护，返回 ``False``。
    """
    compact = (text or "").strip(_OUTER_WRAP_CHARS)
    if not compact:
        return True
    core = _EDGE_TAIL_RE.sub("", _EDGE_LEAD_RE.sub("", compact))
    core = "".join(ch for ch in core if ch not in MEANINGLESS_CHARS)
    if not core:
        return True
    return len(core) <= 1 and dur_s > 2.0


# ==============================================================================
# Tier B 公开接口（retry_quality / ensemble 补漏筛选调用）
# ==============================================================================


def clean_nonverbal_text(text: str) -> str:
    """去掉常见标点与空白，返回有效字符主体。"""
    return PUNCT_SPACE_RE.sub("", str(text or "")).strip()


def is_sfx_part(part: str) -> bool:
    """判断按标点切分后的单个片段是否属于 Tier A/B 纯拟声/喘息/假名循环。"""
    if not part:
        return True
    # 1) Tier A 纯拟声/笑声/口腔声效直接命中
    if is_nonverbal_only(part):
        return True
    folded = fold_kana(part)
    if part in TIER_B_SFX_TOKENS or folded in TIER_B_SFX_TOKENS or bool(_KANA_LOOP_RE.match(part)):
        return True
    base = _TAIL_ELONG_RE.sub("", part)
    base_folded = fold_kana(base)
    if base and (
        base in TIER_B_SFX_TOKENS
        or base_folded in TIER_B_SFX_TOKENS
        or bool(_KANA_LOOP_RE.match(base))
    ):
        return True
    # 仅将单个假名语气/气声（含拖长音如 すー / はー / ふーっ）视作拟声，
    # 绝不误伤 2 字真实短词（如 なに? / ダメ… / いい / ほら）
    if len(base) == 1 and base in _SINGLE_KANA_FILLER:
        return True
    if len(part) == 1 and part in _SINGLE_KANA_FILLER:
        return True
    if _is_chained_sfx_kana(folded):
        return True
    return False


def _is_dominant_kana_loop(cleaned: str) -> bool:
    """识别全假名复读幻觉（如「りんかりんかりかりかり…」「かりかえり、かえりかえり…」）。

    仅用于 Tier B（补漏质量/副稿筛选），绝不作用于主转写：
    要求全假名、长度 ≥6，且存在 2–4 假名单元非重叠重复 ≥3 次并覆盖 ≥65% 字符。
    """
    folded = fold_kana(cleaned)
    n = len(folded)
    if n < 6 or not _KANA_ONLY_RE.match(folded):
        return False
    for k in (2, 3, 4):
        for i in range(0, n - k + 1):
            unit = folded[i : i + k]
            cnt = folded.count(unit)
            if cnt >= 3 and (cnt * k) / n >= 0.65:
                return True
    return False


def is_sfx_text(text: str) -> bool:
    """判断单句文本是否属于 Tier A/B 纯拟声词、喘息、假名循环或空白。"""
    raw = str(text or "")
    cleaned = clean_nonverbal_text(raw)
    if not cleaned:
        return True
    if is_sfx_part(cleaned) or _is_dominant_kana_loop(cleaned):
        return True
    # 按标点切段后若每一小段都是拟声/假名循环，无论总字数多长均判为纯拟声
    parts = [p for p in PUNCT_SPACE_RE.split(raw) if p]
    if parts and all(is_sfx_part(p) for p in parts):
        return True
    return False
