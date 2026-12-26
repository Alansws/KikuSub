"""媒体与波形路由。

`GET /media/{id}` 必须支持 Range——没有它，`<video>` 无法 seek，拖动进度条会整段
重下。Starlette 的 `FileResponse` 原生处理 `Range` / `If-Range`，这里只负责鉴权与
响应头补齐（`Accept-Ranges`、缓存策略）。
"""

from __future__ import annotations

import glob
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import media_library, obs, proxy, report_v2
from core import settings as settings_store
from core.chapters import load_marks, store_path as chapters_store_path
from core.glossary import store_path as glossary_store_path
from core.handoff import store_path as handoff_store_path
from core.review_bookmark import store_path as bookmark_store_path
from core.review_flags import store_path as flags_store_path
from core.sensitive import store_path as sensitive_store_path
from core.subtitles import srt_to_cues
from core.textio import write_text_atomic
from core.workspace_history import history_path, milestones_path
from core.workspace_snapshot import load_workspace, workspace_path
from core.thumbnails import ThumbnailError, image_thumbnail_for, thumbnail_for

from .deps import settings_path
from .errors import ApiError
from .media import MEDIA_SUFFIXES, MediaError
from .media import VIDEO_SUFFIXES as _VIDEO_SUFFIXES
from .payloads import (
    _draft_stem,
    _info_or_400,
    _load_companion_i18n,
    _media_response,
    _store,
)
from .payloads import _output_dir
from .security import require_token, token_ok
from .sessions import media_cache_key

router = APIRouter(tags=["media"])

log = logging.getLogger(__name__)

# 波形档位上限：超过这个数前端也画不出来，纯粹浪费 CPU 与带宽。
MAX_BINS = 400_000

# 纯音频后缀 = 支持导入的媒体里去掉视频容器。导入页据此决定「画波形图标 / 允许设封面」。
AUDIO_SUFFIXES = MEDIA_SUFFIXES - _VIDEO_SUFFIXES
IMAGE_SUFFIXES = proxy.IMAGE_SUFFIXES


class ImportRequest(BaseModel):
    path: str = Field(min_length=1, description="本地绝对路径（桌面端拖入/文件对话框得到）")
    import_mode: Literal["leave", "copy"] | None = Field(
        default=None,
        description="导入策略：leave（保留在原位）/ copy（拷贝到资源库）；不传按 leave",
    )


class ConsolidateRequest(BaseModel):
    path: str = Field(min_length=1, description="要整理入库的外部媒体路径")


class ImportProxyRequest(BaseModel):
    path: str = Field(min_length=1, description="监看画面对应的本地绝对路径（代理 / 原片 / 自选视频 / 封面图）")
    fit: Literal["contain", "cover"] | None = Field(
        default=None,
        description="仅封面图有意义：contain 不裁切（默认）/ cover 铺满",
    )


class RecentStatusRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)


class MediaCoverRequest(BaseModel):
    """给「还没打开的最近项目」直接绑定封面图（批量）。

    旧链路只有 `POST /api/media/{id}/proxy`，必须先打开工程注册 `media_id`；
    导入页面对「最近打开」里的其他音频轨（同专辑 `TRACK2..N`）根本没法设封面，
    于是那些卡片永远是空白波形占位框。
    """

    paths: list[str] = Field(min_length=1, description="要绑定封面的媒体绝对路径列表")
    cover_path: str = Field(min_length=1, description="封面图绝对路径")
    fit: Literal["contain", "cover"] | None = Field(
        default=None, description="cover 铺满（默认）/ contain 不裁切"
    )
    include_siblings: bool = Field(
        default=False,
        description="同时给这些媒体**同目录下的其它音频文件**写同一张封面（同专辑多轨）",
    )


class RelinkRequest(BaseModel):
    old_path: str = Field(min_length=1)
    new_path: str = Field(min_length=1)




def _lib_dir(request: Request) -> Path:
    output_dir = _output_dir(request)
    custom = str(
        settings_store.load_settings(settings_path(request)).get("library_dir") or ""
    ).strip()
    return media_library.library_dir(output_dir, custom)


