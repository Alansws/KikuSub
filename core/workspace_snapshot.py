"""工程工作区快照：**单文件、无损、原子**的自动保存载体。

为什么不用 SRT 当内部草稿格式（2026-12-10 的总领性清单 §3.1）：

- `cues_to_srt` 会把**空文本**字幕照样写出序号与时间戳，而 `srt_to_cues` 在
  读回时会静默过滤掉所有空文本条。用户刚插入的待填行、或清空文本的占位行，
  一存一读就差一条。
- 条数一变，伴生的 `.i18n.json` 严格相等校验就会把**整条译文轨**丢掉，
  界面上只留一行 warning —— 这正是「退出重开译文全丢」最硬的根因。
- SRT 还丢 `cue.id`，于是疑难句标记、章节关联、精确对齐全都失去锚点。

这个模块只做三件事：**编码**（Python 状态 → 纯 dict）、**对齐**（把旧格式
或条数有偏差的数据救回来）、**落盘**（tmp + replace，另留一份 `.bak`）。
它属于 `core/`，所以不 import fastapi / server，也不认识 `TranslationTrack`：
两边用 dict 交接，谁都不用迁就对方的类型。

格式（`schema_version: 1`）::

    {
      "schema_version": 1,
      "media_path": "/abs/movie.mkv",
      "media_key": "ab12cd34ef567890",
      "saved_at": 1765000000.0,
      "cues": [{"id": "...", "start": 0.0, "end": 1.5, "text": "…",
                "confidence": null}],
      "translations": {
        "zh-Hans": {"lang": "zh-Hans", "texts": ["…", "", …],
                    "base": ["…", "", …], "entry": "in-app",
                    "created_at": 1765000000.0}
      },
      "review_source": {"kind": "transcribe", "name": "…", "path": "…"},
      "track_pref": {"track": "both", "lang": "zh-Hans"},
      "playhead": 132.5,
      "mode": "standard",
      "chapters": [{"id": "c1", "start": 0.0, "end": 12.0, "title": "…"}],
      "bookmark": {},
      "uncertain": [],
      "export_ui": {},
      "ai_draft": {}
    }

`cues` 允许空文本，`translations.*.texts` 与 `cues` **等长**（空串代表该条未译）。
译文轨另存 `base`（生成时的原文快照），用于算「哪些译文已过期」。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .textio import write_text_atomic

log = logging.getLogger(__name__)

# 快照格式版本。加字段不升版本（读取侧一律 `.get` 兜底）；改语义才升，
# 并在 `load_workspace` 里写迁移分支。
SCHEMA_VERSION = 1

# 旧版草稿的两个文件名后缀，只用于**只读迁移**，不作为真源再写回。
LEGACY_SRT_SUFFIX = ".autosave_draft.srt"
LEGACY_I18N_SUFFIX = ".autosave_draft.i18n.json"

# 旧数据对齐时的默认时间容差（秒）。外部工具导出的时间戳常见 ±1 个百分位漂移。
ALIGN_TOLERANCE_S = 0.25

# 旧数据对齐的最低覆盖率：低于这个比例就认为「那是一份别的稿」，
# 宁可整份不认，也不要把另一部片的译文硬塞进来。
MIN_ALIGN_COVERAGE = 0.6


# --------------------------------------------------------------------------- 路径


def workspace_path(output_dir: str | Path, media_path: str | Path, media_key: str) -> Path:
    """`{output_dir}/{stem}.{media_cache_key}.workspace.json`。

    按媒体指纹分段是刻意的：旧草稿只用 `{stem}`，两个文件夹里的 `01.mp4`
    会互相覆盖字幕与译文（清单 §3.1 缺陷 5）。
    """
    stem = Path(str(media_path or "")).stem or "subtitles"
    return Path(output_dir) / f"{stem}.{media_key}.workspace.json"


def legacy_paths(output_dir: str | Path, media_path: str | Path) -> tuple[Path, Path]:
    """旧版草稿（按 `{stem}`，无指纹）。只读取，不再写。"""
    stem = Path(str(media_path or "")).stem or "subtitles"
    base = Path(output_dir) / stem
    return Path(f"{base}{LEGACY_SRT_SUFFIX}"), Path(f"{base}{LEGACY_I18N_SUFFIX}")


# --------------------------------------------------------------------------- 编码


def _cue_payload(cues: Iterable[Any]) -> list[dict]:
    out: list[dict] = []
    for cue in cues:
        confidence = getattr(cue, "confidence", None)
        out.append(
            {
                "id": str(getattr(cue, "id", "") or ""),
                "start": float(getattr(cue, "start", 0.0) or 0.0),
                "end": float(getattr(cue, "end", 0.0) or 0.0),
                # 原样保留空文本：这是「无损」的核心，不做任何 `.strip()` 或过滤。
                "text": str(getattr(cue, "text", "") or ""),
                "confidence": confidence if isinstance(confidence, dict) else None,
            }
        )
    return out


def build_snapshot(
    *,
    cues: Sequence[Any],
    translations: dict[str, dict],
    media_path: str = "",
    media_key: str = "",
    review_source: dict | None = None,
    track_pref: dict | None = None,
    playhead: float = 0.0,
    mode: str = "standard",
    chapters: Sequence[Any] = (),
    bookmark: dict | None = None,
    uncertain: Sequence[Any] = (),
    export_ui: dict | None = None,
    ai_draft: dict | None = None,
    saved_at: float = 0.0,
) -> dict:
    """把内存状态编成快照字典。`translations` 的每项已是 `to_dict()` 的结果。

    空 `cues` 也照样落盘：清空核对台本身是一种状态，不能靠「不写文件」表达。
    """
    import time as _time

    return {
        "schema_version": SCHEMA_VERSION,
        "media_path": str(media_path or ""),
        "media_key": str(media_key or ""),
        "saved_at": float(saved_at or _time.time()),
        "cues": _cue_payload(cues),
        "translations": {
            str(lang): dict(payload) for lang, payload in (translations or {}).items()
        },
        "review_source": dict(review_source or {}),
        "track_pref": dict(track_pref or {}),
        "playhead": float(playhead or 0.0),
        "mode": str(mode or "standard"),
        "chapters": [
            {
                "id": str(getattr(mark, "id", "") or ""),
                "start": float(getattr(mark, "start", 0.0) or 0.0),
                "end": (
                    float(getattr(mark, "end"))
                    if getattr(mark, "end", None) is not None
                    else None
                ),
                "title": str(getattr(mark, "title", "") or ""),
            }
            for mark in chapters or ()
        ],
        "bookmark": dict(bookmark or {}),
        "uncertain": list(uncertain or ()),
        "export_ui": dict(export_ui or {}),
        "ai_draft": dict(ai_draft or {}),
    }


# --------------------------------------------------------------------------- 落盘


def save_workspace(path: str | Path, payload: dict) -> Path:
    """原子写 + 留一份 `.bak`。

    顺序：先把**当前**文件复制成 `.bak`，再原子替换主文件。这样任何时刻磁盘上
    都至少有一份完整快照；主文件写坏时 `.bak` 就是上一版。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            shutil.copyfile(target, target.with_name(f"{target.name}.bak"))
        except OSError as exc:
            # 没有 .bak 意味着这次覆盖失败后无法回滚上一版；不影响本次写入。
            log.debug("工作区备份失败 | %s | %s", target.name, exc)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    write_text_atomic(target, text + "\n")
    return target


