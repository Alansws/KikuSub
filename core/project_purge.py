"""单工程进度重置与彻底删除（2026-12-19）。

提供两种语义清晰、绝不碰用户原媒体文件的工程清理：

- ``mode="reset"``（重置工程进度）：清空当前工程的字幕快照、第二版参考稿、
  6 类工作边车（章节 / 断点 / 疑难标记 / 人耳交接 / 安全模式 / 单片词表）与旧版草稿，
  保留原媒体引用、音频封面（``monitor``）与已导出的 ``.srt/.vtt``，让工程从零开始重跑；
- ``mode="delete"``（删除工程）：在 ``reset`` 基础上，额外清掉该工程的音频封面指针、
  视频代理（``web_proxies``）、区间碎片字幕与工程级缓存；若 ``delete_exports=True``
  （默认 ``False``），还会一并删除 ``output_dir`` 中该工程已导出的 ``.srt/.vtt`` 字幕。

**硬性安全底线**：

1. **零 FastAPI 依赖**：纯核心模块，可被 HTTP 路由、CLI 与单测直接调用；
2. **只删 ``output_dir`` 内部文件**：任何待删路径必须通过 ``is_relative_to(output_dir)`` 校验，
   绝不删除用户原媒体文件，也不碰系列共享词表或其他工程的文件。
"""

from __future__ import annotations

import glob
import json
import re
import shutil
from pathlib import Path
from typing import Literal

from core import proxy, report_v2, sidecar, storage
from core.chapters import store_path as chapters_store_path
from core.handoff import store_path as handoff_store_path
from core.review_bookmark import store_path as bookmark_store_path
from core.review_flags import store_path as flags_store_path
from core.sensitive import store_path as sensitive_store_path
from core.workspace_history import agent_timeline_path, history_path, milestones_path
from core.workspace_snapshot import workspace_path

PurgeMode = Literal["reset", "delete"]

_DRAFT_SUFFIX_RE = re.compile(
    r"(?:\.(?:autosave_draft|review_draft|reviewed|clean))+$", re.IGNORECASE
)
_EXPORT_EXTS = {".srt", ".vtt"}


def _draft_stem(stem: str) -> str:
    return _DRAFT_SUFFIX_RE.sub("", stem) or "subtitles"


def _read_json_media_path(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("media_path") or "").strip()


def _same_media_path(candidate: str, targets: set[str]) -> bool:
    if not candidate:
        return False
    if candidate in targets:
        return True
    try:
        return str(Path(candidate).expanduser().resolve()) in targets
    except OSError:
        return False


def _is_inside(path: Path, root: Path) -> bool:
    try:
        resolved_path = path.resolve()
        resolved_root = root.resolve()
        return resolved_path != resolved_root and resolved_path.is_relative_to(resolved_root)
    except OSError:
        return False


def _collect_json_matches(
    directory: Path,
    stems: set[str],
    key: str,
    suffix: str,
    match_paths: set[str],
) -> list[Path]:
    """收集目录下属于同一媒体的 keyed JSON 文件（精确 key 或 media_path 匹配）。"""
    found: list[Path] = []
    if not directory.is_dir():
        return found
    for stem in stems:
        exact = directory / f"{stem}.{key}{suffix}"
        if exact.is_file():
            found.append(exact)
        pattern = f"{glob.escape(stem)}.*{suffix}"
        try:
            for item in directory.glob(pattern):
                if not item.is_file() or item == exact:
                    continue
                if _same_media_path(_read_json_media_path(item), match_paths):
                    found.append(item)
        except OSError:
            continue
    return found


def _is_export_subtitle(path: Path, stems: set[str]) -> bool:
    if not path.is_file():
        return False
    if path.suffix.lower() not in _EXPORT_EXTS:
        return False
    name = path.name
    if storage.is_fragment_subtitle(name):
        return False
    for stem in stems:
        if name == f"{stem}{path.suffix}" or name.startswith(f"{stem}."):
            return True
    return False


