"""AI 生成（润色 / 翻译）任务执行器。"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from ..job_registry import JobManagerBase, JobRecord

log = logging.getLogger("kikusub.server.jobs")


def write_partial_ai_proposal(
    job: JobRecord,
    exc: BaseException,
    ctx: dict,
    out_path: Path,
) -> Path | None:
    """把取消时已完成的分块落成一份**部分提案**；没有已完成块时返回 None。

    「部分」体现在两处：`proposal["partial"] = True`，以及未完成条目的
    `note` 写成「未完成（已停止）」。应用链路照常，因为 `after == before`
    的条目本来就不会改动任何东西。
    """
    from core import ai_polish
    from core.textio import write_text_atomic

    partial = getattr(exc, "partial", None)
    if not partial or not ctx:
        return None
    try:
        proposal = ai_polish.build_partial_proposal(
            ctx["texts"],
            partial,
            ctx["cfg"],
            lang=str(ctx["kwargs"].get("lang") or "ja"),
            entry=str(ctx["kwargs"].get("entry") or "in-app"),
            source_path=str(ctx["kwargs"].get("source_path") or ""),
            texts_b=ctx["kwargs"].get("texts_b"),
            cue_span=ctx["kwargs"].get("cue_span"),
            total_chunks=max(1, len(partial)),
        )
    except Exception:  # noqa: BLE001 - 写部分提案失败不能盖掉「已取消」这个事实
        log.warning("部分提案组装失败 | job=%s", job.id, exc_info=True)
        return None
    if not proposal:
        return None
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(out_path, ai_polish.proposals.dump_proposal(proposal))
    except Exception:  # noqa: BLE001
        log.warning("部分提案写盘失败 | job=%s | %s", job.id, out_path, exc_info=True)
        return None
    return out_path


def _emit_proposals_changed(manager: JobManagerBase, job: JobRecord, kind: str) -> None:
    cb = manager._on_workspace_event
    if cb is None:
        return
    try:
        cb(
            {
                "type": "proposals_changed",
                "session_id": job.session_id,
                "kind": kind,
                "ts": time.time(),
            }
        )
    except Exception:  # noqa: BLE001
        log.debug("发射 proposals_changed 事件失败", exc_info=True)


def run_ai_generation(
    manager: JobManagerBase,
    job: JobRecord,
    session,
    config,
    params: dict,
    out_path: Path,
) -> None:
    from core import (
        ai_client,
        ai_polish,
        ai_proposal,
        ai_translate,
        glossary as glossary_store,
    )
    from core.textio import write_text_atomic

    kind = str(params.get("kind") or "polish")
    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    all_cues = list(getattr(session, "review_cues", []) or [])
    total_cues = len(all_cues)
    span = params.get("cue_span")
    if span and total_cues > 0:
        first = max(1, min(int(span[0]), total_cues))
        last = max(first, min(int(span[1]), total_cues))
    else:
        first, last = 1, total_cues
    # 片段模式：这一段的文本就是提案的 source（digest 只绑这一段），
    # items 的 i 仍是全片序号（界面 #i / 分段回填同一坐标系）。
    cue_span = (first, last) if (first, last) != (1, total_cues) else None
    cues = all_cues[first - 1 : last]
    texts = [cue.text for cue in cues]

    def progress(ratio: float, stage: str) -> None:
        manager._progress(job, ratio, stage)

    # 取消时用它把「已完成的分块」写成部分提案（清单 §2.1：取消不作废）。
    partial_ctx: dict = {}

    # 单槽必须占到最后一步（含写盘）才释放：中途放开会让新任务踩进同一个会话。
    try:
        if not texts:
            raise ai_client.AiError("当前没有可处理的字幕")
        user_glossary_entries = glossary_store.load_entities(
            getattr(config, "output_dir", out_path.parent),
            getattr(session, "media_path", "") or "",
        )
        user_glossary = [entry.to_dict() for entry in user_glossary_entries]
        # 2026-12-11：个人词库已退出提示词注入链路（不再是「润色参考」的一部分）。
        if kind == "translate" and params.get("indices"):
            target_indices = [
                int(i) for i in params["indices"] if 1 <= int(i) <= total_cues
            ]
            if not target_indices:
                raise ai_client.AiError("没有可补译的字幕条目")
            gap_texts = [all_cues[i - 1].text for i in target_indices]
            proposal, warnings, _glossary = ai_translate.run_translate(
                gap_texts,
                config,
                dst_lang=str(params.get("dst_lang") or ""),
                chunk_cues=int(params.get("chunk_cues") or 120),
                context_cues=int(params.get("context_cues") or 0),
                source_path=str(params.get("source_path") or ""),
                user_glossary=user_glossary,
                style_profile=str(params.get("style_profile") or ""),
                cancel=job.token,
                on_progress=progress,
            )
            gap_items = [
                {
                    "i": target_indices[idx],
                    "before": gap_texts[idx],
                    "after": item["after"],
                }
                for idx, item in enumerate(proposal["items"])
            ]
            job.ratio = 1.0
            job.percent = 100
            job.stage = "补译建议已生成"
            job.result = {
                "gap": True,
                "kind": "translate",
                "dst_lang": str(proposal.get("dst_lang") or ""),
                "indices": target_indices,
                "items": gap_items,
                "count": len(gap_items),
                "warnings": list(warnings or [])[:5],
                "pending_apply": True,
            }
            job.status = "done"
            job.finished_at = time.time()
            manager._emit(job, {"type": "done", "job": job.snapshot()})
            log.info("AI 补译完成 | job=%s | %d 条", job.id, len(gap_items))
            return

        if kind == "translate":
            proposal, warnings, _glossary = ai_translate.run_translate(
                texts,
                config,
                dst_lang=str(params.get("dst_lang") or ""),
                chunk_cues=int(params.get("chunk_cues") or 120),
                context_cues=int(params.get("context_cues") or 0),
                source_path=str(params.get("source_path") or ""),
                cue_span=cue_span,
                user_glossary=user_glossary,
                style_profile=str(params.get("style_profile") or ""),
                cancel=job.token,
                on_progress=progress,
            )
        else:
            dual = bool(params.get("dual"))
            alt = getattr(session, "alt_review", None) if dual else None
            if dual and (alt is None or not alt.cues):
                raise ai_client.AiError("当前没有第二版字幕，无法做双源润色")
            polish_kwargs = {
                "chunk_cues": int(params.get("chunk_cues") or 200),
                "context_cues": int(params.get("context_cues") or 0),
                "lang": str(params.get("lang") or "ja"),
                "model": config.model,
                "entry": "in-app",
                "source_path": str(params.get("source_path") or ""),
                "texts_b": [cue.text for cue in alt.cues] if alt is not None else None,
                "cues_a": cues,
                "cues_b": list(alt.cues) if alt is not None else None,
                "cue_span": cue_span,
                "glossary": user_glossary,
                "cancel": job.token,
                "on_progress": progress,
            }
            partial_ctx = {"texts": texts, "cfg": config, "kwargs": polish_kwargs}
            proposal, warnings = ai_polish.run_polish(texts, config, **polish_kwargs)

        changed = sum(1 for item in proposal["items"] if item["after"] != item["before"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(out_path, ai_proposal.dump_proposal(proposal))
        _emit_proposals_changed(manager, job, kind)

        job.ratio = 1.0
        job.percent = 100
        job.stage = "提案已生成"
        job.result = {
            "proposal_path": str(out_path),
            "kind": kind,
            "count": len(texts),
            "range": {"from": first, "to": last, "count": len(texts)} if cue_span else None,
            "changed": changed,
            "chunks": int(proposal.get("chunks") or 1),
            "warnings": list(warnings or [])[:5],
            "pending_apply": True,
            "mode": "dual" if params.get("dual") else "single",
        }
        if kind == "translate":
            job.result["dst_lang"] = str(proposal.get("dst_lang") or "")
            job.result["glossary"] = len(proposal.get("glossary") or [])
        job.status = "done"
        job.finished_at = time.time()
        manager._emit(job, {"type": "done", "job": job.snapshot()})
        log.info(
            "AI %s 完成 | job=%s | %d 条 | 改动 %d 处 | 输出=%s",
            kind,
            job.id,
            len(texts),
            changed,
            out_path.name,
        )
    except (ai_polish.AiPolishCancelled, ai_client.AiCancelled) as exc:
        # 取消**不销毁已完成的工作**：把跑完的块写成部分提案，界面照常能看
        # diff、能把已完成的改动应用掉（清单 §2.1 第三条）。
        partial_path = write_partial_ai_proposal(job, exc, partial_ctx, out_path)
        job.status = "cancelled"
        job.error = "任务已取消"
        job.finished_at = time.time()
        if partial_path:
            job.result = {**(job.result or {}), "partial": True, "proposal_path": str(partial_path)}
            _emit_proposals_changed(manager, job, kind)
        manager._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
        log.info("AI 任务已取消 | job=%s | partial=%s", job.id, bool(partial_path))
    except Exception as exc:  # noqa: BLE001 - 任务失败要变成可读状态，不能抛穿线程
        job.status = "error"
        job.error = str(exc) or exc.__class__.__name__
        job.finished_at = time.time()
        manager._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        log.warning("AI 任务失败 | job=%s | %s", job.id, job.error)
    finally:
        manager._registry.finish(job.token)
