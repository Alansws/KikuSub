"""内存与模型状态路由（内存生命周期专项 Phase 0）。

为什么单独开一个 `routes_memory.py` 而不是塞进 `routes_ai.py`：后者已经顶到
红线 11 的 3227 行预算，加 1 行都会让 CI 红；而这三条接口属于「运行环境」域，
不是 AI 提案域。

三条接口对应方案 §3 的「释放时机契约」第 4/5 条：

- `GET  /api/system/memory` —— 设置页「本机总览」：sidecar RSS、整机物理/可用
  内存、已加载模型清单（asr / vad / punc / aligner / demucs / tts / local_llm）
  与各自空闲倒计时。**只读**，不加载任何模型（看状态不该把 torch 拉起来）。
- `POST /api/system/release-memory` —— 一键释放全部空闲模型，返回释放前后 RSS。
- `POST /api/ai/local-model/unload` —— 卸载本机 LM Studio 的模型实例。
  `managed_only=true` 只卸 KikuSub 托管加载的（退出路径用），`false` 卸配置里
  指定的那个模型（设置页手动按钮用）。

红线 P4：本模块不 import 任何 `server.routes_*` 的私有符号；跨路由共享的
`arbitrate_target` 走 `server.payloads`。
"""

from __future__ import annotations

import logging
import sys

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_local_model
from core import local_model_idle
from core import mem_cleanup
from core import settings as settings_store

from .payloads import arbitrate_target
from .security import require_token
from . import warmup as warmup_mod

log = logging.getLogger("kikusub.server")

router = APIRouter(dependencies=[Depends(require_token)])


class LocalModelUnloadRequest(BaseModel):
    base_url: str = ""
    model: str = ""
    managed_only: bool = False
    reason: str = ""
    timeout_s: float = Field(default=15.0, ge=1.0, le=60.0)


class ReleaseMemoryRequest(BaseModel):
    include_local_llm: bool = True
    include_tts: bool = True


# --------------------------------------------------------------------------- 状态


def _tracker(request: Request) -> local_model_idle.LocalModelIdleTracker:
    tracker = getattr(request.app.state, "local_models", None)
    return tracker if tracker is not None else local_model_idle.TRACKER


def _settings(request: Request) -> dict:
    path = getattr(request.app.state, "settings_path", None)
    return settings_store.load_settings(path)


def _asr_rows(app) -> list[dict]:
    """已加载的 ASR 引擎（含空闲倒计时）。只读 `EngineIdleReleaser`，不碰权重。"""
    jobs = getattr(app.state, "jobs", None)
    idle = getattr(jobs, "idle", None) if jobs is not None else None
    if idle is None or not hasattr(idle, "snapshot"):
        return []
    rows: list[dict] = []
    try:
        from core import engines as engine_registry

        # 只有被 touch 过的引擎才会出现在 snapshot 里，那时 pipeline 必然已 import；
        # 这里再判一次是为了不在冷启动的诊断请求里把 torch 拉起来。
        pipeline = sys.modules.get("core.pipeline")
        for item in idle.snapshot():
            key = str(item.get("key") or "")
            label = key
            try:
                label = engine_registry.get(key).short_label if key in engine_registry.KEYS else key
            except Exception:  # noqa: BLE001 - 标签只是展示用
                label = key
            ready = False
            if pipeline is not None:
                try:
                    ready = bool(getattr(pipeline.resolve_engine(key), "ready", False))
                except Exception:  # noqa: BLE001
                    ready = False
            rows.append(
                {
                    "key": "asr",
                    "engine": key,
                    "label": label,
                    "loaded": ready,
                    "in_use": bool(item.get("in_use")),
                    "idle_s": item.get("idle_s"),
                    "idle_remaining_s": item.get("idle_remaining_s"),
                }
            )
            # FireRedPunc 挂在 FireRed 引擎实例上（不是独立单例），所以顺带报一次。
            if pipeline is not None:
                try:
                    punc = getattr(pipeline.resolve_engine(key), "_punc", None)
                    if punc is not None:
                        rows.append(
                            {
                                "key": "punc",
                                "label": "FireRedPunc 标点",
                                "loaded": bool(getattr(punc, "ready", False)),
                            }
                        )
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001 - 诊断接口永远不该 500
        log.debug("读取 ASR 空闲状态失败", exc_info=True)
    if not rows:
        # 没有任何引擎被 touch 过也要有一行：设置页要显示「当前无常驻模型」。
        rows.append(
            {
                "key": "asr",
                "engine": "",
                "label": "ASR 引擎",
                "loaded": False,
                "in_use": False,
                "idle_s": None,
                "idle_remaining_s": None,
            }
        )
    return rows


