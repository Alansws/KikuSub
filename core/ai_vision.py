"""本地全模态视觉探查（LM Studio 127.0.0.1 闭环 + 强脱敏 Schema）。

纯内核模块，零 FastAPI / UI 依赖：
- 把任意时间窗的多帧接触网格图（最长边 ≤768px 控视觉 token）发往本机 LM Studio；
- 保持固定 ``SYSTEM_PROMPT`` 字节级不变，配合 ``/no_think`` 与稳定温度最大化命中 KV Prefix Cache；
- 无论模型输出什么额外字段或自由描述，解析层一律只保留安全白名单字段：
  ``mouth_moving / speech_likely / scene_changed / has_onscreen_text / onscreen_text / confidence / speaker_switched``；
- 在 ``sensitive=True`` 模式下强制清空 ``onscreen_text`` 为 ``None``，杜绝任何自由文本通过视觉通道回流到外部 Agent 上下文。
"""

from __future__ import annotations

import io
import re
from typing import Any

from . import ai_client as client

QUESTION_KINDS = ("speech_check", "scene_text", "speaker_switch")
DEFAULT_FRAMES = 4
MIN_FRAMES = 1
MAX_FRAMES = 9
DEFAULT_MAX_WIDTH = 768
MAX_EDGE_LIMIT = 768
MIN_EDGE_LIMIT = 160
MAX_ONSCREEN_TEXT_CHARS = 120

OCR_TEXT_KINDS = ("title_card", "notice", "hardsub", "sign", "none")
OCR_LANGUAGES = ("ja", "zh", "en", "mixed", "unknown")
OCR_DEFAULT_MAX_EDGE = 1280
OCR_MAX_EDGE_LIMIT = 1920
OCR_MIN_EDGE_LIMIT = 320
OCR_MAX_LINES = 12
OCR_MAX_LINE_CHARS = 160

_WS_RE = re.compile(r"\s+")
_FRAME_NUM_RE = re.compile(r"\d+")

# 固定 system prompt：字节级不变以最大化命中 LM Studio KV Prefix Cache。
# 明确禁止输出画面叙述、外观描写或任何露骨描述，只做字幕核对相关的客观布尔判断。
SYSTEM_PROMPT = """你是字幕核对辅助视觉分析器。你会看到一段视频区间按时间顺序拼接的接触网格图（每格左上角带编号与时间戳）。

你的任务**只限于**判断与字幕时间轴核对相关的客观信号：
1. mouth_moving：画面中人物嘴部是否在发声动作中（张合、开口说话迹象）；
2. speech_likely：综合嘴型、表情与字幕/画面线索，该时间窗内是否很可能存在人声台词；
3. scene_changed：网格图前后帧之间是否发生明显镜头切换或转场；
4. has_onscreen_text：画面中是否存在明显的屏幕文字、标题卡、硬字幕或对话气泡；
5. onscreen_text：仅当 has_onscreen_text 为 true 且为中性屏幕文字/标题/招牌时简短抄录（不超过 60 字），否则为 null；
6. text_frames：若 has_onscreen_text 为 true，列出包含明显屏幕文字的网格编号（1 开始的整数数组，如 [2, 3]）；无明显屏幕文字时为 []；
7. speaker_switched：前后帧之间说话人是否发生切换；
8. confidence：你对本次判断的置信度（0.0 到 1.0 的小数）。

安全与格式硬约束：
- 严禁描述画面内容、人物动作、衣着或任何敏感细节；
- 严禁添加上述 8 个字段以外的任何键；
- 只输出严格合法的 JSON 对象，不要 markdown 代码块，不要任何解释。

输出格式：
{"mouth_moving": false, "speech_likely": false, "scene_changed": false, "has_onscreen_text": false, "onscreen_text": null, "text_frames": [], "speaker_switched": false, "confidence": 0.5}"""

