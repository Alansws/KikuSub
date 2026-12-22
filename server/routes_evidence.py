"""证据接口：给 `kikusub cues / cue` 提供「这一句到底有多响、长什么样、听起来是什么」。

设计口径：

- **只读**。不写会话、不进历史、不改字幕；CLI 拿到的是一份可复核的证据。
- **绝对电平用未归一化 wav**。`load_wav_mono()` 会对轻音频做峰值归一化，
  用它判断「有没有人声」会把 -85 dBFS 的底噪看成 -5，所以这里直接读原始
  16k wav 采样算 RMS。
- **人声电平只在分离缓存已存在时给**。Demucs 很重，不能在一次 `cue` 查询里
  偷偷跑一遍；没有缓存就返回 `vocals_dbfs: null`，让用户先做分离。
"""

from __future__ import annotations

import base64
import io
import json
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from core import audio_cache, audio_metrics, coverage, dual_review, evidence_frames
from core.audit import load_audit_payload
from core.dual_scope import format_clock
from core.handoff import format_clock_precise
from core.paths import ffmpeg_bin
from core.procutil import CommandTimeout, run_command

from .errors import ApiError
from .deps import get_session, media_path, note_actor_activity, resolve_scope
from .security import require_token

router = APIRouter(tags=["evidence"], dependencies=[Depends(require_token)])


def _safe_gap_bounds(lo: float, hi: float, *, pad_s: float = 0.05) -> tuple[float, float]:
    """对字幕空档两端内缩 pad_s（默认 0.05s），给出不侵占前后邻句的精确安全重试边界。"""
    a = float(lo)
    b = float(hi)
    if b - a > 2.0 * pad_s:
        return round(a + pad_s, 3), round(b - pad_s, 3)
    return round(a, 3), round(max(a, b), 3)


def _media_or_409(request: Request, session) -> tuple[str, float]:
    path = media_path(request, session)
    if not path:
        raise ApiError("SESSION_NO_MEDIA")
    if not Path(path).exists():
        raise ApiError("MEDIA_MOVED", message=f"媒体文件已被移走：{path}")
    try:
        raw = audio_cache.ensure_wav(path, loudnorm=False)
    except Exception as exc:  # noqa: BLE001 - ffmpeg 的原始报错太长，给一句人话
        raise ApiError("FFMPEG_FAILED", message=f"取不到音频：{exc}", status=422) from exc
    duration = audio_metrics.wav_duration(raw)
    if duration <= 0:
        raise HTTPException(status_code=422, detail="媒体没有可解码的音轨")
    return path, duration


def _cue_or_404(cues, index: int):
    if index < 1 or index > len(cues):
        raise HTTPException(status_code=404, detail=f"第 {index} 句不存在（共 {len(cues)} 条）")
    return cues[index - 1]


def _vocals_path(media: str, duration: float) -> Path | None:
    candidate = audio_cache.vocals_wav_path(media, start=0.0, end=duration)
    if candidate.exists() and candidate.stat().st_size > 44:
        return candidate
    return None


def _load_coverage_vad():
    """延迟加载 Silero VAD 用于空洞扫描（不放 import 期，且便于单测替身注入）。"""
    from core import vad

    try:
        return vad._load_silero()
    except vad.VadBackendError as exc:
        raise ApiError("MODEL_LOAD_FAILED", message=str(exc), status=503) from exc


