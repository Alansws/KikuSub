"""字幕编辑路由：批量读写、单条增删改、撤销/重做、导出。

沿用规划 §4 的结论：**服务端是唯一真源**。前端的撤销栈只做乐观回显，
一旦服务端拒绝（越界、时间非法），前端整表重拉。
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_proposal as proposals
from core import export_naming
from core import sensitive as sensitive_mode
from core import settings as settings_store
from core.ass import ass_to_bilingual, cues_to_ass
from core.audit import load_audit_payload
from core.clip_range import (
    clip_tag,
    clip_window,
    coalesce_adjacent_segments,
    normalize_segments,
    safe_label,
    segments_tag,
    select_and_shift_cues_for_segments,
    select_cues_in_range,
    shift_cues_to_clip,
)
from core.dual_scope import format_clock
from core.i18n import bilingual_entries, merge_translation_texts, target_cues
from core.punctuation_clean import (
    LONG_CARD_DURATION,
    clean_cue_text,
    normalize_pause_style,
    normalize_target_ellipsis,
)
from core.subtitles import (
    SubtitleCue,
    cues_from_subtitle_file,
    cues_to_srt,
    cues_to_txt,
    cues_to_vtt,
    split_bilingual_cues,
    srt_to_cues,
)
from core.textio import next_available_path, write_text_atomic

from .deps import get_session, note_actor_activity, resolve_scope
from .errors import ApiError

log = logging.getLogger(__name__)
from .security import require_token
from .sessions import Session, TranslationTrack
from . import workspace as workspace_store

router = APIRouter(tags=["cues"], dependencies=[Depends(require_token)])


class Cue(BaseModel):
    start: float
    end: float
    text: str = ""
    # 稳定身份（2026-12-08）：疑难句标记按它跟随字幕。缺省空串 = 由服务层补号，
    # 所以旧客户端 / 旧脚本不带这个字段也照样能用。
    id: str = ""


class CueList(BaseModel):
    cues: list[Cue] = Field(default_factory=list)
    # 批量替换（查找替换 / AI 应用）可以自带操作说明，历史列表直接显示它。
    label: str = ""


class CuePatch(BaseModel):
    start: float | None = None
    end: float | None = None
    text: str | None = None
    # 历史列表里显示的操作说明。留空回落到「修改第 N 条文本/时间」；
    # 双引擎复核的「采用 B 句」会传「采用第二版：第 N 条」，⌘Z 的提示才说得清。
    label: str = ""


class InsertTranslation(BaseModel):
    """随插入字幕一起带上的某语种译文。

    ``base`` 是生成译文时的原文快照。粘贴一句带译文的字幕时必须原样带过来，
    否则原来过期的译文会在新位置上被误标成「已同步」。
    """

    text: str = ""
    base: str = ""


class InsertRequest(BaseModel):
    index: int
    start: float
    end: float
    text: str = ""
    # 右键「添加字幕」不传 label，仍回落到「插入第 N 条」。
    label: str = ""
    # 只写当前会话已经存在的语种；不存在的 lang 由 Session 直接忽略。
    translations: dict[str, InsertTranslation] = Field(default_factory=dict)


class SplitRequest(BaseModel):
    at: float


class MergeRequest(BaseModel):
    indices: list[int] = Field(default_factory=list)


class DeleteManyRequest(BaseModel):
    indices: list[int] = Field(default_factory=list)


class HistoryJumpRequest(BaseModel):
    index: int


class CheckpointRequest(BaseModel):
    """渲染层本地状态（导出设置 / AI diff 草稿）的一次历史提交。"""

    label: str = ""
    export_ui: dict | None = None
    ai_draft: dict | None = None
    coalesce: str = ""
    # record=False 用于「切换 AI 上下文」这类只同步状态、不算编辑的动作
    record: bool = True


class ReplaceAllRequest(BaseModel):
    """双语状态下的「全部替换」：原文 + 译文一次提交，只压一步历史。"""

    label: str = ""
    cues: list[Cue] | None = None
    lang: str = ""
    texts: list[str] | None = None


class ApplyRangeRequest(BaseModel):
    """把一段候选字幕写进 `[start, end]` 区间（音频急救「采纳」的唯一入口）。

    语义与核对台「转写选区」完全一致：只替换真正被区间覆盖的旧字幕，其余原样
    保留，邻句边界自动避让（复用 `server.jobs.merge_replace_range`，它是纯函数
    且已经处理这些事情）。**一步历史**，`\u2318Z` 可退。
    """

    start: float
    end: float | None = None
    cues: list[Cue] = Field(default_factory=list)
    # 历史列表里显示的操作说明；留空回落到「替换选区 …」。
    label: str = ""


class CleanPunctRequest(BaseModel):
    """后端/CLI 统一标点清理请求（支持章节/时间/条号作用域锁与双轨原子清理）。"""

    chapter: str = ""
    start: float | None = None
    end: float | None = None
    from_index: int | None = None
    to_index: int | None = None
    all_scopes: bool = False
    tracks: str = "both"  # "source" | "target" | "both"
    lang: str = ""  # 默认当前活跃译文轨（优先 zh-Hans）
    mid: str = "delete"  # "delete" | "half" | "full"
    ellipsis: str = "trailing"  # "trailing" | "all" | "keep"
    target_ellipsis: str | bool = "trailing"  # "trailing" | "all" | "keep" | bool
    target_pause: str | bool = "half"  # "half" | "wide" | "keep" | bool
    target_collapse: bool = True
    flatten_newlines: bool = False
    skip_long_cards: bool = True
    dry_run: bool = False
    label: str = ""


class ExportRequest(BaseModel):
    format: str = "SRT"
    save_beside: bool = False
    # source = 只导原文（默认，行为与历史一致）；target = 只导译文；both = 双语（一条两行）
    track: str = "source"
    lang: str = ""
    # 片段范围（0 / 0 = 全片）：默认导出平移归零后的这一段字幕（配单章切片视频）；
    # keep_absolute_timeline=True 时保留原片绝对时间轴（方便直接挂全片播放器校对）。
    clip_start: float = 0.0
    clip_end: float = 0.0
    clip_label: str = ""
    # 多选章节：有序的多段原片窗口（与成片导出同一口径）。为空时回退读 clip_start / clip_end。
    segments: list[dict] = Field(default_factory=list)
    keep_absolute_timeline: bool = False
    # ASS 导出可选携带字体/字号/颜色/双语主副行样式
    style: dict | None = None


class ImportPathRequest(BaseModel):
    path: str = Field(min_length=1, description="本地字幕文件绝对路径")


def _to_dicts(cues: list[SubtitleCue]) -> list[dict]:
    # id 必须回传：渲染层的疑难标记按它定位，缺了这个字段标记会立刻失效。
    return [{"start": c.start, "end": c.end, "text": c.text, "id": c.id} for c in cues]


def _cache_disk_qa(session: Session) -> None:
    """导入 / 恢复草稿会换整张表；先把磁盘上的质检队列读进会话缓存，
    这样撤销这次导入时还能把原来的待核状态一起带回来。"""
    if session.media_path:
        session.set_qa_payload(load_audit_payload(session.media_path))


def _snapshot(
    session: Session,
    *,
    include_client_state: bool = False,
    rebased: dict[str, list[int]] | None = None,
) -> dict:
    data = {
        "cues": _to_dicts(session.review_cues),
        "count": len(session.review_cues),
        # 供 CLI / 外部 agent 自检：与提案里的 source.digest 必须是同一个算法。
        # 空表不给 digest，避免出现一个「空字符串的 sha256」被误当成有效指纹。
        "digest": (
            proposals.source_digest([cue.text for cue in session.review_cues])
            if session.review_cues
            else None
        ),
        "can_undo": session.can_undo,
        "can_redo": session.can_redo,
        # 工具栏按钮的 title 直接显示「下一步会撤回/重做什么」
        "undo_label": session.undo_label(),
        "redo_label": session.redo_label(),
        "undo_at": session.undo_timestamp(),
        "redo_at": session.redo_timestamp(),
        # 当前核对表来自哪里（转写 / 导入字幕 / 暂存草稿）。检查器据此判断
        # 能不能引用最近一次转写的质检与参数。
        "review_source": dict(session.review_source),
        # 校对断点是工作区状态：撤销 / 重做 / 历史跳转必须一起回滚。
        "bookmark": session.bookmark_state(),
        # 疑难句标记（人工「待回听 / 低把握」）同理：与 cues 同一条时间线。
        "uncertain": session.uncertain_state(),
        # 上一次整表替换因 id 对不上而丢掉的标记条数（BUG-2：docstring 承诺过但没实现）。
        # 只有真正丢过才出现，避免每个响应都多一个恒为 0 的字段。
        **({"uncertain_dropped": session.last_uncertain_dropped} if session.last_uncertain_dropped else {}),
    }
    if include_client_state:
        # 只有撤销 / 重做 / 历史跳转才回传渲染层本地状态；普通编辑的响应
        # 不回传，否则会用稍旧的导出设置覆盖用户刚在本地改好的值。
        data["export_ui"] = dict(session.export_ui)
        data["ai_draft"] = dict(session.ai_draft)
    if rebased:
        # 「只动句读」的改动被静默对齐的下标：渲染层只就地改本地 base。
        data["rebased"] = {lang: list(idx) for lang, idx in rebased.items()}
    return data


def _cue_from(item: Cue) -> SubtitleCue:
    """请求体 → 内核字幕对象：id 原样带过去（空串由 `_copy` 统一补号）。"""
    return SubtitleCue(start=item.start, end=item.end, text=item.text, id=item.id)


def _validate(start: float, end: float) -> None:
    if start < 0:
        raise HTTPException(status_code=422, detail="起始时间不能为负")
    if end <= start:
        raise HTTPException(status_code=422, detail="结束时间必须大于起始时间")


# 与桌面端暂存/复核版约定使用同一套后缀清理规则：草稿/复核版再存一次仍然回到主干名。
_DRAFT_SUFFIX_RE = re.compile(r"(\.autosave_draft|\.reviewed|\.clean|\.part_cancelled)$")


def _media_stem(request: Request, session: Session) -> str:
    """当前会话绑定媒体的主干名；未绑定或文件已被移走时返回空串。"""
    if not session.media_id:
        return ""
    try:
        info = request.app.state.media.get(session.media_id)
        return Path(info.path).stem
    except Exception:
        return ""


def _draft_stem(stem: str) -> str:
    return _DRAFT_SUFFIX_RE.sub("", stem) or "subtitles"


def _draft_path(request: Request, session: Session) -> Path:
    """工作区快照的落盘路径：`{output_dir}/{stem}.{media_cache_key}.workspace.json`。

    按媒体指纹分段，是因为旧草稿只用 `{stem}`：两个文件夹里的 `01.mp4` 会
    直接互相覆盖字幕和译文（清单 §3.1 缺陷 5）。未绑定媒体时退回旧命名，
    保证「还没导入片子」这类边缘情况不会拿到一个空路径。
    """
    stem = _draft_stem(_media_stem(request, session))
    key = str(session.media_key or "")
    output_dir = Path(request.app.state.config.output_dir)
    if not key:
        return output_dir / f"{stem}.autosave_draft.srt"
    return workspace_store.workspace_path(output_dir, session.media_path or stem, key)


def _draft_i18n_path(request: Request, session: Session) -> Path:
    """旧版译文暂存文件路径：**只读**用（迁移与「最近项目」探测）。

    新写入永远进 `.workspace.json`；这个函数留着是为了不给旧数据挖坑。
    """
    stem = _draft_stem(_media_stem(request, session))
    return Path(request.app.state.config.output_dir) / f"{stem}.autosave_draft.i18n.json"


def _load_companion_i18n(i18n_path: Path, cue_count: int) -> list[TranslationTrack]:
    """从伴生 `.i18n.json` 读取与当前字幕条数匹配的译文轨列表。"""
    if not i18n_path.is_file():
        return []
    try:
        payload = json.loads(i18n_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    tracks = payload.get("tracks") if isinstance(payload, dict) else None
    if not isinstance(tracks, dict):
        return []
    matched: list[TranslationTrack] = []
    for lang, raw in tracks.items():
        if not isinstance(raw, dict):
            continue
        raw.setdefault("lang", lang)
        track = TranslationTrack.from_dict(raw)
        if len(track.texts) == cue_count and any(t.strip() for t in track.texts):
            matched.append(track)
        elif len(track.texts) != cue_count:
            log.warning(
                "暂存译文轨条数不符，已忽略 | lang=%s | %d vs %d",
                lang,
                len(track.texts),
                cue_count,
            )
    return matched


def _draft_info(
    path: Path,
    *,
    request: Request | None = None,
    session: Session | None = None,
) -> dict:
    """工作区快照的概况。新格式直接读 JSON；旧格式按 SRT 兜底探测。

    返回的字段名字沿用旧接口（`exists` / `path` / `count` / `saved_at` /
    `translation_langs`），只多一个 `source` 说明这份草稿是新快照还是旧文件，
    渲染层据此决定要不要提示「已自动对齐恢复」。
    """
    empty = {
        "exists": False,
        "path": str(path),
        "count": 0,
        "saved_at": 0.0,
        "translation_langs": [],
        "source": "none",
    }
    # 优先看新快照：当前媒体的指纹路径。
    if session is not None and request is not None:
        output_dir = request.app.state.config.output_dir
        located = workspace_store.locate_for_media(session, output_dir)
        if located is not None:
            snapshot, snapshot_path = located
            translations = snapshot.get("translations") or {}
            return {
                "exists": True,
                "path": str(snapshot_path),
                "count": len(snapshot.get("cues") or []),
                "saved_at": float(snapshot.get("saved_at") or 0.0),
                "translation_langs": sorted(str(k) for k in translations),
                "source": "workspace",
            }
    if not path.exists():
        return empty
    try:
        stat = path.stat()
        cues = srt_to_cues(path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return empty
    i18n_path = path.with_name(f"{path.stem}.i18n.json")
    tracks = _load_companion_i18n(i18n_path, len(cues))
    return {
        "exists": True,
        "path": str(path),
        "count": len(cues),
        "saved_at": stat.st_mtime,
        "translation_langs": sorted(t.lang for t in tracks),
        "source": "legacy",
    }


@router.get("/api/cues")
def list_cues(session: Session = Depends(get_session)) -> dict:
    """核对台快照 + 译文轨摘要（只给条数/过期下标，全量文本走 /api/translations）。"""
    data = _snapshot(session)
    data["translations"] = {
        lang: {
            "count": len(track.texts),
            "stale": session.stale_translation(lang),
            "created_at": track.created_at,
            "entry": track.entry,
        }
        for lang, track in session.translations.items()
    }
    return data


@router.post("/api/cues")
def replace_cues(
    payload: CueList,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """整表替换：导入 SRT、设为基线、追加局部转写都走这里。"""
    cues = []
    for item in payload.cues:
        _validate(item.start, item.end)
        cues.append(_cue_from(item))
    label = (payload.label or "").strip() or f"替换全部字幕（{len(cues)} 条）"
    rebased = session.replace_review(cues, label=label)
    note_actor_activity(request, session, label)
    return _snapshot(session, rebased=rebased)


@router.post("/api/cues/import")
def import_cues(
    payload: ImportPathRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按路径导入 SRT / VTT 作为核对基线。

    与媒体导入同一个约定：传路径而不是上传内容——桌面端拿到的就是本地路径。
    导入会整表替换并压入撤回栈，用户可立即 Cmd+Z 退回。
    """
    path = Path(payload.path).expanduser()
    try:
        path = path.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(status_code=404, detail=f"文件不存在：{payload.path}") from exc
    if path.suffix.lower() not in {".srt", ".vtt", ".ass", ".ssa"}:
        raise HTTPException(status_code=422, detail=f"只支持 .srt / .vtt / .ass：{path.suffix}")

    try:
        cues = cues_from_subtitle_file(path)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取失败：{exc}") from exc

    if not cues:
        raise HTTPException(status_code=422, detail="没有从该文件里解析出字幕")

    is_bilingual_name = bool(_BILINGUAL_FILE_RE.search(path.name))
    bilingual_split = None
    if path.suffix.lower() in {".ass", ".ssa"}:
        try:
            raw_ass = path.read_text(encoding="utf-8-sig", errors="replace")
            bilingual_split = ass_to_bilingual(raw_ass)
        except OSError:
            bilingual_split = None
    else:
        bilingual_split = split_bilingual_cues(cues, allow_multiline=is_bilingual_name)
    bilingual_imported = False
    imported_langs: list[str] = []
    if bilingual_split is not None:
        cues, bilingual_targets = bilingual_split
        bilingual_imported = True
        log.info("导入双语字幕：拆分为原文与译文轨 | file=%s | cues=%d", path.name, len(cues))

    label = f"导入字幕（{len(cues)} 条）"
    _cache_disk_qa(session)
    rebased = session.replace_review(
        cues,
        label=label,
        source={
            "kind": "import",
            # 文件名里带引擎标签时（.AnimeWhisper / .Qwen3-ASR / 旧 .whisper / .qwen）
            # 记下来：转写页的结果去向默认值与交付稿命名都靠它判断版本。
            "engine": export_naming.engine_from_filename(
                path.name, _media_stem(request, session)
            ),
            "name": path.name,
            "path": str(path),
            "job_id": "",
            "at": time.time(),
        },
        record=False,
    )
    # 导入会整表替换：与旧表条数对不上的译文轨已经无法逐条对齐，直接丢弃，
    # 否则核对台会继续显示上一版的译文，看起来像“新字幕的译文”。
    # 先清理再压历史，保证这一步快照里的轨与当前状态一致。
    for lang in list(session.translations):
        if len(session.translations[lang].texts) != len(cues):
            session.drop_translation(lang, record=False)
            log.info("导入字幕时丢弃错位的译文轨 | lang=%s", lang)

    if bilingual_imported:
        session.set_translation(
            TranslationTrack(
                lang="zh-Hans",
                texts=bilingual_targets,
                base=[cue.text for cue in cues],
                entry="import",
            ),
            record=False,
            remember=False,
        )
        imported_langs.append("zh-Hans")
    elif path.name.endswith(".autosave_draft.srt"):
        companion_i18n = path.with_name(f"{path.stem}.i18n.json")
        for track in _load_companion_i18n(companion_i18n, len(cues)):
            session.set_translation(track, record=False, remember=False)
            imported_langs.append(track.lang)

    session.record(label)
    extra: dict = {"source": str(path)}
    if imported_langs:
        extra["translations"] = sorted(imported_langs)
    if bilingual_imported:
        extra["bilingual_imported"] = True
        extra["translation_lang"] = "zh-Hans"
    return {**_snapshot(session, rebased=rebased), **extra}