def load_workspace(path: str | Path) -> dict | None:
    """读快照；主文件坏了退回 `.bak`；两份都不行返回 None（**不抛**）。"""
    target = Path(path)
    for candidate in (target, target.with_name(f"{target.name}.bak")):
        if not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("cues"), list):
            return payload
    return None


# --------------------------------------------------------------------------- 对齐


@dataclass
class AlignResult:
    """一次「把旧数据挂回当前原文」的结果。

    `texts` 与输入的原文 cues 等长；没挂上的位置是空串。
    `matched` 是挂上的条数，`total` 是被救的译文条数（非空文本数）。
    """

    texts: list[str] = field(default_factory=list)
    base: list[str] = field(default_factory=list)
    #: 与 `texts` 等长的 AI 初译快照（旧快照没有这个字段 → 空列表）。
    ai_initial: list[str] = field(default_factory=list)
    matched: int = 0
    total: int = 0
    accepted: bool = False

    @property
    def missing(self) -> int:
        return max(0, self.total - self.matched)


def _round_key(value: float) -> int:
    return int(round(float(value) * 1000.0))


def align_texts(
    cues: Sequence[Any],
    saved_cues: Sequence[dict],
    texts: Sequence[str],
    *,
    base: Sequence[str] | None = None,
    tolerance: float = ALIGN_TOLERANCE_S,
    min_coverage: float = MIN_ALIGN_COVERAGE,
) -> AlignResult:
    """把一份**条数对不上**的旧译文挂回当前原文。

    关键点：`texts` 的**下标**是对着「生成译文时的那一版字幕」的，而 `saved_cues`
    可能比它短（旧 SRT 往返把空文本条吃掉了）。所以锚点不能直接用 `saved_cues[i]`：

    - **文本**优先取译文轨自己的 `base`（生成时的原文快照，与 `texts` 等长且逐条对齐）；
    - **时间**取 `saved_cues[i]`（有就用，没有就只用文本匹配）。

    四轮匹配，从最严到最松，每一轮都要求「一对一、无歧义」：

    1. 同起点同原文；2. 同原文且全局唯一；3. 同起点；4. 起点在 `tolerance` 内且唯一。

    命中的条数低于 `min_coverage` 就整份拒绝（`accepted=False`）：那更像
    「另一个文件夹里的 01.mp4 的草稿」，硬挂上去比丢掉更糟。
    """
    cue_list = list(cues)
    n = len(cue_list)
    texts = [str(t or "") for t in (texts or ())]
    saved_list = [s for s in (saved_cues or ()) if isinstance(s, dict)]
    base_list = [str(b or "") for b in (base or ())]

    # 锚点：每条旧译文「原本对应的原文文本」+「可能有的起点」。下标与 `texts` 对齐。
    anchors: list[tuple[str, float | None]] = []
    for idx, raw in enumerate(texts):
        anchor_text = base_list[idx] if idx < len(base_list) else ""
        start: float | None = None
        if idx < len(saved_list):
            saved_text = str(saved_list[idx].get("text", "") or "")
            if not anchor_text:
                anchor_text = saved_text
            raw_start = saved_list[idx].get("start")
            try:
                start = float(raw_start) if raw_start is not None else None
            except (TypeError, ValueError):
                start = None
        anchors.append((anchor_text, start))

    out = [""] * n
    taken: set[int] = set()

    def starts(cue: Any) -> float:
        return float(getattr(cue, "start", 0.0) or 0.0)

    def text_of(cue: Any) -> str:
        return str(getattr(cue, "text", "") or "")

    def claim(idx: int, pos: int) -> bool:
        if idx in taken:
            return False
        value = texts[idx] if idx < len(texts) else ""
        if not value.strip():
            return False
        taken.add(idx)
        out[pos] = value.strip()
        return True

    by_start: dict[int, list[int]] = {}
    by_text: dict[str, list[int]] = {}
    for idx, (anchor_text, anchor_start) in enumerate(anchors):
        if anchor_start is not None:
            by_start.setdefault(_round_key(anchor_start), []).append(idx)
        if anchor_text:
            by_text.setdefault(anchor_text, []).append(idx)

    # 第 1 轮：同起点 + 同原文（几乎不可能错）
    for pos, cue in enumerate(cue_list):
        wanted = _round_key(starts(cue))
        candidates = [
            i
            for i in by_start.get(wanted, [])
            if i not in taken and anchors[i][0] == text_of(cue)
        ]
        if len(candidates) == 1:
            claim(candidates[0], pos)

    # 第 2 轮：原文完全相同且全局唯一（旧 SRT 少了几条空行时最有用）
    for pos, cue in enumerate(cue_list):
        if out[pos]:
            continue
        label = text_of(cue)
        if not label or len(by_text.get(label, [])) != 1:
            continue
        candidate = by_text[label][0]
        if candidate not in taken:
            claim(candidate, pos)

    # 第 3 轮：同起点（时间轴没动，只是原文被改过）
    for pos, cue in enumerate(cue_list):
        if out[pos]:
            continue
        candidates = [i for i in by_start.get(_round_key(starts(cue)), []) if i not in taken]
        if len(candidates) == 1:
            claim(candidates[0], pos)

    # 第 4 轮：起点在容差内且唯一
    for pos, cue in enumerate(cue_list):
        if out[pos]:
            continue
        target_start = starts(cue)
        near = [
            i
            for i in range(len(anchors))
            if i not in taken
            and anchors[i][1] is not None
            and abs(float(anchors[i][1]) - target_start) <= tolerance
        ]
        if len(near) == 1:
            claim(near[0], pos)

    total = sum(1 for t in texts if t.strip())
    matched = sum(1 for t in out if t)
    accepted = bool(total) and matched > 0 and (matched / total) >= min_coverage
    if not accepted:
        return AlignResult(texts=[""] * n, base=[], matched=0, total=total, accepted=False)
    base_out = [text_of(cue) for cue in cue_list]
    return AlignResult(texts=out, base=base_out, matched=matched, total=total, accepted=True)


