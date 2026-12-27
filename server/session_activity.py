"""会话活动时间线、作用域、重试记录与隐私模式协作者（Package 3）。"""

from __future__ import annotations
import uuid
from pathlib import Path

import time

from core.sensitive import MODE_SENSITIVE, MODE_STANDARD, load_mode, normalize_mode, save_mode
from .session_history import compute_timeline_snapshot, record_agent_activity

AGENT_TIMELINE_LIMIT = 500
ACTIVITY_CATEGORIES = frozenset(
    {"transcribe", "scan", "retry", "qa", "local_llm", "edit", "export", "checkpoint"}
)

def infer_activity_category(
    label: str,
    *,
    path: str = "",
    explicit_category: str = "",
    explicit_stage: str = "",
) -> tuple[str, str]:
    """根据显式指定、路由路径与操作摘要推断 `(category, stage)`。

    - `category`: `transcribe` / `scan` / `retry` / `qa` / `local_llm` / `edit` / `export` / `checkpoint`
    - `stage`: 对应 GUI 5 阶段指示器 `transcribe` / `review` / `translate` / `qa` / `export` / `""`（兼容旧 `scan` / `retry` / `polish` / `structure`）
    """
    text = str(label or "")
    p = str(path or "").lower()
    cat = str(explicit_category or "").strip().lower()
    stg = str(explicit_stage or "").strip().lower()

    if cat not in ACTIVITY_CATEGORIES:
        if (
            "/api/audio-clip" in p
            or "/api/cues/export-windows" in p
            or "/api/cues/uncertain" in p
        ):
            cat = "edit"
            if not stg:
                stg = "review"
        elif (
            "/api/export" in p
            or "/api/cues/export" in p
            or ("导出" in text and "音频片段" not in text and "中转" not in text)
        ):
            cat = "export"
        elif "/api/evidence/gaps" in p or "扫漏" in text or "扫描空洞" in text or "异常巡检" in text:
            cat = "scan"
        elif "检查点" in text or "/checkpoint" in p or "锁定工作作用域" in text or "解除工作作用域" in text:
            cat = "checkpoint"
        elif (
            "/api/ai/" in p
            or "本地" in text
            or "润色" in text
            or "翻译" in text
            or "译文" in text
            or "仲裁" in text
            or "提案" in text
            or "/api/translations" in p
        ):
            cat = "local_llm"
        elif "/api/qa" in p or "/api/handoff" in p or "质检" in text or "人耳交接" in text or "采纳" in text:
            cat = "qa"
        elif "补漏" in text or "重转" in text or "重识" in text or "替换选区" in text:
            cat = "retry"
        elif "/api/jobs" in p or "转写" in text or "双引擎" in text:
            cat = "transcribe"
        else:
            cat = "edit"

    if not stg:
        if cat == "export":
            stg = "export"
        elif cat == "transcribe":
            stg = "transcribe"
        elif cat == "scan":
            stg = "qa"
        elif cat == "retry":
            stg = "retry"
        elif cat == "qa":
            stg = "retry" if ("采纳" in text or "补漏" in text) else "qa"
        elif cat == "local_llm":
            if "/api/ai/relay/export" in p or "导出人工中转包" in text or "删除 AI" in text:
                stg = ""
            elif "翻译" in text or "译文" in text or "/api/translations" in p:
                stg = "translate"
            elif "异常巡检" in text:
                stg = "qa"
            else:
                stg = "review"
        elif cat == "edit":
            if "/api/cues/clean-punct" in p or "清理标点" in text:
                stg = "qa"
            elif (
                "/api/cues/batch-ops" in p
                or "/api/cues/uncertain" in p
                or "/api/cues/resplit" in p
                or "/api/cues/clean-fillers" in p
                or "/api/glossary" in p
                or "/api/cues/apply-range" in p
                or "/api/audio-clip" in p
                or "/api/cues/export-windows" in p
                or (
                    p.startswith("/api/cues/")
                    and not any(
                        tok in p
                        for tok in (
                            "undo",
                            "redo",
                            "draft",
                            "history",
                            "milestones",
                            "export",
                            "import",
                            "clear",
                        )
                    )
                )
                or any(
                    kw in text
                    for kw in ("疑难句", "语气词", "批量结构", "合并", "切割", "音频片段")
                )
            ):
                stg = "review"
            else:
                stg = ""
        else:
            stg = ""

    return cat, stg