# ---------------------------------------------------------------------------
# 核对草稿（临时全量保存）
#
# 注意：`/api/cues/draft/restore` 必须在 `/api/cues/{index}/insert` 之前注册。
# FastAPI 按声明顺序匹配，否则 "draft" 会被当成 index 并回 422。
# ---------------------------------------------------------------------------


@router.get("/api/cues/draft")
def get_draft(request: Request, session: Session = Depends(get_session)) -> dict:
    """查询当前媒体的工作区快照：是否存在、多少条、最后写入时间。"""
    return _draft_info(_draft_path(request, session), request=request, session=session)


@router.post("/api/cues/draft")
def save_draft(request: Request, session: Session = Depends(get_session)) -> dict:
    """立刻把核对台全量存成工作区快照（不等待防抖）。

    从 2026-12 的 K-1 起，日常保存**不再依赖这个接口**：`Session.bump()` 之后
    会自己防抖落盘，GUI / CLI / Agent / 本地批处理一视同仁。这个接口保留给
    「用户按 ⌘S，要求立刻得到确认」和「退出前显式 Flush」两条路径。

    写的是单文件 `.workspace.json`（无损、原子、按媒体指纹分段），
    不再写 SRT + `.i18n.json` 那对**有损**文件——后者会把空文本条过滤掉，
    条数差一条就让整条译文轨被静默丢弃。
    """
    if not session.review_cues:
        raise HTTPException(status_code=409, detail="当前没有可暂存的字幕")
    output_dir = request.app.state.config.output_dir
    if not session.media_key:
        # 还没绑定媒体：没有指纹可分段，退回「纯 SRT 草稿」这唯一一种能写的形态。
        # 这不是真源路径——一旦绑定了片子，保存立刻切到 `.workspace.json`。
        path = workspace_store.write_compat_srt(session, output_dir)
        if not path:
            raise HTTPException(status_code=500, detail="暂存失败：没有可写的工作目录")
        return {
            "exists": True,
            "path": path,
            "count": len(session.review_cues),
            "saved_at": Path(path).stat().st_mtime,
            "translations": sorted(session.translations),
            "source": "legacy",
        }
    saved = workspace_store.save_now(session, output_dir)
    path = saved["path"]
    if not saved["ok"]:
        raise HTTPException(status_code=500, detail=f"暂存失败：{saved.get('error') or '未知错误'}")
    # 慢路径兼容：老界面 / 手工排查还认得这份 SRT。它只是副产物，读回来永远走快照。
    workspace_store.write_compat_srt(session, request.app.state.config.output_dir)
    return {
        "exists": True,
        "path": path,
        "count": len(session.review_cues),
        "saved_at": Path(path).stat().st_mtime if path else 0.0,
        "translations": sorted(session.translations),
    }


