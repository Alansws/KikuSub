"""本地无审查模型（LM Studio）短批处理引擎：自动分档 + 单次重载 + KV Cache 前缀复用。

纯内核模块，零 FastAPI / UI 依赖：
- 剥离外部 Agent 的全部对话历史与工具 Schema，每批只发送：
  ``固定 system（含精简固定词表） + 前 3 句滚动上文 + 当前短批（默认 10~12 句）``；
- 按字符估算 prompt token 自动选档：
  ``<=1200 tok → 2048``、``<=3000 tok → 4096``、``<=6000 tok → 8192``；
- 整次批量运行前只做一次 ``ensure_local_context()`` 校准（已加载且满足档位则零重载，
  绝不在批与批之间反复卸载/重载）；
- 支持四种任务：``arbitrate``（单/多句仲裁）、``polish``（短批润色并组装标准提案）、
  ``translate``（短批翻译并组装标准提案）、``anomaly_scan``（敏感模式分批异常巡检，
  只产出条号与异常类别，零正文输出）。
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from . import ai_arbitrate
from . import ai_client as client
from . import ai_local_model as local_model
from . import obs
from . import ai_proposal as proposals
from . import ai_structure
from . import ai_translate
from . import glossary as glossary_store
from . import translation_style as style_store
from . import dual_review
from . import structure_heuristics
from .subtitles import SubtitleCue

log = logging.getLogger(__name__)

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
    "或 {\"anomalies\":[]}，严禁包含台词正文或 markdown 代码块。"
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
    sim_ab = dual_review.text_similarity(
        text_a, text_b, ignore_punct=True, fold_kana_script=True
    )
    if sim_ab < ARBITRATE_SAME_SOUND_SIM:
        return False
    sim_a = dual_review.text_similarity(
        after, text_a, ignore_punct=True, fold_kana_script=True
    )
    sim_b = dual_review.text_similarity(
        after, text_b, ignore_punct=True, fold_kana_script=True
    )
    return (
        sim_a < ARBITRATE_HALLUCINATION_MAX_SIM
        and sim_b < ARBITRATE_HALLUCINATION_MAX_SIM
    )


def is_neighbor_dup_or_swallow(
    before: str,
    after: str,
    prev_text: str = "",
    next_text: str = "",
) -> bool:
    """判定润色/仲裁修改是否造成与邻句完全重复或吞并邻句文本（根治 #441–442 / #444–445 / #333）。"""
    bk = _guard_key(before)
    ak = _guard_key(after)
    if not ak or ak == bk:
        return False
    pk = _guard_key(prev_text) if prev_text else ""
    nk = _guard_key(next_text) if next_text else ""

    if pk and ak == pk and bk != pk:
        return True
    if nk and ak == nk and bk != nk:
        return True

    if nk:
        if (
            len(nk) >= 3
            and nk in ak
            and nk not in bk
            and (len(ak) >= len(bk) + 2 or (ak.endswith(nk) and len(ak) > len(bk)))
        ):
            return True
        if (
            len(nk) == 2
            and ak.endswith(nk)
            and nk not in bk
            and len(ak) >= len(bk) + len(nk)
        ):
            return True

    if pk:
        if (
            len(pk) >= 3
            and ak.startswith(pk)
            and pk not in bk
            and len(ak) >= len(bk) + 2
        ):
            return True

    return False


@dataclass(frozen=True)
class BatchSlice:
    """单批在片段文本中的 0 基半开区间 [start, end) 与 1 基起止序号。"""

    batch_index: int  # 1 起
    start: int  # 0 起、含
    end: int  # 0 起、不含
    first_i: int  # 全片 1 基序号起
    last_i: int  # 全片 1 基序号止


def normalize_kind(kind: str | None) -> str:
    value = str(kind or "polish").strip().lower()
    if value not in BATCH_KINDS:
        raise ValueError(
            f"不支持的本地批处理类型：{kind}（可选：{', '.join(BATCH_KINDS)}）"
        )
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
    estimated_prompt_tokens: int,
    *,
    requested_context: int | None = None,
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
    total: int,
    batch_size: int = DEFAULT_BATCH_SIZE,
    *,
    base_index: int = 1,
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


_LOCAL_POLISH_DUAL_ADDON = """
补充说明（双引擎对照模式）：
- 部分条目附带 "b" 字段，它是第二引擎（如 Whisper）在同一时间段的对照转写结果；
- 当主稿 "text" 与 "b" 存在分歧时，请结合 context_before 与相邻句语境交叉印证，优先采用读音和语义更自然、符合上下文的版本；
- 若主稿已准确则保留主稿，绝不盲目照抄 "b" 中明显的幻觉、乱码或风格改写。"""


def build_batch_system(
    kind: str,
    *,
    lang: str = "ja",
    dst_lang: str = "zh-Hans",
    glossary: list[dict] | None = None,
    dual: bool = False,
    style_profile: str = "",
) -> str:
    """构造同批任务全程字节级不变的固定 system prompt（含固定词表 + 风格前缀）。

    ``style_profile`` 非空时，把**全片不变**的风格约束（词偏好 + 黄金置顶示例）
    追加到 system 尾部。它们字节级不变，所以 LM Studio 的 KV Prefix Cache 能整段命中；
    每批动态召回的示例走 user 消息（:func:`core.translation_style.local_selection`）。
    """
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


def ensure_local_context(
    base_url: str,
    model: str,
    target_context: int,
    *,
    explicit: bool = False,
) -> dict[str, Any]:
    """在批次开始前执行**至多一次** LM Studio 档位校准；已满足时零重载。

    - 若目标地址不是 LM Studio（例如单元测试 mock 或 Ollama），优雅跳过不阻断推理；
    - 若已加载且当前 context 已满足需求（自动选档时 ``>= target_context``，显式指定时
      ``== target_context``），保持不卸载不重载。
    """
    if not local_model.is_loopback(base_url):
        return {
            "checked": False,
            "reloaded": False,
            "reason": "not_loopback",
            "context_length": target_context,
        }
    st = local_model.status(base_url, model)
    if not st.get("available"):
        return {
            "checked": True,
            "reloaded": False,
            "reason": st.get("reason") or "unavailable",
            "context_length": target_context,
        }
    loaded = bool(st.get("loaded"))
    current = st.get("context_length")
    if loaded and isinstance(current, int):
        if explicit and current == target_context:
            return {
                "checked": True,
                "reloaded": False,
                "context_length": current,
            }
        if not explicit and current >= target_context:
            return {
                "checked": True,
                "reloaded": False,
                "context_length": current,
            }
    res = local_model.load(base_url, model, target_context)
    return {
        "checked": True,
        "reloaded": bool(res.get("reloaded", True)),
        "context_length": int(res.get("context_length") or target_context),
        "load_time_seconds": res.get("load_time_seconds"),
    }


def plan_index_batches(
    indices: list[int],
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> list[list[int]]:
    """将任意 1 基条号集合排序去重后切成短批列表（供增量润色/补译）。"""
    size = clamp_batch_size(batch_size)
    ordered = sorted({int(i) for i in indices if int(i) >= 1})
    return [ordered[pos : pos + size] for pos in range(0, len(ordered), size)]


def _parse_item_entry(item: Any) -> tuple[int, str, str] | None:
    """兼容紧凑数组 ``[i, text]`` 与字典 ``{"i": i, "text"/"t": ..., "note"/"n": ...}``。"""
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        idx = item[0]
        text = item[1]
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
    data: dict,
    expected: list[int] | BatchSlice,
    *,
    batch_index: int | None = None,
) -> dict[int, dict[str, str]]:
    """从单批响应取出 ``i -> {text, note}`` 并校验覆盖本批全部全片序号。"""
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
        raise client.AiError(
            f"第 {b_idx} 批缺少 {len(missing)} 条（如 #{missing[0]}）"
        )
    return {idx: got[idx] for idx in expected_list}