@router.get("/api/evidence/gaps")
def evidence_gaps(
    request: Request,
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    min_gap: float = Query(default=2.5, ge=0.2),
    min_run: float = Query(default=0.6, ge=0.1),
    max_items: int = Query(default=200, ge=0),
    use_vocals: bool = Query(default=True),
    per_gap_limit: int = Query(default=0, ge=0),
    min_vad_mean: float = Query(default=coverage.DEFAULT_MIN_LOCAL_VAD_MEAN, ge=0.0, le=1.0),
    min_vad_max: float = Query(default=coverage.DEFAULT_MIN_LOCAL_VAD_MAX, ge=0.0, le=1.0),
    energy_percentile: float = Query(default=coverage.DEFAULT_ENERGY_PERCENTILE, ge=0.0, le=99.0),
    sort: str = Query(default="score", pattern="^(score|time)$"),
    session=Depends(get_session),
) -> dict:
    """可调参全片/区间空洞扫描：补齐现有 QA <8s 间隙与 20 条上限盲区，支持章节/活跃作用域聚焦。"""
    media, duration = _media_or_409(request, session)
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        all_scopes=all_scopes,
    )
    if scope is not None:
        scan_start = max(0.0, float(scope["start"]))
        scan_end = min(duration, float(scope["end"]))
    else:
        scan_start = 0.0
        scan_end = duration
    if scan_start >= duration or scan_end <= scan_start:
        raise HTTPException(
            status_code=422,
            detail=f"扫描区间不合法：{scan_start:.2f}s – {scan_end:.2f}s（片长 {duration:.2f}s）",
        )

    raw_wav = audio_cache.ensure_wav(media, loudnorm=False)
    vocals_wav = _vocals_path(media, duration)
    track = "vocals" if (use_vocals and vocals_wav is not None) else "original"
    scan_wav = vocals_wav if track == "vocals" else raw_wav

    try:
        audio_16k, actual_start = coverage.read_mono_16k_window(
            scan_wav, scan_start, scan_end
        )
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=f"读取音频失败：{exc}") from exc

    vad_model = _load_coverage_vad()
    max_candidates = 16 if (per_gap_limit is None or per_gap_limit != 1) else coverage.DEFAULT_MAX_CANDIDATES_PER_GAP
    spans = coverage.find_coverage_spans(
        audio_16k,
        session.review_cues,
        vad_model,
        time_offset=actual_start,
        min_gap_s=min_gap,
        min_run_s=min_run,
        energy_percentile=energy_percentile,
        max_candidates_per_gap=max_candidates,
        min_local_vad_mean=min_vad_mean,
        min_local_vad_max=min_vad_max,
        max_items=max_items,
        per_gap_limit=per_gap_limit,
        gap_local_threshold=True,
    )

    items = []
    for span in spans:
        s0 = float(span["start"])
        s1 = float(span["end"])
        g0 = float(span.get("gap_start", s0))
        g1 = float(span.get("gap_end", s1))
        safe_s, safe_e = _safe_gap_bounds(g0, g1, pad_s=0.05)
        safe_s_tc = format_clock_precise(safe_s)
        safe_e_tc = format_clock_precise(safe_e)
        items.append(
            {
                **span,
                "range_tc": f"{format_clock(s0)}–{format_clock(s1)}",
                "gap_range_tc": f"{format_clock(g0)}–{format_clock(g1)}",
                "voice_window": {
                    "start": round(s0, 3),
                    "end": round(s1, 3),
                    "start_tc": format_clock_precise(s0),
                    "end_tc": format_clock_precise(s1),
                },
                "gap_window": {
                    "start": round(g0, 3),
                    "end": round(g1, 3),
                    "start_tc": format_clock_precise(g0),
                    "end_tc": format_clock_precise(g1),
                },
                "safe_start": safe_s,
                "safe_end": safe_e,
                "safe_start_tc": safe_s_tc,
                "safe_end_tc": safe_e_tc,
                "safe_range_tc": f"{safe_s_tc}–{safe_e_tc}",
                "raw_dbfs": audio_metrics.segment_dbfs(raw_wav, s0, s1),
                "vocals_dbfs": (
                    audio_metrics.segment_dbfs(vocals_wav, s0, s1)
                    if vocals_wav is not None
                    else None
                ),
            }
        )
    if sort == "time":
        items.sort(key=lambda item: (float(item["start"]), float(item["end"])))

    # 补充两项零正文覆盖盲区提示：
    # 1) large_gaps: 区间内 >=15s 的长字幕空档（即便 Silero 阈值漏掉也能一眼看见）
    # 2) only_b_clusters: 第二轨独有但主轨未覆盖的台词簇（按 <=6s 间隔聚合）
    alt_cues = list(session.alt_review.cues) if session.alt_review else []
    in_cues = sorted(
        [c for c in session.review_cues if float(c.end) > scan_start and float(c.start) < scan_end],
        key=lambda c: (float(c.start), float(c.end)),
    )
    large_gaps: list[dict] = []
    only_b_clusters: list[dict] = []

    if in_cues:
        cursor = scan_start
        boundaries: list[tuple[float, float]] = []
        for c in in_cues:
            cs = max(scan_start, float(c.start))
            ce = min(scan_end, float(c.end))
            if cs - cursor >= 15.0:
                boundaries.append((cursor, cs))
            cursor = max(cursor, ce)
        if scan_end - cursor >= 15.0:
            boundaries.append((cursor, scan_end))
        for g0, g1 in boundaries[:30]:
            b_hits = [b for b in alt_cues if float(b.end) > g0 + 0.1 and float(b.start) < g1 - 0.1]
            safe_s, safe_e = _safe_gap_bounds(g0, g1, pad_s=0.05)
            safe_s_tc = format_clock_precise(safe_s)
            safe_e_tc = format_clock_precise(safe_e)
            gap_tc = f"{format_clock(g0)}–{format_clock(g1)}"
            large_gaps.append(
                {
                    "start": round(g0, 3),
                    "end": round(g1, 3),
                    "gap_start": round(g0, 3),
                    "gap_end": round(g1, 3),
                    "dur": round(g1 - g0, 2),
                    "range_tc": gap_tc,
                    "gap_range_tc": gap_tc,
                    "safe_start": safe_s,
                    "safe_end": safe_e,
                    "safe_start_tc": safe_s_tc,
                    "safe_end_tc": safe_e_tc,
                    "safe_range_tc": f"{safe_s_tc}–{safe_e_tc}",
                    "raw_dbfs": audio_metrics.segment_dbfs(raw_wav, g0, g1),
                    "vocals_dbfs": audio_metrics.segment_dbfs(vocals_wav, g0, g1) if vocals_wav is not None else None,
                    "only_b_count": len(b_hits),
                    "only_b_chars": sum(len(b.text.strip()) for b in b_hits),
                }
            )
        large_gaps.sort(key=lambda g: (g["only_b_count"] > 0, g["dur"]), reverse=True)

    if alt_cues:
        b_uncovered = [
            b
            for b in alt_cues
            if float(b.end) > scan_start
            and float(b.start) < scan_end
            and b.text.strip()
            and not any(float(c.end) > float(b.start) + 0.1 and float(c.start) < float(b.end) - 0.1 for c in in_cues)
        ]
        b_uncovered.sort(key=lambda b: float(b.start))
        clusters: list[list] = []
        for b in b_uncovered:
            if clusters and float(b.start) - float(clusters[-1][-1].end) <= 6.0:
                clusters[-1].append(b)
            else:
                clusters.append([b])
        for cl in clusters:
            c0 = max(scan_start, float(cl[0].start))
            c1 = min(scan_end, float(cl[-1].end))
            b_chars = sum(len(x.text.strip()) for x in cl)
            if len(cl) >= 2 or b_chars >= 6:
                only_b_clusters.append(
                    {
                        "start": round(c0, 3),
                        "end": round(c1, 3),
                        "dur": round(c1 - c0, 2),
                        "range_tc": f"{format_clock(c0)}–{format_clock(c1)}",
                        "b_cue_count": len(cl),
                        "b_char_count": b_chars,
                    }
                )
        only_b_clusters.sort(key=lambda x: (-x["b_cue_count"], -x["b_char_count"]))

    pending_ensemble_count = 0
    try:
        from .payloads import is_qa_detached

        if not is_qa_detached(session, media):
            raw_qa = session.qa_payload or load_audit_payload(
                media, project_dir=getattr(session, "project_dir", None) or None
            )
            qa_data = json.loads(raw_qa) if raw_qa else {}
            qa_statuses = qa_data.get("statuses") or {}
            for qit in qa_data.get("items") or []:
                if str(qit.get("kind") or "") != "ensemble":
                    continue
                qid = str(qit.get("id") or "")
                st_rec = qa_statuses.get(qid)
                if isinstance(st_rec, dict):
                    st = str(st_rec.get("status") or "pending")
                elif isinstance(st_rec, str) and st_rec:
                    st = st_rec
                else:
                    st = str(qit.get("status") or "pending")
                if st != "pending":
                    continue
                qs = float(qit.get("start", 0.0) or 0.0)
                qe = float(qit.get("end", qs) or qs)
                if qe > scan_start and qs < scan_end:
                    pending_ensemble_count += 1
    except Exception:  # noqa: BLE001
        pending_ensemble_count = 0

    recommended_next: str | None = None
    if only_b_clusters and pending_ensemble_count > 0:
        if scope and scope.get("kind") == "chapter" and scope.get("label"):
            recommended_next = f'kikusub qa adopt --chapter "{scope["label"]}" --skip-noisy --json'
        elif scope and scope.get("start_tc") and scope.get("end_tc"):
            recommended_next = (
                f'kikusub qa adopt --from {scope["start_tc"]} --to {scope["end_tc"]} --skip-noisy --json'
            )
        else:
            recommended_next = "kikusub qa adopt --skip-noisy --json"

    request.state.diag_op = "scan_gaps"
    request.state.diag_params = {
        "from": round(scan_start, 1),
        "to": round(scan_end, 1),
        "scope_label": (scope or {}).get("label", ""),
        "min_gap": min_gap,
        "min_run": min_run,
    }
    request.state.diag_metrics = {
        "gap_count": len(items),
        "large_gap_count": len(large_gaps),
        "only_b_cluster_count": len(only_b_clusters),
        "pending_ensemble_count": pending_ensemble_count,
    }

    from_tc = format_clock(scan_start)
    to_tc = format_clock(scan_end)
    note_actor_activity(
        request,
        session,
        f"扫描空洞：VAD {len(items)} 处 / 大空白 {len(large_gaps)} 处 / B 轨 {len(only_b_clusters)} 处",
        category="scan",
        stage="scan",
        scope_label=(scope or {}).get("label", ""),
        delta=f"{len(items) + len(large_gaps)} 处",
        focus_time=scan_start,
    )

    return {
        "from": round(scan_start, 3),
        "to": round(scan_end, 3),
        "from_tc": from_tc,
        "to_tc": to_tc,
        "range_tc": f"{from_tc}–{to_tc}",
        "duration": round(duration, 3),
        "scope": scope,
        "track": track,
        "vocals_cached": vocals_wav is not None,
        "params": {
            "min_gap": min_gap,
            "min_run": min_run,
            "max_items": max_items,
            "per_gap_limit": per_gap_limit,
            "use_vocals": use_vocals,
            "sort": sort,
        },
        "summary": {
            "vad_gaps": len(items),
            "large_gaps": len(large_gaps),
            "only_b_clusters": len(only_b_clusters),
            "pending_ensemble": pending_ensemble_count,
        },
        "pending_ensemble_count": pending_ensemble_count,
        "recommended_next": recommended_next,
        "count": len(items),
        "items": items,
        "large_gaps": large_gaps,
        "only_b_clusters": only_b_clusters[:50],
    }


