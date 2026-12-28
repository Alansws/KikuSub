"""会话状态：替代 Gradio 的 `gr.State`。

旧实现把四份状态放在 `gr.State` 里（转写结果 / 核对基线 / 撤销栈 / 重做栈），
只能被 Gradio 的会话机制持有。新架构改成 **`session_id` cookie + 进程内字典**，
沿用规划 §4 的结论：服务端仍是唯一真源，前端撤销栈只做乐观回显。

一个会话同一时间只服务一个媒体文件（和桌面端「一次核对一部片」的用法一致）。
"""

from __future__ import annotations

import copy
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.chapters import (

    ChapterMark,
)
from core.review_flags import (
    normalize_flags,
)
from core.sensitive import MODE_STANDARD
from core.subtitles import SubtitleCue
from .chapter_leases import ChapterLeaseRegistry, assert_session_writable
from .session_history import (
    REQUEST_ACTOR,
    HistoryState,
    apply_milestone_snapshot,
    history_items_payload,
    jump_history_state,
    load_persisted_history as _load_persisted_history,
    record_history_state,
    save_persisted_history as _save_persisted_history,
)
from .translation_track import (
    TranslationTrack,
    _copy_tracks,
)

log = logging.getLogger("kikusub.workspace")

# 可回溯历史：最多保留 500 步**操作**（另加一条「起始状态」）。
# 统一历史把字幕、译文、质检、导出设置与 AI 草稿都算进来，500 步足够覆盖长篇并行精校。
HISTORY_LIMIT = 500
# 兼容旧名字：曾经叫 UNDO_LIMIT，语义相同。
UNDO_LIMIT = HISTORY_LIMIT
# 会话空闲多久回收（秒）。桌面端通常只有一个会话，这里防的是频繁开关窗口。
SESSION_TTL_S = 12 * 3600


from . import session_activity, session_annotations, session_cues
from .session_activity import (
    ACTIVITY_CATEGORIES as ACTIVITY_CATEGORIES,
    AGENT_TIMELINE_LIMIT as AGENT_TIMELINE_LIMIT,
    infer_activity_category as infer_activity_category,
)
from .session_annotations import (
    ALT_CACHE_DIR_NAME as ALT_CACHE_DIR_NAME,
    ALT_CACHE_VERSION as ALT_CACHE_VERSION,
    AltReview as AltReview,
    _copy_chapters as _copy_chapters,
    _load_alt_file as _load_alt_file,
    alt_cache_path as alt_cache_path,
    media_cache_key as media_cache_key,
)
from .session_cues import (
    _copy as _copy,
    _inherit_missing_ids as _inherit_missing_ids,
    _table_signature as _table_signature,
)



