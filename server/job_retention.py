"""已完成任务的结果裁剪（内存生命周期专项 Phase 1）。

为什么需要：`server/jobs.py` 的 `JOB_RETENTION = 64` 会保留 64 条完整 `job.result`。
一条整片转写的结果里带着全部字幕（`cues`）、质检表（`table`）、审计载荷
（`audit_payload`）、急救候选（`rescue`）——2 小时影片大约 3–8 MB，64 条就是
200–500 MB 常驻 Python 堆，而且**这些数字随处理影片数量单调上涨**。现场表现为
「连续做了一晚，活动监视器里的 sidecar 从 90 MB 涨到 600 MB」。

为什么要裁剪而不是直接丢弃：`latest_completed()`（`/api/report` 与前端恢复上次
结果）依赖**最近几条**的完整结果；而更早的任务只剩「翻历史记录」的价值——用户
要看的是标题、状态、时间、错误信息，不是当初那几千条字幕。

所以策略是：**最近 `RETAIN_FULL` 条保持完整，更早的裁成摘要**，并把被裁掉的
键名记在 `result["trimmed"]` 里，读的时候一眼能看出「这条被裁过、不是真的没有」。

本模块不 import `server.jobs`（避免循环依赖），只操作传进来的记录对象。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

log = logging.getLogger("kikusub.server.jobs")

#: 保留完整结果的已完成任务条数。4 条覆盖「刚转完、刚导出、刚对比、刚双引擎」。
RETAIN_FULL = 4

#: 结果里占内存的大字段。裁掉它们不影响「这条任务是什么、成没成功」。
HEAVY_KEYS = (
    "cues",
    "table",
    "audit_payload",
    "rescue",
    "gaps",
    "windows",
    "segments",
    "candidates",
    "report",
)

#: 摘要里保留的字段：够列表页与报告入口显示，体积恒定。
KEEP_KEYS = (
    "media_id",
    "media_path",
    "cue_count",
    "count",
    "export_dir",
    "export_path",
    "srt_path",
    "dst_lang",
    "src_lang",
    "engine",
    "model",
    "dry_run",
    "partial",
    "proposal_path",
    "rejected_reason",
    "quality",
    "applied",
    "clipped_to_gap",
)


def _finished(job) -> bool:
    return bool(getattr(job, "finished_at", 0.0))


def prune_jobs(jobs: dict, retention: int, *, keep_full: int = RETAIN_FULL) -> None:
    """按条数淘汰 + 按体积裁剪：`JobManager._prune_locked` 的全部逻辑。

    拆到这里是为了 `server/jobs.py` 不再增长（它顶在红线 11 的行数预算上）。
    """
    if len(jobs) > retention:
        finished = sorted(
            (job for job in jobs.values() if job.finished_at),
            key=lambda job: job.finished_at,
        )
        for job in finished[: len(jobs) - retention]:
            jobs.pop(job.id, None)
    trim_finished_results(jobs.values(), keep=keep_full)


def trim_finished_results(jobs: Iterable, *, keep: int = RETAIN_FULL) -> list[str]:
    """把除最近 `keep` 条之外已完成任务的结果裁成摘要；返回被裁的 job id。

    只处理 `finished_at` 非 0 的记录：正在跑的任务结果随时会被写入，裁它等于
    让 worker 往一个已经删掉字段的 dict 里更新（`job.result.update(...)` 会炸）。
    """
    finished = [job for job in jobs if _finished(job)]
    if len(finished) <= keep:
        return []
    finished.sort(key=lambda job: getattr(job, "finished_at", 0.0), reverse=True)
    trimmed: list[str] = []
    for job in finished[keep:]:
        result = getattr(job, "result", None)
        if not isinstance(result, dict):
            continue
        if result.get("trimmed"):
            continue
        dropped = [key for key in HEAVY_KEYS if key in result]
        if not dropped:
            continue
        summary = {key: result[key] for key in KEEP_KEYS if key in result}
        summary["trimmed"] = dropped
        job.result = summary
        trimmed.append(getattr(job, "id", ""))
    if trimmed:
        log.info(
            "已裁剪历史任务结果 | %d 条 | 保留完整 %d 条",
            len(trimmed),
            keep,
        )
    return trimmed
