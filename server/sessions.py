"""会话状态：替代 Gradio 的 `gr.State`。

旧实现把四份状态放在 `gr.State` 里（转写结果 / 核对基线 / 撤销栈 / 重做栈），
只能被 Gradio 的会话机制持有。新架构改成 **`session_id` cookie + 进程内字典**，
沿用规划 §4 的结论：服务端仍是唯一真源，前端撤销栈只做乐观回显。

一个会话同一时间只服务一个媒体文件（和桌面端「一次核对一部片」的用法一致）。
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import sidecar
from core.chapters import (

    ChapterMark,
    effective_mark_end,
    load_marks,
    normalize_marks,
    save_marks,
)
from core.dual_scope import format_clock
from core.review_bookmark import (
    SAME_CUE_SLOP,
    load_bookmark,
    normalize_bookmark,
    save_bookmark,
)
from core.review_flags import (
    UncertainFlag,
    assign_missing_ids,
    load_uncertain,
    save_uncertain,
    drop_flags,
    fresh_id_for,
    merge_flags,
    normalize_flags,
    rebuild_flags,
    split_flag,
    toggle_flag,
)
from core.sensitive import MODE_SENSITIVE, MODE_STANDARD, load_mode, normalize_mode, save_mode
from core.i18n import rebase_punctuation_base, remap_track
from core.subtitles import SubtitleCue, join_cue_texts
from core.textio import write_text_atomic

log = logging.getLogger("kikusub.workspace")

# 可回溯历史：最多保留 50 步**操作**（另加一条「起始状态」）。
# 统一历史把字幕、译文、质检、导出设置与 AI 草稿都算进来，20 步会显得很短。
HISTORY_LIMIT = 50
# 兼容旧名字：曾经叫 UNDO_LIMIT，语义相同。
UNDO_LIMIT = HISTORY_LIMIT
# 同一类连续调整（拖动字号滑杆 / 同一行 AI 建议反复改）在这个窗口内合并成一步。
COALESCE_SECONDS = 1.2
# 会话空闲多久回收（秒）。桌面端通常只有一个会话，这里防的是频繁开关窗口。
SESSION_TTL_S = 12 * 3600
# Agent 活动时间线环形队列容量（保留最近 80 条结构化动态，零正文）。
AGENT_TIMELINE_LIMIT = 80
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
    - `stage`: 对应 GUI 6 阶段指示器 `transcribe` / `scan` / `retry` / `polish` / `translate` / `export` / `""`
    """
    text = str(label or "")
    p = str(path or "").lower()
    cat = str(explicit_category or "").strip().lower()
    stg = str(explicit_stage or "").strip().lower()

    if cat not in ACTIVITY_CATEGORIES:
        if "/api/export" in p or "导出" in text:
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
            stg = "scan"
        elif cat == "retry":
            stg = "retry"
        elif cat == "qa":
            stg = "retry" if ("采纳" in text or "补漏" in text) else "scan"
        elif cat == "local_llm":
            if "翻译" in text or "译文" in text or "/api/translations" in p:
                stg = "translate"
            elif "异常巡检" in text:
                stg = "scan"
            else:
                stg = "polish"
        else:
            stg = ""

    return cat, stg


