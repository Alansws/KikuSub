"""本地短批推理的纯提示词、解析器、防毁稿守卫与批次规划（Package 1）。

从 ``core/ai_local_batch.py`` 拆出，零 IO、零网络请求，仅做纯函数变换。
所有公开与私有符号均由 ``core/ai_local_batch.py`` 原样再导出，保持外部 100% 兼容。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from . import ai_client as client
from . import ai_local_model as local_model
from . import ai_translate
from . import dual_review
from . import glossary as glossary_store
from . import translation_style as style_store
from .subtitles import SubtitleCue

BATCH_KINDS = ("arbitrate", "polish", "translate", "anomaly_scan", "structure")
SAFE_LOCAL_STRUCTURE_OPS = ("merge", "delete", "replace_text")
DEFAULT_STRUCTURE_BATCH_SIZE = 18
STRUCTURE_CONTEXT_CUES = 2
MAX_LOCAL_MERGE_SPAN = 4
MAX_LOCAL_MERGE_DUR_S = 6.5
DEFAULT_BATCH_SIZE = 12
MIN_BATCH_SIZE = 1
MAX_BATCH_SIZE = 40
ROLLING_CONTEXT_CUES = 3
MAX_GLOSSARY_ITEMS = 40

# token 估算 → 本地上下文档位阈值（留足输出 JSON 空间）
TIER_THRESHOLDS: tuple[tuple[int, int], ...] = (
    (1200, 2048),
    (3000, 4096),
    (6000, 8192),
)

ANOMALY_KINDS = ("repetition", "garbled", "fragment", "context_break", "wrong_lang")
ANOMALY_SEVERITIES = ("high", "medium", "low")

_LOCAL_POLISH_SYSTEM_JA = """你是日语影视字幕校对员。请仔细逐条核对输入 items 中的 ASR 识别文本，修正以下明显错误：
1. 同音/近音错词、不通顺的汉字误拆、假名粘连或口语音变误拼（如把实词听成无意义汉字、把「精子/我慢汁/四階」听成「せーし/ガモン汁/4回」等）；
2. 助词、动词活用、专有名词与标点明显错误；
3. 结合 context_before 判断语境连贯性，不要把明显不通顺的乱词草率放过；
4. 若主稿出现无义重复假名且双源参考 b 或前文动词明确指向近音拟声词（如 b 为「しゅこしゅこ」、主稿误为「しかしか」），可按语境修正；但不得合并相邻条的文字进同一条，也不得把紧邻条目的词重复抄进当前条。
严禁改写口语风格、增删或合并拆分条目、翻译或加解释；本来就准确通顺的条目不要输出。
context_before 仅供理解语境，不要输出 context_before。
只输出**确实需要修改**的条目；若本批全部准确则返回 {"edits":[]}。
输出要求：单行紧凑 JSON，不要换行缩进；n 为简短改因（≤6字）。
格式：{"edits":[{"i":1,"t":"改后文本","n":"同音"}]}"""

_LOCAL_POLISH_SYSTEM_ZH = """你是中文字幕校对员。只修正输入 items 中明显的 ASR 识别错误（同音/近音错词、英文专名拼写、标点）。
严禁改写口语风格、增删或合并拆分条目、翻译或加解释。
context_before 仅供理解语境，不要输出 context_before。
只输出**确实需要修改**的条目（无需修改的绝不要输出）；若本批全部准确则返回 {"edits":[]}。
输出要求：单行紧凑 JSON，不要换行缩进；n 为简短改因（≤6字）。
格式：{"edits":[{"i":1,"t":"改后文本","n":"同音"}]}"""

_LOCAL_TRANSLATE_SYSTEM = """你是日语影视字幕翻译员。把 items 中的每一条原文逐条翻译成__LANG__。
要求：
- 严格 1:1 对应，条数与序号 i 必须和输入完全一致，绝不合并或拆条；
- 译文自然口语化，结合 context_before 准确还原日语日常与亲密语境词汇（避免机械直译），人名与术语遵守固定词表；
- 相邻以省略号衔接的短句须结合上下文按完整句意连贯翻译（不要孤立直译单条）；
- 中文字幕简洁自然，不要把原文句尾的「…」机械复制成中文句尾「……」。
- context_before 仅供衔接上下文，不要输出 context_before；
- 不加解释、不加括号注释、不要输出 note。
输出要求：单行紧凑 JSON，不要换行缩进。
格式：{"items":[[1,"译文"],[2,"译文"]]}"""

_LOCAL_ANOMALY_SYSTEM = """你是字幕质量巡检器。你会看到一段连续的 ASR 字幕 items（以及前 3 句 context_before）。
请找出存在明显转写异常的条号，异常类型只允许以下 5 种：
- repetition：无意义复读、卡壳循环或幻觉重复
- garbled：乱码、严重错字或不通顺的同音误识
- fragment：疑似被截断/吃字的残句
- context_break：与前后文语义明显断裂或串戏
- wrong_lang：识别成错误语种

