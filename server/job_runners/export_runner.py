"""成片导出任务执行器。"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from core.procutil import CommandCancelled

from .. import payloads
from ..job_registry import JobManagerBase, JobRecord

log = logging.getLogger("kikusub.server.jobs")


def run_export(
    manager: JobManagerBase,
    job: JobRecord,
    media_path: Path,
    info,
    options,
    cues,
    translation_texts: list[str],
    out_dir: Path,
    chapters: list | None = None,
    session=None,
    actor: str = "",
) -> None:
    from core import video_export

    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    try:
        def on_progress(ratio: float, stage: str, extra: dict) -> None:
            ratio = max(job.ratio, max(0.0, min(1.0, float(ratio))))
            job.ratio = ratio
            job.percent = int(ratio * 100)
            job.stage = str(stage or job.stage)
            # 字段白名单在 `payloads.export_progress_payload`（唯一实现）：
            # 这里不再逐个 if，新增读数只改那一处。
            manager._emit(
                job,
                payloads.export_progress_payload(ratio, job.percent, job.stage, extra),
            )

        result = video_export.run_export(
            media_path,
            cues,
            info,
            options,
            out_dir,
            translation_texts=translation_texts,
            chapters=list(chapters or []),
            on_progress=on_progress,
            cancel_event=job.token,
        )
        job.ratio = 1.0
        job.percent = 100
        outputs = list(result.get("outputs") or [])
        job.stage = f"已按章导出 {len(outputs)} 个文件" if len(outputs) > 1 else "成片已导出"
        job.result = result
        job.status = "done"
        job.finished_at = time.time()
        if actor and session is not None:
            session.note_activity(
                source=actor,
                label=(
                    f"导出成片完成：{result.get('name') or Path(media_path).name}"
                    f"（按章拆分 {len(outputs)} 个文件）"
                    if len(outputs) > 1
                    else f"导出成片完成：{result.get('name') or Path(media_path).name}"
                ),
                category="export",
                stage="export",
                scope_label=job.scope_label,
                delta=f"{float(result.get('size') or 0) / 1024**2:.1f} MB",
            )
        manager._emit(job, {"type": "done", "job": job.snapshot()})
        log.info(
            "成片导出完成 | job=%s | %s | %.1f MB | %.1fs%s",
            job.id,
            result.get("name"),
            float(result.get("size") or 0) / 1024**2,
            float(result.get("elapsed") or 0),
            f" | 按章拆分 {len(outputs)} 个文件" if len(outputs) > 1 else "",
        )
    except CommandCancelled:
        job.status = "cancelled"
        job.error = "任务已取消"
        job.finished_at = time.time()
        manager._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = str(exc) or exc.__class__.__name__
        job.finished_at = time.time()
        log.warning("成片导出失败 | job=%s | %s", job.id, job.error)
        manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
    finally:
        manager._registry.finish(job.token)
