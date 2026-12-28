"""任务路由：创建 / 查询 / 取消，以及 WebSocket 进度流。

WS 鉴权同样走 `?token=`：浏览器的 `WebSocket` 构造函数不接受自定义请求头，
这是唯一可行的方式（和 `/media/*` 同理）。

事件帧格式：

```json
{"type": "snapshot",  "job": {...}}                       // 连上先发
{"type": "progress",  "ratio": 0.42, "percent": 42, "stage": "正在识别第 154/283 段"}
{"type": "done",      "job": {...}}                       // job.result 里是完整结果
{"type": "error",     "message": "…", "job": {...}}
{"type": "cancelled", "message": "…", "job": {...}}
```
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, field_validator

from core.dual_scope import format_clock
from core.jobs import VALID_SLOTS

from .deps import get_session, note_actor_activity, request_actor
from .errors import ApiError
from .jobs import TERMINAL_EVENTS, JobConflict, JobManager, JobNotFound
from .security import require_token, token_ok, ws_origin_ok
from .routes_ai_local import active_local_batch
from .sessions import Session

router = APIRouter(tags=["jobs"])


class CompareRange(BaseModel):
    """一条要复核的字幕：时间窗 + 两侧邻句边界（服务端据此夹窗口）。"""

    index: int | None = None
    start: float
    end: float
    prev_end: float | None = None
    next_start: float | None = None


class TranscribeJobRequest(BaseModel):
    media_id: str
    # transcribe=转写；proxy=压制 480p 监看代理；compare=用另一个引擎把窗口重听一遍
    kind: str = Field(default="transcribe", pattern="^(transcribe|proxy|compare|dual)$")
    # 合法值来自 `core.engines` 注册表（见下方 validator）：不要在这里写死引擎名，
    # 否则新增引擎会在请求层被 422 掉，而 pipeline/设置页都是正常的。
    engine: str = "whisper"
    # kind=dual 时的副引擎；主/副必须同语种、不同引擎、且属于 Whisper/Qwen 日语族。
    secondary_engine: str = ""
    # 副引擎的独立参数；空表示全用该引擎默认值。
    secondary_params: dict = Field(default_factory=dict)
    output_format: str = Field(default="SRT", pattern="^(SRT|VTT|TXT)$")
    save_beside: bool = False
    start: float | None = None
    end: float | None = None
    keep_absolute_timeline: bool = True
    # 结果如何进入核对台：整片覆盖 / 合并追加 / 只替换该区间（局部重转）/ 试探不落盘
    apply: str = Field(default="replace", pattern="^(replace|append|replace_range|dry_run)$")
    # 短选区轻声兜底开关：None 表示按旧语义（短选区 replace_range 默认开，正式转写默认关）；
    # 显式传 True/False 时以调用方为准（支持 dry_run 试探开轻声兜底）。
    short_clip_fallback: bool | None = None
    # 是否写质检队列：None 表示自动（整片/追加/dual 为 True；单引擎短选区 replace_range 为 False；
    # 正式分章单引擎 replace_range 由调用方显式传 True）。
    write_audit: bool | None = None
    # 是否向 outputs/ 落盘独立字幕文件与 .missed.json：None 表示自动（dry_run 与短选区 retry 为 False，
    # 正式整片/分章转写为 True；显式传 True/False 时以调用方为准）。
    persist_files: bool | None = None
    # 外部 CLI / Agent 写入时可附带的自定义历史检查点标签（仍保持原子一步撤销）。
    checkpoint_label: str | None = None
    # 短选区单趟门控：推理后先经 _clamp_fresh_to_kept + assess_retry_cues 判定，
    # 不通过则自动退化为 dry_run 返回 rejected_reason，彻底消除 dry_run + apply 双次推理。
    reject_noisy: bool = False
    reject_weak: bool = False
    drop_noisy_cues: bool = False
    # 引擎参数直接透传给 dataclass；字段名以 WhisperVadConfig / QwenCtcConfig 为准
    params: dict = Field(default_factory=dict)
    # kind=compare 时用它；每条一个字幕窗口，最多 core.second_opinion.MAX_WINDOWS 条
    ranges: list[CompareRange] = Field(default_factory=list)
    # 整片转写且核对台非空时：true = 写进「双引擎复核」第二列，不覆盖核对台。
    # 是否真的走第二列由服务端按「核对台非空 + apply=replace」再判一次。
    alt_review: bool = False
    # 强 BGM / 歌曲：先对本次转写范围做 Demucs 人声分离（整片 = 0..总时长）。
    # 分离结果缓存在 audio_cache，换引擎重转直接复用。
    separate_vocals: bool = False
    # 分离人声的用途：vad_only（默认）= 只用干净人声切分，识别仍听原声；
    # to_asr = 分离人声直接送识别（旧行为，人声被彻底盖死时才用）。
    separate_mode: str = Field(default="vad_only", pattern="^(vad_only|to_asr)$")
    # 音频急救（2026-12-09）：从原始立体声取音生成 4 条候选轨，**只生成不写字幕**。
    # 只对「有明确起止时间的选区」生效；整片（start=None）即使误传也忽略。
    # 结果进 `job.result.rescue`，用户点「采纳」才走 `/api/cues/apply-range` 写入。
    audio_rescue: bool = False

    @field_validator("engine", "secondary_engine")
    @classmethod
    def _known_engine(cls, value: str) -> str:
        from core import engines

        if value and value not in engines.KEYS:
            raise ValueError(
                f"未知的识别引擎：{value}（可选：{', '.join(engines.KEYS)}）"
            )
        return value


def _manager(request: Request) -> JobManager:
    return request.app.state.jobs


def _expand_param_aliases(engine_key: str, values: dict) -> dict:
    """支持无前缀短键（如 `threshold` / `vad_backend`）映射到 `core.params` 规范键。

    别名表在 `core.params.ALIASES`（`threshold` → `vad_threshold` 这种键名不同的
    不能靠「加前缀」猜）；这里只负责把短键补齐成规范键，**不删**原短键。
    """
    from core import params as param_specs

    expanded = dict(values or {})
    for key, raw in list(expanded.items()):
        if "." in key:
            continue
        canonical = param_specs.canonical_key(engine_key, key)
        if canonical in param_specs.BY_KEY and canonical not in expanded:
            expanded[canonical] = raw
    return expanded


def _reject_unknown_params(engine_key: str, values: dict) -> None:
    """未知参数键 → 422。

    以前 `core.params.normalize()` 静默丢弃它们：`--param qwen.vad_threshhold=0.5`
    拼错一个字母，整片就用默认值跑完，没有任何提示。校验只放在入口，`normalize()`
    仍保持「兼容读取」语义（旧 preset 里的历史键不能报错）。
    """
    from core import params as param_specs

    unknown = param_specs.unknown_keys(engine_key, values)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=(
                f"未知参数键（{engine_key}）：{', '.join(unknown)}。"
                "这些键会被忽略、按默认值跑完，请检查拼写；可用键见 GET /api/params。"
            ),
        )


def _engine_config(engine_key: str, family: str, values: dict):
    """按引擎族构造配置 dataclass。转写与复核共用这一份，避免两处默认值分裂。"""
    # 延迟导入：core.pipeline 会拉起 torch（约 7 s），只有真的要跑片时才付这个代价
    from core import params as param_specs
    from core.qwen_ctc import QwenCtcConfig
    from core.sherpa_asr import SherpaAsrConfig
    from core.transcribe import build_whisper_config

    resolved = _expand_param_aliases(engine_key, values)
    try:
        if family == "qwen":
            return QwenCtcConfig(**param_specs.config_kwargs("qwen", resolved))
        if family == "sherpa":
            return SherpaAsrConfig(**param_specs.config_kwargs(engine_key, resolved))
        return build_whisper_config(**param_specs.config_kwargs("whisper", resolved))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"引擎参数不合法：{exc}") from exc


def _compare_windows(payload: TranscribeJobRequest) -> list[dict]:
    from core.second_opinion import MAX_WINDOWS, clamp_window

    if not payload.ranges:
        raise HTTPException(status_code=422, detail="复核需要至少一条字幕区间")
    if len(payload.ranges) > MAX_WINDOWS:
        raise HTTPException(
            status_code=422, detail=f"一次最多复核 {MAX_WINDOWS} 条（收到 {len(payload.ranges)} 条）"
        )
    windows: list[dict] = []
    for item in payload.ranges:
        if item.end <= item.start:
            raise HTTPException(status_code=422, detail="字幕区间的结束必须大于开始")
        lo, hi = clamp_window(
            item.start, item.end, prev_end=item.prev_end, next_start=item.next_start
        )
        windows.append(
            {
                "index": item.index if item.index is not None else len(windows),
                "start": lo,
                "end": hi,
            }
        )
    return windows


def _validate_dual(payload: TranscribeJobRequest) -> None:
    """双引擎只允许同语种、不同引擎的日语 Whisper/Qwen 组合。"""
    from core import engines as engine_registry
    from core import memory

    blocked = memory.dual_memory_error()
    if blocked:
        raise HTTPException(status_code=422, detail=blocked)
    secondary = str(payload.secondary_engine or "").strip()
    if not secondary:
        raise HTTPException(status_code=422, detail="双引擎协同需要选择副引擎")
    if secondary == payload.engine:
        raise HTTPException(status_code=422, detail="主引擎与副引擎不能是同一个")
    try:
        primary_spec = engine_registry.get(payload.engine)
        secondary_spec = engine_registry.get(secondary)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for spec in (primary_spec, secondary_spec):
        if spec.family not in {"whisper", "qwen"} or "日语" not in spec.languages:
            raise HTTPException(
                status_code=422,
                detail=(
                    "双引擎顺序协同目前只支持日语 Whisper / Qwen3-ASR；"
                    f"{spec.label} 不参与该组合"
                ),
            )


def _rescue_enabled(payload: TranscribeJobRequest) -> bool:
    """急救只在「dry_run + 有起点的选区」下生效。

    为什么必须钉死在 dry_run：急救的语义是**只生成候选、不写字幕**（方案 §1）。
    允许 `replace_range` + 急救会让「勾了开关」变成「静默覆盖现有字幕」，
    那正是这套设计要避免的。整片（`start is None`）即使误传也忽略。
    """
    return bool(
        payload.audio_rescue
        and payload.apply == "dry_run"
        and payload.start is not None
    )


def _rescue_cues(session, payload: TranscribeJobRequest) -> list:
    """急救切窗用的现有稿字幕（只读）：选区时间上真正重叠的那些条目。

    候选条按「该轨的全部文本（多条时按换行列出）」展示，所以窗口边界要跟现有稿
    对齐，采纳时写进区间的条数才和用户框选的句数一致（方案 §4）。
    会话/区间缺失时返回空列表，`plan_windows` 会退回整段一个窗口。
    """
    if session is None or payload.start is None:
        return []
    try:
        cues = list(getattr(session, "review_cues", None) or [])
    except Exception:  # noqa: BLE001 - 只读辅助，读不到就退回整段
        return []
    lo = float(payload.start)
    hi = float(payload.end) if payload.end is not None else float("inf")
    # 与 `server/jobs._range_replaces_cue` 同口径的「中等重叠」：中点落在区间内，
    # 或者重叠超过一半。只在边缘蹭到的邻句不该成为候选条里的一行。
    hits = []
    for cue in cues:
        try:
            cue_start = float(cue.start)
            cue_end = float(cue.end)
        except (TypeError, ValueError):
            continue
        overlap = min(cue_end, hi) - max(cue_start, lo)
        if overlap <= 0:
            continue
        duration = max(0.001, cue_end - cue_start)
        midpoint = (cue_start + cue_end) / 2.0
        if overlap / duration >= 0.5 or lo <= midpoint <= hi:
            hits.append(cue)
    return hits[:24]


def _build_request(
    request: Request,
    payload: TranscribeJobRequest,
    *,
    engine_key: str | None = None,
    values: dict | None = None,
    write_audit: bool | None = None,
    session=None,
):
    # 延迟导入：core.pipeline 会拉起 torch（约 7 s），只有真的要转写时才付这个代价
    from core import engines as engine_registry
    from core import params as param_specs
    from core import pipeline
    from core import settings as settings_store

    engine_key = str(engine_key or payload.engine)
    values = _expand_param_aliases(engine_key, dict(payload.params if values is None else values))
    _reject_unknown_params(engine_key, values)

    try:
        info = request.app.state.media.get(payload.media_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if payload.start is not None and payload.start < 0:
        raise HTTPException(status_code=422, detail="起始时间不能为负")
    if payload.start is not None and payload.end is not None and payload.end <= payload.start:
        raise HTTPException(status_code=422, detail="结束时间必须大于起始时间")
    # 参数键用 core.params 的规格键（whisper.vad_threshold 这种），
    # 与预设文件里的键天然一致；缺失补默认、越界夹紧都由 normalize 负责。
    try:
        family = engine_registry.family_of(engine_key)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    config = _engine_config(engine_key, family, values)
    if family == "qwen":
        whisper_config, qwen_config, sherpa_config = None, config, None
    elif family == "sherpa":
        whisper_config, qwen_config, sherpa_config = None, None, config
    else:
        whisper_config, qwen_config, sherpa_config = config, None, None

    extra = param_specs.passthrough_kwargs(engine_key, values)

    # 设置里的「导出文件夹」在每次任务开始时读取：用户在设置页改完之后，
    # 下一次点「开始转写」立即生效，不需要重启 sidecar。
    current_settings = settings_store.load_settings(
        Path(getattr(request.app.state, "settings_path", settings_store.SETTINGS_PATH))
    )
    export_dir = settings_store.resolve_export_dir(
        current_settings,
        Path(request.app.state.config.output_dir),
    )

    if write_audit is not None:
        effective_write_audit = bool(write_audit)
    elif payload.apply == "dry_run":
        effective_write_audit = False
    elif payload.write_audit is not None:
        effective_write_audit = bool(payload.write_audit)
    elif payload.kind == "dual":
        effective_write_audit = True
    else:
        effective_write_audit = payload.apply not in {"replace_range", "dry_run"}

    if payload.apply == "dry_run":
        effective_persist_files = False
    elif payload.persist_files is not None:
        effective_persist_files = bool(payload.persist_files)
    elif payload.kind == "dual":
        effective_persist_files = True
    elif payload.apply == "replace_range" and not effective_write_audit:
        effective_persist_files = False
    else:
        effective_persist_files = True

    return pipeline.TranscribeRequest(
        media_path=info.path,
        media_id=payload.media_id,
        engine_key=engine_key,
        output_format=payload.output_format,
        save_beside=payload.save_beside,
        export_dir=export_dir,
        project_dir=str(getattr(session, "project_dir", "") or ""),
        start_s=payload.start,
        end_s=payload.end,
        media_duration_s=float(info.duration or 0.0),
        keep_absolute_timeline=payload.keep_absolute_timeline,
        whisper_config=whisper_config,
        qwen_config=qwen_config,
        sherpa_config=sherpa_config,
        no_repeat_ngram_size=int(extra.get("no_repeat_ngram_size", 5)),
        repetition_penalty=float(extra.get("repetition_penalty", 1.15)),
        use_alignment=bool(extra.get("use_alignment", True)),
        separate_vocals=payload.separate_vocals,
        separate_mode=payload.separate_mode,
        write_audit=effective_write_audit,
        merge_audit_range=bool(
            effective_write_audit
            and payload.apply == "replace_range"
            and payload.start is not None
        ),
        persist_files=effective_persist_files,
        # 短选区轻声兜底只给核对台的人工短选区或显式请求（如 dry_run 试探开启）。
        # 未显式指定时，短选区 replace_range 默认 True，正式分章/整片/追加保持 False。
        short_clip_fallback=(
            bool(payload.short_clip_fallback)
            if payload.short_clip_fallback is not None
            else (payload.apply == "replace_range" and not effective_write_audit)
        ),
        dry_run=payload.apply == "dry_run",
        # 音频急救：只对选区生效，且必须配 dry_run（只生成候选、绝不写字幕）。
        # 非选区 / 非 dry_run 时一律置 False，请求层下面的 grep 会解释为什么。
        audio_rescue=_rescue_enabled(payload),
        rescue_cues=_rescue_cues(session, payload),
        param_values=dict(values),
    )


def _job_activity_label(payload: TranscribeJobRequest) -> str:
    """提交任务时写进 Agent 时间线的一句话（零台词正文）。"""
    if str(payload.checkpoint_label or "").strip():
        return str(payload.checkpoint_label).strip()[:120]
    span = ""
    if payload.start is not None or payload.end is not None:
        start_tc = format_clock(payload.start or 0.0)
        end_tc = format_clock(payload.end) if payload.end is not None else "片尾"
        span = f" {start_tc}–{end_tc}"
    kind_label = {"dual": "双引擎转写", "proxy": "代理转写"}.get(payload.kind, "转写")
    if payload.apply == "replace_range":
        return f"区间重识{span}"
    if payload.apply == "append":
        return f"{kind_label}追加{span}"
    return f"{kind_label}覆盖{span}"


@router.post("/api/jobs", dependencies=[Depends(require_token)], status_code=201)
async def create_job(
    payload: TranscribeJobRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    manager = _manager(request)
    loop = asyncio.get_running_loop()

    # 「替换选区」是区间语义：没有起点时 `_apply_cues` 会落进最后的 else 分支，
    # 把整张表换成这一次的结果（用户看到的就是"全片字幕只剩这一段"）。
    # 请求层直接拦掉，不允许这种静默降级成整片覆盖。
    if (
        payload.kind in {"transcribe", "dual"}
        and payload.apply in {"replace_range", "dry_run"}
        and payload.start is None
    ):
        detail = (
            "「试探重识」需要填写起始时间"
            if payload.apply == "dry_run"
            else "「替换选区」需要填写起始时间；整片转写请选「覆盖」"
        )
        raise HTTPException(status_code=422, detail=detail)

    # 音频急救只接受「dry_run + 显式选区」：它的语义是**只生成候选、绝不写字幕**。
    # 允许 replace_range + 急救会让「勾了开关」变成「静默覆盖现有字幕」，
    # 那正是这套设计要避免的（方案 §1「生成与写入彻底分离」）。
    if payload.audio_rescue and payload.apply != "dry_run":
        raise HTTPException(
            status_code=422,
            detail="音频急救只生成候选、不写字幕：请用 apply=\"dry_run\" 提交，"
            "试听后再调 /api/cues/apply-range 采纳",
        )
    if payload.audio_rescue and payload.kind not in {"transcribe"}:
        raise HTTPException(
            status_code=422,
            detail="音频急救只支持单引擎转写任务（不支持双引擎 / 复核 / 代理）",
        )

    # 会话与媒体显式绑定：`/api/qa` 按媒体落盘，抢在转写前绑好，
    # 任务完成时才能把结果写回同一个会话。dry_run 与 compare 绝不改写会话状态。
    if payload.kind != "compare" and payload.apply != "dry_run":
        # 复核与试探不改会话里的字幕，也就不应该把会话的「当前媒体」绑到这次请求上。
        session.media_id = payload.media_id

    actor = request_actor(request)

    try:
        if payload.kind == "dual":
            if payload.apply in {"append", "dry_run"}:
                raise HTTPException(
                    status_code=422,
                    detail="双引擎协同只支持整片覆盖或替换区间，不支持追加或试探模式",
                )
            _validate_dual(payload)
            primary_request = _build_request(request, payload, session=session)
            secondary_request = _build_request(
                request,
                payload,
                engine_key=payload.secondary_engine,
                values=payload.secondary_params,
                write_audit=False,
                session=session,
            )
            secondary_request.alt_review = True
            secondary_request.alt_review_range = payload.apply == "replace_range"
            is_partial_slice = (
                payload.start is not None
                or payload.end is not None
                or payload.apply in {"replace_range", "dry_run"}
                or bool(payload.audio_rescue)
            )
            job = manager.start_dual(
                primary_request,
                secondary_request,
                session=session,
                apply=payload.apply,
                session_id=session.id,
                loop=loop,
                actor=actor,
                silent_finish=is_partial_slice,
            )
        elif payload.kind == "compare":
            from core import engines as engine_registry

            try:
                info = request.app.state.media.get(payload.media_id)
            except Exception as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            spec = engine_registry.get(payload.engine)
            if not spec.reviewable:
                # 能力只看注册表（`core.engines.EngineSpec.reviewable`），
                # 不在路由里再维护一份引擎 key 白名单（红线 #12）。
                choices = " / ".join(
                    item.key for item in engine_registry.ENGINES if item.reviewable
                )
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"{spec.label} 不支持窗口复核：它没有把一段音频直接转成文本的入口。"
                        f"可选引擎：{choices}"
                    ),
                )
            family = engine_registry.family_of(payload.engine)
            values = dict(payload.params or {})
            _reject_unknown_params(payload.engine, values)
            config = _engine_config(payload.engine, family, values)
            job = manager.start_compare(
                info.path,
                payload.engine,
                config,
                _compare_windows(payload),
                media_id=info.id,
                session_id=session.id,
                loop=loop,
                separate_vocals=bool(payload.separate_vocals),
            )
        elif payload.kind == "proxy":
            try:
                info = request.app.state.media.get(payload.media_id)
            except Exception as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            job = manager.start_proxy(
                info.path,
                media_id=info.id,
                session_id=session.id,
                loop=loop,
            )
        else:
            transcribe_request = _build_request(request, payload, session=session)
            # 第二版不再限定整片：`set_alt_review(replace_range=…)` 会按区间合并
            # （逐章转录的核心路径），`alt_review_range` 决定整列替换还是只换该段。
            # 追加与第二版互斥：B 是一份独立的整表，无法按时间合并进来。
            if payload.alt_review and payload.apply in {"append", "dry_run"}:
                raise HTTPException(
                    status_code=422,
                    detail="第二版不支持「追加」或试探模式：请选覆盖或替换选区",
                )
            # 主稿为空时不允许走第二版——否则会被静默降级成写核对台。
            if payload.alt_review and not session.review_cues:
                raise HTTPException(
                    status_code=422,
                    detail="还没有主稿：第二版是对照稿，先转一版主稿再来",
                )
            transcribe_request.alt_review = bool(
                payload.alt_review and payload.apply in {"replace", "replace_range"}
            )
            transcribe_request.alt_review_range = bool(
                transcribe_request.alt_review and payload.apply == "replace_range"
            )
            is_partial_slice = (
                payload.start is not None
                or payload.end is not None
                or payload.apply in {"replace_range", "dry_run"}
                or bool(payload.audio_rescue)
            )
            job = manager.start_transcribe(
                transcribe_request,
                session=session,
                apply=payload.apply,
                session_id=session.id,
                loop=loop,
                checkpoint_label=payload.checkpoint_label,
                actor=actor,
                reject_noisy=bool(payload.reject_noisy),
                reject_weak=bool(payload.reject_weak),
                drop_noisy_cues=bool(payload.drop_noisy_cues),
                silent_finish=is_partial_slice,
            )
    except JobConflict as exc:
        raise ApiError("JOB_BUSY", message=str(exc)) from exc

    # 会写工作区的任务在这里显式记一条：中间件兜底只看得到「POST /api/jobs」，
    # 而用户想看的是「区间重识 4.8–6.4s」。dry_run / compare 不改字幕，
    # 交给中间件的工作区版本判断跳过，绝不进时间线。
    if payload.kind != "compare" and payload.apply != "dry_run":
        note_actor_activity(request, session, _job_activity_label(payload))

    if actor == "cli":
        active_scope = session.get_active_scope() or {}
        request.state.diag_op = "job.submit"
        request.state.diag_params = {
            "job_id": job.id,
            "kind": payload.kind,
            "engine": payload.engine or "",
            "apply": payload.apply,
            "start": payload.start,
            "end": payload.end,
            "from": payload.start,
            "to": payload.end,
            "chapter": str(active_scope.get("label") or "") or None,
        }
    return job.snapshot()


# ---- 响应体（G4 轨 B：`/api/params` 进 OpenAPI，前端 `ParamSpec` 由生成器产出）
# 与 `core/params.schema()` 逐字对应。`min` / `max` / `step` 写成 `int | float`
# 而不是 `float`：后者会把 `5` 序列化成 `5.0`，前端滑杆的步进就变了。


class ParamSpecResponse(BaseModel):
    key: str
    label: str
    engine: str
    kind: str
    default: bool | int | float | str
    choices: list[str] | None = None
    choice_labels: dict[str, str] | None = None
    group: str
    tier: str
    min: int | float | None = None
    max: int | float | None = None
    step: int | float | None = None
    help: str
    is_config: bool
    backend_only: str | None = None
    backend_notes: dict[str, Any] | None = None
    backend_recommended: dict[str, Any] | None = None


class ParamGroupResponse(BaseModel):
    group: str
    params: list[ParamSpecResponse]


class EngineParamsResponse(BaseModel):
    key: str
    groups: list[ParamGroupResponse]
    defaults: dict[str, Any]


class ParamsSchemaResponse(BaseModel):
    engines: list[EngineParamsResponse]


@router.get("/api/params", dependencies=[Depends(require_token)], response_model=ParamsSchemaResponse)
def get_params() -> dict:
    """可调参数规格（含分组、范围、默认值）。前端据此渲染控件，预设也用同一套键。"""
    from core import params as param_specs

    return param_specs.schema()


@router.get("/api/jobs", dependencies=[Depends(require_token)])
def list_jobs(request: Request, slot: str | None = Query(default=None)) -> dict:
    manager = _manager(request)
    if slot is not None and slot not in VALID_SLOTS:
        raise HTTPException(status_code=422, detail=f"未知任务槽位：{slot}")
    active = manager.active(slot=slot)
    return {
        "active": active.snapshot() if active else None,
        "slots": manager.active_slots(),
    }


_JOB_KIND_LABELS = {
    "transcribe": "语音转写",
    "dual": "双引擎转写",
    "compare": "多引擎比对",
    "script-align": "台本对齐",
    "export": "视频导出",
    "proxy": "代理视频生成",
    "ai-polish": "AI 润色",
    "ai-translate": "AI 翻译",
    "download": "模型下载",
    "local_batch": "本机 AI 批处理",
}


@router.get("/api/jobs/active-summary", dependencies=[Depends(require_token)])
def get_active_jobs_summary(request: Request) -> dict:
    """退出防护用：汇总当前正在运行的后台长任务（含本机 AI 批处理）。"""
    jobs = getattr(request.app.state, "jobs", None)
    kinds = sorted(jobs.running_kinds()) if jobs is not None else []
    if active_local_batch(request.app) is not None and "local_batch" not in kinds:
        kinds.append("local_batch")
    labels = [_JOB_KIND_LABELS.get(k, k) for k in kinds]
    return {"active": bool(kinds), "kinds": kinds, "labels": labels}


@router.get("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
def get_job(job_id: str, request: Request) -> dict:
    try:
        return _manager(request).get_snapshot(job_id)
    except JobNotFound as exc:
        raise ApiError("JOB_NOT_FOUND") from exc


@router.delete("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
def cancel_job(job_id: str, request: Request) -> dict:
    try:
        cancelled = _manager(request).cancel(job_id)
    except JobNotFound as exc:
        raise ApiError("JOB_NOT_FOUND") from exc
    return {"cancelled": cancelled}


@router.websocket("/ws/jobs/{job_id}")
async def job_stream(websocket: WebSocket, job_id: str) -> None:
    if not ws_origin_ok(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    if not token_ok(websocket):
        await websocket.close(code=4401)
        return

    manager: JobManager = websocket.app.state.jobs
    try:
        manager.get(job_id)
    except JobNotFound:
        await websocket.close(code=4404)
        return

    queue = manager.subscribe(job_id, asyncio.get_running_loop())
    recv_task: asyncio.Task | None = None
    get_task: asyncio.Task | None = None
    try:
        get_task = asyncio.create_task(queue.get())
        recv_task = asyncio.create_task(websocket.receive())
        while True:
            done, _pending = await asyncio.wait(
                {recv_task, get_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if recv_task in done:
                try:
                    msg = recv_task.result()
                except Exception:  # noqa: BLE001
                    break
                if not isinstance(msg, dict) or msg.get("type") == "websocket.disconnect":
                    break
                recv_task = asyncio.create_task(websocket.receive())
            if get_task in done:
                try:
                    event = get_task.result()
                except Exception:  # noqa: BLE001
                    break
                await websocket.send_json(event)
                if event["type"] in TERMINAL_EVENTS:
                    break
                get_task = asyncio.create_task(queue.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for task in (recv_task, get_task):
            if task is not None and not task.done():
                task.cancel()
        for task in (recv_task, get_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        manager.unsubscribe(job_id, queue)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close()