硬性安全约束：
- **严禁**在输出中重复、引用或改写任何台词正文；
- 只输出异常条号 i、异常类别 kind 与严重程度 severity（high|medium|low）；
- 没有异常时返回 {"anomalies":[]}。
单行紧凑 JSON，不要换行缩进：{"anomalies":[{"i":12,"kind":"garbled","severity":"high"}]}"""

_STRICT_BATCH_HINT = (
    "\n\n上一次输出不符合格式要求。请只返回严格合法的单行紧凑 JSON 对象，"
    "确保 items 覆盖本批全部条号 i，不要解释，不要 markdown 代码块。"
)

_STRICT_POLISH_HINT = (
    "\n\n上一次输出不符合格式要求。请只返回严格合法的单行紧凑 JSON："
    '{"edits":[{"i":1,"t":"改后文本","n":"原因"}]} 或 {"edits":[]}，不要解释，不要 markdown 代码块。'
)

_STRICT_ANOMALY_HINT = (
    "\n\n上一次输出不符合格式要求。只返回 "
    '{"anomalies":[{"i":1,"kind":"garbled","severity":"medium"}]} '
    '或 {"anomalies":[]}，严禁包含台词正文或 markdown 代码块。'
)

_LOCAL_STRUCTURE_SYSTEM_JA = """你是日语影视字幕的结构整理员。你会收到一小段连续字幕 items（附带只读的 context_before / context_after 与规则检出的可疑条号 suspects）。
你的任务是只修复明显的结构碎裂或冗余问题：
1. merge：合并被硬切碎的零间隙相邻条（如悬空助词「…の|音…」、悬空副词「もっと|パンパンに…」、极短残片）；合并后语义连贯且不超过约 24 字；
2. delete：删除紧邻的完全重复条、尾缀漂移重复条或无意义的超短碎片（<0.25s）；
3. replace_text：把上一条句末标点后错挂的 1–2 个孤字移到下一条开头（需分别对这两条输出 replace_text 调整边界字）。