@router.post("/api/media", dependencies=[Depends(require_token)])
def import_media(payload: ImportRequest, request: Request) -> dict:
    """按路径导入（不是上传）。当 `import_mode == "copy"` 时先拷贝到受管资源库再注册。"""
    source = Path(payload.path).expanduser()
    lib_dir = _lib_dir(request)
    started = time.perf_counter()
    target_path = payload.path
    copied_from = ""
    try:
        if payload.import_mode == "copy":
            copied = media_library.copy_to_library(source, lib_dir)
            target_path = str(copied)
            if copied != source.resolve():
                copied_from = str(source)
        info = _store(request).register(target_path)
        data = _store(request).describe(info.id)
        data["managed"] = media_library.is_managed_media(data.get("path") or target_path, lib_dir)
        if copied_from:
            data["source_path"] = copied_from
    except (MediaError, OSError, FileNotFoundError) as exc:
        obs.emit(
            "media.open",
            ok=False,
            duration_ms=int((time.perf_counter() - started) * 1000),
            error_code="MEDIA_UNREADABLE",
            ext=source.suffix.lower() or "-",
        )
        raise ApiError("MEDIA_UNREADABLE", message=str(exc), status=400) from exc
    obs.emit(
        "media.open",
        ok=True,
        duration_ms=int((time.perf_counter() - started) * 1000),
        ext=source.suffix.lower() or "-",
        size_mb=round(float(data.get("size") or 0) / 1_048_576, 1),
        duration_s=round(float(data.get("duration") or 0), 1),
        has_video=bool(data.get("has_video")),
    )
    return data


@router.get("/api/media", dependencies=[Depends(require_token)])
def list_media(request: Request) -> dict:
    store = _store(request)
    return {"items": [store.describe(info.id) for info in store.list()]}


@router.get("/api/media/thumb", dependencies=[Depends(require_token)])
def get_media_thumb(
    request: Request,
    path: str = Query(min_length=1, description="本地视频绝对路径"),
    width: int = Query(default=480, ge=160, le=960),
) -> FileResponse:
    """最近打开列表的封面。

    优先用**用户给这个工程挂的封面图**（`monitor/{stem}.{digest}.monitor.json` 里
    `visual == "image"` 的指针）——纯音频工程在核对台选了封面图之后，导入页的小框、
    画廊卡片要立刻显示同一张图，而不是因为「没有视频轨」直接 404 退回胶片图标。
    没有绑定封面才退回视频抽帧（含 MP3/M4A 内嵌专辑图）。

    按需生成并缓存到 `{output_dir}/thumbnails/`；失败时返回 404，前端退回占位图标。
    """
    source = Path(path).expanduser()
    if not source.is_absolute():
        raise HTTPException(status_code=422, detail="缩略图路径必须是绝对路径")
    if source.suffix.lower() not in MEDIA_SUFFIXES:
        raise HTTPException(status_code=404, detail="不是支持的媒体文件")
    output_dir = _output_dir(request)
    cache_dir = output_dir / "thumbnails"
    reg = getattr(request.app.state, "project_registry", None)
    entry = reg.find_by_media_path(source) if reg is not None else None
    pdir = reg.project_dir(entry.project_id) if (reg is not None and entry is not None) else None
    meta = proxy.read_monitor_meta(source, output_dir, project_dir=pdir)
    thumb: Path | None = None
    if meta is not None and meta["visual"] == "image":
        try:
            thumb = image_thumbnail_for(meta["source"], cache_dir, width=width)
        except ThumbnailError as exc:
            log.info("封面图缩略图失败，退回视频抽帧 | %s | %s", meta["source"], exc)
    if thumb is None:
        try:
            thumb = thumbnail_for(source, cache_dir, width=width)
        except ThumbnailError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        thumb,
        media_type="image/jpeg",
        # 缩略图 URL 已经带 `v=` 版本参数（有封面时是 `cover_version`，无封面是 `size-none`），
        # 24 小时的强缓存会让「刚清掉封面」的工程继续显示旧图——300s + 必须回源足够。
        headers={"Cache-Control": "private, max-age=300, must-revalidate"},
    )