def _collect_polish_items(
    data: dict,
    expected_list: list[int],
    orig_map: dict[int, str],
    *,
    batch_index: int = 1,
) -> dict[int, dict[str, str]]:
    """兼容稀疏 diff 格式 ``{"edits":[...]}`` 与全量旧格式 ``{"items":[...]}``。"""
    if "edits" in data:
        edits = data.get("edits")
        if not isinstance(edits, list):
            raise client.AiError(f"第 {batch_index} 批：模型返回的 edits 不是数组")
        expected_set = set(expected_list)
        out: dict[int, dict[str, str]] = {
            idx: {"text": orig_map[idx], "note": ""} for idx in expected_list
        }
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
    """严格白名单解析异常巡检输出：仅允许条号 + 异常类别 + 严重度，零文本回传。"""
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
        if not isinstance(idx, int) or isinstance(idx, bool) or idx not in valid_range:
            continue
        if idx in seen_i:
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


def _estimate_max_prompt_tokens(
    system: str,
    batches: list[BatchSlice],
    user_builder,
) -> int:
    sys_toks = estimate_tokens(system)
    peak = sys_toks
    for batch in batches:
        sample_user = user_builder(batch)
        peak = max(peak, sys_toks + estimate_tokens(sample_user))
    return peak


def _build_polish_user_for_indices(
    orig_map: dict[int, str],
    indices: list[int],
    rolling_before: list[str],
    *,
    b_refs: dict[int, str] | None = None,
) -> str:
    items_payload: list[dict[str, Any]] = []
    for global_i in indices:
        row: dict[str, Any] = {"i": global_i, "text": orig_map[global_i]}
        if b_refs and global_i in b_refs:
            row["b"] = b_refs[global_i]
        items_payload.append(row)
    payload: dict[str, Any] = {
        "context_before": rolling_before[-ROLLING_CONTEXT_CUES:],
        "items": items_payload,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _build_translate_user_for_indices(
    orig_map: dict[int, str],
    indices: list[int],
    rolling_pairs: list[dict[str, str]],
) -> str:
    items_payload = [
        {"i": global_i, "text": orig_map[global_i]}
        for global_i in indices
    ]
    payload: dict[str, Any] = {
        "context_before": rolling_pairs[-ROLLING_CONTEXT_CUES:],
        "items": items_payload,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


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
        orig_map,
        list(range(batch.first_i, batch.last_i + 1)),
        rolling_before,
        b_refs=b_refs,
    )


def _build_translate_user(
    texts: list[str],
    batch: BatchSlice,
    rolling_pairs: list[dict[str, str]],
) -> str:
    orig_map = {
        batch.first_i + (offset - batch.start): texts[offset]
        for offset in range(batch.start, batch.end)
    }
    return _build_translate_user_for_indices(
        orig_map,
        list(range(batch.first_i, batch.last_i + 1)),
        rolling_pairs,
    )


def _build_anomaly_user(
    texts: list[str],
    batch: BatchSlice,
    rolling_before: list[str],
) -> str:
    items_payload = [
        {"i": batch.first_i + (offset - batch.start), "text": texts[offset]}
        for offset in range(batch.start, batch.end)
    ]
    payload: dict[str, Any] = {
        "context_before": rolling_before[-ROLLING_CONTEXT_CUES:],
        "items": items_payload,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def run_local_polish(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    batch_size: int = DEFAULT_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    target_indices: list[int] | None = None,
    prior_context: list[str] | None = None,
    following_context: list[str] | None = None,
    glossary: list[dict] | None = None,
    b_refs: dict[int, str] | None = None,
    texts_b: list[str] | None = None,
    source_path: str = "",
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地短批润色：稀疏 diff 输出 + 支持增量 ``target_indices`` + 可中断保留已完成批次。"""
    if not texts:
        raise client.AiError("没有可润色的字幕")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    orig_map = {base_i + idx: texts[idx] for idx in range(len(texts))}
    valid_set = set(orig_map.keys())

    if target_indices is not None:
        cleaned_targets = sorted({int(i) for i in target_indices if int(i) in valid_set})
        if not cleaned_targets:
            raise client.AiError("指定的条号不在有效字幕范围内")
        index_batches = plan_index_batches(cleaned_targets, batch_size)
        incremental = True
    else:
        index_batches = [
            list(range(b.first_i, b.last_i + 1))
            for b in plan_batches(len(texts), batch_size, base_index=base_i)
        ]
        incremental = False

    use_dual = bool(b_refs)
    system = build_batch_system("polish", lang=lang, glossary=glossary, dual=use_dual)
    seed_before = [t for t in (prior_context or []) if t][-ROLLING_CONTEXT_CUES:]

    def _context_before_idx(first_idx: int, current_rolling: list[str], prev_last: int | None) -> list[str]:
        if prev_last is not None and first_idx == prev_last + 1:
            return current_rolling[-ROLLING_CONTEXT_CUES:]
        pos = first_idx - base_i
        if pos <= 0:
            return seed_before[-ROLLING_CONTEXT_CUES:]
        ctx: list[str] = []
        for gi in range(max(base_i, first_idx - ROLLING_CONTEXT_CUES), first_idx):
            txt = merged[gi]["text"] if gi in merged else orig_map.get(gi, "")
            if txt.strip():
                ctx.append(txt)
        return ctx[-ROLLING_CONTEXT_CUES:]

    merged: dict[int, dict[str, str]] = {}
    max_est = estimate_tokens(system)
    for idxs in index_batches:
        pos = idxs[0] - base_i
        est_before = (
            seed_before
            if pos <= 0
            else [t for t in texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos] if t]
        )
        sample_user = _build_polish_user_for_indices(orig_map, idxs, est_before, b_refs=b_refs)
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(sample_user))

    chosen_ctx = select_context_tier(max_est, requested_context=context)
    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen_ctx, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen_ctx}
    )

    no_think = client.should_no_think(cfg.model)
    prefill = '{"edits":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    rolling_before = list(seed_before)
    prev_last: int | None = None
    batch_stats: list[dict[str, Any]] = []
    extra_warnings: list[str] = []
    failed_indices: list[int] = []
    split_recoveries = 0
    cancelled = False

    pending_queue: list[list[int]] = [list(idxs) for idxs in index_batches]
    total_planned = len(pending_queue)
    total_target_items = sum(len(idxs) for idxs in pending_queue)
    done_items_so_far = 0
    changed_so_far = 0
    ctx_effective = load_info.get("context_length") or chosen_ctx
    b_num = 0

    while pending_queue:
        if cancel is not None and cancel.is_set():
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise client.AiCancelled()
        idxs = pending_queue.pop(0)
        b_num += 1
        first_i, last_i = idxs[0], idxs[-1]
        stage_text = f"本地短批润色第 {b_num}/{max(total_planned, b_num)} 批（#{first_i}–#{last_i}）"
        if on_progress is not None:
            on_progress(
                min(b_num - 1, total_planned),
                max(total_planned, b_num),
                stage_text,
            )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(batch_stats),
                    "total_batches": max(total_planned, b_num),
                    "current_range": f"#{first_i}–#{last_i}",
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "context_length": ctx_effective,
                    "stage": stage_text,
                }
            )
        ctx_before = _context_before_idx(first_i, rolling_before, prev_last)
        user_msg = _build_polish_user_for_indices(orig_map, idxs, ctx_before, b_refs=b_refs)
        t0 = time.perf_counter()
        last_exc: Exception | None = None
        got: dict[int, dict[str, str]] | None = None
        retries_used = 0
        batch_meta = {
            "batch_label": f"第 {b_num}/{max(total_planned, b_num)} 批（#{first_i}–#{last_i}）",
            "context_length": load_info.get("context_length") or chosen_ctx,
            "dual": use_dual,
            "incremental": incremental,
        }
        try:
            for attempt in range(2):
                try:
                    data = client.chat_json(
                        cfg,
                        system,
                        user_msg if attempt == 0 else (user_msg + _STRICT_POLISH_HINT),
                        cancel=cancel,
                        retries=1,
                        temperature=0.1,
                        assistant_prefill=prefill,
                        no_think=no_think,
                        seed=0,
                        on_exchange=on_exchange,
                        trace_meta=batch_meta,
                    )
                    got = _collect_polish_items(data, idxs, orig_map, batch_index=b_num)
                    retries_used = attempt
                    break
                except client.AiCancelled:
                    raise
                except client.AiError as exc:
                    if exc.status != 0 or exc.retryable:
                        raise
                    last_exc = exc
                    log.warning(
                        "本地短批润色第 %d/%d 批结构不合规（第 %d 次）：%s",
                        b_num,
                        max(total_planned, b_num),
                        attempt + 1,
                        exc,
                    )
        except client.AiCancelled:
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise
        if got is None:
            # 单批结构失败时自动二分拆小就地自愈，不丢弃已完成批次
            if len(idxs) > 1:
                mid = len(idxs) // 2
                left, right = idxs[:mid], idxs[mid:]
                log.warning(
                    "本地短批润色 #%d–#%d 连续格式不合规，自动拆分为 %d+%d 句重试",
                    first_i,
                    last_i,
                    len(left),
                    len(right),
                )
                pending_queue.insert(0, right)
                pending_queue.insert(0, left)
                total_planned += 1
                split_recoveries += 1
                b_num -= 1
                if on_metrics is not None:
                    on_metrics(
                        {
                            "phase": "split_recovery",
                            "done_batches": len(batch_stats),
                            "total_batches": max(total_planned, len(batch_stats) + len(pending_queue)),
                            "current_range": f"#{first_i}–#{last_i}",
                            "total_items": total_target_items,
                            "done_items": done_items_so_far,
                            "changed_so_far": changed_so_far,
                            "split_recoveries": split_recoveries,
                            "context_length": ctx_effective,
                        }
                    )
                continue
            # 单条仍失败：润色允许保留原句并记录告警，绝不炸毁前面已完成批次
            if batch_stats or allow_partial:
                log.warning("本地短批润色单条 #%d 仍失败，保留原文：%s", first_i, last_exc)
                got = {first_i: {"text": orig_map[first_i], "note": ""}}
                failed_indices.append(first_i)
                extra_warnings.append(f"#{first_i} 润色结构解析失败，已保留原文")
            else:
                raise last_exc or client.AiError(f"第 {b_num} 批润色失败")

        merged.update(got)
        batch_outputs = [got[i]["text"] for i in idxs if got[i]["text"].strip()]
        rolling_before = (ctx_before + batch_outputs)[-ROLLING_CONTEXT_CUES:]
        prev_last = last_i
        batch_changed = sum(1 for i in idxs if got[i]["text"] != orig_map[i])
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        done_items_so_far += len(idxs)
        changed_so_far += batch_changed
        # 分批是「AI 润色慢」最常见的原因（批太大 / 单批重试）。这条把每批的
        # 耗时与改动量落进 kikusub.log，不用打开 DevTools 也能看出卡在第几批。
        obs.emit(
            "ai.polish.batch",
            ok=True,
            duration_ms=elapsed_ms,
            batch=b_num,
            items=len(idxs),
            changed=batch_changed,
        )
        batch_stats.append(
            {
                "batch": b_num,
                "from": first_i,
                "to": last_i,
                "count": len(idxs),
                "changed": batch_changed,
                "retries": retries_used,
                "elapsed_ms": elapsed_ms,
            }
        )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(batch_stats),
                    "total_batches": max(total_planned, len(batch_stats)),
                    "current_range": f"#{first_i}–#{last_i}",
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    # 防吃句/邻句重复守卫：修改前不重复、修改后反而与邻句完全一致或吞并后一句时拒收
    seed_after = [t for t in (following_context or []) if t]
    rejected_neighbor_dup = 0
    rejected_neighbor_dup_indices: list[int] = []
    accepted_texts: dict[int, str] = {}
    for idx_offset in range(len(texts)):
        gi = base_i + idx_offset
        if gi not in merged:
            accepted_texts[gi] = orig_map[gi]
            continue
        before_t = orig_map[gi]
        cand_t = merged[gi]["text"]
        if cand_t == before_t:
            accepted_texts[gi] = before_t
            continue
        if (gi - 1) in orig_map:
            prev_orig = orig_map[gi - 1]
            prev_curr = accepted_texts.get(gi - 1, prev_orig)
        elif gi == base_i and seed_before:
            prev_orig = prev_curr = seed_before[-1]
        else:
            prev_orig = prev_curr = ""
        if (gi + 1) in orig_map:
            next_orig = orig_map[gi + 1]
            next_curr = merged[gi + 1]["text"] if (gi + 1) in merged else next_orig
        elif gi == base_i + len(texts) - 1 and seed_after:
            next_orig = next_curr = seed_after[0]
        else:
            next_orig = next_curr = ""
        if is_neighbor_dup_or_swallow(before_t, cand_t, prev_curr, next_orig) or (
            (prev_orig != prev_curr or next_curr != next_orig)
            and is_neighbor_dup_or_swallow(before_t, cand_t, prev_orig, next_curr)
        ):
            merged[gi] = {"text": before_t, "note": ""}
            accepted_texts[gi] = before_t
            rejected_neighbor_dup += 1
            rejected_neighbor_dup_indices.append(gi)
            extra_warnings.append(f"#{gi} 润色输出与邻句重复或吞并邻句，已拒收并保留原稿")
        else:
            accepted_texts[gi] = cand_t

    items = [
        {
            "i": base_i + idx,
            "before": texts[idx],
            "after": merged[base_i + idx]["text"] if (base_i + idx) in merged else texts[idx],
            "note": merged[base_i + idx]["note"] if (base_i + idx) in merged else "",
        }
        for idx in range(len(texts))
    ]
    proposal = proposals.build_proposal(
        kind="polish",
        src_lang=lang,
        texts=texts,
        items=items,
        model=cfg.model,
        entry="local-batch",
        chunks=len(batch_stats),
        source_path=source_path,
        texts_b=texts_b,
        cue_span=cue_span,
    )
    check = proposals.validate_proposal(proposal, texts, texts_b, span=cue_span)
    if not check.ok:
        raise client.AiError("本地短批润色未通过提案校验：" + "；".join(check.errors[:3]))

    changed_indices = [
        item["i"] for item in items if item["before"] != item["after"]
    ]
    processed_count = sum(b["count"] for b in batch_stats)
    stats = {
        "context_length": load_info.get("context_length") or chosen_ctx,
        "reloaded": bool(load_info.get("reloaded")),
        "estimated_max_tokens": max_est,
        "incremental": incremental,
        "cancelled": cancelled,
        "completed_batches": len(batch_stats),
        "batch_count": max(total_planned, len(batch_stats)),
        "batch_size": clamp_batch_size(batch_size),
        "split_recoveries": split_recoveries,
        "failed_indices": failed_indices,
        "total_items": processed_count if incremental else len(texts),
        "scope_items": len(texts),
        "changed": len(changed_indices),
        "changed_indices": changed_indices,
        "rejected_neighbor_dup": rejected_neighbor_dup,
        "rejected_neighbor_dup_indices": rejected_neighbor_dup_indices,
        "batch_stats": batch_stats,
    }
    return proposal, [*check.warnings, *extra_warnings], stats


def run_local_translate(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    dst_lang: str,
    src_lang: str = "ja",
    batch_size: int = DEFAULT_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    target_indices: list[int] | None = None,
    existing_translations: list[str] | None = None,
    prior_pairs: list[dict[str, str]] | None = None,
    glossary: list[dict] | None = None,
    source_path: str = "",
    style_profile: str = "",
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地短批翻译：紧凑单行输出 + 支持增量 ``target_indices`` + 可中断保留已完成批次。"""
    if not texts:
        raise client.AiError("没有可翻译的字幕")
    if not (dst_lang or "").strip():
        raise client.AiError("必须指定目标语种")

    base_i = int(cue_span[0]) if cue_span is not None else 1
    orig_map = {base_i + idx: texts[idx] for idx in range(len(texts))}
    valid_set = set(orig_map.keys())
    existing_map: dict[int, str] = {}
    if existing_translations and len(existing_translations) == len(texts):
        existing_map = {base_i + idx: str(existing_translations[idx] or "") for idx in range(len(texts))}

    if target_indices is not None:
        cleaned_targets = sorted({int(i) for i in target_indices if int(i) in valid_set})
        if not cleaned_targets:
            raise client.AiError("指定的条号不在有效字幕范围内")
        index_batches = plan_index_batches(cleaned_targets, batch_size)
        incremental = True
    else:
        index_batches = [
            list(range(b.first_i, b.last_i + 1))
            for b in plan_batches(len(texts), batch_size, base_index=base_i)
        ]
        incremental = False

    system = build_batch_system(
        "translate",
        lang=src_lang,
        dst_lang=dst_lang,
        glossary=glossary,
        style_profile=style_profile,
    )
    # 这一段 system 必须字节级不变（含风格固定前缀），否则 LM Studio 的
    # KV Prefix Cache 每批都会失效。下面的动态示例只进 user 消息。
    #: 这次真的发给模型的风格示例 id（校验通过后才推进 used_count）。
    style_used: set[str] = set()

    seed_pairs = [
        {"src": str(p.get("src") or ""), "dst": str(p.get("dst") or "")}
        for p in (prior_pairs or [])
        if isinstance(p, dict) and str(p.get("src") or "").strip()
    ][-ROLLING_CONTEXT_CUES:]

    merged: dict[int, dict[str, str]] = {}

    def _pairs_before_idx(first_idx: int, current_rolling: list[dict[str, str]], prev_last: int | None) -> list[dict[str, str]]:
        if prev_last is not None and first_idx == prev_last + 1:
            return current_rolling[-ROLLING_CONTEXT_CUES:]
        pos = first_idx - base_i
        if pos <= 0:
            return seed_pairs[-ROLLING_CONTEXT_CUES:]
        pairs: list[dict[str, str]] = []
        for gi in range(max(base_i, first_idx - ROLLING_CONTEXT_CUES), first_idx):
            src_t = orig_map.get(gi, "")
            if not src_t.strip():
                continue
            dst_t = merged[gi]["text"] if gi in merged else existing_map.get(gi, "")
            pairs.append({"src": src_t, "dst": dst_t})
        return pairs[-ROLLING_CONTEXT_CUES:]

    max_est = estimate_tokens(system)
    for idxs in index_batches:
        pos = idxs[0] - base_i
        est_pairs = (
            seed_pairs
            if pos <= 0
            else [
                {"src": t, "dst": existing_map.get(base_i + p, t) or t}
                for p, t in enumerate(texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos], start=max(0, pos - ROLLING_CONTEXT_CUES))
            ]
        )
        sample_user = _build_translate_user_for_indices(orig_map, idxs, est_pairs)
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(sample_user))

    chosen_ctx = select_context_tier(max_est, requested_context=context)
    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen_ctx, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen_ctx}
    )

    no_think = client.should_no_think(cfg.model)
    prefill = '{"items":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    rolling_pairs = list(seed_pairs)
    prev_last: int | None = None
    batch_stats: list[dict[str, Any]] = []
    extra_warnings: list[str] = []
    failed_indices: list[int] = []
    split_recoveries = 0
    cancelled = False

    pending_queue: list[list[int]] = [list(idxs) for idxs in index_batches]
    total_planned = len(pending_queue)
    total_target_items = sum(len(idxs) for idxs in pending_queue)
    done_items_so_far = 0
    changed_so_far = 0
    ctx_effective = load_info.get("context_length") or chosen_ctx
    b_num = 0

    while pending_queue:
        if cancel is not None and cancel.is_set():
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise client.AiCancelled()
        idxs = pending_queue.pop(0)
        b_num += 1
        first_i, last_i = idxs[0], idxs[-1]
        stage_text = f"本地短批翻译第 {b_num}/{max(total_planned, b_num)} 批（#{first_i}–#{last_i}）"
        if on_progress is not None:
            on_progress(
                min(b_num - 1, total_planned),
                max(total_planned, b_num),
                stage_text,
            )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(batch_stats),
                    "total_batches": max(total_planned, b_num),
                    "current_range": f"#{first_i}–#{last_i}",
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "context_length": ctx_effective,
                    "stage": stage_text,
                }
            )
        ctx_pairs = _pairs_before_idx(first_i, rolling_pairs, prev_last)
        user_msg = _build_translate_user_for_indices(orig_map, idxs, ctx_pairs)
        # 风格库动态召回：按**这一批的台词**挑示例，并随实际上下文档位裁剪预算。
        if style_profile:
            selection = style_store.local_selection(
                [orig_map.get(i, "") for i in idxs],
                profile=style_profile,
                context=ctx_effective,
            )
            dynamic = style_store.format_local_dynamic_block(selection)
            if dynamic:
                user_msg = f"{user_msg}\n\n{dynamic}"
                style_used.update(
                    str(row.get("id") or "") for row in selection.get("examples") or []
                )
        t0 = time.perf_counter()
        last_exc: Exception | None = None
        got: dict[int, dict[str, str]] | None = None
        retries_used = 0
        batch_meta = {
            "batch_label": f"第 {b_num}/{max(total_planned, b_num)} 批（#{first_i}–#{last_i}）",
            "context_length": load_info.get("context_length") or chosen_ctx,
            "dst_lang": dst_lang,
            "incremental": incremental,
        }
        try:
            for attempt in range(2):
                try:
                    data = client.chat_json(
                        cfg,
                        system,
                        user_msg if attempt == 0 else (user_msg + _STRICT_BATCH_HINT),
                        cancel=cancel,
                        retries=1,
                        temperature=0.15,
                        assistant_prefill=prefill,
                        no_think=no_think,
                        seed=0,
                        on_exchange=on_exchange,
                        trace_meta=batch_meta,
                    )
                    got = _collect_batch_items(data, idxs, batch_index=b_num)
                    retries_used = attempt
                    break
                except client.AiCancelled:
                    raise
                except client.AiError as exc:
                    if exc.status != 0 or exc.retryable:
                        raise
                    last_exc = exc
                    log.warning(
                        "本地短批翻译第 %d/%d 批结构不合规（第 %d 次）：%s",
                        b_num,
                        max(total_planned, b_num),
                        attempt + 1,
                        exc,
                    )
        except client.AiCancelled:
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise
        if got is None:
            # 单批结构失败/漏条时自动二分拆小就地自愈，避免整轮 502 丢弃已完成批次
            if len(idxs) > 1:
                mid = len(idxs) // 2
                left, right = idxs[:mid], idxs[mid:]
                log.warning(
                    "本地短批翻译 #%d–#%d 连续格式不合规，自动拆分为 %d+%d 句重试",
                    first_i,
                    last_i,
                    len(left),
                    len(right),
                )
                pending_queue.insert(0, right)
                pending_queue.insert(0, left)
                total_planned += 1
                split_recoveries += 1
                b_num -= 1
                if on_metrics is not None:
                    on_metrics(
                        {
                            "phase": "split_recovery",
                            "done_batches": len(batch_stats),
                            "total_batches": max(total_planned, len(batch_stats) + len(pending_queue)),
                            "current_range": f"#{first_i}–#{last_i}",
                            "total_items": total_target_items,
                            "done_items": done_items_so_far,
                            "changed_so_far": changed_so_far,
                            "split_recoveries": split_recoveries,
                            "context_length": ctx_effective,
                        }
                    )
                continue
            if allow_partial and batch_stats:
                log.warning("本地短批翻译单条 #%d 仍失败，留空待 --only-missing 补译：%s", first_i, last_exc)
                got = {first_i: {"text": existing_map.get(first_i, ""), "note": ""}}
                failed_indices.append(first_i)
                extra_warnings.append(f"#{first_i} 翻译结构解析失败，已保留空位（可 --only-missing 补译）")
            else:
                raise last_exc or client.AiError(f"第 {b_num} 批翻译失败")

        merged.update(got)
        new_pairs = [{"src": orig_map[i], "dst": got[i]["text"]} for i in idxs if got[i]["text"].strip()]
        rolling_pairs = (ctx_pairs + new_pairs)[-ROLLING_CONTEXT_CUES:]
        prev_last = last_i
        batch_translated = sum(1 for i in idxs if got[i]["text"].strip())
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        done_items_so_far += len(idxs)
        changed_so_far += batch_translated
        obs.emit(
            "ai.translate.batch",
            ok=True,
            duration_ms=elapsed_ms,
            batch=b_num,
            items=len(idxs),
            filled=batch_translated,
        )
        batch_stats.append(
            {
                "batch": b_num,
                "from": first_i,
                "to": last_i,
                "count": len(idxs),
                "retries": retries_used,
                "elapsed_ms": elapsed_ms,
            }
        )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(batch_stats),
                    "total_batches": max(total_planned, len(batch_stats)),
                    "current_range": f"#{first_i}–#{last_i}",
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    items = [
        {
            "i": base_i + idx,
            "before": texts[idx],
            "after": (
                merged[base_i + idx]["text"]
                if (base_i + idx) in merged
                else existing_map.get(base_i + idx, "")
            ),
            "note": merged[base_i + idx]["note"] if (base_i + idx) in merged else "",
        }
        for idx in range(len(texts))
    ]
    proposal = proposals.build_proposal(
        kind="translate",
        src_lang=src_lang,
        dst_lang=dst_lang,
        texts=texts,
        items=items,
        model=cfg.model,
        entry="local-batch",
        glossary=glossary_store.normalize_prompt_items(glossary),
        chunks=len(batch_stats),
        source_path=source_path,
        cue_span=cue_span,
    )
    check = proposals.validate_proposal(proposal, texts, span=cue_span)
    if not check.ok:
        raise client.AiError("本地短批翻译未通过提案校验：" + "；".join(check.errors[:3]))

    translated_indices = sorted(i for i, row in merged.items() if row["text"].strip())
    processed_count = sum(b["count"] for b in batch_stats)
    stats = {
        "context_length": load_info.get("context_length") or chosen_ctx,
        "reloaded": bool(load_info.get("reloaded")),
        "estimated_max_tokens": max_est,
        "incremental": incremental,
        "cancelled": cancelled,
        "completed_batches": len(batch_stats),
        "batch_count": max(total_planned, len(batch_stats)),
        "batch_size": clamp_batch_size(batch_size),
        "split_recoveries": split_recoveries,
        "failed_indices": failed_indices,
        "total_items": processed_count if incremental else len(texts),
        "scope_items": len(texts),
        "changed": len(translated_indices),
        "changed_indices": translated_indices,
        "batch_stats": batch_stats,
    }
    # 走到这里说明上面的提案校验已通过（不通过会抛 AiError）；这时才推进风格样本
    # 命中数，失败不留痕迹——与 `core.ai_translate` 的 W2-2 口径一致。
    if style_profile and style_used:
        try:
            style_store.bump_used(style_used)
            stats["style_hits"] = len(style_used)
        except OSError as exc:  # pragma: no cover - 写盘失败只降级为警告
            log.warning("推进风格样本命中次数失败：%s", exc)
    return proposal, [*check.warnings, *extra_warnings], stats