def _optional_rows() -> list[dict]:
    """共享模型与可分离模型：**只看 `sys.modules`**，绝不为「看状态」去 import。

    `core.align_layer` 顶层会 import `core.qwen_ctc` → torch/transformers
    （约 7 秒、350–600 MB）。一个只做字幕核对的会话里这些模块根本没被 import 过，
    也就不可能有模型驻留——直接报「未加载」既准确又零开销。
    """
    rows: list[dict] = []

    def probe_module(key: str, label: str, module_name: str, attr: str) -> None:
        module = sys.modules.get(module_name)
        loaded = module is not None and getattr(module, attr, None) is not None
        rows.append({"key": key, "label": label, "loaded": loaded})

    def probe_layer(key: str, label: str, module_name: str) -> None:
        module = sys.modules.get(module_name)
        layer = getattr(module, "LAYER", None) if module is not None else None
        rows.append(
            {"key": key, "label": label, "loaded": bool(getattr(layer, "ready", False))}
        )

    probe_module("vad", "Silero VAD", "core.vad", "_silero_model")
    probe_module("whisperseg", "WhisperSeg 切分器", "core.vad", "_whisperseg_bundle")
    probe_layer("aligner", "CTC 对齐层", "core.align_layer")
    probe_layer("forced_aligner", "Qwen3 强制对齐", "core.forced_aligner")
    probe_module("demucs", "Demucs 人声分离", "core.separate", "_MODEL")
    return rows


def _tts_row(app) -> dict:
    tts = getattr(app.state, "tts", None)
    loaded_engines: list[str] = []
    try:
        if tts is not None and hasattr(tts, "loaded_clone_engines"):
            loaded_engines = list(tts.loaded_clone_engines())
        elif bool(getattr(getattr(tts, "clone", None), "loaded", False)):
            loaded_engines = ["omnivoice"]
    except Exception:  # noqa: BLE001
        loaded_engines = []
    labels = {"zonos3": "ZONOS3 极速", "omnivoice": "OmniVoice"}
    suffix = " / ".join(labels.get(k, k) for k in loaded_engines)
    label = f"TTS 克隆音色（{suffix}）" if suffix else "TTS 克隆音色"
    return {"key": "tts", "label": label, "loaded": bool(loaded_engines), "engines": loaded_engines}


def _local_llm_rows(request: Request) -> list[dict]:
    rows = []
    for item in _tracker(request).entries():
        rows.append(
            {
                "key": "local_llm",
                "label": f"LM Studio · {item['model']}",
                "loaded": True,
                "model": item["model"],
                "base_url": item["base_url"],
                "in_use": item["in_use"],
                "idle_s": item["idle_s"],
                "idle_remaining_s": item["idle_remaining_s"],
            }
        )
    return rows


def _idle_policy(request: Request) -> dict:
    current = _settings(request)
    auto = current.get("auto_unload_local_llm_on_quit")
    tracker = _tracker(request)
    jobs = getattr(request.app.state, "jobs", None)
    idle = getattr(jobs, "idle", None) if jobs is not None else None
    asr_seconds = 180
    if idle is not None and hasattr(idle, "idle_seconds"):
        try:
            asr_seconds = int(float(idle.idle_seconds))
        except (TypeError, ValueError):
            pass
    enabled = bool(getattr(tracker, "enabled", False))
    local_llm_seconds = int(float(tracker.idle_seconds)) if enabled else 0
    return {
        "asr_seconds": asr_seconds,
        "tts_seconds": 300,
        "local_llm_seconds": local_llm_seconds,
        "local_llm_auto_unload": enabled,
        "auto_unload_local_llm_on_quit": bool(
            getattr(tracker, "unload_on_quit", auto if isinstance(auto, bool) else True)
        ),
    }


@router.get("/api/system/memory")
def system_memory(request: Request) -> dict:
    """当前内存与模型状态（只读；不加载任何模型）。"""
    loaded = _asr_rows(request.app) + _optional_rows() + [_tts_row(request.app)]
    loaded += _local_llm_rows(request)
    physical = mem_cleanup.physical_memory_mb()
    return {
        "rss_mb": mem_cleanup.process_rss_mb(),
        "physical": physical,
        "torch_loaded": mem_cleanup.torch_loaded(),
        "warmup": warmup_mod.status(request.app),
        "loaded": loaded,
        "loaded_count": sum(1 for row in loaded if row.get("loaded")),
        "idle": _idle_policy(request),
    }