@router.post("/api/cues/draft/restore")
def restore_draft(request: Request, session: Session = Depends(get_session)) -> dict:
    """用工作区快照覆盖核对台（压入撤回栈，⌘Z 可一步退回）。

    恢复走 `load_for_session`，它先读无损快照，读不到才只读迁移旧版草稿；
    条数对不上时按时间锚点对齐并**在响应里如实报告**（`aligned` / `dropped`），
    不再「只在日志里打一行 warning 就把几百句译文清空」。
    """
    output_dir = request.app.state.config.output_dir
    target = _draft_path(request, session)
    report = workspace_store.load_for_session(session, output_dir)
    if not report.get("restored"):
        raise HTTPException(status_code=404, detail="还没有可恢复的暂存草稿")
    cues = list(session.review_cues)
    # 来源口径：这张表现在来自「暂存草稿」，检查器据此与上一版转写报告解耦
    # （否则会拿另一版字幕的质检数字来删句）。
    session.review_source = {
        "kind": "draft",
        "name": target.name,
        "path": str(target),
        "job_id": "",
        "at": time.time(),
    }
    # 换了整张表，任何条数对不上的旧轨都已经无法对齐，先丢掉（不留一份错位的轨）
    for lang in list(session.translations):
        if len(session.translations[lang].texts) != len(cues):
            session.drop_translation(lang, record=False)
            log.info("恢复草稿时丢弃错位的译文轨 | lang=%s", lang)
    # 上一版留下的「只动了标点」的 base 在这里一次清掉。
    rebased = session.rebase_translation_base()
    session.record("恢复暂存草稿")
    return {
        **_snapshot(session, rebased=rebased),
        "source": str(target),
        "translations": sorted(session.translations),
        "workspace": report,
    }


