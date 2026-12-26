"""路由之间共享的「事实层」：响应体组装 + 媒体 Range 响应（S2，2026-12-11）。

背景：11 个路由从 `routes_cues.py` / `routes_media.py` 里 import 私有符号
（`_snapshot` / `_media_stem` / `_draft_stem` / `_load_companion_i18n` /
`_info_or_400` / `_media_response` …，实测 16 处）。那不是「共享库」，而是
「谁先写的谁就成了公共模块」——改一个私有函数的签名要先 grep 全仓。

所以把这些原样搬到这里：**没有一行逻辑改动**，只是换了住所。规则（G1 的 P4）
从此要求：`routes_*.py` 之间只许共享公开符号，私有实现一律走本模块。

本模块不 import 任何 `server.routes_*`，也不持有状态；`request.app.state.*` 是
调用方传进来的，所以它能在测试里被单独驱动。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from core import ai_proposal as proposals
from core import settings as settings_store
from core.audit import empty_audit_payload, load_audit_payload
from core.bilingual_detect import BILINGUAL_FILE_RE
from core.subtitles import SubtitleCue

from .errors import ApiError
from .media import MediaError, MediaInfo, MediaStore
from .sessions import Session, TranslationTrack

log = logging.getLogger("kikusub.server")


def _output_dir(request: Request) -> Path:
    """输出目录的**唯一**读取点（C-3，2026-12-11）。

    之前 7 个路由各写一份，其中 3 份是 `getattr(config, "output_dir", ".")`：
    配置缺失时会把边车 / 草稿静默写到**进程 CWD**——打包后 CWD 是 `/`，
    写不进去就变成一堆「保存失败」，而错误现场在用户机器上根本看不到。

    现在缺配置就是装配错误（500 INTERNAL），不猜。`ServerConfig` 的
    `output_dir` 是必填项，走到这里还缺，说明装配代码被改坏了。
    """
    raw = getattr(request.app.state.config, "output_dir", None)
    if not raw:
        raise ApiError(
            "INTERNAL",
            message="服务未配置输出目录",
            hint="重启应用；仍然失败请导出诊断包",
        )
    return Path(raw)


def ai_settings(request: Request) -> dict:
    """读取当前请求的全局设置字典（统一走 `deps.settings_path`）。"""
    from .deps import settings_path

    return settings_store.load_settings(settings_path(request))


def _to_dicts(cues: list[SubtitleCue]) -> list[dict]:
    # id 必须回传：渲染层的疑难标记按它定位，缺了这个字段标记会立刻失效。
    return [{"start": c.start, "end": c.end, "text": c.text, "id": c.id} for c in cues]


def stale_langs_for_cue(session: Session, index: int) -> list[str]:
    """返回因第 ``index``（0-based）条原文变更而变为 stale 的译文轨语言代码列表。"""
    return sorted(
        lang for lang in session.translations
        if index in session.stale_translation(lang)
    )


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


# 旧版（≤2026-11）双语导出把原文/译文写进同一条 cue 的两行；文件名带 `.bilingual`
# 时按行拆开，重新导入才不会显示成「日文 中文」挤在一行（开发文档 D-4）。
# 2026-12-13（D6）：正则搬进 `core/bilingual_detect.py` 并放宽到兼容
# `ep01.bilingual (2).srt`（同一天导出两次时防重名产生的那种名字）。保留这个名字
# 给既有调用方，判定口径只有一处。
_BILINGUAL_FILE_RE = BILINGUAL_FILE_RE


def _store(request: Request) -> MediaStore:
    return request.app.state.media


def _info_or_400(request: Request, media_id: str) -> MediaInfo:
    try:
        return _store(request).get(media_id)
    except MediaError as exc:
        raise ApiError("MEDIA_NOT_FOUND", message=str(exc)) from exc


_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)


def _parse_range(header: str, size: int) -> tuple[int, int] | None:
    """解析单段 Range；返回 `(start, end)`，无效返回 None。

    Chromium 的 `<video>` 只发单段 Range；多段请求直接按第一段处理，避免把
    一个 3 GB 的 MKV 整段重新下载。``bytes=-500``（后缀范围）也要支持。
    """
    match = _RANGE_RE.match((header or "").strip())
    if not match:
        return None
    raw_start, raw_end = match.groups()
    if not raw_start and not raw_end:
        return None
    if not raw_start:
        suffix = int(raw_end)
        if suffix <= 0:
            return None
        start = max(0, size - suffix)
        return start, size - 1
    start = int(raw_start)
    end = int(raw_end) if raw_end else size - 1
    if start >= size or end < start:
        return None
    return start, min(end, size - 1)


def _media_response(path: Path, request: Request):
    """带 Range 的媒体响应。

    Starlette 0.38 的 ``FileResponse`` 还没有 Range 支持（0.39 才加），
    直接返回 200 + 整文件会让 `<video>` 拖进度条时重新下载整段。这里自己
    处理单段 Range：206 + `Content-Range`，只读请求的那一段。
    """
    total = path.stat().st_size
    range_header = request.headers.get("range", "")
    parsed = _parse_range(range_header, total) if range_header else None
    if range_header and parsed is None:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
        )
    if parsed is None:
        return FileResponse(
            path,
            media_type=_guess_media_type(path),
            filename=path.name,
            headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"},
        )

    start, end = parsed
    length = end - start + 1
    chunk_size = 256 * 1024

    def iter_range():
        with open(path, "rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(chunk_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        iter_range(),
        status_code=206,
        media_type=_guess_media_type(path),
        headers={
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Content-Length": str(length),
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=3600",
        },
    )


def _guess_media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    return {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
        ".ts": "video/mp2t",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".opus": "audio/opus",
        ".aac": "audio/aac",
        # 监看画面可以是一张封面图：不补这几项，`<img src="?proxy=1">` 会拿到
        # application/octet-stream 被浏览器当下载处理（图裂）。
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".avif": "image/avif",
        ".gif": "image/gif",
    }.get(suffix, "application/octet-stream")


# 外部导入字幕（import）与本媒体的转写质检队列彻底无关，一律脱离。
# 自动保存草稿（draft）若源自同一影片且当前进程已有同媒体的有效 .qa.json，则允许附着。
_DETACHED_KINDS = {"import"}


def _review_source(session: Session) -> dict:
    return dict(session.review_source or {})


def is_qa_detached(session: Session, media_path: str | None = None) -> bool:
    """判断当前会话的核对表是否与媒体质检队列脱离。

    - ``import``（外部导入字幕）：始终脱离；
    - ``draft``（暂存草稿）：若存在当前进程同媒体的有效 ``.qa.json``（且草稿属于该媒体或
      转写晚于草稿恢复），允许附着，不再因为「先恢复草稿再分章转写」误判脱离。
    """
    source = _review_source(session)
    kind = str(source.get("kind") or "")
    if kind in _DETACHED_KINDS:
        return True
    if kind != "draft":
        return False
    if not media_path:
        return True
    parsed = _parse(load_audit_payload(media_path, project_dir=session.project_dir or None))
    if str(parsed.get("phase") or "idle") != "done" and session.qa_payload:
        parsed = _parse(session.qa_payload)
    if str(parsed.get("phase") or "idle") != "done":
        return True
    media_name = Path(media_path).name
    media_stem = Path(media_path).stem
    qa_media = str(parsed.get("media") or "")
    if qa_media and qa_media != media_name:
        return True
    draft_name = str(source.get("name") or "")
    draft_at = float(source.get("at") or 0.0)
    transcribed_at = float(parsed.get("transcribed_at") or 0.0)
    same_media_draft = bool(media_stem and draft_name.startswith(media_stem))
    if transcribed_at > 0 and transcribed_at >= draft_at - 1.0:
        return False
    if same_media_draft:
        return False
    return True


def _parse(text: str) -> dict:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return json.loads(empty_audit_payload())


def arbitrate_target(settings: dict) -> tuple[str, str, bool]:
    """单句判定实际使用的 base_url / model；任一覆盖字段非空即视为覆盖。

    2026-12-12 从 `routes_ai._arbitrate_target` 搬来：`routes_memory` 也要解析
    「本机 LM Studio 的托管目标」，而红线 P4 禁止路由之间借私有符号。
    返回 `(base_url, model, override)`，与原实现逐字节一致。
    """
    override = bool(
        str(settings.get("ai_arbitrate_base_url") or "").strip()
        or str(settings.get("ai_arbitrate_model") or "").strip()
    )
    base_url = str(
        settings.get("ai_arbitrate_base_url") or settings.get("ai_base_url") or ""
    )
    model = str(settings.get("ai_arbitrate_model") or settings.get("ai_model") or "")
    return base_url, model, override


# 导出进度事件透传的字段白名单（唯一实现，2026-12-13 E1）。
# 新增读数只改这里，不要在 `jobs.py` 里再抄一份——旧实现漏了 `fps` / `total_size`，
# 前端因此只能画整数百分比。
_EXPORT_PROGRESS_KEYS = (
    "out_s",
    "total_s",
    "speed",
    "speed_x",
    "eta_s",
    "avg_speed",
    "fps",
    "avg_fps",
    "total_size",
    "bitrate_kbps",
    "frame",
    "elapsed_s",
    "progress_pct",
    "batch_index",
    "batch_total",
    "current_label",
    "batch_done_s",
    "batch_total_s",
    "target_name",
    "phase_index",
    "phase_total",
    "phase_label",
    "paused",
)


def export_progress_payload(
    ratio: float, percent: int, stage: str, extra: dict | None = None
) -> dict:
    """一条导出进度事件的完整响应体（HandBrake 级读数）。

    `percent` 仍是整数（旧客户端 / CLI / 单测都读它），`progress_pct` 是浮点，
    界面显示小数百分比靠后者。空值不占键，前端按缺省处理。
    """
    payload: dict = {
        "type": "progress",
        "ratio": round(float(ratio), 4),
        "percent": int(percent),
        "stage": str(stage or ""),
        "job_percent": int(percent),
    }
    source = extra or {}
    for key in _EXPORT_PROGRESS_KEYS:
        value = source.get(key)
        if value is None:
            continue
        payload[key] = round(value, 2) if key == "out_s" else value
    return payload


def paused_payload(job, paused: bool) -> dict:
    """暂停 / 恢复的进度事件（`job` 快照让前端一次拿到全部状态）。"""
    return {
        "type": "progress",
        "percent": job.percent,
        "ratio": job.ratio,
        "stage": "已暂停（点「继续」接着编）" if paused else job.stage,
        "paused": bool(paused),
        "job": job.snapshot(),
    }


# 进度文案里的「3/12 条」「[1/2]」——转写 / 导出共用的吞吐口径（2026-12-13 从
# `jobs.py` 搬来：`JobRecord.update_telemetry` 整段是纯计算，不该占单槽任务的行数）。
_PROGRESS_SEG_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*(段|条|批|窗)")
_PASS_PREFIX_RE = re.compile(r"(\[\d+/\d+\])")


def update_job_telemetry(job, ratio: float, stage: str, now: float | None = None) -> None:
    """按阶段内「段/条」滑动窗口推算吞吐速率与剩余时间 ETA（兜底比例法）。

    逐字搬自 `JobRecord.update_telemetry`，行为与数字口径完全一致：
    有 `3/12 条` 这类进度串时用窗口速率，没有时退回「已耗时 × 剩余比例」。
    """
    import time as _time

    ts = float(now if now is not None else _time.time())
    elapsed = max(0.0, ts - job.started_at) if job.started_at else 0.0
    match = _PROGRESS_SEG_RE.search(str(stage or ""))
    if match:
        done = int(match.group(1))
        total = int(match.group(2))
        unit = match.group(3)
        prefix = _PASS_PREFIX_RE.search(str(stage or ""))
        pass_tag = prefix.group(1) if prefix else ""
        key = f"{pass_tag}:{total}:{unit}"
        if key != job._seg_key:
            job._seg_key = key
            job._seg_samples.clear()
            if done >= 0:
                job._seg_samples.append((ts, done))
        elif not job._seg_samples or done > job._seg_samples[-1][1]:
            job._seg_samples.append((ts, done))
        if len(job._seg_samples) >= 2 and total > 0:
            dt = job._seg_samples[-1][0] - job._seg_samples[0][0]
            dd = job._seg_samples[-1][1] - job._seg_samples[0][1]
            if dt > 0.05 and dd > 0:
                rate = dd / dt
                job.rate_label = (
                    f"{rate:.1f} {unit}/秒" if rate >= 0.5 else f"{rate * 60.0:.1f} {unit}/分"
                )
                remaining = max(0, total - done)
                job.eta_s = round(
                    ((remaining + total) if pass_tag == "[1/2]" else remaining) / rate, 1
                )
                return
    if ratio > 0.03 and ratio < 1.0 and elapsed >= 2.0:
        job.eta_s = round(min(36000.0, elapsed * (1.0 - ratio) / ratio), 1)
    elif ratio >= 1.0:
        job.eta_s = 0.0


def offer_queue(queue, event: dict) -> None:
    """非阻塞投递；队列满说明消费端跟不上，丢掉最旧的一条。"""
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        try:
            queue.get_nowait()
            queue.put_nowait(event)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass


_CLAMP_TRIM_RE = re.compile(r"[\.\-—―~～♪♫\"'`]+")


def clean_text_key(text: str) -> str:
    """轻量文本归一：去标点空白 + 片假名转平假名，用于邻句泄露与去重比对。"""
    from core.dual_review import compare_key, fold_kana

    return _CLAMP_TRIM_RE.sub("", fold_kana(compare_key(text, ignore_punct=True)))


def sync_qa_after_range(
    request,
    session,
    start: float,
    end: float,
    *,
    resolution: str = "filled",
    owner_window: tuple[float, float] | None = None,
) -> bool:
    """区间写回（如 rescue --adopt）后同步消项 `coverage`/`missed`/`ensemble`。

    绝不误伤 `dropped`/`suspect`/`nonverbal`；会话处于 detached 状态或无媒体时跳过。
    并行分章态传入 ``owner_window=(win_s, win_e)`` 时，将区间钳制至该章并仅消归属本
    章起止的条目（严防 ``tol=0.15`` 跨章误消）。
    """
    mpath = str(getattr(session, "media_path", "") or "")
    if not mpath and getattr(session, "media_id", ""):
        try:
            mpath = str(request.app.state.media.get(session.media_id).path)
        except Exception:  # noqa: BLE001
            mpath = ""
    if not mpath or is_qa_detached(session, mpath):
        return False
    try:
        from core import qa as qa_core
        from core.audit import load_audit_payload

        s0 = float(start)
        s1 = float(end)
        if owner_window is not None:
            win_s, win_e = float(owner_window[0]), float(owner_window[1])
            s0 = max(s0, win_s)
            s1 = min(s1, win_e)

        with session.lock:
            cur_qa = load_audit_payload(
                mpath, project_dir=session.project_dir or None
            ) or session.qa_payload
            new_qa, synced = qa_core.reconcile_qa_range(
                cur_qa,
                mpath,
                s0,
                s1,
                status="done",
                resolution=resolution,
                cue_count=len(session.review_cues),
                kinds={"coverage", "missed", "ensemble"},
                project_dir=session.project_dir or None,
                owner_window=owner_window,
            )
            if synced > 0:
                session.set_qa_payload(new_qa, bump=True)
                return True
    except Exception:  # noqa: BLE001 - QA 联动绝不阻断写回主流程
        logging.getLogger(__name__).debug("sync_qa_after_range 失败", exc_info=True)
    return False


def garble_state(request, session) -> dict:
    """按 ``(session.id, session.media_key)`` 隔离的乱码豁免状态。

    挂载在 ``request.app.state``，零修改 ``server/sessions.py``；切新片时
    ``media_key`` 变化自动得到空状态。
    """
    with session.lock:
        store = getattr(request.app.state, "_garble_state", None)
        if not isinstance(store, dict):
            store = {}
            request.app.state._garble_state = store
        key = (str(getattr(session, "id", "") or ""), str(getattr(session, "media_key", "") or ""))
        entry = store.get(key)
        if entry is None:
            entry = {
                "edited_ids": set(),
                "rescued_ranges": [],
                "dismissed_ids": set(),
            }
            store[key] = entry
        return entry


def mark_garble_edited(request, session, cue_ids) -> None:
    """记录实质文本改写过的 ``cue.id``（保留会话级编辑追踪）。"""
    ids = [str(cid) for cid in (cue_ids or []) if cid]
    if not ids:
        return
    with session.lock:
        garble_state(request, session)["edited_ids"].update(ids)


def mark_garble_rescued_range(request, session, start: float, end: float) -> None:
    """记录真实写回的急救/补录区间（豁免该区间内乱码 ``error``）。"""
    lo = float(start)
    hi = float(end)
    if hi < lo:
        lo, hi = hi, lo
    with session.lock:
        ranges = garble_state(request, session)["rescued_ranges"]
        pair = (round(lo, 3), round(hi, 3))
        if pair not in ranges:
            ranges.append(pair)
