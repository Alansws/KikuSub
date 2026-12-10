"""AI 提案路由：读取、保存、应用。

M1 只做「提案 → 双栏 diff → 应用」这一层，**不调用任何模型**（开发文档 §4）。
生成提案由 M2 的 ``/api/ai/jobs`` 或 M4 的外部 agent 负责，两者写出的都是同一份
``proposal.json``。

两条语义必须保持：

- **应用是整批一次历史**：27 处改动也只让 ⌘Z 退一次（文档 D-5）。实现上就是
  调一次 ``Session.replace_review()``，它内部只压一次栈；**禁止**逐条改。
- **失败不动字幕**：校验不通过时返回 409/422，``session.review_cues`` 一个字节都不改。
"""

from __future__ import annotations

import logging
import asyncio
import threading
import time
import uuid
from collections import deque
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from core import ai_arbitrate
from core import ai_client
from core import ai_gap
from core import ai_local_batch
from core import ai_local_model
from core import ai_polish
from core import ai_proposal as proposals
from core import ai_structure
from core import ai_trace
from core import ai_translate
from core import ai_translate_cue
from core import ai_vision
from core import chapters as chapter_store
from core.dual_scope import format_clock
from core import evidence_frames
from core import glossary as glossary_store
from core import lexicon as lexicon_store
from core import handoff as handoff_store
from core.i18n import merge_translation_texts
from core import prompts as prompt_store
from core import relay as relay_store
from core import sensitive as sensitive_mode
from core import settings as settings_store
from core.subtitles import SubtitleCue, cues_to_srt
from core.textio import write_text_atomic
from core import visual_ocr

from .deps import get_session, media_duration, media_path as resolve_media_path, note_actor_activity, resolve_scope, settings_path
from .jobs import JobConflict
from .routes_cues import _media_stem, _snapshot
from .security import require_token
from .sessions import Session, TranslationTrack

router = APIRouter(tags=["ai"], dependencies=[Depends(require_token)])

log = logging.getLogger("kikusub.server.ai")


class SaveProposalRequest(BaseModel):
    kind: str = "polish"
    lang: str = ""
    proposal: dict = Field(default_factory=dict)


class AiConfigPatch(BaseModel):
    enabled: bool | None = None
    base_url: str | None = None
    model: str | None = None
    chunk_cues: int | None = None
    translate_chunk_cues: int | None = None
    context_cues: int | None = None
    # 单句判定模型覆盖：空字符串 = 清除覆盖、跟随全局。
    arbitrate_base_url: str | None = None
    arbitrate_model: str | None = None
    local_context: int | None = None
    auto_arbitrate: bool | None = None


class AiTestRequest(BaseModel):
    base_url: str = ""
    model: str = ""


class LocalModelLoadRequest(BaseModel):
    context: int = ai_local_model.DEFAULT_CONTEXT
    base_url: str = ""
    model: str = ""


class LocalVisionRequest(BaseModel):
    start: float = Field(ge=0.0)
    end: float = Field(gt=0.0)
    frames: int = Field(default=ai_vision.DEFAULT_FRAMES, ge=ai_vision.MIN_FRAMES, le=ai_vision.MAX_FRAMES)
    question_kind: str = "speech_check"
    max_width: int = Field(
        default=ai_vision.DEFAULT_MAX_WIDTH,
        ge=ai_vision.MIN_EDGE_LIMIT,
        le=ai_vision.MAX_EDGE_LIMIT,
    )
    base_url: str = ""
    model: str = ""
    ensure_context: bool = False


class LocalVisionOcrRequest(BaseModel):
    start: float = Field(ge=0.0)
    end: float = Field(gt=0.0)
    apply: bool = False
    prefix: str = Field(default="", max_length=32)
    max_vlm_calls: int = Field(
        default=visual_ocr.DEFAULT_MAX_VLM_CALLS,
        ge=1,
        le=12,
    )
    max_edge: int = Field(
        default=ai_vision.OCR_DEFAULT_MAX_EDGE,
        ge=ai_vision.OCR_MIN_EDGE_LIMIT,
        le=ai_vision.OCR_MAX_EDGE_LIMIT,
    )
    step_s: float = Field(default=visual_ocr.DEFAULT_STEP_S, ge=0.2, le=2.0)
    resolve_handoff: bool = True
    handoff_id: str = Field(default="", max_length=32)
    text_frames_hint: list[int] | None = None
    hint_timestamps: list[float] | None = None
    base_url: str = ""
    model: str = ""
    ensure_context: bool = False


class LocalBatchRequest(BaseModel):
    kind: str = "polish"
    lang: str = "ja"
    dst_lang: str = "zh-Hans"
    from_index: int | None = None
    to_index: int | None = None
    chapter: str = ""
    from_time: float | None = None
    to_time: float | None = None
    all_scopes: bool = False
    force_overwrite: bool = False
    indices: list[int] | None = None
    only_missing: bool = False
    only_stale: bool = False
    from_anomalies: bool = False
    scan_all: bool = False
    batch_size: int = ai_local_batch.DEFAULT_BATCH_SIZE
    context: int | None = None
    dual: bool = False
    hint: str = Field(default="", max_length=ai_arbitrate.MAX_HINT_CHARS)
    save_proposal: bool = True
    auto_apply: bool = False
    save_partial_on_cancel: bool = True
    checkpoint_label: str = ""
    base_url: str = ""
    model: str = ""
    allow_remote: bool = False


class RelayExportRequest(BaseModel):
    kind: str = "translate"
    lang: str = ""
    src_lang: str = "ja"
    mode: str = "single"
    out_dir: str = Field(min_length=1)
    by_chapters: bool = False
    batch_size: int = relay_store.DEFAULT_BATCH_SIZE
    from_index: int | None = None
    to_index: int | None = None


class RelayImportRequest(BaseModel):
    dir: str = Field(min_length=1)
    save_proposal: bool = True
    apply: bool = False
    checkpoint_label: str = ""


class ArbitrateHistoryItem(BaseModel):
    role: str = ""
    text: str = ""


class ArbitrateRequest(BaseModel):
    text_a: str = ""
    text_b: str = ""
    before: list[str] = Field(default_factory=list)
    after: list[str] = Field(default_factory=list)
    lang: str = "ja"
    # 用户的听音线索（空耳 / 罗马音 / 描述）；不是时间轴，也不是音频。
    hint: str = Field(default="", max_length=ai_arbitrate.MAX_HINT_CHARS)
    # 多轮追问记录；角色只认 user / assistant，具体轮数与字符预算由 core 裁剪。
    history: list[ArbitrateHistoryItem] = Field(default_factory=list)


class TranslateCueRequest(BaseModel):
    """单句补译：索引 + 目标语种；材料（原文 / 上下文 / 已有译文）由服务端取。"""

    index: int = Field(ge=0)
    lang: str = ""


class AiJobRequest(BaseModel):
    # polish = 润色原语种；translate = 翻译（必须给 dst_lang）
    kind: str = "polish"
    base_url: str = ""
    model: str = ""
    chunk_cues: int | None = None
    context_cues: int | None = None
    lang: str = "ja"
    dst_lang: str = ""
    # polish 专用：single = 只吃 A；dual = 同时参考第二版 B（要求会话里有 alt_review）
    mode: str = "single"
    # 处理范围（1 基、含两端）：只给这一段的字幕生成提案，其余条目不动。
    from_index: int = 1
    to_index: int | None = None
    # 补译范围：仅翻译指定的全片 1 基条号，不覆盖 *.ai-translate.json。
    indices: list[int] | None = None


class PasteSrtRequest(BaseModel):
    kind: str = "translate"
    lang: str = "zh-Hans"
    text: str = Field(min_length=1, description="从别处粘贴回来的完整 SRT")
    # 长片分段粘贴：本段覆盖第 from_index..to_index 条（1 基、含两端）；缺省整片。
    from_index: int = 1
    to_index: int | None = None
    mode: str = "single"
    # 处理范围：提案只覆盖这一段（source.range），items 的 i 仍是全片序号。
    range_from: int | None = None
    range_to: int | None = None
    # 翻译：默认允许带时间轴的译文条数与原文不同（按时间轴区间交集对齐）；
    # 打开后保持旧的「等条数强校验」行为。润色恒为严格模式，不受此开关影响。
    strict_count: bool = True
    # 解析时自动折叠口语单条内多余硬换行（超过 7s 且原文多行的视觉提示卡不受影响）。
    flatten_newlines: bool = True


class ImportRequest(BaseModel):
    path: str = Field(min_length=1, description="提案文件绝对路径")
    kind: str = "polish"
    lang: str = ""


class ApplyRequest(BaseModel):
    kind: str = "polish"
    lang: str = ""
    # None = 全采纳；[] = 全拒绝（不压历史、不改字幕）
    accept: list[int] | None = None
    edits: dict[int, str] = Field(default_factory=dict)
    # 内联提案优先；缺省则从磁盘读
    proposal: dict | None = None


def _normalize(kind: str, lang: str) -> tuple[str, str]:
    kind = (kind or "polish").strip().lower()
    if kind not in proposals.KINDS:
        raise HTTPException(status_code=422, detail=f"未知的提案类型：{kind}")
    lang = (lang or "").strip()
    if kind == "translate" and not lang:
        raise HTTPException(status_code=422, detail="翻译提案必须指定目标语种")
    return kind, lang


def _output_dir(request: Request) -> Path:
    return Path(request.app.state.config.output_dir)



def _ai_settings(request: Request) -> dict:
    return settings_store.load_settings(settings_path(request))


def _lexicon_block(texts: list[str], *, settings: dict, session: Session) -> str:
    """本批次命中 → 个人词库提示词块（**只有开关为 `polish` 时**才产出）。

    三件事都在这里收口，别的调用点只拿字符串：

    1. **按需注入**：先 `match_cards()` 只匹配 `term` / `wrong_forms`（上限 30 条），
       没命中就返回空串——绝不把 5000 张卡塞进提示词（撑爆上下文 + 串题材）；
    2. **sensitive 只发听写信息**：`format_prompt_block(sensitive=True)` 只输出
       「错写 → 正确写法」，`meaning` / `preferred_zh` / `examples` 一律不出
       （后者等于把台词内容发出去）；同时记一条 `lexicon_inject blocked_fields=semantic`
       便于事后审计；
    3. **与 glossary 的块分开命名**：标题是「个人词库（仅供参考）」，不是
       「专名词表（必须严格统一）」。混在一起模型会把提示当法条执行。
    """
    if str(settings.get("lexicon_inject") or "off") == "off":
        return ""
    if not texts:
        return ""
    hits = lexicon_store.match_cards(texts).get("items") or []
    if not hits:
        return ""
    # `match_cards` 只回摘要（id / term / matched / count），块需要完整卡片：
    # 按 id 取回本批次命中的那几张，避免再算一次匹配。
    wanted = {str(item.get("id") or "") for item in hits}
    cards = {card.id: card for card in lexicon_store.load_cards()}
    full = [
        {"card": cards[str(item.get("id"))].to_dict(), "count": item.get("count")}
        for item in hits
        if str(item.get("id") or "") in cards
    ]
    if not full:
        return ""
    sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    block = lexicon_store.format_prompt_block(full, sensitive=sensitive)
    log.info(
        "lexicon_inject count=%d sensitive=%s",
        len(full),
        sensitive,
    )
    return block


def _arbitrate_target(settings: dict) -> tuple[str, str, bool]:
    """单句判定实际使用的 base_url / model；任一覆盖字段非空即视为覆盖。"""
    override = bool(
        str(settings.get("ai_arbitrate_base_url") or "").strip()
        or str(settings.get("ai_arbitrate_model") or "").strip()
    )
    base_url = str(
        settings.get("ai_arbitrate_base_url") or settings.get("ai_base_url") or ""
    )
    model = str(settings.get("ai_arbitrate_model") or settings.get("ai_model") or "")
    return base_url, model, override


def _config_payload(settings: dict) -> dict:
    base_url = str(settings.get("ai_base_url") or "")
    arbitrate_url = str(settings.get("ai_arbitrate_base_url") or "")
    arbitrate_model = str(settings.get("ai_arbitrate_model") or "")
    resolved_arbitrate_url = arbitrate_url or base_url
    return {
        "enabled": bool(settings.get("ai_enabled")),
        "base_url": base_url,
        "model": str(settings.get("ai_model") or ""),
        "chunk_cues": int(settings.get("ai_max_chunk_cues") or 0),
        "translate_chunk_cues": int(settings.get("ai_translate_chunk_cues") or 0),
        "context_cues": int(settings.get("ai_context_cues") or 0),
        "arbitrate_base_url": arbitrate_url,
        "arbitrate_model": arbitrate_model,
        "local_context": int(settings.get("ai_local_context") or ai_local_model.DEFAULT_CONTEXT),
        "auto_arbitrate": bool(settings.get("ai_auto_arbitrate")),
        # 本地 OpenAI 兼容服务可以不填 Key；路由据此放行。
        "key_optional": ai_client.is_local_url(base_url),
        "arbitrate_key_optional": ai_client.is_local_url(resolved_arbitrate_url),
        # 只有本机 LM Studio 才显示「本地上下文档位 / 加载重载」。
        "arbitrate_loopback": ai_local_model.is_loopback(resolved_arbitrate_url),
        # 密钥不归服务层管：渲染进程从 safeStorage 解密后按请求头带上（§5.2.1）
        "key_held_by": "renderer",
    }


def _current_texts(session: Session) -> list[str]:
    return [cue.text for cue in session.review_cues]


def _scope_span(total: int, range_from: int | None, range_to: int | None) -> tuple[int, int]:
    """「处理范围」→ 全片 1 基闭区间；两端都缺省 = 整片。非法范围 422。"""
    if total <= 0:
        raise HTTPException(status_code=409, detail="当前没有字幕")
    if range_from is None and range_to is None:
        return (1, total)
    try:
        first = int(range_from if range_from is not None else 1)
        last = int(range_to if range_to is not None else total)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="处理范围不合法") from exc
    first = max(1, first)
    last = min(total, last)
    if first > last:
        raise HTTPException(
            status_code=422, detail=f"处理范围不合法：第 {first}–{last} 条（共 {total} 条）"
        )
    return (first, last)


def _range_text(first: int, last: int, start: int, end: int, total: int) -> str:
    """提示词里的范围说明（润色 / 翻译共用同一口径）。"""
    if (first, last) == (1, total):
        if (start, end) == (1, total):
            return f"全片共 {total} 条。"
        return f"本段第 {start}–{end} 条（全片共 {total} 条）；只输出这些条目。"
    if (start, end) == (first, last):
        return f"本次只处理片段第 {first}–{last} 条（全片共 {total} 条）；只输出这些条目。"
    return (
        f"本次只处理片段第 {first}–{last} 条（全片共 {total} 条）；"
        f"当前分段是其中第 {start}–{end} 条，只输出这些条目。"
    )


def _proposal_span(request_data: dict, total: int) -> tuple[int, int]:
    """提案声明的作用范围（旧提案 = 整片）；越界 → 422。"""
    try:
        return proposals.source_span(request_data, total)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _validate_scoped(
    data: dict, texts: list[str], alt_texts: list[str] | None
) -> tuple[proposals.ProposalCheck, tuple[int, int]]:
    """按提案自己的 ``source.range`` 取出这一段再做校验。

    digest 只绑这一段（模型看到多少就绑定多少），``items`` 的 ``i`` 仍是全片序号，
    所以校验时必须把「全片序号 → 段内文本」一起交给 ``validate_proposal``。
    """
    total = len(texts)
    first, last = _proposal_span(data, total)
    scoped = (first, last) != (1, total)
    check = proposals.validate_proposal(
        data,
        texts[first - 1 : last],
        alt_texts,
        span=(first, last) if scoped else None,
    )
    return check, (first, last)


def _path_for(request: Request, session: Session, kind: str, lang: str) -> Path:
    stem = _media_stem(request, session) or "subtitles"
    return proposals.proposal_path(_output_dir(request), stem, kind, lang)


def _rejected(check: proposals.ProposalCheck) -> JSONResponse:
    """校验失败：`detail` 给一句人话，`errors` 保留结构化清单（前端可逐条指出）。"""
    return JSONResponse(
        status_code=check.status,
        content={
            "detail": "；".join(check.errors) or "提案无效",
            "errors": check.errors,
            "warnings": check.warnings,
            "digest_match": check.digest_match,
        },
    )


@router.get("/api/ai/config")
def get_config(request: Request) -> dict:
    return _config_payload(_ai_settings(request))


@router.patch("/api/ai/config")
def patch_config(payload: AiConfigPatch, request: Request) -> dict:
    patch: dict = {}
    if payload.enabled is not None:
        patch["ai_enabled"] = payload.enabled
    if payload.base_url is not None:
        url = payload.base_url.strip()
        if url:
            if not url.startswith(("http://", "https://")):
                raise HTTPException(status_code=422, detail="Base URL 必须以 http:// 或 https:// 开头")
            patch["ai_base_url"] = url.rstrip("/")
    if payload.model is not None:
        model = payload.model.strip()
        if model:
            patch["ai_model"] = model
    if payload.chunk_cues is not None:
        patch["ai_max_chunk_cues"] = payload.chunk_cues
    if payload.translate_chunk_cues is not None:
        patch["ai_translate_chunk_cues"] = payload.translate_chunk_cues
    if payload.context_cues is not None:
        patch["ai_context_cues"] = payload.context_cues
    if payload.arbitrate_base_url is not None:
        url = payload.arbitrate_base_url.strip()
        if url and not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="判定模型 Base URL 必须以 http:// 或 https:// 开头")
        patch["ai_arbitrate_base_url"] = url.rstrip("/")
    if payload.arbitrate_model is not None:
        patch["ai_arbitrate_model"] = payload.arbitrate_model.strip()
    if payload.local_context is not None:
        if payload.local_context not in ai_local_model.CONTEXT_CHOICES:
            raise HTTPException(
                status_code=422,
                detail=f"本地上下文档位只能是 {', '.join(map(str, ai_local_model.CONTEXT_CHOICES))}",
            )
        patch["ai_local_context"] = payload.local_context
    if payload.auto_arbitrate is not None:
        patch["ai_auto_arbitrate"] = payload.auto_arbitrate
    if not patch:
        raise HTTPException(status_code=422, detail="没有需要更新的字段")

    try:
        settings = settings_store.save_settings(patch, settings_path(request))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"设置写入失败：{exc}") from exc
    return _config_payload(settings)


@router.post("/api/ai/test")
def test_ai(payload: AiTestRequest, request: Request) -> dict:
    """设置页「测试连接」：一次最小往返，不打印任何请求头。"""
    settings = _ai_settings(request)
    key = (request.headers.get("x-ai-key") or "").strip()
    base_url = payload.base_url or str(settings.get("ai_base_url") or "")
    config = ai_client.AiConfig(
        base_url=base_url,
        model=payload.model or str(settings.get("ai_model") or ""),
        api_key=key,
        timeout_s=30.0,
        allow_no_key=ai_client.is_local_url(base_url),
    )
    try:
        return ai_client.test_connection(config)
    except ai_client.AiError as exc:
        # 424：调用方给的东西没问题，是上游不可用（附录 B）
        raise HTTPException(status_code=424, detail=exc.message) from exc


def _local_lm_target(
    settings: dict,
    *,
    base_url: str = "",
    model: str = "",
) -> tuple[str, str]:
    """解析本机 LM Studio 目标地址与模型（请求显式参数优先，否则沿用单句判定目标）。"""
    default_url, default_model, _ = _arbitrate_target(settings)
    resolved_url = (base_url or "").strip() or default_url
    resolved_model = (model or "").strip() or default_model
    return resolved_url, resolved_model


def _media_duration_hint(request: Request, session: Session) -> float | None:
    if not session.media_id:
        return None
    record = request.app.state.media.get(session.media_id)
    if record is None:
        return None
    duration = getattr(record, "duration", None)
    if isinstance(duration, (int, float)) and duration > 0:
        return float(duration)
    return None


_LOCAL_BATCH_INIT_LOCK = threading.Lock()


def _local_batch_runtime(app) -> tuple[threading.Lock, dict]:
    """每个 FastAPI app 实例独立的本地批处理互斥锁与实时进度快照。"""
    lock = getattr(app.state, "_local_batch_lock", None)
    state = getattr(app.state, "_local_batch_state", None)
    if lock is not None and state is not None:
        return lock, state
    with _LOCAL_BATCH_INIT_LOCK:
        lock = getattr(app.state, "_local_batch_lock", None)
        state = getattr(app.state, "_local_batch_state", None)
        if lock is None:
            lock = threading.Lock()
            app.state._local_batch_lock = lock
        if state is None:
            state = {}
            app.state._local_batch_state = state
        return lock, state


def _format_batch_rate(avg_batch_s: float | None, *, unit: str = "批") -> str:
    if not isinstance(avg_batch_s, (int, float)) or avg_batch_s <= 0:
        return ""
    if avg_batch_s < 1.0:
        return f"{1.0 / avg_batch_s:.1f} {unit}/秒"
    return f"{60.0 / avg_batch_s:.1f} {unit}/分"


def active_local_batch(app) -> dict | None:
    """供 `/api/workspace/status` 查询当前是否有本地批处理在运行。"""
    _lock, state = _local_batch_runtime(app)
    current = state.get("active")
    if not isinstance(current, dict):
        return None
    out = dict(current)
    started_at = out.get("started_at")
    if isinstance(started_at, (int, float)):
        out["elapsed_s"] = round(max(0.0, time.time() - started_at), 1)
    out.setdefault("cancelable", out.get("status") == "running")
    return out


def _release_idle_asr(request: Request, reason: str) -> list[str]:
    """进入本地 LM Studio 推理前立即释放处于空闲倒计时的 ASR 权重，减少统一内存换页。"""
    jobs = getattr(request.app.state, "jobs", None)
    idle = getattr(jobs, "idle", None)
    if idle is None or not hasattr(idle, "release_now"):
        return []
    try:
        return list(idle.release_now(reason))
    except Exception:  # noqa: BLE001 - 释放失败不阻断本地模型调用
        return []


def _make_trace_recorder(request: Request, session: Session | None) -> ai_trace.LocalTraceRecorder:
    out_dir = _output_dir(request)
    if not getattr(request.app.state, "_traces_pruned", False):
        request.app.state._traces_pruned = True
        ai_trace.prune_old_traces(out_dir)
    stem = _media_stem(request, session) if session is not None else "session"
    actor = (request.headers.get("x-kikusub-actor") or "gui").strip().lower() or "gui"
    return ai_trace.LocalTraceRecorder(out_dir, media_stem=stem, actor=actor)


def cancel_active_local_batch(app) -> dict:
    """触发当前正在运行的本地短批取消令牌，返回当前进度快照。"""
    _lock, state = _local_batch_runtime(app)
    cancel_ev = state.get("cancel")
    current = active_local_batch(app)
    if cancel_ev is None or current is None:
        return {"cancelled": False, "reason": "no_active_batch", "active": None}
    cancel_ev.set()
    if isinstance(state.get("active"), dict):
        state["active"] = {**state["active"], "status": "cancelling"}
    return {
        "cancelled": True,
        "id": current.get("id"),
        "kind": current.get("kind"),
        "stage": current.get("stage"),
        "done_batches": current.get("done_batches", 0),
        "total_batches": current.get("total_batches", 0),
        "elapsed_s": current.get("elapsed_s", 0.0),
    }


@router.post("/api/ai/local-batch/cancel")
def local_batch_cancel(request: Request) -> dict:
    """协作取消当前正在运行的本地短批任务（会在当前批完成后安全停下并保存已完成批次）。"""
    request.state.diag_op = "local_batch.cancel"
    res = cancel_active_local_batch(request.app)
    request.state.diag_metrics = {"cancelled": bool(res.get("cancelled")), "kind": res.get("kind")}
    return res


@router.get("/api/ai/local-traces")
def list_local_traces(request: Request, limit: int = 30) -> dict:
    """只返回本地 LM Studio 留痕的目录与统计元数据（零台词正文），供用户定位回放页。"""
    return ai_trace.list_trace_sessions(_output_dir(request), limit=limit)


@router.get("/api/ai/local-model/status")
def local_model_status(
    request: Request,
    base_url: str = "",
    model: str = "",
) -> dict:
    """只读探测本机 LM Studio 的模型、context 与视觉能力；远程地址返回 not_local。"""
    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(
        settings, base_url=base_url, model=model
    )
    return ai_local_model.status(resolved_url, resolved_model)


@router.post("/api/ai/local-model/load")
def local_model_load(payload: LocalModelLoadRequest, request: Request) -> dict:
    """按档位卸载并重载本机 LM Studio 模型；加载前先释放空闲 ASR 权重腾出显存。"""
    if payload.context not in ai_local_model.CONTEXT_CHOICES:
        raise HTTPException(
            status_code=422,
            detail=f"本地上下文档位只能是 {', '.join(map(str, ai_local_model.CONTEXT_CHOICES))}",
        )
    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(
        settings, base_url=payload.base_url, model=payload.model
    )
    released_asr = _release_idle_asr(request, "加载本地大模型前让出显存")
    try:
        result = ai_local_model.load(resolved_url, resolved_model, payload.context)
        if released_asr:
            result = {**result, "released_asr": released_asr}
        return result
    except ai_local_model.LocalModelError as exc:
        raise HTTPException(status_code=422, detail=exc.args[0]) from exc