def run_local_anomaly_scan(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    batch_size: int = 15,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    prior_context: list[str] | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """本地短批语义异常巡检（敏感模式第 3 层防漏）：仅输出异常条号与分类，零正文。"""
    if not texts:
        raise client.AiError("没有可巡检的字幕")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    batches = plan_batches(len(texts), batch_size, base_index=base_i)
    system = build_batch_system("anomaly_scan")
    seed_before = [t for t in (prior_context or []) if t][-ROLLING_CONTEXT_CUES:]

    max_est = _estimate_max_prompt_tokens(
        system,
        batches,
        lambda b: _build_anomaly_user(
            texts,
            b,
            seed_before if b.start == 0 else texts[max(0, b.start - ROLLING_CONTEXT_CUES) : b.start],
        ),
    )
    chosen_ctx = select_context_tier(max_est, requested_context=context)
    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen_ctx, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen_ctx}
    )

    no_think = client.should_no_think(cfg.model)
    prefill = '{"anomalies":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    anomalies: list[dict[str, Any]] = []
    rolling_before = list(seed_before)
    batch_stats: list[dict[str, Any]] = []
    cancelled = False

    ctx_effective = load_info.get("context_length") or chosen_ctx
    done_items_so_far = 0
    for batch in batches:
        if cancel is not None and cancel.is_set():
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise client.AiCancelled()
        stage_text = f"本地异常巡检第 {batch.batch_index}/{len(batches)} 批（#{batch.first_i}–#{batch.last_i}）"
        if on_progress is not None:
            on_progress(
                batch.batch_index - 1,
                len(batches),
                stage_text,
            )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(batch_stats),
                    "total_batches": len(batches),
                    "current_range": f"#{batch.first_i}–#{batch.last_i}",
                    "total_items": len(texts),
                    "done_items": done_items_so_far,
                    "changed_so_far": len(anomalies),
                    "split_recoveries": 0,
                    "context_length": ctx_effective,
                    "stage": stage_text,
                }
            )
        user_msg = _build_anomaly_user(texts, batch, rolling_before)
        t0 = time.perf_counter()
        last_exc: Exception | None = None
        found: list[dict[str, Any]] | None = None
        retries_used = 0
        batch_meta = {
            "batch_label": f"第 {batch.batch_index}/{len(batches)} 批（#{batch.first_i}–#{batch.last_i}）",
            "context_length": load_info.get("context_length") or chosen_ctx,
        }
        try:
            for attempt in range(2):
                try:
                    data = client.chat_json(
                        cfg,
                        system,
                        user_msg if attempt == 0 else (user_msg + _STRICT_ANOMALY_HINT),
                        cancel=cancel,
                        retries=1,
                        temperature=0.0,
                        assistant_prefill=prefill,
                        no_think=no_think,
                        seed=0,
                        on_exchange=on_exchange,
                        trace_meta=batch_meta,
                    )
                    found = _parse_anomalies(data, batch)
                    retries_used = attempt
                    break
                except client.AiCancelled:
                    raise
                except client.AiError as exc:
                    if exc.status != 0 or exc.retryable:
                        raise
                    last_exc = exc
        except client.AiCancelled:
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise
        if found is None:
            raise last_exc or client.AiError(f"第 {batch.batch_index} 批异常巡检失败")
        anomalies.extend(found)
        batch_texts = [texts[offset] for offset in range(batch.start, batch.end) if texts[offset].strip()]
        rolling_before = (rolling_before + batch_texts)[-ROLLING_CONTEXT_CUES:]
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        done_items_so_far += batch.end - batch.start
        batch_stats.append(
            {
                "batch": batch.batch_index,
                "from": batch.first_i,
                "to": batch.last_i,
                "anomalies": len(found),
                "retries": retries_used,
                "elapsed_ms": elapsed_ms,
            }
        )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(batch_stats),
                    "total_batches": len(batches),
                    "current_range": f"#{batch.first_i}–#{batch.last_i}",
                    "total_items": len(texts),
                    "done_items": done_items_so_far,
                    "changed_so_far": len(anomalies),
                    "split_recoveries": 0,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    stats = {
        "context_length": load_info.get("context_length") or chosen_ctx,
        "reloaded": bool(load_info.get("reloaded")),
        "estimated_max_tokens": max_est,
        "cancelled": cancelled,
        "completed_batches": len(batch_stats),
        "batch_count": len(batches),
        "batch_size": clamp_batch_size(batch_size),
        "total_items": len(texts),
        "changed": len(anomalies),
        "batch_stats": batch_stats,
    }
    return anomalies, [], stats