def _copy_if_missing(src: Path, dst: Path, migrated: list[str]) -> None:
    if src.is_file() and not dst.exists() and src.resolve() != dst.resolve():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        migrated.append(dst.name)


def _copy_json_with_media_path(
    src: Path, dst: Path, new_path: str, migrated: list[str]
) -> None:
    if not src.is_file() or dst.exists() or src.resolve() == dst.resolve():
        return
    try:
        payload = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        _copy_if_missing(src, dst, migrated)
        return
    if isinstance(payload, dict) and "media_path" in payload:
        payload["media_path"] = new_path
        write_text_atomic(
            dst, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )
        migrated.append(dst.name)
    else:
        _copy_if_missing(src, dst, migrated)


def _find_keyed(base: Path, old_stem: str, old_key: str, suffix: str) -> Path | None:
    """按「精确指纹 → 同 stem 任意指纹（取最新）」找一份边车文件。

    旧文件被删掉时 `media_cache_key` 算不出来（stat 失败），所以必须留 stem 兜底。
    """
    exact = base / f"{old_stem}.{old_key}{suffix}"
    if exact.is_file():
        return exact
    candidates: list[tuple[float, Path]] = []
    for p in base.glob(f"{glob.escape(old_stem)}.*{suffix}"):
        try:
            candidates.append((p.stat().st_mtime, p))
        except OSError:
            continue
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1] if candidates else None


@router.post("/api/media/recent-status", dependencies=[Depends(require_token)])
def recent_status(payload: RecentStatusRequest, request: Request) -> dict:
    """批量探测「最近打开」媒体的存在性与草稿/译文/第二版/章节进度。"""
    output_dir = _output_dir(request)
    lib_dir = _lib_dir(request)
    reg = getattr(request.app.state, "project_registry", None)
    items: dict[str, dict] = {}
    for raw in payload.paths[:50]:
        raw_str = str(raw or "").strip()
        if not raw_str:
            continue
        source = Path(raw_str).expanduser()
        exists = source.is_file()
        stem = _draft_stem(source.stem)
        key = media_cache_key(source)
        entry = reg.find_by_media_path(source) if reg is not None else None
        pdir = reg.project_dir(entry.project_id) if (reg is not None and entry is not None) else None
        draft_count = 0
        draft_saved_at = 0.0
        translation_langs: list[str] = []
        draft_source = "none"
        # 新格式优先：工程自包含目录或单文件快照
        snapshot = load_workspace(workspace_path(output_dir, source, key, project_dir=pdir))
        if snapshot is not None:
            draft_source = "workspace"
            draft_count = len(snapshot.get("cues") or [])
            draft_saved_at = float(snapshot.get("saved_at") or 0.0)
            translation_langs = sorted(
                str(k) for k in (snapshot.get("translations") or {}).keys()
            )
        else:
            # 旧格式兜底：还没被这个版本打开过的老工程仍然要能显示进度。
            draft_path = output_dir / f"{stem}.autosave_draft.srt"
            if draft_path.is_file():
                draft_source = "legacy"
                try:
                    draft_saved_at = draft_path.stat().st_mtime
                    draft_cues = srt_to_cues(
                        draft_path.read_text(encoding="utf-8-sig", errors="replace")
                    )
                    draft_count = len(draft_cues)
                except OSError:
                    draft_count = 0
                if draft_count > 0:
                    i18n_path = output_dir / f"{stem}.autosave_draft.i18n.json"
                    tracks = _load_companion_i18n(i18n_path, draft_count)
                    translation_langs = sorted(t.lang for t in tracks)

        alt_exists = (
            (pdir / "alt.json").is_file()
            if pdir is not None
            else (output_dir / f"{stem}.{key}.autosave_draft.alt.json").is_file()
        )
        chapter_count = 0
        try:
            chapter_count = len(load_marks(output_dir, source, project_dir=pdir))
        except Exception:
            chapter_count = 0
        # 纯音频工程的封面图绑定：缩略图 URL 要靠它做版本号，否则换了封面
        # （或首次挂上封面）时 URL 一字不变，浏览器会一直读 404 的旧缓存。
        cover_version = ""
        has_cover = False
        cover_path = ""
        cover_fit = ""
        meta = proxy.read_monitor_meta(source, output_dir, project_dir=pdir) if exists else None
        if meta is not None and meta["visual"] == "image":
            try:
                stat = meta["source"].stat()
                has_cover = True
                cover_path = str(meta["source"])
                cover_version = f"{stat.st_size}-{stat.st_mtime_ns}"
                cover_fit = str(meta.get("fit") or "cover")
            except OSError:
                has_cover = False
                cover_path = ""
                cover_version = ""
                cover_fit = ""

        items[raw_str] = {
            "exists": exists,
            "draft_count": draft_count,
            "draft_saved_at": draft_saved_at,
            "translation_langs": translation_langs,
            "draft_source": draft_source,
            "alt_exists": alt_exists,
            "chapter_count": chapter_count,
            "has_cover": has_cover,
            "cover_version": cover_version,
            # 导入页要按它决定「这一项能不能右键设封面 / 画波形图标」：
            # 纯音频（ASMR / 广播剧 / 有声书）没有视频轨，旧实现硬编码 isAudioOnly=false
            # 把它们全当视频，连右键菜单都不给。
            "is_audio": source.suffix.lower() in AUDIO_SUFFIXES,
            "managed": media_library.is_managed_media(source, lib_dir),
            "cover_path": cover_path,
            "cover_fit": cover_fit,
        }
    return {"items": items}