def plan_project_purge(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    mode: PurgeMode = "reset",
    delete_exports: bool = False,
    project_dir: str | Path | None = None,
) -> dict[str, list[Path]]:
    """只读盘点：列出该工程将被删除的候选文件路径（按分类分组）。"""
    if mode not in ("reset", "delete"):
        raise ValueError(f"不支持的清理模式：{mode}")
    raw = str(media_path or "").strip()
    if not raw:
        raise ValueError("media_path 不能为空")

    out_dir = Path(output_dir)
    media_p = Path(raw).expanduser()
    try:
        resolved_media = str(media_p.resolve())
    except OSError:
        resolved_media = str(media_p)
    match_paths = {raw, str(media_p), resolved_media}

    raw_stem = media_p.stem or "subtitles"
    clean_stem = _draft_stem(raw_stem)
    stems = {s for s in (raw_stem, clean_stem) if s}
    key = sidecar.media_identity(media_p)

    groups: dict[str, list[Path]] = {
        "workspace": [],
        "sidecars": [],
        "legacy": [],
        "caches": [],
        "exports": [],
    }

    if not out_dir.is_dir():
        return groups

    # 1. 工作区快照（.workspace.json / .bak）、里程碑与近期历史（.milestones.json / .history.json / .agent_timeline.json）与第二版参考稿
    for path_fn, suffix in (
        (workspace_path, ".workspace.json"),
        (milestones_path, ".milestones.json"),
        (history_path, ".history.json"),
        (agent_timeline_path, ".agent_timeline.json"),
    ):
        exact = path_fn(out_dir, media_p, key)
        matches = _collect_json_matches(out_dir, stems, key, suffix, match_paths)
        if exact.is_file() and exact not in matches:
            matches.append(exact)
        for item in matches:
            if item not in groups["workspace"]:
                groups["workspace"].append(item)
            bak = item.with_name(f"{item.name}.bak")
            if bak.is_file() and bak not in groups["workspace"]:
                groups["workspace"].append(bak)
        orphan_bak = exact.with_name(f"{exact.name}.bak")
        if orphan_bak.is_file() and orphan_bak not in groups["workspace"]:
            groups["workspace"].append(orphan_bak)

    groups["workspace"].extend(
        _collect_json_matches(out_dir, stems, key, ".autosave_draft.alt.json", match_paths)
    )

    # 2. 6 类工作边车（章节 / 断点 / 疑难标记 / 人耳交接 / 安全模式 / 单片词表）
    chap_exact = chapters_store_path(out_dir, media_p)
    if chap_exact.is_file():
        groups["sidecars"].append(chap_exact)
    for stem in stems:
        for legacy_chap in (
            out_dir / f"{stem}.{key}.chapters.json",
            out_dir / "chapters" / f"{stem}.{key}.chapters.json",
        ):
            if legacy_chap.is_file():
                groups["sidecars"].append(legacy_chap)

    bm_exact = bookmark_store_path(out_dir, media_p)
    groups["sidecars"].extend(
        _collect_json_matches(bm_exact.parent, stems, key, ".bookmark.json", match_paths)
    )
    groups["sidecars"].extend(
        _collect_json_matches(out_dir, stems, key, ".bookmark.json", match_paths)
    )

    flags_exact = flags_store_path(out_dir, media_p)
    groups["sidecars"].extend(
        _collect_json_matches(flags_exact.parent, stems, key, ".uncertain.json", match_paths)
    )

    handoff_exact = handoff_store_path(out_dir, media_p)
    groups["sidecars"].extend(
        _collect_json_matches(handoff_exact.parent, stems, key, ".handoff.json", match_paths)
    )

    mode_exact = sensitive_store_path(out_dir, media_p)
    groups["sidecars"].extend(
        _collect_json_matches(mode_exact.parent, stems, key, ".mode.json", match_paths)
    )

    report_exact = report_v2.receipt_path(out_dir, media_p)
    groups["sidecars"].extend(
        _collect_json_matches(report_exact.parent, stems, key, ".report.json", match_paths)
    )

    # 单片词表（绝不误删系列共享的 series.*.glossary.json）
    for gl_dir in (out_dir / "glossary", out_dir):
        groups["sidecars"].extend(
            _collect_json_matches(gl_dir, stems, key, ".glossary.json", match_paths)
        )

    # 音频急救候选（按媒体指纹隔离）
    rescue_dir = out_dir / "rescue"
    if rescue_dir.is_dir():
        try:
            for item in rescue_dir.glob(f"{glob.escape(key)}*"):
                if item.is_file():
                    groups["sidecars"].append(item)
        except OSError:
            pass

    # 3. 旧版草稿与 QA / 漏句文件
    for stem in stems:
        for suffix in (
            ".autosave_draft.srt",
            ".autosave_draft.i18n.json",
            ".qa.json",
            ".missed.json",
        ):
            p = out_dir / f"{stem}{suffix}"
            if p.is_file():
                groups["legacy"].append(p)
        for pattern in (
            f"{glob.escape(stem)}_*.missed.json",
            f"{glob.escape(stem)}.ai-*.json",
            f"{glob.escape(stem)}.*.ai-*.json",
        ):
            try:
                for p in out_dir.glob(pattern):
                    if p.is_file():
                        groups["legacy"].append(p)
            except OSError:
                continue

    # 4. 仅在 delete 模式下清理：音频封面指针、视频代理、区间碎片字幕、单工程缓存
    if mode == "delete":
        mon_exact = proxy.monitor_path(media_p, out_dir)
        groups["caches"].extend(
            _collect_json_matches(mon_exact.parent, stems, key, ".monitor.json", match_paths)
        )
        if mon_exact.is_file() and mon_exact not in groups["caches"]:
            groups["caches"].append(mon_exact)

        proxy_dir = out_dir / "web_proxies"
        if proxy_dir.is_dir():
            for stem in stems:
                try:
                    for item in proxy_dir.glob(f"{glob.escape(stem)}_*_preview.mp4*"):
                        if item.is_file():
                            groups["caches"].append(item)
                except OSError:
                    continue

        thumb_dir = out_dir / "thumbnails"
        if thumb_dir.is_dir():
            try:
                for item in thumb_dir.glob(f"*{glob.escape(key)}*"):
                    if item.is_file():
                        groups["caches"].append(item)
            except OSError:
                pass

        # 区间碎片字幕（与 storage.is_fragment_subtitle 对齐）
        try:
            for item in out_dir.iterdir():
                if not item.is_file():
                    continue
                if storage.is_fragment_subtitle(item.name) and (
                    storage.media_stem_of(item.name, "fragment") in stems
                ):
                    groups["caches"].append(item)
        except OSError:
            pass

    # 5. 已导出字幕（默认不删，仅当 delete_exports=True 且 mode=="delete" 时纳入）
    if mode == "delete" and delete_exports:
        try:
            for item in out_dir.iterdir():
                if _is_export_subtitle(item, stems):
                    groups["exports"].append(item)
        except OSError:
            pass

    # 6. project_dir 内部文件（当传入 project_dir 时纳入）
    if project_dir:
        pdir = Path(project_dir)
        if pdir.is_dir() and _is_inside(pdir, out_dir):
            if mode == "reset":
                keep_names = {"project.json", "monitor.json", "mode.json"}
                for item in pdir.iterdir():
                    if item.name in keep_names:
                        continue
                    if item.is_file():
                        groups["workspace"].append(item)
                    elif item.is_dir() and item.name == "proposals":
                        for sub in item.rglob("*"):
                            if sub.is_file():
                                groups["workspace"].append(sub)
            elif mode == "delete":
                for item in pdir.rglob("*"):
                    if item.is_file():
                        groups["workspace"].append(item)

    # 去重并做边界保护（绝不允许越出 output_dir）
    seen: set[Path] = set()
    cleaned: dict[str, list[Path]] = {}
    for group_name, paths in groups.items():
        unique_list: list[Path] = []
        for p in paths:
            if not _is_inside(p, out_dir):
                continue
            rp = p.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            unique_list.append(p)
        cleaned[group_name] = unique_list
    return cleaned