@dataclass
class Session:
    id: str
    media_id: str | None = None
    project_id: str = ""
    project_dir: str = ""
    collection_id: str = ""
    # 最近一次转写结果
    latest_cues: list[SubtitleCue] = field(default_factory=list)
    review_cues: list[SubtitleCue] = field(default_factory=list)
    review_source: dict = field(default_factory=dict)
    history: list[HistoryState] = field(default_factory=list)
    history_cursor: int = -1
    _history_seq: int = 0
    _last_persisted_history_seq: int = -1
    _last_persisted_history_cursor: int = -1
    _pending_auto_milestones: dict[str, tuple[str, int, float]] = field(default_factory=dict, repr=False)
    chapter_leases: ChapterLeaseRegistry = field(default_factory=ChapterLeaseRegistry, repr=False)
    updated_at: float = field(default_factory=time.time)
    # 转写任务在 worker 线程里回写结果，请求线程同时在读；一把会话锁避免
    # 「列表一半是旧结果一半是新结果」这种撕裂。
    # 译文平行轨：lang -> track。**绝不写进 review_cues.text**（D-3）。
    translations: dict[str, TranslationTrack] = field(default_factory=dict)
    # 每个语种自己的撤回栈：只服务检查器里的「撤销译文」按钮（一次退回上一版），
    # 不再是全局 ⌘Z 的存储；全局撤销统一走 history 快照。
    translation_undo: dict[str, list[TranslationTrack]] = field(default_factory=dict)
    # 第二引擎整片稿（参考文档，不进 history）。切换媒体时按边车文件恢复。
    alt_review: AltReview | None = None
    # 当前 alt_review 属于哪个媒体身份（media_cache_key）。空串表示没有同步过。
    alt_review_key: str = ""
    # 当前媒体路径：撤销质检状态时要按它把 .qa.json 写回磁盘。
    media_path: str = ""
    # 质检队列的当前整份 payload（会话缓存）；随历史快照一起回滚。
    qa_payload: str = ""
    # 导出面板的完整 UI 状态（表单/样式）；由渲染层通过 checkpoint 写回。
    export_ui: dict = field(default_factory=dict)
    # AI 优化台里人工改过的 diff 草稿；应用提案前也属于工作区状态。
    ai_draft: dict = field(default_factory=dict)
    # 章节 / 时刻点标记。与字幕同一份历史快照，按媒体身份落盘（见 sync_chapters）。
    chapters: list[ChapterMark] = field(default_factory=list)
    # 章节边车的落盘目录（output_dir）。空串 = 还没绑定媒体，不写盘。
    chapters_dir: str = ""
    # 校对断点：全片唯一的水位线 {time, cue_index, cue_start, cue_end, text, at}。
    # 与字幕同一份历史快照（⌘Z 可退回上一处），按媒体身份落盘。
    bookmark: dict = field(default_factory=dict)
    # 断点边车的落盘目录。空串 = 还没绑定媒体，不写盘。
    bookmark_dir: str = ""
    # 疑难句标记：人工「待回听 / 低把握」的字幕 id 列表（带锚点快照）。
    # 与字幕同一份历史快照，按媒体身份落盘到 `{output_dir}/bookmarks/…uncertain.json`。
    uncertain: list[dict] = field(default_factory=list)
    # 标记边车的落盘目录（与断点共用一个目录）。空串 = 还没绑定媒体，不写盘。
    uncertain_dir: str = ""
    # 最近一次 replace_review 因 id 对不上而丢掉的标记条数（BUG-2）。
    # 只给路由提示用户用，**不进历史快照**：它是「这次操作发生了什么」的说明，
    # 不是工作区状态，⌘Z 之后不该还留着上一次的提示。
    last_uncertain_dropped: int = 0
    # 工作区单调递增总版本号与分域子版本号：供附着模式 GUI 轻量轮询增量同步。
    workspace_revision: int = 0
    cues_rev: int = 0
    translations_rev: int = 0
    qa_rev: int = 0
    chapters_rev: int = 0
    glossary_rev: int = 0
    alt_rev: int = 0
    # 最近一次外部 CLI / Agent 写入活动态：{id, source, category, label, stage, scope_label, delta, at, focus_index, focus_time}
    agent_activity: dict | None = None
    # Agent 活动时间线环形队列（最多 80 条，零台词正文，仅供驾驶舱实时观测）
    agent_timeline: deque[dict] = field(
        default_factory=lambda: deque(maxlen=AGENT_TIMELINE_LIMIT), repr=False
    )
    _timeline_seq: int = 0
    _last_persisted_timeline_seq: int = -1
    # 会话级活跃作用域锁：{kind, chapter_id, label, start, end, start_tc, end_tc, range_tc}
    active_scope: dict | None = None
    # 本轮诊断场次 ID（换片或切换 active_scope 时轮转，防止不同任务混桶）
    diag_run_id: str = field(
        default_factory=lambda: f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"
    )
    # 近期真实试探记录（retry / local_vision），供 handoff add 回填与诚实性校核
    recent_attempts: list[dict] = field(default_factory=list)
    # 项目级安全模式（standard | sensitive），按媒体指纹落盘记忆。
    mode: str = MODE_STANDARD
    mode_remembered: bool = False
    mode_dir: str = ""
    # 当前媒体的指纹（`media_cache_key`）。工作区快照按它分段，同名不同片不互相覆盖。
    media_key: str = ""
    # 核对台的显示轨道偏好与播放头：属于工作区状态，退出重开要原样回来。
    track_pref: dict = field(default_factory=dict)
    playhead: float = 0.0
    # 工作区自动保存器（`server/workspace.py`）。绑定媒体后挂上；未挂时 bump 不落盘。
    persister: Any = field(default=None, repr=False)
    on_workspace_event: Any = field(default=None, repr=False)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    # -- 工作区版本号 / 活动态 / 安全模式 -----------------------------------

    def bump(self, *domains: str) -> int:
        """递增工作区总版本号及指定域子版本号。所有写操作均应经过这里。

        **持久化主权在这里**（清单 §3.2-1）：任何写入方（GUI / CLI / Agent /
        后端批处理）走的都是同一条 `bump`，所以只要挂上 persister，防抖落盘就
        不会漏。渲染层不再需要自己记得调 `scheduleDraftSave()`。
        """
        with self.lock:
            self.workspace_revision += 1
            for domain in domains:
                if domain == "cues":
                    self.cues_rev += 1
                elif domain == "translations":
                    self.translations_rev += 1
                elif domain == "qa":
                    self.qa_rev += 1
                elif domain == "chapters":
                    self.chapters_rev += 1
                elif domain == "glossary":
                    self.glossary_rev += 1
                elif domain == "alt":
                    self.alt_rev += 1
            self.updated_at = time.time()
            persister = self.persister
            if persister is not None:
                # 只有「真的存进快照的域」才值得落盘：质检 / 词表 / 第二版各自有边车。
                if not domains or any(d in ("cues", "translations", "chapters", "export_ui", "ai_draft", "mode") for d in domains):
                    persister.schedule()
            if self.on_workspace_event is not None:
                self.on_workspace_event({"type": "workspace_changed", "session_id": self.id, "project_id": self.project_id, "rev": self.workspace_revision, "domains": list(domains), "ts": self.updated_at})
            return self.workspace_revision

    def revisions(self) -> dict[str, int]:
        with self.lock:
            return {
                "workspace": self.workspace_revision,
                "cues": self.cues_rev,
                "translations": self.translations_rev,
                "qa": self.qa_rev,
                "chapters": self.chapters_rev,
                "glossary": self.glossary_rev,
                "alt": self.alt_rev,
            }

    def note_activity(self, *, source: str, label: str, category: str='', stage: str='', scope_label: str='', delta: str='', path: str='', replace_key: str='', focus_index: int | None=None, focus_time: float | None=None, history_seq: int | None=None, pre_history_seq: int | None=None, milestone_id: str='') -> dict:
        return session_activity.note_activity(self, source=source, label=label, category=category, stage=stage, scope_label=scope_label, delta=delta, path=path, replace_key=replace_key, focus_index=focus_index, focus_time=focus_time, history_seq=history_seq, pre_history_seq=pre_history_seq, milestone_id=milestone_id)


    def timeline_snapshot(self, *, limit: int=30, since_id: int | None=None) -> list[dict]:
        return session_activity.timeline_snapshot(self, limit=limit, since_id=since_id)


    def get_active_scope(self) -> dict | None:
        return session_activity.get_active_scope(self)


    def set_active_scope(self, scope: dict | None) -> dict | None:
        return session_activity.set_active_scope(self, scope)


    def record_attempt(self, kind: str, start: float, end: float, summary: str, details: dict | None=None) -> dict:
        return session_activity.record_attempt(self, kind, start, end, summary, details)


    def attempts_for_range(self, start: float, end: float, *, tol: float=2.0) -> list[dict]:
        return session_activity.attempts_for_range(self, start, end, tol=tol)


    def sync_mode(self, *, media_path: str, output_dir: str | Path, restore: bool=True) -> str:
        return session_activity.sync_mode(self, media_path=media_path, output_dir=output_dir, restore=restore)


    def set_mode(self, mode: str, *, remember: bool=True, output_dir: str | Path='') -> dict:
        return session_activity.set_mode(self, mode, remember=remember, output_dir=output_dir)


    def mode_state(self) -> dict:
        return session_activity.mode_state(self)


    # -- 历史 ---------------------------------------------------------------

    def _next_history_seq(self) -> int:
        self._history_seq += 1
        return self._history_seq

    def current_history_seq(self) -> int:
        with self.lock:
            if 0 <= self.history_cursor < len(self.history):
                return int(self.history[self.history_cursor].seq or 0)
            return int(self._history_seq or 0)

    def set_pending_auto_milestone(self, milestone_id: str, rev: int, key: str = "") -> None:
        with self.lock:
            self._pending_auto_milestones[str(key or "")] = (str(milestone_id), int(rev), time.time())
    def clear_pending_auto_milestone(self, key: str = "") -> None:
        with self.lock:
            self._pending_auto_milestones.pop(str(key or ""), None)
    def consume_pending_auto_milestone(self, pre_rev: int | None, key: str = "") -> str:
        with self.lock:
            k = str(key or "")
            pending = self._pending_auto_milestones.pop(k, None)
            if pending is None:
                return ""
            ms_id, p_rev, p_at = pending
            if pre_rev is not None and ((int(pre_rev) < p_rev) if k else (int(pre_rev) != p_rev)):
                return ""
            return "" if (time.time() - p_at > 60.0) else ms_id

    def _state(
        self,
        label: str,
        coalesce: str = "",
        *,
        seq: int = 0,
        actor: str = "user",
        category: str = "",
        milestone_id: str = "",
        pinned: bool = False,
        focus_index: int | None = None,
        focus_time: float | None = None,
    ) -> HistoryState:
        """把当前全部可编辑状态拍成一份快照。调用方必须已持有锁。"""
        return HistoryState(
            _copy(self.review_cues),
            label,
            source=dict(self.review_source),
            translations=_copy_tracks(self.translations),
            qa_payload=self.qa_payload,
            export_ui=copy.deepcopy(self.export_ui),
            ai_draft=copy.deepcopy(self.ai_draft),
            chapters=_copy_chapters(self.chapters),
            bookmark=copy.deepcopy(self.bookmark),
            uncertain=copy.deepcopy(self.uncertain),
            coalesce=coalesce,
            seq=seq,
            actor=actor,
            category=category,
            milestone_id=milestone_id,
            pinned=bool(pinned),
            focus_index=focus_index,
            focus_time=focus_time,
        )

    def _ensure_baseline(self) -> None:
        """第一次编辑前把当前内容记为「起始状态」。"""
        if not self.history:
            self.history = [
                self._state(
                    "起始状态",
                    seq=self._next_history_seq(),
                    actor=REQUEST_ACTOR.get() or "user",
                )
            ]
            self.history_cursor = 0

    def record(self, label: str, coalesce: str = "") -> None:
        """公开入口：把当前状态记成时间线上的一步。"""
        self._record(label, coalesce=coalesce)

    def ensure_baseline(self) -> None:
        with self.lock:
            self._ensure_baseline()

    def _record(
        self,
        label: str,
        coalesce: str = "",
        *,
        category: str = "",
        milestone_id: str = "",
        pinned: bool = False,
        focus_index: int | None = None,
        focus_time: float | None = None,
    ) -> None:
        with self.lock:
            record_history_state(
                self,
                label,
                coalesce=coalesce,
                category=category,
                milestone_id=milestone_id,
                pinned=pinned,
                focus_index=focus_index,
                focus_time=focus_time,
                history_limit=HISTORY_LIMIT,
            )

    def _apply_state(self, state: HistoryState) -> None:
        assert_session_writable(self, "history")
        previous_qa = self.qa_payload
        self.review_cues = _copy(state.cues)
        self.review_source = dict(state.source)
        self.translations = _copy_tracks(state.translations)
        self.qa_payload = state.qa_payload or ""
        self.export_ui = copy.deepcopy(state.export_ui)
        self.ai_draft = copy.deepcopy(state.ai_draft)
        self.chapters = _copy_chapters(state.chapters)
        self.bookmark = copy.deepcopy(state.bookmark)
        self.uncertain = normalize_flags(state.uncertain)
        # 撤销 / 重做也要把章节与断点写回磁盘：否则重启后看到的是撤销前的那一版。
        self._persist_chapters()
        self._sync_active_scope_with_chapters()
        self._persist_bookmark()
        self._persist_uncertain()
        if self.media_path and self.qa_payload != previous_qa:
            # 质检状态也属于工作区：撤销一次「删除此句」时，待核列表必须跟着回去。
            from core.audit import empty_audit_payload, write_audit_payload

            payload = self.qa_payload or empty_audit_payload(Path(self.media_path).name)
            write_audit_payload(self.media_path, payload, project_dir=self.project_dir or None)
        self.bump("cues", "translations", "qa", "chapters")

    def set_qa_payload(self, payload: str | None, *, bump: bool = False) -> None:
        """更新质检队列缓存（读盘 / 动作后都走这里）。"""
        with self.lock:
            self.qa_payload = str(payload or "")
            if bump:
                self.bump("qa")
            else:
                self.updated_at = time.time()

    def set_client_state(
        self,
        *,
        export_ui: dict | None = None,
        ai_draft: dict | None = None,
    ) -> None:
        """同步渲染层本地状态（导出设置 / AI 草稿），不产生历史步骤。"""
        with self.lock:
            if export_ui is not None:
                self.export_ui = copy.deepcopy(export_ui)
            if ai_draft is not None:
                self.ai_draft = copy.deepcopy(ai_draft)
            self.updated_at = time.time()

    def checkpoint(
        self,
        label: str,
        *,
        export_ui: dict | None = None,
        ai_draft: dict | None = None,
        coalesce: str = "",
        record: bool = True,
        pinned: bool = False,
    ) -> None:
        """记一步「渲染层本地状态」的改动。

        导出设置与 AI diff 草稿只存在于渲染层；这里把它们并进同一个工作区快照，
        保证 ⌘Z 与字幕 / 译文 / 质检共用一条时间线。``record=False`` 用于切换
        AI 上下文这类「同步状态但不算编辑」的动作。
        """
        with self.lock:
            if record:
                # 先建基线，再写入新状态；否则第一次改导出设置会被并进「起始状态」。
                self._ensure_baseline()
            if export_ui is not None:
                self.export_ui = copy.deepcopy(export_ui)
            if ai_draft is not None:
                self.ai_draft = copy.deepcopy(ai_draft)
            if record:
                self._record(label, coalesce=coalesce, pinned=pinned)
                self.bump()
            else:
                self.updated_at = time.time()

    @property
    def can_undo(self) -> bool:
        return self.history_cursor > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self.history_cursor < len(self.history) - 1

    def undo_label(self) -> str:
        """下一次 ⌘Z 会撤回哪一步（没有可撤回的返回空串）。"""
        if not self.can_undo:
            return ""
        return self.history[self.history_cursor].label

    def redo_label(self) -> str:
        """下一次 ⇧⌘Z 会重做哪一步。"""
        if not self.can_redo:
            return ""
        return self.history[self.history_cursor + 1].label

    def undo_timestamp(self) -> float:
        """下一次 ⌘Z 会撤回的那一步是在什么时候记录的（显示用）。

        统一历史已经不再按域比较先后；保留这个字段只是让工具栏 / 历史面板显示
        「这一步发生在什么时候」。没有可撤回步骤时返回 0。
        """
        if not self.can_undo:
            return 0.0
        return float(self.history[self.history_cursor].at)

    def redo_timestamp(self) -> float:
        """下一次 ⇧⌘Z 会重做的那一步的时间；没有时返回 0。"""
        if not self.can_redo:
            return 0.0
        return float(self.history[self.history_cursor + 1].at)

    def undo(self) -> str | None:
        """退回上一步，返回被撤回操作的标签；没有历史时返回 None。"""
        with self.lock:
            assert_session_writable(self, "history")
            self._ensure_baseline()
            if self.history_cursor <= 0:
                return None
            label = self.history[self.history_cursor].label
            target_idx = self.history_cursor - 1
            self._apply_state(self.history[target_idx])
            self.history_cursor = target_idx
            return label

    def redo(self) -> str | None:
        with self.lock:
            assert_session_writable(self, "history")
            self._ensure_baseline()
            if self.history_cursor >= len(self.history) - 1:
                return None
            target_idx = self.history_cursor + 1
            state = self.history[target_idx]
            self._apply_state(state)
            self.history_cursor = target_idx
            return state.label

    def jump_history(self, index: int | None = None, *, seq: int | None = None) -> str | None:
        """点历史里的任意一步：直接回到那个状态（支持下标或单调 seq）。"""
        with self.lock:
            return jump_history_state(self, index=index, seq=seq)

    def history_items(self) -> list[dict]:
        with self.lock:
            return history_items_payload(self)

    def restore_milestone(self, milestone: dict) -> None:
        with self.lock:
            apply_milestone_snapshot(self, milestone)

    def save_persisted_history(self, output_dir: str | Path) -> bool:
        return _save_persisted_history(self, output_dir)

    def load_persisted_history(self, output_dir: str | Path) -> bool:
        return _load_persisted_history(self, output_dir)

    # -- 变更（全部返回是否成功，越界不抛异常） ------------------------------

    def replace_review(self, cues: list[SubtitleCue], label: str='替换全部字幕', *, source: dict | None=None, record: bool=True, keep_translations: bool=False) -> dict[str, list[int]]:
        return session_cues.replace_review(self, cues, label, source=source, record=record, keep_translations=keep_translations)


    def replace_range(self, from_index: int, to_index: int, cues: list[SubtitleCue], label: str='断句重排：覆盖本段', *, record: bool=True) -> dict:
        return session_cues.replace_range(self, from_index, to_index, cues, label, record=record)


    def _remap_translations(self, old_cues: list[SubtitleCue]) -> None:
        return session_cues._remap_translations(self, old_cues)


    def _shift_translations_for_range(self, old_cues: list[SubtitleCue], start: int, end: int, block: list[SubtitleCue]) -> list[str]:
        return session_cues._shift_translations_for_range(self, old_cues, start, end, block)


    def rebase_translation_base(self) -> dict[str, list[int]]:
        return session_cues.rebase_translation_base(self)


    def _drop_misaligned_translations(self) -> None:
        return session_cues._drop_misaligned_translations(self)


    def _drop_translation_undo(self) -> None:
        return session_cues._drop_translation_undo(self)


    def _remove_translation_at(self, index: int) -> None:
        return session_cues._remove_translation_at(self, index)


    def _insert_translation_at(self, index: int) -> None:
        return session_cues._insert_translation_at(self, index)


    def update_cue(self, index: int, start: float, end: float, text: str, label: str='') -> dict[str, list[int]] | None:
        return session_cues.update_cue(self, index, start, end, text, label)


    def delete_cue(self, index: int, label: str='') -> bool:
        return session_cues.delete_cue(self, index, label)


    def delete_cues(self, indices: list[int], label: str='') -> int:
        return session_cues.delete_cues(self, indices, label)


    def insert_cue(self, index: int, start: float, end: float, text: str, label: str='', translations: dict[str, dict[str, str]] | None=None) -> bool:
        return session_cues.insert_cue(self, index, start, end, text, label, translations)


    def split_cue(self, index: int, at: float, min_duration: float=0.05) -> int:
        return session_cues.split_cue(self, index, at, min_duration)


    def merge_cues(self, indices: list[int]) -> int:
        return session_cues.merge_cues(self, indices)


    def clear_review(self, label: str='清空全部字幕') -> None:
        return session_cues.clear_review(self, label)


    def reset_for_media(self) -> None:
        return session_cues.reset_for_media(self)


    # -- 章节标记 -----------------------------------------------------------

    def sync_chapters(self, *, media_path: str, output_dir: str | Path, restore: bool=True, duration: float=0.0) -> list[ChapterMark]:
        return session_annotations.sync_chapters(self, media_path=media_path, output_dir=output_dir, restore=restore, duration=duration)


    def set_chapters(self, marks: list[dict] | list[ChapterMark], *, label: str, duration: float=0.0) -> list[ChapterMark]:
        return session_annotations.set_chapters(self, marks, label=label, duration=duration)


    def _sync_active_scope_with_chapters(self, duration: float=0.0) -> bool:
        return session_annotations._sync_active_scope_with_chapters(self, duration)


    def _persist_chapters(self) -> None:
        return session_annotations._persist_chapters(self)


    def chapter_count(self) -> int:
        return session_annotations.chapter_count(self)


    # -- 校对断点 -----------------------------------------------------------

    def sync_bookmark(self, *, media_path: str, output_dir: str | Path, restore: bool=True) -> dict:
        return session_annotations.sync_bookmark(self, media_path=media_path, output_dir=output_dir, restore=restore)


    def set_bookmark(self, data: dict | None, *, label: str='') -> dict:
        return session_annotations.set_bookmark(self, data, label=label)


    def _persist_bookmark(self) -> None:
        return session_annotations._persist_bookmark(self)


    def bookmark_state(self) -> dict:
        return session_annotations.bookmark_state(self)


    # -- 疑难句标记（人工「待回听 / 低把握」）--------------------------------

    def sync_uncertain(self, *, media_path: str, output_dir: str | Path, restore: bool=True) -> list[dict]:
        return session_annotations.sync_uncertain(self, media_path=media_path, output_dir=output_dir, restore=restore)


    def _persist_uncertain(self) -> None:
        return session_annotations._persist_uncertain(self)


    def _rebuild_uncertain(self) -> None:
        return session_annotations._rebuild_uncertain(self)


    def _refresh_bookmark_text(self) -> None:
        return session_annotations._refresh_bookmark_text(self)


    def set_uncertain(self, cue_ids: list[str], *, label: str='', record: bool=True) -> list[dict]:
        return session_annotations.set_uncertain(self, cue_ids, label=label, record=record)


    def toggle_uncertain(self, index: int, *, on: bool | None=None, label: str='', note: str | None=None, status: str | None=None) -> list[dict] | None:
        return session_annotations.toggle_uncertain(self, index, on=on, label=label, note=note, status=status)


    def uncertain_state(self) -> list[dict]:
        return session_annotations.uncertain_state(self)


    # -- 第二版本（alt_review）---------------------------------------------

    def _reset_alt_memory(self) -> None:
        return session_annotations._reset_alt_memory(self)


    def sync_alt_review(self, *, media_path: str, output_dir: str | Path, restore: bool=True) -> bool:
        return session_annotations.sync_alt_review(self, media_path=media_path, output_dir=output_dir, restore=restore)


    def set_alt_review(self, *, engine: str, cues: list[SubtitleCue], source: dict | None=None, params: dict | None=None, media_path: str='', output_dir: str | Path, replace_range: tuple[float, float | None] | None=None) -> AltReview:
        return session_annotations.set_alt_review(self, engine=engine, cues=cues, source=source, params=params, media_path=media_path, output_dir=output_dir, replace_range=replace_range)


    def clear_alt_review(self, *, media_path: str='', output_dir: str | Path='', remove_cache: bool=True) -> bool:
        return session_annotations.clear_alt_review(self, media_path=media_path, output_dir=output_dir, remove_cache=remove_cache)


    def alt_review_summary(self) -> dict:
        return session_annotations.alt_review_summary(self)


    # -- 译文轨 -------------------------------------------------------------

    def set_translation(self, track: TranslationTrack, label: str='应用译文', *, record: bool=True, remember: bool=True, ai_initial: list[str] | None=None, ai_indices: set[int] | None=None) -> None:
        return session_cues.set_translation(self, track, label, record=record, remember=remember, ai_initial=ai_initial, ai_indices=ai_indices)


    def undo_translation(self, lang: str) -> bool:
        return session_cues.undo_translation(self, lang)


    def patch_translation(self, lang: str, index: int, text: str, label: str='') -> bool:
        return session_cues.patch_translation(self, lang, index, text, label)


    def drop_translation(self, lang: str, label: str='', *, record: bool=True) -> bool:
        return session_cues.drop_translation(self, lang, label, record=record)


    def stale_translation(self, lang: str) -> list[int]:
        return session_cues.stale_translation(self, lang)