def note_activity(
    self,
    *,
    source: str,
    label: str,
    category: str = "",
    stage: str = "",
    scope_label: str = "",
    delta: str = "",
    path: str = "",
    replace_key: str = "",
    focus_index: int | None = None,
    focus_time: float | None = None,
    history_seq: int | None = None,
    pre_history_seq: int | None = None,
    milestone_id: str = "",
) -> dict:
    """记录外部 CLI / Agent 的有效操作，同步追加到环形时间线（零台词正文）。"""
    return record_agent_activity(
        self,
        source=source,
        label=label,
        category=category,
        stage=stage,
        scope_label=scope_label,
        delta=delta,
        path=path,
        replace_key=replace_key,
        focus_index=focus_index,
        focus_time=focus_time,
        history_seq=history_seq,
        pre_history_seq=pre_history_seq,
        milestone_id=milestone_id,
        infer_category_fn=infer_activity_category,
    )

def timeline_snapshot(
    self,
    *,
    limit: int = 30,
    since_id: int | None = None,
) -> list[dict]:
    """返回最近 ``limit`` 条 Agent 活动记录（按 id 升序，去除内部键并实时计算可撤回状态）。"""
    return compute_timeline_snapshot(
        self,
        limit=limit,
        since_id=since_id,
        timeline_limit=AGENT_TIMELINE_LIMIT,
    )

def get_active_scope(self) -> dict | None:
    with self.lock:
        return dict(self.active_scope) if isinstance(self.active_scope, dict) else None

def set_active_scope(self, scope: dict | None) -> dict | None:
    from .chapter_leases import assert_session_writable

    assert_session_writable(self, "workspace scope")
    with self.lock:
        prev_key = (
            (self.active_scope.get("kind"), self.active_scope.get("chapter_id"), self.active_scope.get("label"))
            if isinstance(self.active_scope, dict)
            else None
        )
        if scope is None:
            self.active_scope = None
            next_key = None
        else:
            self.active_scope = {
                "kind": str(scope.get("kind") or "range"),
                "chapter_id": str(scope.get("chapter_id") or ""),
                "label": str(scope.get("label") or ""),
                "start": round(float(scope.get("start") or 0.0), 3),
                "end": round(float(scope.get("end") or 0.0), 3),
                "start_tc": str(scope.get("start_tc") or ""),
                "end_tc": str(scope.get("end_tc") or ""),
                "range_tc": str(scope.get("range_tc") or ""),
            }
            next_key = (
                self.active_scope["kind"],
                self.active_scope["chapter_id"],
                self.active_scope["label"],
            )
        if next_key != prev_key:
            self.diag_run_id = f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"
        self.bump()
        return dict(self.active_scope) if self.active_scope else None

def record_attempt(
    self,
    kind: str,
    start: float,
    end: float,
    summary: str,
    details: dict | None = None,
) -> dict:
    with self.lock:
        entry = {
            "kind": str(kind or "").strip(),
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "summary": str(summary or "").strip()[:160],
            "details": dict(details or {}),
            "at": round(time.time(), 3),
        }
        self.recent_attempts.append(entry)
        if len(self.recent_attempts) > 200:
            del self.recent_attempts[: len(self.recent_attempts) - 200]
        return dict(entry)

def attempts_for_range(self, start: float, end: float, *, tol: float = 2.0) -> list[dict]:
    with self.lock:
        lo = float(start) - tol
        hi = float(end) + tol
        return [
            dict(it)
            for it in self.recent_attempts
            if float(it.get("end", 0.0)) >= lo and float(it.get("start", 0.0)) <= hi
        ]

def sync_mode(
    self,
    *,
    media_path: str,
    output_dir: str | Path,
    restore: bool = True,
) -> str:
    """绑定媒体时同步安全模式：从边车恢复该影片记忆的 standard / sensitive。"""
    with self.lock:
        self.mode_dir = str(output_dir or "")
        self.media_path = str(media_path or self.media_path)
        if restore and self.media_path and output_dir:
            saved = load_mode(output_dir, self.media_path, project_dir=self.project_dir or None)
            self.mode = saved["mode"]
            self.mode_remembered = bool(saved["remembered"])
        else:
            self.mode = MODE_STANDARD
            self.mode_remembered = False
        self.updated_at = time.time()
        return self.mode

def set_mode(
    self,
    mode: str,
    *,
    remember: bool = True,
    output_dir: str | Path = "",
) -> dict:
    """切换安全模式；remember=True 且已绑定媒体时按指纹落盘记忆。"""
    normalized = normalize_mode(mode, strict=True)
    with self.lock:
        target_dir = str(output_dir or self.mode_dir or "")
        if target_dir:
            self.mode_dir = target_dir
        self.mode = normalized
        if remember and self.media_path and target_dir:
            saved_path = save_mode(target_dir, self.media_path, normalized, project_dir=self.project_dir or None)
            self.mode_remembered = saved_path is not None
        elif not remember:
            self.mode_remembered = False
        self.bump()
        return self.mode_state()

def mode_state(self) -> dict:
    with self.lock:
        return {
            "mode": self.mode,
            "sensitive": self.mode == MODE_SENSITIVE,
            "remembered": self.mode_remembered,
            "media_path": self.media_path,
        }