def purge_project(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    mode: PurgeMode = "reset",
    delete_exports: bool = False,
    project_dir: str | Path | None = None,
) -> dict:
    """执行工程重置或删除，返回清理明细与释放字节数。"""
    plan = plan_project_purge(
        output_dir,
        media_path,
        mode=mode,
        delete_exports=delete_exports,
        project_dir=project_dir,
    )
    removed_files: list[str] = []
    removed_by_group: dict[str, int] = {}
    freed = 0
    errors: list[str] = []

    for group_name, paths in plan.items():
        count = 0
        for p in paths:
            if project_dir and group_name == "sidecars" and p.parent.name == "rescue":
                continue
            try:
                size = p.stat().st_size if p.is_file() else 0
                p.unlink(missing_ok=True)
                freed += size
                count += 1
                removed_files.append(p.name)
            except OSError as exc:
                errors.append(f"{p.name}: {exc}")
        removed_by_group[group_name] = count

    if project_dir and mode == "delete":
        pdir = Path(project_dir)
        out_dir = Path(output_dir)
        if pdir.is_dir() and _is_inside(pdir, out_dir):
            try:
                shutil.rmtree(pdir)
            except OSError as exc:
                errors.append(f"{pdir.name}: {exc}")

    return {
        "mode": mode,
        "media_path": str(media_path),
        "delete_exports": bool(mode == "delete" and delete_exports),
        "removed": len(removed_files),
        "freed": freed,
        "removed_by_group": removed_by_group,
        "removed_files": removed_files,
        "errors": errors,
    }
