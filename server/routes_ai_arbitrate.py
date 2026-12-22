"""单句 AI 判定与单句补译路由（2026-12-14 T6 从 routes_ai.py 拆出，红线 11）。

与 `routes_ai.py` 共用 `routes_ai_local.router`（单次注册），不反向 import 其它路由模块。
"""

from __future__ import annotations

import time

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_arbitrate, ai_client, ai_translate_cue

from .collection_context import resolve_effective_style_profile
from .deps import get_session
from .errors import ApiError, from_ai_error
from .payloads import ai_settings as _ai_settings, arbitrate_target as _arbitrate_target
from .routes_ai_local import make_trace_recorder, release_idle_asr, router
from .sessions import Session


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
    #: 风格分组（空串 = 关闭）。单句补译此前完全没接风格库，补一句的口吻
    #: 与整片精修过的风格对不上（用户 2026-12-13 报障的 S-B3）。
    style_profile: str = ""


@router.post("/api/ai/arbitrate")
def arbitrate_cue(payload: ArbitrateRequest, request: Request) -> dict:
    """单句 AI 判定：只回文本，不落盘、不改字幕、不进历史。"""
    settings = _ai_settings(request)
    if not settings.get("ai_enabled"):
        raise ApiError("AI_DISABLED")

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
        raise ApiError("AI_BAD_OUTPUT", message=exc.message, status=422) from exc

    # Qwen3 系推理模型默认把答案写进 reasoning_content、content 为空；/no_think
    # 是它认识的软开关。只对 model 名带 qwen/think 的模型追加，避免影响其它模型。
    model_lower = config.model.lower()
    use_note_first = bool(hint or has_history)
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
        note_first=use_note_first,
    )
    # 本地推理模型（尤其 Qwen3 系）用 assistant 前缀把输出钉成 JSON；云端模型
    # 走正常 JSON 模式，避免个别网关不接受 assistant 预填。
    prefill = (
        ('{"note": "' if use_note_first else '{"text": "')
        if ai_client.is_local_url(base_url)
        else ""
    )
    trace_hook = None
    if ai_client.is_loopback_url(base_url):
        release_idle_asr(request, "本地单句判定前让出显存")
        bound_session = getattr(request.state, "session", None)
        trace_hook = make_trace_recorder(request, bound_session).make_hook(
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
        raise ApiError(
            from_ai_error(exc).code,
            message=detail,
            status=424 if exc.status in (401, 403) else 502,
        ) from exc
    except ai_arbitrate.ArbitrationError as exc:
        raise ApiError("AI_BAD_OUTPUT", message=f"模型返回格式不正确：{exc}") from exc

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
        raise ApiError("AI_DISABLED")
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
        raise ApiError("AI_BAD_OUTPUT", message=exc.message, status=422) from exc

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
            style_profile=resolve_effective_style_profile(
                request,
                session,
                str(payload.style_profile if payload.style_profile is not None else ""),
                empty_means_off=True,
            ),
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
        raise ApiError("AI_BAD_OUTPUT", message=f"模型返回格式不正确：{exc}") from exc

    return {
        **result,
        "lang": lang,
        "model": config.model,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }
