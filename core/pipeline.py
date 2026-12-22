"""转写任务编排：从 `app.py` 的 `transcribe_media` 里抽出的 worker 主体。

**这段代码原本是一个 Gradio 生成器**：一边跑引擎，一边 `yield gr.update(...)`。
抽出来之后它只做三件事——

1. 调引擎（Whisper / Qwen），把进度通过 `on_progress(ratio, message)` 抛出去；
2. 落盘字幕、生成任务详报、生成质检队列；
3. 返回一个 `TranscribeResult`。

进度怎么呈现（Gradio 的进度卡片 / WebSocket 帧）由调用方决定，这里不关心。
这样旧界面与服务层跑的是同一份编排，不会出现「网页能取消、桌面端不能」这种分叉。

**取消语义**（见 `docs/contracts/review-console.md` §3，不要改）：
- 取消只发信号（`cancel_event.set()`），槽位由真正停止工作的 worker 在 `finally` 释放；
- 被打断时已产出的字幕要保存，文件名带 `.part_cancelled`。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import engines as engine_registry
from . import obs
from . import short_clip
from .audit import (
    build_audit_items,
    load_audit_payload,
    make_audit_payload,
    merge_audit_payload_range,
    write_audit_payload,
)
from .cues import cues_to_table
from .paths import OUTPUT_DIR, ensure_usable_cwd
from .report import (
    _missed_hidden_count,
    _visible_missed_spans,
    build_report_data,
    write_missed_report,
)
from .textio import write_text_atomic
from .transcribe import (
    ENGINE,
    SubtitleCue,
    WhisperVadConfig,
    cues_to_srt,
    cues_to_txt,
    cues_to_vtt,
    format_duration,
    format_time_tag,
)
from .qwen_ctc import QwenCtcConfig, QwenCtcEngine
from .sherpa_asr import (
    FireRedAsrEngine,
    ParakeetEngine,
    SherpaAsrConfig,
)

log = logging.getLogger(__name__)

ProgressCb = Callable[[float, str], None]

# 人声分离的两种用途。默认只喂 VAD：Demucs 的 vocals 轨会削掉日语清辅音的
# 高频能量（す/そ/え 的 s 音），拿它送识别反而更容易错字；而 VAD 只看「哪里
# 有人在唱/说」，干净人声正好解决 BGM 误检。`to_asr` 是旧行为，留给人声被
# 纯歌声彻底盖死的极端素材。
SEPARATE_MODE_VAD_ONLY = "vad_only"
SEPARATE_MODE_TO_ASR = "to_asr"
SEPARATE_MODES = (SEPARATE_MODE_VAD_ONLY, SEPARATE_MODE_TO_ASR)

# 引擎是进程级单例：模型权重只加载一次，多任务复用。
QWEN = QwenCtcEngine()
FIRERED = FireRedAsrEngine()
PARAKEET = ParakeetEngine()

# 唯一来源是 `core/engines.py`：加引擎只改注册表，这里不再列第二份 key。
ENGINE_KEYS = engine_registry.KEYS
ENGINE_DISPLAY = {spec.key: spec.label for spec in engine_registry.ENGINES}
# 报告里的历史口径（与设置页的短标签不同，改它会改已归档报告的读法）。
ENGINE_DISPLAY["qwen"] = "Qwen3-ASR + 逐字对齐"

_ENGINE_OBJECTS = {
    "whisper": ENGINE,
    "qwen": QWEN,
    "firered": FIRERED,
    "parakeet": PARAKEET,
}


def resolve_engine(engine_key: str):
    engine = _ENGINE_OBJECTS.get(engine_key)
    if engine is None:
        raise ValueError(f"未知的识别引擎: {engine_key}")
    return engine


def release_engine(engine_key: str) -> bool:
    """卸载某个引擎的权重（Qwen 的 `unload()` 或 Whisper 的 `release()`）。

    单槽下同时常驻两个日语引擎会在 16GB 机器上把系统挤到换页，所以「换引擎复核」
    与「整片任务开始」都要能主动让路。返回是否真的调用了卸载。
    """
    engine = resolve_engine(engine_key)
    for name in ("unload", "release"):
        fn = getattr(engine, name, None)
        if callable(fn):
            fn()
            return True
    return False


def engine_family(engine_key: str) -> str:
    """引擎所属运行时族（whisper / qwen / sherpa）。

    `core.engines` 是唯一登记处；这里不在 pipeline 里再维护一份白名单，
    否则加引擎时必然漏改一处。未知 key 抛 ValueError，不静默退回 whisper。
    """
    return engine_registry.family_of(engine_key)


def release_shared_caches() -> list[str]:
    """卸载**不归任何单个引擎**的共享缓存，返回真正卸掉的键。

    为什么需要（2026-12-12 内存生命周期专项）：Silero VAD（最多 4 份副本）、
    WhisperSeg ONNX（~200 MB）、CTC 对齐层（Qwen 权重，MPS 4.3 GB）、Qwen3 强制
    对齐器（~1.2 GB）都不挂在某个 `engine` 实例上。`EngineIdleReleaser` 把最后一个
    ASR 引擎卸完之后，这些缓存仍然各自常驻——用户看到的就是「卸了但内存没降」。

    实现在 `core/shared_release.py`：那边只看 `sys.modules`，所以轻量会话退出时
    不会为了「释放」反而把 torch 拉起来。
    """
    from .shared_release import release_shared_caches as _release

    return _release()


def output_suffix(engine_key: str) -> str:
    """原始转写产物统一带引擎文件名标签，避免不同引擎互相覆盖。

    标签来自 `core/engines.py` 的 `file_tag`（红线 #12：不许在这里再维护映射）：
    `.AnimeWhisper` / `.Qwen3-ASR` / `.FireRedASR2-AED` / `.Parakeet-v3`。
    未知 key 退回 key 本身，保证测试替身与未来引擎也能落一个可区分的名字。
    """
    tag = engine_registry.file_tag_of(engine_key)
    if tag:
        return f".{tag}"
    key = str(engine_key or "").strip()
    return f".{key}" if key else ""


def _run_rescue_branch(
    req,
    *,
    engine,
    family: str,
    config,
    media_path: Path,
    cancel_event,
    on_progress: ProgressCb,
):
    """音频急救分支：生成候选轨并把进度映射到 0.05–0.9 这一段。

    独立函数而不是内联，是因为它要拿一批只在 `run_transcription` 里才存在的
    局部变量（引擎、family、配置、解码后的媒体路径），内联会让那个函数再长 30 行。
    这里**只生成、不写字幕**：返回值由服务层放进 `job.result`，会话一个字都不动
    （方案 §1「生成与写入彻底分离」）。
    """
    from . import rescue as rescue_mod

    try:
        return rescue_mod.run_rescue(
            media_path,
            float(req.start_s),
            float(req.end_s if req.end_s is not None else req.start_s + 5.0),
            engine,
            config,
            family=family,
            # 现有稿在选区里的字幕：候选条要按句显示多条文本，用现有边界切出来的
            # 条数才和用户框选的句数一致（方案 §4「按整段候选选择，不逐句对齐」）。
            cues=list(req.rescue_cues or []),
            cancel_event=cancel_event,
            progress=lambda ratio, message: on_progress(
                0.05 + 0.85 * max(0.0, min(1.0, ratio)), message
            ),
            window_kwargs=(
                {}
                if family in {"qwen", "sherpa"}
                else {
                    "no_repeat_ngram_size": req.no_repeat_ngram_size,
                    "repetition_penalty": req.repetition_penalty,
                }
            ),
        )
    except rescue_mod.RescueError as exc:
        raise RuntimeError(f"音频急救失败：{exc}") from exc


@dataclass(slots=True)
class TranscribeRequest:
    media_path: Path
    # 服务层用：让结果能回指到 /api/media 的 id（桌面端导入的是路径，id 在服务层）
    media_id: str = ""
    engine_key: str = "whisper"
    output_format: str = "SRT"
    save_beside: bool = False
    # 字幕落盘目录。服务层从设置里的「导出文件夹」解析后塞进来；直接调用
    # pipeline 的旧界面/测试不传时仍用 OUTPUT_DIR（run_transcription 的参数）。
    export_dir: Path | None = None
    project_dir: str = ""
    start_s: float | None = None
    end_s: float | None = None
    # 媒体总时长（服务层 ffprobe 得到）。整片人声分离要按 0..duration 截取；
    # 独立调用 pipeline（测试 / 旧界面）不传时，分离前再探一次。
    media_duration_s: float = 0.0
    keep_absolute_timeline: bool = True
    whisper_config: WhisperVadConfig | None = None
    qwen_config: QwenCtcConfig | None = None
    sherpa_config: SherpaAsrConfig | None = None
    no_repeat_ngram_size: int = 5
    repetition_penalty: float = 1.15
    use_alignment: bool = True
    # 局部转写不该覆盖整片的质检队列：否则「重转这一句」会把用户刚核对完的
    # 待核进度全部冲掉。短选区重试置 False；分章正式转写置 True + merge_audit_range=True。
    write_audit: bool = True
    # 分章正式 replace_range 转写：落盘 .qa.json 前按 [start_s, end_s] 合并而非整表覆盖。
    merge_audit_range: bool = False
    # 是否向 outputs/ 落盘独立字幕文件与 .missed.json：
    # 短选区 retry 与 dry_run 置 False，避免产生大量碎片文件污染 outputs/。
    persist_files: bool = True
    # 强 BGM / 歌曲：先对「本次转写范围」做 Demucs 人声分离。
    # 整片任务（start_s/end_s 都为 None）= 0..media_duration_s；只填一端时另一端
    # 取片头/片尾。分离结果由 audio_cache 复用，换引擎重转不重复跑。
    separate_vocals: bool = False
    # 分离出的人声**用在哪一步**：
    # - ``vad_only``（默认）：人声只喂 VAD，ASR 仍听原声。分离会削掉日语清辅音
    #   （す/そ/え 的辅音能量在 vocals 轨里很弱），原声送识别能保住这些细节，
    #   同时用干净人声拿更准的切分边界。
    # - ``to_asr``：旧行为，分离人声直接送 ASR；只在人声被纯歌声/极重混响
    #   彻底盖死、原声里根本听不出词时才值得用。
    separate_mode: str = SEPARATE_MODE_VAD_ONLY
    # 双引擎：本次整片结果写入第二版（不覆盖核对台）。服务层只在「核对台非空 +
    # 整片覆盖」时置 True；具体写内存/落盘由 server.jobs 负责。
    alt_review: bool = False
    # 区间 dual 的第二列局部更新：只替换 [start_s, end_s] 内的旧对照，
    # 范围外原样保留；整片 dual 保持 False（整列覆盖）。
    alt_review_range: bool = False
    # 核对台人工短选区（转写选区 / 重转此句 / 质检补录）才置 True：空结果时
    # 走 `core.short_clip` 的轻声兜底（0.05 阈值 → ≤12s 整段送模）。
    # **整片转写必须保持 False**，否则 VAD 挡幻觉的那道防线会被绕过。
    short_clip_fallback: bool = False
    # 试探模式（CLI `kikusub retry --dry-run`）：只跑识别并返回候选字幕，
    # 不写字幕文件、不写漏句报告、不改质检队列，空结果直接返回 0 条而非报错。
    dry_run: bool = False
    # 音频急救（2026-12-09）：从原始**立体声**取音，生成 4 条候选轨并逐轨送 ASR，
    # 结果只进 `job.result["rescue"]`，**绝不写字幕**——用户点「采纳」才写入。
    #
    # 三个硬约束（见 `docs/contracts/review-console.md`「劣质音频急救」）：
    # - 只对**有明确起止时间**的选区生效；整片（`start_s is None`）即使误传也忽略；
    # - 与旧 `short_clip` 兜底**平级互斥**，是独立分支，不追加到 `run_fallbacks()`
    #   链尾（那里「第一个非空就 return」，有字就永远走不到急救）；
    # - 为 False 时整条代码路径与今天逐字节一致（不新增任何解码 / 调用）。
    audio_rescue: bool = False
    # 急救切窗用的现有稿字幕（只读）。由服务层从会话里取该区间的条目传进来，
    # 用来让候选条按句显示多条文本、采纳时条数与框选句数一致。
    rescue_cues: list = field(default_factory=list)
    # 本次任务的原始参数值（写进第二版边车，复核页展示「参数来源」）。
    param_values: dict = field(default_factory=dict)

    @property
    def is_qwen(self) -> bool:
        return self.engine_key == "qwen"

    @property
    def time_offset(self) -> float:
        return (self.start_s or 0.0) if self.keep_absolute_timeline else 0.0


@dataclass(slots=True)
class TranscribeResult:
    cues: list[SubtitleCue]
    out_path: Path
    out_filename: str
    elapsed: float
    char_count: int
    interrupted: bool
    report_text: str
    audit_payload: str
    pending_qa: int
    status_summary: str
    final_progress: str
    preview: str
    table: list[list] = field(default_factory=list)
    missed_spans: list[dict] = field(default_factory=list)
    coverage_spans: list[dict] = field(default_factory=list)
    report_data: dict = field(default_factory=dict)
    segment_stats: dict = field(default_factory=dict)
    align_stats: dict = field(default_factory=dict)
    slice_tag: str = ""
    time_slice_desc: str = ""
    # 音频急救的候选产物（`core.rescue.RescueResult`）。None = 没勾开关。
    # **只进 job.result，不进会话**：候选不是字幕，采纳与否由用户在候选条里点。
    rescue: object | None = None

    def to_dict(self) -> dict:
        return {
            "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in self.cues],
            "out_path": str(self.out_path),
            "out_filename": self.out_filename,
            "elapsed": self.elapsed,
            "char_count": self.char_count,
            "cue_count": len(self.cues),
            "interrupted": self.interrupted,
            "report_text": self.report_text,
            "report": self.report_data,
            "audit_payload": self.audit_payload,
            "pending_qa": self.pending_qa,
            "status_summary": self.status_summary,
            "final_progress": self.final_progress,
            "preview": self.preview,
            "table": self.table,
            "missed_spans": self.missed_spans,
            "coverage_spans": self.coverage_spans,
            "segment_stats": self.segment_stats,
            "align_stats": self.align_stats,
            "slice_tag": self.slice_tag,
            "time_slice_desc": self.time_slice_desc,
            # 没勾急救时不出现这个键，前端据 `result.rescue` 判空。
            **({"rescue": self.rescue.to_dict()} if self.rescue is not None else {}),
        }


def separation_range(req: TranscribeRequest) -> tuple[float, float]:
    """人声分离实际截取的 `[start, end)`。

    整片（起止都为 None）= 0..影片总时长；只填一端时另一端取片头/片尾。
    总时长优先用服务层已探到的 `media_duration_s`，独立调用时再 ffprobe 一次；
    探不到时长又没有完整区间时无法截取，报错让用户填区间。
    """
    duration = max(0.0, float(req.media_duration_s or 0.0))
    if duration <= 0 and req.end_s is None:
        from .proxy import probe_duration

        duration = probe_duration(Path(req.media_path))

    start = max(0.0, float(req.start_s or 0.0))
    if req.end_s is None:
        if duration <= 0:
            raise ValueError("无法确定影片总时长，人声分离请填写起止时间")
        end = duration
    else:
        end = float(req.end_s)
    if duration > 0:
        end = min(end, duration)
    if end <= start:
        raise ValueError("人声分离区间的结束必须大于开始")
    return start, end


def plan_slice(
    start_s: float | None, end_s: float | None
) -> tuple[str, str]:
    """把起止时间翻译成「文件名后缀 + 人类可读描述」。

    四种组合（全片 / 区间 / 从某点至片尾 / 从片头至某点）各自有固定文案，
    报告与状态行都直接引用，改文案时注意 `test_report` 有断言。
    """
    if start_s is not None and end_s is not None:
        return (
            f"_{format_time_tag(start_s)}-{format_time_tag(end_s)}",
            f"{format_time_tag(start_s)} 至 {format_time_tag(end_s)} ({end_s - start_s:.1f} 秒)",
        )
    if start_s is not None:
        return f"_from_{format_time_tag(start_s)}", f"从 {format_time_tag(start_s)} 开始至片尾"
    if end_s is not None:
        return f"_to_{format_time_tag(end_s)}", f"从 00m00s 开始至 {format_time_tag(end_s)}"
    return "", "全片完整转录"


def render_subtitles(cues: list[SubtitleCue], output_format: str) -> tuple[str, str]:
    if output_format == "SRT":
        return cues_to_srt(cues), ".srt"
    if output_format == "VTT":
        return cues_to_vtt(cues), ".vtt"
    return cues_to_txt(cues), ".txt"


def run_transcription(
    req: TranscribeRequest,
    *,
    on_progress: ProgressCb | None = None,
    cancel_event=None,
    output_dir: Path | None = None,
    engine=None,
) -> TranscribeResult:
    """跑一次转写并落盘。阻塞调用，异常直接抛给调用方。

    `engine` 可显式注入：调用方（旧界面 / 测试）可能自己持有引擎实例或替身，
    不传时按 `req.engine_key` 取进程内单例。
    """
    # cwd 可能在应用运行期间被删掉（打包脚本原地重建 .app 就是这样）。等到引擎
    # 懒加载 torch 时才炸，报错只有一句 "[Errno 2] No such file or directory"，
    # 所以在动重活之前查一次；定位问题的那条 warning 由 helper 自己打。
    ensure_usable_cwd()

    media_path = Path(req.media_path)
    engine = engine if engine is not None else resolve_engine(req.engine_key)
    family = engine_family(req.engine_key)
    is_qwen = family == "qwen"
    is_sherpa = family == "sherpa"
    out_dir = Path(output_dir or OUTPUT_DIR)
    slice_tag, time_slice_desc = plan_slice(req.start_s, req.end_s)

    def cb(ratio: float, message: str) -> None:
        if on_progress is not None:
            on_progress(max(0.0, min(1.0, float(ratio))), message)

    started = time.perf_counter()
    log.info(
        "转写开始 | engine=%s | media=%s | start=%s | end=%s | format=%s | absolute=%s",
        req.engine_key,
        media_path.name,
        req.start_s,
        req.end_s,
        req.output_format,
        req.keep_absolute_timeline,
    )
    audio_path = media_path
    audio_start, audio_end = req.start_s, req.end_s
    # 分离人声的用途：默认只作为 VAD 参考，ASR 仍读原声（逐字节等同未开分离）。
    vad_audio_path: Path | None = None
    if req.separate_vocals:
        from . import separate as separate_mod
        from .audio_cache import ensure_vocals_wav

        if req.separate_mode not in SEPARATE_MODES:
            raise ValueError(
                f"未知的人声分离用途 {req.separate_mode!r}；可选 {', '.join(SEPARATE_MODES)}"
            )
        # 先验参数、再验依赖：探不到总时长是**用户能改**的问题（填起止时间），
        # 缺 demucs 是环境问题。反过来的顺序会让"没填区间"报成"缺 demucs"，
        # 测试里也直接卡在这一句（用户报障时同样拿到错误提示）。
        sep_start, sep_end = separation_range(req)
        if not separate_mod.available():
            raise RuntimeError("人声分离依赖未安装（缺少 demucs）。")
        # 分离器与 ASR 不同时常驻：先让出当前引擎，分离器用完会自行 release。
        release_engine(req.engine_key)
        if req.separate_mode == SEPARATE_MODE_TO_ASR:
            detail = "分离人声后送识别（高级：只在人声被彻底盖住时用）"
        else:
            detail = "仅用于 VAD 切分，原声送识别"
        cb(0.01, f"正在准备人声分离（Demucs htdemucs）· {detail}…")

        def _sep_progress(ratio: float, message: str) -> None:
            cb(0.01 + 0.06 * max(0.0, min(1.0, float(ratio))), message)

        vocals_path = ensure_vocals_wav(
            media_path,
            start=sep_start,
            end=sep_end,
            separator=separate_mod.separate_to_wav,
            cancel_event=cancel_event,
            progress_cb=_sep_progress,
        )
        if req.separate_mode == SEPARATE_MODE_TO_ASR:
            audio_path = vocals_path
            audio_start, audio_end = None, None
        else:
            # ASR 路径与未开分离**完全一致**：同一个媒体、同一组 start/end、
            # 同一个 loudnorm 档位（audio_cache 会命中同一份 16k wav）。
            # VAD 检测仍用 dynaudnorm 档位；引擎侧另解一份未归一化的真实电平，
            # 只给绝对能量门控用（避免近静音串音被放大后送进 ASR）。
            vad_audio_path = vocals_path
        log.info(
            "人声分离就绪 | mode=%s | %s | %.1fs-%.1fs | asr=%s",
            req.separate_mode,
            vocals_path.name,
            sep_start,
            sep_end,
            audio_path.name,
        )

    def _run_engine(config_used):
        """按引擎族调一次转写；`config_used` 允许短选区兜底时换一份阈值配置。"""
        # 只有 vad_only 才带这个额外参数：不传时各引擎行为与旧版逐字节一致，
        # 也让测试替身/外部调用方不用跟着改签名。
        extra_vad = {"vad_audio_path": vad_audio_path} if vad_audio_path else {}
        if is_sherpa:
            return engine.transcribe_file(
                audio_path,
                progress_cb=cb,
                config=config_used,
                cancel_event=cancel_event,
                start_time_s=audio_start,
                end_time_s=audio_end,
                time_offset=req.time_offset,
                **extra_vad,
            )
        if is_qwen:
            return engine.transcribe_file(
                audio_path,
                progress_cb=cb,
                use_alignment=req.use_alignment,
                config=config_used,
                cancel_event=cancel_event,
                start_time_s=audio_start,
                end_time_s=audio_end,
                time_offset=req.time_offset,
                **extra_vad,
            )
        return engine.transcribe_file(
            audio_path,
            config=config_used,
            no_repeat_ngram_size=req.no_repeat_ngram_size,
            repetition_penalty=req.repetition_penalty,
            progress_cb=cb,
            cancel_event=cancel_event,
            start_time_s=audio_start,
            end_time_s=audio_end,
            time_offset=req.time_offset,
            **extra_vad,
        )

    active_config = (
        req.sherpa_config if is_sherpa else req.qwen_config if is_qwen else req.whisper_config
    )
    # VAD 与推理都在引擎内部一次完成，无法在这里拆开计时；`transcribe.asr` 因此
    # 覆盖「VAD + 解码 + 推理 + CTC 对齐」整段，是「卡住时先看哪一段」的第一层。
    with obs.stage("transcribe.asr", engine=req.engine_key, mode="primary"):
        cues = _run_engine(active_config)
    asr_done = time.perf_counter()
    short_clip_hit = False
    rescue_result = None
    if req.audio_rescue and req.start_s is not None:
        # 音频急救分支（方案 §2.1）：**无条件执行**，不看原来有没有字。
        #
        # 为什么不能写成 `if not cues and req.short_clip_fallback and req.audio_rescue`：
        # ① `short_clip_fallback` 在某些请求配置下是 False（例如显式传 False 的
        #    dry_run 试探），与运算会让勾了开关也进不来；
        # ② 急救要救的恰恰是「有字但内容全错」的句子（S321 原声 CER 78%），
        #    用「结果为空」当门槛会把最需要救的那类漏掉。
        # 所以这里与旧兜底分支**平级互斥**：勾了就只走急救，不再叠加旧链。
        rescue_result = _run_rescue_branch(
            req,
            engine=engine,
            family=family,
            config=active_config,
            media_path=media_path,
            cancel_event=cancel_event,
            on_progress=cb,
        )
    elif not cues and req.short_clip_fallback:
        # 核对台人工短选区专用：VAD 在轻声道白上切不出段时，按 short_clip 的
        # 降级链静默重试。整片转写（short_clip_fallback=False）绝不走这里。
        def _cancelled() -> bool:
            return bool(engine.last_interrupted) or bool(
                cancel_event is not None and cancel_event.is_set()
            )

        selection_s = short_clip.selection_seconds(
            req.start_s, req.end_s, req.media_duration_s
        )
        clip_start = float(req.start_s or 0.0)
        clip_end = (
            float(req.end_s) if req.end_s is not None else clip_start + selection_s
        )
        cues = short_clip.run_fallbacks(
            engine=engine,
            family=family,
            config=active_config,
            media_path=audio_path,
            # 字幕时间用原片时间轴；解码区间可能是分离后的整段 wav（无偏移）
            start_s=clip_start,
            end_s=clip_end,
            duration=selection_s,
            retry=_run_engine,
            cancelled=_cancelled,
            decode_start=audio_start,
            decode_end=audio_end,
            window_kwargs=(
                {}
                if (is_sherpa or is_qwen)
                else {
                    "no_repeat_ngram_size": req.no_repeat_ngram_size,
                    "repetition_penalty": req.repetition_penalty,
                }
            ),
        )
        if cues:
            short_clip_hit = True
            log.info(
                "短选区轻声兜底命中 | engine=%s | %.2fs-%.2fs | cues=%s",
                req.engine_key,
                req.start_s or 0.0,
                req.end_s or 0.0,
                len(cues),
            )
    # Whisper 的 VAD 统计要写进报告；Qwen / Sherpa 有自己的统计口径。
    stats_note = "" if (is_qwen or is_sherpa) else f"\n\n`{engine.last_stats.describe()}`"

    elapsed = time.perf_counter() - started
    is_interrupted = bool(engine.last_interrupted) or bool(
        cancel_event is not None and cancel_event.is_set()
    )
    missed_spans = list(getattr(engine, "last_missed_spans", []) or [])
    coverage_spans = list(getattr(engine, "last_coverage_spans", []) or [])
    segment_stats = dict(getattr(engine, "last_segment_stats", {}) or {})
    if short_clip_hit:
        segment_stats["short_clip_fallback"] = True
    align_stats = dict(getattr(engine, "last_align_stats", {}) or {})
    if req.separate_vocals:
        # 只做记录，不加报告 section：VAD stats 里的切分数字已经反映收益，
        # 这条让报告/日志能回答「这次到底听的是原声还是分离人声」。
        segment_stats["separation"] = {
            "mode": req.separate_mode,
            "asr_audio": (
                "original"
                if req.separate_mode == SEPARATE_MODE_VAD_ONLY
                else "vocals"
            ),
        }
        stats_note += (
            "\n\n人声分离：仅 VAD 用分离人声，识别仍听原声"
            if req.separate_mode == SEPARATE_MODE_VAD_ONLY
            else "\n\n人声分离：分离人声直接送识别"
        )

    if not cues:
        if is_interrupted:
            raise RuntimeError("转录已取消，尚未生成有效字幕。")
        if rescue_result is not None:
            # 急救分支：原声这条路没转出字，恰恰是最需要看候选的情形。
            # 候选条会显示四条轨各自听到了什么（可能全都空），这本身是有效答案。
            log.info(
                "音频急救：原声轨无字，候选已生成 %s 条 | %s",
                len(rescue_result.candidates),
                Path(str(req.media_path)).name,
            )
        elif not req.dry_run:
            raise RuntimeError(
                "未检测到有效语音。请尝试调低 VAD 阈值（如 0.20）或开启「动态响度归一化」后再试。"
            )

    text, ext = render_subtitles(cues, req.output_format)
    tag = output_suffix(req.engine_key)
    interrupted_tag = ".part_cancelled" if is_interrupted else ""
    out_filename = f"{media_path.stem}{slice_tag}{tag}{interrupted_tag}{ext}"

    if req.dry_run or not req.persist_files:
        out_path = Path("")
        out_filename = ""
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / out_filename
        write_text_atomic(out_path, text)

        if req.save_beside:
            beside = media_path.with_name(out_filename)
            try:
                beside.parent.mkdir(parents=True, exist_ok=True)
                write_text_atomic(beside, text)
                out_path = beside
            except OSError as exc:
                # 用户显式勾了「同时存一份到片源旁」，写不进去必须留痕：
                # 静默失败会让他以为片源旁已经有字幕，下次打开却发现没有。
                log.warning(
                    "字幕旁存失败，已保留导出目录那一份 | beside=%s | %s", beside, exc
                )

    char_count = sum(len(c.text) for c in cues)
    if not req.dry_run and req.persist_files:
        write_missed_report(media_path, slice_tag, req.engine_key, missed_spans)
    report_data = build_report_data(
        media_name=media_path.name,
        out_filename=out_filename,
        out_path=str(out_path),
        engine_name=ENGINE_DISPLAY.get(req.engine_key, req.engine_key),
        engine_family=family,
        engine_key=req.engine_key,
        output_format=req.output_format,
        elapsed_time=elapsed,
        cue_count=len(cues),
        char_count=char_count,
        is_qwen=is_qwen,
        config=req.qwen_config if is_qwen else req.whisper_config,
        is_interrupted=is_interrupted,
        time_slice_desc=time_slice_desc,
        ngram=req.no_repeat_ngram_size,
        penalty=req.repetition_penalty,
        use_alignment=req.use_alignment,
        missed_spans=missed_spans,
        coverage_spans=coverage_spans,
        segment_stats=segment_stats,
        align_stats=align_stats,
    )
    report_text = report_data["raw_text"]

    preview_lines = [f"[{c.start:7.2f} → {c.end:7.2f}] {c.text}" for c in cues[:100]]
    preview = "\n".join(preview_lines)
    if len(cues) > 100:
        preview += f"\n\n… 共 {len(cues)} 条字幕（已展示前 100 条）"
    preview += stats_note

    if is_interrupted:
        status_summary = (
            f"⚠️ **转录已中途打断** ｜ 已抢救保存前 `{len(cues)}` 条字幕 ｜ "
            f"耗时：`{format_duration(elapsed)}`"
        )
        final_progress = f"⚠️ 转写打断！已抢救保存前 {len(cues)} 条字幕。"
    else:
        status_summary = (
            f"✅ **转写完成** ｜ 耗时：`{format_duration(elapsed)}` ｜ "
            f"条数：`{len(cues)}` 条 ｜ 字符数：`{char_count}` 字"
        )
        final_progress = f"✅ 转录完成！共生成 {len(cues)} 条字幕（耗时 {format_duration(elapsed)}）"

    audit_items = build_audit_items(
        missed_spans, segment_stats, cues, coverage_spans=coverage_spans
    )
    segment_total = int((align_stats or {}).get("segments") or 0)
    if not segment_total:
        segment_total = int(getattr(getattr(engine, "last_stats", None), "segments", 0) or 0)
    scanned = {
        "segments": segment_total,
        "cues": len(cues),
        "missed": len(_visible_missed_spans(missed_spans)),
        "hidden_missed": _missed_hidden_count(missed_spans),
        "coverage": len(coverage_spans),
        # P0：纯发声待核（字幕行为不变，只是把原来静默删掉的条目摆到队列里）。
        "nonverbal": len(segment_stats.get("nonverbal_spans") or []),
    }
    if family == "whisper":
        scanned["dropped"] = int(segment_stats.get("hallucination_drops", 0) or 0)
        scanned["suspect"] = int(segment_stats.get("suspect_cues", 0) or 0)
    audit_payload = make_audit_payload(
        media_path.name,
        audit_items,
        {},
        len(cues),
        _missed_hidden_count(missed_spans),
        engine=req.engine_key,
        phase="done",
        scanned=scanned,
        transcribed_at=time.time(),
    )
    if req.write_audit and not req.dry_run:
        pdir = req.project_dir or None
        if req.merge_audit_range and req.start_s is not None:
            existing_qa = load_audit_payload(media_path, project_dir=pdir)
            audit_payload = merge_audit_payload_range(
                existing_qa,
                audit_payload,
                float(req.start_s),
                req.end_s,
            )
        audit_path = write_audit_payload(media_path, audit_payload, project_dir=pdir)
        log.info(
            "质检队列已写入 | path=%s | items=%s | pending=%s",
            audit_path.name if audit_path else "(失败)",
            len(audit_items),
            sum(1 for item in audit_items if item.get("status") == "pending"),
        )
    else:
        log.info("局部修正保留原质检队列 | media=%s | cues=%s", media_path.name, len(cues))

    pending_qa = sum(1 for item in audit_items if item.get("status") == "pending")
    if pending_qa and not is_interrupted:
        final_progress += f" ｜ 🔎 质检：{pending_qa} 处待你试听确认（右下角浮标）"
    elif not is_interrupted:
        final_progress += " ｜ ✅ 质检：本次 0 处待核（入口仍在右下角）"
    if is_interrupted:
        final_progress += " ｜ ⚠️ 本次为打断结果，队列只覆盖已保存的字幕"

    log.info(
        "转写完成 | cues=%s | chars=%s | elapsed=%.2fs | interrupted=%s | out=%s | qa=%s",
        len(cues),
        char_count,
        elapsed,
        is_interrupted,
        out_path.name,
        pending_qa,
    )
    # 两段补充打点：`asr` 之后的所有工作（分句合并、质检、渲染、落盘）合成
    # `transcribe.post`，这样「慢在模型还是慢在收尾」一眼能分开。
    obs.emit(
        "transcribe.post",
        ok=True,
        duration_ms=int((time.perf_counter() - asr_done) * 1000),
        cues=len(cues),
        qa=pending_qa,
    )
    obs.emit(
        "transcribe.total",
        ok=True,
        duration_ms=int(elapsed * 1000),
        cues=len(cues),
        chars=char_count,
        interrupted=is_interrupted,
        engine=req.engine_key,
    )

    return TranscribeResult(
        cues=cues,
        out_path=out_path,
        out_filename=out_filename,
        elapsed=elapsed,
        char_count=char_count,
        interrupted=is_interrupted,
        report_text=report_text,
        audit_payload=audit_payload,
        report_data=report_data,
        pending_qa=pending_qa,
        status_summary=status_summary,
        final_progress=final_progress,
        preview=preview,
        table=cues_to_table(cues),
        missed_spans=missed_spans,
        coverage_spans=coverage_spans,
        segment_stats=segment_stats,
        align_stats=align_stats,
        slice_tag=slice_tag,
        time_slice_desc=time_slice_desc,
        rescue=rescue_result,
    )