@router.post("/api/system/warmup")
def system_warmup(request: Request) -> dict:
    """按需预热推理内核（幂等）。

    内存生命周期 Phase 1：启动即 `import torch` 会白吃 350–600 MB，所以改由
    真正要用内核的界面（转写 / 引擎选择）在进入时调一次。重复调用不会叠加线程，
    也不会重新加载已经加载好的权重。
    """
    started = warmup_mod.warmup_async(request.app)
    return {"ok": True, "started": started, **warmup_mod.status(request.app)}


# --------------------------------------------------------------------------- 释放


def _release_all(request: Request, *, include_local_llm: bool, include_tts: bool) -> dict:
    before = mem_cleanup.process_rss_mb()
    released: dict = {"asr": [], "shared": [], "tts": False, "local_llm": []}
    jobs = getattr(request.app.state, "jobs", None)
    idle = getattr(jobs, "idle", None) if jobs is not None else None
    if idle is not None and hasattr(idle, "release_now_report"):
        try:
            report = idle.release_now_report("用户手动释放模型内存") or {}
            released["asr"] = list(report.get("released") or [])
            released["shared"] = list(report.get("shared") or [])
        except Exception:  # noqa: BLE001
            log.warning("手动释放 ASR 引擎失败", exc_info=True)
    elif idle is not None and hasattr(idle, "release_now"):
        try:
            released["asr"] = list(idle.release_now("用户手动释放模型内存") or [])
        except Exception:  # noqa: BLE001
            log.warning("手动释放 ASR 引擎失败", exc_info=True)
    else:
        try:
            from core.shared_release import release_shared_caches

            released["shared"] = list(release_shared_caches() or [])
        except Exception:  # noqa: BLE001
            log.warning("手动释放共享缓存失败", exc_info=True)
    if include_tts:
        tts = getattr(request.app.state, "tts", None)
        if tts is not None and hasattr(tts, "release"):
            try:
                tts.release("用户手动释放模型内存")
                released["tts"] = True
            except Exception:  # noqa: BLE001
                log.warning("手动释放 TTS 失败", exc_info=True)
    if include_local_llm:
        try:
            released["local_llm"] = [
                item["model"]
                for item in _tracker(request).release_now("用户手动释放模型内存")
            ]
        except Exception:  # noqa: BLE001
            log.warning("手动释放本地模型失败", exc_info=True)
    trim = mem_cleanup.release_accelerator_memory()
    return {
        "ok": True,
        "released": released,
        "rss_before_mb": before,
        "rss_after_mb": trim.get("rss_mb", mem_cleanup.process_rss_mb()),
        "freed_mb": round(max(0.0, before - float(trim.get("rss_mb") or 0.0)), 1),
        "trim": trim,
    }


@router.post("/api/system/release-memory")
def release_memory(request: Request, payload: ReleaseMemoryRequest | None = None) -> dict:
    """一键释放全部空闲模型 + 归还加速器缓存，返回释放前后 RSS 对比。"""
    body = payload or ReleaseMemoryRequest()
    return _release_all(
        request, include_local_llm=body.include_local_llm, include_tts=body.include_tts
    )


@router.post("/api/ai/local-model/unload")
def local_model_unload(payload: LocalModelUnloadRequest, request: Request) -> dict:
    """卸载本机 LM Studio 的模型实例。

    `managed_only=True`（退出路径）：只卸 KikuSub 托管加载过的模型，绝不误杀
    用户在 LM Studio 里自己跑的别的模型；此时 `model` 为空也能工作。
    `managed_only=False`（设置页按钮）：卸配置里指定的那个模型，无论是否托管。
    """
    tracker = _tracker(request)
    if payload.managed_only:
        respect_policy = (payload.reason or "").strip().lower() == "quit"
        result = tracker.unload_managed(
            timeout=payload.timeout_s, respect_policy=respect_policy
        )
        return {**result, "managed_only": True}

    base_url, model, _override = arbitrate_target(_settings(request))
    resolved_url = (payload.base_url or "").strip() or base_url
    resolved_model = (payload.model or "").strip() or model
    if not resolved_url:
        raise HTTPException(status_code=422, detail="还没有配置本机 LM Studio 服务地址")
    try:
        result = ai_local_model.unload(
            resolved_url,
            resolved_model,
            timeout=payload.timeout_s,
        )
    except ai_local_model.LocalModelError as exc:
        raise HTTPException(status_code=422, detail=exc.args[0]) from exc
    tracker.forget(resolved_url, resolved_model)
    return {**result, "managed_only": False}
