"""AI 路由的本地推理域：本机模型状态 / 本地短批 / 本地视觉与画面文字提取。

2026-12-14（T6）从 `server/routes_ai.py` 拆出（红线 11：大文件只许变短）。
本模块与 `routes_ai.py` **共用同一个 `router`**（从 `routes_ai` 之外无法循环导入，
所以 router 在本模块创建、`routes_ai` 再导入同一对象并挂到 app）；本地短批的
`active_local_batch` 仍由 `routes_ai` 再导出给 `routes_session` 使用。

P4：本模块不 import 任何 `server.routes_*` 私有符号；共享实现只走 `payloads` /
`deps` / `errors`。共享的 `_ai_settings` / `_scope_span` / `_path_for` 由
`routes_ai.py` 注入（公开参数），不反向 import 路由模块。
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_arbitrate
from core import ai_client
from core import ai_local_batch
from core import ai_local_model
from core import ai_proposal as proposals
from core import ai_structure
from core import ai_trace
from core import ai_vision
from core import chapters as chapter_store
from core.dual_scope import format_clock
from core import evidence_frames
from core import glossary as glossary_store
from core import handoff as handoff_store
from core.i18n import merge_translation_texts
from core import local_model_idle
from core import sensitive as sensitive_mode
from core.subtitles import SubtitleCue
from core.textio import write_text_atomic
from core import visual_ocr

from .collection_context import resolve_effective_style_profile, resolve_project_collection_id
from .deps import get_session, media_duration, media_path as resolve_media_path, note_actor_activity, resolve_scope
from .errors import ApiError, from_ai_error
from .payloads import (
    _media_stem,
    _output_dir,
    ai_settings as _ai_settings,
    arbitrate_target as _arbitrate_target,
)
from .security import require_token
from .sessions import Session, TranslationTrack

router = APIRouter(tags=["ai"], dependencies=[Depends(require_token)])

_LOCAL_BATCH_INIT_LOCK = threading.Lock()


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
    # 0 = 自动（按实际文字卡数分配，上限 24）；显式 1..24 时按调用方上限执行。
    max_vlm_calls: int = Field(
        default=visual_ocr.DEFAULT_MAX_VLM_CALLS,
        ge=0,
        le=visual_ocr.HARD_MAX_VLM_CALLS,
    )
    replace_empty_cues: bool = True
    allow_vision_only_fallback: bool = True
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
    #: 翻译通道的风格分组（空串 = 关闭）。2026-12-13：本地短批此前完全没接风格库，
    #: 而用户精校的敏感片主力就走这条通道，52 条样本一次都没生效过。
    style_profile: str = ""
    async_mode: bool = False


def _scope_span(total: int, range_from: int | None, range_to: int | None) -> tuple[int, int]:
    """与 routes_ai._scope_span 同口径；本地短批在作用域解析缺失时回退到这里。"""
    if total <= 0:
        raise ApiError("SESSION_NO_CUES")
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
        raise HTTPException(status_code=422, detail=f"处理范围不合法：第 {first}–{last} 条（共 {total} 条）")
    return (first, last)


def _path_for(request: Request, session: Session, kind: str, lang: str) -> Path:
    stem = _media_stem(request, session) or "subtitles"
    return proposals.proposal_path(_output_dir(request), stem, kind, lang, project_dir=session.project_dir or None)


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


def release_idle_asr(request: Request, reason: str) -> list[str]:
    """进入本地 LM Studio 推理前立即释放处于空闲倒计时的 ASR 权重，减少统一内存换页。"""
    jobs = getattr(request.app.state, "jobs", None)
    idle = getattr(jobs, "idle", None)
    if idle is None or not hasattr(idle, "release_now"):
        return []
    try:
        return list(idle.release_now(reason))
    except Exception:  # noqa: BLE001 - 释放失败不阻断本地模型调用
        return []


def make_trace_recorder(request: Request, session: Session | None) -> ai_trace.LocalTraceRecorder:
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
    released_asr = release_idle_asr(request, "加载本地大模型前让出显存")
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
        raise ApiError("SESSION_NO_MEDIA")
    if not Path(media).exists():
        raise ApiError("MEDIA_MOVED", message=f"媒体文件已被移走：{media}")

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
        raise ApiError("AI_BAD_OUTPUT", message=exc.message, status=422) from exc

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

    release_idle_asr(request, "本地视觉分析前让出显存")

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
        raise ApiError("FFMPEG_TIMEOUT", message=str(exc)) from exc
    except evidence_frames.FrameExtractError as exc:
        raise ApiError("FFMPEG_FAILED", message=str(exc), status=422) from exc

    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    range_tc = f"{format_clock(start)}–{format_clock(end)}"
    recorder = make_trace_recorder(request, session)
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
        raise from_ai_error(exc) from exc
    except ai_vision.VisionParseError as exc:
        raise ApiError("AI_BAD_OUTPUT", message=f"视觉模型返回格式不正确：{exc}") from exc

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
        raise ApiError("SESSION_NO_MEDIA")
    if not Path(media).exists():
        raise ApiError("MEDIA_MOVED", message=f"媒体文件已被移走：{media}")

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
    # 离线降级：本机模型没起 / 缺 mmproj 时，只要 Apple Vision 可用就**不再阻断**用户，
    # 由内核用多帧共识直接出条（响应体标 vlm_verified=False，前端提示未精校）。
    vision_only_ok = bool(payload.allow_vision_only_fallback) and visual_ocr.vision_fallback_available()
    try:
        config.ensure_ready()
    except ai_client.AiError as exc:
        if not vision_only_ok:
            raise ApiError("AI_BAD_OUTPUT", message=exc.message, status=422) from exc

    lm_status = ai_local_model.status(resolved_url, resolved_model)
    if lm_status.get("available") and lm_status.get("vision") is False and not vision_only_ok:
        raise HTTPException(
            status_code=422,
            detail=(
                f"当前本地模型 {resolved_model} 不支持视觉输入（缺少 mmproj 视觉头）。"
                "请换用带 mmproj 的多模态模型后再提取画面文字。"
            ),
        )

    release_idle_asr(request, "本地视觉文字提取前让出显存")

    if payload.ensure_context:
        try:
            if lm_status.get("available") and not lm_status.get("loaded"):
                ai_local_model.load(resolved_url, resolved_model, ai_local_model.DEFAULT_CONTEXT)
        except ai_local_model.LocalModelError as exc:
            raise HTTPException(status_code=424, detail=exc.args[0]) from exc

    duration = _media_duration_hint(request, session)
    range_tc = f"{format_clock(start)}–{format_clock(end)}"
    recorder = make_trace_recorder(request, session)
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
            allow_vision_only_fallback=bool(payload.allow_vision_only_fallback),
            on_exchange=recorder.make_hook(
                kind="vision_ocr",
                extra={"range_tc": range_tc},
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except evidence_frames.FrameExtractTimeout as exc:
        raise ApiError("FFMPEG_TIMEOUT", message=str(exc)) from exc
    except evidence_frames.FrameExtractError as exc:
        raise ApiError("FFMPEG_FAILED", message=str(exc), status=422) from exc
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc
    except ai_vision.VisionParseError as exc:
        raise ApiError("AI_BAD_OUTPUT", message=f"视觉 OCR 模型返回格式不正确：{exc}") from exc

    raw_segments: list[dict] = list(ocr_out.get("segments") or [])
    applied = False
    inserted_count = 0
    inserted_indices: dict[int, int] = {}
    replaced_empty_cues = 0
    handoff_resolved_ids: list[str] = []

    if payload.apply and raw_segments:
        merged_cues, inserted_indices, replaced_empty_cues = visual_ocr.merge_ocr_segments_into_cues(
            list(session.review_cues),
            raw_segments,
            range_start=start,
            range_end=end,
            replace_empty_cues=bool(payload.replace_empty_cues),
        )
        suffix = f"，替换 {replaced_empty_cues} 空块" if replaced_empty_cues else ""
        session.replace_review(
            merged_cues,
            label=f"视觉提取画面文字 {range_tc}（{len(raw_segments)} 条{suffix}）",
            keep_translations=True,
        )
        applied = True
        inserted_count = len(raw_segments)

        if payload.resolve_handoff:
            out_dir = _output_dir(request)
            resolved_items, _all_items = handoff_store.resolve_handoffs_in_range(
                out_dir,
                media,
                start=start,
                end=end,
                resolution=f"已视觉提取画面文字（{inserted_count} 条）",
                only_visual_or_silent=True,
                target_id=payload.handoff_id,
                project_dir=session.project_dir or None,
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
        "replaced_empty_cues": replaced_empty_cues,
        "handoff_resolved": len(handoff_resolved_ids),
    }
    return {
        "start": round(start, 3),
        "end": round(end, 3),
        "start_tc": format_clock(start),
        "end_tc": format_clock(end),
        "range_tc": range_tc,
        "mode": ocr_out.get("mode"),
        "vision_runs": ocr_out.get("vision_runs", 0),
        "thumbnails_sampled": ocr_out.get("thumbnails_sampled", 0),
        "candidates_detected": ocr_out.get("candidates_detected", 0),
        "candidates_checked": ocr_out.get("candidates_checked", 0),
        "vlm_calls": ocr_out.get("vlm_calls", 0),
        "truncated_by_budget": bool(ocr_out.get("truncated_by_budget")),
        "vlm_verified": bool(ocr_out.get("vlm_verified", True)),
        "skipped_collisions": ocr_out.get("skipped_collisions", 0),
        "replaced_empty_cues": replaced_empty_cues,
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
        raise ApiError("SESSION_NO_CUES")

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
        raise ApiError("AI_BAD_OUTPUT", message=exc.message, status=422) from exc

    batch_lock, batch_state = _local_batch_runtime(request.app)
    if not batch_lock.acquire(blocking=False):
        cur = active_local_batch(request.app) or {}
        proj_name = cur.get("media_name") or cur.get("project_id") or "另一工程"
        stage_desc = cur.get("stage") or cur.get("kind") or "local-batch"
        elapsed_s = cur.get("elapsed_s")
        elapsed_note = f"，已运行 {elapsed_s:.0f}s" if isinstance(elapsed_s, (int, float)) else ""
        raise HTTPException(
            status_code=409,
            detail=(
                f"「{proj_name}」已有本地批处理任务正在进行中（{stage_desc}{elapsed_note}），"
                "请等待其完成或用 kikusub status --json 查看进度，切勿重复并发启动。"
            ),
        )

    cancel_ev = threading.Event()
    batch_id = f"lb-{uuid.uuid4().hex[:8]}"
    recorder = make_trace_recorder(request, session)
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
        "session_id": str(getattr(session, "id", "") or ""),
        "project_id": str(getattr(session, "project_id", "") or ""),
        "media_name": Path(session.media_path).name if getattr(session, "media_path", "") else "",
        "media_path": str(getattr(session, "media_path", "") or ""),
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

    def _run_body(*, is_async: bool) -> dict:
        try:
            release_idle_asr(request, f"本地短批 {kind} 前让出显存")
            # 租约：整批期间钉住这个托管模型，空闲巡检绝不把正在推理的 27B 卸掉。
            local_model_idle.TRACKER.acquire(config.base_url, config.model)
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
            batch_state["last_result"] = {
                "batch_id": batch_id,
                "kind": kind,
                "status": "done",
                "result": result,
                "finished_at": time.time(),
            }
            return result
        except Exception as exc:
            err_msg = str(getattr(exc, "detail", "") or getattr(exc, "message", "") or exc)
            batch_state["last_result"] = {
                "batch_id": batch_id,
                "kind": kind,
                "status": "error",
                "error": err_msg,
                "finished_at": time.time(),
            }
            if not is_async:
                raise
            return {}
        finally:
            local_model_idle.TRACKER.relinquish(config.base_url, config.model)
            batch_state.pop("active", None)
            batch_state.pop("cancel", None)
            batch_lock.release()

    if not payload.async_mode:
        return _run_body(is_async=False)

    worker = threading.Thread(
        target=_run_body,
        kwargs={"is_async": True},
        daemon=True,
        name=f"local-batch-{batch_id}",
    )
    try:
        worker.start()
    except Exception:
        batch_state.pop("active", None)
        batch_state.pop("cancel", None)
        batch_lock.release()
        raise
    request.state.diag_metrics = {"async": True, "batch_id": batch_id}
    return {
        "ok": True,
        "async": True,
        "batch_id": batch_id,
        "kind": kind,
        "status": "running",
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
        "trace_html": str(recorder.html_path),
    }


@router.get("/api/ai/local-batch/status")
def local_batch_status(request: Request, batch_id: str = "") -> dict:
    """只读查询当前或最近一次本地短批处理状态（供 `--async` + `wait` 单路轮询）。"""
    active = active_local_batch(request.app)
    if active and (not batch_id or active.get("id") == batch_id):
        return {"status": "running", "active": active, "last": None}
    _lock, batch_state = _local_batch_runtime(request.app)
    last = batch_state.get("last_result")
    if isinstance(last, dict) and (not batch_id or last.get("batch_id") == batch_id):
        return {"status": last["status"], "active": None, "last": last}
    return {"status": "idle", "active": None, "last": None}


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
        for entry in glossary_store.load_entities(
            _output_dir(request),
            session.media_path,
            project_dir=session.project_dir or None,
            collection_id=resolve_project_collection_id(request, session),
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
            raise from_ai_error(exc) from exc

        applied = False
        if payload.auto_apply and stats["changed"] > 0:
            updates = {row["i"] - 1: row["after"] for row in items if row["changed"]}
            new_cues = [
                SubtitleCue(
                    start=c.start, end=c.end, text=updates.get(pos, c.text), id=c.id
                )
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
            raise from_ai_error(exc) from exc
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
            raise from_ai_error(exc) from exc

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
                _output_dir(request),
                _media_stem(request, session) or "subtitles",
                project_dir=session.project_dir or None,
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
            raise from_ai_error(exc) from exc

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
            style_profile=resolve_effective_style_profile(
                request,
                session,
                str(payload.style_profile if payload.style_profile is not None else ""),
                empty_means_off=True,
            ),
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
        raise from_ai_error(exc) from exc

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
            ai_indices=set(updates.keys()),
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