def run_local_arbitrate(
    all_texts: list[str],
    target_indices: list[int],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    b_refs: dict[int, str] | None = None,
    hint: str = "",
    context: int | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """本地单句/批量归集仲裁：2048 档位优先，逐条复用 ``core/ai_arbitrate.py``。"""
    if not target_indices:
        raise client.AiError("没有需要仲裁的字幕条号")
    total = len(all_texts)
    no_think = client.should_no_think(cfg.model)
    prefill = '{"text": "' if client.is_local_url(cfg.base_url) else ""

    prepared: list[tuple[int, str, str, str, str]] = []
    max_est = 0
    for idx in target_indices:
        if not 1 <= idx <= total:
            raise client.AiError(f"条号 #{idx} 越界（共 {total} 条）")
        pos = idx - 1
        text_a = all_texts[pos]
        text_b = (b_refs or {}).get(idx, "")
        before = all_texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos]
        after = all_texts[pos + 1 : min(total, pos + 1 + ROLLING_CONTEXT_CUES)]
        system, user = ai_arbitrate.build_prompt(
            lang=lang,
            text_a=text_a,
            text_b=text_b,
            before=before,
            after=after,
            hint=hint if len(target_indices) == 1 else "",
            no_think=no_think,
        )
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(user))
        prepared.append((idx, text_a, text_b, system, user))

    chosen_ctx = select_context_tier(max_est, requested_context=context)
    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen_ctx, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen_ctx}
    )

    results: list[dict[str, Any]] = []
    batch_stats: list[dict[str, Any]] = []
    guard_warnings: list[str] = []
    working_texts = list(all_texts)
    rejected_hallucinations = 0
    rejected_neighbor_dup = 0
    cancelled = False
    ctx_effective = load_info.get("context_length") or chosen_ctx
    changed_so_far = 0
    for pos_in_batch, (idx, text_a, _text_b, system, user) in enumerate(prepared, start=1):
        if cancel is not None and cancel.is_set():
            if allow_partial and results:
                cancelled = True
                break
            raise client.AiCancelled()
        stage_text = f"本地仲裁第 {pos_in_batch}/{len(prepared)} 条（#{idx}）"
        if on_progress is not None:
            on_progress(
                pos_in_batch - 1,
                len(prepared),
                stage_text,
            )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(results),
                    "total_batches": len(prepared),
                    "current_range": f"#{idx}",
                    "total_items": len(prepared),
                    "done_items": len(results),
                    "changed_so_far": changed_so_far,
                    "split_recoveries": 0,
                    "context_length": ctx_effective,
                    "stage": stage_text,
                }
            )
        t0 = time.perf_counter()
        retries_used = 0
        item_meta = {
            "batch_label": f"第 {pos_in_batch}/{len(prepared)} 条（#{idx}）",
            "context_length": load_info.get("context_length") or chosen_ctx,
            "dual": bool(_text_b),
        }
        # 单条判定才带 hint：批量时那一条线索只属于其中一句，不能套给整批。
        _parse_kwargs = {
            "lang": lang,
            "text_a": text_a,
            "text_b": _text_b,
            "hint": hint if len(target_indices) == 1 else "",
        }
        try:
            data = client.chat_json(
                cfg,
                system,
                user,
                cancel=cancel,
                retries=1,
                temperature=0.1,
                assistant_prefill=prefill,
                on_exchange=on_exchange,
                trace_meta=item_meta,
            )
            try:
                parsed = ai_arbitrate.parse_result(data, **_parse_kwargs)
            except ai_arbitrate.ScriptMismatch:
                # 罗马音回吐：定向重问一次；仍不行就保留原稿，绝不把拉丁串写进字幕
                # （批次车道不能因为一条坏输出把整批判失败）。
                retries_used = 1
                data = client.chat_json(
                    cfg,
                    system + ai_arbitrate.STRICT_SCRIPT_HINT,
                    user,
                    cancel=cancel,
                    retries=1,
                    temperature=0.1,
                    assistant_prefill=prefill,
                    on_exchange=on_exchange,
                    trace_meta=item_meta,
                )
                try:
                    parsed = ai_arbitrate.parse_result(data, **_parse_kwargs)
                except ai_arbitrate.ScriptMismatch:
                    parsed = {"text": text_a, "note": "模型只回吐了罗马音，保留原稿"}
            except ai_arbitrate.ArbitrationError:
                retries_used = 1
                data = client.chat_json(
                    cfg,
                    system,
                    user + ai_arbitrate.STRICT_HINT,
                    cancel=cancel,
                    retries=1,
                    temperature=0.1,
                    assistant_prefill=prefill,
                    on_exchange=on_exchange,
                    trace_meta=item_meta,
                )
                parsed = ai_arbitrate.parse_result(data, **_parse_kwargs)
        except client.AiCancelled:
            if allow_partial and results:
                cancelled = True
                break
            raise
        except ai_arbitrate.ArbitrationError as exc:
            raise client.AiError(f"第 #{idx} 条仲裁输出不合法：{exc}") from exc

        after_text = parsed["text"]
        note_text = parsed["note"]
        rejected_reason = ""
        pos = idx - 1
        if after_text != text_a:
            if is_arbitrate_hallucination(text_a, _text_b, after_text):
                after_text = text_a
                note_text = ""
                rejected_hallucinations += 1
                rejected_reason = "hallucination"
                guard_warnings.append(f"#{idx} 仲裁输出偏离 A/B 共同读音，已拒收并保留原稿")
            else:
                prev_orig = all_texts[pos - 1] if pos > 0 else ""
                prev_curr = working_texts[pos - 1] if pos > 0 else ""
                next_orig = all_texts[pos + 1] if pos + 1 < total else ""
                if is_neighbor_dup_or_swallow(text_a, after_text, prev_curr, next_orig) or (
                    prev_orig != prev_curr
                    and is_neighbor_dup_or_swallow(text_a, after_text, prev_orig, next_orig)
                ):
                    after_text = text_a
                    note_text = ""
                    rejected_neighbor_dup += 1
                    rejected_reason = "neighbor_dup"
                    guard_warnings.append(f"#{idx} 仲裁输出与邻句重复或吞并邻句，已拒收并保留原稿")
        working_texts[pos] = after_text
        changed = after_text != text_a
        if changed:
            changed_so_far += 1
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        row_result: dict[str, Any] = {
            "i": idx,
            "before": text_a,
            "after": after_text,
            "changed": changed,
            "note": note_text,
        }
        if rejected_reason:
            row_result["rejected_reason"] = rejected_reason
        results.append(row_result)
        batch_stats.append(
            {
                "batch": pos_in_batch,
                "from": idx,
                "to": idx,
                "retries": retries_used,
                "elapsed_ms": elapsed_ms,
            }
        )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(results),
                    "total_batches": len(prepared),
                    "current_range": f"#{idx}",
                    "total_items": len(prepared),
                    "done_items": len(results),
                    "changed_so_far": changed_so_far,
                    "split_recoveries": 0,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    changed_indices = [row["i"] for row in results if row["changed"]]
    stats = {
        "context_length": load_info.get("context_length") or chosen_ctx,
        "reloaded": bool(load_info.get("reloaded")),
        "estimated_max_tokens": max_est,
        "cancelled": cancelled,
        "completed_batches": len(results),
        "batch_count": len(prepared),
        "batch_size": 1,
        "total_items": len(results),
        "changed": len(changed_indices),
        "changed_indices": changed_indices,
        "rejected_hallucinations": rejected_hallucinations,
        "rejected_neighbor_dup": rejected_neighbor_dup,
        "batch_stats": batch_stats,
    }
    return results, guard_warnings, stats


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
    payload: dict[str, Any] = {
        "context_before": context_before[-STRUCTURE_CONTEXT_CUES:],
        "items": items_payload,
        "context_after": context_after[:STRUCTURE_CONTEXT_CUES],
        "suspects": [i for i in suspects if w_from <= i <= w_to],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _parse_local_structure_ops(
    data: dict[str, Any],
    cues_by_i: dict[int, SubtitleCue],
    w_from: int,
    w_to: int,
    *,
    batch_index: int = 1,
) -> tuple[list[dict[str, Any]], int]:
    """严格白名单解析本地结构整理 ops：仅放行窗口内的安全 merge / delete / replace_text。"""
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
            f_idx = item.get("from")
            t_idx = item.get("to")
            if (
                isinstance(f_idx, bool)
                or isinstance(t_idx, bool)
                or not isinstance(f_idx, int)
                or not isinstance(t_idx, int)
            ):
                dropped += 1
                continue
            if not (w_from <= f_idx < t_idx <= w_to):
                dropped += 1
                continue
            if (t_idx - f_idx + 1) > MAX_LOCAL_MERGE_SPAN:
                dropped += 1
                continue
            merged_dur = float(cues_by_i[t_idx].end) - float(cues_by_i[f_idx].start)
            if merged_dur > MAX_LOCAL_MERGE_DUR_S:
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
            idx = item.get("i")
            after = item.get("after")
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
            if cleaned_after == cues_by_i[idx].text.strip():
                continue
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


def run_local_structure(
    scope_cues: list[SubtitleCue],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    batch_size: int = DEFAULT_STRUCTURE_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    prior_context: list[str] | None = None,
    following_context: list[str] | None = None,
    windows: list[tuple[int, int]] | None = None,
    scan_all: bool = False,
    translation_langs: list[str] | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地模型局部结构整理：仅对可疑窗口调用 4096 档位，只允许安全 merge/delete/replace_text。

    严格复用 ``core/ai_structure.py`` 的唯一校验与原子应用层，确保时间轴与下标不越界、无冲突。
    """
    cues = list(scope_cues or [])
    if not cues:
        raise client.AiError("没有可整理结构的字幕")

    base_i = int(cue_span[0]) if cue_span is not None else 1
    last_i = base_i + len(cues) - 1
    bsize = max(4, min(30, int(batch_size or DEFAULT_STRUCTURE_BATCH_SIZE)))
    heuristics = structure_heuristics.scan_structure_issues(
        cues,
        base_index=base_i,
        batch_size=bsize,
        pad=STRUCTURE_CONTEXT_CUES,
    )

    if windows is not None:
        target_windows = [
            (max(base_i, int(w[0])), min(last_i, int(w[1])))
            for w in windows
            if int(w[0]) <= int(w[1]) and int(w[1]) >= base_i and int(w[0]) <= last_i
        ]
    elif scan_all:
        target_windows = [
            (pos, min(last_i, pos + bsize - 1))
            for pos in range(base_i, last_i + 1, bsize)
        ]
    else:
        target_windows = [
            (int(w["from"]), int(w["to"])) for w in heuristics.get("windows") or []
        ]

    if not target_windows:
        empty_result = {
            "skipped": True,
            "reason": "no_structure_issues",
            "global_ops": [],
            "op_summaries": [],
            "new_scope_cues": list(cues),
            "heuristics": heuristics,
            "input_count": len(cues),
            "output_count": len(cues),
        }
        empty_stats = {
            "context_length": context or 4096,
            "reloaded": False,
            "estimated_max_tokens": 0,
            "cancelled": False,
            "completed_batches": 0,
            "batch_count": 0,
            "batch_size": bsize,
            "total_items": 0,
            "scope_items": len(cues),
            "changed": 0,
            "ops_count": 0,
            "dropped_unsafe_ops": 0,
            "skipped_conflicts": 0,
            "batch_stats": [],
        }
        return empty_result, [], empty_stats

    cues_by_i = {base_i + pos: cue for pos, cue in enumerate(cues)}
    seed_before = [t for t in (prior_context or []) if t][-STRUCTURE_CONTEXT_CUES:]
    seed_after = [t for t in (following_context or []) if t][:STRUCTURE_CONTEXT_CUES]
    suspects = list(heuristics.get("suspect_indices") or [])

    def _window_contexts(w_from: int, w_to: int) -> tuple[list[str], list[str]]:
        ctx_b: list[str] = []
        for gi in range(w_from - STRUCTURE_CONTEXT_CUES, w_from):
            if gi in cues_by_i:
                ctx_b.append(cues_by_i[gi].text)
        if not ctx_b and w_from == base_i:
            ctx_b = list(seed_before)
        ctx_a: list[str] = []
        for gi in range(w_to + 1, w_to + 1 + STRUCTURE_CONTEXT_CUES):
            if gi in cues_by_i:
                ctx_a.append(cues_by_i[gi].text)
        if not ctx_a and w_to == last_i:
            ctx_a = list(seed_after)
        return ctx_b, ctx_a

    system = build_batch_system("structure", lang=lang)
    max_est = estimate_tokens(system)
    for w_from, w_to in target_windows:
        ctx_b, ctx_a = _window_contexts(w_from, w_to)
        sample_user = _build_structure_user(cues_by_i, w_from, w_to, ctx_b, ctx_a, suspects)
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(sample_user))

    # 局部结构整理默认至少 4096 档位，确保多条带时间戳上下文与 JSON 输出空间充足
    if context is not None:
        chosen_ctx = select_context_tier(max_est, requested_context=context)
    else:
        chosen_ctx = max(4096, select_context_tier(max_est))

    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen_ctx, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen_ctx}
    )

    no_think = client.should_no_think(cfg.model)
    prefill = '{"ops":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    ctx_effective = load_info.get("context_length") or chosen_ctx

    collected_global_ops: list[dict[str, Any]] = []
    dropped_unsafe_ops = 0
    batch_stats: list[dict[str, Any]] = []
    extra_warnings: list[str] = []
    cancelled = False
    total_window_items = sum(w_to - w_from + 1 for w_from, w_to in target_windows)
    done_items_so_far = 0

    for w_idx, (w_from, w_to) in enumerate(target_windows, start=1):
        if cancel is not None and cancel.is_set():
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise client.AiCancelled()
        stage_text = f"本地结构整理第 {w_idx}/{len(target_windows)} 窗（#{w_from}–#{w_to}）"
        if on_progress is not None:
            on_progress(w_idx - 1, len(target_windows), stage_text)
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(batch_stats),
                    "total_batches": len(target_windows),
                    "current_range": f"#{w_from}–#{w_to}",
                    "total_items": total_window_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": len(collected_global_ops),
                    "split_recoveries": 0,
                    "context_length": ctx_effective,
                    "stage": stage_text,
                }
            )
        ctx_b, ctx_a = _window_contexts(w_from, w_to)
        user_msg = _build_structure_user(cues_by_i, w_from, w_to, ctx_b, ctx_a, suspects)
        t0 = time.perf_counter()
        last_exc: Exception | None = None
        parsed_ops: list[dict[str, Any]] | None = None
        batch_dropped = 0
        retries_used = 0
        batch_meta = {
            "batch_label": f"第 {w_idx}/{len(target_windows)} 窗（#{w_from}–#{w_to}）",
            "context_length": ctx_effective,
        }
        try:
            for attempt in range(2):
                try:
                    data = client.chat_json(
                        cfg,
                        system,
                        user_msg if attempt == 0 else (user_msg + _STRICT_STRUCTURE_HINT),
                        cancel=cancel,
                        retries=1,
                        temperature=0.0,
                        assistant_prefill=prefill,
                        no_think=no_think,
                        seed=0,
                        on_exchange=on_exchange,
                        trace_meta=batch_meta,
                    )
                    parsed_ops, batch_dropped = _parse_local_structure_ops(
                        data, cues_by_i, w_from, w_to, batch_index=w_idx
                    )
                    retries_used = attempt
                    break
                except client.AiCancelled:
                    raise
                except client.AiError as exc:
                    if exc.status != 0 or exc.retryable:
                        raise
                    last_exc = exc
        except client.AiCancelled:
            if allow_partial and batch_stats:
                cancelled = True
                break
            raise

        if parsed_ops is None:
            if batch_stats or allow_partial:
                extra_warnings.append(f"#{w_from}–#{w_to} 结构整理响应不合规，已跳过该窗")
                parsed_ops = []
            else:
                raise last_exc or client.AiError(f"第 {w_idx} 窗结构整理失败")

        collected_global_ops.extend(parsed_ops)
        dropped_unsafe_ops += batch_dropped
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        done_items_so_far += w_to - w_from + 1
        batch_stats.append(
            {
                "batch": w_idx,
                "from": w_from,
                "to": w_to,
                "count": w_to - w_from + 1,
                "ops": len(parsed_ops),
                "dropped": batch_dropped,
                "retries": retries_used,
                "elapsed_ms": elapsed_ms,
            }
        )
        if on_metrics is not None:
            on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(batch_stats),
                    "total_batches": len(target_windows),
                    "current_range": f"#{w_from}–#{w_to}",
                    "total_items": total_window_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": len(collected_global_ops),
                    "split_recoveries": 0,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    # 通过 core/ai_structure.py 唯一校验层校验与过滤冲突操作
    offset = base_i - 1
    local_ops = [_shift_structure_op(op, -offset) for op in collected_global_ops]
    if local_ops:
        preview = ai_structure.preview(
            cues, local_ops, translation_langs=translation_langs
        )
        valid_ids = [view["id"] for view in preview.views if not view["conflict"]]
        skipped_conflicts = len(preview.views) - len(valid_ids)
        if skipped_conflicts:
            extra_warnings.append(
                f"已自动跳过 {skipped_conflicts} 条存在区间/译文冲突的结构操作"
            )
        if valid_ids:
            new_scope_cues, applied_ops_count = ai_structure.apply_selected(
                cues, local_ops, valid_ids, translation_langs=translation_langs
            )
            accepted_global_ops = [collected_global_ops[i] for i in valid_ids]
            accepted_views = [preview.views[i] for i in valid_ids]
        else:
            new_scope_cues = list(cues)
            applied_ops_count = 0
            accepted_global_ops = []
            accepted_views = []
    else:
        skipped_conflicts = 0
        new_scope_cues = list(cues)
        applied_ops_count = 0
        accepted_global_ops = []
        accepted_views = []

    op_summaries: list[dict[str, Any]] = []
    for new_id, (g_op, view) in enumerate(zip(accepted_global_ops, accepted_views)):
        kind_op = g_op["op"]
        if kind_op == "merge":
            idx_label = f"#{g_op['from']}–#{g_op['to']}"
        else:
            idx_label = f"#{g_op['i']}"
        op_summaries.append(
            {
                "id": new_id,
                "op": kind_op,
                "index_label": idx_label,
                "from_index": g_op.get("from"),
                "to_index": g_op.get("to"),
                "i": g_op.get("i"),
                "before": view.get("before", ""),
                "after": view.get("after", ""),
                "char_count_before": len(str(view.get("before") or "")),
                "char_count_after": len(str(view.get("after") or "")),
                "reason": g_op.get("reason", ""),
            }
        )

    counts_by_op = {name: 0 for name in SAFE_LOCAL_STRUCTURE_OPS}
    for op in accepted_global_ops:
        counts_by_op[op["op"]] += 1

    result = {
        "skipped": False,
        "global_ops": accepted_global_ops,
        "op_summaries": op_summaries,
        "new_scope_cues": new_scope_cues,
        "heuristics": heuristics,
        "input_count": len(cues),
        "output_count": len(new_scope_cues),
        "op_counts": counts_by_op,
    }
    stats = {
        "context_length": ctx_effective,
        "reloaded": bool(load_info.get("reloaded")),
        "estimated_max_tokens": max_est,
        "cancelled": cancelled,
        "completed_batches": len(batch_stats),
        "batch_count": len(target_windows),
        "batch_size": bsize,
        "total_items": total_window_items,
        "scope_items": len(cues),
        "changed": applied_ops_count,
        "ops_count": applied_ops_count,
        "op_counts": counts_by_op,
        "dropped_unsafe_ops": dropped_unsafe_ops,
        "skipped_conflicts": skipped_conflicts,
        "batch_stats": batch_stats,
    }
    return result, extra_warnings, stats