硬性限制：
- 只允许输出 merge / delete / replace_text 三类操作，严禁输出 insert / retime / split；
- 只能修改 items 中的条号，严禁修改 context_before 或 context_after；
- 所有条号 i / from / to 必须是输入中的原始全局条号，不要重算下标，且同一条不得被多个操作同时命中；
- 没有明显结构问题时返回 {"ops":[]}，切勿为了普通润色改写正常字幕。
输出要求：单行紧凑 JSON，不要换行缩进，不要 markdown 代码块。
格式：{"ops":[{"op":"merge","from":12,"to":13,"text":"合并后文本","reason":"零间隙碎切"},{"op":"delete","i":15,"reason":"紧邻重复"},{"op":"replace_text","i":18,"after":"修正后文本","reason":"孤尾回迁"}]}"""

_STRICT_STRUCTURE_HINT = (
    "\n\n上一次输出不符合格式要求。只返回严格合法的单行紧凑 JSON："
    '{"ops":[...]} 或 {"ops":[]}，只允许 merge / delete / replace_text 三类操作，'
    "不要解释，不要 markdown 代码块。"
)

_LOCAL_POLISH_DUAL_ADDON = """
补充说明（双引擎对照模式）：
- 部分条目附带 "b" 字段，它是第二引擎（如 Whisper）在同一时间段的对照转写结果；
- 当主稿 "text" 与 "b" 存在分歧时，请结合 context_before 与相邻句语境交叉印证，优先采用读音和语义更自然、符合上下文的版本；
- 若主稿已准确则保留主稿，绝不盲目照抄 "b" 中明显的幻觉、乱码或风格改写。"""

ARBITRATE_SAME_SOUND_SIM = 0.75
ARBITRATE_HALLUCINATION_MAX_SIM = 0.35
_GUARD_EXTRA_PUNCT_RE = re.compile(r"[\s\-~〜～'\"`.,]+")


def _guard_key(text: str) -> str:
    """防毁稿守卫用的归一化键：去标点空白 + 片假名折平假名。"""
    return _GUARD_EXTRA_PUNCT_RE.sub(
        "",
        dual_review.fold_kana(dual_review.compare_key(text, ignore_punct=True)),
    )


def is_arbitrate_hallucination(text_a: str, text_b: str, after: str) -> bool:
    """判定仲裁输出是否属于「A/B 读音一致但模型越权脑补改写成无关词句」（根治 #368）。"""
    if not str(text_a or "").strip() or not str(text_b or "").strip():
        return False
    key_a, key_b = _guard_key(text_a), _guard_key(text_b)
    if not key_a or not key_b:
        return False
    sim_ab = dual_review.text_similarity(text_a, text_b, ignore_punct=True, fold_kana_script=True)
    if sim_ab < ARBITRATE_SAME_SOUND_SIM:
        return False
    sim_a = dual_review.text_similarity(after, text_a, ignore_punct=True, fold_kana_script=True)
    sim_b = dual_review.text_similarity(after, text_b, ignore_punct=True, fold_kana_script=True)
    return sim_a < ARBITRATE_HALLUCINATION_MAX_SIM and sim_b < ARBITRATE_HALLUCINATION_MAX_SIM


def is_neighbor_dup_or_swallow(
    before: str, after: str, prev_text: str = "", next_text: str = ""
) -> bool:
    """判定润色/仲裁修改是否造成与邻句完全重复或吞并邻句文本。"""
    bk, ak = _guard_key(before), _guard_key(after)
    if not ak or ak == bk:
        return False
    pk = _guard_key(prev_text) if prev_text else ""
    nk = _guard_key(next_text) if next_text else ""
    if (pk and ak == pk and bk != pk) or (nk and ak == nk and bk != nk):
        return True
    if nk:
        if len(nk) >= 3 and nk in ak and nk not in bk and (
            len(ak) >= len(bk) + 2 or (ak.endswith(nk) and len(ak) > len(bk))
        ):
            return True
        if len(nk) == 2 and ak.endswith(nk) and nk not in bk and len(ak) >= len(bk) + len(nk):
            return True
    if pk and len(pk) >= 3 and ak.startswith(pk) and pk not in bk and len(ak) >= len(bk) + 2:
        return True
    return False


@dataclass(frozen=True)
class BatchSlice:
    """单批在片段文本中的 0 基半开区间 [start, end) 与 1 基起止序号。"""

    batch_index: int
    start: int
    end: int
    first_i: int
    last_i: int


def normalize_kind(kind: str | None) -> str:
    value = str(kind or "polish").strip().lower()
    if value not in BATCH_KINDS:
        raise ValueError(f"不支持的本地批处理类型：{kind}（可选：{', '.join(BATCH_KINDS)}）")
    return value


def clamp_batch_size(batch_size: int | None, *, default: int = DEFAULT_BATCH_SIZE) -> int:
    try:
        value = int(default if batch_size is None else batch_size)
    except (TypeError, ValueError):
        value = default
    return max(MIN_BATCH_SIZE, min(MAX_BATCH_SIZE, value))


def estimate_tokens(text: str) -> int:
    """保守估算中日英混合文本的 token 数（零第三方分词器依赖）。"""
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    ascii_chars = len(text) - non_ascii
    return max(1, int(math.ceil(non_ascii * 1.15 + ascii_chars * 0.35)))