class SessionStore:
    """线程安全的会话表。"""

    def __init__(self, on_workspace_event=None) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, Session] = {}
        self._on_workspace_event = on_workspace_event

    def get(self, session_id: str | None) -> Session:
        with self._lock:
            if session_id:
                found = self._sessions.get(session_id)
                if found is not None:
                    found.updated_at = time.time()
                    return found
            sid = session_id or uuid.uuid4().hex
            session = Session(id=sid, on_workspace_event=self._on_workspace_event)
            self._sessions[sid] = session
            self._prune_locked()
            return session

    def peek(self, session_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get(session_id)

    def all(self) -> list[Session]:
        """当前活着的会话快照（退出 Flush 用）。"""
        with self._lock:
            return list(self._sessions.values())

    def flush_all(self, *, stop: bool = False) -> int:
        """同步刷盘所有脏工作区（退出/手动 flush 唯一入口）；``stop=True`` 顺手停掉防抖计时器。"""
        written = 0
        for session in self.all():
            persister = getattr(session, "persister", None)
            if persister is None:
                continue
            try:
                if persister.flush():
                    written += 1
                out_dir = getattr(persister, "_output_dir", "") or getattr(persister, "output_dir", "")
                if out_dir:
                    session.save_persisted_history(out_dir)
            except Exception as exc:  # noqa: BLE001 - 保留日志：最后一次刷盘不能静默丢改动
                log.warning("会话刷盘失败 | session=%s | %s", getattr(session, "id", "?"), exc)
            finally:
                if stop:
                    persister.stop(flush=False)
        return written

    def drop(self, session_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None and getattr(session, "persister", None) is not None:
            session.persister.stop(flush=False)

    def _prune_locked(self) -> None:
        now = time.time()
        stale = [
            sid for sid, s in self._sessions.items() if now - s.updated_at > SESSION_TTL_S
        ]
        for sid in stale:
            session = self._sessions.pop(sid, None)
            if session is not None and getattr(session, "persister", None) is not None:
                session.persister.stop(flush=False)