@router.post("/api/media/cover", dependencies=[Depends(require_token)])
def bind_media_cover(payload: MediaCoverRequest, request: Request) -> dict:
    """给一批媒体直接写封面指针（**不需要先打开工程**）。

    用途是导入页的「最近打开」：同专辑多轨音频（`TRACK1..5.wav`）共用一张封面，
    在核对台给 TRACK1 挂上之后，右键「应用此封面到同目录音频」一次把其余轨的
    `.monitor.json` 都写掉——这样不仅导入页缩略图统一，之后打开 TRACK2 进核对台
    与导出页也直接带上同一张封面。

    只写 JSON 指针，不复制图片、不动媒体文件。非法封面（不是图片 / 不存在）整体
    拒绝，避免只写了一半。
    """
    cover = Path(payload.cover_path).expanduser()
    try:
        cover = cover.resolve(strict=True)
    except OSError as exc:
        raise ApiError("COVER_NOT_FOUND", message=f"封面图不存在：{payload.cover_path}") from exc
    if cover.suffix.lower() not in IMAGE_SUFFIXES:
        raise ApiError("COVER_NOT_IMAGE", message=f"不是支持的图片格式：{cover.name}")
    output_dir = _output_dir(request)
    fit = payload.fit or "cover"
    written: list[str] = []
    skipped: list[str] = []
    siblings_blocked: list[str] = []
    targets: list[Path] = []
    for raw in payload.paths[:200]:
        raw_str = str(raw or "").strip()
        if not raw_str:
            continue
        media = Path(raw_str).expanduser()
        if media.suffix.lower() not in MEDIA_SUFFIXES:
            skipped.append(raw_str)
            continue
        targets.append(media)
        if not payload.include_siblings:
            continue
        if media.suffix.lower() not in AUDIO_SUFFIXES:
            continue
        try:
            resolved_parent = media.resolve().parent
        except OSError:
            resolved_parent = media.parent
        if proxy.is_generic_media_dir(resolved_parent):
            siblings_blocked.append(raw_str)
            continue
        # 同专辑多轨：把同目录里**其它音频**一起写掉（视频不参与——误改视频工程的
        # 封面会让核对台画面变成一张图，用户会以为软件坏了）。
        self_key = proxy.normalized_media_key(media)
        try:
            siblings = sorted(
                item for item in media.parent.iterdir()
                if item.is_file()
                and proxy.normalized_media_key(item) != self_key
                and item.suffix.lower() in AUDIO_SUFFIXES
            )
        except OSError:
            siblings = []
        targets.extend(siblings)
    seen: set[str] = set()
    reg = getattr(request.app.state, "project_registry", None)
    for media in targets:
        dedup_key = proxy.normalized_media_key(media)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        key = str(media)
        try:
            entry = reg.find_by_media_path(media) if reg is not None else None
            pdir = reg.project_dir(entry.project_id) if (reg is not None and entry is not None) else None
            proxy.write_monitor_source(media, cover, output_dir, visual="image", fit=fit, project_dir=pdir)
            written.append(key)
        except (OSError, ValueError) as exc:
            log.info("写封面指针失败 | %s | %s", key, exc)
            skipped.append(key)
    return {
        "ok": True,
        "written": written,
        "skipped": skipped,
        "cover_path": str(cover),
        "siblings_blocked": siblings_blocked,
    }


