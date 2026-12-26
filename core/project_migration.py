"""旧 `media_identity` 散落边车向 `projects/<project_id>/` 的按需懒迁移（D2）。

两阶段安全归档策略：
1. 阶段 A：将旧散落 JSON 文件 `shutil.copy2` 到临时文件后 `os.replace` 写入目标路径；
2. 阶段 B：对写入的 JSON 文件做读回校验（存在、非空、`json.loads` 成功）；
3. 阶段 C：仅当校验通过且源文件路径带有当前媒体的 `media_identity` 独占标识
   （或 `{stem}.qa.json` 通过内部 `media_identity` 归属校验）时，才将其 `shutil.move`
   到 `{output_dir}/_legacy_migrated_backup/<project_id>/<rel_path>`；
   校验失败或异常时原文件原地不动，绝不删除。

日落门禁（2026-12-26 议题五拍板）：至少保留至工程中心化（`projects/<id>/`）
稳定运行 **2 个正式发版周期**后，再根据旧文件迁移日志决定是否下线。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from core import proxy as proxy_mod
from core import sidecar
from core.project_registry import ProjectRegistry

log = logging.getLogger(__name__)


def _read_project_json(project_dir: Path) -> dict[str, Any]:
    meta_path = project_dir / "project.json"
    if not meta_path.is_file():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _copy_and_verify_json(src: Path, dst: Path) -> bool:
    """阶段 A + B：复制到临时文件并原子替换，再读回校验 JSON 完整性。"""
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(dst.parent), prefix=f".{dst.name}.", suffix=".tmp"
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(src, tmp_path)
        os.replace(tmp_path, dst)
        if not dst.is_file() or dst.stat().st_size <= 0:
            return False
        json.loads(dst.read_text(encoding="utf-8-sig"))
        return True
    except (OSError, ValueError) as exc:
        log.warning("迁移复制或读回校验失败，保留原文件 | %s -> %s | %s", src, dst, exc)
        return False
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _archive_legacy_file(src: Path, out_root: Path, backup_root: Path) -> bool:
    """阶段 C：将已校验通过的独占旧文件移入 `_legacy_migrated_backup/<project_id>/`。"""
    try:
        rel = src.relative_to(out_root)
    except ValueError:
        rel = Path(src.name)
    dest = backup_root / rel
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        return True
    except OSError as exc:
        log.warning("归档旧文件失败，保留原文件 | %s -> %s | %s", src, dest, exc)
        return False


def _qa_belongs_to_media(qa_path: Path, media_path: str | Path, expected_id: str) -> bool:
    try:
        data = json.loads(qa_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return False
    stored_id = str(data.get("media_identity") or "").strip()
    if stored_id and expected_id:
        return stored_id == expected_id
    stored_media = str(data.get("media") or "").strip()
    expected_name = Path(str(media_path)).name
    return bool(stored_media and expected_name and stored_media == expected_name)


def migrate_legacy_project_if_needed(
    output_dir: str | Path,
    media_path: str | Path,
    project_id: str,
    registry: ProjectRegistry | None = None,
) -> dict[str, Any]:
    """按需将旧 `media_identity` 散落边车迁移到 `projects/<project_id>/`。"""
    out_root = Path(output_dir)
    project_dir = out_root / "projects" / project_id
    meta = _read_project_json(project_dir)
    if meta.get("migrated_from_legacy") is True or (project_dir / "workspace.json").is_file():
        return {"migrated": False, "migrated_files": [], "archived_files": []}

    raw_media = str(media_path or "").strip()
    if not raw_media:
        return {"migrated": False, "migrated_files": [], "archived_files": []}

    stem = Path(raw_media).stem or "subtitles"
    key = sidecar.media_identity(raw_media)
    backup_root = out_root / "_legacy_migrated_backup" / project_id

    # 1. 带 media_identity 独占指纹的旧边车：迁移并校验通过后归档
    exclusive_pairs: list[tuple[Path, Path]] = [
        (out_root / f"{stem}.{key}.workspace.json", project_dir / "workspace.json"),
        (out_root / f"{stem}.{key}.history.json", project_dir / "history.json"),
        (out_root / f"{stem}.{key}.milestones.json", project_dir / "milestones.json"),
        (
            sidecar.sidecar_path(
                out_root, raw_media, subdir="", suffix="autosave_draft.alt.json", stem_fallback="subtitles"
            ),
            project_dir / "alt.json",
        ),
        (
            sidecar.sidecar_path(out_root, raw_media, subdir="chapters", suffix="chapters.json"),
            project_dir / "chapters.json",
        ),
        (
            sidecar.sidecar_path(out_root, raw_media, subdir="bookmarks", suffix="bookmark.json"),
            project_dir / "bookmark.json",
        ),
        (
            sidecar.sidecar_path(out_root, raw_media, subdir="bookmarks", suffix="uncertain.json"),
            project_dir / "uncertain.json",
        ),
        (
            sidecar.sidecar_path(
                out_root, raw_media, subdir="handoff", suffix="handoff.json", empty_key="default", strip_whitespace=True
            ),
            project_dir / "handoff.json",
        ),
        (
            sidecar.sidecar_path(out_root, raw_media, subdir="modes", suffix="mode.json"),
            project_dir / "mode.json",
        ),
        (
            sidecar.sidecar_path(out_root, raw_media, subdir="reports", suffix="report.json", strip_whitespace=True),
            project_dir / "report.json",
        ),
        (
            sidecar.sidecar_path(
                out_root, raw_media, subdir="glossary", suffix="glossary.json", empty_name="default.glossary.json", strip_whitespace=True
            ),
            project_dir / "glossary.json",
        ),
    ]

    # monitor.json 使用 sha1(NFC/NFD 路径)[:10]
    for norm_form in ("NFC", "NFD"):
        mon = proxy_mod.monitor_path(Path(raw_media), out_root, _norm=norm_form)
        if mon.is_file():
            exclusive_pairs.append((mon, project_dir / "monitor.json"))
            break

    # {stem}.qa.json（无 {key}，必须校验内部 media_identity 归属）
    qa_src = out_root / f"{stem}.qa.json"
    if qa_src.is_file() and _qa_belongs_to_media(qa_src, raw_media, key):
        exclusive_pairs.append((qa_src, project_dir / "qa.json"))

    migrated_files: list[str] = []
    archived_files: list[str] = []

    for src, dst in exclusive_pairs:
        if not src.is_file() or dst.is_file():
            continue
        if _copy_and_verify_json(src, dst):
            migrated_files.append(dst.name)
            if _archive_legacy_file(src, out_root, backup_root):
                archived_files.append(src.name)

    # 2. 无 {key} 的共享 stem 文件：仅复制、不移走原文件（防误伤同名片）
    copy_only_pairs: list[tuple[Path, Path]] = []
    missed_exact = out_root / f"{stem}.missed.json"
    if missed_exact.is_file():
        copy_only_pairs.append((missed_exact, project_dir / "missed.json"))
    else:
        sliced = sorted(out_root.glob(f"{stem}_*.missed.json"))
        if sliced:
            copy_only_pairs.append((sliced[-1], project_dir / "missed.json"))

    proposals_out = project_dir / "proposals"
    polish_src = out_root / f"{stem}.ai-polish.json"
    if polish_src.is_file():
        copy_only_pairs.append((polish_src, proposals_out / "polish.json"))

    struct_src = out_root / f"{stem}.ai-structure.json"
    if struct_src.is_file():
        copy_only_pairs.append((struct_src, proposals_out / "structure.json"))

    reshape_src = out_root / f"{stem}.ai-reshape.json"
    if reshape_src.is_file():
        copy_only_pairs.append((reshape_src, proposals_out / "reshape.json"))

    for tr_src in out_root.glob(f"{stem}.*.ai-translate.json"):
        prefix = f"{stem}."
        suffix = ".ai-translate.json"
        if tr_src.name.startswith(prefix) and tr_src.name.endswith(suffix):
            lang = tr_src.name[len(prefix) : -len(suffix)]
            if lang:
                copy_only_pairs.append((tr_src, proposals_out / f"{lang}.translate.json"))

    for src, dst in copy_only_pairs:
        if not src.is_file() or dst.is_file():
            continue
        if _copy_and_verify_json(src, dst):
            rel_name = str(dst.relative_to(project_dir))
            migrated_files.append(rel_name)

    if registry is not None:
        registry.mark_migrated(project_id, migrated_files=migrated_files)
    else:
        project_dir.mkdir(parents=True, exist_ok=True)
        meta["migrated_from_legacy"] = True
        meta["migrated_files"] = migrated_files
        meta_path = project_dir / "project.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "migrated": True,
        "migrated_files": migrated_files,
        "archived_files": archived_files,
    }