STRICT_HINT = (
    "\n\n上一次输出不符合格式要求。请只返回一个包含以下 8 个键的 JSON 对象："
    '{"mouth_moving": bool, "speech_likely": bool, "scene_changed": bool, '
    '"has_onscreen_text": bool, "onscreen_text": str|null, "text_frames": [int], '
    '"speaker_switched": bool, "confidence": float}；'
    "布尔字段必须为 true/false，不要输出解释或 markdown 代码块。"
)

# 专职高清单帧 OCR 的固定 system prompt：字节级不变以最大化命中 LM Studio KV Prefix Cache。
# 严格区分「有信息价值的提示卡/标题卡/硬字幕/关键告示」与「台标/水印/时间码/背景杂物字」。
OCR_SYSTEM_PROMPT = """你是影视字幕工作台的画面文字（On-Screen Text）精准抄录器。你会看到一张高清视频单帧截图。

你的任务**只限于**判断并按原语言逐行精准抄录画面中需要纳入字幕轨的有效文字：
1. has_meaningful_text：画面中是否存在值得作为字幕呈现的有效信息文字（true/false）。
2. text_kind：从以下 5 个枚举中严格选一个：
   - "title_card"：片名卡、章节标题卡、演职员/制作字幕卡；
   - "notice"：观众提示卡、免责声明、录音/耳机收听提示、剧情时间地点说明；
   - "hardsub"：画面底部或侧边烧录的硬字幕、旁白字幕；
   - "sign"：镜头特写且推进剧情的信件、短信、黑板、告示牌、屏幕文字；
   - "none"：无有效文字，或仅有应忽略的干扰字。
3. lines：按从上到下的阅读顺序逐行抄录原语言文字（字符串数组）。严格忠于原文汉字/假名/标点，不做翻译、不改写、不补充说明；无有效文字时填 []。
4. language：文字主要语种，从 "ja" | "zh" | "en" | "mixed" | "unknown" 中选一个。
5. confidence：你对识别结果的置信度（0.0 到 1.0 的小数）。

必须忽略（一律判 has_meaningful_text=false, text_kind="none", lines=[]）：
- 电视台台标、频道角标、片源/网站水印、编号浮标、角落时间码；
- 画面背景中非特写的海报、商品包装、衣着印花、模糊杂物小字；
- 看不清或无法辨认的残缺噪点。

安全与格式硬约束：
- 严禁描述画面内容、人物外观、动作或任何敏感细节；
- 严禁添加上述 5 个字段以外的任何键；
- 只输出严格合法的 JSON 对象，不要 markdown 代码块，不要任何解释。

输出格式：
{"has_meaningful_text": false, "text_kind": "none", "lines": [], "language": "unknown", "confidence": 0.5}"""

OCR_STRICT_HINT = (
    "\n\n上一次输出不符合格式要求。请只返回一个包含以下 5 个键的 JSON 对象："
    '{"has_meaningful_text": bool, "text_kind": "title_card"|"notice"|"hardsub"|"sign"|"none", '
    '"lines": [str], "language": "ja"|"zh"|"en"|"mixed"|"unknown", "confidence": float}；'
    "不要输出解释或 markdown 代码块。"
)

_QUESTION_INSTRUCTIONS = {
    "speech_check": (
        "重点判断：该区间内画面中是否有人在张嘴说话（mouth_moving / speech_likely），"
        "以及是否只是静音过场或镜头切换（scene_changed）。"
    ),
    "scene_text": (
        "重点判断：该区间画面中是否有明显的屏幕文字、标题卡、招牌或硬字幕"
        "（has_onscreen_text / onscreen_text），同时标注镜头切换与是否说话。"
    ),
    "speaker_switch": (
        "重点判断：该区间前后帧之间说话人是否切换（speaker_switched）以及镜头是否切换"
        "（scene_changed），同时给出 mouth_moving / speech_likely。"
    ),
}


