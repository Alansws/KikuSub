"""输出目录的存储盘点与分类清理（2026-12-12 · 问题四 C5）。

**为什么需要它**：退出面板原先只盯「碎片字幕」与「web_proxies 代理」两类，
而本机实测真正的大头是 `outputs/.cache/audio`（3.4 GB）——面板一个字都没提。
用户要的不是「逐文件勾选」，而是「哪一类占了多少、删了会怎样、能不能重建」。

设计约束：

- **零 FastAPI 依赖**：这里是纯核心（可被 CLI / 测试直接调用），HTTP 包装在
  `server/routes_storage.py`；
- **白名单**：只认下面 7 类。`outputs/eval`（开发数据）、`outputs/monitor/`、
  `outputs/chapters/`、`outputs/covers/` **永远不进清单**——它们是用户资产或
  不可重建的记录，不是缓存；
- **绝不裸调 `audio_cache.prune(0)`**：它硬编码模块全局 `CACHE_DIR`（指向开发者
  本机真实目录），必须显式传 `cache_dir` 与 `grace_s=0`；
- **不 import 其它路由的私有函数**（`routes_export._prune_preview_cache` 会被
  L0 的 `test_import_graph.py` 拦，而且它硬编码保留 24 份，点「清理」删不掉东西）。
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from core import audio_cache, diag_bundle, logging_setup

#: 可清理的分类（顺序即设置页的展示顺序）。
CATEGORY_KEYS = (
    "audio_cache",
    "proxies",
    "preview_cache",
    "thumbnails",
    "tts_cache",
    "diagnostics",
    "logs",
)


@dataclass(slots=True)
class Category:
    key: str
    label: str
    path: Path
    bytes: int
    files: int
    #: 能不能重建（重建要多久由文案层决定，这里只给布尔）。
    regenerable: bool
    #: 一句话解释「这是什么 / 删了会怎样」。
    note: str

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "path": str(self.path),
            "bytes": self.bytes,
            "files": self.files,
            "regenerable": self.regenerable,
            "note": self.note,
        }


def _dir_usage(path: Path, *, patterns: tuple[str, ...], skip: tuple[str, ...] = ()) -> tuple[int, int]:
    """统计目录下匹配 `patterns` 的文件数与字节数；`skip` 里的子串命中就跳过。"""
    total = 0
    count = 0
    try:
        if not path.is_dir():
            return (0, 0)
        candidates = [p for pattern in patterns for p in path.glob(pattern)]
    except OSError:
        return (0, 0)
    seen: set[Path] = set()
    for item in candidates:
        if item in seen:
            continue
        seen.add(item)
        if any(token in item.name for token in skip):
            continue
        try:
            if not item.is_file():
                continue
            total += item.stat().st_size
        except OSError:
            continue
        count += 1
    return (total, count)


def _categories(output_dir: Path) -> list[Category]:
    root = Path(output_dir)
    audio_dir = root / ".cache" / "audio"
    proxies_dir = root / "web_proxies"
    preview_dir = root / "preview_cache"
    thumbs_dir = root / "thumbnails"
    tts_dir = root / "tts_cache"
    diag_dir = root / "diagnostics"
    logs_dir = root / "logs"

    audio_bytes, audio_files = _dir_usage(audio_dir, patterns=("*.wav*",), skip=(".part",))
    proxy_bytes, proxy_files = _dir_usage(proxies_dir, patterns=("*.mp4",), skip=(".part.",))
    preview_bytes, preview_files = _dir_usage(preview_dir, patterns=("*.png",))
    thumb_bytes, thumb_files = _dir_usage(thumbs_dir, patterns=("*",))
    tts_bytes, tts_files = _dir_usage(tts_dir, patterns=("*",))
    diag_bytes, diag_files = _dir_usage(diag_dir, patterns=("*.zip",))
    log_bytes, log_files = _dir_usage(logs_dir, patterns=("*.log", "*.log.*"))

    return [
        Category(
            key="audio_cache",
            label="音频缓存",
            path=audio_dir,
            bytes=audio_bytes,
            files=audio_files,
            regenerable=True,
            note="转写 / 复核用的 16k wav 中间件；删了下次转写会重新解码（大文件要等一会儿）。",
        ),
        Category(
            key="proxies",
            label="视频代理",
            path=proxies_dir,
            bytes=proxy_bytes,
            files=proxy_files,
            regenerable=True,
            note="480p 监看代理；删了可以重压（几分钟 CPU）。",
        ),
        Category(
            key="preview_cache",
            label="导出预览",
            path=preview_dir,
            bytes=preview_bytes,
            files=preview_files,
            regenerable=True,
            note="导出页抽帧预览图；随时可重新生成。",
        ),
        Category(
            key="thumbnails",
            label="缩略图",
            path=thumbs_dir,
            bytes=thumb_bytes,
            files=thumb_files,
            regenerable=True,
            note="导入页 / 最近文件的封面缩略图；重新打开文件时自动重建。",
        ),
        Category(
            key="tts_cache",
            label="配音缓存",
            path=tts_dir,
            bytes=tts_bytes,
            files=tts_files,
            regenerable=True,
            note="本机 TTS 生成的音频片段；重配音会重新合成。",
        ),
        Category(
            key="diagnostics",
            label="诊断包",
            path=diag_dir,
            bytes=diag_bytes,
            files=diag_files,
            regenerable=False,
            note="导出过的诊断压缩包；删掉就不能再发给支持者，建议先确认。",
        ),
        Category(
            key="logs",
            label="日志",
            path=logs_dir,
            bytes=log_bytes,
            files=log_files,
            regenerable=False,
            note="只删轮转备份（*.log.N）；正在写的 kikusub.log / main.log 永不删除。",
        ),
    ]


def storage_usage(output_dir: Path | str) -> dict:
    """盘点 7 类可清理目录。返回 `{total, categories: [...]}`。"""
    cats = _categories(Path(output_dir))
    return {
        "total": sum(cat.bytes for cat in cats),
        "categories": [cat.to_dict() for cat in cats],
    }


def _prune_plain(path: Path, *, patterns: tuple[str, ...], skip: tuple[str, ...] = ()) -> tuple[int, int]:
    """删掉目录下匹配 `patterns` 的文件（`skip` 命中的保留），返回 `(个数, 字节)`。"""
    removed = 0
    freed = 0
    try:
        if not path.is_dir():
            return (0, 0)
        items = [p for pattern in patterns for p in path.glob(pattern)]
    except OSError:
        return (0, 0)
    for item in dict.fromkeys(items):
        if any(token in item.name for token in skip):
            continue
        try:
            if not item.is_file():
                continue
            size = item.stat().st_size
            item.unlink()
        except OSError:
            continue
        removed += 1
        freed += size
    return (removed, freed)


def prune_category(output_dir: Path | str, key: str) -> dict:
    """清空某一类（白名单外的 key 直接拒绝）。返回 `{key, removed, freed}`。

    **不做任何策略判断**：调用方（路由）负责「任务运行中返回 409」这类前置条件。
    """
    if key not in CATEGORY_KEYS:
        raise ValueError(f"未知的清理分类：{key}")
    root = Path(output_dir)

    if key == "audio_cache":
        # 显式传目录与 grace_s=0：绝不让它回落到模块全局 CACHE_DIR。
        removed, freed = audio_cache.prune(
            0, cache_dir=root / ".cache" / "audio", grace_s=0.0
        )
        return {"key": key, "removed": removed, "freed": freed}
    if key == "proxies":
        removed, freed = _prune_plain(root / "web_proxies", patterns=("*.mp4",), skip=(".part.",))
        return {"key": key, "removed": removed, "freed": freed}
    if key == "preview_cache":
        removed, freed = _prune_plain(root / "preview_cache", patterns=("*.png",))
        return {"key": key, "removed": removed, "freed": freed}
    if key == "thumbnails":
        removed, freed = _prune_plain(root / "thumbnails", patterns=("*",))
        return {"key": key, "removed": removed, "freed": freed}
    if key == "tts_cache":
        removed, freed = _prune_plain(root / "tts_cache", patterns=("*",))
        return {"key": key, "removed": removed, "freed": freed}
    if key == "diagnostics":
        before, _ = _dir_usage(root / "diagnostics", patterns=("*.zip",))
        removed = diag_bundle.prune_bundles(root / "diagnostics", keep=0)
        after, _ = _dir_usage(root / "diagnostics", patterns=("*.zip",))
        return {"key": key, "removed": removed, "freed": max(0, before - after)}
    # logs：只删轮转备份，活动文件由 logging_setup 自己保护。
    result = logging_setup.prune_logs(root / "logs", max_age_days=0, max_total_bytes=0)
    return {
        "key": key,
        "removed": int(result.get("removed", 0)),
        "freed": int(result.get("freed", 0)),
    }


def prune_regenerable(output_dir: Path | str) -> dict:
    """「全部可重建项清理」：跳过诊断包与日志（不可重建）。"""
    removed = 0
    freed = 0
    keys: list[str] = []
    for cat in _categories(Path(output_dir)):
        if not cat.regenerable:
            continue
        result = prune_category(output_dir, cat.key)
        if result["removed"] or result["freed"]:
            keys.append(cat.key)
        removed += int(result["removed"])
        freed += int(result["freed"])
    return {"keys": keys, "removed": removed, "freed": freed}


def directory_size(path: Path | str) -> int:
    """整目录字节数（仅用于「打开输出目录」旁的只读展示）。"""
    total = 0
    try:
        for item in Path(path).rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                continue
    except OSError:
        return 0
    return total


def disk_free(path: Path | str) -> int:
    """所在卷的剩余空间（设置页显示「还剩多少」）。"""
    try:
        return shutil.disk_usage(str(path)).free
    except OSError:
        return 0
