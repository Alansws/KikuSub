"""句首语气词 / 气声的**可审查**剥离内核（纯函数，无 IO / 无模型 / 无 UI 依赖）。

这是 L2 校对期的那一层（转写期的 L1 在 :mod:`core.nonverbal` 的 Tier A，两层**互不引用**）。
L1 判「这整条有没有台词」，L2 判「句首那一个词算不算语气词」——判定对象不同，词表必须分开：

- `is_sfx_part("そうそう")` / `("だめだめ")` / `("ぎんぎん")` 实测全部返回 ``True``，
  因为它是为「整条补漏质检」设计的；拿它当句首词表会把用户要保留的实词当噪声删掉；
- 反过来 Tier A 的硬安全护栏又专门保护 ``あっ`` / ``んっ``——而那两个正是用户最烦的。
  所以 ``tests/test_filler_clean.py::test_does_not_reuse_nonverbal_tier_a`` 守着这条边界。

两条铁律（其余规则都是它的实现细节）：

1. **绝不产出空条**：剥完若什么都不剩，就停在上一轮已成功的结果（不是整条回退）；
2. **绝不留下残骸**：空引号、悬挂长音 / 波浪 / 顿号、被吞掉的对话闭合符，一律整条回退。

V1 只改文本，**不动 ``start`` / ``end``**（理由与 V2 的触发条件见执行方案 §3.5）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Literal, Sequence

# --------------------------------------------------------------------------- 词表

#: 安全档：纯气声 / 口腔拟声，句首出现基本没有实义。
#: **必须是本模块自己的常量表，绝不从 `core.nonverbal` 派生**（见模块 docstring）。
SAFE_TERMS: tuple[str, ...] = (
    "あっ",
    "あぁ",
    "あー",
    "あ〜",
    "あーっ",
    "んっ",
    "んー",
    "んぁ",
    "んむ",
    "んふ",
    "ふっ",
    "はっ",
    "うっ",
    "くっ",
    "いっ",
    "おっ",
    "おー",
    "ひゃっ",
    "むぅ",
    "ふぅ",
    "はぁ",
    "すぅ",
    "すー",
    "ふー",
    "はー",
    "ちゅ",
    "ちゅっ",
    "れろ",
    "れろっ",
    "ぺろ",
    "ぺろっ",
    "じゅるっ",
)

#: 敏感档：可能是应答 / 实义（``うん`` = 答应、``いや`` = 否定）。
#: 预览默认**不勾选**，勾了才参与剥离。
SENSITIVE_TERMS: tuple[str, ...] = (
    "あ",
    "ん",
    "うん",
    "え",
    "えっ",
    "えー",
    "いや",
    "まあ",
    "ねえ",
    "あの",
    "その",
    "えっと",
)

#: 判定边界：候选词后面跟这些之一（或行尾）才承认它是「句首那个词」。
#: **刻意排除**长音符 ``ー``、波浪 ``〜 ~``、促音 ``っ``——``あーそうだよね`` 若允许
#: ``ー`` 作边界，会在最长优先失效时剥出 ``ーそうだよね``（实测踩过）。
BOUNDARY = "、，,。．.…‥・:：;；!！?？♪♫♡♥）\u300d\u300f\u3011" + " \u3000\t"

#: 消费集：命中后**真正吞掉**的字符。闭合符 ``） 」 』 】`` 只用于证明边界，
#: 绝不能被吞——``あっ、」そう`` 吞掉 ``」`` 会把两个人的对话边界吃没。
CONSUME = "、，,。．.…‥・:：;；♪♫♡♥" + " \u3000\t"

#: 开引号 → 对应闭合符（规则 5）。
CLOSER: dict[str, str] = {"「": "」", "『": "』", "（": "）", "(": ")"}

#: 口腔拟声（规则 7 用）：剥掉的**全部**是这些、且残留仍以这些开头 → 整条是连续拟声串。
ORAL_TERMS: frozenset[str] = frozenset(
    {"ちゅ", "ちゅっ", "れろ", "れろっ", "ぺろ", "ぺろっ", "じゅるっ"}
)

#: 规则 6 的悬挂符集合：剥完首字符是这些 → 整条回退。
_DANGLING = "ー〜~、。…,）」』】"

#: 规则 4 的问号护航（与 `core.nonverbal._QUESTION_GUARD` 同口径：没听清的反问不删）。
_QUESTION = "？?"

#: 最多连续剥几轮（``ん、ふぅ…はぁ…ん、だす`` 需要 4 轮）。
MAX_ROUNDS = 4

Tier = Literal["safe", "sensitive"]


# --------------------------------------------------------------------------- 数据结构


@dataclass(frozen=True)
class FillerResult:
    """单条剥离结果：``text`` 为结果文本，``hits`` 为按顺序剥掉的词。"""

    text: str
    hits: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.hits)

    def to_dict(self) -> dict:
        return {"text": self.text, "hits": list(self.hits)}


@dataclass(frozen=True)
class CleanHit:
    """预演里的一条命中（``before`` / ``after`` 供面板做前后对照）。"""

    index: int
    before: str
    after: str
    removed: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "before": self.before,
            "after": self.after,
            "removed": list(self.removed),
        }


@dataclass(frozen=True)
class FillerPlan:
    """整轨预演结果（``texts`` 与入参等长，未命中的原样回填）。"""

    texts: list[str]
    hits: list[CleanHit] = field(default_factory=list)

    @property
    def changed(self) -> list[int]:
        return [hit.index for hit in self.hits]

    @property
    def total(self) -> int:
        return len(self.texts)

    def to_dict(self) -> dict:
        return {
            "hits": [hit.to_dict() for hit in self.hits],
            "changed": self.changed,
            "total": self.total,
            "removed": sum(len(hit.removed) for hit in self.hits),
        }


# --------------------------------------------------------------------------- 词表装配


def terms_for_tiers(
    *,
    include_safe: bool = True,
    include_sensitive: bool = False,
    extra: Iterable[str] | None = None,
) -> list[str]:
    """按档位拼出词表；``extra``（用户自加）**一律归入安全档**，没有 tier 参数。

    去重后按长度降序返回——最长优先是规则 2 的前提，词表顺序不该影响结果。
    """
    seen: dict[str, None] = {}
    if include_safe:
        for term in SAFE_TERMS:
            seen.setdefault(term, None)
    if include_sensitive:
        for term in SENSITIVE_TERMS:
            seen.setdefault(term, None)
    for term in extra or ():
        cleaned = str(term or "").strip()
        if cleaned:
            seen.setdefault(cleaned, None)
    return sorted(seen, key=lambda t: (-len(t), t))


# --------------------------------------------------------------------------- 核心


def strip_leading_fillers(
    text: str,
    terms: Sequence[str],
    *,
    muted: Sequence[str] = (),
) -> FillerResult:
    """剥离句首语气词。``muted`` 里的词**先于一切判定**被跳过（用户说「别删」就是别删）。

    七条规则的顺序不能改（每条都对应一个原型实测出来的错误，见执行方案 §3.2 / §3.4）。
    """
    raw = str(text or "")
    if not raw:
        return FillerResult(raw, [])

    # 规则 1：位置只在最开头；前置空白随剥离一起消失。
    lead_len = len(raw) - len(raw.lstrip(" \u3000\t"))
    cur = raw[lead_len:]
    if not cur:
        return FillerResult(raw, [])

    muted_set = {str(m or "").strip() for m in (muted or ()) if str(m or "").strip()}
    candidates = [str(t) for t in (terms or ()) if str(t)]

    open_q = ""
    # 规则 5 的前半：先在开引号内剥，剥完再判是否掏空。
    if cur[:1] in CLOSER:
        open_q, cur = cur[0], cur[1:]

    hits: list[str] = []
    for _ in range(MAX_ROUNDS):
        best = ""
        for term in candidates:
            # 最长优先；muted 最优先，先于一切判定（顺序不能反）。
            if term in muted_set:
                continue
            if not cur.startswith(term) or len(term) <= len(best):
                continue
            nxt = cur[len(term) : len(term) + 1]
            if nxt and nxt in _QUESTION:  # 规则 4：反问不删
                continue
            if nxt == "" or nxt in BOUNDARY:  # 规则 2：判定集
                best = term
        if not best:
            break
        rest = cur[len(best) :].lstrip(CONSUME)  # 规则 2b：消费集，且吞掉**连续**分隔符
        if not rest.strip():  # 规则 3：停在这里，保留上一轮结果
            break
        cur = rest
        hits.append(best)

    if not hits:
        return FillerResult(raw, [])

    if open_q and cur[:1] == CLOSER[open_q]:  # 规则 5：引号里什么都不剩
        return FillerResult(raw, [])
    if cur[:1] in _DANGLING:  # 规则 6：悬挂符
        return FillerResult(raw, [])
    if all(h in ORAL_TERMS for h in hits) and any(cur.startswith(o) for o in ORAL_TERMS):
        return FillerResult(raw, [])  # 规则 7：连续拟声串整条不剥
    # 规则 7b：整条仅由同一批已剥拟声/气声词重复构成（如「すー…すー…」），保留原貌不砍半。
    probe = cur
    hit_terms = sorted(set(hits), key=len, reverse=True)
    while probe:
        matched = next(
            (
                h
                for h in hit_terms
                if probe.startswith(h)
                and (
                    len(probe) == len(h)
                    or probe[len(h) : len(h) + 1] in BOUNDARY
                )
            ),
            "",
        )
        if not matched:
            break
        probe = probe[len(matched) :].lstrip(CONSUME)
    if not probe.strip():
        return FillerResult(raw, [])
    return FillerResult((open_q + cur) if open_q else cur, list(hits))


def plan_clean(
    texts: Sequence[str],
    *,
    include_safe: bool = True,
    include_sensitive: bool = False,
    extra: Iterable[str] | None = None,
    muted: Sequence[str] = (),
) -> FillerPlan:
    """整轨预演：与真正提交走**同一个函数**（预览看到的 = 跑出来的）。

    只产出文本，``cue.id`` 的搬运由调用方负责（见执行方案 §5 BUG-1）。
    """
    terms = terms_for_tiers(
        include_safe=include_safe, include_sensitive=include_sensitive, extra=extra
    )
    out: list[str] = []
    hits: list[CleanHit] = []
    for index, text in enumerate(texts):
        result = strip_leading_fillers(text, terms, muted=muted)
        out.append(result.text)
        if result.hits:
            hits.append(
                CleanHit(
                    index=index,
                    before=str(text or ""),
                    after=result.text,
                    removed=list(result.hits),
                )
            )
    return FillerPlan(texts=out, hits=hits)


__all__ = [
    "SAFE_TERMS",
    "SENSITIVE_TERMS",
    "BOUNDARY",
    "CONSUME",
    "ORAL_TERMS",
    "MAX_ROUNDS",
    "FillerResult",
    "CleanHit",
    "FillerPlan",
    "terms_for_tiers",
    "strip_leading_fillers",
    "plan_clean",
]
