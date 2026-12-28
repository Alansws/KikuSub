"""台本强制对齐任务执行器（复用 `JobManager` 单槽锁与 WS 广播）。

职责边界：
- 真正的对齐算法在 `core.script_align`；
- 这里只负责把一次对齐任务挂到单槽上、把进度转成 `JobManager` 事件，
  完成后**原子写入会话**（`Session.replace_review` 一步 ⌘Z）并把异常项合并进
  `session.qa_payload`（同时落盘 `.qa.json`，保证 `/api/qa` 读回一致）；
- 无论成功 / 失败 / 取消，`finally` 里都卸载 `core.forced_aligner.LAYER` 并
  `idle.touch()`，守住内存生命周期（见 `docs/contracts/in-progress.md`）。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from core import script_align
from core.audit import load_audit_payload, write_audit_payload
from core.forced_aligner import ALIGNER_LABEL

from .jobs import JobRecord

log = logging.getLogger("kikusub.server.script_align")


def _release_aligner(manager, engine_key: str) -> None:
    """任务收尾：卸掉强制对齐权重并刷新 ASR 空闲计时（不抛异常）。"""
    try:
        from core import forced_aligner

        forced_aligner.LAYER.unload()
    except Exception:  # noqa: BLE001 - 收尾失败不能覆盖任务结果
        log.debug("卸载 Qwen3-ForcedAligner 失败", exc_info=True)
    idle = getattr(manager, "idle", None)
    if idle is not None and engine_key:
        try:
            idle.touch(engine_key)
        except Exception:  # noqa: BLE001
            log.debug("刷新 ASR 空闲计时失败", exc_info=True)


def start_script_align_job(
    manager,
    *,
    session,
    media_path: str | Path,
    lines: list[str] | list[dict],
    cfg: script_align.ScriptAlignConfig,
    session_id: str = "",
    loop=None,
    actor: str = "",
    label: str = "",
) -> JobRecord:
    """提交一次台本强制对齐任务（单槽；冲突由 `JobManager` 抛 `JobConflict`）。"""
    media = Path(media_path)
    job_label = label or f"台本强制对齐（{len(lines)} 行）"

    def run(job: JobRecord, progress) -> dict:
        try:
            result = script_align.run_script_alignment(
                media,
                lines,
                cfg,
                on_progress=progress,
                cancel_event=job.token,
            )
            cues = list(result.cues)
            label_text = f"台本强制对齐（{len(cues)} 条）"
            source = {
                "kind": "script_align",
                "name": media.name,
                "path": str(media),
                "job_id": job.id,
                "at": time.time(),
                "preset": cfg.preset,
                "engine": "script_align",
            }
            qa_items = script_align.build_script_qa_items(
                result.unmatched_lines, result.extra_audio_spans, cues
            )
            if session is not None:
                session.latest_cues = list(cues)
                session.replace_review(cues, label=label_text, source=source)
                pdir = getattr(session, "project_dir", None) or None
                existing = session.qa_payload or load_audit_payload(media, project_dir=pdir)
                payload = script_align.merge_script_qa_payload(
                    existing, media.name, qa_items, cue_count=len(cues)
                )
                try:
                    write_audit_payload(media, payload, project_dir=pdir)
                except Exception:  # noqa: BLE001 - 落盘失败不挡住会话写回
                    log.debug("台本对齐质检队列落盘失败", exc_info=True)
                session.set_qa_payload(payload, bump=True)
                if actor:
                    session.note_activity(
                        source=actor,
                        label=label_text,
                        category="transcribe",
                        stage="script_align",
                        scope_label=job.scope_label,
                    )
            data = result.to_dict()
            data.update(
                {
                    "label": label_text,
                    "unmatched": len(result.unmatched_lines),
                    "extra_speech": len(result.extra_audio_spans),
                    "qa_pending": len(qa_items),
                    "reused_existing_cues": bool(cfg.anchor_segments),
                }
            )
            return data
        except script_align.ScriptAlignCancelled as exc:
            from core.procutil import CommandCancelled

            raise CommandCancelled([str(exc)]) from exc
        finally:
            _release_aligner(manager, str(cfg.engine or "whisper"))

    return manager.start_custom_job(
        "script-align",
        job_label,
        run,
        session_id=session_id,
        loop=loop,
        model=ALIGNER_LABEL,
        session=session,
        media_path=media,
    )