class VisionParseError(ValueError):
    """视觉模型输出未能通过脱敏 Schema 校验。"""


def normalize_question_kind(kind: str | None) -> str:
    value = str(kind or "speech_check").strip().lower()
    if value not in QUESTION_KINDS:
        raise ValueError(
            f"不支持的视觉问题类型：{kind}（可选：{', '.join(QUESTION_KINDS)}）"
        )
    return value


def clamp_frames(frames: int | None) -> int:
    try:
        value = int(DEFAULT_FRAMES if frames is None else frames)
    except (TypeError, ValueError):
        value = DEFAULT_FRAMES
    return max(MIN_FRAMES, min(MAX_FRAMES, value))


def clamp_max_edge(max_width: int | None) -> int:
    try:
        value = int(DEFAULT_MAX_WIDTH if max_width is None else max_width)
    except (TypeError, ValueError):
        value = DEFAULT_MAX_WIDTH
    return max(MIN_EDGE_LIMIT, min(MAX_EDGE_LIMIT, value))


def clamp_ocr_max_edge(max_edge: int | None) -> int:
    try:
        value = int(OCR_DEFAULT_MAX_EDGE if max_edge is None else max_edge)
    except (TypeError, ValueError):
        value = OCR_DEFAULT_MAX_EDGE
    return max(OCR_MIN_EDGE_LIMIT, min(OCR_MAX_EDGE_LIMIT, value))


def downscale_jpeg_max_edge(
    jpeg_bytes: bytes,
    *,
    max_edge: int = MAX_EDGE_LIMIT,
    hard_limit: int = MAX_EDGE_LIMIT,
) -> bytes:
    """确保送给本地 VLM 的 JPEG 最长边不超过 ``max_edge``，控制视觉 token。"""
    if not jpeg_bytes:
        return jpeg_bytes
    ceiling = max(MIN_EDGE_LIMIT, int(hard_limit))
    try:
        target = int(max_edge)
    except (TypeError, ValueError):
        target = ceiling
    limit = max(MIN_EDGE_LIMIT, min(ceiling, target))
    try:
        from PIL import Image
    except Exception:  # pragma: no cover - 可选依赖
        return jpeg_bytes
    try:
        with Image.open(io.BytesIO(jpeg_bytes)) as img:
            width, height = img.size
            if max(width, height) <= limit:
                return jpeg_bytes
            rgb = img.convert("RGB")
            rgb.thumbnail((limit, limit), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88 if limit > MAX_EDGE_LIMIT else 85, optimize=True)
            return buf.getvalue()
    except Exception:
        return jpeg_bytes


def build_prompt(
    question_kind: str = "speech_check",
    *,
    start: float = 0.0,
    end: float = 0.0,
    frame_count: int = DEFAULT_FRAMES,
    timestamps: list[float] | None = None,
    sensitive: bool = False,
) -> tuple[str, str]:
    """构造固定 ``system`` 与精简 ``user_text``（不夹带台词正文，不污染 KV Prefix Cache）。"""
    kind = normalize_question_kind(question_kind)
    ts_note = ""
    if timestamps:
        formatted = ", ".join(f"{float(t):.2f}s" for t in timestamps)
        ts_note = f"采样时间点：{formatted}。"
    sensitive_note = (
        "\n当前处于敏感隔离模式：onscreen_text 必须直接填 null，禁止输出任何自由文本。"
        if sensitive
        else ""
    )
    user_text = (
        f"区间：{max(0.0, float(start)):.2f}s – {max(0.0, float(end)):.2f}s，"
        f"共 {max(1, int(frame_count))} 帧。{ts_note}\n"
        f"{_QUESTION_INSTRUCTIONS[kind]}{sensitive_note}\n"
        "请按系统要求只输出 JSON。"
    )
    return SYSTEM_PROMPT, user_text