def select_context_tier(
    estimated_prompt_tokens: int, *, requested_context: int | None = None
) -> int:
    """按 prompt token 预算自动选档：<=1200 → 2048，<=3000 → 4096，其余 → 8192。"""
    if requested_context is not None:
        ctx = int(requested_context)
        if ctx not in local_model.CONTEXT_CHOICES:
            raise ValueError(
                f"本地上下文档位只能是 {', '.join(map(str, local_model.CONTEXT_CHOICES))}"
            )
        return ctx
    tokens = max(0, int(estimated_prompt_tokens))
    for limit, tier in TIER_THRESHOLDS:
        if tokens <= limit:
            return tier
    return local_model.CONTEXT_CHOICES[-1]


def plan_batches(
    total: int, batch_size: int = DEFAULT_BATCH_SIZE, *, base_index: int = 1
) -> list[BatchSlice]:
    """将 ``total`` 条待处理字幕切成连续短批（默认每批 10~12 句）。"""
    size = clamp_batch_size(batch_size)
    out: list[BatchSlice] = []
    for pos in range(0, max(0, int(total)), size):
        end = min(total, pos + size)
        out.append(
            BatchSlice(
                batch_index=pos // size + 1,
                start=pos,
                end=end,
                first_i=base_index + pos,
                last_i=base_index + end - 1,
            )
        )
    return out


def plan_index_batches(
    indices: list[int], batch_size: int = DEFAULT_BATCH_SIZE
) -> list[list[int]]:
    """将任意 1 基条号集合排序去重后切成短批列表（供增量润色/补译）。"""
    size = clamp_batch_size(batch_size)
    ordered = sorted({int(i) for i in indices if int(i) >= 1})
    return [ordered[pos : pos + size] for pos in range(0, len(ordered), size)]


def build_batch_system(
    kind: str,
    *,
    lang: str = "ja",
    dst_lang: str = "zh-Hans",
    glossary: list[dict] | None = None,
    dual: bool = False,
    style_profile: str = "",
) -> str:
    """构造同批任务全程字节级不变的固定 system prompt（含固定词表 + 风格前缀）。"""
    k = normalize_kind(kind)
    if k == "polish":
        base = (
            _LOCAL_POLISH_SYSTEM_ZH
            if str(lang or "").strip().lower().startswith("zh")
            else _LOCAL_POLISH_SYSTEM_JA
        )
        if dual:
            base = base + _LOCAL_POLISH_DUAL_ADDON
    elif k == "translate":
        base = _LOCAL_TRANSLATE_SYSTEM.replace("__LANG__", ai_translate.lang_name(dst_lang))
    elif k == "anomaly_scan":
        base = _LOCAL_ANOMALY_SYSTEM
    elif k == "structure":
        base = _LOCAL_STRUCTURE_SYSTEM_JA
    else:
        return ""
    if k == "translate" and style_profile:
        base = base + "\n\n" + style_store.build_fixed_style_prefix(style_profile)
    return base + glossary_store.format_fixed_block(glossary, kind=k)


def _parse_item_entry(item: Any) -> tuple[int, str, str] | None:
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        idx, text = item[0], item[1]
        note = item[2] if len(item) >= 3 else ""
        if isinstance(idx, int) and not isinstance(idx, bool) and isinstance(text, str):
            return idx, text, str(note or "").strip()[:24]
        return None
    if isinstance(item, dict):
        idx = item.get("i")
        text = item.get("text") if "text" in item else item.get("t")
        note = item.get("note") if "note" in item else item.get("n")
        if isinstance(idx, int) and not isinstance(idx, bool) and isinstance(text, str):
            return idx, text, str(note or "").strip()[:24]
    return None


def _collect_batch_items(
    data: dict, expected: list[int] | BatchSlice, *, batch_index: int | None = None
) -> dict[int, dict[str, str]]:
    if isinstance(expected, BatchSlice):
        expected_list = list(range(expected.first_i, expected.last_i + 1))
        b_idx = expected.batch_index
    else:
        expected_list = list(expected)
        b_idx = batch_index or 1
    items = data.get("items")
    if not isinstance(items, list):
        raise client.AiError(f"第 {b_idx} 批：模型没有返回 items 数组")
    got: dict[int, dict[str, str]] = {}
    for item in items:
        parsed = _parse_item_entry(item)
        if parsed is not None:
            idx, text, note = parsed
            got[idx] = {"text": text, "note": note}
    missing = [idx for idx in expected_list if idx not in got]
    if missing:
        raise client.AiError(f"第 {b_idx} 批缺少 {len(missing)} 条（如 #{missing[0]}）")
    return {idx: got[idx] for idx in expected_list}


