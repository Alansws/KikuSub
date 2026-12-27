"""翻译风格库的纯提示词渲染、三元组解析、差异候选抽取与批选样打分（Package 4）。

刻意与 core/translation_style.py 的 JSON 存储/CRUD 半边（L84–L1386 与
import_triplets L1482–L1543）解耦，为后续存储 ADR（议题六）铺路。
为保证 test_import_graph.py P7 模块级零环，存储侧辅助函数一律采用函数内延迟 import。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Sequence

if TYPE_CHECKING:
    from .translation_style import StyleExample

from .dual_review import fold_kana
from .i18n import is_punctuation_only_change

STYLE_BLOCK_TITLE = "【翻译风格校准（务必贴合以下口味）】"
DEFAULT_MAX_TOTAL = 12
DEFAULT_MAX_PINNED = 5
DEFAULT_MAX_CHARS = 1600
DEFAULT_MAX_CPL = 20
MAX_JP = 240
MAX_ZH = 240
MAX_REASON = 200
MAX_DISTILL_EXAMPLES = 120

_KANJI_RUN = re.compile(r"[一-鿿々]{2,}")
_KATAKANA_RUN = re.compile(r"[ァ-ヺー]{2,}")
_SPACES = re.compile(r"\s+")
_PUNCT_ONLY = re.compile(r"[\s、。，．！？!?.,~〜…\-—「」『』（）()\"'“”‘’]")


def _norm(text: str) -> str:
    import unicodedata
    return _SPACES.sub(" ", unicodedata.normalize("NFKC", str(text or ""))).strip()


def _clip(text: str, limit: int) -> str:
    return _norm(text)[:limit]


def fold(text: str) -> str:
    return fold_kana(_norm(text)).lower()


def _clean_banned_zh(raw: Any) -> list[str]:
    from .translation_style import _clean_banned_zh as _impl
    return _impl(raw)


def _profiles_for(*args: Any, **kwargs: Any) -> Any:
    from .translation_style import _profiles_for as _impl
    return _impl(*args, **kwargs)


def profiles_in_scope(*args: Any, **kwargs: Any) -> Any:
    from .translation_style import profiles_in_scope as _impl
    return _impl(*args, **kwargs)


def resolve_scoped_term_prefs(*args: Any, **kwargs: Any) -> Any:
    from .translation_style import resolve_scoped_term_prefs as _impl
    return _impl(*args, **kwargs)


def load_store(*args: Any, **kwargs: Any) -> dict:
    from .translation_style import load_store as _impl
    return _impl(*args, **kwargs)


def extract_anchors(text: str) -> list[str]:
    from .translation_style import extract_anchors as _impl
    return _impl(text)


def _clean_example(raw: dict) -> dict | None:
    from .translation_style import _clean_example as _impl
    return _impl(raw)


#: 代码围栏（外部 AI 交回的 Markdown 里必然有）：整行跳过，不能当成样本。
_FENCE = re.compile(r"^\s*(```|~~~)")
#: Markdown 表格分隔行（`| --- | :---: |`）与 setext 下划线：都不是样本。
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
#: 序号 / 列表前缀：`1. ` `1、` `(1)` `- ` `・` `①`。
_LIST_PREFIX = re.compile(r"^\s*(?:[-*・•]\s+|\d+\s*[.)、．]\s*|\(\d+\)\s*|[①-⑳]\s*)")
#: 表头词后面的括注：`原文（日文）` → `原文`。
_BRACKETED = re.compile(r"[（(][^）)]*[)）]")
#: 表头行首列（`原文 | AI 初译 | 我的理想译文`）——表头不是样本。
_HEADER_FIRST = {
    "原文",
    "原句",
    "日文",
    "日文原文",
    "日语原文",
    "日文原句",
    "jp",
    "source",
    "original",
    "japanese",
}


def _strip_table_cell(line: str) -> str:
    """剥掉 Markdown 表格行首尾的 `|` 与两侧空白。"""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return text.strip()


def _is_header_row(parts: list[str]) -> bool:
    """`原文 | AI 初译 | 我的理想译文` 这类表头（含英文表头）。

    只认**整格就是表头词**的情形（`原文（日文）` 这类括注先剥掉再比）。
    不能写成「首列含『原文』且后面某列含『译』」——`原文一；错译一；好译一`
    这种正常样本会被误判成表头整行丢掉（2026-12-14 单测逮到）。
    """
    head = _BRACKETED.sub("", fold(parts[0])).strip(" *`_[]:|")
    return head in _HEADER_FIRST


def parse_triplet_text(text: str) -> list[dict]:
    """开箱批量文本：每行 `原文；AI 译文；理想译文`。

    分隔符自动识别全角分号 `；`、半角 `;`、Tab、竖线 `|`（取该行出现次数最多的
    那一个；并列时按这个顺序优先）。只有两列时 `bad_zh` 留空。空行与 `#` 注释跳过。

    2026-12-14（T3）：外部 AI 交回来的是 **Markdown**，不是干净的三列文本。
    这里主动剥掉代码围栏行、表格分隔行、表头行、首尾 `|` 与 `1.` / `- ` 这类
    序号前缀——用户「复制外部 AI 的整理结果 → 粘贴导入」不该先手工洗一遍。
    与 `formatStyleExamplesForCopy()`（前端 `lib/styleList.ts`）严格互逆：
    那边输出 `原文；AI 初译；我的理想译文`，这边一定能原样解析回来。
    """
    rows: list[dict] = []
    seps = ("；", ";", "\t", "|")
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or _FENCE.match(line):
            continue
        if _TABLE_SEP.match(line):
            continue
        # 先剥表格竖线再剥序号（`- | a | b |` 两种顺序都要认），最后再剥一次竖线。
        line = _strip_table_cell(_LIST_PREFIX.sub("", _strip_table_cell(line)))
        if not line:
            continue
        counts = {sep: line.count(sep) for sep in seps}
        sep = max(seps, key=lambda key: (counts[key], -seps.index(key)))
        if counts[sep] <= 0:
            continue
        parts = [seg.strip() for seg in line.split(sep)]
        # 连续分隔符产生的空列只在**两列**语义下有意义（`原文；；理想译文`）；
        # 这里保留空列位置，最后再按长度取前三个非空以外的规则处理。
        if len(parts) < 2:
            continue
        if _is_header_row(parts):
            continue
        if len(parts) == 2 or (len(parts) >= 3 and not parts[1]):
            bad, good = "", parts[-1]
        else:
            bad, good = parts[1], parts[2]
        jp = parts[0]
        if not jp or not good:
            continue
        rows.append({"jp": jp[:MAX_JP], "bad_zh": bad[:MAX_ZH], "good_zh": good[:MAX_ZH]})
    return rows

# --------------------------------------------------------------------------- 候选（AI vs 人工）


def _strip_punct(text: str) -> str:
    return _PUNCT_ONLY.sub("", _norm(text))


def _similarity(left: str, right: str) -> float:
    """粗粒度相似度（字符 2-gram Jaccard；够用来过滤「只改标点」与排序）。"""
    a, b = _strip_punct(left), _strip_punct(right)
    if not a or not b:
        return 0.0
    ga = {a[i : i + 2] for i in range(max(1, len(a) - 1))}
    gb = {b[i : i + 2] for i in range(max(1, len(b) - 1))}
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def extract_diff_candidates(
    cues: Iterable[Any],
    ai_initial: Iterable[str],
    current_texts: Iterable[str],
    existing_examples: Iterable[dict] = (),
    *,
    ai_initial_bases: Sequence[str] | None = None,
    max_items: int = 0,
) -> dict:
    """找出「AI 初译 vs 人工精修」的差异句，并计算本片初译通过率。

    - 只改标点 / 空格 / 换行的不算（用户没表达新的译法偏好）；
    - 已入库的同一对（原文 + 理想译文）不重复给；
    - 若传入 ``ai_initial_bases`` 且某条的快照非空并与当前原文发生实质变化，
      跳过该句（不计入 ``with_ai`` / ``pass_rate``，并递增 ``skipped_source_changed``）；
    - 结果按「改动幅度 + 可读性」降序，交付核对台的收割抽屉直接用。

    `max_items`：`<= 0`（默认）表示**不截断**——收割抽屉要的是「本片全部差异句」。
    旧默认 60 / 上限 200 会让一部 400 句的片子只收得下前 60 条，用户以为「收割
    完了」，实际漏掉大半（2026-12-14 / T3）。

    返回 ``{candidates, total, with_ai, accepted, edited, skipped_source_changed, pass_rate}``。
    """
    cue_list = list(cues or ())
    ai_list = [str(item or "") for item in (ai_initial or ())]
    ai_bases = (
        [str(item or "") for item in ai_initial_bases]
        if ai_initial_bases is not None
        else None
    )
    current = [str(item or "") for item in (current_texts or ())]
    known = {
        (fold(item.get("jp")), fold(item.get("good_zh")))
        for item in (existing_examples or ())
        if isinstance(item, dict)
    }
    total = len(cue_list)
    with_ai = 0
    accepted = 0
    skipped_source_changed = 0
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for index, cue in enumerate(cue_list):
        ai_text = ai_list[index] if index < len(ai_list) else ""
        human = current[index] if index < len(current) else ""
        if not ai_text.strip():
            continue
        jp = str(getattr(cue, "text", "") or "")
        if ai_bases is not None and index < len(ai_bases):
            ai_base = ai_bases[index]
            if ai_base.strip() and ai_base.strip() != jp.strip() and not is_punctuation_only_change(ai_base, jp):
                skipped_source_changed += 1
                continue
        with_ai += 1
        if _strip_punct(ai_text) == _strip_punct(human):
            accepted += 1
            continue
        if not human.strip():
            # 空串不是「我的理想译文」，是「这条没译」。
            continue
        pair = (fold(jp), fold(human))
        if pair in known or pair in seen:
            continue
        seen.add(pair)
        similarity = _similarity(ai_text, human)
        score = round((1.0 - similarity) + min(len(human) / 80.0, 1.0) * 0.15, 4)
        candidates.append(
            {
                "index": index,
                "jp": jp,
                "bad_zh": ai_text,
                "good_zh": human,
                "score": score,
            }
        )
    candidates.sort(key=lambda row: (-row["score"], row["index"]))
    edited = with_ai - accepted
    limit = max(0, int(max_items or 0))
    return {
        "candidates": candidates[:limit] if limit else candidates,
        "total": total,
        "with_ai": with_ai,
        "accepted": accepted,
        "edited": edited,
        "skipped_source_changed": skipped_source_changed,
        "pass_rate": round(accepted / with_ai, 4) if with_ai else 0.0,
    }


# --------------------------------------------------------------------------- 检索与注入


def _content_grams(text: str, size: int) -> set[str]:
    folded = _SPACES.sub("", fold(text))
    if len(folded) < size:
        return set()
    return {folded[i : i + size] for i in range(len(folded) - size + 1)}


def _term_overlap(example: StyleExample, batch_folded: list[str], batch_grams: set[str]) -> tuple[int, int]:
    """返回 `(词锚点命中数, 词根/ngram 重叠分)`。"""
    anchor_hits = 0
    for term in example.terms:
        needle = fold(term)
        if needle and any(needle in text for text in batch_folded):
            anchor_hits += 1
    vocab = set(_KANJI_RUN.findall(example.jp)) | set(_KATAKANA_RUN.findall(example.jp))
    root_hits = sum(1 for token in vocab if fold(token) in " ".join(batch_folded))
    if batch_grams:
        overlap = len(_content_grams(example.jp, 2) & batch_grams)
        overlap += len(_content_grams(example.jp, 3) & batch_grams)
        root_hits += overlap
    return anchor_hits, root_hits


def _score_example(
    example: StyleExample,
    batch_folded: list[str],
    batch_grams: set[str],
) -> float:
    """综合相关分：词锚点 5.0 > 词根/ngram 重叠 3.0/1.5 > 反例丰富度 0.5。"""
    anchors, overlap = _term_overlap(example, batch_folded, batch_grams)
    score = anchors * 5.0 + min(overlap, 40) * 0.15
    if anchors:
        score += 1.5
    if example.bad_zh:
        score += 0.5
    if example.pinned:
        score += 0.2
    return score


_JP_TRIGGER_SPLIT_RE = re.compile(r"[/／|｜]+")


def _split_jp_triggers(raw_jp: Any) -> list[str]:
    """按 `/` / `／` / `|` / `｜` 拆分多写法触发词，逐段 fold 后保序去重。"""
    text = str(raw_jp or "")
    if not text:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for part in _JP_TRIGGER_SPLIT_RE.split(text):
        norm = fold(part)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def select_for_batch(
    batch_jp: Iterable[str],
    *,
    profile: str = "",
    max_total: int = DEFAULT_MAX_TOTAL,
    max_pinned: int | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    path: str | Path | None = None,
) -> dict:
    """按当前批次台词动态召回示范（预算受控）。

    返回 ``{examples, term_prefs, profile, pinned, total, chars, truncated}``。
    `examples` 已经按「黄金置顶在前、其余按相关分」排好；调用方只渲染。
    """
    store = load_store(path)
    pid = _clip(profile, 40) or store.get("active_profile") or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    profile_row = next(
        (row for row in store["profiles"] if row["id"] == pid), store["profiles"][0]
    )
    total_cap = max(1, int(max_total or profile_row.get("max_inject") or DEFAULT_MAX_TOTAL))
    raw_cap = max_pinned if max_pinned is not None else profile_row.get("max_pinned")
    pinned_cap = max(0, min(total_cap, int(raw_cap if raw_cap is not None else DEFAULT_MAX_PINNED)))
    char_cap = max(200, int(max_chars or DEFAULT_MAX_CHARS))

    batch = [str(item or "") for item in (batch_jp or ())]
    batch_folded = [fold(item) for item in batch]
    pair_folded = [fold(f"{batch[i]} / {batch[i + 1]}") for i in range(len(batch) - 1)]
    match_folded = batch_folded + pair_folded
    batch_grams: set[str] = set()
    for text in batch:
        batch_grams |= _content_grams(text, 2)
        batch_grams |= _content_grams(text, 3)
    joined = " ".join(batch_folded)

    # S-B5：分组强隔离——默认不继承 `default`，只有显式勾了才并上。
    scopes = _profiles_for(store, pid)
    banned_zh: list[str] = []
    seen_banned: set[str] = set()
    for prof in store["profiles"]:
        if prof["id"] not in scopes:
            continue
        for word in _clean_banned_zh(prof.get("banned_zh")):
            if word not in seen_banned:
                seen_banned.add(word)
                banned_zh.append(word)
                if len(banned_zh) >= 60:
                    break
        if len(banned_zh) >= 60:
            break
    # 词级偏好：命中即进（最省 token，且 100% 精准防踩坑；本组优先覆写通用默认）。
    term_prefs = []
    for row in resolve_scoped_term_prefs(store, pid):
        triggers = _split_jp_triggers(row.get("jp"))
        if triggers and any(t in joined for t in triggers):
            term_prefs.append(row)
            if len(term_prefs) >= 8:
                break

    from .translation_style import StyleExample
    pool = [
        StyleExample.from_mapping(row)
        for row in store["examples"]
        if row["profile"] in scopes
    ]
    pinned = [item for item in pool if item.pinned][:pinned_cap]
    rest = [item for item in pool if not item.pinned]
    scored = sorted(
        ((_score_example(item, match_folded, batch_grams), item) for item in rest),
        key=lambda pair: -pair[0],
    )

    picked: list[dict] = []
    used_chars = 0
    truncated = False
    for item in pinned:
        cost = len(item.jp) + len(item.bad_zh) + len(item.good_zh) + 24
        if used_chars + cost > char_cap:
            truncated = True
            break
        picked.append(item.to_dict())
        used_chars += cost
    limit = total_cap - len(picked)
    for score, item in scored:
        if limit <= 0:
            truncated = True
            break
        if score <= 0.6 and not picked:
            break
        cost = len(item.jp) + len(item.bad_zh) + len(item.good_zh) + 24
        if used_chars + cost > char_cap:
            truncated = True
            break
        picked.append(item.to_dict())
        used_chars += cost
        limit -= 1
    return {
        "profile": pid,
        "profile_name": str(profile_row.get("name") or pid),
        "examples": picked,
        "term_prefs": term_prefs,
        "banned_zh": banned_zh,
        "pinned": len(pinned),
        "total": len(picked),
        "chars": used_chars,
        "truncated": truncated,
    }


STYLE_BLOCK_TITLE = "【翻译风格校准示例"


def format_style_block(selection: dict, *, title: str = STYLE_BLOCK_TITLE) -> str:
    """给 LLM 的对比示范块；空选择返回空串（调用方不必先判断）。"""
    examples = [row for row in (selection or {}).get("examples") or [] if row.get("jp")]
    prefs = [row for row in (selection or {}).get("term_prefs") or [] if row.get("jp")]
    banned_zh = _clean_banned_zh((selection or {}).get("banned_zh"))
    if not examples and not prefs and not banned_zh:
        return ""
    lines = [
        f"{title}（请严格对齐「✓ 理想」的用词直白度、口语节奏与字数，"
        "避免「✕ 避免」中的翻译腔、委婉或啰嗦写法）】"
    ]
    if banned_zh:
        lines.append("全局禁词（严禁出现）：" + " / ".join(banned_zh))
    if prefs:
        parts = []
        for row in prefs[:8]:
            avoid = [str(item) for item in (row.get("avoid") or []) if str(item)]
            tail = f"（不用：{' / '.join(avoid)}）" if avoid else ""
            parts.append(f"{row.get('jp')} → {row.get('prefer')}{tail}")
        lines.append("词汇偏好：" + "；".join(parts))
    for index, row in enumerate(examples, start=1):
        lines.append(f"{index}. 原文：{row['jp']}")
        if row.get("bad_zh"):
            lines.append(f"   ✕ 避免：{row['bad_zh']}")
        lines.append(f"   ✓ 理想：{row['good_zh']}")
        if row.get("reason"):
            lines.append(f"   备注：{row['reason']}")
        if " / " in str(row.get("jp") or ""):
            lines.append("   [跨行示例：按 / 对应前后两条时间轴，严禁互换语序]")
    return "\n".join(lines)


def active_profile_forbids_mid_ellipsis(
    path: str | Path | None = None,
    *,
    profile: str | None = None,
) -> bool:
    """判定当前活跃（或显式指定）风格档（含作用域继承）是否开启了 ``forbid_mid_ellipsis``。"""
    store = load_store(path)
    if profile is not None:
        raw_profile = str(profile).strip()
        if raw_profile == "" or raw_profile.lower() == "off" or raw_profile == "关闭":
            return False
        pid = raw_profile
    else:
        pid = str(store.get("active_profile") or "default").strip() or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    scopes = profiles_in_scope(store, pid)
    return any(
        bool(prof.get("forbid_mid_ellipsis"))
        for prof in store["profiles"]
        if prof["id"] in scopes
    )


def lint_translation_items(
    items: Iterable[dict],
    *,
    profile: str = "",
    max_cpl: int = DEFAULT_MAX_CPL,
    path: str | Path | None = None,
) -> dict:
    """对翻译提案条目执行零-token 确定性风格质检。"""
    raw_profile = str(profile or "").strip()
    if raw_profile.lower() == "off" or raw_profile == "关闭":
        return {"profile": "", "warning_count": 0, "warnings": [], "counts": {}}
    store = load_store(path)
    if raw_profile in {"", "auto"} or raw_profile.lower() == "auto":
        pid = str(store.get("active_profile") or "default").strip() or "default"
    else:
        pid = _clip(raw_profile, 40) or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    scopes = profiles_in_scope(store, pid)

    banned_zh: list[str] = []
    seen_banned: set[str] = set()
    forbid_mid_ellipsis = False
    for prof in store["profiles"]:
        if prof["id"] not in scopes:
            continue
        if prof.get("forbid_mid_ellipsis"):
            forbid_mid_ellipsis = True
        for word in _clean_banned_zh(prof.get("banned_zh")):
            if word not in seen_banned:
                seen_banned.add(word)
                banned_zh.append(word)

    scoped_prefs = resolve_scoped_term_prefs(store, pid)

    warnings: list[dict] = []
    counts: dict[str, int] = {}

    def _add(idx, kind: str, detail: str, matched: str) -> None:
        warnings.append({"i": idx, "kind": kind, "detail": detail, "matched": matched})
        counts[kind] = counts.get(kind, 0) + 1

    for raw in items or ():
        if not isinstance(raw, dict):
            continue
        idx = raw.get("i")
        before = str(raw.get("before") or "")
        after = str(raw.get("after") or "").strip()
        if not after:
            continue
        for word in banned_zh:
            if word in after:
                _add(idx, "banned_word", f"命中禁词：{word}", word)
        folded_before = fold(before)
        if folded_before:
            for pref in scoped_prefs:
                triggers = _split_jp_triggers(pref.get("jp"))
                if not triggers or not any(t in folded_before for t in triggers):
                    continue
                for avoid in pref.get("avoid") or []:
                    av = str(avoid or "").strip()
                    if av and av in after:
                        _add(
                            idx,
                            "term_avoid",
                            f"{pref.get('jp')} 避免用「{av}」（推荐：{pref.get('prefer') or ''}）",
                            av,
                        )
        if forbid_mid_ellipsis:
            trimmed = re.sub(r"(?:……|\.\.\.|…)+\s*$", "", after)
            if "……" in trimmed or "..." in trimmed:
                matched = "……" if "……" in trimmed else "..."
                _add(idx, "mid_ellipsis", "句中出现省略号", matched)
        if max_cpl > 0:
            compact_len = len(re.sub(r"\s+", "", after))
            if compact_len > max_cpl:
                _add(idx, "long_line", f"字数 {compact_len} > {max_cpl}", str(compact_len))

    return {
        "profile": pid,
        "warning_count": len(warnings),
        "warnings": warnings[:50],
        "counts": counts,
    }


def format_preview(selection: dict) -> dict:
    """给「复制前预览」用的紧凑摘要（不含正文）。"""
    examples = selection.get("examples") or []
    return {
        "profile": selection.get("profile", "default"),
        "count": len(examples),
        "pinned": sum(1 for row in examples if row.get("pinned")),
        "dynamic": sum(1 for row in examples if not row.get("pinned")),
        "term_prefs": len(selection.get("term_prefs") or []),
        "chars": selection.get("chars", 0),
        "items": [
            {
                "id": row.get("id", ""),
                "jp": row.get("jp", ""),
                "pinned": bool(row.get("pinned")),
            }
            for row in examples
        ],
    }


# --------------------------------------------------------------------------- 本地短批打包（KV Prefix Cache 友好）


#: 本地模型上下文档位 → 每批动态召回的预算 `(示例条数, 字符上限)`。
#: 用户主力走本机 LM Studio 短批（2048 context），那里塞 12 条示范会挤掉正文。
LOCAL_BATCH_TIERS: tuple[tuple[int, int, int], ...] = (
    (2048, 3, 400),
    (4096, 6, 800),
    (8192, 10, 1400),
)

#: 本地短批 system 尾部固定块的标题（同一份内容字节级不变才能吃上 Prefix Cache）。
LOCAL_STYLE_FIXED_TITLE = "【翻译风格固定约束（全片不变）】"
#: 本地短批 user 消息里动态示例块的标题（每批不同，不能进 system）。
LOCAL_STYLE_DYNAMIC_TITLE = "【本批风格参考（按这几句台词召回）】"


def local_batch_budget(context: int | None) -> tuple[int, int]:
    """按本地模型的实际上下文档位给 `(示例条数, 字符上限)`。

    档位取「不超过实际 context 的最大一档」；比最小档还小时用最小档但把字符
    上限再压一半——宁可少给示范，也不让示范挤掉要翻译的正文。
    """
    ctx = int(context or 0)
    if ctx <= 0:
        return LOCAL_BATCH_TIERS[0][1], LOCAL_BATCH_TIERS[0][2]
    for limit, count, chars in LOCAL_BATCH_TIERS:
        if ctx <= limit:
            return count, chars
    return LOCAL_BATCH_TIERS[-1][1], LOCAL_BATCH_TIERS[-1][2]


def build_fixed_style_prefix(
    profile: str = "",
    *,
    path: str | Path | None = None,
) -> str:
    """全片固定、**字节级不变**的风格前缀（`term_prefs` + 黄金置顶示例）。

    为什么必须固定：LM Studio 的 KV Prefix Cache 只在前缀逐字节相同时命中。
    把动态召回的示例混进来会让每批前缀都不同，缓存全部失效，2048 context 下
    重算一遍 prompt 就是几十秒。所以这里只放「全片不会变」的那部分。

    没有任何内容时返回空串（调用方直接把 system 原样用）。
    """
    store = load_store(path)
    pid = _clip(profile, 40) or store.get("active_profile") or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    prefs = resolve_scoped_term_prefs(store, pid)
    from .translation_style import StyleExample
    pinned = [
        StyleExample.from_mapping(row)
        for row in store["examples"]
        if row["profile"] in _profiles_for(store, pid) and bool(row.get("pinned"))
    ]
    if not prefs and not pinned:
        return ""
    lines = [LOCAL_STYLE_FIXED_TITLE]
    if prefs:
        parts = []
        for row in prefs[:12]:
            avoid = [str(item) for item in (row.get("avoid") or []) if str(item)]
            tail = f"（不用：{' / '.join(avoid)}）" if avoid else ""
            parts.append(f"{row.get('jp')} → {row.get('prefer')}{tail}")
        lines.append("词汇偏好：" + "；".join(parts))
    for row in pinned[:5]:
        lines.append(f"原文：{row.jp}")
        if row.bad_zh:
            lines.append(f"  ✕ 避免：{row.bad_zh}")
        lines.append(f"  ✓ 理想：{row.good_zh}")
    return "\n".join(lines)


def format_local_dynamic_block(selection: dict) -> str:
    """每批动态召回的小块（只放非置顶示例，置顶已进固定前缀）。

    与 :func:`format_style_block` 的区别：这里**不复述**置顶示例（否则同一份内容
    在 prompt 里出现两次），也不带大标题——本地小上下文里省下的每 20 字都有用。
    """
    examples = [
        row
        for row in (selection or {}).get("examples") or []
        if row.get("jp") and not row.get("pinned")
    ]
    if not examples:
        return ""
    lines = [LOCAL_STYLE_DYNAMIC_TITLE]
    for row in examples:
        lines.append(f"· {row['jp']}")
        if row.get("bad_zh"):
            lines.append(f"  ✕ {row['bad_zh']}")
        lines.append(f"  ✓ {row['good_zh']}")
    return "\n".join(lines)


def local_selection(
    batch_jp: Iterable[str],
    *,
    profile: str = "",
    context: int | None = None,
    path: str | Path | None = None,
) -> dict:
    """本地短批的一次召回：按上下文档位裁剪，且**不再重复**已进固定前缀的置顶示例。"""
    count, chars = local_batch_budget(context)
    selection = select_for_batch(
        batch_jp,
        profile=profile,
        max_total=count,
        max_pinned=0,
        max_chars=chars,
        path=path,
    )
    return selection


# --------------------------------------------------------------------------- 蒸馏


def build_distill_prompt(
    examples: Iterable[dict],
    *,
    base_prompt: str = "",
    profile_name: str = "",
    term_prefs: Iterable[dict] = (),
    max_items: int | None = None,
) -> str:
    """生成「风格规则蒸馏」元提示词：打包对比样本，让外部最强模型升级翻译模板。

    `max_items`：`None` 或 `<= 0` 表示**全量打包**（2026-12-14 起默认如此）。

    以前这里硬截断 120 条样本 / 40 条词偏好 / 6000 字符基准模板，而且是静默截断：
    用户看到「已打包」，实际发出去的是一份被砍掉尾巴的提示词——长模板被砍在
    `{{SRT}}` 之前时，外部模型会照着「没有字幕占位符」的模板改写，回写后整条轨就废了。
    宁可提示词长一点，也不能少给一条样本、少给一个占位符。
    """
    limit = 0 if max_items is None else int(max_items)
    rows = [row for row in (examples or ()) if isinstance(row, dict) and row.get("jp")]
    if limit > 0:
        rows = rows[:limit]
    prefs = [row for row in (term_prefs or ()) if isinstance(row, dict) and row.get("jp")]
    has_base = bool(base_prompt.strip())
    lines = [
        "你是翻译风格分析师。下面是我在字幕核对台里积累的「AI 初译 vs 我的精修终稿」对照样本"
        + (f"（风格分组：{profile_name}）。" if profile_name else "。"),
        "",
        "请基于这些对比样本提炼我的翻译风格，并**严格按下面两段的标题原样分段输出**"
        "（我会用脚本按标题截取，标题写错或改名会导致无法自动回写）：",
        "",
        "=== 风格规则摘要 ===",
        "1. 硬性用词对照表：原文词 → 我的固定译法（只收反复出现的，一行一条，形如 `原文 → 译法`）；",
        "2. 3–8 条具体可执行的语感 / 避坑规则：每条都要能直接照着改一句译文，"
        "禁止写「更自然」「更贴切」这类空泛形容词。",
    ]
    if has_base:
        lines += [
            "",
            "=== 新版翻译提示词全文 ===",
            "在下面给的 V1 提示词基础上**有机融入**上面提炼的规则，输出可直接替换 V1 的完整正文。"
            "硬性要求：",
            "- **逐字保留所有 `{{...}}` 占位符**（如 `{{LANG}}` / `{{SRT}}` / `{{RANGE_HINT}}` / "
            "`{{STYLE_EXAMPLES}}`），不许改名、不许删掉、不许换位置到会被漏填的地方；",
            "- 保留 V1 的输出格式约束（只输出译文、条数与序号规则等），不要删掉；",
            "- 这一段只放提示词正文本身，不要加解释、不要加 Markdown 代码围栏以外的多余内容。",
        ]
    else:
        lines += [
            "",
            "=== 新版翻译提示词全文 ===",
            "本次没有提供 V1 模板，请直接输出一段**可追加到现有翻译提示词末尾**的规则正文"
            "（同样只放正文，不要解释）。若其中有需要占位符的地方，请沿用 `{{...}}` 写法并说明用途。",
        ]
    if has_base:
        lines += ["", "【当前的翻译提示词 V1】", base_prompt.strip()]
    if prefs:
        lines += ["", f"【已确认的词偏好（{len(prefs)} 条）】"]
        for row in prefs:
            avoid = " / ".join(str(item) for item in (row.get("avoid") or []) if str(item))
            lines.append(
                f"- {row.get('jp')} → {row.get('prefer')}" + (f"（不用：{avoid}）" if avoid else "")
            )
    lines += ["", f"【对比样本（{len(rows)} 条）】"]
    for index, row in enumerate(rows, start=1):
        lines.append(f"{index}. 原文：{row.get('jp', '')}")
        if row.get("bad_zh"):
            lines.append(f"   AI 初译：{row.get('bad_zh')}")
        lines.append(f"   我的精修：{row.get('good_zh', '')}")
        if row.get("reason"):
            lines.append(f"   备注：{row.get('reason')}")
    return "\n".join(lines)