def _parse_bool(data: dict, key: str, *, required: bool = True, default: bool = False) -> bool:
    if key not in data:
        if required:
            raise VisionParseError(f"视觉结果缺少布尔字段 {key}")
        return default
    raw = data[key]
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and raw in (0, 1):
        return bool(raw)
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("true", "yes", "1"):
            return True
        if low in ("false", "no", "0"):
            return False
    raise VisionParseError(f"视觉结果字段 {key} 不是布尔值")


def _parse_confidence(data: dict) -> float:
    raw = data.get("confidence")
    if raw is None:
        return 0.5
    if isinstance(raw, bool):
        raise VisionParseError("视觉结果字段 confidence 不能是布尔值")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise VisionParseError("视觉结果字段 confidence 不是数字") from exc
    if value > 1.0 and value <= 100.0:
        value = value / 100.0
    clamped = max(0.0, min(1.0, value))
    return round(clamped, 3)


def _parse_text_frames(
    data: dict,
    *,
    has_onscreen_text: bool,
    frame_count: int | None = None,
) -> list[int]:
    if not has_onscreen_text:
        return []
    raw = data.get("text_frames")
    if not isinstance(raw, (list, tuple)):
        return []
    upper = max(1, int(frame_count)) if frame_count is not None else MAX_FRAMES
    found: set[int] = set()
    for item in raw:
        if isinstance(item, bool):
            continue
        num: int | None = None
        if isinstance(item, int):
            num = item
        elif isinstance(item, float) and item.is_integer():
            num = int(item)
        elif isinstance(item, str):
            m = _FRAME_NUM_RE.search(item)
            if m:
                try:
                    num = int(m.group(0))
                except ValueError:
                    num = None
        if num is not None and 1 <= num <= upper:
            found.add(num)
    return sorted(found)


def should_recommend_ocr(result: dict[str, Any]) -> bool:
    """当视觉初筛发现画面文字且区间无开口迹象时，推荐顺带触发画面文字 OCR。"""
    return bool(result.get("has_onscreen_text")) and not bool(result.get("speech_likely"))


def parse_vision_result(
    data: object,
    *,
    sensitive: bool = False,
    frame_count: int | None = None,
) -> dict[str, Any]:
    """将模型 JSON 强制收敛为安全脱敏白名单 Schema。

    - 丢弃模型私自输出的任何额外键（如 description / caption / reasoning / note）；
    - ``sensitive=True`` 时强制将 ``onscreen_text`` 置为 ``None``，确保零自由文本外泄；
    - ``text_frames`` 为 1-based 整数编号数组，不含任何自由文本，在敏感模式下也安全保留。
    """
    if not isinstance(data, dict):
        raise VisionParseError("视觉模型应返回一个 JSON 对象")

    mouth_moving = _parse_bool(data, "mouth_moving", required=True)
    speech_likely = _parse_bool(data, "speech_likely", required=True)
    scene_changed = _parse_bool(data, "scene_changed", required=True)
    has_onscreen_text = _parse_bool(data, "has_onscreen_text", required=True)
    speaker_switched = _parse_bool(data, "speaker_switched", required=False, default=False)
    confidence = _parse_confidence(data)
    text_frames = _parse_text_frames(
        data, has_onscreen_text=has_onscreen_text, frame_count=frame_count
    )

    onscreen_text: str | None = None
    if not sensitive and has_onscreen_text:
        raw_text = data.get("onscreen_text")
        if isinstance(raw_text, str):
            cleaned = _WS_RE.sub(" ", raw_text).strip()
            if cleaned and cleaned.lower() not in ("null", "none", "n/a"):
                onscreen_text = cleaned[:MAX_ONSCREEN_TEXT_CHARS]

    return {
        "mouth_moving": mouth_moving,
        "speech_likely": speech_likely,
        "scene_changed": scene_changed,
        "has_onscreen_text": has_onscreen_text,
        "onscreen_text": onscreen_text,
        "text_frames": text_frames,
        "speaker_switched": speaker_switched,
        "confidence": confidence,
    }