def _collect_polish_items(
    data: dict, expected_list: list[int], orig_map: dict[int, str], *, batch_index: int = 1
) -> dict[int, dict[str, str]]:
    if "edits" in data:
        edits = data.get("edits")
        if not isinstance(edits, list):
            raise client.AiError(f"第 {batch_index} 批：模型返回的 edits 不是数组")
        expected_set = set(expected_list)
        out = {idx: {"text": orig_map[idx], "note": ""} for idx in expected_list}
        for item in edits:
            parsed = _parse_item_entry(item)
            if parsed is None:
                continue
            idx, text, note = parsed
            if idx in expected_set and text.strip():
                out[idx] = {"text": text, "note": note}
        return out
    return _collect_batch_items(data, expected_list, batch_index=batch_index)


def _parse_anomalies(data: dict, batch: BatchSlice) -> list[dict[str, Any]]:
    raw = data.get("anomalies")
    if not isinstance(raw, list):
        raise client.AiError(f"第 {batch.batch_index} 批：模型没有返回 anomalies 数组")
    valid_range = range(batch.first_i, batch.last_i + 1)
    seen_i: set[int] = set()
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        idx = item.get("i")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx not in valid_range or idx in seen_i:
            continue
        kind = str(item.get("kind") or "garbled").strip().lower()
        if kind not in ANOMALY_KINDS:
            kind = "garbled"
        severity = str(item.get("severity") or "medium").strip().lower()
        if severity not in ANOMALY_SEVERITIES:
            severity = "medium"
        seen_i.add(idx)
        out.append({"i": idx, "kind": kind, "severity": severity})
    return out


def _estimate_max_prompt_tokens(system: str, batches: list[BatchSlice], user_builder) -> int:
    sys_toks = estimate_tokens(system)
    peak = sys_toks
    for batch in batches:
        peak = max(peak, sys_toks + estimate_tokens(user_builder(batch)))
    return peak