def _relink_media_files(old_p: Path, new_p: Path, output_dir: Path) -> list[str]:
    """将旧媒体路径的所有草稿、快照与 7 域边车迁移到新媒体路径。"""
    old_stem = _draft_stem(old_p.stem)
    new_stem = _draft_stem(new_p.stem)
    migrated: list[str] = []

    for suffix in (".autosave_draft.srt", ".autosave_draft.i18n.json", ".qa.json", ".missed.json"):
        _copy_if_missing(
            output_dir / f"{old_stem}{suffix}",
            output_dir / f"{new_stem}{suffix}",
            migrated,
        )

    old_key = media_cache_key(old_p)
    new_key = media_cache_key(new_p)
    new_str = str(new_p)

    def _find(suffix: str) -> Path | None:
        return _find_keyed(output_dir, old_stem, old_key, suffix)

    alt_src = _find(".autosave_draft.alt.json")
    if alt_src is not None:
        _copy_json_with_media_path(
            alt_src,
            output_dir / f"{new_stem}.{new_key}.autosave_draft.alt.json",
            new_str,
            migrated,
        )

    chap_dst = chapters_store_path(output_dir, new_p)
    chap_src = _find_keyed(chap_dst.parent, old_stem, old_key, ".chapters.json") or _find(".chapters.json")
    if chap_src is not None:
        _copy_if_missing(chap_src, chap_dst, migrated)

    bm_dst = bookmark_store_path(output_dir, new_p)
    bm_src = _find_keyed(bm_dst.parent, old_stem, old_key, ".bookmark.json") or _find(".bookmark.json")
    if bm_src is not None:
        _copy_json_with_media_path(bm_src, bm_dst, new_str, migrated)

    flags_dst = flags_store_path(output_dir, new_p)
    flags_src = _find_keyed(flags_dst.parent, old_stem, old_key, ".uncertain.json")
    if flags_src is not None:
        _copy_json_with_media_path(flags_src, flags_dst, new_str, migrated)

    handoff_dst = handoff_store_path(output_dir, new_p)
    handoff_src = _find_keyed(handoff_dst.parent, old_stem, old_key, ".handoff.json")
    if handoff_src is not None:
        _copy_json_with_media_path(handoff_src, handoff_dst, new_str, migrated)

    mode_dst = sensitive_store_path(output_dir, new_p)
    mode_src = _find_keyed(mode_dst.parent, old_stem, old_key, ".mode.json")
    if mode_src is not None:
        _copy_json_with_media_path(mode_src, mode_dst, new_str, migrated)

    gl_src = _find(".glossary.json")
    if gl_src is None:
        gl_matches = sorted(
            (output_dir / "glossary").glob(f"{glob.escape(old_stem)}.*.glossary.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        gl_src = gl_matches[0] if gl_matches else None
    if gl_src is not None:
        _copy_json_with_media_path(
            gl_src, glossary_store_path(output_dir, new_p), new_str, migrated
        )

    monitor_src = _find_keyed(output_dir / proxy.MONITOR_DIR, old_stem, old_key, ".monitor.json")
    if monitor_src is not None:
        _copy_json_with_media_path(
            monitor_src, proxy.monitor_path(new_p, output_dir), new_str, migrated
        )

    ws_src = _find_keyed(output_dir, old_stem, old_key, ".workspace.json")
    if ws_src is not None:
        _copy_json_with_media_path(ws_src, workspace_path(output_dir, new_p, new_key), new_str, migrated)

    ms_src = _find_keyed(output_dir, old_stem, old_key, ".milestones.json")
    if ms_src is not None:
        _copy_json_with_media_path(ms_src, milestones_path(output_dir, new_p, new_key), new_str, migrated)

    hist_src = _find_keyed(output_dir, old_stem, old_key, ".history.json")
    if hist_src is not None:
        _copy_json_with_media_path(hist_src, history_path(output_dir, new_p, new_key), new_str, migrated)

    report_dst = report_v2.receipt_path(output_dir, new_p)
    report_src = _find_keyed(report_dst.parent, old_stem, old_key, ".report.json")
    if report_src is not None and not report_dst.exists() and report_src.resolve() != report_dst.resolve():
        try:
            payload = json.loads(report_src.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict):
            payload["media_path"] = new_str
            payload["media_name"] = new_p.name
            payload["media_identity"] = new_key
            report_dst.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(
                report_dst, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            )
            migrated.append(report_dst.name)

    return migrated


def _relink_or_copy(request: Request, old_p: Path, new_p: Path, output_dir: Path) -> list[str]:
    reg = getattr(request.app.state, "project_registry", None)
    entry = reg.find_by_media_path(old_p) if reg is not None else None
    if reg is not None and entry is not None:
        reg.relink(entry.project_id, new_p)
        projects = getattr(request.app.state, "projects", None)
        sess = projects.peek(entry.project_id) if projects is not None else None
        if sess is not None:
            with sess.lock:
                sess.media_path = str(new_p)
                sess.media_key = media_cache_key(new_p)
                try:
                    info = request.app.state.media.register(new_p)
                    sess.media_id = info.id
                except Exception:  # noqa: BLE001
                    pass
        return ["registry:relink"]
    return _relink_media_files(old_p, new_p, output_dir)


@router.post("/api/media/relink", dependencies=[Depends(require_token)])
def relink_media(payload: RelinkRequest, request: Request) -> dict:
    """媒体移动或重命名后，把旧路径的草稿、译文与边车进度安全复制到新路径。"""
    new_p = Path(payload.new_path).expanduser()
    try:
        new_p = new_p.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"新媒体文件不存在：{payload.new_path}",
        ) from exc
    if not new_p.is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"目标不是文件：{new_p}",
        )

    old_p = Path(payload.old_path).expanduser()
    output_dir = _output_dir(request)
    migrated = _relink_or_copy(request, old_p, new_p, output_dir)
    return {"ok": True, "old_path": str(old_p), "new_path": str(new_p), "migrated": migrated}


