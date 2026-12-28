"""sidecar 退出时的内核收尾（内存生命周期专项 Phase 0）。

为什么单独成模块：`server/jobs.py` 已经顶到红线 11 的行数预算，而退出收尾需要
「停巡检线程 → 卸 ASR 引擎 → 卸共享缓存（VAD / 对齐器）→ 卸托管本地模型」这一串
动作。放在这里既不占预算，也让 `tests/test_server_shutdown.py` 能直接驱动它，
不必为了验证关机去起一个真的 FastAPI。

顺序不能改：**先停巡检线程**再卸载。反过来的话，卸载过程中巡检线程可能又对
同一个引擎调一次 `release()`（真机上是 `NoneType` 事故的同款竞态）。
"""

from __future__ import annotations

import logging

log = logging.getLogger("kikusub.server")


def _release_shared_fallback(summary: dict) -> None:
    try:
        from core.shared_release import release_shared_caches

        summary["shared"] = list(release_shared_caches() or [])
    except Exception as exc:  # noqa: BLE001
        summary["errors"].append(f"shared:{exc}")
        log.warning("退出时释放共享缓存失败", exc_info=True)


def shutdown_kernel(app, *, reason: str = "应用正在退出") -> dict:
    """停掉后台巡检并卸载全部已加载模型；返回可写进日志的摘要。

    任何一步失败都只记日志、不抛——退出路径上抛异常会让 sidecar 卡在
    `lifespan` 收尾里，Electron 那边就表现为「⌘Q 之后内核还活着」。
    """
    summary: dict = {"asr": [], "shared": [], "local_llm": [], "errors": []}

    jobs = getattr(app.state, "jobs", None)
    idle = getattr(jobs, "idle", None) if jobs is not None else None
    if idle is not None and hasattr(idle, "shutdown_report"):
        try:
            report = idle.shutdown_report(reason) or {}
            summary["asr"] = list(report.get("released") or [])
            summary["shared"] = list(report.get("shared") or [])
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"asr:{exc}")
            log.warning("退出时卸载 ASR 引擎失败", exc_info=True)
            _release_shared_fallback(summary)
    elif idle is not None and hasattr(idle, "shutdown"):
        try:
            summary["asr"] = list(idle.shutdown(reason) or [])
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"asr:{exc}")
            log.warning("退出时卸载 ASR 引擎失败", exc_info=True)
            _release_shared_fallback(summary)
    else:
        if idle is not None and hasattr(idle, "stop"):
            try:
                idle.stop()
            except Exception:  # noqa: BLE001
                log.warning("退出时停止空闲巡检失败", exc_info=True)
        _release_shared_fallback(summary)

    try:
        from core import local_model_idle

        tracker = getattr(app.state, "local_models", None) or local_model_idle.TRACKER
        if hasattr(tracker, "stop"):
            tracker.stop()
        result = (
            tracker.unload_managed(timeout=2.0, respect_policy=True)
            if hasattr(tracker, "unload_managed")
            else {}
        )
        summary["local_llm"] = list(result.get("unloaded") or [])
        if not result.get("ok", True):
            summary["errors"].append(f"local_llm:{result.get('reason') or 'failed'}")
    except Exception as exc:  # noqa: BLE001
        summary["errors"].append(f"local_llm:{exc}")
        log.warning("退出时卸载托管本地模型失败", exc_info=True)

    if summary["asr"] or summary["shared"] or summary["local_llm"]:
        log.info(
            "退出收尾 | asr=%s | shared=%s | local_llm=%s",
            ",".join(summary["asr"]) or "(无)",
            ",".join(summary["shared"]) or "(无)",
            ",".join(summary["local_llm"]) or "(无)",
        )
    return summary