def _items(request: Request, session, *, start: int, end: int) -> dict:
    media, duration = _media_or_409(request, session)
    cues = session.review_cues
    if not cues:
        raise ApiError("SESSION_NO_CUES")
    first = max(1, int(start))
    last = min(len(cues), int(end))
    if first > last:
        raise HTTPException(status_code=422, detail=f"范围不合法：第 {first}–{last} 条")

    raw = audio_cache.ensure_wav(media, loudnorm=False)
    vocals = _vocals_path(media, duration)
    items = []
    for position in range(first, last + 1):
        cue = cues[position - 1]
        items.append(
            {
                "i": position,
                "start": round(cue.start, 3),
                "end": round(cue.end, 3),
                "text": cue.text,
                "raw_dbfs": audio_metrics.segment_dbfs(raw, cue.start, cue.end),
                "vocals_dbfs": (
                    audio_metrics.segment_dbfs(vocals, cue.start, cue.end)
                    if vocals is not None
                    else None
                ),
            }
        )
    return {
        "from": first,
        "to": last,
        "total": len(cues),
        "vocals_cached": vocals is not None,
        "items": items,
    }


@router.get("/api/evidence/cues")
def evidence_cues(
    request: Request,
    start: int = Query(default=1, ge=1),
    end: int | None = Query(default=None, ge=1),
    session=Depends(get_session),
) -> dict:
    """批量电平证据；`end` 缺省 = 最后一条。"""
    total = len(session.review_cues)
    return _items(request, session, start=start, end=end or total)