@router.post("/api/media/consolidate", dependencies=[Depends(require_token)])
def consolidate_media(payload: ConsolidateRequest, request: Request) -> dict:
    """将外部工程媒体拷贝到受管资源库，并无缝迁移工作区快照、草稿与 7 域边车。"""
    old_p = Path(payload.path).expanduser()
    try:
        resolved_old = old_p.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"原媒体文件不存在：{payload.path}",
        ) from exc
    if not resolved_old.is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"目标不是文件：{resolved_old}",
        )

    output_dir = _output_dir(request)
    lib_dir = _lib_dir(request)
    try:
        new_p = media_library.copy_to_library(resolved_old, lib_dir)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"拷贝到资源库失败：{exc}",
        ) from exc

    migrated: list[str] = []
    if new_p != resolved_old:
        migrated = _relink_or_copy(request, resolved_old, new_p, output_dir)
    return {
        "ok": True,
        "old_path": str(resolved_old),
        "new_path": str(new_p),
        "migrated": migrated,
        "managed": True,
    }


@router.get("/api/media/{media_id}", dependencies=[Depends(require_token)])
def get_media(media_id: str, request: Request) -> dict:
    """元数据。`proxy_ready` 是**实时**的——压制任务在另一个线程写盘，
    前端靠它决定要不要把 `<video>` 切到代理。"""
    _info_or_400(request, media_id)
    return _store(request).describe(media_id)