@router.post("/api/ai/local-vision")
def local_vision_check(
    payload: LocalVisionRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """本地全模态脱敏看图：在内存中抽多帧网格图（最长边 ≤768px）直发本机 LM Studio。

    零图片路径外泄、零 base64 回传；``sensitive`` 模式下强制清空自由文本 ``onscreen_text``，
    仅返回经过白名单 Schema 校验的客观结构化结论。
    """
    try:
        question_kind = ai_vision.normalize_question_kind(payload.question_kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    start = float(payload.start)
    end = float(payload.end)
    if end <= start:
        raise HTTPException(
            status_code=422, detail=f"时间区间不合法：{start:.2f}s – {end:.2f}s"
        )

    media = resolve_media_path(request, session)
    if not media:
        raise HTTPException(status_code=409, detail="还没有绑定媒体，先打开一部影片")
    if not Path(media).exists():
        raise HTTPException(status_code=409, detail=f"媒体文件已被移走：{media}")

    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(
        settings, base_url=payload.base_url, model=payload.model
    )
    if not ai_client.is_loopback_url(resolved_url):
        raise HTTPException(
            status_code=403,
            detail="本地视觉分析仅允许本机 LM Studio 地址（127.0.0.1 / localhost），已拦截远程调用",
        )
    config = ai_client.AiConfig(
        base_url=resolved_url,
        model=resolved_model,
        api_key="",
        timeout_s=120.0,
        allow_no_key=True,
    )
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    # 先探测视觉能力，避免对纯文本模型抽帧后盲撞 LM Studio 400
    lm_status = ai_local_model.status(resolved_url, resolved_model)
    if lm_status.get("available") and lm_status.get("vision") is False:
        raise HTTPException(
            status_code=422,
            detail=(
                f"当前本地模型 {resolved_model} 不支持视觉输入（缺少 mmproj 视觉头）。"
                "请换用带 mmproj 的多模态模型，或改走音频 dBFS + VAD + 双引擎降级路径。"
            ),
        )

    _release_idle_asr(request, "本地视觉分析前让出显存")

    if payload.ensure_context:
        try:
            if lm_status.get("available") and not lm_status.get("loaded"):
                ai_local_model.load(resolved_url, resolved_model, ai_local_model.DEFAULT_CONTEXT)
        except ai_local_model.LocalModelError as exc:
            raise HTTPException(status_code=424, detail=exc.args[0]) from exc

    frames_count = ai_vision.clamp_frames(payload.frames)
    max_edge = ai_vision.clamp_max_edge(payload.max_width)
    duration = _media_duration_hint(request, session)

    started = time.perf_counter()
    try:
        timestamps, (cols, rows), jpegs = evidence_frames.extract_range_frames(
            media,
            start=start,
            end=end,
            count=frames_count,
            grid=True,
            max_width=max_edge,
            duration=duration,
        )
    except evidence_frames.FrameExtractTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except evidence_frames.FrameExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    range_tc = f"{format_clock(start)}–{format_clock(end)}"
    recorder = _make_trace_recorder(request, session)
    try:
        result = ai_vision.analyze_frames(
            config,
            jpegs,
            question_kind=question_kind,
            start=start,
            end=end,
            frame_count=len(timestamps),
            timestamps=timestamps,
            sensitive=is_sensitive,
            allow_remote=False,
            max_edge=max_edge,
            on_exchange=recorder.make_hook(
                kind="vision",
                extra={"range_tc": range_tc, "question_kind": question_kind},
            ),
        )
    except ai_client.AiError as exc:
        raise HTTPException(
            status_code=403 if exc.status == 403 else 502,
            detail=exc.message,
        ) from exc
    except ai_vision.VisionParseError as exc:
        raise HTTPException(status_code=502, detail=f"视觉模型返回格式不正确：{exc}") from exc

    note_actor_activity(
        request,
        session,
        f"本地视觉分析 {range_tc}（{question_kind}）",
        focus_time=start,
    )
    session.record_attempt(
        "vision",
        start,
        end,
        f"local_vision ({question_kind}, speech_likely={result.get('speech_likely')})",
        {"question_kind": question_kind, "speech_likely": result.get("speech_likely")},
    )
    request.state.diag_op = "local_vision"
    request.state.diag_params = {"range_tc": range_tc, "frames": len(timestamps), "question_kind": question_kind}
    request.state.diag_metrics = {
        "mouth_moving": result.get("mouth_moving"),
        "speech_likely": result.get("speech_likely"),
        "confidence": result.get("confidence"),
    }
    return {
        **result,
        "ocr_recommended": ai_vision.should_recommend_ocr(result),
        "question_kind": question_kind,
        "start": round(start, 3),
        "end": round(end, 3),
        "start_tc": format_clock(start),
        "end_tc": format_clock(end),
        "range_tc": range_tc,
        "frames": len(timestamps),
        "timestamps": timestamps,
        "grid": {"cols": cols, "rows": rows},
        "sensitive": is_sensitive,
        "model": config.model,
        "trace_html": str(recorder.html_path),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


@router.post("/api/ai/local-vision/ocr")
def local_vision_ocr(
    payload: LocalVisionOcrRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """本地视觉画面文字（On-Screen Text）定位、高清 OCR 与可选安全入轨。

    全程仅限本机 LM Studio（127.0.0.1 / localhost）闭环执行：
    - Stage 1 帧差切出静态文字卡平台（动态画面自动回退单趟加密网格定位）；
    - Stage 2 抽无水印 1280px 代表帧执行专职 OCR 并过滤台标/水印/背景杂字；
    - ``apply=True`` 时以单步统一历史栈安全插入 ``session.review_cues``（不覆盖已有口语、
      保持译文轨索引对齐），并联动将区间内待核视觉/静音人耳交接标为 ``resolved``；
    - ``sensitive`` 模式下响应严格脱敏，零正文、零图片路径、零 base64 外泄。
    """
    start = float(payload.start)
    end = float(payload.end)
    if end <= start:
        raise HTTPException(
            status_code=422, detail=f"时间区间不合法：{start:.2f}s – {end:.2f}s"
        )
    if end - start > visual_ocr.HARD_MAX_RANGE_S:
        raise HTTPException(
            status_code=422,
            detail=(
                f"单次视觉画面文字提取区间过长（{end - start:.1f}s > "
                f"{visual_ocr.HARD_MAX_RANGE_S:.0f}s），请分段执行"
            ),
        )

    media = resolve_media_path(request, session)
    if not media:
        raise HTTPException(status_code=409, detail="还没有绑定媒体，先打开一部影片")
    if not Path(media).exists():
        raise HTTPException(status_code=409, detail=f"媒体文件已被移走：{media}")

    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(
        settings, base_url=payload.base_url, model=payload.model
    )
    if not ai_client.is_loopback_url(resolved_url):
        raise HTTPException(
            status_code=403,
            detail="本地视觉文字提取仅允许本机 LM Studio 地址（127.0.0.1 / localhost），已拦截远程调用",
        )
    config = ai_client.AiConfig(
        base_url=resolved_url,
        model=resolved_model,
        api_key="",
        timeout_s=120.0,
        allow_no_key=True,
    )
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    lm_status = ai_local_model.status(resolved_url, resolved_model)
    if lm_status.get("available") and lm_status.get("vision") is False:
        raise HTTPException(
            status_code=422,
            detail=(
                f"当前本地模型 {resolved_model} 不支持视觉输入（缺少 mmproj 视觉头）。"
                "请换用带 mmproj 的多模态模型后再提取画面文字。"
            ),
        )

    _release_idle_asr(request, "本地视觉文字提取前让出显存")

    if payload.ensure_context:
        try:
            if lm_status.get("available") and not lm_status.get("loaded"):
                ai_local_model.load(resolved_url, resolved_model, ai_local_model.DEFAULT_CONTEXT)
        except ai_local_model.LocalModelError as exc:
            raise HTTPException(status_code=424, detail=exc.args[0]) from exc

    duration = _media_duration_hint(request, session)
    range_tc = f"{format_clock(start)}–{format_clock(end)}"
    recorder = _make_trace_recorder(request, session)
    started = time.perf_counter()

    try:
        ocr_out = visual_ocr.extract_onscreen_text_segments(
            config,
            media,
            start=start,
            end=end,
            existing_cues=list(session.review_cues),
            duration=duration,
            step_s=float(payload.step_s),
            max_vlm_calls=int(payload.max_vlm_calls),
            max_edge=int(payload.max_edge),
            prefix=str(payload.prefix or ""),
            allow_remote=False,
            text_frames_hint=payload.text_frames_hint,
            hint_timestamps=payload.hint_timestamps,
            on_exchange=recorder.make_hook(
                kind="vision_ocr",
                extra={"range_tc": range_tc},
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except evidence_frames.FrameExtractTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except evidence_frames.FrameExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ai_client.AiError as exc:
        raise HTTPException(
            status_code=403 if exc.status == 403 else 502,
            detail=exc.message,
        ) from exc
    except ai_vision.VisionParseError as exc:
        raise HTTPException(status_code=502, detail=f"视觉 OCR 模型返回格式不正确：{exc}") from exc

    raw_segments: list[dict] = list(ocr_out.get("segments") or [])
    applied = False
    inserted_count = 0
    inserted_indices: dict[int, int] = {}
    handoff_resolved_ids: list[str] = []

    if payload.apply and raw_segments:
        existing = list(session.review_cues)
        tagged: list[tuple[SubtitleCue, int | None]] = [(cue, None) for cue in existing]
        for seg_idx, seg in enumerate(raw_segments):
            tagged.append(
                (
                    SubtitleCue(
                        start=float(seg["start"]),
                        end=float(seg["end"]),
                        text=str(seg["text"]),
                    ),
                    seg_idx,
                )
            )
        tagged.sort(key=lambda pair: (float(pair[0].start), float(pair[0].end)))
        merged_cues = [pair[0] for pair in tagged]
        for pos, (_cue, seg_idx) in enumerate(tagged, start=1):
            if seg_idx is not None:
                inserted_indices[seg_idx] = pos
        session.replace_review(
            merged_cues,
            label=f"视觉提取画面文字 {range_tc}（{len(raw_segments)} 条）",
            keep_translations=True,
        )
        applied = True
        inserted_count = len(raw_segments)

        if payload.resolve_handoff:
            out_dir = Path(getattr(request.app.state.config, "output_dir", "."))
            resolved_items, _all_items = handoff_store.resolve_handoffs_in_range(
                out_dir,
                media,
                start=start,
                end=end,
                resolution=f"已视觉提取画面文字（{inserted_count} 条）",
                only_visual_or_silent=True,
                target_id=payload.handoff_id,
            )
            if resolved_items:
                handoff_resolved_ids = [item.id for item in resolved_items]
                session.bump("qa")

    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    formatted_segments: list[dict] = []
    for seg_idx, seg in enumerate(raw_segments):
        s0 = round(float(seg["start"]), 3)
        s1 = round(float(seg["end"]), 3)
        enriched = {
            **seg,
            "start": s0,
            "end": s1,
            "start_tc": format_clock(s0),
            "end_tc": format_clock(s1),
            "range_tc": f"{format_clock(s0)}–{format_clock(s1)}",
            "applied": applied,
            "cue_index": inserted_indices.get(seg_idx),
        }
        if is_sensitive:
            formatted_segments.append(ai_vision.redact_ocr_segment(enriched))
        else:
            formatted_segments.append(enriched)

    action_label = (
        f"视觉提取画面文字 {range_tc}（入轨 {inserted_count} 条）"
        if applied
        else f"视觉探测画面文字 {range_tc}（发现 {len(raw_segments)} 条）"
    )
    note_actor_activity(request, session, action_label, focus_time=start)
    session.record_attempt(
        "vision_ocr",
        start,
        end,
        f"local_vision_ocr (mode={ocr_out.get('mode')}, found={len(raw_segments)}, applied={applied})",
        {
            "mode": ocr_out.get("mode"),
            "found": len(raw_segments),
            "inserted": inserted_count,
            "applied": applied,
        },
    )
    request.state.diag_op = "local_vision_ocr"
    request.state.diag_params = {
        "range_tc": range_tc,
        "apply": bool(payload.apply),
        "max_vlm_calls": int(payload.max_vlm_calls),
    }
    request.state.diag_metrics = {
        "mode": ocr_out.get("mode"),
        "found": len(raw_segments),
        "inserted": inserted_count,
        "vlm_calls": ocr_out.get("vlm_calls", 0),
        "skipped_collisions": ocr_out.get("skipped_collisions", 0),
        "handoff_resolved": len(handoff_resolved_ids),
    }
    return {
        "start": round(start, 3),
        "end": round(end, 3),
        "start_tc": format_clock(start),
        "end_tc": format_clock(end),
        "range_tc": range_tc,
        "mode": ocr_out.get("mode"),
        "thumbnails_sampled": ocr_out.get("thumbnails_sampled", 0),
        "candidates_detected": ocr_out.get("candidates_detected", 0),
        "candidates_checked": ocr_out.get("candidates_checked", 0),
        "vlm_calls": ocr_out.get("vlm_calls", 0),
        "skipped_collisions": ocr_out.get("skipped_collisions", 0),
        "found": len(raw_segments),
        "inserted": inserted_count,
        "applied": applied,
        "handoff_resolved": len(handoff_resolved_ids),
        "handoff_resolved_ids": handoff_resolved_ids,
        "segments": formatted_segments,
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
        "model": config.model,
        "trace_html": str(recorder.html_path),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "cue_count": len(session.review_cues),
    }


def _aligned_b_refs(cues: list[SubtitleCue], alt_cues: list[SubtitleCue] | None) -> dict[int, str]:
    """把第二版 B 按时间重叠映射到 A 的 1 基条号，供本地短批参考。

    只采纳与当前 A 重叠覆盖率 >= 0.25 或 B 轨中点落入 A 轨区间的条目，
    杜绝上一句 B 轨擦边 0.1–0.2s 渗入下一句仲裁。
    """
    if not cues or not alt_cues:
        return {}
    out: dict[int, str] = {}
    for idx, cue in enumerate(cues, start=1):
        cue_dur = max(0.001, float(cue.end) - float(cue.start))
        hits: list[str] = []
        for b in alt_cues:
            text = b.text.strip()
            if not text:
                continue
            overlap = min(float(cue.end), float(b.end)) - max(float(cue.start), float(b.start))
            if overlap <= 0.0:
                continue
            b_dur = max(0.001, float(b.end) - float(b.start))
            coverage = overlap / max(0.001, min(cue_dur, b_dur))
            b_mid = 0.5 * (float(b.start) + float(b.end))
            mid_in_a = float(cue.start) <= b_mid <= float(cue.end)
            if coverage >= 0.25 or mid_in_a:
                hits.append(text)
        if hits:
            out[idx] = " ".join(hits)
    return out


@router.post("/api/ai/local-batch")
def local_batch_run(
    payload: LocalBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """本地无审查短批处理引擎：自动选档（2048/4096/8192）+ 单次重载 + 零 Agent 历史。

    ``sensitive`` 模式下强制仅连接本机 loopback，且响应体绝不回传台词明文。
    """
    try:
        kind = ai_local_batch.normalize_kind(payload.kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if payload.context is not None and payload.context not in ai_local_model.CONTEXT_CHOICES:
        raise HTTPException(
            status_code=422,
            detail=f"本地上下文档位只能是 {', '.join(map(str, ai_local_model.CONTEXT_CHOICES))}",
        )

    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕")

    total = len(cues)
    explicit_index_range = (
        payload.from_index is not None and (int(payload.from_index) > 1 or payload.to_index is not None)
    ) or (payload.to_index is not None)
    resolved_scope = resolve_scope(
        session,
        request=request,
        chapter=payload.chapter or None,
        from_time=payload.from_time,
        to_time=payload.to_time,
        from_index=payload.from_index if explicit_index_range else None,
        to_index=payload.to_index if explicit_index_range else None,
        all_scopes=payload.all_scopes,
        use_active_scope=True,
    )

    if resolved_scope is not None and resolved_scope.get("cue_count", 0) == 0:
        raise HTTPException(
            status_code=409,
            detail=f"作用域「{resolved_scope.get('label') or resolved_scope.get('range_tc')}」内暂无字幕",
        )

    if resolved_scope is not None and resolved_scope.get("cue_from") is not None and resolved_scope.get("cue_to") is not None:
        first, last = int(resolved_scope["cue_from"]), int(resolved_scope["cue_to"])
    else:
        first, last = _scope_span(total, payload.from_index or 1, payload.to_index)

    # 护栏 0：arbitrate 指定条号时，不允许越界改到 active_scope 之外的章节
    if (
        kind == "arbitrate"
        and payload.indices
        and resolved_scope is not None
        and not payload.all_scopes
        and not payload.force_overwrite
        and resolved_scope.get("cue_from") is not None
        and resolved_scope.get("cue_to") is not None
    ):
        s_lo, s_hi = int(resolved_scope["cue_from"]), int(resolved_scope["cue_to"])
        outside = [int(i) for i in payload.indices if not (s_lo <= int(i) <= s_hi)]
        if outside:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"仲裁条号 {outside[:8]} 超出当前作用域「{resolved_scope.get('label')}」"
                    f"（#{s_lo}–#{s_hi}）；请改用 --all 或 --force-overwrite 放行。"
                ),
            )

    # 护栏 1：翻译防误覆硬护栏（已有有效译文 + 同时存在待译条目时拦截全量覆盖）
    if (
        kind == "translate"
        and not payload.only_missing
        and not payload.only_stale
        and not payload.indices
        and not payload.force_overwrite
    ):
        dst_lang = (payload.dst_lang or "").strip()
        existing_track = session.translations.get(dst_lang) if dst_lang else None
        if existing_track is not None and len(existing_track.texts) == total:
            valid_count = 0
            missing_indices: list[int] = []
            for idx in range(first, last + 1):
                pos = idx - 1
                tr = (existing_track.texts[pos] or "").strip()
                if not tr:
                    missing_indices.append(idx)
                else:
                    base_t = existing_track.base[pos] if pos < len(existing_track.base) else ""
                    if base_t == cues[pos].text:
                        valid_count += 1
            if valid_count > 0 and missing_indices:
                ch_hint = ""
                first_miss = cues[missing_indices[0] - 1]
                hit_ch = chapter_store.chapter_for_interval(
                    session.chapters, first_miss.start, first_miss.end, media_duration(request, session)
                )
                if hit_ch and hit_ch.get("title"):
                    ch_hint = f'--chapter "{hit_ch["title"]}" / '
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"检测到范围内已有 {valid_count} 条有效译文、{len(missing_indices)} 条待译"
                        f"（#{missing_indices[0]}–#{missing_indices[-1]}）；已拦截全量覆盖。"
                        f"请使用 {ch_hint}--from {missing_indices[0]} / --only-missing --only-stale，或显式传 --force-overwrite。"
                    ),
                )

    # 护栏 2：跨章润色防误覆（未传范围且跨越多章、且已有前序章节存在完整译文轨时拦截）
    if (
        kind == "polish"
        and not payload.force_overwrite
        and not payload.indices
        and not payload.from_anomalies
        and resolved_scope is None
        and first == 1
        and last == total
        and session.translations
    ):
        duration = media_duration(request, session)
        laid = chapter_store.layout_chapters(session.chapters, duration, pad_start=False)
        if len(laid) >= 2:
            primary_lang = "zh-Hans" if "zh-Hans" in session.translations else next(iter(session.translations))
            tr_track = session.translations[primary_lang]
            if len(tr_track.texts) == total:
                done_chapters: list[tuple[str, int]] = []
                pending_chapters: list[tuple[str, int]] = []
                for ch in laid:
                    ch_indices = [
                        pos
                        for pos, cue in enumerate(cues, start=1)
                        if float(cue.end) > ch.start and float(cue.start) < ch.end
                    ]
                    if not ch_indices:
                        continue
                    valid_in_ch = sum(
                        1
                        for pos in ch_indices
                        if (tr_track.texts[pos - 1] or "").strip()
                        and (tr_track.base[pos - 1] if pos - 1 < len(tr_track.base) else "") == cues[pos - 1].text
                    )
                    if valid_in_ch >= max(1, int(len(ch_indices) * 0.8)):
                        done_chapters.append((ch.title, valid_in_ch))
                    else:
                        pending_chapters.append((ch.title, ch_indices[0]))
                if done_chapters and pending_chapters:
                    done_title, done_cnt = done_chapters[0]
                    target_title, suggest_from = pending_chapters[0]
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"检测到未限定范围的润色跨越多个章节（其中「{done_title}」已有 {done_cnt} 条有效译文，"
                            f"全量重润色会导致前序章节译文过期 stale）。"
                            f"请使用 --chapter \"{target_title}\" / --from {suggest_from} 限定当前章节，或显式传 --force-overwrite。"
                        ),
                    )

    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(
        settings, base_url=payload.base_url, model=payload.model
    )
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    if (is_sensitive or not payload.allow_remote) and not ai_client.is_loopback_url(resolved_url):
        raise HTTPException(
            status_code=403,
            detail="本地短批引擎仅允许本机 LM Studio 地址（127.0.0.1 / localhost），已拦截远程调用",
        )

    config = ai_client.AiConfig(
        base_url=resolved_url,
        model=resolved_model,
        api_key="",
        timeout_s=180.0,
        allow_no_key=True,
    )
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    batch_lock, batch_state = _local_batch_runtime(request.app)
    if not batch_lock.acquire(blocking=False):
        cur = active_local_batch(request.app) or {}
        stage_desc = cur.get("stage") or cur.get("kind") or "local-batch"
        elapsed_s = cur.get("elapsed_s")
        elapsed_note = f"，已运行 {elapsed_s:.0f}s" if isinstance(elapsed_s, (int, float)) else ""
        raise HTTPException(
            status_code=409,
            detail=(
                f"已有本地批处理任务正在进行中（{stage_desc}{elapsed_note}），"
                "请等待其完成或用 kikusub status --json 查看进度，切勿重复并发启动。"
            ),
        )

    cancel_ev = threading.Event()
    batch_id = f"lb-{uuid.uuid4().hex[:8]}"
    recorder = _make_trace_recorder(request, session)
    session.last_trace_html = str(recorder.html_path)
    trace_hook = recorder.make_hook(kind=kind)

    raw_scope_label = str((resolved_scope or {}).get("label") or "").strip()
    range_tag = f"#{first}–#{last}"
    if raw_scope_label and raw_scope_label != range_tag:
        scope_display = f"{raw_scope_label} ({range_tag})"
    else:
        scope_display = raw_scope_label or range_tag
    batch_stage_name = (
        "translate"
        if kind == "translate"
        else ("scan" if kind == "anomaly_scan" else ("structure" if kind == "structure" else "polish"))
    )
    unit_label = "条" if kind == "arbitrate" else ("窗" if kind == "structure" else "批")
    recent_durations: deque[float] = deque(maxlen=6)

    batch_state["cancel"] = cancel_ev
    batch_state["active"] = {
        "id": batch_id,
        "kind": f"local_{kind}",
        "status": "running",
        "percent": 0,
        "stage": f"准备本地 {kind}…",
        "started_at": time.time(),
        "elapsed_s": 0.0,
        "eta_s": None,
        "rate_label": "",
        "scope_label": scope_display,
        "model": config.model,
        "context_length": payload.context,
        "cancelable": True,
        "done_batches": 0,
        "total_batches": 0,
        "current_range": range_tag,
        "total_items": len(payload.indices) if payload.indices else max(0, last - first + 1),
        "done_items": 0,
        "changed_so_far": 0,
        "split_recoveries": 0,
        "last_batch_s": None,
        "avg_batch_s": None,
        "trace_html": str(recorder.html_path),
    }

    def _on_progress(done: int, total_batches: int, stage: str) -> None:
        pct = int(round((done / max(1, total_batches)) * 100)) if total_batches > 0 else 0
        batch_state["active"] = {
            **batch_state.get("active", {}),
            "percent": min(99, max(0, pct)),
            "stage": stage,
            "done_batches": done,
            "total_batches": total_batches,
        }
        note_actor_activity(
            request,
            session,
            stage,
            category="local_llm",
            stage=batch_stage_name,
            scope_label=raw_scope_label or scope_display,
            replace_key=f"local_batch:{batch_id}",
        )

    def _on_metrics(meta: dict) -> None:
        cur = dict(batch_state.get("active") or {})
        if not cur:
            return
        done_b = int(meta.get("done_batches", cur.get("done_batches", 0)) or 0)
        total_b = int(meta.get("total_batches", cur.get("total_batches", 0)) or 0)
        last_s = meta.get("last_batch_s")
        if isinstance(last_s, (int, float)) and last_s > 0:
            recent_durations.append(float(last_s))
            cur["last_batch_s"] = round(float(last_s), 2)
        if recent_durations:
            avg_s = sum(recent_durations) / len(recent_durations)
            cur["avg_batch_s"] = round(avg_s, 2)
            remaining = max(0, total_b - done_b)
            cur["eta_s"] = round(avg_s * remaining, 1) if remaining > 0 else 0.0
            cur["rate_label"] = _format_batch_rate(avg_s, unit=unit_label)
        pct = int(round((done_b / max(1, total_b)) * 100)) if total_b > 0 else cur.get("percent", 0)
        cur.update(
            {
                "percent": min(99, max(0, pct)),
                "done_batches": done_b,
                "total_batches": total_b,
                "current_range": str(meta.get("current_range") or cur.get("current_range") or ""),
                "total_items": int(meta.get("total_items", cur.get("total_items", 0)) or 0),
                "done_items": int(meta.get("done_items", cur.get("done_items", 0)) or 0),
                "changed_so_far": int(meta.get("changed_so_far", cur.get("changed_so_far", 0)) or 0),
                "split_recoveries": int(meta.get("split_recoveries", cur.get("split_recoveries", 0)) or 0),
            }
        )
        if meta.get("context_length"):
            cur["context_length"] = int(meta["context_length"])
        if meta.get("stage"):
            cur["stage"] = str(meta["stage"])
        batch_state["active"] = cur

    request.state.diag_op = f"local_batch.{kind}"
    request.state.diag_params = {
        "from": first,
        "to": last,
        "scope_label": (resolved_scope or {}).get("label", ""),
        "batch_size": payload.batch_size,
        "context": payload.context,
        "dual": bool(payload.dual),
        "apply": bool(payload.auto_apply),
        "only_missing": bool(payload.only_missing),
        "only_stale": bool(payload.only_stale),
        "from_anomalies": bool(payload.from_anomalies),
        "indices_count": len(payload.indices or []),
        "incremental": bool(payload.indices or payload.only_missing or payload.only_stale or payload.from_anomalies),
    }

    try:
        _release_idle_asr(request, f"本地短批 {kind} 前让出显存")
        result = _execute_local_batch(
            payload=payload,
            kind=kind,
            request=request,
            session=session,
            config=config,
            is_sensitive=is_sensitive,
            recorder=recorder,
            trace_hook=trace_hook,
            on_progress=_on_progress,
            on_metrics=_on_metrics,
            cancel_ev=cancel_ev,
            resolved_first=first,
            resolved_last=last,
            resolved_scope=resolved_scope,
            replace_key=f"local_batch:{batch_id}",
        )
        request.state.diag_metrics = {
            "batch_count": result.get("batch_count", 0),
            "completed_batches": result.get("completed_batches", result.get("batch_count", 0)),
            "total_items": result.get("total_items", 0),
            "changed": result.get("changed", 0),
            "rejected_hallucinations": result.get("rejected_hallucinations", 0),
            "rejected_neighbor_dup": result.get("rejected_neighbor_dup", 0),
            "applied": bool(result.get("applied")),
            "cancelled": bool(result.get("cancelled")),
            "skipped": bool(result.get("skipped")),
            "reloaded": bool(result.get("reloaded")),
            "context_length": result.get("context_length"),
        }
        return result
    finally:
        batch_state.pop("active", None)
        batch_state.pop("cancel", None)
        batch_lock.release()


def _execute_local_batch(
    *,
    payload: LocalBatchRequest,
    kind: str,
    request: Request,
    session: Session,
    config: ai_client.AiConfig,
    is_sensitive: bool,
    recorder: ai_trace.LocalTraceRecorder,
    trace_hook,
    on_progress,
    on_metrics=None,
    cancel_ev: threading.Event | None = None,
    resolved_first: int = 1,
    resolved_last: int | None = None,
    resolved_scope: dict | None = None,
    replace_key: str = "",
) -> dict:
    cues = session.review_cues
    all_texts = [cue.text for cue in cues]
    total = len(all_texts)
    alt_cues = list(session.alt_review.cues) if session.alt_review else None
    b_refs = _aligned_b_refs(cues, alt_cues) if (payload.dual or kind == "arbitrate") and alt_cues else None

    glossary_entries = [
        entry.to_dict()
        for entry in glossary_store.load_glossary(
            _output_dir(request),
            session.media_path,
        )
    ]

    started = time.perf_counter()

    allow_partial = bool(payload.save_partial_on_cancel)

    if kind == "arbitrate":
        if payload.indices:
            target_indices: list[int] = []
            for raw_i in payload.indices:
                idx = int(raw_i)
                if not 1 <= idx <= total:
                    raise HTTPException(
                        status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）"
                    )
                if idx not in target_indices:
                    target_indices.append(idx)
        else:
            first = resolved_first
            last = resolved_last if resolved_last is not None else total
            target_indices = list(range(first, last + 1))

        try:
            items, warnings, stats = ai_local_batch.run_local_arbitrate(
                all_texts,
                target_indices,
                config,
                lang=(payload.lang or "ja").strip(),
                b_refs=b_refs,
                hint=(payload.hint or "").strip(),
                context=payload.context,
                cancel=cancel_ev,
                allow_partial=allow_partial,
                on_exchange=trace_hook,
                on_progress=on_progress,
                on_metrics=on_metrics,
            )
        except ai_client.AiCancelled:
            return {
                "kind": "arbitrate",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "applied": False,
                "cancelled": True,
                "completed_batches": 0,
                "batch_count": len(target_indices),
                "total_items": 0,
                "changed": 0,
                "changed_indices": [],
                "items": [],
                "warnings": ["本地仲裁在完成任何条目之前已取消"],
                "trace_html": str(recorder.html_path),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
        except ai_client.AiError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc

        applied = False
        if payload.auto_apply and stats["changed"] > 0:
            updates = {row["i"] - 1: row["after"] for row in items if row["changed"]}
            new_cues = [
                SubtitleCue(start=c.start, end=c.end, text=updates.get(pos, c.text))
                for pos, c in enumerate(cues)
            ]
            cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
            apply_label = (
                (payload.checkpoint_label or "").strip()[:120]
                or f"本地 AI 仲裁（{len(updates)} 处{cancel_tag}）"
            )
            session.replace_review(new_cues, label=apply_label)
            note_actor_activity(
                request,
                session,
                apply_label,
                focus_index=target_indices[0] - 1,
                focus_time=cues[target_indices[0] - 1].start,
            )
            applied = True

        out_items = [
            {
                "i": row["i"],
                "changed": row["changed"],
                "char_count_before": len(row["before"]),
                "char_count_after": len(row["after"]),
                **(
                    {"rejected_reason": row["rejected_reason"]}
                    if row.get("rejected_reason")
                    else {}
                ),
            }
            if is_sensitive
            else row
            for row in items
        ]
        return {
            "kind": "arbitrate",
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "scope": resolved_scope,
            "applied": applied,
            "warnings": warnings,
            "trace_html": str(recorder.html_path),
            "items": out_items,
            **stats,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    # polish / translate / anomaly_scan 均按范围切片
    first = resolved_first
    last = resolved_last if resolved_last is not None else total
    cue_span = None if (first, last) == (1, total) else (first, last)
    scope_texts = all_texts[first - 1 : last]
    prior_context = all_texts[max(0, first - 1 - ai_local_batch.ROLLING_CONTEXT_CUES) : first - 1]
    following_context = all_texts[last : last + 1]

    if kind == "anomaly_scan":
        try:
            anomalies, warnings, stats = ai_local_batch.run_local_anomaly_scan(
                scope_texts,
                config,
                batch_size=payload.batch_size,
                context=payload.context,
                cue_span=cue_span,
                prior_context=prior_context,
                cancel=cancel_ev,
                allow_partial=allow_partial,
                on_exchange=trace_hook,
                on_progress=on_progress,
                on_metrics=on_metrics,
            )
        except ai_client.AiCancelled:
            return {
                "kind": "anomaly_scan",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "range": {"from": first, "to": last},
                "scope": resolved_scope,
                "anomalies": [],
                "anomaly_indices": [],
                "cancelled": True,
                "completed_batches": 0,
                "warnings": ["本地异常巡检已取消"],
                "trace_html": str(recorder.html_path),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
        except ai_client.AiError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc
        anomaly_indices = [int(a["i"]) for a in anomalies]
        # 在会话上缓存零正文异常索引，供 status 读取与 polish --from-anomalies 复用（避免重复跑巡检）
        session._last_anomaly_scan = {
            "revision": session.workspace_revision,
            "range": {"from": first, "to": last},
            "count": len(anomalies),
            "indices": anomaly_indices,
            "anomalies": anomalies,
            "updated_at": round(time.time(), 3),
        }
        note_actor_activity(
            request,
            session,
            f"本地短批异常巡检（第 {first}–{last} 条，检出 {len(anomalies)} 处）",
            focus_index=first - 1,
        )
        return {
            "kind": "anomaly_scan",
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "range": {"from": first, "to": last},
            "scope": resolved_scope,
            "total_anomalies": len(anomalies),
            "anomaly_indices": anomaly_indices,
            "anomalies": anomalies,
            "warnings": warnings,
            "trace_html": str(recorder.html_path),
            **stats,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    if kind == "structure":
        scope_cues = cues[first - 1 : last]
        # 只把「本范围内已有非空译文」的语种纳入译文条数保护；其它章节的译文由 replace_range 自动平移保留
        scope_translation_langs = [
            lang_key
            for lang_key, track in session.translations.items()
            if any(
                str(track.texts[pos] or "").strip()
                for pos in range(first - 1, min(last, len(track.texts)))
            )
        ]
        if payload.force_overwrite:
            scope_translation_langs = []
        try:
            struct_res, warnings, stats = ai_local_batch.run_local_structure(
                scope_cues,
                config,
                lang=(payload.lang or "ja").strip(),
                batch_size=payload.batch_size,
                context=payload.context,
                cue_span=cue_span,
                prior_context=prior_context,
                following_context=following_context,
                scan_all=bool(payload.scan_all),
                translation_langs=scope_translation_langs,
                cancel=cancel_ev,
                allow_partial=allow_partial,
                on_exchange=trace_hook,
                on_progress=on_progress,
                on_metrics=on_metrics,
            )
        except ai_client.AiCancelled:
            return {
                "kind": "structure",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "range": {"from": first, "to": last},
                "scope": resolved_scope,
                "applied": False,
                "cancelled": True,
                "completed_batches": 0,
                "batch_count": 0,
                "total_items": 0,
                "changed": 0,
                "ops_count": 0,
                "ops": [],
                "warnings": ["本地结构整理已取消"],
                "trace_html": str(recorder.html_path),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
        except ai_client.AiError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc

        if struct_res.get("skipped"):
            return {
                "kind": "structure",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "range": {"from": first, "to": last},
                "scope": resolved_scope,
                "skipped": True,
                "reason": struct_res.get("reason") or "no_structure_issues",
                "applied": False,
                "input_count": len(scope_cues),
                "output_count": len(scope_cues),
                "ops": [],
                "heuristics": struct_res.get("heuristics"),
                "warnings": warnings,
                "trace_html": str(recorder.html_path),
                **stats,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }

        global_ops = list(struct_res.get("global_ops") or [])
        new_scope_cues = list(struct_res.get("new_scope_cues") or scope_cues)
        proposal_path_str: str | None = None
        if payload.save_proposal and global_ops and not payload.auto_apply:
            dest = ai_structure.structure_path(
                _output_dir(request), _media_stem(request, session) or "subtitles"
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            prop_data = ai_structure.build_proposal(cues, global_ops, revision=uuid.uuid4().hex)
            write_text_atomic(dest, ai_structure.dump_proposal(prop_data))
            proposal_path_str = str(dest)
            session.bump()

        applied = False
        applied_info: dict | None = None
        if payload.auto_apply and global_ops:
            cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
            apply_label = (
                payload.checkpoint_label.strip()[:120]
                if (payload.checkpoint_label or "").strip()
                else f"本地结构整理（第 {first}–{last} 条，{len(global_ops)} 项{cancel_tag}）"
            )
            applied_info = session.replace_range(
                first,
                last,
                new_scope_cues,
                label=apply_label,
            )
            applied = bool(applied_info.get("changed"))
            if applied:
                note_actor_activity(
                    request,
                    session,
                    apply_label,
                    category="local_llm",
                    stage="structure",
                    delta=f"{len(scope_cues)}→{len(new_scope_cues)} 条",
                    replace_key=replace_key,
                    focus_index=first - 1,
                    focus_time=cues[first - 1].start,
                )

        raw_summaries = list(struct_res.get("op_summaries") or [])
        out_ops = [
            {
                "id": item["id"],
                "op": item["op"],
                "index_label": item["index_label"],
                "from_index": item["from_index"],
                "to_index": item["to_index"],
                "i": item["i"],
                "char_count_before": item["char_count_before"],
                "char_count_after": item["char_count_after"],
            }
            if is_sensitive
            else item
            for item in raw_summaries
        ]
        return {
            "kind": "structure",
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "range": {"from": first, "to": last},
            "scope": resolved_scope,
            "proposal_path": proposal_path_str,
            "applied": applied,
            "input_count": len(scope_cues),
            "output_count": len(new_scope_cues),
            "total_cues_after": len(session.review_cues),
            "shifted_translations": (applied_info or {}).get("shifted_translations", []),
            "ops": out_ops,
            "heuristics": struct_res.get("heuristics"),
            "warnings": warnings,
            "trace_html": str(recorder.html_path),
            **stats,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    if kind == "polish":
        polish_targets: list[int] | None = None
        if payload.indices:
            polish_targets = []
            for raw_i in payload.indices:
                idx = int(raw_i)
                if not 1 <= idx <= total:
                    raise HTTPException(
                        status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）"
                    )
                if first <= idx <= last and idx not in polish_targets:
                    polish_targets.append(idx)
        elif payload.from_anomalies:
            cached = getattr(session, "_last_anomaly_scan", None)
            if not isinstance(cached, dict) or not cached.get("indices"):
                return {
                    "kind": "polish",
                    "sensitive": is_sensitive,
                    "redacted": is_sensitive,
                    "model": config.model,
                    "range": {"from": first, "to": last},
                    "scope": resolved_scope,
                    "skipped": True,
                    "reason": "no_cached_anomalies",
                    "applied": False,
                    "applied_changed": 0,
                    "total_items": 0,
                    "changed": 0,
                    "changed_indices": [],
                    "batch_count": 0,
                    "warnings": ["没有缓存的异常巡检条号，已跳过"],
                    "trace_html": str(recorder.html_path),
                    "elapsed_ms": int((time.perf_counter() - started) * 1000),
                }
            polish_targets = sorted(
                {int(i) for i in cached["indices"] if first <= int(i) <= last}
            )

        if polish_targets is not None and not polish_targets:
            return {
                "kind": "polish",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "range": {"from": first, "to": last},
                "scope": resolved_scope,
                "skipped": True,
                "reason": "empty_target_indices",
                "applied": False,
                "applied_changed": 0,
                "total_items": 0,
                "changed": 0,
                "changed_indices": [],
                "batch_count": 0,
                "warnings": [],
                "trace_html": str(recorder.html_path),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }

        texts_b = [cue.text for cue in alt_cues] if (payload.dual and alt_cues) else None
        try:
            proposal, warnings, stats = ai_local_batch.run_local_polish(
                scope_texts,
                config,
                lang=(payload.lang or "ja").strip(),
                batch_size=payload.batch_size,
                context=payload.context,
                cue_span=cue_span,
                target_indices=polish_targets,
                prior_context=prior_context,
                following_context=following_context,
                glossary=glossary_entries,
                b_refs=b_refs if payload.dual else None,
                texts_b=texts_b,
                cancel=cancel_ev,
                allow_partial=allow_partial,
                on_exchange=trace_hook,
                on_progress=on_progress,
                on_metrics=on_metrics,
            )
        except ai_client.AiCancelled:
            return {
                "kind": "polish",
                "sensitive": is_sensitive,
                "redacted": is_sensitive,
                "model": config.model,
                "range": {"from": first, "to": last},
                "scope": resolved_scope,
                "applied": False,
                "applied_changed": 0,
                "cancelled": True,
                "completed_batches": 0,
                "total_items": 0,
                "changed": 0,
                "changed_indices": [],
                "warnings": ["本地润色在完成第 1 批前已取消"],
                "trace_html": str(recorder.html_path),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
        except ai_client.AiError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc

        proposal_path_str: str | None = None
        if payload.save_proposal:
            dest = _path_for(request, session, "polish", "")
            dest.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(dest, proposals.dump_proposal(proposal))
            proposal_path_str = str(dest)
            session.bump()

        applied = False
        applied_changed = 0
        if payload.auto_apply and stats["changed"] > 0:
            cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
            new_cues, applied_changed = proposals.apply_polish_range(
                cues,
                list(proposal.get("items") or []),
                cue_span,
            )
            if applied_changed > 0:
                apply_label = (
                    (payload.checkpoint_label or "").strip()[:120]
                    or (
                        f"本地短批润色（第 {first}–{last} 条，{applied_changed} 处{cancel_tag}）"
                        if cue_span is not None
                        else f"本地短批润色（{applied_changed} 处{cancel_tag}）"
                    )
                )
                session.replace_review(new_cues, label=apply_label)
                note_actor_activity(
                    request,
                    session,
                    apply_label,
                    category="local_llm",
                    stage="polish",
                    delta=f"改 {applied_changed} 处",
                    replace_key=replace_key,
                    focus_index=first - 1,
                    focus_time=cues[first - 1].start,
                )
                applied = True
        elif proposal_path_str:
            note_actor_activity(
                request,
                session,
                f"本地短批润色提案（第 {first}–{last} 条，{stats['changed']} 处）",
                category="local_llm",
                stage="polish",
                delta=f"{stats['changed']} 处",
                replace_key=replace_key,
                focus_index=first - 1,
            )

        return {
            "kind": "polish",
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "range": {"from": first, "to": last},
            "scope": resolved_scope,
            "proposal_path": proposal_path_str,
            "applied": applied,
            "applied_changed": applied_changed,
            "warnings": warnings,
            "trace_html": str(recorder.html_path),
            **stats,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    # kind == "translate"
    dst_lang = (payload.dst_lang or "").strip()
    if not dst_lang:
        raise HTTPException(status_code=422, detail="本地短批翻译必须指定目标语种 dst_lang")
    existing_track = session.translations.get(dst_lang)
    track_aligned = existing_track is not None and len(existing_track.texts) == total
    existing_scope_texts = (
        list(existing_track.texts[first - 1 : last]) if track_aligned else None
    )

    translate_targets: list[int] | None = None
    if payload.indices:
        translate_targets = []
        for raw_i in payload.indices:
            idx = int(raw_i)
            if not 1 <= idx <= total:
                raise HTTPException(
                    status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）"
                )
            if first <= idx <= last and idx not in translate_targets:
                translate_targets.append(idx)
    elif payload.only_missing or payload.only_stale:
        translate_targets = []
        for idx in range(first, last + 1):
            pos = idx - 1
            if not track_aligned:
                if payload.only_missing:
                    translate_targets.append(idx)
                continue
            cur_tr = (existing_track.texts[pos] or "").strip()
            is_missing = not cur_tr
            base_text = existing_track.base[pos] if pos < len(existing_track.base) else ""
            is_stale = bool(cur_tr) and (base_text != all_texts[pos])
            if (payload.only_missing and is_missing) or (payload.only_stale and is_stale):
                translate_targets.append(idx)

    if translate_targets is not None and not translate_targets:
        return {
            "kind": "translate",
            "lang": dst_lang,
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "range": {"from": first, "to": last},
            "scope": resolved_scope,
            "skipped": True,
            "reason": "all_up_to_date",
            "applied": False,
            "applied_changed": 0,
            "incremental": True,
            "batch_count": 0,
            "total_items": 0,
            "changed": 0,
            "changed_indices": [],
            "warnings": [],
            "trace_html": str(recorder.html_path),
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    prior_pairs: list[dict[str, str]] = []
    for pos in range(max(0, first - 1 - ai_local_batch.ROLLING_CONTEXT_CUES), first - 1):
        dst_text = (
            existing_track.texts[pos]
            if track_aligned and pos < len(existing_track.texts)
            else ""
        )
        prior_pairs.append({"src": all_texts[pos], "dst": dst_text})

    try:
        proposal, warnings, stats = ai_local_batch.run_local_translate(
            scope_texts,
            config,
            dst_lang=dst_lang,
            src_lang=(payload.lang or "ja").strip(),
            batch_size=payload.batch_size,
            context=payload.context,
            cue_span=cue_span,
            target_indices=translate_targets,
            existing_translations=existing_scope_texts,
            prior_pairs=prior_pairs,
            glossary=glossary_entries,
            cancel=cancel_ev,
            allow_partial=allow_partial,
            on_exchange=trace_hook,
            on_progress=on_progress,
            on_metrics=on_metrics,
        )
    except ai_client.AiCancelled:
        return {
            "kind": "translate",
            "lang": dst_lang,
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
            "model": config.model,
            "range": {"from": first, "to": last},
            "scope": resolved_scope,
            "applied": False,
            "applied_changed": 0,
            "cancelled": True,
            "completed_batches": 0,
            "total_items": 0,
            "changed": 0,
            "changed_indices": [],
            "warnings": ["本地翻译在完成第 1 批前已取消"],
            "trace_html": str(recorder.html_path),
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
    except ai_client.AiError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc

    proposal_path_str = None
    if payload.save_proposal:
        dest = _path_for(request, session, "translate", dst_lang)
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, proposals.dump_proposal(proposal))
        proposal_path_str = str(dest)
        session.bump()

    applied = False
    applied_changed = 0
    if payload.auto_apply and stats["changed"] > 0:
        cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
        changed_set = set(stats.get("changed_indices") or [])
        updates = {
            int(item["i"]) - 1: str(item.get("after") or "")
            for item in proposal.get("items") or []
            if (not changed_set or int(item["i"]) in changed_set) and str(item.get("after") or "").strip()
        }
        track = session.translations.get(dst_lang)
        merged_texts, merged_base, changed_pos, _kept = merge_translation_texts(
            all_texts,
            track.texts if track is not None and len(track.texts) == total else None,
            track.base if track is not None and len(track.base) == total else None,
            updates,
            skip_empty=True,
            sync_unchanged_base=True,
        )
        applied_changed = len(changed_pos)
        inc_tag = "增量" if stats.get("incremental") else ""
        apply_label = (
            (payload.checkpoint_label or "").strip()[:120]
            or (
                f"本地短批{inc_tag}翻译 {dst_lang}（第 {first}–{last} 条，{len(updates)} 条{cancel_tag}）"
                if cue_span is not None
                else f"本地短批{inc_tag}翻译 {dst_lang}（{len(updates)} 条{cancel_tag}）"
            )
        )
        session.set_translation(
            TranslationTrack(
                lang=dst_lang,
                texts=merged_texts,
                base=merged_base,
                created_at=track.created_at if track is not None else time.time(),
                entry="local-batch",
            ),
            label=apply_label,
        )
        note_actor_activity(
            request,
            session,
            apply_label,
            category="local_llm",
            stage="translate",
            delta=f"+{len(updates)} 条译文",
            replace_key=replace_key,
            focus_index=first - 1,
            focus_time=cues[first - 1].start,
        )
        applied = True
    elif proposal_path_str:
        note_actor_activity(
            request,
            session,
            f"本地短批翻译提案 {dst_lang}（第 {first}–{last} 条，{stats['changed']} 条）",
            category="local_llm",
            stage="translate",
            delta=f"{stats['changed']} 条",
            replace_key=replace_key,
            focus_index=first - 1,
        )

    return {
        "kind": "translate",
        "lang": dst_lang,
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
        "model": config.model,
        "range": {"from": first, "to": last},
        "scope": resolved_scope,
        "proposal_path": proposal_path_str,
        "applied": applied,
        "applied_changed": applied_changed,
        "warnings": warnings,
        "trace_html": str(recorder.html_path),
        **stats,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


@router.post("/api/ai/relay/export", status_code=201)
def export_relay(
    payload: RelayExportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """导出人工外带中转包（批次输入文件 + 空壳输出文件 + 源指纹清单），零正文回传。"""
    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕，无法导出中转包")
    alt_cues = list(session.alt_review.cues) if session.alt_review else None
    glossary_entries = [
        entry.to_dict()
        for entry in glossary_store.load_glossary(
            _output_dir(request),
            session.media_path,
        )
    ]
    media_name = Path(session.media_path).name if session.media_path else ""
    try:
        meta = relay_store.export_relay_bundle(
            payload.out_dir,
            cues,
            kind=payload.kind,
            lang=payload.lang,
            src_lang=payload.src_lang,
            mode=payload.mode,
            alt_cues=alt_cues,
            glossary=glossary_entries,
            chapters=session.chapters,
            by_chapters=payload.by_chapters,
            batch_size=payload.batch_size,
            range_from=payload.from_index,
            range_to=payload.to_index,
            media_name=media_name,
            settings_path=settings_path(request),
        )
    except relay_store.RelayError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    note_actor_activity(
        request,
        session,
        f"导出人工中转包（{meta['kind']} · {meta['batch_count']} 批）",
    )
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    return {
        **meta,
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
    }


@router.post("/api/ai/relay/import")
def import_relay(
    payload: RelayImportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """导入人工填回的中转包，校验条数/序号/源指纹，落标准提案并按需打检查点一步应用。"""
    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕，无法导入中转包")
    alt_cues = list(session.alt_review.cues) if session.alt_review else None
    try:
        proposal, warnings, meta = relay_store.import_relay_bundle(
            payload.dir,
            cues,
            alt_cues=alt_cues,
        )
    except relay_store.RelayError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    kind = meta["kind"]
    lang = meta["lang"]
    first = int(meta["range"]["from"])
    last = int(meta["range"]["to"])
    total = len(cues)
    cue_span = None if (first, last) == (1, total) else (first, last)

    proposal_path_str: str | None = None
    if payload.save_proposal:
        dest = _path_for(request, session, kind, lang if kind == "translate" else "")
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, proposals.dump_proposal(proposal))
        proposal_path_str = str(dest)
        session.bump()

    applied = False
    applied_changed = 0
    if payload.apply:
        if kind == "polish":
            new_cues, applied_changed = proposals.apply_polish_range(
                cues,
                list(proposal.get("items") or []),
                cue_span,
            )
            if applied_changed > 0:
                apply_label = (
                    (payload.checkpoint_label or "").strip()[:120]
                    or (
                        f"导入人工中转润色（第 {first}–{last} 条，{applied_changed} 处）"
                        if cue_span is not None
                        else f"导入人工中转润色（{applied_changed} 处）"
                    )
                )
                session.replace_review(new_cues, label=apply_label)
                note_actor_activity(
                    request,
                    session,
                    apply_label,
                    focus_index=first - 1,
                    focus_time=cues[first - 1].start,
                )
                applied = True
        else:
            updates = {
                int(item["i"]) - 1: str(item.get("after") or "")
                for item in proposal.get("items") or []
            }
            track = session.translations.get(lang)
            if track is not None and len(track.texts) != total:
                raise HTTPException(
                    status_code=409,
                    detail=f"{lang} 译文轨与原文条数不一致（{len(track.texts)} / {total}），无法应用",
                )
            all_texts = [c.text for c in cues]
            merged_texts, merged_base, changed_pos, _kept = merge_translation_texts(
                all_texts,
                track.texts if track is not None else None,
                track.base if track is not None else None,
                updates,
                skip_empty=True,
                sync_unchanged_base=True,
            )
            applied_changed = len(changed_pos)
            apply_label = (
                (payload.checkpoint_label or "").strip()[:120]
                or (
                    f"导入人工中转翻译 {lang}（第 {first}–{last} 条，{len(updates)} 条）"
                    if cue_span is not None
                    else f"导入人工中转翻译 {lang}（{len(updates)} 条）"
                )
            )
            session.set_translation(
                TranslationTrack(
                    lang=lang,
                    texts=merged_texts,
                    base=merged_base,
                    created_at=track.created_at if track is not None else time.time(),
                    entry="relay",
                ),
                label=apply_label,
            )
            note_actor_activity(
                request,
                session,
                apply_label,
                focus_index=first - 1,
                focus_time=cues[first - 1].start,
            )
            applied = True
    elif proposal_path_str:
        note_actor_activity(
            request,
            session,
            f"导入人工中转提案（{kind} · {meta['total_items']} 条）",
            focus_index=first - 1,
        )

    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    return {
        **meta,
        "proposal_path": proposal_path_str,
        "applied": applied,
        "applied_changed": applied_changed,
        "warnings": warnings,
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
    }


@router.post("/api/ai/arbitrate")
def arbitrate_cue(payload: ArbitrateRequest, request: Request) -> dict:
    """单句 AI 判定：只回文本，不落盘、不改字幕、不进历史。"""
    settings = _ai_settings(request)
    if not settings.get("ai_enabled"):
        raise HTTPException(status_code=503, detail="AI 优化未启用：设置 → 实验功能里打开它")

    text_a = (payload.text_a or "").strip()
    text_b = (payload.text_b or "").strip()
    hint = (payload.hint or "").strip()
    has_history = any((item.text or "").strip() for item in payload.history)
    has_context = any((item or "").strip() for item in [*payload.before, *payload.after])
    # 不再要求 A/B 双版且不一致：音量太小、B 引擎返回空、只有手动新建的空字幕块
    # 时，只要还有听音线索 / 追问 / 上下文，就允许请求 AI 还原。
    if not (text_a or text_b or hint or has_history or has_context):
        raise HTTPException(
            status_code=422,
            detail="没有可判定的文本、上下文或听音线索",
        )

    base_url, model, override = _arbitrate_target(settings)
    key = (
        request.headers.get("x-ai-arbitrate-key" if override else "x-ai-key") or ""
    ).strip()
    # 覆盖地址指回全局网络时，允许判定 Key 留空并复用全局 Key；本地模型则
    # 由 allow_no_key 放行，**不**把全局 Key 发给本机服务。
    if override and not key and not ai_client.is_local_url(base_url):
        key = (request.headers.get("x-ai-key") or "").strip()
    config = ai_client.AiConfig(
        base_url=base_url,
        model=model,
        api_key=key,
        timeout_s=120.0,
        allow_no_key=ai_client.is_local_url(base_url),
    )
    if not key and not config.allow_no_key:
        raise HTTPException(
            status_code=401,
            detail="单句判定模型还没有配置 API Key" if override else "还没有配置 API Key",
        )
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    # Qwen3 系推理模型默认把答案写进 reasoning_content、content 为空；/no_think
    # 是它认识的软开关。只对 model 名带 qwen/think 的模型追加，避免影响其它模型。
    model_lower = config.model.lower()
    system, user = ai_arbitrate.build_prompt(
        lang=payload.lang,
        text_a=text_a,
        text_b=text_b,
        before=payload.before[-10:],
        after=payload.after[:10],
        hint=hint,
        history=[
            {"role": item.role, "text": item.text} for item in payload.history
        ],
        no_think="qwen" in model_lower or "think" in model_lower,
    )
    # 本地推理模型（尤其 Qwen3 系）用 assistant 前缀把输出钉成 JSON；云端模型
    # 走正常 JSON 模式，避免个别网关不接受 assistant 预填。
    prefill = '{"text": "' if ai_client.is_local_url(base_url) else ""
    trace_hook = None
    if ai_client.is_loopback_url(base_url):
        _release_idle_asr(request, "本地单句判定前让出显存")
        bound_session = getattr(request.state, "session", None)
        trace_hook = _make_trace_recorder(request, bound_session).make_hook(
            kind="arbitrate",
            extra={"batch_label": "GUI 单句判定"},
        )
    started = time.perf_counter()
    try:
        data = ai_client.chat_json(
            config,
            system,
            user,
            retries=1,
            temperature=0.1,
            assistant_prefill=prefill,
            on_exchange=trace_hook,
        )
        try:
            result = ai_arbitrate.parse_result(
                data,
                lang=payload.lang,
                text_a=text_a,
                text_b=text_b,
                hint=hint,
            )
        except ai_arbitrate.ScriptMismatch:
            # 模型把读音线索原样交了回来：这是「任务没做对」，不是格式错，
            # 用定向提示重问一次，别让它以为只是 JSON 写歪了。
            data = ai_client.chat_json(
                config,
                system + ai_arbitrate.STRICT_SCRIPT_HINT,
                user,
                retries=1,
                temperature=0.1,
                assistant_prefill=prefill,
                on_exchange=trace_hook,
            )
            result = ai_arbitrate.parse_result(
                data,
                lang=payload.lang,
                text_a=text_a,
                text_b=text_b,
                hint=hint,
            )
        except ai_arbitrate.ArbitrationError:
            data = ai_client.chat_json(
                config,
                system + ai_arbitrate.STRICT_HINT,
                user,
                retries=1,
                temperature=0.1,
                assistant_prefill=prefill,
                on_exchange=trace_hook,
            )
            result = ai_arbitrate.parse_result(
                data,
                lang=payload.lang,
                text_a=text_a,
                text_b=text_b,
                hint=hint,
            )
    except ai_client.AiError as exc:
        # 上游鉴权失败与网络/服务失败分开说，但不回显 Key 或请求体。
        detail = (
            f"模型服务拒绝鉴权（{exc.status}）：检查 API Key"
            if exc.status in (401, 403)
            else exc.message
        )
        raise HTTPException(
            status_code=424 if exc.status in (401, 403) else 502,
            detail=detail,
        ) from exc
    except ai_arbitrate.ArbitrationError as exc:
        raise HTTPException(
            status_code=502, detail=f"模型返回格式不正确：{exc}"
        ) from exc

    return {
        **result,
        "model": config.model,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


@router.post("/api/ai/translate-cue")
def translate_cue(payload: TranslateCueRequest, request: Request, session: Session = Depends(get_session)) -> dict:
    """把核对台第 ``index`` 条原文交给**单句判定模型**翻一句，只回文本。

    与 ``/api/ai/arbitrate`` 同一约束：不落盘、不改字幕、不进历史。用户在检查器里
    看一眼（可改）点「采纳」，才走既有的 ``updateTranslation()`` 压一步历史。

    刻意默认走本地 LM Studio（``ai_arbitrate_base_url``）：这类片源云端模型会拒，
    而本地那份已经为逐句复核加载着，不存在额外下载 / 计费。
    """
    settings = _ai_settings(request)
    if not settings.get("ai_enabled"):
        raise HTTPException(status_code=503, detail="AI 优化未启用：设置 → 实验功能里打开它")
    cues = session.review_cues
    if not 0 <= payload.index < len(cues):
        raise HTTPException(status_code=404, detail=f"第 {payload.index + 1} 条不存在")
    text = cues[payload.index].text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="这一句原文是空的，没有可翻译的内容")

    lang = (payload.lang or "").strip()
    if not lang:
        lang = sorted(session.translations)[0] if session.translations else "zh-Hans"
    track = session.translations.get(lang)

    base_url, model, override = _arbitrate_target(settings)
    key = (
        request.headers.get("x-ai-arbitrate-key" if override else "x-ai-key") or ""
    ).strip()
    if override and not key and not ai_client.is_local_url(base_url):
        key = (request.headers.get("x-ai-key") or "").strip()
    config = ai_client.AiConfig(
        base_url=base_url,
        model=model,
        api_key=key,
        timeout_s=120.0,
        allow_no_key=ai_client.is_local_url(base_url),
    )
    if not key and not config.allow_no_key:
        raise HTTPException(
            status_code=401,
            detail="单句判定模型还没有配置 API Key" if override else "还没有配置 API Key",
        )
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    # 上下文只给这一句的邻居：前面的取最近 4 条，后面的取最近 4 条；已有译文当参考。
    radius = ai_translate_cue.MAX_CONTEXT_CUES
    start = max(0, payload.index - radius)
    stop = min(len(cues), payload.index + radius + 1)
    before = [cues[i].text for i in range(start, payload.index)]
    after = [cues[i].text for i in range(payload.index + 1, stop)]
    refs = []
    if track is not None:
        for i in range(start, stop):
            if i == payload.index:
                continue
            dst = track.texts[i].strip() if i < len(track.texts) else ""
            if dst:
                refs.append({"src": cues[i].text, "dst": dst})

    started = time.perf_counter()
    try:
        result = ai_translate_cue.translate_cue(
            text,
            config,
            dst_lang=lang,
            before=before,
            after=after,
            refs=refs,
            # 与单句判定同一条 Qwen3 策略：不加 /no_think 时答案全进
            # reasoning_content，content 为空，重试两次就报 502。
            no_think="qwen" in config.model.lower() or "think" in config.model.lower(),
        )
    except ai_client.AiError as exc:
        detail = (
            f"模型服务拒绝鉴权（{exc.status}）：检查 API Key"
            if exc.status in (401, 403)
            else exc.message
        )
        raise HTTPException(
            status_code=424 if exc.status in (401, 403) else 502, detail=detail
        ) from exc
    except ai_translate_cue.CueTranslateError as exc:
        raise HTTPException(status_code=502, detail=f"模型返回格式不正确：{exc}") from exc

    return {
        **result,
        "lang": lang,
        "model": config.model,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


@router.post("/api/ai/jobs", status_code=201)
async def create_ai_job(
    payload: AiJobRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """启动一次润色任务（可能几分钟）。进度走 `/ws/jobs/{id}`，与转写共用一条链路。"""
    settings = _ai_settings(request)
    if not settings.get("ai_enabled"):
        raise HTTPException(status_code=503, detail="AI 优化未启用：设置 → 实验功能里打开它")

    key = (request.headers.get("x-ai-key") or "").strip()

    texts = _current_texts(session)
    if not texts:
        raise HTTPException(status_code=409, detail="当前没有可润色的字幕")
    first, last = _scope_span(len(texts), payload.from_index, payload.to_index)
    cue_span = None if (first, last) == (1, len(texts)) else (first, last)

    base_url = payload.base_url or str(settings.get("ai_base_url") or "")
    config = ai_client.AiConfig(
        base_url=base_url,
        model=payload.model or str(settings.get("ai_model") or ""),
        api_key=key,
        timeout_s=180.0,
        allow_no_key=ai_client.is_local_url(base_url),
    )
    if not key and not config.allow_no_key:
        raise HTTPException(status_code=401, detail="还没有配置 API Key")
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc

    kind = (payload.kind or "polish").strip().lower()
    if kind not in ("polish", "translate"):
        raise HTTPException(status_code=422, detail=f"未知的任务类型：{payload.kind}")
    dst_lang = (payload.dst_lang or "").strip()
    if kind == "translate" and not dst_lang:
        raise HTTPException(status_code=422, detail="翻译任务必须指定目标语种")
    mode = (payload.mode or "single").strip().lower()
    if mode not in ("single", "dual"):
        raise HTTPException(status_code=422, detail=f"未知的润色模式：{payload.mode}")
    if kind == "polish" and mode == "dual":
        alt = session.alt_review
        if alt is None or not alt.cues:
            raise HTTPException(status_code=409, detail="当前没有第二版字幕：先在转写页把另一引擎的稿放进双引擎复核，或到双引擎复核页导入一份已有字幕")

    stem = _media_stem(request, session) or "subtitles"
    out_path = proposals.proposal_path(_output_dir(request), stem, kind, dst_lang)
    default_chunk = int(
        settings.get("ai_translate_chunk_cues" if kind == "translate" else "ai_max_chunk_cues") or 0
    )

    gap_indices: list[int] | None = None
    if payload.indices is not None:
        if kind != "translate":
            raise HTTPException(status_code=422, detail="补译批次只支持翻译；润色请走整段")
        try:
            gap_indices = ai_gap.normalize_indices(payload.indices, len(texts))
        except ai_gap.GapError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        if not gap_indices:
            raise HTTPException(status_code=422, detail="没有有效的待译或过期条号")
        if any(index < first or index > last for index in gap_indices):
            raise HTTPException(
                status_code=422,
                detail=f"补译条号超出当前处理范围（第 {first}–{last} 条）",
            )

    try:
        if kind == "translate":
            job = request.app.state.jobs.start_ai_translate(
                session=session,
                config=config,
                dst_lang=dst_lang,
                chunk_cues=int(payload.chunk_cues or default_chunk or 120),
                context_cues=int(
                    payload.context_cues
                    if payload.context_cues is not None
                    else settings.get("ai_context_cues") or 0
                ),
                source_path="",
                out_path=out_path,
                cue_span=cue_span,
                indices=gap_indices,
                session_id=session.id,
                loop=asyncio.get_running_loop(),
            )
            return job.snapshot()
        job = request.app.state.jobs.start_ai_polish(
            session=session,
            config=config,
            chunk_cues=int(payload.chunk_cues or default_chunk or 200),
            context_cues=int(
                payload.context_cues
                if payload.context_cues is not None
                else settings.get("ai_context_cues") or 0
            ),
            lang=(payload.lang or "ja").strip(),
            source_path="",
            out_path=out_path,
            dual=(kind == "polish" and mode == "dual"),
            cue_span=cue_span,
            session_id=session.id,
            loop=asyncio.get_running_loop(),
        )
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return job.snapshot()


@router.get("/api/ai/prompt")
def get_manual_prompt(
    request: Request,
    kind: str = "translate",
    lang: str = "zh-Hans",
    template_id: str = "",
    mode: str = "single",
    from_index: int = 1,
    to_index: int | None = None,
    range_from: int | None = None,
    range_to: int | None = None,
    indices: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """「一键复制提示词」：把当前字幕整成 SRT 塞进所选模板，供用户粘到任意聊天窗。

    模板来自 ``prompts.json``（设置页可编辑、AI 优化台可切换）；没有选择时用
    当前选中的模板。润色走内置提示词，不需要 API Key，也不要求 AI 优化开关。
    """
    kind, lang = _normalize(kind, lang)
    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕")
    mode = (mode or "single").strip().lower()
    if mode not in ("single", "dual"):
        raise HTTPException(status_code=422, detail=f"未知的润色模式：{mode}")
    alt = session.alt_review
    if kind == "polish" and mode == "dual" and (alt is None or not alt.cues):
        raise HTTPException(status_code=409, detail="当前没有第二版字幕：先在转写页把另一引擎的稿放进双引擎复核，或到双引擎复核页导入一份已有字幕")

    total = len(cues)
    # 作用范围（处理范围）与内容范围（当前分段）分开：整片时段落完全一致。
    first, last = _scope_span(total, range_from, range_to)
    start = max(first, int(from_index or first))
    end = last if to_index is None else min(last, int(to_index))
    if start > end:
        raise HTTPException(status_code=422, detail=f"片段范围不合法：第 {start}–{end} 条")
    full = (first, last) == (1, total)
    content_full = (start, end) == (first, last)
    glossary_entries = glossary_store.load_glossary(
        Path(getattr(request.app.state.config, "output_dir", ".")),
        session.media_path,
    )
    glossary_block = glossary_store.format_prompt_block(glossary_entries, kind=kind)
    # 个人词库：只按**当前批次命中**注入，且只有 `lexicon_inject=polish` 时才有内容。
    # 翻译请求（kind=translate）不注入——那是执行方案 §2.6 D-3 的硬边界。
    lexicon_block = (
        _lexicon_block(
            [str(cue.text or "") for cue in cues[start - 1 : end]],
            settings=_ai_settings(request),
            session=session,
        )
        if kind == "polish"
        else ""
    )

    # 补译批次（2026-11-25）：只复制「待译」的 N 条，而不是整段。
    # 序号用全片条号，回填才能按条号落位；模板仍然用用户当前选中的那一个。
    try:
        sparse = ai_gap.normalize_indices(indices, total) if (indices or "").strip() else []
    except ai_gap.GapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    if sparse:
        if kind != "translate":
            raise HTTPException(status_code=422, detail="补译批次只支持翻译；润色请走整段")
        if any(index < first or index > last for index in sparse):
            raise HTTPException(
                status_code=422,
                detail=f"补译条号超出当前处理范围（第 {first}–{last} 条）",
            )
        track = session.translations.get(lang)
        track_texts = (
            list(track.texts)
            if track is not None and len(track.texts) == total
            else None
        )
        scope_label = (
            f"处理范围第 {first}–{last} 条，全片共 {total} 条"
            if not full
            else f"全片共 {total} 条"
        )
        gap_srt = ai_gap.gap_srt(cues, sparse)
        hint = ai_gap.gap_instructions(total, sparse, scope_label)
        prompt, template = prompt_store.render_prompt(
            gap_srt,
            ai_translate.lang_name(lang),
            template_id=template_id or None,
            category=prompt_store.CATEGORY_TRANSLATE,
            range_text=hint,
            settings_path=settings_path(request),
        )
        if template is None:
            raise HTTPException(status_code=500, detail="提示词库为空")
        context = ai_gap.context_block(cues, track_texts, sparse)
        if context:
            prompt = prompt.rstrip() + "\n\n" + context
        if glossary_block:
            prompt = prompt.rstrip() + "\n\n" + glossary_block
        return {
            "prompt": prompt,
            "count": len(sparse),
            "total": total,
            "lang": lang,
            "chars": len(prompt),
            "glossary_count": len(glossary_entries),
            "mode": "single",
            "from": sparse[0],
            "to": sparse[-1],
            "range_from": first,
            "range_to": last,
            "indices": sparse,
            "sparse": True,
            "digest": ai_gap.digest_of(cues, sparse),
            "template_id": template["id"],
            "template_name": template["name"],
            "category": prompt_store.CATEGORY_TRANSLATE,
        }

    if kind == "polish":
        # 润色也支持「复制提示词 → 网页版模型 → 粘回来」；不绑定 AI 优化。
        indices = list(range(start - 1, end))
        srt_a = ai_polish.srt_block(cues, indices)
        srt_b = ""
        if mode == "dual" and alt is not None:
            if full and content_full:
                srt_b = ai_polish.srt_block(alt.cues)
            else:
                t0 = cues[start - 1].start
                t1 = cues[end - 1].end
                b_indices = ai_polish.dual_context_cues(alt.cues, t0, t1)
                srt_b = ai_polish.srt_block(alt.cues, b_indices)
        range_text = _range_text(first, last, start, end, total)
        category = (
            prompt_store.CATEGORY_POLISH_DUAL
            if mode == "dual"
            else prompt_store.CATEGORY_POLISH_SINGLE
        )
        prompt, template = prompt_store.render_prompt(
            srt_a,
            "",
            template_id=template_id or None,
            category=category,
            srt_a=srt_a,
            srt_b=srt_b,
            range_text=range_text,
            settings_path=settings_path(request),
        )
        if template is None:
            # 提示词库异常时退回内置文案，绝不返回空提示词。
            prompt = ai_polish.build_manual_prompt(
                srt_a, srt_b=srt_b, range_hint=range_text, dual=(mode == "dual")
            )
            template = {"id": "builtin-polish", "name": "内置润色提示词", "category": category}
        if glossary_block:
            prompt = prompt.rstrip() + "\n\n" + glossary_block
        if lexicon_block:
            prompt = prompt.rstrip() + "\n\n" + lexicon_block
        return {
            "prompt": prompt,
            "count": end - start + 1,
            "total": total,
            "lang": "",
            "chars": len(prompt),
            "glossary_count": len(glossary_entries),
            "lexicon_count": lexicon_block.count("\n- ") if lexicon_block else 0,
            "mode": mode,
            "from": start,
            "to": end,
            "range_from": first,
            "range_to": last,
            "template_id": template["id"],
            "template_name": template["name"],
            "category": category,
        }
    # 翻译：剪成这一段的 SRT（长片一次贴不进去时也走同一条路）
    content_cues = list(cues[start - 1 : end])
    srt = cues_to_srt(content_cues)
    range_note = _range_text(first, last, start, end, total) if not full or not content_full else ""
    prompt, template = prompt_store.render_prompt(
        srt,
        ai_translate.lang_name(lang),
        template_id=template_id or None,
        category=prompt_store.CATEGORY_TRANSLATE,
        range_text=range_note,
        settings_path=settings_path(request),
    )
    if template is None:
        raise HTTPException(status_code=500, detail="提示词库为空")
    if glossary_block:
        prompt = prompt.rstrip() + "\n\n" + glossary_block
    return {
        "prompt": prompt,
        "count": len(content_cues),
        "total": total,
        "lang": lang,
        "chars": len(prompt),
        "glossary_count": len(glossary_entries),
        "mode": "single",
        "from": start,
        "to": end,
        "range_from": first,
        "range_to": last,
        "template_id": template["id"],
        "template_name": template["name"],
        "category": prompt_store.CATEGORY_TRANSLATE,
    }


@router.post("/api/ai/from-srt")
def proposal_from_pasted_srt(
    payload: PasteSrtRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把粘贴回来的 SRT 解析成提案（**不落盘、不改字幕**），交给前端走同一套 diff。

    时间戳一律丢弃并使用原文的——这样"模型改了时间轴"也不会污染交付文件。
    """
    kind, lang = _normalize(payload.kind, payload.lang)
    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕")
    mode = (payload.mode or "single").strip().lower()
    if mode not in ("single", "dual"):
        raise HTTPException(status_code=422, detail=f"未知的润色模式：{payload.mode}")
    alt = session.alt_review
    if kind == "polish" and mode == "dual":
        if alt is None or not alt.cues:
            raise HTTPException(status_code=409, detail="当前没有第二版字幕，无法做双源润色")
    texts_b = [cue.text for cue in alt.cues] if (kind == "polish" and alt is not None) else None
    total = len(cues)
    first, last = _scope_span(total, payload.range_from, payload.range_to)
    start = max(first, int(payload.from_index or first))
    end = last if payload.to_index is None else min(last, int(payload.to_index))
    if start > end:
        raise HTTPException(status_code=422, detail=f"片段范围不合法：第 {start}–{end} 条")
    try:
        alignment = None
        if kind == "polish":
            proposal, warnings = ai_polish.proposal_from_srt(
                payload.text,
                cues,
                from_index=start,
                to_index=end,
                texts_b=texts_b if mode == "dual" else None,
                range_from=first,
                range_to=last,
                flatten_newlines=payload.flatten_newlines,
            )
        else:
            proposal, warnings, alignment = ai_translate.proposal_from_srt_ex(
                payload.text,
                cues,
                lang,
                from_index=start,
                to_index=end,
                range_from=first,
                range_to=last,
                strict_count=payload.strict_count,
                flatten_newlines=payload.flatten_newlines,
            )
    except ai_client.AiError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "proposal": proposal,
        "warnings": warnings,
        "count": len(proposal["items"]),
        "mode": mode,
        "from": start,
        "to": end,
        "range_from": first,
        "range_to": last,
        "expected": end - start + 1,
        "alignment": alignment,
    }


class GapFromSrtRequest(BaseModel):
    """补译回填的解析请求：条号集合 + 粘贴内容 +（可选）复制时的源指纹。"""

    indices: list[int] = Field(min_length=1)
    text: str = Field(min_length=1)
    digest: str = ""


@router.post("/api/ai/gap-from-srt")
def gap_from_pasted_srt(
    payload: GapFromSrtRequest,
    session: Session = Depends(get_session),
) -> dict:
    """把补译回复解析成 ``[{i, before, after}]``（**只解析，不落盘、不改字幕**）。

    与 ``/api/ai/from-srt`` 的区别：这里按序号落位、条数严格 1:1，不做时间轴对齐。
    时间轴对齐是「整段翻译」的容错通道，但它会猜槽位；补译的每一条都对应一个
    明确的待译下标，猜错就会把 A 句译文写进 B 句。
    """
    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有字幕")
    total = len(cues)
    try:
        indices = ai_gap.normalize_indices(payload.indices, total)
        if not indices:
            raise ai_gap.GapError("补译批次是空的：先点「复制待译」再粘贴回复")
        digest = ai_gap.digest_of(cues, indices)
        if payload.digest and payload.digest != digest:
            raise ai_gap.GapError(
                "原文在复制之后改过了：请重新复制提示词，再把结果粘回来",
                status=409,
            )
        items, warnings = ai_gap.parse_gap_reply(payload.text, cues, indices)
    except ai_gap.GapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return {
        "items": items,
        "indices": indices,
        "count": len(items),
        "digest": digest,
        "warnings": warnings,
    }


@router.get("/api/ai/proposal")
def get_proposal(
    request: Request,
    kind: str = "polish",
    lang: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """读当前媒体的提案，并顺带做一次校验（只读，绝不改字幕）。"""
    kind, lang = _normalize(kind, lang)
    path = _path_for(request, session, kind, lang)
    data = proposals.load_proposal(path)
    if data is None:
        raise HTTPException(
            status_code=409,
            detail=f"还没有提案文件：{path.name}。先让 AI 生成，或从外部导入一份。",
        )
    texts = _current_texts(session)
    alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
    check, span = _validate_scoped(data, texts, alt_texts)
    first, last = span
    scoped = (first, last) != (1, len(texts))
    return {
        "path": str(path),
        "proposal": data,
        "ok": check.ok,
        "errors": check.errors,
        "warnings": check.warnings,
        "digest_match": check.digest_match,
        "source_count": int((data.get("source") or {}).get("count") or 0),
        "current_count": last - first + 1 if scoped else len(texts),
        "total_count": len(texts),
        "range": {"from": first, "to": last} if scoped else None,
    }


@router.post("/api/ai/proposal", status_code=201)
def save_proposal(
    payload: SaveProposalRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """保存/覆盖提案（前端「另存」与外部 agent 的兜底通道）。

    写盘前必须校验：宁可拒绝，也不要落一份应用不了的提案。
    """
    kind, lang = _normalize(payload.kind, payload.lang)
    texts = _current_texts(session)
    if not texts:
        raise HTTPException(status_code=409, detail="当前没有可对照的字幕，无法保存提案")

    data = dict(payload.proposal or {})
    # 前端另存时可能只带 items：把身份字段按本次请求补齐，避免写坏契约
    data["version"] = proposals.PROPOSAL_VERSION
    data["kind"] = kind
    if kind == "translate":
        data["dst_lang"] = data.get("dst_lang") or lang

    alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
    check, span = _validate_scoped(data, texts, alt_texts)
    if not check.ok:
        return _rejected(check)

    path = _path_for(request, session, kind, lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, proposals.dump_proposal(data))
    session.bump()
    note_actor_activity(
        request,
        session,
        f"提交 AI {kind} 提案（{len(data.get('items') or [])} 条）",
    )
    return {
        "path": str(path),
        "count": len(data.get("items") or []),
        "range": {"from": span[0], "to": span[1]} if span != (1, len(texts)) else None,
        "warnings": check.warnings,
    }


@router.delete("/api/ai/proposal")
def delete_proposal(
    request: Request,
    kind: str = "polish",
    lang: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """删除磁盘上的提案文件。AI 优化台的「丢弃」走这里——只清界面不算丢弃。"""
    kind, lang = _normalize(kind, lang)
    path = _path_for(request, session, kind, lang)
    removed = False
    try:
        if path.exists():
            path.unlink()
            removed = True
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"删除提案失败：{exc}") from exc
    if removed:
        session.bump()
        note_actor_activity(request, session, f"删除 AI {kind} 提案")
    return {"removed": removed, "path": str(path)}


@router.post("/api/ai/proposal/import", status_code=201)
def import_proposal(
    payload: ImportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """从任意路径导入一份提案，校验通过后落到当前媒体的标准位置。

    外部 agent 可以把提案写到任何地方，用户用原生对话框挑进来即可——
    这比要求 agent 猜 output_dir 更可靠。
    """
    kind, lang = _normalize(payload.kind, payload.lang)
    texts = _current_texts(session)
    if not texts:
        raise HTTPException(status_code=409, detail="当前没有可对照的字幕，无法导入提案")

    src = Path(payload.path)
    data = proposals.load_proposal(src)
    if data is None:
        raise HTTPException(status_code=422, detail=f"不是合法的提案 JSON：{src.name}")

    data = dict(data)
    data["version"] = proposals.PROPOSAL_VERSION
    data["kind"] = kind
    if kind == "translate":
        data["dst_lang"] = data.get("dst_lang") or lang

    alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
    check, span = _validate_scoped(data, texts, alt_texts)
    if not check.ok:
        return _rejected(check)

    dest = _path_for(request, session, kind, lang)
    dest.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(dest, proposals.dump_proposal(data))
    session.bump()
    note_actor_activity(
        request,
        session,
        f"导入 AI {kind} 提案（{len(data.get('items') or [])} 条）",
    )
    return {
        "path": str(dest),
        "from": str(src),
        "count": len(data.get("items") or []),
        "range": {"from": span[0], "to": span[1]} if span != (1, len(texts)) else None,
        "warnings": check.warnings,
    }


@router.post("/api/ai/apply")
def apply_proposal(
    payload: ApplyRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把提案（或其中被采纳的部分）写进核对台。**时间码不变，历史只压一次。**"""
    kind, lang = _normalize(payload.kind, payload.lang)
    if kind != "polish":
        # 译文走平行轨，不能覆盖 review_cues（文档 D-3 / §6.2.2），M3 再开
        raise HTTPException(status_code=422, detail="翻译提案请走 /api/translations 应用")

    cues = session.review_cues
    if not cues:
        raise HTTPException(status_code=409, detail="当前没有可应用的字幕")

    data = payload.proposal
    if data is None:
        data = proposals.load_proposal(_path_for(request, session, kind, lang))
        if data is None:
            raise HTTPException(status_code=409, detail="找不到提案文件，请先生成或导入一份")

    alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
    check, span = _validate_scoped(data, _current_texts(session), alt_texts)
    if not check.ok:
        return _rejected(check)

    accept = None if payload.accept is None else {int(i) for i in payload.accept}
    # 片段提案只替换对应索引区间；写回仍然只走 apply_polish（这里只换索引口径）。
    scoped = span != (1, len(cues))
    new_cues, changed = proposals.apply_polish_range(
        cues,
        list(data.get("items") or []),
        span if scoped else None,
        accept=accept,
        edits={int(k): v for k, v in (payload.edits or {}).items()},
    )

    # 空应用 / 无实际改动：不压历史，让 can_undo 保持原样（文档 §4.2.2 第 5 步）
    if changed:
        label = (
            f"应用 AI 提案（片段 {span[0]}–{span[1]}，{changed} 处）"
            if scoped
            else f"应用 AI 提案（{changed} 处）"
        )
        session.replace_review(new_cues, label=label)
        note_actor_activity(request, session, label, focus_index=span[0] - 1)

    return {
        **_snapshot(session),
        "changed": changed,
        "range": {"from": span[0], "to": span[1]} if scoped else None,
        "warnings": check.warnings,
    }