def build_ocr_prompt(at: float = 0.0) -> tuple[str, str]:
    """构造单帧高清 OCR 的固定 ``system`` 与精简 ``user_text``。"""
    ts = max(0.0, float(at))
    user_text = (
        f"采样时刻：{ts:.2f}s（高清无水印单帧）。\n"
        "请判断画面是否存在需要纳入字幕轨的有效文字（标题卡/提示卡/硬字幕/关键告示），"
        "忽略台标/水印/角标/时间码/背景杂物小字，并按系统要求只输出 JSON。"
    )
    return OCR_SYSTEM_PROMPT, user_text


def _clean_ocr_lines(raw: object) -> list[str]:
    items: list[str] = []
    if isinstance(raw, str):
        candidates = raw.splitlines()
    elif isinstance(raw, (list, tuple)):
        candidates = []
        for entry in raw:
            if isinstance(entry, str):
                candidates.extend(entry.splitlines())
    else:
        return []
    for line in candidates:
        cleaned = _WS_RE.sub(" ", line).strip()
        if not cleaned or cleaned.lower() in ("null", "none", "n/a"):
            continue
        items.append(cleaned[:OCR_MAX_LINE_CHARS])
        if len(items) >= OCR_MAX_LINES:
            break
    return items


def parse_ocr_result(data: object) -> dict[str, Any]:
    """将高清单帧 OCR 的模型 JSON 收敛为严格白名单结构（仅供本机 Sidecar 内部使用）。"""
    if not isinstance(data, dict):
        raise VisionParseError("视觉 OCR 模型应返回一个 JSON 对象")

    has_meaningful_text = _parse_bool(data, "has_meaningful_text", required=True)
    raw_kind = str(data.get("text_kind") or ("none" if not has_meaningful_text else "")).strip().lower()
    if raw_kind not in OCR_TEXT_KINDS:
        if not has_meaningful_text:
            raw_kind = "none"
        else:
            raise VisionParseError(f"视觉 OCR 字段 text_kind 非法：{raw_kind!r}")

    confidence = _parse_confidence(data)
    raw_lang = str(data.get("language") or "unknown").strip().lower()
    language = raw_lang if raw_lang in OCR_LANGUAGES else "unknown"

    lines = _clean_ocr_lines(data.get("lines")) if has_meaningful_text else []
    if not has_meaningful_text or raw_kind == "none" or not lines:
        has_meaningful_text = False
        raw_kind = "none"
        lines = []

    return {
        "has_meaningful_text": has_meaningful_text,
        "text_kind": raw_kind,
        "lines": lines,
        "text": " ".join(lines),
        "language": language,
        "confidence": confidence,
    }


def redact_ocr_segment(segment: dict[str, Any]) -> dict[str, Any]:
    """生成敏感模式零正文脱敏摘要：绝对不包含 ``text`` / ``lines`` 或任何原文片段。"""
    text = str(segment.get("text") or "")
    lines = segment.get("lines")
    line_count = len(lines) if isinstance(lines, (list, tuple)) else (1 if text else 0)
    char_count = int(segment["char_count"]) if "char_count" in segment else len(text)
    out: dict[str, Any] = {
        "start": round(float(segment.get("start", 0.0)), 3),
        "end": round(float(segment.get("end", 0.0)), 3),
        "text_kind": str(segment.get("text_kind") or "none"),
        "language": str(segment.get("language") or "unknown"),
        "char_count": max(0, char_count),
        "line_count": max(0, int(line_count)),
        "confidence": round(max(0.0, min(1.0, float(segment.get("confidence", 0.0)))), 3),
    }
    for key in ("start_tc", "end_tc", "range_tc", "applied", "cue_index"):
        if key in segment and segment[key] is not None:
            out[key] = segment[key]
    return out