def align_track_payload(
    cues: Sequence[Any],
    track: dict,
    saved_cues: Sequence[dict],
    *,
    tolerance: float = ALIGN_TOLERANCE_S,
    min_coverage: float = MIN_ALIGN_COVERAGE,
) -> AlignResult:
    """把一个快照里的译文轨对齐到当前 cues。

    条数相等时**原样接受**（这是正常路径，不做任何猜测）；条数不等才走
    :func:`align_texts` 的救援逻辑。
    """
    cue_list = list(cues)
    texts = [str(t or "") for t in (track.get("texts") or ())]
    if len(texts) == len(cue_list):
        base = [str(b or "") for b in (track.get("base") or ())]
        if len(base) != len(cue_list):
            base = [str(getattr(cue, "text", "") or "") for cue in cue_list]
        ai_initial = [str(a or "") for a in (track.get("ai_initial") or ())]
        if len(ai_initial) != len(cue_list):
            ai_initial = []
        return AlignResult(
            texts=texts,
            base=base,
            ai_initial=ai_initial,
            matched=sum(1 for t in texts if t.strip()),
            total=sum(1 for t in texts if t.strip()),
            accepted=True,
        )
    return align_texts(
        cue_list,
        saved_cues,
        texts,
        base=track.get("base") or (),
        tolerance=tolerance,
        min_coverage=min_coverage,
    )


def read_json(path: str | Path) -> dict | None:
    """读一个 JSON 对象；不存在 / 坏掉都返回 None。"""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def is_fresh(path: str | Path) -> bool:
    return Path(path).is_file()


def remove_snapshot(path: str | Path) -> None:
    """删掉快照与它的 `.bak`（用户明确丢弃工程时才用）。"""
    target = Path(path)
    for candidate in (target, target.with_name(f"{target.name}.bak")):
        try:
            os.unlink(candidate)
        except OSError:
            pass