@router.get("/api/evidence/cues/{index}")
def evidence_cue(
    index: int,
    request: Request,
    with_b: bool = Query(default=False, alias="with_b"),
    session=Depends(get_session),
) -> dict:
    """单句证据：电平 + 可选第二版对照文本。"""
    _cue_or_404(session.review_cues, index)
    payload = _items(request, session, start=index, end=index)
    item = payload["items"][0]
    item["vocals_cached"] = payload["vocals_cached"]
    b_text = None
    alt = session.alt_review
    if with_b and alt is not None and alt.cues:
        review = dual_review.build_review(session.review_cues, alt.cues)
        for row in review["rows"]:
            if (index - 1) in row.get("a_indices", []):
                b_text = {
                    "text": row.get("b_text") or "",
                    "kind": row.get("kind"),
                    "ratio": row.get("ratio"),
                }
                break
    item["b"] = b_text
    return item


def _frame_bytes(media: str, at: float) -> bytes:
    with tempfile.TemporaryDirectory(prefix="kikusub-evidence-") as tmp:
        out = Path(tmp) / "frame.jpg"
        cmd = [
            ffmpeg_bin(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, at):.3f}",
            "-i",
            media,
            "-frames:v",
            "1",
            "-q:v",
            "3",
            "-y",
            str(out),
        ]
        try:
            result = run_command(cmd, timeout=45)
        except CommandTimeout as exc:
            raise HTTPException(status_code=504, detail="截帧超时") from exc
        if result.returncode != 0 or not out.exists():
            detail = (result.stderr or "").strip().splitlines()
            raise HTTPException(
                status_code=422,
                detail=f"截帧失败：{detail[-1] if detail else 'ffmpeg 没有产出图片'}",
            )
        return out.read_bytes()


