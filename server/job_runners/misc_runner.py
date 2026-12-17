"""杂项任务执行器：代理压制、模型/资产下载、通用自定义任务。"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from core import proxy
from core.procutil import CommandCancelled

from ..job_registry import JobManagerBase, JobRecord

log = logging.getLogger("kikusub.server.jobs")


def proxy_progress(job: JobRecord, event: dict, manager: JobManagerBase) -> None:
    if (percent := event.get("percent")) is not None:
        # 与转写一致：只取单调最大值，进度条绝不倒走
        job.ratio = max(job.ratio, max(0.0, min(1.0, percent / 100.0)))
        job.percent = int(job.ratio * 100)
    job.stage = str(event.get("stage") or job.stage)
    if (eta := event.get("eta_s")) is not None:
        job.eta_s = round(max(0.0, float(eta)), 2)
    elif job.ratio > 0:
        job.update_telemetry(job.ratio, job.stage)
    manager._emit(
        job,
        {
            "type": "progress",
            **event,
            "job_percent": job.percent,
            "eta_s": job.eta_s,
            "progress_pct": event.get("progress_pct", job.percent),
            "elapsed_s": job.snapshot()["elapsed_s"],
        },
    )


def run_proxy(manager: JobManagerBase, job: JobRecord, media_path: Path, media_id: str = "") -> None:
    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    try:
        result = proxy.run_proxy_job(
            media_path,
            on_progress=lambda event: proxy_progress(job, event, manager),
            cancel_event=job.token,
            output_dir=manager._output_dir,
        )
        job.ratio = 1.0
        job.percent = 100
        job.stage = "代理已就绪"
        job.result = {"proxy": result.to_dict(), "media_id": media_id}
        job.status = "done"
        job.finished_at = time.time()
        manager._emit(job, {"type": "done", "job": job.snapshot()})
        log.info("代理任务完成 | job=%s | %s", job.id, result.path.name)
    except CommandCancelled:
        job.status = "cancelled"
        job.error = "任务已取消"
        job.finished_at = time.time()
        manager._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = str(exc)
        job.finished_at = time.time()
        log.exception("代理任务失败 | job=%s", job.id)
        manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
    finally:
        manager._registry.finish(job.token)


def run_download(manager: JobManagerBase, job: JobRecord, engine_key: str) -> None:
    from core import engines

    spec = engines.get(engine_key)
    run_fetch(
        manager,
        job,
        result_field="engine",
        result_value=engine_key,
        directory=engines.model_dir(spec),
        approx_bytes=spec.approx_bytes,
        unit="GB",
        label="模型",
        ensure=lambda cb: engines.ensure_model(engine_key, progress_cb=cb),
        installed=lambda: engines.is_installed(spec),
        size_fn=lambda: engines.dir_size(engines.model_dir(spec), ttl_s=0),
        log_label=f"engine={engine_key}",
    )


def run_asset_download(manager: JobManagerBase, job: JobRecord, asset_key: str) -> None:
    from core import forced_aligner, vad

    if asset_key == vad.WHISPERSEG_KEY:
        asset = vad.whisperseg_asset()
        directory = Path(asset["model_dir"])
        run_fetch(
            manager,
            job,
            result_field="asset",
            result_value=asset_key,
            directory=directory,
            approx_bytes=int(asset["approx_bytes"]),
            unit="MB",
            label="切分器",
            ensure=lambda cb: vad.ensure_whisperseg(progress_cb=cb),
            installed=lambda: vad.whisperseg_ready(directory),
            size_fn=lambda: vad._dir_bytes(directory),
            log_label=f"asset={asset_key}",
        )
        return

    if asset_key == forced_aligner.ALIGNER_KEY:
        asset = forced_aligner.aligner_asset()
        directory = Path(asset["model_dir"])
        run_fetch(
            manager,
            job,
            result_field="asset",
            result_value=asset_key,
            directory=directory,
            approx_bytes=int(asset["approx_bytes"]),
            unit="GB",
            label="对齐模型",
            ensure=lambda cb: forced_aligner.ensure_aligner(progress_cb=cb),
            installed=lambda: forced_aligner.aligner_ready(directory),
            size_fn=lambda: forced_aligner._dir_bytes(directory),
            log_label=f"asset={asset_key}",
        )
        return

    job.status = "error"
    job.error = f"未知可选资产：{asset_key}"
    job.finished_at = time.time()
    manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
    manager._registry.finish(job.token)


def run_fetch(
    manager: JobManagerBase,
    job: JobRecord,
    *,
    result_field: str,
    result_value: str,
    directory: Path,
    approx_bytes: int,
    unit: str,
    label: str,
    ensure,
    installed,
    size_fn,
    log_label: str,
) -> None:
    """模型/资产下载的共同壳：磁盘增长估进度、done/error 落 job、释放单槽。"""
    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    stop = threading.Event()
    monitor = None
    try:
        if installed():
            job.stage = f"{label}已就绪"
        else:
            expected = max(1, approx_bytes)
            divisor = 1024**3 if unit == "GB" else 1024**2

            def monitor_size() -> None:
                # 下载器不提供可靠进度，靠磁盘增长估算总进度；只报单调值。
                while not stop.wait(0.8):
                    size = size_fn()
                    ratio = min(0.97, 0.02 + size / expected * 0.95)
                    manager._progress(
                        job,
                        ratio,
                        f"正在下载{label} {size / divisor:.2f} / "
                        f"{approx_bytes / divisor:.1f} {unit}",
                    )

            monitor = threading.Thread(
                target=monitor_size, daemon=True, name=f"kikusub-dl-{job.id}"
            )
            monitor.start()

            def on_progress(ratio: float, stage: str) -> None:
                # 下载器只在开始时给一帧「正在连接镜像」，不要用它覆盖磁盘估算
                if stage:
                    job.stage = stage
                    manager._emit(
                        job,
                        {
                            "type": "progress",
                            "ratio": round(job.ratio, 4),
                            "percent": job.percent,
                            "stage": stage,
                        },
                    )

            ensure(on_progress)

        if not installed():
            raise RuntimeError(
                "下载结束后仍没有找到完整权重，请检查网络或代理后重试。"
            )
        stop.set()
        if monitor is not None:
            monitor.join(timeout=2)
        size = size_fn()
        job.ratio = 1.0
        job.percent = 100
        job.stage = f"{label}下载完成"
        job.result = {
            result_field: result_value,
            "installed": True,
            "size_bytes": size,
            "model_dir": str(directory),
        }
        job.status = "done"
        job.finished_at = time.time()
        manager._emit(job, {"type": "done", "job": job.snapshot()})
        log.info(
            "%s下载完成 | %s | size=%.2fMB | dir=%s",
            label,
            log_label,
            size / 1024**2,
            directory,
        )
    except Exception as exc:  # noqa: BLE001
        stop.set()
        job.status = "error"
        job.error = str(exc)
        job.finished_at = time.time()
        log.exception("%s下载失败 | %s", label, log_label)
        manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
    finally:
        stop.set()
        if monitor is not None:
            monitor.join(timeout=1)
        manager._registry.finish(job.token)


def run_custom_job(manager: JobManagerBase, job: JobRecord, fn) -> None:
    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    try:
        result = fn(job, lambda ratio, stage: manager._progress(job, ratio, stage))
        job.ratio, job.percent = 1.0, 100
        job.result = result if isinstance(result, dict) else {}
        job.status = "done"
        job.finished_at = time.time()
        manager._emit(job, {"type": "done", "job": job.snapshot()})
    except CommandCancelled:
        job.status = "cancelled"
        job.error = "任务已取消"
        job.finished_at = time.time()
        manager._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = str(exc) or exc.__class__.__name__
        job.finished_at = time.time()
        manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
    finally:
        manager._registry.finish(job.token)
