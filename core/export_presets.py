"""自定义导出预设的持久化（`export_presets.json`）。

对标 HandBrake 顶部那条「预设：2026.2.2【CQ参数为65效果更好…】」：把摸索好的
一整套导出配置命名保存，下次一步切换。

三条设计约束：

1. **与转写 `presets.json` 彻底隔离**：那份文件按引擎前缀收敛参数（`qwen.*`），
   把导出配置塞进去会被 `core.params.normalize()` 当成脏键丢掉；反过来也一样。
   所以这里用独立文件，schema 也独立。
2. **出厂预设不可删**：`builtin:` 前缀的条目只能「复制另存」，避免用户手滑删掉
   唯一的参照系；`delete()` 对它们直接报错。
3. **落盘前用 `ExportOptions` 校验一次**：合法范围只有一个来源
   （`core/video_export.py::ExportOptions.validate`），这里不重写一份枚举表。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from . import export_still, video_export
from .paths import OUTPUT_DIR

EXPORT_PRESETS_PATH = Path(
    os.environ.get("KIKUSUB_EXPORT_PRESETS_PATH") or (OUTPUT_DIR.parent / "export_presets.json")
)

SCHEMA_VERSION = 1
MAX_NAME_LENGTH = 60
MAX_NOTE_LENGTH = 160
INVALID_NAME_CHARS = re.compile(r"[\x00-\x1f\x7f/\\]")
BUILTIN_PREFIX = "builtin:"

# 一条预设能记住的字段（其余字段永远走当前默认值，避免「预设把新功能钉死在旧行为」）。
CONFIG_KEYS = (
    "mode",
    "track",
    "lang",
    "resolution",
    # 感知画质档位（compact / standard / high / near_lossless / archive）
    "preset",
    "aspect",
    "fit_mode",
    "codec",
    "encoder_engine",
    "rate_control",
    "quality",
    "bitrate_kbps",
    "color_space",
    "performance",
    "export_srt",
    "write_chapters",
    "include_chapter_points",
    "split_by_chapter",
    "container",
    "audio_track",
    "audio_codec",
    "fps_mode",
    "cfr",
    "name_template",
)

BUILTIN_PRESETS: tuple[dict, ...] = (
    {
        "id": "builtin:daily",
        "name": "日常分享 · 1080p H.265 硬字幕",
        "note": "字幕画进画面，任何播放器都能看；体积与画质最平衡。",
        "builtin": True,
        "config": {
            "mode": "burn",
            "track": "both",
            "resolution": "1080p",
            "codec": "hevc",
            "rate_control": "quality",
            "quality": 38,
            "performance": "balanced",
            "export_srt": True,
            "write_chapters": True,
        },
    },
    {
        "id": "builtin:archive",
        "name": "本地收藏 · 原画 H.265 软字幕",
        "note": "不烧字幕，保留原分辨率；字幕可开关、可改样式。",
        "builtin": True,
        "config": {
            "mode": "soft",
            "track": "both",
            "resolution": "source",
            "codec": "hevc",
            "rate_control": "quality",
            "quality": 58,
            "performance": "balanced",
            "export_srt": True,
            "write_chapters": True,
        },
    },
    {
        "id": "builtin:remux",
        "name": "极速无损 · 仅封装",
        "note": "视频音频原样复制，几秒出片；只换容器 / 加字幕轨。",
        "builtin": True,
        "config": {
            "mode": "copy",
            "track": "both",
            "resolution": "source",
            "export_srt": True,
            "write_chapters": True,
        },
    },
)


class ExportPresetError(ValueError):
    """预设名不合法 / 找不到 / 不可删。"""


def clean_name(raw: str | None) -> str:
    name = (raw or "").strip()
    if not name:
        raise ExportPresetError("请填写预设名称。")
    if len(name) > MAX_NAME_LENGTH:
        raise ExportPresetError(f"预设名称最多 {MAX_NAME_LENGTH} 个字符。")
    if INVALID_NAME_CHARS.search(name):
        raise ExportPresetError("预设名称不能包含换行、制表符或斜杠。")
    return name


def clean_note(raw: str | None) -> str:
    return (raw or "").strip()[:MAX_NOTE_LENGTH]


def _migrate_config_keys(raw: dict) -> dict:
    """将旧预设里的 `filename_template` 平滑迁移为 `name_template`。"""
    out = dict(raw or {})
    if "filename_template" in out:
        legacy = out.pop("filename_template")
        if not out.get("name_template"):
            out["name_template"] = legacy
    return out


def normalize_config(raw: dict | None) -> dict:
    """收敛成可落盘的配置快照，并用 `ExportOptions.validate()` 校验一次。"""
    source = _migrate_config_keys(dict(raw or {}))
    config: dict = {}
    for key in CONFIG_KEYS:
        if key not in source:
            continue
        value = source[key]
        if value is None or value == "":
            continue
        config[key] = value
    # 校验：只构造导出层认识的字段（container / audio_* / fps_* 由后续阶段接入）。
    known = {
        key: value
        for key, value in config.items()
        if key in video_export.ExportOptions.__dataclass_fields__
    }
    if "style" in source and isinstance(source["style"], dict):
        known["style"] = video_export.SubtitleStyle.from_mapping(source["style"])
    try:
        # 预设不绑定具体源片：码率允许区间取静止封面下限与动态视频上限的并集（80–100,000 kbps）。
        video_export.ExportOptions(**known).validate(
            bitrate_range=(
                export_still.STILL_BITRATE_RANGE_KBPS[0],
                video_export.BITRATE_RANGE_KBPS[1],
            )
        )
    except video_export.ExportError as exc:
        raise ExportPresetError(str(exc)) from exc
    return config


class ExportPresetStore:
    """导出预设的读写。文件损坏时不炸服务，只记 `load_error`。"""

    def __init__(self, path: Path | str = EXPORT_PRESETS_PATH) -> None:
        self.path = Path(path)
        self._user: list[dict] = []
        self.load_error = ""
        self.reload()

    # -- 读 ---------------------------------------------------------------

    def reload(self) -> None:
        self._user = []
        self.load_error = ""
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.load_error = f"导出预设读取失败：{exc}"
            return
        items = payload.get("presets") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            self.load_error = "导出预设文件格式不正确（缺少 presets 列表）"
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not pid or not name:
                continue
            self._user.append(
                {
                    "id": pid,
                    "name": name,
                    "note": str(item.get("note") or ""),
                    "builtin": False,
                    "config": _migrate_config_keys(dict(item.get("config") or {})),
                }
            )

    def list(self) -> list[dict]:
        """出厂预设在前，用户预设按保存顺序。"""
        return [dict(item) for item in (*BUILTIN_PRESETS, *self._user)]

    def get(self, preset_id: str) -> dict | None:
        for item in self.list():
            if item["id"] == preset_id:
                return item
        return None

    # -- 写 ---------------------------------------------------------------

    def save(
        self,
        *,
        name: str | None,
        config: dict | None,
        note: str = "",
        preset_id: str = "",
    ) -> dict:
        clean = clean_name(name)
        snapshot = normalize_config(config)
        target = self.get(str(preset_id or "").strip()) if preset_id else None
        if target is not None and target.get("builtin"):
            # 出厂预设只能「另存为新预设」：直接改写会让所有人失去参照系。
            raise ExportPresetError("出厂预设不可修改，请用「另存为新预设」。")
        for item in self._user:
            if item["name"] == clean and item["id"] != (target or {}).get("id"):
                raise ExportPresetError(f"已有同名预设：{clean}")
        entry = {
            "id": target["id"] if target else f"user:{uuid.uuid4().hex[:12]}",
            "name": clean,
            "note": clean_note(note),
            "builtin": False,
            "config": snapshot,
        }
        if target is not None:
            self._user = [entry if item["id"] == target["id"] else item for item in self._user]
        else:
            self._user.append(entry)
        self._flush()
        return dict(entry)

    def delete(self, preset_id: str) -> bool:
        pid = str(preset_id or "").strip()
        if pid.startswith(BUILTIN_PREFIX):
            raise ExportPresetError("出厂预设不可删除。")
        before = len(self._user)
        self._user = [item for item in self._user if item["id"] != pid]
        if len(self._user) == before:
            return False
        self._flush()
        return True

    def _flush(self) -> None:
        payload = {"schema": SCHEMA_VERSION, "presets": self._user}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=str(self.path.parent), delete=False, suffix=".tmp"
        )
        try:
            with handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(handle.name, self.path)
        except OSError as exc:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise ExportPresetError(f"导出预设写入失败：{exc}") from exc


def config_to_request(config: dict) -> dict:
    """把预设配置摊平成 `ExportRequest` 的字段（前端直接塞进请求体）。

    只返回 `CONFIG_KEYS` 里存在的键——`style` 这类嵌套对象保持原样。
    """
    return {key: value for key, value in (config or {}).items() if key in CONFIG_KEYS or key == "style"}