def _build_polish_user_for_indices(
    orig_map: dict[int, str],
    indices: list[int],
    rolling_before: list[str],
    *,
    b_refs: dict[int, str] | None = None,
) -> str:
    items_payload: list[dict[str, Any]] = []
    for gi in indices:
        row: dict[str, Any] = {"i": gi, "text": orig_map[gi]}
        if b_refs and gi in b_refs:
            row["b"] = b_refs[gi]
        items_payload.append(row)
    return json.dumps(
        {"context_before": rolling_before[-ROLLING_CONTEXT_CUES:], "items": items_payload},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _build_translate_user_for_indices(
    orig_map: dict[int, str], indices: list[int], rolling_pairs: list[dict[str, str]]
) -> str:
    return json.dumps(
        {
            "context_before": rolling_pairs[-ROLLING_CONTEXT_CUES:],
            "items": [{"i": gi, "text": orig_map[gi]} for gi in indices],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _build_polish_user(
    texts: list[str],
    batch: BatchSlice,
    rolling_before: list[str],
    *,
    b_refs: dict[int, str] | None = None,
) -> str:
    orig_map = {
        batch.first_i + (offset - batch.start): texts[offset]
        for offset in range(batch.start, batch.end)
    }
    return _build_polish_user_for_indices(
        orig_map, list(range(batch.first_i, batch.last_i + 1)), rolling_before, b_refs=b_refs
    )


def _build_translate_user(
    texts: list[str], batch: BatchSlice, rolling_pairs: list[dict[str, str]]
) -> str:
    orig_map = {
        batch.first_i + (offset - batch.start): texts[offset]
        for offset in range(batch.start, batch.end)
    }
    return _build_translate_user_for_indices(
        orig_map, list(range(batch.first_i, batch.last_i + 1)), rolling_pairs
    )


def _build_anomaly_user(
    texts: list[str], batch: BatchSlice, rolling_before: list[str]
) -> str:
    items_payload = [
        {"i": batch.first_i + (offset - batch.start), "text": texts[offset]}
        for offset in range(batch.start, batch.end)
    ]
    return json.dumps(
        {"context_before": rolling_before[-ROLLING_CONTEXT_CUES:], "items": items_payload},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _build_structure_user(
    cues_by_i: dict[int, SubtitleCue],
    w_from: int,
    w_to: int,
    context_before: list[str],
    context_after: list[str],
    suspects: list[int],
) -> str:
    items_payload: list[dict[str, Any]] = []
    prev_end: float | None = None
    for gi in range(w_from, w_to + 1):
        cue = cues_by_i[gi]
        gap_prev = round(max(0.0, float(cue.start) - prev_end), 3) if prev_end is not None else None
        items_payload.append(
            {
                "i": gi,
                "s": round(float(cue.start), 3),
                "e": round(float(cue.end), 3),
                "dur": round(max(0.0, float(cue.end) - float(cue.start)), 3),
                "gap_prev": gap_prev,
                "text": cue.text,
            }
        )
        prev_end = float(cue.end)
    return json.dumps(
        {
            "context_before": context_before[-STRUCTURE_CONTEXT_CUES:],
            "items": items_payload,
            "context_after": context_after[:STRUCTURE_CONTEXT_CUES],
            "suspects": [i for i in suspects if w_from <= i <= w_to],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _parse_local_structure_ops(
    data: dict[str, Any],
    cues_by_i: dict[int, SubtitleCue],
    w_from: int,
    w_to: int,
    *,
    batch_index: int = 1,
) -> tuple[list[dict[str, Any]], int]:
    raw_ops = data.get("ops")
    if not isinstance(raw_ops, list):
        raise client.AiError(f"第 {batch_index} 批：模型没有返回 ops 数组")
    accepted: list[dict[str, Any]] = []
    dropped = 0
    for item in raw_ops:
        if not isinstance(item, dict):
            dropped += 1
            continue
        op = str(item.get("op") or "").strip().lower()
        if op not in SAFE_LOCAL_STRUCTURE_OPS:
            dropped += 1
            continue
        reason = str(item.get("reason") or "").strip()[:40]
        if op == "merge":
            f_idx, t_idx = item.get("from"), item.get("to")
            if (
                isinstance(f_idx, bool)
                or isinstance(t_idx, bool)
                or not isinstance(f_idx, int)
                or not isinstance(t_idx, int)
                or not (w_from <= f_idx < t_idx <= w_to)
                or (t_idx - f_idx + 1) > MAX_LOCAL_MERGE_SPAN
                or (float(cues_by_i[t_idx].end) - float(cues_by_i[f_idx].start)) > MAX_LOCAL_MERGE_DUR_S
            ):
                dropped += 1
                continue
            entry: dict[str, Any] = {"op": "merge", "from": f_idx, "to": t_idx, "reason": reason}
            raw_text = item.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                entry["text"] = raw_text.strip()
            accepted.append(entry)
        elif op == "delete":
            idx = item.get("i")
            if isinstance(idx, bool) or not isinstance(idx, int) or not (w_from <= idx <= w_to):
                dropped += 1
                continue
            accepted.append({"op": "delete", "i": idx, "reason": reason})
        elif op == "replace_text":
            idx, after = item.get("i"), item.get("after")
            if (
                isinstance(idx, bool)
                or not isinstance(idx, int)
                or not (w_from <= idx <= w_to)
                or not isinstance(after, str)
                or not after.strip()
            ):
                dropped += 1
                continue
            cleaned_after = after.strip()
            if cleaned_after != cues_by_i[idx].text.strip():
                accepted.append(
                    {"op": "replace_text", "i": idx, "after": cleaned_after, "reason": reason}
                )
    return accepted, dropped


def _shift_structure_op(op: dict[str, Any], delta: int) -> dict[str, Any]:
    out = dict(op)
    kind = out.get("op")
    if kind == "merge":
        out["from"] = int(out["from"]) + delta
        out["to"] = int(out["to"]) + delta
    elif kind in ("delete", "replace_text", "retime"):
        out["i"] = int(out["i"]) + delta
    elif kind == "insert":
        out["after"] = int(out["after"]) + delta
    return out
