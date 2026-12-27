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
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_arbitrate
from core import ai_client
from core import ai_local_batch
from core import ai_local_model
from core import ai_proposal as proposals
from core import ai_trace
from core import ai_vision
from core.dual_scope import format_clock
from core import evidence_frames
from core import handoff as handoff_store
from core import local_model_idle
from core import sensitive as sensitive_mode
from core import visual_ocr

from . import local_batch_service
from .deps import get_session, media_path as resolve_media_path, note_actor_activity, resolve_scope
from .errors import ApiError, from_ai_error
from .payloads import (
    _media_stem,
    _output_dir,
    ai_settings as _ai_settings,
    arbitrate_target as _arbitrate_target,
)
from .security import require_token
from .sessions import Session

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
    use_vlm: bool = False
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


_format_batch_rate = local_batch_service.format_batch_rate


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
    """画面文字（On-Screen Text）定位、识别与可选安全入轨。

    默认优先走本机 Apple Vision 多帧共识极速直出（零 LM Studio 调用）；``use_vlm=True``
    或非 macOS 回退本机 LM Studio（127.0.0.1），``sensitive`` 模式下响应严格脱敏。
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
    vision_fast = (not payload.use_vlm) and visual_ocr.vision_fallback_available()
    if (not vision_fast or payload.base_url.strip()) and not ai_client.is_loopback_url(resolved_url):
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
    if not vision_fast:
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
            use_vlm=not vision_fast,
            on_exchange=recorder.make_hook(
                kind="vision_ocr",
                extra={"range_tc": range_tc},
            ),
        )
    except (ValueError, visual_ocr.vision_ocr_mac.VisionOcrError) as exc:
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
        "max_vlm_calls": int(payload.max_vlm_calls), "use_vlm": bool(payload.use_vlm),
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
        "model": "apple_vision" if vision_fast else config.model,
        "trace_html": str(recorder.html_path),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "cue_count": len(session.review_cues),
    }



_aligned_b_refs = local_batch_service.aligned_b_refs
_execute_local_batch = local_batch_service.execute_local_batch


@router.post("/api/ai/local-batch")
def local_batch_run(
    payload: LocalBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """本地无审查短批处理引擎：自动选档（2048/4096/8192）+ 单次重载 + 零 Agent 历史。"""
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
        session, request=request, chapter=payload.chapter or None,
        from_time=payload.from_time, to_time=payload.to_time,
        from_index=payload.from_index if explicit_index_range else None,
        to_index=payload.to_index if explicit_index_range else None,
        all_scopes=payload.all_scopes, use_active_scope=True,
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

    local_batch_service.validate_local_batch_guards(
        payload=payload, kind=kind, request=request, session=session,
        cues=cues, first=first, last=last, resolved_scope=resolved_scope,
    )

    settings = _ai_settings(request)
    resolved_url, resolved_model = _local_lm_target(settings, base_url=payload.base_url, model=payload.model)
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    if (is_sensitive or not payload.allow_remote) and not ai_client.is_loopback_url(resolved_url):
        raise HTTPException(
            status_code=403,
            detail="本地短批引擎仅允许本机 LM Studio 地址（127.0.0.1 / localhost），已拦截远程调用",
        )

    config = ai_client.AiConfig(
        base_url=resolved_url, model=resolved_model, api_key="", timeout_s=180.0, allow_no_key=True,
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
    scope_display = (
        f"{raw_scope_label} ({range_tag})" if raw_scope_label and raw_scope_label != range_tag else (raw_scope_label or range_tag)
    )
    batch_stage_name = "translate" if kind == "translate" else ("scan" if kind == "anomaly_scan" else ("structure" if kind == "structure" else "polish"))
    unit_label = "条" if kind == "arbitrate" else ("窗" if kind == "structure" else "批")

    batch_state["cancel"] = cancel_ev
    batch_state["active"] = {
        "id": batch_id, "session_id": str(getattr(session, "id", "") or ""),
        "project_id": str(getattr(session, "project_id", "") or ""),
        "media_name": Path(session.media_path).name if getattr(session, "media_path", "") else "",
        "media_path": str(getattr(session, "media_path", "") or ""),
        "kind": f"local_{kind}", "status": "running", "percent": 0,
        "stage": f"准备本地 {kind}…", "started_at": time.time(), "elapsed_s": 0.0,
        "eta_s": None, "rate_label": "", "scope_label": scope_display,
        "model": config.model, "context_length": payload.context, "cancelable": True,
        "done_batches": 0, "total_batches": 0, "current_range": range_tag,
        "total_items": len(payload.indices) if payload.indices else max(0, last - first + 1),
        "done_items": 0, "changed_so_far": 0, "split_recoveries": 0,
        "last_batch_s": None, "avg_batch_s": None, "trace_html": str(recorder.html_path),
    }

    _on_progress, _on_metrics = local_batch_service.make_batch_callbacks(
        batch_state=batch_state, batch_id=batch_id, request=request, session=session,
        batch_stage_name=batch_stage_name, raw_scope_label=raw_scope_label,
        scope_display=scope_display, unit_label=unit_label,
    )

    request.state.diag_op = f"local_batch.{kind}"
    request.state.diag_params = {
        "from": first, "to": last, "scope_label": (resolved_scope or {}).get("label", ""),
        "batch_size": payload.batch_size, "context": payload.context,
        "dual": bool(payload.dual), "apply": bool(payload.auto_apply),
        "only_missing": bool(payload.only_missing), "only_stale": bool(payload.only_stale),
        "from_anomalies": bool(payload.from_anomalies), "indices_count": len(payload.indices or []),
        "incremental": bool(payload.indices or payload.only_missing or payload.only_stale or payload.from_anomalies),
    }

    def _run_body(*, is_async: bool) -> dict:
        try:
            release_idle_asr(request, f"本地短批 {kind} 前让出显存")
            local_model_idle.TRACKER.acquire(config.base_url, config.model)
            result = _execute_local_batch(
                payload=payload, kind=kind, request=request, session=session, config=config,
                is_sensitive=is_sensitive, recorder=recorder, trace_hook=trace_hook,
                on_progress=_on_progress, on_metrics=_on_metrics, cancel_ev=cancel_ev,
                resolved_first=first, resolved_last=last, resolved_scope=resolved_scope,
                replace_key=f"local_batch:{batch_id}",
            )
            request.state.diag_metrics = {
                "batch_count": result.get("batch_count", 0),
                "completed_batches": result.get("completed_batches", result.get("batch_count", 0)),
                "total_items": result.get("total_items", 0), "changed": result.get("changed", 0),
                "rejected_hallucinations": result.get("rejected_hallucinations", 0),
                "rejected_neighbor_dup": result.get("rejected_neighbor_dup", 0),
                "applied": bool(result.get("applied")), "cancelled": bool(result.get("cancelled")),
                "skipped": bool(result.get("skipped")), "reloaded": bool(result.get("reloaded")),
                "context_length": result.get("context_length"),
            }
            batch_state["last_result"] = {
                "batch_id": batch_id, "kind": kind, "status": "done",
                "result": result, "finished_at": time.time(),
            }
            return result
        except Exception as exc:
            err_msg = str(getattr(exc, "detail", "") or getattr(exc, "message", "") or exc)
            batch_state["last_result"] = {
                "batch_id": batch_id, "kind": kind, "status": "error",
                "error": err_msg, "finished_at": time.time(),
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

    worker = threading.Thread(target=_run_body, kwargs={"is_async": True}, daemon=True, name=f"local-batch-{batch_id}")
    try:
        worker.start()
    except Exception:
        batch_state.pop("active", None)
        batch_state.pop("cancel", None)
        batch_lock.release()
        raise
    request.state.diag_metrics = {"async": True, "batch_id": batch_id}
    return {
        "ok": True, "async": True, "batch_id": batch_id, "kind": kind, "status": "running",
        "sensitive": is_sensitive, "redacted": is_sensitive, "trace_html": str(recorder.html_path),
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
