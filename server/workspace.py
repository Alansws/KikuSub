"""工作区快照的**装配层**：把 `Session` 的内存状态与磁盘快照接起来。

为什么单独放在 `server/` 而不是 `sessions.py`：`Session` 已经 1900+ 行，
而「什么时候存、存什么、怎么把旧格式救回来」是一整块可以独立读懂、独立测试的
逻辑。纯编码 / 对齐 / 落盘在 `core/workspace_snapshot.py`，这里只做类型转换与
旧格式（`.autosave_draft.srt` + `.i18n.json`）的一次性迁移。

**持久化主权**（清单 §3.2-1）：草稿由 `Session` 自己在 `bump()` 之后防抖落盘，
不再依赖渲染层那十几处零散的 `scheduleDraftSave()`。谁来写都落盘：GUI、CLI、
Agent、后端本地批处理。
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core import obs
from core.subtitles import cues_to_srt, srt_to_cues
from core.textio import write_text_atomic
from core.workspace_snapshot import (
    LEGACY_SRT_SUFFIX,
    align_track_payload,
    build_snapshot,
    load_workspace,
    read_json,
    remove_snapshot,
    save_workspace,
    workspace_path,
)

from .session_history import save_persisted_agent_timeline

if TYPE_CHECKING:  # pragma: no cover - 仅类型
    from .sessions import Session

log = logging.getLogger("kikusub.workspace")

# 防抖窗口：一次批量应用会连续 bump 十几次，逐个落盘既慢又没意义。
# 500ms 兼顾「几乎实时」与「不抖」；退出时的同步 Flush 会兜住最后一段。
DEBOUNCE_SECONDS = 0.5

class WorkspacePersister:
    """一个 `Session` 的自动保存器：防抖写、同步 Flush、退场停写。"""

    __slots__ = ("_session", "_output_dir", "_registry", "_timer", "_lock", "_io_lock", "_dirty", "_stopped", "_last_error")

    def __init__(self, session: "Session", output_dir: str | Path, *, registry: Any = None) -> None:
        self._session = session
        self._output_dir = Path(output_dir)
        self._registry = registry
        self._timer: threading.Timer | None = None
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._dirty = False
        self._stopped = False
        self._last_error: str = ""

    # -- 路径 ---------------------------------------------------------------

    def path(self) -> Path | None:
        """当前快照路径；优先走 `session.project_dir`，否则按媒体指纹落盘。"""
        session = self._session
        pdir = str(getattr(session, "project_dir", "") or "")
        if pdir:
            return Path(pdir) / "workspace.json"
        media_path = str(session.media_path or "")
        if not media_path or not str(self._output_dir):
            return None
        key = str(session.media_key or "")
        if not key:
            return None
        return workspace_path(self._output_dir, media_path, key)

    # -- 调度 ---------------------------------------------------------------

    def schedule(self) -> None:
        """标脏并安排一次防抖落盘。已经排队就复用同一个计时器。"""
        with self._lock:
            if self._stopped:
                return
            self._dirty = True
            if self._timer is not None:
                return
            timer = threading.Timer(DEBOUNCE_SECONDS, self._fire)
            timer.daemon = True
            timer.name = "kikusub-workspace-save"
            self._timer = timer
            timer.start()

    def _fire(self) -> None:
        with self._lock:
            self._timer = None
            if self._stopped:
                return
        self.flush()

    # -- 写盘 ---------------------------------------------------------------

    def snapshot(self) -> dict | None:
        """把当前状态编成快照字典（不落盘）。"""
        session = self._session
        lock = getattr(session, "lock", None)
        with (lock if lock is not None else nullcontext()):
            if not session.review_cues and not session.translations:
                target = self.path()
                has_existing = target is not None and (
                    target.is_file() or target.with_name(f"{target.name}.bak").is_file()
                )
                if not has_existing and not session.export_ui and not session.ai_draft:
                    # 从未落盘且内存全空：没有值得保存的东西。
                    # 若磁盘上已有快照，则说明用户主动清空了字幕，必须写空快照覆盖以防重启复活。
                    return None
            translations = {
                lang: track.to_dict() for lang, track in (session.translations or {}).items()
            }
            return build_snapshot(
                cues=session.review_cues,
                translations=translations,
                media_path=str(session.media_path or ""),
                media_key=str(session.media_key or ""),
                review_source=session.review_source,
                track_pref=dict(getattr(session, "track_pref", {}) or {}),
                playhead=float(getattr(session, "playhead", 0.0) or 0.0),
                mode=str(session.mode or "standard"),
                chapters=session.chapters,
                bookmark=session.bookmark,
                uncertain=session.uncertain,
                export_ui=session.export_ui,
                ai_draft=session.ai_draft,
            )

    def flush(self) -> bool:
        """立刻落盘。返回是否真的写了文件。**永不抛**：保存失败不能炸掉请求。"""
        with self._io_lock:
            with self._lock:
                if self._stopped:
                    return False
                target = self.path()
                if target is None:
                    self._dirty = False
                    return False
                self._dirty = False
            started = time.perf_counter()
            try:
                payload = self.snapshot()
                pid = str(getattr(self._session, "project_id", "") or "")
                if payload is None:
                    timeline_saved = False
                    try:
                        timeline_saved = save_persisted_agent_timeline(self._session, self._output_dir)
                    except Exception:  # noqa: BLE001
                        timeline_saved = False
                    if timeline_saved and self._registry is not None and pid:
                        try:
                            self._registry.update_meta(pid)
                        except Exception:  # noqa: BLE001
                            pass
                    return timeline_saved
                save_workspace(target, payload)
                try:
                    save_persisted_agent_timeline(self._session, self._output_dir)
                except Exception:  # noqa: BLE001
                    pass
                with self._lock:
                    self._last_error = ""
                if self._registry is not None and pid:
                    try:
                        self._registry.update_meta(
                            pid,
                            cue_count=len(payload.get("cues") or []),
                            translation_langs=sorted((payload.get("translations") or {}).keys()),
                            chapter_count=len(payload.get("chapters") or []),
                            mode=str(payload.get("mode") or "standard"),
                        )
                    except Exception:  # noqa: BLE001
                        pass
            except Exception as exc:  # noqa: BLE001 - 见 docstring
                with self._lock:
                    self._dirty = True
                    self._last_error = str(exc)
                log.warning("工作区快照落盘失败 | %s", exc)
                obs.emit(
                    "workspace.flush",
                    ok=False,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_code=obs.error_code_for(exc),
                    session=getattr(self._session, "id", "?"),
                )
                return False
            obs.emit(
                "workspace.flush",
                ok=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                session=getattr(self._session, "id", "?"),
                cues=len(payload.get("cues") or []),
            )
            return True

    def stop(self, *, flush: bool = True) -> None:
        """停机：先取消排队的计时器，再（默认）同步刷一次盘。"""
        with self._lock:
            timer = self._timer
            self._timer = None
            if flush and self._dirty:
                self._stopped = False
            else:
                self._stopped = True
        if timer is not None:
            timer.cancel()
        if flush:
            self.flush()
        with self._lock:
            self._stopped = True

    @property
    def last_error(self) -> str:
        return self._last_error


# --------------------------------------------------------------------------- 读


def locate_for_media(session: "Session", output_dir: str | Path) -> tuple[dict, Path] | None:
    """读当前媒体的快照，返回 `(payload, path)`；没有就返回 None。"""
    pdir = str(getattr(session, "project_dir", "") or "")
    if pdir:
        target = workspace_path(output_dir, session.media_path or "", session.media_key or "", project_dir=pdir)
        payload = load_workspace(target)
        return (payload, target) if payload is not None else None
    media_path = str(session.media_path or "")
    key = str(session.media_key or "")
    if not media_path or not key or not str(output_dir):
        return None
    target = workspace_path(output_dir, media_path, key)
    payload = load_workspace(target)
    if payload is None:
        return None
    return payload, target


def _latest_snapshot_for_path(
    output_dir: str | Path, media_path: str
) -> tuple[Path, dict] | None:
    """在 `{stem}.*.workspace.json` 里找 `media_path` 完全相同的最新一份。"""
    stem = Path(media_path).stem or "subtitles"
    best: tuple[float, Path, dict] | None = None
    try:
        candidates = list(Path(output_dir).glob(f"{stem}.*.workspace.json"))
    except OSError:
        return None
    for candidate in candidates:
        payload = load_workspace(candidate)
        if payload is None:
            continue
        if str(payload.get("media_path") or "") != str(media_path):
            continue
        saved_at = float(payload.get("saved_at") or 0.0)
        if best is None or saved_at > best[0]:
            best = (saved_at, candidate, payload)
    if best is None:
        return None
    return best[1], best[2]


def load_for_session(session: "Session", output_dir: str | Path) -> dict:
    """绑定媒体后恢复工作区：先读新快照，再按需迁移旧草稿。

    返回 `{restored, cues, translations, dropped, aligned, source}` 供路由组装响应：

    - `restored`：是否真的从磁盘恢复了东西；
    - `aligned`：`{lang: {matched, total}}`，条数有偏差但按时间救回来的轨；
    - `dropped`：整条拒绝的语种（覆盖率太低），界面上要说出来，不许只写日志。
    """
    media_path = str(session.media_path or "")
    key = str(session.media_key or "")
    pdir = str(getattr(session, "project_dir", "") or "")
    report: dict[str, Any] = {
        "restored": False,
        "cues": 0,
        "translations": {},
        "aligned": {},
        "dropped": [],
        "source": "none",
    }
    if not str(output_dir) and not pdir:
        return report
    if pdir:
        target = workspace_path(output_dir, media_path, key, project_dir=pdir)
        payload = load_workspace(target)
        if payload is not None:
            report.update(_apply_payload(session, payload))
            report["source"] = "workspace"
            return report
        if media_path:
            legacy_srt = Path(str(output_dir)) / f"{Path(media_path).stem}{LEGACY_SRT_SUFFIX}"
            if legacy_srt.is_file():
                return _restore_legacy_srt(session, legacy_srt, report)
        return report
    if not media_path or not key:
        # 还没绑定媒体（例如只在核对台里手敲了几行）：没有指纹路径，只能读旧 SRT 草稿。
        legacy_srt = Path(str(output_dir)) / f"subtitles{LEGACY_SRT_SUFFIX}"
        if not legacy_srt.is_file():
            return report
        return _restore_legacy_srt(session, legacy_srt, report)

    target = workspace_path(output_dir, media_path, key)
    payload = load_workspace(target)
    if payload is None:
        # 指纹会随文件 mtime / 大小变化：重新封装一次同一个文件、或从云端重新
        # 下载一遍，指纹就变了。这时按**绝对路径**在同名的历史快照里找最近的一份，
        # 避免「只是文件被重写了一下，几百句译文全没了」。
        fallback = _latest_snapshot_for_path(output_dir, media_path)
        if fallback is not None:
            target, payload = fallback
            log.info("按路径找到较早的工作区快照 | %s", target)
    if payload is not None:
        report.update(_apply_payload(session, payload))
        report["source"] = "workspace"
        return report

    # 新版没有 → 试旧版（只读迁移）。迁移成功后**不删除**旧文件：
    # 用户可能装回旧版本，把它的草稿删掉等于静默毁掉他的备份。
    legacy_srt = Path(str(output_dir)) / f"{Path(media_path).stem}{LEGACY_SRT_SUFFIX}"
    if not legacy_srt.is_file():
        return report
    return _restore_legacy_srt(session, legacy_srt, report)


def _restore_legacy_srt(session: "Session", legacy_srt: Path, report: dict) -> dict:
    """旧格式的一次性迁移：`.autosave_draft.srt` + 同名 `.i18n.json`。"""
    try:
        legacy_cues = srt_to_cues(legacy_srt.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return report
    if not legacy_cues:
        return report
    legacy_i18n = legacy_srt.with_name(f"{legacy_srt.stem}.i18n.json")
    i18n = read_json(legacy_i18n) or {}
    tracks = i18n.get("tracks") if isinstance(i18n.get("tracks"), dict) else {}
    saved_cues = [{"start": c.start, "end": c.end, "text": c.text} for c in legacy_cues]
    applied = _apply_payload(
        session,
        {
            "cues": [
                {"id": c.id, "start": c.start, "end": c.end, "text": c.text} for c in legacy_cues
            ],
            "translations": tracks if isinstance(tracks, dict) else {},
            "review_source": {
                "kind": "draft",
                "name": legacy_srt.name,
                "path": str(legacy_srt),
            },
        },
        saved_cues=saved_cues,
    )
    report.update(applied)
    report["source"] = "legacy"
    return report


def _apply_payload(
    session: "Session",
    payload: dict,
    *,
    saved_cues: list[dict] | None = None,
) -> dict:
    """把一份快照写进会话（**不记历史**：恢复不是一次编辑）。"""
    from .sessions import SubtitleCue, TranslationTrack

    raw_cues = [c for c in (payload.get("cues") or []) if isinstance(c, dict)]
    cues = [
        SubtitleCue(
            start=float(item.get("start", 0.0) or 0.0),
            end=float(item.get("end", 0.0) or 0.0),
            text=str(item.get("text", "") or ""),
            confidence=item.get("confidence") if isinstance(item.get("confidence"), dict) else None,
            id=str(item.get("id", "") or ""),
        )
        for item in raw_cues
    ]
    mode_val = payload.get("mode")
    if isinstance(mode_val, str) and mode_val in ("standard", "sensitive"):
        session.mode = mode_val
    export_ui = payload.get("export_ui")
    if isinstance(export_ui, dict) and export_ui:
        session.export_ui = copy.deepcopy(export_ui)
    ai_draft = payload.get("ai_draft")
    if isinstance(ai_draft, dict) and ai_draft:
        session.ai_draft = copy.deepcopy(ai_draft)
    try:
        session.playhead = float(payload.get("playhead") or 0.0)
    except (TypeError, ValueError):
        session.playhead = 0.0

    if not cues:
        return {
            "restored": False,
            "cues": 0,
            "translations": {},
            "aligned": {},
            "dropped": [],
            "playhead": session.playhead,
            "mode": session.mode,
            "export_ui": copy.deepcopy(session.export_ui) if session.export_ui else {},
            "ai_draft": copy.deepcopy(session.ai_draft) if session.ai_draft else {},
        }

    reference = saved_cues or raw_cues
    session.review_cues = cues
    source = payload.get("review_source")
    if isinstance(source, dict) and source:
        session.review_source = dict(source)
    session.track_pref = dict(payload.get("track_pref") or {})

    restored: dict[str, int] = {}
    aligned: dict[str, dict] = {}
    dropped: list[str] = []
    tracks = payload.get("translations") or {}
    if isinstance(tracks, dict):
        for lang, raw in tracks.items():
            if not isinstance(raw, dict):
                continue
            result = align_track_payload(cues, raw, reference)
            if not result.accepted:
                dropped.append(str(lang))
                log.warning(
                    "快照里的译文轨无法对齐，已跳过 | lang=%s | %d 条",
                    lang,
                    len(raw.get("texts") or ()),
                )
                continue
            entry = str(raw.get("entry") or "in-app")
            session.translations[str(lang)] = TranslationTrack(
                lang=str(lang),
                texts=list(result.texts),
                base=list(result.base),
                created_at=float(raw.get("created_at") or time.time()),
                entry=entry,
                ai_initial=list(result.ai_initial),
            )
            restored[str(lang)] = sum(1 for t in result.texts if t.strip())
            if result.missing:
                aligned[str(lang)] = {"matched": result.matched, "total": result.total}

    # 章节 / 断点 / 疑难标记只有在新快照里有；旧格式没有这几项，保持边车恢复的结果。
    chapters = payload.get("chapters")
    if isinstance(chapters, list) and chapters:
        from core.chapters import ChapterMark

        session.chapters = [
            ChapterMark(
                id=str(m.get("id") or ""),
                start=float(m.get("start", 0.0) or 0.0),
                end=(float(m["end"]) if m.get("end") is not None else None),
                title=str(m.get("title") or ""),
            )
            for m in chapters
            if isinstance(m, dict)
        ]
    if isinstance(payload.get("bookmark"), dict) and payload["bookmark"]:
        session.bookmark = dict(payload["bookmark"])
    if isinstance(payload.get("uncertain"), list) and payload["uncertain"]:
        from core.review_flags import normalize_flags

        session.uncertain = normalize_flags(payload["uncertain"])
    session.bump("cues", "translations")
    return {
        "restored": True,
        "cues": len(cues),
        "translations": restored,
        "aligned": aligned,
        "dropped": dropped,
        "playhead": session.playhead,
        "mode": session.mode,
        "export_ui": copy.deepcopy(session.export_ui) if session.export_ui else {},
        "ai_draft": copy.deepcopy(session.ai_draft) if session.ai_draft else {},
    }


def save_now(session: "Session", output_dir: str | Path) -> dict:
    """同步保存一次（`POST /api/session/flush` 与退出清理共用）。"""
    persister = getattr(session, "persister", None)
    if persister is None:
        persister = WorkspacePersister(session, output_dir)
        session.persister = persister
    target = persister.path()
    ok = persister.flush()
    return {
        "ok": bool(ok),
        "path": str(target) if target else "",
        "cues": len(session.review_cues),
        "translations": sorted(session.translations),
        "error": persister.last_error,
    }


def write_compat_srt(session: "Session", output_dir: str | Path) -> str:
    """额外导出一份人类可读的 SRT 草稿（按需 / 兼容旧界面 / 未绑定媒体时的兜底）。

    它只是**副产物**，读回来永远走新快照：空行被过滤的问题因此不再影响恢复。
    """
    media_path = str(session.media_path or "")
    if not str(output_dir or ""):
        return ""
    stem = Path(media_path).stem if media_path else "subtitles"
    stem = stem or "subtitles"
    target = Path(str(output_dir)) / f"{stem}{LEGACY_SRT_SUFFIX}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(target, cues_to_srt(session.review_cues))
        return str(target)
    except OSError:
        return ""


def discard(session: "Session", output_dir: str | Path) -> bool:
    """丢弃该媒体的工作区快照（用户明确不要了）。"""
    media_path = str(session.media_path or "")
    key = str(session.media_key or "")
    if not media_path or not key:
        return False
    remove_snapshot(workspace_path(output_dir, media_path, key))
    return True