@router.post("/api/cues/replace-all")
def replace_all(
    payload: ReplaceAllRequest,
    session: Session = Depends(get_session),
) -> dict:
    """双语「全部替换」：原文与译文在同一步里提交。

    客户端已经算好两份完整数组（发现匹配与替换规则只在渲染层实现），这里只做
    结构校验与一次快照。拆成两次请求会让用户在双语模式下按两次 ⌘Z 才退干净。
    """
    if payload.cues is None and payload.texts is None:
        raise HTTPException(status_code=422, detail="没有要替换的内容")
    label = (payload.label or "").strip()[:120] or "查找替换"

    # 先把两份输入都校验完再动会话：任何一份不合法都不能留下「改了字幕但没记历史」
    # 的半完成状态。
    new_cues: list[SubtitleCue] | None = None
    if payload.cues is not None:
        new_cues = []
        for item in payload.cues:
            _validate(item.start, item.end)
            new_cues.append(_cue_from(item))

    lang = ""
    track = None
    texts: list[str] | None = None
    if payload.texts is not None:
        lang = (payload.lang or "").strip()
        track = session.translations.get(lang)
        if track is None:
            raise HTTPException(status_code=404, detail=f"没有 {lang} 译文轨")
        texts = [str(t or "") for t in payload.texts]
        expected = len(new_cues) if new_cues is not None else len(track.texts)
        if len(texts) != expected:
            raise HTTPException(
                status_code=422,
                detail=f"译文条数不符：{len(texts)} 条译文 / 轨道 {expected} 条",
            )

    if texts is not None and track is not None:
        source_len = len(new_cues) if new_cues is not None else len(session.review_cues)
        if len(track.texts) != source_len:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{lang} 译文轨与原文条数不一致（{len(track.texts)} / {source_len}）；"
                    "不能在同一步里改条数并写译文"
                ),
            )

    session.ensure_baseline()
    rebased: dict[str, list[int]] = {}
    if new_cues is not None:
        rebased = session.replace_review(new_cues, label=label, record=False)
    if texts is not None and track is not None:
        # 整轨替换的每一格都是最终值（允许清空），但 base 只对**真正改过**的条目
        # 重设：批量清标点 / 查找替换不该顺手把整条轨的「原文已改」标记抹掉。
        merged_texts, merged_base, _changed, _kept = merge_translation_texts(
            [cue.text for cue in session.review_cues],
            track.texts,
            track.base,
            {index: text for index, text in enumerate(texts)},
            skip_empty=False,
            sync_unchanged_base=False,
        )
        session.set_translation(
            TranslationTrack(
                lang=lang,
                texts=merged_texts,
                base=merged_base,
                created_at=track.created_at,
                entry=track.entry,
            ),
            label=label,
            record=False,
            remember=False,
        )
    session.record(label)
    return _snapshot(session, rebased=rebased)


