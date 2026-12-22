"""单工程自包含目录（`projects/<project_id>/`）的全 14 域路径解析。

注意：不包含 `rescue_dir`——`core/rescue/store.py` 保持全局 `{output_dir}/rescue/`，
由 `core/storage.py` 统一治理。也不包含 `glossary/series.<dir_hash>.glossary.json`
与 `glossary/global.glossary.json`，这两类跨片共享词表保持 `glossary/` 原位。
"""

from __future__ import annotations

from pathlib import Path


def project_meta_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "project.json"


def workspace_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "workspace.json"


def history_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "history.json"


def milestones_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "milestones.json"


def alt_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "alt.json"


def qa_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "qa.json"


def missed_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "missed.json"


def chapters_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "chapters.json"


def bookmark_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "bookmark.json"


def uncertain_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "uncertain.json"


def handoff_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "handoff.json"


def mode_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "mode.json"


def report_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "report.json"


def glossary_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "glossary.json"


def monitor_json(project_dir: str | Path) -> Path:
    return Path(project_dir) / "monitor.json"


def proposals_dir(project_dir: str | Path) -> Path:
    return Path(project_dir) / "proposals"