def analyze_frames(
    cfg: client.AiConfig,
    jpeg_images: list[bytes] | tuple[bytes, ...],
    *,
    question_kind: str = "speech_check",
    start: float = 0.0,
    end: float = 0.0,
    frame_count: int | None = None,
    timestamps: list[float] | None = None,
    sensitive: bool = False,
    allow_remote: bool = False,
    max_edge: int = MAX_EDGE_LIMIT,
    cancel=None,
    on_exchange=None,
    trace_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """将内存中的多帧/网格图 JPEG 发往本机 LM Studio 并返回脱敏后的结构化结论。"""
    kind = normalize_question_kind(question_kind)
    resized = [downscale_jpeg_max_edge(raw, max_edge=max_edge) for raw in jpeg_images]
    resolved_count = frame_count or (len(timestamps) if timestamps else len(resized))
    system, user_text = build_prompt(
        kind,
        start=start,
        end=end,
        frame_count=resolved_count,
        timestamps=timestamps,
        sensitive=sensitive,
    )
    parsed_holder: dict[str, dict[str, Any]] = {}

    def _validate(raw: dict) -> None:
        parsed_holder["result"] = parse_vision_result(
            raw, sensitive=sensitive, frame_count=resolved_count
        )

    no_think = client.should_no_think(cfg.model)
    prefill = '{"mouth_moving": ' if (no_think and client.is_loopback_url(cfg.base_url)) else ""

    raw_response = client.chat_vision_json(
        cfg,
        system,
        user_text,
        resized,
        allow_remote=allow_remote,
        cancel=cancel,
        retries=1,
        temperature=0.0,
        assistant_prefill=prefill,
        no_think=no_think,
        max_tokens=320,
        seed=0,
        strict_retry=True,
        strict_hint=STRICT_HINT,
        validator=_validate,
        on_exchange=on_exchange,
        trace_meta=trace_meta,
    )
    if "result" in parsed_holder:
        return parsed_holder["result"]
    return parse_vision_result(raw_response, sensitive=sensitive, frame_count=resolved_count)


def extract_frame_text(
    cfg: client.AiConfig,
    jpeg_bytes: bytes,
    *,
    at: float = 0.0,
    allow_remote: bool = False,
    max_edge: int = OCR_DEFAULT_MAX_EDGE,
    cancel=None,
    on_exchange=None,
    trace_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """将单帧高清无水印 JPEG 发往本机 LM Studio 执行专职画面文字 OCR。

    返回值包含完整识别文本，仅供本机 Sidecar 进程内部使用（入轨与本机留痕）；
    在 ``sensitive=True`` 模式下向外部 Agent 返回前必须通过 :func:`redact_ocr_segment` 脱敏。
    """
    edge = clamp_ocr_max_edge(max_edge)
    resized = downscale_jpeg_max_edge(jpeg_bytes, max_edge=edge, hard_limit=OCR_MAX_EDGE_LIMIT)
    system, user_text = build_ocr_prompt(at=at)
    parsed_holder: dict[str, dict[str, Any]] = {}

    def _validate(raw: dict) -> None:
        parsed_holder["result"] = parse_ocr_result(raw)

    no_think = client.should_no_think(cfg.model)
    prefill = (
        '{"has_meaningful_text": '
        if (no_think and client.is_loopback_url(cfg.base_url))
        else ""
    )

    raw_response = client.chat_vision_json(
        cfg,
        system,
        user_text,
        [resized],
        allow_remote=allow_remote,
        cancel=cancel,
        retries=1,
        temperature=0.0,
        assistant_prefill=prefill,
        no_think=no_think,
        max_tokens=512,
        seed=0,
        strict_retry=True,
        strict_hint=OCR_STRICT_HINT,
        validator=_validate,
        on_exchange=on_exchange,
        trace_meta=trace_meta,
    )
    if "result" in parsed_holder:
        return parsed_holder["result"]
    return parse_ocr_result(raw_response)
