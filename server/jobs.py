"""异步任务门面：向后兼容保留 `JobManager`、`JobRecord` 与全部对外符号。

状态注册与订阅已拆至 `server/job_registry.py`，各类任务执行器已拆至
`server/job_runners/`。测试对 `server.jobs.*` 的导入与打桩均继续有效。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from .job_registry import (
    EVENT_HISTORY,
    JOB_RETENTION,
    TERMINAL_EVENTS,
    JobConflict,
    JobManagerBase,
    JobNotFound,
    JobRecord,
)
from .job_runners import (
    _clamp_fresh_to_kept,
    apply_alt_review,
    apply_cues,
    dry_run_summary,
    first_cue_in_range,
    merge_replace_range,
    proxy_progress,
    rescue_baseline_text,
    resolve_engine,
    run_ai_generation,
    run_asset_download,
    run_compare,
    run_custom_job,
    run_download,
    run_dual,
    run_export,
    run_fetch,
    run_proxy,
    run_transcribe,
    target_cue_index,
    transcribe_windows_separated,
    write_partial_ai_proposal,
)

__all__ = [
    "EVENT_HISTORY",
    "JOB_RETENTION",
    "TERMINAL_EVENTS",
    "JobConflict",
    "JobManager",
    "JobNotFound",
    "JobRecord",
    "_clamp_fresh_to_kept",
    "first_cue_in_range",
    "merge_replace_range",
    "target_cue_index",
]


class JobManager(JobManagerBase):
    """对外任务管理器门面：保留原有 `start_*` 与 `_run_*` 接口。"""

    def _pmeta(self, session=None, media_path: Path | str | None = None, session_id: str = "", **extra) -> dict:
        mp = str(extra.get("media_path") or (getattr(session, "media_path", "") if session is not None else "") or media_path or "")
        pid = str(extra.get("project_id") or (getattr(session, "project_id", "") if session is not None else "") or (session_id if str(session_id).startswith("prj_") else ""))
        return {
            "project_id": pid,
            "media_name": str(extra.get("media_name") or (Path(mp).name if mp else "")),
            "media_path": mp,
        }

    def start_transcribe(
        self,
        request,
        *,
        session=None,
        apply: str = "replace",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        checkpoint_label: str | None = None,
        actor: str = "",
        scope_label: str = "",
        reject_noisy: bool = False, reject_weak: bool = False, drop_noisy_cues: bool = False, silent_finish: bool = False,
    ) -> JobRecord:
        from core import engines as engine_registry

        eng_key = str(getattr(request, "engine_key", "") or "")
        eng_label = engine_registry.get(eng_key).short_label if eng_key in engine_registry.KEYS else eng_key
        eff_scope = str(scope_label or "").strip()
        if not eff_scope and session is not None and isinstance(getattr(session, "active_scope", None), dict):
            eff_scope = str(session.active_scope.get("label") or "").strip()
        job = self._launch(
            "transcribe", str(request.media_path.name), session_id, loop,
            scope_label=eff_scope, model=eng_label, silent_finish=silent_finish, **self._pmeta(session, request.media_path),
        )
        self._spawn(
            self._run_transcribe,
            job,
            request,
            session,
            apply,
            checkpoint_label,
            actor,
            reject_noisy,
            reject_weak,
            drop_noisy_cues,
        )
        return job

    def start_dual(
        self,
        primary_request,
        secondary_request,
        *,
        session=None,
        apply: str = "replace",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        actor: str = "", scope_label: str = "", silent_finish: bool = False,
    ) -> JobRecord:
        """一个 job 内顺序跑两个引擎：Pass A 主稿，Pass B 第二列只读。"""
        from core import engines as engine_registry

        primary = engine_registry.get(primary_request.engine_key).short_label
        secondary = engine_registry.get(secondary_request.engine_key).short_label
        eff_scope = str(scope_label or "").strip()
        if not eff_scope and session is not None and isinstance(getattr(session, "active_scope", None), dict):
            eff_scope = str(session.active_scope.get("label") or "").strip()
        job = self._launch(
            "dual", f"{primary} → {secondary}", session_id, loop,
            scope_label=eff_scope, model=f"{primary} → {secondary}", silent_finish=silent_finish, **self._pmeta(session, primary_request.media_path),
        )
        self._spawn(self._run_dual, job, primary_request, secondary_request, session, apply, actor)
        return job

    def start_compare(
        self,
        media_path: Path,
        engine_key: str,
        engine_config,
        windows: list[dict],
        *,
        media_id: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        separate_vocals: bool = False,
    ) -> JobRecord:
        """用另一个引擎把若干字幕窗口各听一遍；只回文本，不落盘、不写回会话。"""
        from core import engines as engine_registry

        name = engine_registry.get(engine_key).label
        job = self._launch("compare", f"{name} × {len(windows)} 条", session_id, loop, silent_finish=True, **self._pmeta(None, media_path, session_id))
        self._spawn(
            self._run_compare,
            job,
            Path(media_path),
            engine_key,
            engine_config,
            windows,
            media_id,
            separate_vocals,
        )
        return job

    def start_proxy(
        self,
        media_path: Path,
        *,
        media_id: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """压制 480p 监看代理。"""
        job = self._launch("proxy", Path(media_path).name, session_id, loop, **self._pmeta(None, media_path, session_id))
        self._spawn(self._run_proxy, job, Path(media_path), media_id)
        return job

    def start_download(
        self,
        engine_key: str,
        *,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """下载/补齐某个引擎的模型权重。"""
        job = self._launch("download", engine_key, session_id, loop)
        self._spawn(self._run_download, job, engine_key)
        return job

    def start_export(
        self,
        *,
        media_path: Path,
        info,
        options,
        cues,
        translation_texts: list[str] | None,
        out_dir: Path,
        chapters: list | None = None,
        session=None,
        actor: str = "",
        scope_label: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """导出带字幕的成片。"""
        job = self._launch(
            "export",
            Path(media_path).name,
            session_id,
            loop,
            scope_label=str(scope_label or "").strip(),
            model=str(getattr(options, "codec", "") or "ffmpeg"),
            **self._pmeta(session, media_path),
        )
        self._spawn(
            self._run_export,
            job,
            Path(media_path),
            info,
            options,
            list(cues),
            list(translation_texts or []),
            Path(out_dir),
            list(chapters or []),
            session,
            actor,
        )
        return job

    def start_ai_polish(
        self,
        *,
        session,
        config,
        chunk_cues: int,
        context_cues: int,
        lang: str,
        source_path: str,
        out_path: Path,
        dual: bool = False,
        cue_span: tuple[int, int] | None = None,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """生成一份润色提案。"""
        job = self._launch("ai-polish", "AI 润色", session_id, loop, **self._pmeta(session))
        self._spawn(
            self._run_ai_generation,
            job,
            session,
            config,
            {
                "kind": "polish",
                "lang": lang,
                "chunk_cues": chunk_cues,
                "context_cues": context_cues,
                "source_path": source_path,
                "dual": bool(dual),
                "cue_span": cue_span,
            },
            out_path,
        )
        return job

    def start_ai_translate(
        self,
        *,
        session,
        config,
        dst_lang: str,
        chunk_cues: int,
        context_cues: int,
        source_path: str,
        out_path: Path,
        cue_span: tuple[int, int] | None = None,
        indices: list[int] | None = None, style_profile: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """生成一份翻译提案（只产提案，落轨由 /api/translations 负责）。"""
        job = self._launch("ai-translate", "AI 翻译", session_id, loop, **self._pmeta(session))
        self._spawn(
            self._run_ai_generation,
            job,
            session,
            config,
            {
                "kind": "translate",
                "dst_lang": dst_lang,
                "chunk_cues": chunk_cues,
                "context_cues": context_cues,
                "source_path": source_path,
                "cue_span": cue_span,
                "indices": list(indices) if indices else None, "style_profile": str(style_profile or ""),
            },
            out_path,
        )
        return job

    def start_asset_download(
        self,
        asset_key: str,
        *,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """下载可选资产（WhisperSeg / 对齐模型）。"""
        job = self._launch("download", f"vad:{asset_key}", session_id, loop)
        self._spawn(self._run_asset_download, job, asset_key)
        return job

    def start_custom_job(
        self,
        kind: str,
        label: str,
        fn,
        *,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        model: str = "",
        scope_label: str = "",
        session=None, media_path: Path | str | None = None,
    ) -> JobRecord:
        """通用单槽任务：`fn(job, progress)` 在 worker 线程里执行并返回 result dict。"""
        job = self._launch(kind, label, session_id, loop, scope_label=scope_label, model=model, **self._pmeta(session, media_path, session_id))
        self._spawn(self._run_custom_job, job, fn)
        return job

    # -- 向后兼容的内部执行器委托 -----------------------------------------

    def _run_export(self, job: JobRecord, *args, **kwargs) -> None:
        run_export(self, job, *args, **kwargs)

    def _write_partial_ai_proposal(self, job: JobRecord, exc: BaseException, ctx: dict, out_path: Path) -> Path | None:
        return write_partial_ai_proposal(job, exc, ctx, out_path)

    def _run_ai_generation(self, job: JobRecord, *args, **kwargs) -> None:
        run_ai_generation(self, job, *args, **kwargs)

    def _run_download(self, job: JobRecord, engine_key: str) -> None:
        run_download(self, job, engine_key)

    def _run_asset_download(self, job: JobRecord, asset_key: str) -> None:
        run_asset_download(self, job, asset_key)

    def _run_fetch(self, job: JobRecord, **kwargs) -> None:
        run_fetch(self, job, **kwargs)

    def _run_custom_job(self, job: JobRecord, fn) -> None:
        run_custom_job(self, job, fn)

    def _run_compare(self, job: JobRecord, *args, **kwargs) -> None:
        run_compare(self, job, *args, **kwargs)

    def _transcribe_windows_separated(self, job: JobRecord, *args, **kwargs) -> list[dict]:
        return transcribe_windows_separated(self, job, *args, **kwargs)

    def _resolve_engine(self, engine_key: str):
        return resolve_engine(self, engine_key)

    def _run_proxy(self, job: JobRecord, media_path: Path, media_id: str = "") -> None:
        run_proxy(self, job, media_path, media_id)

    def _proxy_progress(self, job: JobRecord, event: dict) -> None:
        proxy_progress(job, event, self)

    def _run_transcribe(self, job: JobRecord, *args, **kwargs) -> None:
        run_transcribe(self, job, *args, **kwargs)

    def _run_dual(self, job: JobRecord, *args, **kwargs) -> None:
        run_dual(self, job, *args, **kwargs)

    @staticmethod
    def _rescue_baseline_text(session, start_s, end_s) -> str:
        return rescue_baseline_text(session, start_s, end_s)

    def _dry_run_summary(self, session, request, cues, job=None, **kwargs) -> dict:
        return dry_run_summary(session, request, cues, job, **kwargs)

    def _apply_cues(self, session, request, cues, apply: str, job=None, **kwargs) -> dict:
        return apply_cues(session, request, cues, apply, job, **kwargs)

    def _apply_alt_review(self, session, request, cues, job=None) -> dict:
        return apply_alt_review(self, session, request, cues, job)