def _copy(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    """历史快照 / 整表替换用的深拷贝：**id 必须一起带过去**（2026-12-08）。

    疑难句标记按 id 跟随字幕；快照里丢掉 id 会让「撤销一次编辑」后标记全部失效。
    缺 id 的旧数据在这里统一补号（`core.review_flags.assign_missing_ids`），
    所以任何拿到 cues 的地方都不必再关心「有没有 id」。
    """
    return assign_missing_ids(
        [
            SubtitleCue(start=c.start, end=c.end, text=c.text, confidence=c.confidence, id=c.id)
            for c in cues
        ]
    )


def _table_signature(cues: list[SubtitleCue]) -> tuple[tuple[float, float, str], ...]:
    """整表签名：判断一次替换到底有没有改动（毫秒级比较，避免浮点噪声）。"""
    return tuple((round(cue.start, 3), round(cue.end, 3), cue.text) for cue in cues)


def _inherit_missing_ids(previous: list[SubtitleCue], incoming: list[SubtitleCue]) -> None:
    """整表替换的防御兜底：来稿带头一条 id 都没有时，按同下标继承旧 id（原地写回）。

    这是给「只改时间 / 只改标点」的旧客户端与旧外挂用的：它们整表回传时不带 id，
    服务端按内容重算会得到全新 id，疑难句标记随即全部丢失。条数一致且**同一句**
    才继承——文本与起止两项全变说明那是另一句话，继承会把标记贴到错误的句子上。
    来稿只要带了任何一个 id，就认为它是懂 id 的新客户端，不做任何猜测。
    """
    if not previous or len(previous) != len(incoming):
        return
    if any(str(cue.id or "").strip() for cue in incoming):
        return
    for old, new in zip(previous, incoming):
        old_id = str(old.id or "").strip()
        if not old_id:
            continue
        same_text = str(old.text or "") == str(new.text or "")
        same_time = (
            round(float(old.start), 3),
            round(float(old.end), 3),
        ) == (
            round(float(new.start), 3),
            round(float(new.end), 3),
        )
        if same_text or same_time:
            new.id = old_id


def _align_ai_initial(
    previous: "TranslationTrack | None",
    track: "TranslationTrack",
    *,
    ai_initial: list[str] | None = None,
    ai_indices: set[int] | None = None,
) -> list[str]:
    """算出这一轨的 `ai_initial`（与 `texts` 等长）。规则见 `set_translation`。"""
    count = len(track.texts)
    base = ["" for _ in range(count)]
    if previous is not None and len(previous.ai_initial) == count:
        base = list(previous.ai_initial)
    if ai_initial is not None:
        incoming = [str(item or "") for item in ai_initial]
        for index in range(count):
            base[index] = incoming[index] if index < len(incoming) else ""
        return base
    if ai_indices is None:
        # 没给来源：这轨的 ai_initial 不是本次产生的（草稿恢复 / 历史回滚），
        # 只做长度对齐，绝不拿「当前译文」冒充 AI 初译。
        return base
    for index in sorted(ai_indices):
        if 0 <= index < count and track.texts[index].strip() and not base[index].strip():
            base[index] = track.texts[index]
    return base


def _copy_chapters(marks: list[ChapterMark]) -> list[ChapterMark]:
    """章节标记的浅拷贝：历史快照必须与当前列表脱钩（否则一条改名会改到旧快照上）。"""
    return [
        ChapterMark(id=mark.id, start=mark.start, end=mark.end, title=mark.title)
        for mark in marks
    ]


def _copy_tracks(tracks: dict[str, "TranslationTrack"]) -> dict[str, "TranslationTrack"]:
    """译文轨快照：结构性编辑与撤销必须一起回滚，否则时间轴与译文会错位。"""
    return {lang: track.copy() for lang, track in tracks.items()}


# 每个语种独立保留多少步"上一次的译文"。译文不走 review_cues 的撤销栈（D-3），
# 否则改一句原文会把整条时间轴的撤销历史搅乱。
TRACK_UNDO_LIMIT = 20


@dataclass
class TranslationTrack:
    """一个语种的译文轨：与 review_cues **逐条对齐**。

    ``base`` 是生成时的原文快照，用来算"哪几条译文已经过期"（`core.i18n.stale_indices`）。
    结构性编辑（插入 / 删除 / 切割 / 合并）必须同步搬动轨里对应位置的条目，
    否则删一句原文就会让后面所有译文整体错位一条。
    """

    lang: str
    texts: list[str]
    base: list[str]
    created_at: float = field(default_factory=time.time)
    entry: str = "in-app"
    #: **AI 初译**快照（与 `texts` 逐条对齐，缺省空串）：
    #: 「AI 初译 vs 人工精修」的差异是翻译风格库的采集源（执行方案 §4.2）。
    #: 人工 `patch_translation` 永不覆盖它；整轨 AI 应用 / 补译才写入。
    ai_initial: list[str] = field(default_factory=list)

    def copy(self) -> "TranslationTrack":
        return TranslationTrack(
            lang=self.lang,
            texts=list(self.texts),
            base=list(self.base),
            created_at=self.created_at,
            entry=self.entry,
            ai_initial=list(self.ai_initial),
        )

    def to_dict(self) -> dict:
        return {
            "lang": self.lang,
            "texts": list(self.texts),
            "base": list(self.base),
            "ai_initial": list(self.ai_initial),
            "created_at": self.created_at,
            "entry": self.entry,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TranslationTrack":
        texts = [str(t or "") for t in (data.get("texts") or [])]
        ai_initial = [str(t or "") for t in (data.get("ai_initial") or [])]
        if len(ai_initial) != len(texts):
            # 旧快照没有这个字段：长度对不齐就整段丢弃，绝不让错位的「AI 初译」
            # 贴到别的句子上（宁可没有候选，也不产出错误的三元组）。
            ai_initial = ["" for _ in texts]
        return cls(
            lang=str(data.get("lang") or ""),
            texts=texts,
            base=[str(t or "") for t in (data.get("base") or [])],
            created_at=float(data.get("created_at") or time.time()),
            entry=str(data.get("entry") or "in-app"),
            ai_initial=ai_initial,
        )


# --------------------------------------------------------------------------- 第二版本
#
# 第二引擎整片稿是**参考文档**，不是核对基线：它不进 50 步 history，也不允许
# 在复核页直接改；采用哪一句永远回核对台做。但它必须按媒体身份落盘，否则
# 「切到别的片再切回来」第二版就丢了（Q11）。

ALT_REVIEW_VERSION = 1


def media_cache_key(media_path: str | Path) -> str:
    """媒体身份：绝对路径 + 文件大小 + mtime（文件不存在时只按路径）。

    实现在 `core/sidecar.py`（第 7 份副本收口到那里）；这里保留公开名字，
    因为 `routes_media` / `routes_session` 都在用。
    """
    return sidecar.media_identity(media_path)


def alt_cache_path(output_dir: str | Path, media_path: str | Path) -> Path:
    """第二版边车文件：放在工作草稿缓存目录（output_dir），按媒体身份分段。"""
    return sidecar.sidecar_path(
        output_dir,
        media_path,
        subdir="",
        suffix="autosave_draft.alt.json",
        stem_fallback="subtitles",
    )


@dataclass
class AltReview:
    """一份第二引擎整片稿。``source`` 与 ``review_source`` 同构。"""

    engine: str
    cues: list[SubtitleCue]
    source: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    params: dict = field(default_factory=dict)
    media_path: str = ""

    def copy(self) -> "AltReview":
        return AltReview(
            engine=self.engine,
            cues=_copy(self.cues),
            source=dict(self.source),
            created_at=self.created_at,
            params=copy.deepcopy(self.params),
            media_path=self.media_path,
        )

    def to_dict(self) -> dict:
        return {
            "version": ALT_REVIEW_VERSION,
            "engine": self.engine,
            "cues": [
                {"start": cue.start, "end": cue.end, "text": cue.text} for cue in self.cues
            ],
            "source": dict(self.source),
            "created_at": self.created_at,
            "params": copy.deepcopy(self.params),
            "media_path": self.media_path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AltReview | None":
        if not isinstance(data, dict):
            return None
        raw_cues = data.get("cues")
        if not isinstance(raw_cues, list):
            return None
        cues: list[SubtitleCue] = []
        for item in raw_cues:
            if not isinstance(item, dict):
                return None
            try:
                cues.append(
                    SubtitleCue(
                        start=float(item.get("start") or 0.0),
                        end=float(item.get("end") or 0.0),
                        text=str(item.get("text") or ""),
                    )
                )
            except (TypeError, ValueError):
                return None
        return cls(
            engine=str(data.get("engine") or ""),
            cues=cues,
            source=dict(data.get("source") or {}),
            created_at=float(data.get("created_at") or time.time()),
            params=dict(data.get("params") or {}),
            media_path=str(data.get("media_path") or ""),
        )


@dataclass
class HistoryState:
    """时间线上的一个**完整工作区状态**。

    统一撤销的唯一真源：字幕、全部译文轨、质检队列、导出设置与 AI diff 草稿
    都在这份快照里，所以一次 ⌘Z 不会只撤回其中一块。标签挂在「操作产生后的
    状态」上：撤回时返回的就是这个标签，历史列表里用户看到的是「这一步做了什么」。

    ``source`` 必须和字幕一起回滚：导入一份别的字幕后再 ⌘Z，右侧检查器要
    恢复成「这次转写」，而不是继续把当前表当导入文件。

    ``coalesce`` 是服务端合并连续调整用的键（例如 ``style.size``），不参与回滚。
    """

    cues: list[SubtitleCue]
    label: str
    at: float = field(default_factory=time.time)
    source: dict = field(default_factory=dict)
    translations: dict[str, TranslationTrack] = field(default_factory=dict)
    qa_payload: str = ""
    export_ui: dict = field(default_factory=dict)
    ai_draft: dict = field(default_factory=dict)
    # 章节 / 时刻点标记：和字幕同一条时间线，⌘Z 一次退掉「新建/改名/改时间/删除」。
    chapters: list[ChapterMark] = field(default_factory=list)
    # 校对断点（进度水位线）：同样进统一时间线，⌘Z 能退回上一个水位线。
    bookmark: dict = field(default_factory=dict)
    # 疑难句标记（人工「待回听 / 低把握」，按字幕稳定 id）：与 cues 同一条时间线，
    # 一次 ⌘Z 同时退回字幕与标记，不会只退一半。
    uncertain: list[dict] = field(default_factory=list)
    coalesce: str = ""


@dataclass
class Session:
    id: str
    media_id: str | None = None
    # 最近一次转写结果
    latest_cues: list[SubtitleCue] = field(default_factory=list)
    # 核对基线（可编辑，所有 cue 增删改都作用在它上面）
    review_cues: list[SubtitleCue] = field(default_factory=list)
    # 当前核对表的来源：{kind, name, path, job_id, at}。
    # 右侧检查器的「质检速览 / 生效参数 / 输出」必须据此判断能不能引用
    # 最近一次转写的报告；导入了一版别的字幕时，绝不能继续展示上一次的质检数字。
    review_source: dict = field(default_factory=dict)
    # 可回溯时间线：history[0] 是「起始状态」，之后每一步是一次操作后的完整快照。
    # 不用双栈，是因为界面要列「每一步是什么」并且允许点任意一步跳过去；
    # 双栈只保留了「上一步」，没有可回溯的中间态可展示。
    history: list[HistoryState] = field(default_factory=list)
    history_cursor: int = -1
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
                self.on_workspace_event({"type": "workspace_changed", "session_id": self.id, "rev": self.workspace_revision, "domains": list(domains), "ts": self.updated_at})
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
    ) -> dict:
        """记录外部 CLI / Agent 的有效操作，同步追加到环形时间线（零台词正文）。"""
        clean_label = " ".join(str(label or "").split()).strip()[:120] or "外部操作"
        clean_delta = " ".join(str(delta or "").split()).strip()[:48]
        cat, stg = infer_activity_category(
            clean_label,
            path=path,
            explicit_category=category,
            explicit_stage=stage,
        )
        with self.lock:
            eff_scope = str(scope_label or "").strip()[:80]
            if not eff_scope and isinstance(self.active_scope, dict):
                eff_scope = str(self.active_scope.get("label") or "").strip()[:80]
            self._timeline_seq += 1
            public_item = {
                "id": self._timeline_seq,
                "at": round(time.time(), 3),
                "source": str(source or "cli").strip()[:32] or "cli",
                "category": cat,
                "label": clean_label,
                "stage": stg,
                "scope_label": eff_scope,
                "delta": clean_delta,
                "focus_index": int(focus_index) if focus_index is not None else None,
                "focus_time": round(float(focus_time), 3) if focus_time is not None else None,
            }
            stored = dict(public_item)
            if replace_key:
                stored["_replace_key"] = str(replace_key)
                if (
                    self.agent_timeline
                    and self.agent_timeline[-1].get("_replace_key") == stored["_replace_key"]
                ):
                    self.agent_timeline[-1] = stored
                else:
                    self.agent_timeline.append(stored)
            else:
                self.agent_timeline.append(stored)
            self.agent_activity = dict(public_item)
            self.updated_at = time.time()
            return dict(public_item)

    def timeline_snapshot(
        self,
        *,
        limit: int = 30,
        since_id: int | None = None,
    ) -> list[dict]:
        """返回最近 ``limit`` 条 Agent 活动记录（按 id 升序，去除内部键）。"""
        cap = max(1, min(AGENT_TIMELINE_LIMIT, int(limit or 30)))
        with self.lock:
            rows = list(self.agent_timeline)
        if since_id is not None:
            rows = [r for r in rows if int(r.get("id") or 0) > int(since_id)]
        rows = rows[-cap:]
        return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]

    def get_active_scope(self) -> dict | None:
        with self.lock:
            return dict(self.active_scope) if isinstance(self.active_scope, dict) else None

    def set_active_scope(self, scope: dict | None) -> dict | None:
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
                saved = load_mode(output_dir, self.media_path)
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
                saved_path = save_mode(target_dir, self.media_path, normalized)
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

    # -- 历史 ---------------------------------------------------------------

    def _state(self, label: str, coalesce: str = "") -> HistoryState:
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
        )

    def _ensure_baseline(self) -> None:
        """第一次编辑前把当前内容记为「起始状态」。

        不能在建会话时立刻记：那时还没有导入任何字幕，空基线没有意义；
        等到第一次真正要改的时候记，才能保证 ⌘Z 能退回导入前的样子。
        """
        if not self.history:
            self.history = [self._state("起始状态")]
            self.history_cursor = 0

    def record(self, label: str, coalesce: str = "") -> None:
        """公开入口：把当前状态记成时间线上的一步。"""
        self._record(label, coalesce=coalesce)

    def ensure_baseline(self) -> None:
        """在**改动之前**先固定「起始状态」。

        译文 / 质检 / 导出设置这类路径是「先改状态再 record」，如果不提前
        建基线，第一次改动会被并进起始状态，⌘Z 就退不回去。
        """
        with self.lock:
            self._ensure_baseline()

    def _record(self, label: str, coalesce: str = "") -> None:
        with self.lock:
            self._ensure_baseline()
            now = time.time()
            text = (label or "编辑").strip()[:120] or "编辑"
            # 同一类连续调整（滑杆 / 同一行 AI 建议）在窗口内合并成一步：
            # 拖一次字号不应该塞进几十条历史。
            if (
                coalesce
                and self.history_cursor > 0
                and self.history_cursor == len(self.history) - 1
            ):
                top = self.history[-1]
                if top.coalesce == coalesce and now - top.at <= COALESCE_SECONDS:
                    merged = self._state(text, coalesce)
                    merged.at = now
                    self.history[-1] = merged
                    self.updated_at = now
                    return
            # 从历史中间编辑：截断后面的分支，与普通编辑器语义一致
            if self.history_cursor < len(self.history) - 1:
                del self.history[self.history_cursor + 1 :]
            self.history.append(self._state(text, coalesce))
            self.history_cursor = len(self.history) - 1
            overflow = len(self.history) - (HISTORY_LIMIT + 1)
            if overflow > 0:
                del self.history[:overflow]
                self.history_cursor -= overflow
            self.updated_at = now

    def _apply_state(self, state: HistoryState) -> None:
        """把一份快照写回会话；撤销 / 重做 / 跳转共用。"""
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
            write_audit_payload(self.media_path, payload)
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
                self._record(label, coalesce=coalesce)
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
            self._ensure_baseline()
            if self.history_cursor <= 0:
                return None
            label = self.history[self.history_cursor].label
            self.history_cursor -= 1
            self._apply_state(self.history[self.history_cursor])
            return label

    def redo(self) -> str | None:
        with self.lock:
            self._ensure_baseline()
            if self.history_cursor >= len(self.history) - 1:
                return None
            self.history_cursor += 1
            state = self.history[self.history_cursor]
            self._apply_state(state)
            return state.label

    def jump_history(self, index: int) -> str | None:
        """点历史里的任意一步：直接回到那个状态。

        越界返回 None；不产生新的历史条目——跳转不是编辑，时间线保持原样。
        """
        with self.lock:
            self._ensure_baseline()
            if not 0 <= index < len(self.history):
                return None
            self.history_cursor = index
            state = self.history[index]
            self._apply_state(state)
            return state.label

    def history_items(self) -> list[dict]:
        with self.lock:
            self._ensure_baseline()
            items = []
            for i, state in enumerate(self.history):
                if i == self.history_cursor:
                    status = "current"
                elif i < self.history_cursor:
                    status = "past"
                else:
                    status = "undone"
                items.append(
                    {
                        "id": i,
                        "label": state.label,
                        "at": state.at,
                        "state": status,
                        "cue_count": len(state.cues),
                    }
                )
            return items

    # -- 变更（全部返回是否成功，越界不抛异常） ------------------------------

    def replace_review(
        self,
        cues: list[SubtitleCue],
        label: str = "替换全部字幕",
        *,
        source: dict | None = None,
        record: bool = True,
        keep_translations: bool = False,
    ) -> dict[str, list[int]]:
        """整表替换；``source`` 非空时同步改写这张表的来源。

        来源必须和字幕一起进历史：先导入 A、再导入 B、再 ⌘Z 时，回退的是
        「B 的字幕 + B 的来源」，不能只回退字幕而让检查器继续把 B 当当前文件。
        普通编辑（AI 应用、查找替换）不传 ``source``，保留原来源。

        条数变了的整表替换会让任何旧译文轨无法逐条对齐，这里统一丢弃错位的轨；
        条数没变的替换保留轨（内容变化由 stale 计算如实反映）。**只动句读**的
        改动不算原文过期，会在压历史之前把 base 静默对齐（见
        :func:`core.i18n.rebase_punctuation_base`）。

        ``keep_translations`` 只给**局部转写**（核对台的「转写选区 / 重转此句」）
        用：条数变了也不丢轨，按 :func:`core.i18n.remap_track` 的规则搬移，
        区间外条目的译文一条不动，新条目留空待译。整片重转不能开——时间轴全变了，
        搬过去只会把上一版的译文塞给新一版的句子。

        返回 ``{语种: 被对齐的下标}``，路由把它放进快照，渲染层据此就地更新本地
        base（不能靠重拉全量轨：那会把正在编辑的输入框回灌）。

        疑难句标记（2026-12-08）：整表替换只在 id 能匹配时保留标记。按内容补出的
        确定性 id 让「导入同一份 SRT 再撤销」这类操作保留标记；真正换了一版稿
        （id 全换、文本也变）时标记会被清除，路由据 ``uncertain_dropped`` 提示用户。
        """
        with self.lock:
            self._ensure_baseline()
            previous = self.review_cues
            had_translations = bool(self.translations)
            _inherit_missing_ids(previous, cues)
            self.review_cues = _copy(cues)
            before_flags = len(self.uncertain)
            self._rebuild_uncertain()
            self._refresh_bookmark_text()
            # 丢弃条数是「本次操作的说明」，不进历史；路由读它在提示里说清楚。
            self.last_uncertain_dropped = max(0, before_flags - len(self.uncertain))
            if source is not None:
                self.review_source = dict(source)
            if keep_translations and self.translations:
                self._remap_translations(previous)
                # 平移之后的旧版整轨已经对不上新表，撤销栈只能清掉。
                self._drop_translation_undo()
            else:
                self._drop_misaligned_translations()
            rebased = self.rebase_translation_base()
            if record:
                self._record(label)
            if had_translations or self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return rebased

    def replace_range(
        self,
        from_index: int,
        to_index: int,
        cues: list[SubtitleCue],
        label: str = "断句重排：覆盖本段",
        *,
        record: bool = True,
    ) -> dict:
        """按**原稿条目索引区间**换掉一段，段外条目原样保留。

        锚点必须是索引而不是模型给的时间：分段重排时两段的交界由原稿的切法决定，
        模型的时间漂移不该把邻段吃掉。返回被替换条数、新条数与被丢弃的译文轨。

        译文轨（2026-11-20 起）：条数变了也**不再整轨丢弃**。范围外的头部与尾部
        字幕原样保留，它们的译文按 ``delta`` 一起平移；范围内部的新条目译文置空
        （旧译文对不上新原文），若覆盖前后文本 1:1 相同则原译文保留。这样局部
        重排不会让后半片的译文全部消失；``⌘Z`` 仍由统一历史一次退回。
        """
        start = max(1, int(from_index))
        end = int(to_index)
        with self.lock:
            self._ensure_baseline()
            total = len(self.review_cues)
            if total <= 0:
                raise ValueError("当前没有字幕")
            end = min(total, end)
            if start > end:
                raise ValueError(f"片段范围不合法：第 {start}–{end} 条")
            before = total
            replaced = end - start + 1
            block = _copy(list(cues))
            merged = self.review_cues[: start - 1] + block + self.review_cues[end:]
            changed = _table_signature(merged) != _table_signature(self.review_cues)
            shifted = (
                self._shift_translations_for_range(self.review_cues, start, end, block)
                if changed
                else []
            )
            self.review_cues = merged
            # 重排换掉的这一段：标记跟着 id 走（区间外条目 untouched，区间内旧 id
            # 已经消失 → 它的标记一并清掉，避免指向不存在的句子）。
            self._rebuild_uncertain()
            dropped = sorted(self.translations)
            self._drop_misaligned_translations()
            dropped = [lang for lang in dropped if lang not in self.translations]
            if changed and (shifted or dropped):
                self._drop_translation_undo()
            if record and changed:
                self._record(label)
            if changed:
                if shifted or dropped or self.translations:
                    self.bump("cues", "translations")
                else:
                    self.bump("cues")
            return {
                "from": start,
                "to": end,
                "replaced": replaced,
                "inserted": len(block),
                "count": len(self.review_cues),
                "count_before": before,
                "changed": changed,
                "dropped_translations": dropped,
                "shifted_translations": shifted,
                "uncertain": copy.deepcopy(self.uncertain),
            }

    def _remap_translations(self, old_cues: list[SubtitleCue]) -> None:
        """把现有各语种译文轨按 ``old_cues → review_cues`` 映射过去。

        规则在 :func:`core.i18n.remap_track`（纯函数、有单测）。这里只负责替换
        轨对象并保留 created_at / entry。
        """
        for lang, track in list(self.translations.items()):
            texts, base, _stats = remap_track(
                old_cues, self.review_cues, track.texts, track.base
            )
            # `ai_initial` 用同一套匹配搬迁（判断只依赖 cues，不依赖文本内容）。
            ai_initial, _unused, _stats2 = remap_track(
                old_cues,
                self.review_cues,
                track.ai_initial if len(track.ai_initial) == len(track.texts) else [],
                track.base,
            )
            self.translations[lang] = TranslationTrack(
                lang=lang,
                texts=texts,
                base=base,
                created_at=track.created_at,
                entry=track.entry,
                ai_initial=ai_initial,
            )

    def _shift_translations_for_range(
        self,
        old_cues: list[SubtitleCue],
        start: int,
        end: int,
        block: list[SubtitleCue],
    ) -> list[str]:
        """把范围外的译文按条目位移一起搬走，范围内新条目留空。

        ``start`` / ``end`` 是覆盖**前**的原稿区间（1 基、含两端）。返回被平移的
        语种列表。已经对不齐的旧轨不在这里处理，交给 ``_drop_misaligned_translations``。
        """
        total = len(old_cues)
        replaced = end - start + 1
        same_inside = len(block) == replaced and all(
            block[offset].text == old_cues[start - 1 + offset].text
            for offset in range(replaced)
        )
        shifted: list[str] = []
        for lang, track in list(self.translations.items()):
            if len(track.texts) != total:
                continue
            base = list(track.base[:total])
            if len(base) < total:
                base.extend([""] * (total - len(base)))
            if same_inside:
                mid_texts = list(track.texts[start - 1 : end])
                mid_base = base[start - 1 : end]
                mid_ai = list(track.ai_initial[start - 1 : end])
            else:
                mid_texts = ["" for _ in block]
                mid_base = [cue.text for cue in block]
                mid_ai = ["" for _ in block]
            texts = list(track.texts[: start - 1]) + mid_texts + list(track.texts[end:])
            new_base = base[: start - 1] + mid_base + base[end:]
            old_ai = (
                list(track.ai_initial[:total])
                if len(track.ai_initial) == total
                else ["" for _ in range(total)]
            )
            ai_initial = old_ai[: start - 1] + mid_ai + old_ai[end:]
            self.translations[lang] = TranslationTrack(
                lang=lang,
                texts=texts,
                base=new_base,
                created_at=track.created_at,
                entry=track.entry,
                ai_initial=ai_initial,
            )
            self.translation_undo.pop(lang, None)
            shifted.append(lang)
        return shifted

    def rebase_translation_base(self) -> dict[str, list[int]]:
        """把「只动句读」的原文同步进各语种译文 base，返回被对齐的下标。

        这不是一次编辑：不压历史、不改 `updated_at`。清理标点（整轨 replace-all）
        与手工改一条都走这里；恢复草稿后也调一次，把上一版留下的标点噪声清掉。
        """
        out: dict[str, list[int]] = {}
        with self.lock:
            for lang, track in self.translations.items():
                base, rebased = rebase_punctuation_base(self.review_cues, track.base)
                if rebased:
                    track.base = base
                    out[lang] = rebased
        return out

    def _drop_misaligned_translations(self) -> None:
        """删掉条数已与字幕对不上的译文轨，绝不让错位的轨继续存在。"""
        count = len(self.review_cues)
        for lang in list(self.translations):
            if len(self.translations[lang].texts) != count:
                self.translations.pop(lang, None)
                self.translation_undo.pop(lang, None)

    def _drop_translation_undo(self) -> None:
        """结构性编辑后旧版整轨已无法对齐，清掉该语种的整轨撤销栈。"""
        self.translation_undo.clear()

    def _remove_translation_at(self, index: int) -> None:
        for track in self.translations.values():
            if 0 <= index < len(track.texts):
                del track.texts[index]
            if 0 <= index < len(track.base):
                del track.base[index]
            if 0 <= index < len(track.ai_initial):
                del track.ai_initial[index]

    def _insert_translation_at(self, index: int) -> None:
        for track in self.translations.values():
            pos = max(0, min(index, len(track.texts)))
            track.texts.insert(pos, "")
            pos_base = max(0, min(index, len(track.base)))
            track.base.insert(pos_base, "")
            pos_ai = max(0, min(index, len(track.ai_initial)))
            track.ai_initial.insert(pos_ai, "")

    def update_cue(
        self,
        index: int,
        start: float,
        end: float,
        text: str,
        label: str = "",
    ) -> dict[str, list[int]] | None:
        """改一条字幕。越界返回 ``None``；否则返回被静默对齐的译文 base。

        只改标点 / 空白时不算「原文改了」：base 跟着更新，译文的过期提示不弹。
        """
        with self.lock:
            if not 0 <= index < len(self.review_cues):
                return None
            self._ensure_baseline()
            # 改文字 / 改时间但 id 不变：疑难标记继续跟着这一句（锚点刷新）。
            self.review_cues[index] = SubtitleCue(
                start=start, end=end, text=text, id=self.review_cues[index].id
            )
            self._rebuild_uncertain()
            rebased = self.rebase_translation_base()
            self._record(label or f"修改第 {index + 1} 条")
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return rebased

    def delete_cue(self, index: int, label: str = "") -> bool:
        """删除一条：译文轨同步删掉同一位置，后面的译文不会整体前移一条。"""
        with self.lock:
            if not 0 <= index < len(self.review_cues):
                return False
            self._ensure_baseline()
            gone = self.review_cues[index].id
            del self.review_cues[index]
            self._remove_translation_at(index)
            self._drop_translation_undo()
            # 删掉的那句话没了：指向它的疑难标记一并消失（不留悬空 id）。
            self.uncertain = drop_flags(self.uncertain, [gone])
            self._persist_uncertain()
            self._record(label or f"删除第 {index + 1} 条")
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return True

    def delete_cues(self, indices: list[int], label: str = "") -> int:
        """批量删除（底部轨道多选）：一次历史、译文轨同步。返回实际删除条数。"""
        with self.lock:
            valid = sorted(
                {int(i) for i in indices if 0 <= int(i) < len(self.review_cues)},
                reverse=True,
            )
            if not valid:
                return 0
            self._ensure_baseline()
            gone = [self.review_cues[index].id for index in valid]
            for index in valid:
                del self.review_cues[index]
                self._remove_translation_at(index)
            self._drop_translation_undo()
            self.uncertain = drop_flags(self.uncertain, gone)
            self._persist_uncertain()
            text = label or f"删除选中的 {len(valid)} 条字幕"
            self._record(text)
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return len(valid)

    def insert_cue(
        self,
        index: int,
        start: float,
        end: float,
        text: str,
        label: str = "",
        translations: dict[str, dict[str, str]] | None = None,
    ) -> bool:
        """插入一条：译文轨在同一位置插入空占位，后续条目不会错位。

        ``translations`` 是「复制 / 粘贴一条带译文的字幕」用的：只覆盖**当前
        会话已存在**的语种；不存在的 lang 直接忽略，绝不凭空新建一条残缺的轨。
        每个语种的 ``base`` 原样写回，过期状态不会被粘贴洗掉。
        """
        with self.lock:
            if not 0 <= index <= len(self.review_cues):
                return False
            self._ensure_baseline()
            self.review_cues.insert(
                index,
                SubtitleCue(
                    start=start,
                    end=end,
                    text=text,
                    id=fresh_id_for(start, end, text, self.review_cues),
                ),
            )
            self._insert_translation_at(index)
            for lang, item in (translations or {}).items():
                track = self.translations.get(lang)
                if track is None or not 0 <= index < len(track.texts):
                    continue
                track.texts[index] = str(item.get("text", ""))
                while len(track.ai_initial) < len(track.texts):
                    track.ai_initial.append("")
                if 0 <= index < len(track.base):
                    track.base[index] = str(item.get("base", track.texts[index]))
            self._drop_translation_undo()
            self._record(label or f"插入第 {index + 1} 条")
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return True

    def split_cue(self, index: int, at: float, min_duration: float = 0.05) -> int:
        """在 ``at`` 处把一条字幕切成两条；两段都保留完整原文。

        用户明确要求切开后两段都先保留原句（若自动判断断点内容不可靠），
        再由用户分别删减。译文同样复制一份，双语轨道不会错位。
        返回新插入的后半段下标；失败返回 -1。
        """
        with self.lock:
            if not 0 <= index < len(self.review_cues):
                return -1
            cue = self.review_cues[index]
            span = cue.end - cue.start
            if span <= min_duration * 2:
                return -1
            point = max(cue.start + min_duration, min(cue.end - min_duration, float(at)))
            if point - cue.start < min_duration or cue.end - point < min_duration:
                return -1
            self._ensure_baseline()
            # 前半段留住原 id（它的起点没变）；后半段拿新 id。
            right_id = fresh_id_for(point, cue.end, cue.text, self.review_cues)
            left = SubtitleCue(
                start=cue.start, end=round(point, 3), text=cue.text, id=cue.id
            )
            right = SubtitleCue(
                start=round(point, 3), end=cue.end, text=cue.text, id=right_id
            )
            self.review_cues[index] = left
            self.review_cues.insert(index + 1, right)
            # 疑点静默丢失比多标一句更糟：两段都继承标记。
            self.uncertain = split_flag(self.uncertain, cue, right, at=time.time())
            self._persist_uncertain()
            for track in self.translations.values():
                text = track.texts[index] if 0 <= index < len(track.texts) else ""
                track.texts.insert(index + 1, text)
                base = track.base[index] if 0 <= index < len(track.base) else ""
                track.base.insert(index + 1, base)
                # 两半都是从「这一句」切出来的，AI 初译跟着复制一份；
                # 之后用户只改后半段时，前半段仍是「原样通过」。
                ai = track.ai_initial[index] if 0 <= index < len(track.ai_initial) else ""
                track.ai_initial.insert(index + 1, ai)
            self._drop_translation_undo()
            self._record(f"切割第 {index + 1} 条字幕")
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return index + 1

    def merge_cues(self, indices: list[int]) -> int:
        """把连续的多条字幕合并成一条（区间取首尾，文本按顺序拼接）。

        双语时译文按同样规则拼接，合并后仍然逐条对齐。返回合并后的下标；
        不足两条或下标不连续时返回 -1。
        """
        with self.lock:
            ordered = sorted({int(i) for i in indices})
            if len(ordered) < 2:
                return -1
            first, last = ordered[0], ordered[-1]
            if ordered != list(range(first, last + 1)):
                return -1
            if first < 0 or last >= len(self.review_cues):
                return -1
            self._ensure_baseline()
            span = self.review_cues[first:last + 1]
            merged = SubtitleCue(
                start=span[0].start,
                end=span[-1].end,
                text=join_cue_texts([cue.text for cue in span]),
                id=span[0].id,
            )
            self.review_cues[first:last + 1] = [merged]
            self.uncertain = merge_flags(
                self.uncertain, span, merged, at=time.time()
            )
            self._persist_uncertain()
            count = last - first + 1
            for track in self.translations.values():
                texts = track.texts[first:last + 1]
                bases = track.base[first:last + 1]
                ai_slice = track.ai_initial[first:last + 1]
                track.texts[first:last + 1] = [join_cue_texts(texts)]
                track.base[first:last + 1] = [join_cue_texts(bases)]
                track.ai_initial[first:last + 1] = [
                    join_cue_texts(ai_slice) if any(str(x).strip() for x in ai_slice) else ""
                ]
            self._drop_translation_undo()
            self._record(f"合并 {count} 条字幕")
            if self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
            return first

    def clear_review(self, label: str = "清空全部字幕") -> None:
        with self.lock:
            self._ensure_baseline()
            had_translations = bool(self.translations)
            self.review_cues = []
            # 字幕清空后旧来源（哪次转写 / 哪个导入文件）已经无意义；
            # 检查器不该继续展示那份报告或参数。
            self.review_source = {}
            self.translations.clear()
            self.translation_undo.clear()
            # 疑难标记指向的句子已经没了，一起清空（边车同步，重启后不会诈尸）。
            self.uncertain = []
            self._persist_uncertain()
            self._record(label)
            if had_translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")

    def reset_for_media(self) -> None:
        """换片：清空上一部片的所有字幕、译文、历史与来源，绝不串片。

        第二版稿只在**内存**里清掉；磁盘边车保留，切回原片时还能恢复。
        """
        with self.lock:
            self.alt_review = None
            self.alt_review_key = ""
            self.review_cues = []
            self.latest_cues = []
            self.translations.clear()
            self.translation_undo.clear()
            self.review_source = {}
            self.qa_payload = ""
            self.active_scope = None
            self.agent_activity = None
            self.agent_timeline.clear()
            self.recent_attempts.clear()
            self.diag_run_id = f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"
            self.export_ui = {}
            self.ai_draft = {}
            self.chapters = []
            self.bookmark = {}
            self.uncertain = []
            self.mode = MODE_STANDARD
            self.mode_remembered = False
            self.playhead = 0.0
            self.track_pref = {}
            self._last_anomaly_scan = None
            self.history = []
            self.history_cursor = -1
            self.bump("cues", "translations", "qa", "chapters", "glossary", "alt")

    # -- 章节标记 -----------------------------------------------------------

    def sync_chapters(
        self,
        *,
        media_path: str,
        output_dir: str | Path,
        restore: bool = True,
        duration: float = 0.0,
    ) -> list[ChapterMark]:
        """绑定媒体时同步章节：清内存后从边车恢复（与第二版稿同一套语义）。

        `restore=False` 用于「换到一部新片」：新片没有边车，内存必须先清空，
        否则会把上一部的章节带到新片上。
        """
        with self.lock:
            self.chapters_dir = str(output_dir or "")
            self.media_path = str(media_path or self.media_path)
            marks = (
                load_marks(output_dir, media_path)
                if (restore and media_path and output_dir)
                else []
            )
            self.chapters = normalize_marks(marks, duration)
            self.updated_at = time.time()
            return _copy_chapters(self.chapters)

    def set_chapters(
        self,
        marks: list[dict] | list[ChapterMark],
        *,
        label: str,
        duration: float = 0.0,
    ) -> list[ChapterMark]:
        """整表替换章节并记一步历史（新建 / 改名 / 改时间 / 删除都走这里）。

        为什么接受整表：四个操作在前端都很容易表达成「新列表」，而逐个动作
        接口会让「改名 + 微调时间」变成两步历史。整表 + 一个有意义的 label
        才是「一次操作 = 一步 ⌘Z」。
        """
        with self.lock:
            # 在写入新章节前固定起始状态：否则首次编辑时基线会记成新值，⌘Z 退不回原状。
            self._ensure_baseline()

            def as_mark(item):
                if isinstance(item, ChapterMark):
                    return item
                return ChapterMark.from_mapping(dict(item))

            incoming = [as_mark(item) for item in marks]
            self.chapters = normalize_marks(incoming, duration)
            text = (label or "编辑章节标记").strip()[:120] or "编辑章节标记"
            self._record(text)
            self._persist_chapters()
            self._sync_active_scope_with_chapters(duration=duration)
            self.bump("chapters")
            return _copy_chapters(self.chapters)

    def _sync_active_scope_with_chapters(self, duration: float = 0.0) -> bool:
        """章节改名 / 重排 / 改时后，自动刷新绑定的 `active_scope.label` 与起止区间。"""
        scope = self.active_scope
        if not isinstance(scope, dict) or not self.chapters:
            return False
        cid = str(scope.get("chapter_id") or "").strip()
        s_start = float(scope.get("start") or 0.0)
        s_end = float(scope.get("end") or 0.0)

        matched_idx: int | None = None
        if cid:
            for idx, mark in enumerate(self.chapters):
                if mark.id == cid:
                    matched_idx = idx
                    break
        if matched_idx is None:
            for idx, mark in enumerate(self.chapters):
                if mark.end is None:
                    continue
                eff_e = effective_mark_end(self.chapters, idx, duration)
                if abs(float(mark.start) - s_start) <= 0.05 and abs(eff_e - s_end) <= 0.05:
                    matched_idx = idx
                    break
        if matched_idx is None:
            return False

        mark = self.chapters[matched_idx]
        next_start = round(float(mark.start), 3)
        next_end = effective_mark_end(self.chapters, matched_idx, duration) if mark.end is not None else round(s_end, 3)
        next_label = (mark.title or mark.id).strip()
        start_tc = format_clock(next_start)
        end_tc = format_clock(next_end)
        next_range = f"{start_tc}–{end_tc}"

        changed = (
            scope.get("label") != next_label
            or scope.get("chapter_id") != mark.id
            or abs(float(scope.get("start") or 0.0) - next_start) > 1e-3
            or abs(float(scope.get("end") or 0.0) - next_end) > 1e-3
        )
        if not changed:
            return False
        scope["chapter_id"] = mark.id
        scope["label"] = next_label
        scope["start"] = next_start
        scope["end"] = next_end
        scope["start_tc"] = start_tc
        scope["end_tc"] = end_tc
        scope["range_tc"] = next_range
        return True

    def _persist_chapters(self) -> None:
        """把当前章节写到边车文件；没有绑定媒体 / 目录时静默跳过。"""
        if not (self.chapters_dir and self.media_path):
            return
        try:
            save_marks(self.chapters_dir, self.media_path, self.chapters)
        except OSError as exc:
            # 章节是可选增强：写不进去不能挡住字幕编辑 / 导出，但用户会以为
            # 「章节改了却没保存」，所以留一条 debug 供事后解释。
            log.debug("章节边车落盘失败 | %s", exc)

    def chapter_count(self) -> int:
        return len(self.chapters)

    # -- 校对断点 -----------------------------------------------------------

    def sync_bookmark(
        self,
        *,
        media_path: str,
        output_dir: str | Path,
        restore: bool = True,
    ) -> dict:
        """绑定媒体时同步断点：清内存后从边车恢复（与章节同一套语义）。

        `restore=False` 用于换到一部新片：新片没有边车，内存必须先清空，
        否则会把上一部片的进度水位线带到新片上。
        """
        with self.lock:
            self.bookmark_dir = str(output_dir or "")
            self.media_path = str(media_path or self.media_path)
            self.bookmark = (
                load_bookmark(output_dir, media_path)
                if (restore and media_path and output_dir)
                else {}
            )
            self.updated_at = time.time()
            return copy.deepcopy(self.bookmark)

    def set_bookmark(self, data: dict | None, *, label: str = "") -> dict:
        """设置 / 推进 / 清除校对断点，并记一步统一历史。

        ``data`` 为空对象 = 清除断点（空态也进历史，⌘Z 能把上一个水位线退回来）。
        """
        with self.lock:
            # 先建基线再改：第一次标记断点时 ⌘Z 要能退回「没有断点」。
            self.ensure_baseline()
            self.bookmark = normalize_bookmark(data or {})
            text = (label or "设置校对断点").strip()[:120] or "设置校对断点"
            self._record(text)
            self._persist_bookmark()
            self.bump("cues")
            return copy.deepcopy(self.bookmark)

    def _persist_bookmark(self) -> None:
        """把当前断点写到边车；没有绑定媒体 / 目录时静默跳过。"""
        if not (self.bookmark_dir and self.media_path):
            return
        save_bookmark(self.bookmark_dir, self.media_path, self.bookmark)

    def bookmark_state(self) -> dict:
        return copy.deepcopy(self.bookmark)

    # -- 疑难句标记（人工「待回听 / 低把握」）--------------------------------

    def sync_uncertain(
        self,
        *,
        media_path: str,
        output_dir: str | Path,
        restore: bool = True,
    ) -> list[dict]:
        """绑定媒体时同步疑难标记：清内存后从边车恢复（与断点同一套语义）。"""
        with self.lock:
            self.uncertain_dir = str(output_dir or "")
            self.media_path = str(media_path or self.media_path)
            self.uncertain = (
                load_uncertain(output_dir, media_path)
                if (restore and media_path and output_dir)
                else []
            )
            self.updated_at = time.time()
            return copy.deepcopy(self.uncertain)

    def _persist_uncertain(self) -> None:
        """把标记列表写到边车；没有绑定媒体 / 目录时静默跳过。"""
        if not (self.uncertain_dir and self.media_path):
            return
        save_uncertain(self.uncertain_dir, self.media_path, self.uncertain)

    def _rebuild_uncertain(self) -> None:
        """整表变化之后，把标记按 id / 锚点重新对齐到当前表。

        调用方必须已持有锁。对不上的标记会被丢掉——它们指向的句子已经不存在，
        留着只会在筛选列表里出现一条跳不动的空行。

        ``last_uncertain_dropped`` 是「本次操作丢了 N 条」的说明，默认清零；
        只有 :meth:`replace_review` 会在调用后再填上差值（它才有「整表替换」
        这个需要提示用户的语义）。
        """
        self.last_uncertain_dropped = 0
        self.uncertain = rebuild_flags(self.uncertain, self.review_cues)
        self._persist_uncertain()

    def _refresh_bookmark_text(self) -> None:
        """整表替换后刷新断点缓存的原文锚点。

        断点靠 `cue_start` 定位，**文本变了也不会丢**；但 `text` 里存的是落点那一刻
        的原文快照，`resumeHint()` 会拿它显示「上次停在这里：<旧文本>」。清理标点 /
        句首语气词之后若不刷新，用户看到的就是已经清理前的句子。

        只在 `cue_index` 仍指向同一句（起点在容差内）时同步；表被整批换掉时不动它，
        那种情形交给 `resolveBookmarkIndex()` 的就近兜底。
        """
        if not isinstance(self.bookmark, dict) or not self.bookmark:
            return
        try:
            index = int(self.bookmark.get("cue_index", -1))
        except (TypeError, ValueError):
            return
        if not (0 <= index < len(self.review_cues)):
            return
        cue = self.review_cues[index]
        try:
            anchor_start = float(self.bookmark.get("cue_start", self.bookmark.get("time", -1.0)))
        except (TypeError, ValueError):
            return
        if abs(float(cue.start) - anchor_start) > SAME_CUE_SLOP:
            return
        self.bookmark["text"] = str(cue.text or "").strip()[:200]
        self.bookmark["cue_start"] = round(float(cue.start), 3)
        self.bookmark["cue_end"] = round(float(cue.end), 3)
        self._persist_bookmark()

    def set_uncertain(
        self,
        cue_ids: list[str],
        *,
        label: str = "",
        record: bool = True,
    ) -> list[dict]:
        """按 id 列表整组替换疑难标记（渲染层一次改多条时用）。"""
        with self.lock:
            wanted = {str(cue_id or "") for cue_id in cue_ids}
            wanted.discard("")
            by_id = {cue.id: cue for cue in self.review_cues}
            kept: list[dict] = []
            now = time.time()
            for cue_id in wanted:
                cue = by_id.get(cue_id)
                if cue is None:
                    continue
                kept.append(UncertainFlag(
                    id=cue.id, start=cue.start, end=cue.end, text=cue.text, at=now,
                ).to_dict())
            if record:
                self.ensure_baseline()
            self.uncertain = normalize_flags(kept)
            self._persist_uncertain()
            if record:
                self._record((label or "更新疑难句标记").strip()[:120])
                self.bump("cues")
            else:
                self.updated_at = time.time()
            return copy.deepcopy(self.uncertain)

    def toggle_uncertain(
        self,
        index: int,
        *,
        on: bool | None = None,
        label: str = "",
    ) -> list[dict] | None:
        """切换某一句的疑难标记；越界返回 ``None``。

        这是「标记句 + 一步历史」的最小单位：标记与字幕共用同一条 50 步时间线，
        ⌘Z 一次就能撤回，不需要单独一条撤销栈。
        """
        with self.lock:
            if not 0 <= index < len(self.review_cues):
                return None
            cue = self.review_cues[index]
            self.ensure_baseline()
            was = cue.id in {item.get("id") for item in self.uncertain}
            self.uncertain = toggle_flag(self.uncertain, cue, on=on, at=time.time())
            now = cue.id in {item.get("id") for item in self.uncertain}
            verb = "标记为疑难句" if now else "取消疑难标记"
            default_label = f"{verb}：第 {index + 1} 句" if was != now else "刷新疑难标记"
            self._record((label or default_label).strip()[:120])
            self._persist_uncertain()
            self.bump("cues")
            return copy.deepcopy(self.uncertain)

    def uncertain_state(self) -> list[dict]:
        with self.lock:
            return copy.deepcopy(self.uncertain)

    # -- 第二版本（alt_review）---------------------------------------------

    def _reset_alt_memory(self) -> None:
        self.alt_review = None
        self.alt_review_key = ""

    def sync_alt_review(
        self,
        *,
        media_path: str,
        output_dir: str | Path,
        restore: bool = True,
    ) -> bool:
        """切媒体时的第二版同步：先清内存，再尝试恢复新城媒体的边车。

        返回是否发生了「媒体身份变化」（调用方据此决定要不要刷新界面）。
        同一个媒体重复调用是幂等的，不会把刚写进内存的第二版冲掉。
        """
        path = str(media_path or "")
        key = media_cache_key(path)
        with self.lock:
            if key == self.alt_review_key:
                return False
            self._reset_alt_memory()
            self.alt_review_key = key
            if not restore:
                return True
            cache = alt_cache_path(output_dir, path) if path else None
            if cache is not None and cache.exists():
                data = _load_alt_file(cache)
                alt = AltReview.from_dict(data) if data else None
                if alt is not None:
                    alt.media_path = path
                    self.alt_review = alt
            return True

    def set_alt_review(
        self,
        *,
        engine: str,
        cues: list[SubtitleCue],
        source: dict | None = None,
        params: dict | None = None,
        media_path: str = "",
        output_dir: str | Path,
        replace_range: tuple[float, float | None] | None = None,
    ) -> AltReview:
        """写入第二版并立刻落盘（边车文件），核对台一个字都不动。

        ``replace_range`` 只在区间 dual 时传：只替换该范围内的旧对照，
        范围外条目原样保留；整片模式传 None 才整列覆盖。
        """
        from core.cues import _unique_sorted_cues

        with self.lock:
            merged = _copy(cues)
            if replace_range is not None and self.alt_review is not None:
                start, end = replace_range
                limit = end if end is not None else float("inf")
                kept = [
                    cue
                    for cue in self.alt_review.cues
                    if not (float(cue.end) > float(start) and float(cue.start) < limit)
                ]
                merged = _unique_sorted_cues([*kept, *merged])
            alt = AltReview(
                engine=str(engine or ""),
                cues=merged,
                source=dict(source or {}),
                created_at=time.time(),
                params=copy.deepcopy(params or {}),
                media_path=str(media_path or ""),
            )
            self.alt_review = alt
            self.alt_review_key = media_cache_key(media_path) if media_path else ""
            if media_path:
                target = alt_cache_path(output_dir, media_path)
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    write_text_atomic(
                        target, json.dumps(alt.to_dict(), ensure_ascii=False, indent=2) + "\n"
                    )
                except OSError as exc:
                    # 落盘失败不能影响本次转写结果：内存里仍然可用，下次转写会再写。
                    log.debug("第二版稿边车落盘失败 | %s", exc)
            self.bump("alt")
            return alt

    def clear_alt_review(
        self,
        *,
        media_path: str = "",
        output_dir: str | Path = "",
        remove_cache: bool = True,
    ) -> bool:
        """丢弃第二版：内存必清，磁盘边车默认一起删（下次切回不再出现）。"""
        with self.lock:
            existed = self.alt_review is not None
            self._reset_alt_memory()
            if remove_cache and media_path and output_dir:
                target = alt_cache_path(output_dir, media_path)
                try:
                    if target.exists():
                        target.unlink()
                except OSError as exc:
                    # 删不掉只会让旧第二版下次又出现，不影响本次丢弃。
                    log.debug("第二版稿边车删除失败 | %s", exc)
            if existed:
                self.bump("alt")
            else:
                self.updated_at = time.time()
            return existed

    def alt_review_summary(self) -> dict:
        with self.lock:
            alt = self.alt_review
            if alt is None:
                return {"exists": False, "count": 0, "engine": "", "source": {}, "created_at": 0}
            return {
                "exists": True,
                "engine": alt.engine,
                "count": len(alt.cues),
                "source": dict(alt.source),
                "created_at": alt.created_at,
            }

    # -- 译文轨 -------------------------------------------------------------

    def set_translation(
        self,
        track: TranslationTrack,
        label: str = "应用译文",
        *,
        record: bool = True,
        remember: bool = True,
        ai_initial: list[str] | None = None,
        ai_indices: set[int] | None = None,
    ) -> None:
        """整轨替换；默认压一步统一历史。

        ``record=False`` 只用于「恢复草稿」这类已经在别处记过一步的批处理；
        ``remember=False`` 避免草稿恢复把旧版本塞进「撤销译文」按钮的栈。

        ``ai_initial`` / ``ai_indices``：本次写入的是不是「AI 初译」。
        - 显式给 ``ai_initial``：整段覆盖（新一轮整轨 AI 重译 / 粘贴外部译稿）；
        - 给 ``ai_indices``：只记这些位置（补译回填）；
        - 都不给：沿用上一轨的 `ai_initial`，上方空位用本次文本补齐（首次整轨应用）。
        人工改单句走 :meth:`patch_translation`，永不经过这里、也永不覆盖它。
        """
        with self.lock:
            if record:
                self._ensure_baseline()
            previous = self.translations.get(track.lang)
            if previous is not None and remember:
                stack = self.translation_undo.setdefault(track.lang, [])
                stack.append(previous.copy())
                if len(stack) > TRACK_UNDO_LIMIT:
                    stack.pop(0)
            track.ai_initial = _align_ai_initial(
                previous, track, ai_initial=ai_initial, ai_indices=ai_indices
            )
            self.translations[track.lang] = track
            if record:
                self._record(label)
            self.bump("translations")

    def undo_translation(self, lang: str) -> bool:
        """把该语种退回到上一版译文；这次退回本身也记一步，⌘Z 可再回来。"""
        with self.lock:
            stack = self.translation_undo.get(lang) or []
            if not stack:
                return False
            self._ensure_baseline()
            self.translations[lang] = stack.pop()
            if not stack:
                self.translation_undo.pop(lang, None)
            self._record(f"撤回上一版 {lang} 译文")
            self.bump("translations")
            return True

    def patch_translation(self, lang: str, index: int, text: str, label: str = "") -> bool:
        """改某一条译文（不动原文、不动时间轴），并压一步统一历史。

        人工改完译文就算「已同步」：把 ``base[index]`` 更新成当前原文，
        这样「原文改过了，译文可能需要同步」的提示会随这一次保存消失。
        """
        with self.lock:
            track = self.translations.get(lang)
            if track is None or not 0 <= index < len(track.texts):
                return False
            text = str(text or "")
            if track.texts[index] == text:
                return True
            self._ensure_baseline()
            stack = self.translation_undo.setdefault(lang, [])
            stack.append(track.copy())
            if len(stack) > TRACK_UNDO_LIMIT:
                stack.pop(0)
            track.texts[index] = text
            while len(track.base) < len(track.texts):
                track.base.append("")
            while len(track.ai_initial) < len(track.texts):
                track.ai_initial.append("")
            if 0 <= index < len(self.review_cues):
                track.base[index] = self.review_cues[index].text
            self._record(label or f"修改 {lang} 译文第 {index + 1} 条")
            self.bump("translations")
            return True

    def drop_translation(self, lang: str, label: str = "", *, record: bool = True) -> bool:
        with self.lock:
            if lang not in self.translations:
                return False
            if record:
                self._ensure_baseline()
            self.translations.pop(lang, None)
            self.translation_undo.pop(lang, None)
            if record:
                self._record(label or f"删除 {lang} 译文")
            self.bump("translations")
            return True

    def stale_translation(self, lang: str) -> list[int]:
        from core.i18n import stale_indices

        track = self.translations.get(lang)
        if track is None:
            return []
        return stale_indices(self.review_cues, track.base, track.texts)


def _load_alt_file(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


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