@router.post("/api/cues/apply-range")
def apply_range(
    payload: ApplyRangeRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把一段候选字幕写进 `[start, end]`：只替换区间内的旧句，一步历史。

    音频急救的「采纳」走这里（方案 §1 阶段 B）：用户听完点「采纳 A」，
    整轨候选的**全部字幕**一次性写进区间，`\u2318Z` 一步可退。

    为什么复用 `merge_replace_range()` 而不是自己合并：它是纯函数、有单测，
    而且已经处理了「区间外的字幕一条不动」与「新句不得越过邻句边界」。
    """
    if not session.review_cues:
        raise ApiError("SESSION_NO_CUES")
    start = float(payload.start)
    end = float(payload.end) if payload.end is not None else None
    if end is not None and end <= start:
        raise HTTPException(status_code=422, detail="选区终点必须大于起点")
    if start < 0:
        raise HTTPException(status_code=422, detail="起始时间不能为负")

    fresh: list[SubtitleCue] = []
    for item in payload.cues:
        _validate(item.start, item.end)
        if not str(item.text or "").strip():
            # 空文本不是「删掉这句」，是「这条轨什么都没听出来」——交回给调用方
            # 决定要不要采纳一条空轨（采纳空轨的语义是删掉区间内字幕，风险太大，
            # 这里直接拒绝并在界面上禁用按钮）。
            raise HTTPException(status_code=422, detail="候选里有空字幕，不能采纳")
        fresh.append(_cue_from(item))
    if not fresh:
        raise HTTPException(status_code=422, detail="没有可写入的候选字幕")

    from .jobs import merge_replace_range, target_cue_index
    from core.cues import _unique_sorted_cues

    raw = _unique_sorted_cues(fresh)
    with session.lock:
        before = len(session.review_cues)
        merged = merge_replace_range(session.review_cues, raw, start, end)
        label = (payload.label or "").strip()[:120] or (
            f"音频急救：采纳候选（{len(raw)} 条）"
        )
        session.replace_review(
            merged,
            label=label,
            # 与「转写选区」同一语义：区间外条目的译文一条不动，新条目留空待译。
            keep_translations=True,
        )
        session.latest_cues = list(raw)
        target = target_cue_index(merged, raw, start, end)
        removed = max(0, before + len(raw) - len(merged))
    note_actor_activity(
        request,
        session,
        label,
        focus_index=target,
        focus_time=start,
    )
    log.info(
        "采纳候选字幕 | %.2fs-%.2fs | 写入 %s 条 | 替换 %s 条 | 共 %s 条",
        start,
        end if end is not None else -1.0,
        len(raw),
        removed,
        len(session.review_cues),
    )
    return {
        **_snapshot(session),
        "applied": "apply_range",
        "label": label,
        "start": round(start, 3),
        "end": round(end, 3) if end is not None else None,
        "inserted": len(raw),
        "removed": removed,
        "target_index": target,
    }


@router.post("/api/cues/clean-punct")
def clean_punct(
    payload: CleanPunctRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """内核化标点清理：支持作用域锁、双轨原子清理、译文 base 同步与敏感模式零正文回显。"""
    tracks_req = str(payload.tracks or "both").strip().lower()
    if tracks_req not in {"source", "target", "both"}:
        raise HTTPException(status_code=422, detail=f"无效的 tracks 参数：{payload.tracks}")

    mid_style = str(payload.mid or "delete").strip().lower()
    if mid_style not in {"delete", "half", "full"}:
        raise HTTPException(status_code=422, detail=f"无效的 mid 参数：{payload.mid}")

    ell_mode = str(payload.ellipsis or "trailing").strip().lower()
    if ell_mode not in {"trailing", "all", "keep"}:
        raise HTTPException(status_code=422, detail=f"无效的 ellipsis 参数：{payload.ellipsis}")

    if isinstance(payload.target_ellipsis, str):
        t_ell_raw = payload.target_ellipsis.strip().lower()
        if t_ell_raw not in {"trailing", "all", "keep"}:
            raise HTTPException(
                status_code=422, detail=f"无效的 target_ellipsis 参数：{payload.target_ellipsis}"
            )
    t_ell = normalize_target_ellipsis(payload.target_ellipsis)

    if isinstance(payload.target_pause, str):
        t_pause_raw = payload.target_pause.strip().lower()
        if t_pause_raw not in {"half", "wide", "keep"}:
            raise HTTPException(
                status_code=422, detail=f"无效的 target_pause 参数：{payload.target_pause}"
            )
    t_pause = normalize_pause_style(payload.target_pause)

    total = len(session.review_cues)
    if total == 0:
        raise HTTPException(status_code=409, detail="当前没有可清理的字幕")

    resolved_scope = resolve_scope(
        session,
        request=request,
        chapter=payload.chapter or None,
        from_time=payload.start,
        to_time=payload.end,
        from_index=payload.from_index,
        to_index=payload.to_index,
        all_scopes=payload.all_scopes,
        use_active_scope=True,
    )
    if resolved_scope is not None:
        if resolved_scope.get("cue_count", 0) == 0 or resolved_scope.get("cue_from") is None:
            raise HTTPException(
                status_code=409,
                detail=f"作用域「{resolved_scope.get('label') or resolved_scope.get('range_tc')}」内暂无字幕",
            )
        lo = int(resolved_scope["cue_from"]) - 1
        hi = int(resolved_scope["cue_to"]) - 1
    else:
        lo = 0
        hi = total - 1

    req_lang = str(payload.lang or "").strip()
    if req_lang:
        active_lang = req_lang
    elif "zh-Hans" in session.translations:
        active_lang = "zh-Hans"
    elif session.translations:
        active_lang = sorted(session.translations.keys())[0]
    else:
        active_lang = "zh-Hans"

    track = session.translations.get(active_lang)
    track_usable = track is not None and len(track.texts) == total
    if tracks_req == "target":
        if track is None:
            raise HTTPException(status_code=404, detail=f"没有 {active_lang} 译文轨")
        if not track_usable:
            raise HTTPException(
                status_code=409,
                detail=f"{active_lang} 译文轨与原文条数不一致（{len(track.texts)} / {total}）",
            )

    want_source = tracks_req in {"source", "both"}
    want_target = tracks_req in {"target", "both"} and track_usable
    effective_tracks = (
        "both" if (want_source and want_target) else ("target" if want_target else "source")
    )

    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE

    # id 必须原样带过去：清理标点改的是文本，不是这一句的身份（疑难标记按 id 跟随）。
    new_cues = [SubtitleCue(c.start, c.end, c.text, id=c.id) for c in session.review_cues]
    changed_source: list[int] = []
    skipped_source: list[int] = []
    source_end_marks = 0
    source_mid_marks = 0
    source_newlines = 0
    samples: list[dict] = []

    if want_source:
        for idx in range(lo, hi + 1):
            old_text = new_cues[idx].text
            do_flatten = bool(payload.flatten_newlines) and not (
                payload.skip_long_cards
                and (float(new_cues[idx].end) - float(new_cues[idx].start)) > LONG_CARD_DURATION
            )
            cleaned = clean_cue_text(
                old_text,
                flavor="ja",
                mid=mid_style,  # type: ignore[arg-type]
                ellipsis=ell_mode,  # type: ignore[arg-type]
                flatten_newlines_opt=do_flatten,
            )
            source_end_marks += cleaned.end
            source_mid_marks += cleaned.mid
            source_newlines += cleaned.newlines
            if cleaned.reverted:
                skipped_source.append(idx)
            elif cleaned.text != old_text:
                changed_source.append(idx)
                if not is_sensitive and len(samples) < 5:
                    samples.append(
                        {
                            "index": idx + 1,
                            "track": "source",
                            "before": old_text,
                            "after": cleaned.text,
                        }
                    )
                new_cues[idx] = SubtitleCue(
                    start=new_cues[idx].start,
                    end=new_cues[idx].end,
                    text=cleaned.text,
                    id=new_cues[idx].id,
                )

    new_target_texts: list[str] = list(track.texts) if (want_target and track is not None) else []
    changed_target: list[int] = []
    skipped_target: list[int] = []
    target_end_marks = 0
    target_mid_marks = 0
    target_newlines = 0
    target_samples = 0

    if want_target and track is not None:
        for idx in range(lo, hi + 1):
            old_t = new_target_texts[idx]
            if not old_t.strip():
                continue
            do_flatten = bool(payload.flatten_newlines) and not (
                payload.skip_long_cards
                and (float(new_cues[idx].end) - float(new_cues[idx].start)) > LONG_CARD_DURATION
            )
            cleaned = clean_cue_text(
                old_t,
                flavor="target",
                lang=active_lang,
                target_ellipsis=t_ell,
                target_collapse=bool(payload.target_collapse),
                target_pause=t_pause,
                flatten_newlines_opt=do_flatten,
            )
            target_end_marks += cleaned.end
            target_mid_marks += cleaned.mid
            target_newlines += cleaned.newlines
            if cleaned.reverted:
                skipped_target.append(idx)
            elif cleaned.text != old_t:
                changed_target.append(idx)
                if not is_sensitive and target_samples < 5:
                    samples.append(
                        {
                            "index": idx + 1,
                            "track": "target",
                            "before": old_t,
                            "after": cleaned.text,
                        }
                    )
                    target_samples += 1
                new_target_texts[idx] = cleaned.text

    applied = False
    rebased: dict[str, list[int]] = {}
    label = ""

    if not payload.dry_run and (changed_source or changed_target):
        parts: list[str] = []
        if changed_source:
            parts.append(f"原文 {len(changed_source)} 条")
        if changed_target:
            parts.append(f"译文 {len(changed_target)} 条")
        scope_label = str((resolved_scope or {}).get("label") or "").strip()
        scope_prefix = f"{scope_label}：" if scope_label else ""
        default_label = f"清理标点（{scope_prefix}{' · '.join(parts)}）"
        label = (payload.label or "").strip()[:120] or default_label

        session.ensure_baseline()
        if changed_source:
            rebased = session.replace_review(new_cues, label=label, record=False)
        if changed_target and track is not None:
            # 沿用 replace_review 已 rebase 过的 base，既不把刚译好的标成 stale，
            # 也不抹掉此前真正改字引起的 stale 标记。
            cur_track = session.translations.get(active_lang) or track
            session.set_translation(
                TranslationTrack(
                    lang=active_lang,
                    texts=new_target_texts,
                    base=list(cur_track.base),
                    created_at=cur_track.created_at,
                    entry=cur_track.entry,
                ),
                label=label,
                record=False,
                remember=False,
            )
        session.record(label)
        applied = True
        note_actor_activity(
            request,
            session,
            label,
            category="edit",
            stage="polish",
            scope_label=scope_label,
            delta=" · ".join(parts),
        )

    stale_after = (
        len(session.stale_translation(active_lang))
        if active_lang in session.translations
        else 0
    )

    resp: dict = {
        "applied": applied,
        "dry_run": bool(payload.dry_run),
        "tracks": effective_tracks,
        "requested_tracks": tracks_req,
        "lang": active_lang if (want_target or active_lang in session.translations) else "",
        "options": {
            "mid": mid_style,
            "ellipsis": ell_mode,
            "target_ellipsis": t_ell,
            "target_pause": t_pause,
            "target_collapse": bool(payload.target_collapse),
            "flatten_newlines": bool(payload.flatten_newlines),
            "skip_long_cards": bool(payload.skip_long_cards),
        },
        "scope": resolved_scope,
        "range": {"from": lo + 1, "to": hi + 1},
        "total_in_scope": hi - lo + 1,
        "changed_source": len(changed_source),
        "changed_target": len(changed_target),
        "end_marks": source_end_marks + target_end_marks,
        "mid_marks": source_mid_marks + target_mid_marks,
        "newlines": source_newlines + target_newlines,
        "source_end_marks": source_end_marks,
        "source_mid_marks": source_mid_marks,
        "target_end_marks": target_end_marks,
        "target_mid_marks": target_mid_marks,
        "skipped": len(skipped_source) + len(skipped_target),
        "skipped_source": len(skipped_source),
        "skipped_target": len(skipped_target),
        "rebased_count": sum(len(v) for v in rebased.values()),
        "stale_count": stale_after,
        "can_undo": session.can_undo,
        "undo_label": session.undo_label(),
        "label": label,
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
    }
    if not is_sensitive:
        resp["samples"] = samples
    return resp


# ---------------------------------------------------------------------------
# 可回溯历史（50 步，所有工作区动作共用一条时间线）
#
# 放在 `/api/cues/{index}` 之前：未来若新增 GET 详情路由，"history" 不能被当成 index。
# ---------------------------------------------------------------------------


@router.post("/api/history/checkpoint")
def history_checkpoint(
    payload: CheckpointRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把导出设置 / AI 草稿并进统一工作区历史。

    这两块只存在于渲染层。以前它们各有自己的撤销栈，导致 ⌘Z 要先猜「最近
    一次」属于哪一边；现在统一记在服务端时间线上，和其他动作共用一个 cursor。
    """
    label = (payload.label or "调整").strip()[:120] or "调整"
    session.checkpoint(
        label,
        export_ui=payload.export_ui,
        ai_draft=payload.ai_draft,
        coalesce=payload.coalesce,
        record=payload.record,
    )
    if payload.record:
        note_actor_activity(request, session, f"检查点：{label}")
    return _snapshot(session, include_client_state=True)


@router.get("/api/cues/history")
def cue_history(session: Session = Depends(get_session)) -> dict:
    """当前会话的时间线：每一步的说明、时间、是否当前状态。

    ``state`` 取 ``past``（可点回去）/ ``current`` / ``undone``（可重做）。
    """
    return {
        "items": session.history_items(),
        "cursor": session.history_cursor,
        "can_undo": session.can_undo,
        "can_redo": session.can_redo,
        "undo_label": session.undo_label(),
        "redo_label": session.redo_label(),
        "undo_at": session.undo_timestamp(),
        "redo_at": session.redo_timestamp(),
    }


@router.post("/api/cues/history/jump")
def cue_history_jump(
    payload: HistoryJumpRequest,
    session: Session = Depends(get_session),
) -> dict:
    """点历史里的任意一步：直接回到那个状态（后面的步骤仍可重做）。"""
    label = session.jump_history(payload.index)
    if label is None:
        raise HTTPException(status_code=422, detail=f"历史位置 {payload.index} 不存在")
    return {**_snapshot(session, include_client_state=True), "label": label, "index": payload.index}


@router.post("/api/cues/merge")
def merge_cues(
    payload: MergeRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """合并连续的多条字幕（双语时译文一起拼），一次历史。

    前端在音轨上框选两句后右键「合并这 N 句」走这里；时间轴取首尾，
    文本按顺序直接相连（日文不需要空格）。
    """
    index = session.merge_cues(payload.indices)
    if index < 0:
        raise HTTPException(status_code=422, detail="只能合并两条以上、下标连续的字幕")
    focus_time = session.review_cues[index].start if 0 <= index < len(session.review_cues) else None
    note_actor_activity(
        request,
        session,
        session.undo_label() or f"合并第 {index + 1} 条附近字幕",
        focus_index=index,
        focus_time=focus_time,
    )
    return {**_snapshot(session), "index": index}


@router.post("/api/cues/delete")
def delete_cues(
    payload: DeleteManyRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量删除（底部轨道 ⌘ 多选后按删除键）：一次历史、译文轨同步。"""
    removed = session.delete_cues(payload.indices)
    if not removed:
        raise HTTPException(status_code=422, detail="没有可删除的字幕")
    note_actor_activity(request, session, f"删除 {removed} 条字幕")
    return {**_snapshot(session), "removed": removed}


@router.post("/api/cues/{index}/split")
def split_cue(
    index: int,
    payload: SplitRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """在音频时间轴的当前位置把一条字幕切成两条；两段都保留完整原文。"""
    left = session.review_cues[index] if 0 <= index < len(session.review_cues) else None
    if left is None:
        raise HTTPException(status_code=404, detail=f"第 {index + 1} 条不存在")
    if not (left.start < payload.at < left.end):
        raise HTTPException(status_code=422, detail="切割点不在这条字幕的时间范围内")
    new_index = session.split_cue(index, payload.at)
    if new_index < 0:
        raise HTTPException(status_code=422, detail="切割点太靠近字幕边缘，至少各留 0.05 秒")
    note_actor_activity(
        request,
        session,
        f"切割第 {index + 1} 条字幕",
        focus_index=index,
        focus_time=payload.at,
    )
    return {**_snapshot(session), "index": index, "new_index": new_index}


@router.patch("/api/cues/{index}")
def patch_cue(
    index: int,
    payload: CuePatch,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if not 0 <= index < len(session.review_cues):
        raise HTTPException(status_code=404, detail=f"第 {index + 1} 条不存在")
    current = session.review_cues[index]
    start = current.start if payload.start is None else payload.start
    end = current.end if payload.end is None else payload.end
    text = current.text if payload.text is None else payload.text
    _validate(start, end)
    # 没有实际变化就不压历史：否则历史列表里会出现一串「点了但没改」的空操作
    if start == current.start and end == current.end and text == current.text:
        return _snapshot(session)
    parts = []
    if text != current.text:
        parts.append("文本")
    if start != current.start or end != current.end:
        parts.append("时间")
    label = (payload.label or "").strip()[:120] or f"修改第 {index + 1} 条{'与'.join(parts)}"
    rebased = session.update_cue(index, start, end, text, label=label) or {}
    note_actor_activity(request, session, label, focus_index=index, focus_time=start)
    return _snapshot(session, rebased=rebased)


@router.delete("/api/cues/{index}")
def delete_cue(
    index: int,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """删除一条；同一位置的译文也一起删，后面的轨不会整体错位。"""
    if not session.delete_cue(index):
        raise HTTPException(status_code=404, detail=f"第 {index + 1} 条不存在")
    note_actor_activity(request, session, f"删除第 {index + 1} 条", focus_index=index)
    return {**_snapshot(session), "removed": 1}


@router.post("/api/cues/{index}/insert")
def insert_cue(
    index: int,
    payload: InsertRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    _validate(payload.start, payload.end)
    target = payload.index if payload.index >= 0 else index
    translations = {
        lang: {"text": item.text, "base": item.base}
        for lang, item in payload.translations.items()
    }
    if not session.insert_cue(
        target,
        payload.start,
        payload.end,
        payload.text,
        label=payload.label,
        translations=translations,
    ):
        raise HTTPException(status_code=422, detail=f"插入位置 {payload.index} 越界")
    note_actor_activity(
        request,
        session,
        payload.label or f"插入第 {target + 1} 条",
        focus_index=target,
        focus_time=payload.start,
    )
    return {**_snapshot(session), "index": target}


# ---------------------------------------------------------------------------
# 疑难句标记（人工「待回听 / 低把握」）
#
# 与校对断点同一套语义：状态在会话里、随 cues 一起进 50 步统一历史、按媒体身份
# 落盘边车。区别是它可以有**多条**——用户标的是「这句我要回听」，不是进度水位线。
# ---------------------------------------------------------------------------


class UncertainRequest(BaseModel):
    """切换某一句的疑难标记。``on`` 省略 = 切换；``cue_id`` 优先于 ``index``。"""

    index: int = -1
    cue_id: str = ""
    on: bool | None = None
    label: str = ""


class UncertainSetRequest(BaseModel):
    """整组替换（例如「清除筛选里的全部标记」）。"""

    cue_ids: list[str] = Field(default_factory=list)
    label: str = ""


def _index_for_cue_id(session: Session, cue_id: str) -> int:
    if not cue_id:
        return -1
    for index, cue in enumerate(session.review_cues):
        if cue.id == cue_id:
            return index
    return -1


@router.get("/api/cues/uncertain")
def list_uncertain(session: Session = Depends(get_session)) -> dict:
    """当前疑难标记（渲染层通常直接用快照里的那份，这里给 CLI / 外部 agent 用）。"""
    return {
        "uncertain": session.uncertain_state(),
        "count": len(session.uncertain_state()),
    }


@router.post("/api/cues/uncertain")
def toggle_uncertain(
    payload: UncertainRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """标记 / 取消标记一条字幕的「待回听」状态。"""
    index = payload.index
    if payload.cue_id:
        index = _index_for_cue_id(session, payload.cue_id)
    if not 0 <= index < len(session.review_cues):
        raise HTTPException(status_code=404, detail="这句字幕不在当前表里")
    flags = session.toggle_uncertain(index, on=payload.on, label=payload.label)
    if flags is None:
        raise HTTPException(status_code=404, detail="这句字幕不在当前表里")
    cue = session.review_cues[index]
    flagged = any(item.get("id") == cue.id for item in flags)
    note_actor_activity(
        request,
        session,
        ("标记疑难句" if flagged else "取消疑难标记") + f"：第 {index + 1} 句",
        focus_index=index,
        focus_time=cue.start,
    )
    return {**_snapshot(session), "flagged": flagged, "index": index}


@router.put("/api/cues/uncertain")
def set_uncertain(
    payload: UncertainSetRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按 id 列表整组替换疑难标记（一次历史）。"""
    label = (payload.label or "").strip()[:120] or "更新疑难句标记"
    flags = session.set_uncertain(payload.cue_ids, label=label)
    note_actor_activity(request, session, label)
    return {**_snapshot(session), "count": len(flags)}


@router.post("/api/cues/undo")
def undo(request: Request, session: Session = Depends(get_session)) -> dict:
    label = session.undo()
    if label is None:
        raise HTTPException(status_code=409, detail="没有可撤回的操作")
    note_actor_activity(request, session, f"撤回：{label}")
    return {**_snapshot(session, include_client_state=True), "undone": label}


@router.post("/api/cues/redo")
def redo(request: Request, session: Session = Depends(get_session)) -> dict:
    label = session.redo()
    if label is None:
        raise HTTPException(status_code=409, detail="没有可重做的操作")
    note_actor_activity(request, session, f"重做：{label}")
    return {**_snapshot(session, include_client_state=True), "redone": label}


@router.post("/api/cues/clear")
def clear_cues(session: Session = Depends(get_session)) -> dict:
    session.clear_review()
    return _snapshot(session)


_EXPORTERS = {
    "SRT": (cues_to_srt, ".srt"),
    "ASS": (None, ".ass"),
    "VTT": (cues_to_vtt, ".vtt"),
    "TXT": (cues_to_txt, ".txt"),
}

# 旧版（≤2026-11）双语导出把原文/译文写进同一条 cue 的两行；文件名带 `.bilingual`
# 时按行拆开，重新导入才不会显示成「日文 中文」挤在一行（开发文档 D-4）。
_BILINGUAL_FILE_RE = re.compile(r"\.bilingual(?=\.(?:srt|vtt|ass|ssa)$)", re.IGNORECASE)


@router.post("/api/cues/export")
def export_cues(
    payload: ExportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """导出字幕。返回落盘路径与文本，前端可直接展示或另存。"""
    fmt = payload.format.upper()
    exporter = _EXPORTERS.get(fmt)
    if exporter is None:
        raise HTTPException(status_code=422, detail=f"不支持的格式：{payload.format}")
    if not session.review_cues:
        raise HTTPException(status_code=409, detail="当前没有可导出的字幕")

    render, ext = exporter

    track = (payload.track or "source").strip().lower()
    if track not in ("source", "target", "both"):
        raise HTTPException(status_code=422, detail=f"不支持的 track：{payload.track}")

    cues = session.review_cues
    suffix = ""
    skipped = 0
    lang = (payload.lang or "").strip()
    transcriptions: list[str] | None = None
    if track != "source":
        if not lang:
            raise HTTPException(status_code=422, detail="导出译文时必须指定语种")
        translation = session.translations.get(lang)
        if translation is None:
            raise HTTPException(status_code=409, detail=f"还没有 {lang} 的译文可用")
        transcriptions = list(translation.texts)

    # 片段：先选中这一段，再把时间轴平移到 0 起（原文与译文一起搬，保持逐条对齐）。
    duration = 0.0
    if session.media_id:
        try:
            duration = float(request.app.state.media.get(session.media_id).duration or 0.0)
        except Exception:  # noqa: BLE001 - 取不到片长就只按用户给的终点
            duration = 0.0
    seg_list = coalesce_adjacent_segments(
        normalize_segments(payload.segments or [], duration)
    )
    if len(seg_list) >= 2:
        # 多段：先按段选集再按累计偏移重排；保持绝对时间轴时不做任何平移。
        merged_cues, merged_texts, _indices = select_and_shift_cues_for_segments(
            cues,
            transcriptions if transcriptions is not None else [],
            seg_list,
        )
        if not merged_cues:
            raise HTTPException(status_code=409, detail="所选章节范围内没有字幕")
        if payload.keep_absolute_timeline:
            # 绝对时间轴：逐段保住原片时间，按顺序拼成一条不连续但可直接对轴的表。
            keep_cues: list = []
            texts_out: list[str] = []
            for seg in seg_list:
                selected = select_cues_in_range(cues, seg.start, seg.end)
                keep_cues.extend(selected.cues)
                if transcriptions is not None:
                    texts_out.extend(
                        transcriptions[i] if i < len(transcriptions) else ""
                        for i in selected.indices
                    )
            cues = keep_cues
            if transcriptions is not None:
                transcriptions = texts_out
            timeline = "absolute"
        else:
            cues = merged_cues
            if transcriptions is not None:
                transcriptions = merged_texts
            timeline = "clip_relative"
        clip_label = safe_label(segments_tag(seg_list))
        window = None
    else:
        try:
            window = clip_window(payload.clip_start, payload.clip_end, duration)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        clip_label = ""
        timeline = "absolute"
    if window is not None:
        selected = select_cues_in_range(cues, window.start, window.end)
        if not selected.count:
            raise HTTPException(status_code=409, detail="这个片段范围内没有字幕")
        if payload.keep_absolute_timeline:
            cues = list(selected.cues)
            if transcriptions is not None:
                transcriptions = [
                    transcriptions[index] if index < len(transcriptions) else ""
                    for index in selected.indices
                ]
            timeline = "absolute"
        else:
            if transcriptions is None:
                cues, shifted_texts = shift_cues_to_clip(
                    selected.cues, None, window.start, window.end
                )
            else:
                picked_texts = [
                    transcriptions[index] if index < len(transcriptions) else ""
                    for index in selected.indices
                ]
                cues, shifted_texts = shift_cues_to_clip(
                    selected.cues, picked_texts, window.start, window.end
                )
                transcriptions = shifted_texts
            timeline = "clip_relative"
        clip_label = clip_tag(
            window.start, window.end, safe_label(payload.clip_label)
        )

    span_cues = cues
    if fmt == "ASS":
        if track == "target":
            span_cues, skipped = target_cues(cues, transcriptions or [])
            suffix = f".{lang}"
            if not any((t or "").strip() for t in (transcriptions or [])):
                raise HTTPException(status_code=409, detail="译文全是空的，没有可导出的内容")
        elif track == "both":
            suffix = ".bilingual"
        if clip_label:
            suffix = f".{clip_label}{suffix}"
        play_res = (1920, 1080)
        if session.media_id:
            try:
                info = request.app.state.media.get(session.media_id)
                w = int(getattr(info, "video_width", 0) or 0)
                h = int(getattr(info, "video_height", 0) or 0)
                if w >= 320 and h >= 180:
                    play_res = (w, h)
            except Exception:
                pass
        from core.video_export import SubtitleStyle

        style_obj = SubtitleStyle.from_mapping(payload.style) if payload.style else SubtitleStyle()
        text = cues_to_ass(
            cues,
            translations=transcriptions,
            track=track,
            style=style_obj,
            play_res=play_res,
        )
    else:
        if track != "source":
            if track == "target":
                cues, skipped = target_cues(cues, transcriptions or [])
                suffix = f".{lang}"
            else:
                # 交付文件用「每语种一条 cue」，与官方双语 SRT 的写法一致：
                # 播放器里叠成两行，重新导入核对台也不会把两种语言挤成一行。
                cues = bilingual_entries(cues, transcriptions or [])
                suffix = ".bilingual"
            if not cues:
                raise HTTPException(status_code=409, detail="译文全是空的，没有可导出的内容")
        span_cues = cues
        if clip_label:
            # 片段字幕必须与整片交付稿区分开，不能互相覆盖。
            suffix = f".{clip_label}{suffix}"

        assert render is not None
        text = render(cues)

    first_cue_tc = format_clock(span_cues[0].start) if span_cues else None
    last_cue_tc = format_clock(span_cues[-1].end) if span_cues else None

    stem = _media_stem(request, session) or "subtitles"
    current = settings_store.load_settings(
        Path(getattr(request.app.state, "settings_path", settings_store.SETTINGS_PATH))
    )
    out_dir: Path = settings_store.resolve_export_dir(
        current,
        Path(request.app.state.config.output_dir),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    # 交付稿必须带版本身份，否则不同引擎的核对结果会写成同一个名字：
    # `{stem}.{AnimeWhisper|Qwen3-ASR|...}.reviewed{track}{ext}`。
    filename = export_naming.reviewed_filename(
        stem,
        session.review_source,
        track_suffix=suffix,
        ext=ext,
        media_stem=stem,
    )
    requested = out_dir / filename
    out_path = requested
    renamed = False
    if requested.exists():
        try:
            same = requested.read_text(encoding="utf-8-sig", errors="replace") == text
        except OSError:
            same = False
        # 同名不同内容 = 另一份版本：编号另存，绝不静默覆盖。
        if not same:
            out_path = next_available_path(requested)
            renamed = True
    write_text_atomic(out_path, text)
    return {
        "path": str(out_path),
        "name": out_path.name,
        "requested_name": requested.name,
        "renamed": renamed,
        "text": text,
        "format": fmt,
        "count": len(cues),
        "track": track,
        "lang": lang,
        "clip": clip_label or None,
        "timeline": timeline,
        "first_cue_tc": first_cue_tc,
        "last_cue_tc": last_cue_tc,
        "skipped": skipped,
    }