@router.post("/api/media/{media_id}/proxy", dependencies=[Depends(require_token)])
def import_proxy(media_id: str, payload: ImportProxyRequest, request: Request) -> dict:
    """指定核对台的监看画面放哪个文件（代理 / 原片 / 任意本地视频）。

    只记指针，不复制不链接：用户的文件永远留在原地，``?proxy=1`` 直接读它。
    """
    try:
        info = _store(request).attach_proxy(media_id, payload.path, fit=payload.fit)
    except MediaError as exc:
        raise ApiError("MEDIA_UNREADABLE", message=str(exc), status=400) from exc
    return _store(request).describe(info.id)


@router.delete("/api/media/{media_id}/proxy", dependencies=[Depends(require_token)])
def clear_proxy(media_id: str, request: Request) -> dict:
    """丢掉「监看覆盖」，回到缓存代理 / 原片。只删指针，不碰任何视频文件。"""
    try:
        info = _store(request).detach_proxy(media_id)
    except MediaError as exc:
        raise ApiError("MEDIA_NOT_FOUND", message=str(exc)) from exc
    return _store(request).describe(info.id)


@router.delete("/api/media/{media_id}", dependencies=[Depends(require_token)])
def delete_media(media_id: str, request: Request) -> dict:
    _store(request).drop(media_id)
    return {"ok": True}


@router.get("/api/media/{media_id}/peaks", dependencies=[Depends(require_token)])
def get_peaks(
    media_id: str,
    request: Request,
    bins: int = 4000,
    lod: str | None = None,
    start: float | None = Query(default=None, alias="from"),
    end: float | None = Query(default=None, alias="to"),
) -> dict:
    """波形包络。

    `bins` 直接给点数；`lod` 是便捷档位（`overview` / `mid` / `fine`），前端缩放时
    按可视窗口选档，避免每次都传具体数字。

    带 `from` / `to` 时只算这个时间窗口——核对台放大到几秒区间要靠它，
    否则整片包络的横向精度根本不够画。
    """
    if lod:
        bins = _LOD_BINS.get(lod, bins)
    bins = max(64, min(int(bins), MAX_BINS))
    try:
        with obs.stage(
            "media.peaks",
            bins=bins,
            window=bool(start is not None and end is not None and end > start),
        ):
            if start is not None and end is not None and end > start:
                duration, values = _store(request).peaks_window(media_id, start, end, bins)
            else:
                duration, values = _store(request).peaks(media_id, bins)
    except MediaError as exc:
        raise ApiError("MEDIA_UNREADABLE", message=str(exc), status=400) from exc
    return {
        "id": media_id,
        "bins": len(values),
        "duration": duration,
        "start": start,
        "end": end,
        "peaks": values,
    }


@router.get("/api/media/{media_id}/keyframes", dependencies=[Depends(require_token)])
def get_keyframes(media_id: str, request: Request, proxy: int = 0) -> dict:
    """视频关键帧 PTS 列表，供核对台触控板双指横滑 IINA 风格关键帧预览使用。"""
    try:
        duration, values, source = _store(request).keyframes(media_id, use_proxy=bool(proxy))
    except MediaError as exc:
        raise ApiError("MEDIA_UNREADABLE", message=str(exc), status=400) from exc
    return {
        "id": media_id,
        "duration": duration,
        "keyframes": values,
        "source": source,
        "proxy": bool(proxy),
    }


_LOD_BINS = {
    "overview": 4_000,
    "mid": 16_000,
    "fine": 64_000,
    "ultra": 256_000,
}




@router.get("/media/{media_id}")
def stream_media(media_id: str, request: Request, proxy: int = 0):
    """媒体流（支持 Range）。

    浏览器 `<video>` 发不了 `Authorization` 头，所以这里用 `?token=` 鉴权。

    `?proxy=1` 时改发 480p 监看代理：Chromium 解不开 MKV / HEVC，
    前端在压制完成后把 src 换成这个地址即可，不必再拉一次元数据。
    """
    if not token_ok(request):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or missing token")
    try:
        info = _store(request).get(media_id)
    except MediaError as exc:
        raise ApiError("MEDIA_NOT_FOUND", message=str(exc)) from exc

    path: Path = info.path
    if proxy:
        found = _store(request).proxy_path(info)
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="代理尚未生成")
        path = found

    return _media_response(path, request)