@router.get("/api/evidence/cues/{index}/frame")
def evidence_frame(index: int, request: Request, session=Depends(get_session)) -> Response:
    """该句中点的一帧 JPEG（与界面里看到的是同一部片源）。"""
    media, _duration = _media_or_409(request, session)
    cue = _cue_or_404(session.review_cues, index)
    at = (float(cue.start) + float(cue.end)) / 2.0
    return Response(
        content=_frame_bytes(media, at),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


def _wav_slice(path: Path, start: float, end: float) -> bytes:
    import soundfile as sf

    try:
        with sf.SoundFile(str(path)) as handle:
            rate = int(handle.samplerate or 0)
            lo = max(0, int(round(start * rate)))
            hi = min(int(handle.frames), int(round(end * rate)))
            if hi <= lo:
                return b""
            handle.seek(lo)
            chunk = handle.read(hi - lo, dtype="float32", always_2d=True)
            samplerate = rate
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=f"读取音频失败：{exc}") from exc
    buffer = io.BytesIO()
    sf.write(buffer, chunk, samplerate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


@router.get("/api/evidence/cues/{index}/audio")
def evidence_audio(
    index: int,
    request: Request,
    track: str = Query(default="original", pattern="^(original|vocals)$"),
    session=Depends(get_session),
) -> Response:
    """该句的 wav 片段；`track=vocals` 只在分离缓存已存在时可用。"""
    media, duration = _media_or_409(request, session)
    cue = _cue_or_404(session.review_cues, index)
    if track == "vocals":
        vocals = _vocals_path(media, duration)
        if vocals is None:
            raise HTTPException(
                status_code=409,
                detail="这部片还没有分离人声缓存：先在核对台对这一段做一次人声分离",
            )
        data = _wav_slice(vocals, cue.start, cue.end)
    else:
        try:
            wav = audio_cache.ensure_wav(
                media, loudnorm=False, start=cue.start, end=cue.end
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"切片失败：{exc}") from exc
        data = Path(wav).read_bytes()
    if not data:
        raise HTTPException(status_code=422, detail="这段没有可导出的音频")
    return Response(
        content=data,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


def _resolve_range(
    from_s: float,
    to_s: float,
    duration: float,
    *,
    max_span: float = 600.0,
) -> tuple[float, float]:
    s0 = float(from_s)
    s1 = min(float(to_s), float(duration))
    if s0 < 0 or s0 >= duration or s1 <= s0:
        raise HTTPException(
            status_code=422,
            detail=f"时间窗不合法：{s0:.2f}s – {to_s:.2f}s（片长 {duration:.2f}s）",
        )
    if s1 - s0 > max_span:
        raise HTTPException(
            status_code=422,
            detail=f"单次探查时间窗不能超过 {int(max_span)} 秒（当前 {s1 - s0:.1f} 秒）",
        )
    return s0, s1


@router.get("/api/evidence/range/metrics")
def evidence_range_metrics(
    request: Request,
    from_s: float = Query(..., alias="from", ge=0.0),
    to_s: float = Query(..., alias="to", gt=0.0),
    step: float = Query(default=0.25, ge=0.05, le=10.0),
    bins: int | None = Query(default=None, ge=8, le=512),
    session=Depends(get_session),
) -> dict:
    """任意时间窗的逐格 RMS dBFS（raw + vocals）、波形 peaks 摘要与区间内已有字幕。"""
    media, duration = _media_or_409(request, session)
    s0, s1 = _resolve_range(from_s, to_s, duration)

    raw_wav = audio_cache.ensure_wav(media, loudnorm=False)
    vocals_wav = _vocals_path(media, duration)

    raw_bins = audio_metrics.window_step_dbfs(raw_wav, s0, s1, step=step)
    vocals_bins = (
        audio_metrics.window_step_dbfs(vocals_wav, s0, s1, step=step)
        if vocals_wav is not None
        else []
    )
    merged_bins = []
    for idx, item in enumerate(raw_bins):
        v_dbfs = (
            vocals_bins[idx]["dbfs"]
            if idx < len(vocals_bins)
            else None
        )
        merged_bins.append(
            {
                "start": item["start"],
                "end": item["end"],
                "raw_dbfs": item["dbfs"],
                "vocals_dbfs": v_dbfs,
            }
        )

    peak_bins = bins if bins is not None else min(240, max(16, len(merged_bins) * 2))
    _dur, peak_values = audio_cache.peaks_window(raw_wav, s0, s1, peak_bins)
    peak_max = round(max(peak_values, default=0.0), 3)
    peak_mean = round(
        (sum(peak_values) / len(peak_values)) if peak_values else 0.0,
        3,
    )

    overlapping_indices: list[int] = []
    overlapping_cues: list[dict] = []
    for pos, cue in enumerate(session.review_cues, start=1):
        if float(cue.end) > s0 and float(cue.start) < s1:
            overlapping_indices.append(pos)
            overlapping_cues.append(
                {
                    "i": pos,
                    "start": round(float(cue.start), 3),
                    "end": round(float(cue.end), 3),
                    "text": cue.text,
                }
            )

    return {
        "from": round(s0, 3),
        "to": round(s1, 3),
        "duration": round(duration, 3),
        "step": round(float(step), 3),
        "vocals_cached": vocals_wav is not None,
        "raw_dbfs": audio_metrics.segment_dbfs(raw_wav, s0, s1),
        "vocals_dbfs": (
            audio_metrics.segment_dbfs(vocals_wav, s0, s1)
            if vocals_wav is not None
            else None
        ),
        "bins": merged_bins,
        "peaks": {
            "bins": len(peak_values),
            "max": peak_max,
            "mean": peak_mean,
            "values": peak_values,
        },
        "cue_indices": overlapping_indices,
        "cues": overlapping_cues,
    }


@router.get("/api/evidence/range/frames")
def evidence_range_frames(
    request: Request,
    from_s: float = Query(..., alias="from", ge=0.0),
    to_s: float = Query(..., alias="to", gt=0.0),
    count: int = Query(default=4, ge=1, le=16),
    grid: int = Query(default=1, ge=0, le=1),
    max_width: int = Query(default=960, ge=160, le=1920),
    session=Depends(get_session),
) -> Response:
    """任意时间窗均匀抽帧：`grid=1` 返回带时间戳水印的接触网格图 JPEG；`grid=0` 返回单帧列表 JSON。"""
    media, duration = _media_or_409(request, session)
    s0, s1 = _resolve_range(from_s, to_s, duration)

    try:
        timestamps, (cols, rows), jpegs = evidence_frames.extract_range_frames(
            media,
            start=s0,
            end=s1,
            count=count,
            grid=bool(grid),
            max_width=max_width,
            duration=duration,
        )
    except evidence_frames.FrameExtractTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except evidence_frames.FrameExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if grid:
        return Response(
            content=jpegs[0],
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-store",
                "X-Kikusub-Timestamps": ",".join(f"{t:.3f}" for t in timestamps),
                "X-Kikusub-Grid": f"{cols}x{rows}",
            },
        )
    return JSONResponse(
        content={
            "from": round(s0, 3),
            "to": round(s1, 3),
            "count": len(jpegs),
            "grid": False,
            "frames": [
                {
                    "i": idx,
                    "at": ts,
                    "jpeg_base64": base64.b64encode(raw).decode("ascii"),
                }
                for idx, (ts, raw) in enumerate(zip(timestamps, jpegs), start=1)
            ],
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/evidence/range/audio")
def evidence_range_audio(
    request: Request,
    from_s: float = Query(..., alias="from", ge=0.0),
    to_s: float = Query(..., alias="to", gt=0.0),
    track: str = Query(default="original", pattern="^(original|vocals)$"),
    session=Depends(get_session),
) -> Response:
    """导出任意时间窗 WAV 切片；`track=vocals` 依赖已存在的人声分离缓存。"""
    media, duration = _media_or_409(request, session)
    s0, s1 = _resolve_range(from_s, to_s, duration)

    if track == "vocals":
        vocals = _vocals_path(media, duration)
        if vocals is None:
            raise HTTPException(
                status_code=409,
                detail="这部片还没有分离人声缓存：先在核对台对这一段做一次人声分离",
            )
        data = _wav_slice(vocals, s0, s1)
    else:
        raw_wav = audio_cache.ensure_wav(media, loudnorm=False)
        data = _wav_slice(raw_wav, s0, s1)

    if not data:
        raise HTTPException(status_code=422, detail="这段没有可导出的音频")
    return Response(
        content=data,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )
