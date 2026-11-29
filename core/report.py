"""转写任务详报的纯文本生成（无 UI 依赖）。

从 `app.py` 原样搬出：这些函数只吃数据、吐字符串，与 UI 无关，
所以服务层与桌面端共用同一份实现，避免两边文案与口径漂移。

对外主入口：`build_transcription_report()` 返回可直接展示的纯文本报告；
HTML / 界面渲染在桌面端组件里（旧 Gradio 版已归档）。
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from .paths import OUTPUT_DIR
from .subtitles import format_duration, format_srt_timestamp

MISSED_REASON_LABELS = {
    "empty-after-retry": "重试后仍为空",
    "retry-suspicious": "重试结果不可信",
}

# 幻觉复核的判据标签（transcribe.hallucination_risk_reason 的返回值）
HALLUCINATION_RULE_LABELS = {
    "repeat": "重复复读",
    "short": "短段复核",
    "low-density": "低密度",
}

# 明细最多列这么多条，其余折叠成一行，避免长片把报告刷成流水账
HALLUCINATION_SPAN_LIMIT = 50

# E5：漏句告警的展示下限。模型对「VAD 判成语音、实际是底噪/静音」的段同样返回空，
# 这类记录是纯噪声（实测两条的 RMS 处于全片 VAD 段的第 5/6 百分位，参考字幕此处无台词）。
# 阈值以下只在 JSON 里留档，不进报告、不在状态行里喊。
MISSED_MIN_PEAK = 0.02


def _span_peak(span: dict) -> float:
    """记录的峰值；老版本 JSON 没有 peak 字段时按「有声音」处理，保持向后兼容。"""
    try:
        return float(span.get("peak", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _visible_missed_spans(spans: list[dict] | None) -> list[dict]:
    """报告/状态行里实际展示的漏句记录：滤掉近乎无声的误报。"""
    return [s for s in (spans or []) if _span_peak(s) >= MISSED_MIN_PEAK]


def _missed_hidden_count(spans: list[dict] | None) -> int:
    return len(spans or []) - len(_visible_missed_spans(spans))


def _missed_reason_label(reason: str) -> str:
    key = str(reason or "")
    return MISSED_REASON_LABELS.get(key, key or MISSED_REASON_LABELS["empty-after-retry"])


def _fmt_report_time(seconds) -> str:
    return format_srt_timestamp(max(0.0, float(seconds or 0.0))).replace(",", ".")


def _missed_spans_headline(spans: list[dict] | None) -> str:
    if not spans:
        return "未发现"
    total = sum(float(span.get("dur", 0.0) or 0.0) for span in spans)
    return f"共 {len(spans)} 处 / {total:.1f} 秒"


def missed_json_path(media_path: Path, slice_tag: str = "") -> Path:
    return OUTPUT_DIR / f"{Path(media_path).stem}{slice_tag}.missed.json"


def _hallucination_rule_label(rule: str) -> str:
    key = str(rule or "")
    return HALLUCINATION_RULE_LABELS.get(key, key or "可疑")


def _hallucination_rows(spans: list[dict], verdict: str) -> list[str]:
    """把同一结论（dropped / suspect）的复核记录渲染成报告明细行。"""
    picked = [s for s in spans if str(s.get("verdict", "")) == verdict]
    rows: list[str] = []
    for span in picked[:HALLUCINATION_SPAN_LIMIT]:
        peak_txt = f"  峰值 {_span_peak(span):.3f}" if "peak" in span else ""
        text = " ".join(str(span.get("text", "")).split())
        rows.append(
            f"• {_fmt_report_time(span.get('start', 0.0))} → {_fmt_report_time(span.get('end', 0.0))}"
            f"  ({float(span.get('dur', 0.0) or 0.0):.2f}s)  {_hallucination_rule_label(span.get('rule', ''))}"
            f"{peak_txt}  「{text}」"
        )
    if len(picked) > HALLUCINATION_SPAN_LIMIT:
        rows.append(
            f"• … 另有 {len(picked) - HALLUCINATION_SPAN_LIMIT} 段未列出"
            f"（仅展示前 {HALLUCINATION_SPAN_LIMIT} 段）"
        )
    return rows


def _cut_snap_summary(stats: dict | None) -> str:
    """报告里说明本次是否真的发生过强制切分与能量谷吸附。"""
    if not stats:
        return "无强制切分（未触发，属正常）"
    forced = int(stats.get("forced_cuts", 0) or 0)
    snapped = int(stats.get("snapped_cuts", 0) or 0)
    shift = float(stats.get("shift_s", 0.0) or 0.0)
    max_block = float(stats.get("max_block_s", 0.0) or 0.0)
    if forced <= 0:
        return f"无强制切分（最长连续语音块 {max_block:.1f}s，未超过单段上限）"
    if snapped <= 0:
        return f"{forced} 处强制切分，均未找到显著能量谷（连续说话），保持原切点"
    return f"{forced} 处强制切分，其中 {snapped} 处吸附到能量谷（累计前移 {shift:.2f}s）"


def _onset_summary(stats: dict | None) -> str:
    """【句首补回】一行：扩了几段、平均提前多少、被闸门拦回几段。

    这一段是给用户核对「句首是不是真回来了」用的，所以数字必须来自本次转写
    （`extend_segment_onsets` 写进 segment_stats），不能写成产品宣传语。
    """
    stats = stats or {}
    ignored = str(stats.get("onset_pad_ignored_backend") or "")
    if ignored:
        # 用户在 WhisperSeg 下填了句首提前：显式说明它不生效，别让报告显示成
        # 「未启用」而让用户以为自己没保存。
        return f"当前切分器 {ignored} 不使用句首补回（仅 Silero 生效）"
    pad = int(stats.get("onset_pad_ms", 0) or 0)
    if pad <= 0:
        return "未启用（句首提前 = 0 ms）"
    extended = int(stats.get("onset_extended", 0) or 0)
    shift = float(stats.get("onset_shift_s", 0.0) or 0.0)
    gated = int(stats.get("onset_gated", 0) or 0)
    if extended <= 0:
        return f"已启用（{pad} ms），本次没有可补的段"
    text = f"{extended} 段，平均 +{shift:.2f}s"
    if gated:
        text += f"（{gated} 段被能量闸门拦回）"
    return text


def _start_repair_summary(stats: dict | None) -> str:
    """【句首静音拉回】一行：拉了几段、平均/最大多少、跳过了多少段。"""
    data = (stats or {}).get("start_repair") or {}
    if not data:
        return "未启用"
    if not data.get("enabled", True):
        return "未启用"
    considered = int(data.get("considered", 0) or 0)
    pulled = int(data.get("pulled", 0) or 0)
    if not pulled:
        return f"未触发（检查 {considered} 段）"
    avg = float(data.get("total_pull_s", 0.0) or 0.0) / max(1, pulled)
    skipped = (
        int(data.get("head_removed", 0) or 0)
        + int(data.get("nonverbal", 0) or 0)
        + int(data.get("pause_prefix", 0) or 0)
        + int(data.get("short_lead", 0) or 0)
        + int(data.get("short_duration", 0) or 0)
        + int(data.get("not_slow", 0) or 0)
        + int(data.get("no_lead", 0) or 0)
        + int(data.get("too_small", 0) or 0)
    )
    return (
        f"拉回 {pulled}/{considered} 段 ｜ 平均 {avg * 1000:.0f}ms"
        f" ｜ 最大 {float(data.get('max_pull_s', 0.0) or 0.0) * 1000:.0f}ms"
        f" ｜ 跳过 {skipped} 段"
    )


def _vad_backend_summary(stats: dict | None) -> str:
    """【VAD 切分器】一行：本次实际用了哪个、是否因权重不可用回退。"""
    meta = (stats or {}).get("vad_backend")
    if isinstance(meta, dict):
        if meta.get("fallback"):
            reason = str(meta.get("reason") or "WhisperSeg 权重不可用").strip()
            if len(reason) > 120:
                reason = reason[:117] + "…"
            return f"⚠️ WhisperSeg 不可用，本次回退 Silero 20s（{reason}）"
        used = str(meta.get("used") or "whisperseg")
        return "WhisperSeg（推荐）" if used == "whisperseg" else "Silero 20s（兼容）"
    if isinstance(meta, str) and meta:
        return "WhisperSeg（推荐）" if meta == "whisperseg" else "Silero 20s（兼容）"
    return "Silero 20s（本引擎固定）"


def _nonverbal_section(segment_stats: dict | None) -> dict:
    """纯发声待核的 JSON section（文本报告只给摘要，明细在质检面板）。"""
    spans = list((segment_stats or {}).get("nonverbal_spans") or [])
    rows = spans[:20]
    count = len(spans)
    return {
        "id": "nonverbal",
        "title": "纯发声待核",
        "headline": f"{count} 处" if count else "未触发",
        "note": (
            "整条只有喘息/笑声/拟声，已从字幕移除；在右下角质检里保留或确认删除"
            if count
            else ""
        ),
        "items": [
            {
                "start": float(span.get("start", 0.0) or 0.0),
                "end": float(span.get("end", 0.0) or 0.0),
                "dur": float(span.get("dur", 0.0) or 0.0),
                "time_text": (
                    f"{_fmt_report_time(span.get('start', 0.0))} → "
                    f"{_fmt_report_time(span.get('end', 0.0))}"
                ),
                "text": " ".join(str(span.get("text", "")).split()),
                "rule": str(span.get("rule", "") or ""),
                "rule_text": "纯发声 / 拟声",
                "peak": _span_peak(span) if "peak" in span else None,
            }
            for span in rows
        ],
    }


def _align_stats_headline(stats: dict | None, family: str = "whisper") -> str:
    """【时间轴】一行摘要：把「精确到哪种粒度」从宣传语变成可核对的数字。

    family 决定口径：
    - whisper：无逐字对齐，句内按字数比例分配；
    - qwen：CTC 强制对齐的完成/降级段数；
    - sherpa：模型直接输出 token 时间戳（无需额外对齐），没有时间戳的段如实计降级。
    """
    if family == "whisper":
        return "该引擎无逐字对齐，句内时间按字数比例分配"
    if not stats or not stats.get("segments"):
        return "未记录（本次未产出对齐统计）"
    if not stats.get("enabled", True):
        return "逐字对齐已停用（本次按字数比例分配时间）"

    total = int(stats.get("segments", 0) or 0)
    if family == "sherpa":
        timed = int(stats.get("aligned", 0) or 0)
        degraded_sherpa = int(stats.get("degraded", 0) or 0)
        empty_sherpa = int(stats.get("empty", 0) or 0)
        rate = (timed / total * 100) if total else 0.0
        parts = [f"共 {total} 个语音段：✅ {timed} 段带 token 时间戳（{rate:.1f}%）"]
        if empty_sherpa > 0:
            parts.append(f"✕ 空结果 {empty_sherpa} 段（已计入疑似漏句）")
        if degraded_sherpa > 0:
            parts.append(
                f"⚠️ {degraded_sherpa} 段模型未给时间戳，按字数比例分配"
            )
        if timed:
            tail = "（时间戳来自模型输出，无需 CTC 对齐）"
        else:
            tail = "（该模型不输出 token 时间戳，句内时间按字数比例分配）"
        return "｜".join(parts) + tail

    aligned = int(stats.get("aligned", 0) or 0)
    noop = int(stats.get("noop", 0) or 0)
    degraded = int(stats.get("degraded", 0) or 0)
    empty = int(stats.get("empty", 0) or 0)
    align_chars = int(stats.get("align_chars", 0) or 0)
    interp = int(stats.get("interp_chars", 0) or 0)
    rate = (aligned / total * 100) if total else 0.0

    parts = [
        f"共 {total} 个语音段：✅ {aligned} 段完成（{rate:.1f}%）",
        f"○ 无需对齐 {noop} 段",
        f"⚠️ 降级 {degraded} 段",
    ]
    if empty > 0:
        parts.append(f"✕ 空结果 {empty} 段（已计入疑似漏句）")
    if align_chars > 0:
        parts.append(f"字级插值 {interp}/{align_chars} 字（{interp / align_chars * 100:.1f}%）")
    truncated = int(stats.get("truncated", 0) or 0)
    if truncated > 0:
        parts.append(f"生成截断 {truncated} 段")
    capped_repeat = int(stats.get("capped_repeat", 0) or 0)
    if capped_repeat > 0:
        parts.append(f"复读吃满上限 {capped_repeat} 段（非截断，已跳过重跑）")
    return "｜".join(parts)


def align_progress_note(stats: dict | None) -> str:
    """进度条末尾的括号：把「230/257」说清是语音段，并给出未对齐的三类分项。

    257 是 VAD 切出的语音段数，不是最终字幕条数（一段可能拆成多条字幕）。
    分子只统计 CTC 对齐成功的段；其余三类必须分开说，否则用户会以为「漏了 27 段」。
    """
    if not stats or not stats.get("enabled", True):
        return ""
    total = int(stats.get("segments", 0) or 0)
    if total <= 0:
        return ""
    aligned = int(stats.get("aligned", 0) or 0)
    rest = max(0, total - aligned)
    if rest == 0:
        return f"（逐字对齐 {aligned}/{total} 个语音段）"
    bits: list[str] = []
    degraded = int(stats.get("degraded", 0) or 0)
    noop = int(stats.get("noop", 0) or 0)
    empty = int(stats.get("empty", 0) or 0)
    if degraded:
        bits.append(f"降级 {degraded}")
    if noop:
        bits.append(f"纯符号 {noop}")
    if empty:
        bits.append(f"无台词 {empty}")
    tail = "、".join(bits) or "其他"
    return f"（逐字对齐 {aligned}/{total} 个语音段；其余 {rest} 段：{tail}）"


def write_missed_report(media_path, slice_tag: str, engine_key_name: str, spans: list[dict] | None) -> Path | None:
    """落盘疑似漏句清单；无漏句时清掉同名旧文件，避免误导核对台提示。"""
    path = missed_json_path(media_path, slice_tag)
    if not spans:
        try:
            path.unlink()
        except OSError:
            pass
        return None

    payload = {
        "media": Path(media_path).name,
        "engine": engine_key_name,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "spans": spans,
    }
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return None
    return path


def load_missed_spans(stem: str) -> list[dict]:
    """读取与该媒体主干同名的漏句清单（含时间切片版本），供核对台状态行提示。"""
    if not stem or not OUTPUT_DIR.exists():
        return []
    spans: list[dict] = []
    for path in OUTPUT_DIR.iterdir():
        name = path.name
        if not name.endswith(".missed.json"):
            continue
        base = name[: -len(".missed.json")]
        if base != stem and not base.startswith(f"{stem}_"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for span in data.get("spans") or []:
            if isinstance(span, dict):
                spans.append(span)
    spans.sort(key=lambda item: float(item.get("start", 0.0) or 0.0))
    return spans


def overview_pairs(
    *,
    media_name: str,
    time_slice_desc: str,
    out_filename: str,
    out_path: str,
    engine_name: str,
    output_format: str,
    duration_str: str,
    cue_count: int,
    char_count: int,
    is_interrupted: bool,
    finish_time: str,
) -> list[tuple[str, str]]:
    """【任务概览】的字段对。文本报告与 JSON 报告共用，避免两套口径。"""
    return [
        ("媒体源文件", media_name),
        ("处理时间段", time_slice_desc),
        ("字幕文件名", out_filename),
        ("保存完整路径", out_path),
        ("识别引擎", engine_name),
        ("输出格式", output_format),
        ("转录耗时", duration_str),
        ("字幕统计", f"共 {cue_count} 条字幕 ｜ 总计 {char_count} 字符"),
        ("执行状态", "⚠️ 用户中途打断 (保存部分字幕)" if is_interrupted else "✅ 全部完成"),
        ("归档时间", finish_time),
    ]


def _onset_param_pair(config: object, field: str) -> list[tuple[str, str]]:
    """参数清单里的「句首提前」行：只在启用时出现，默认配置不占一行。"""
    pad = int(getattr(config, field, 0) or 0)
    if pad <= 0:
        return []
    return [("句首提前 (onset_pad_ms)", f"{pad} ms")]


def param_pairs(
    *,
    is_qwen: bool,
    config: object,
    ngram: int,
    penalty: float,
    use_alignment: bool,
    engine_family: str | None = None,
    engine_key: str = "",
) -> list[tuple[str, str]]:
    """【执行生效参数清单】的字段对。"""
    family = engine_family or ("qwen" if is_qwen else "whisper")
    if family == "sherpa":
        scheme = (
            "Parakeet-TDT v3（sherpa-onnx · ONNX · CPU）"
            if engine_key == "parakeet"
            else "SenseVoice-Small / FireRedASR2-AED（sherpa-onnx · ONNX · CPU）"
        )
        char_unit = "字符" if engine_key == "parakeet" else "字"
        return [
            ("识别方案", scheme),
            ("动态响度归一化 (enable_loudnorm)", "启用" if getattr(config, "enable_loudnorm", True) else "停用"),
            ("CPU 线程数 (num_threads)", str(getattr(config, "num_threads", 2))),
            *(
                [("识别语种 (language)", str(getattr(config, "language", "auto")))]
                if engine_key == "sensevoice"
                else []
            ),
            *(
                [
                    (
                        "标点恢复 (FireRedPunc)",
                        "启用" if getattr(config, "use_punc", True) else "停用",
                    )
                ]
                if engine_key == "firered"
                else []
            ),
            ("VAD 语音检测阈值 (vad_threshold)", getattr(config, "vad_threshold", 0.30)),
            ("最短语音长度 (vad_min_speech_ms)", f"{getattr(config, 'vad_min_speech_ms', 100)} ms"),
            ("判定为停顿的静音 (vad_min_silence_ms)", f"{getattr(config, 'vad_min_silence_ms', 200)} ms"),
            ("切片首尾留白缓冲 (vad_speech_pad_ms)", f"{getattr(config, 'vad_speech_pad_ms', 150)} ms"),
            ("相邻片段合并间隔 (merge_gap_s)", f"{getattr(config, 'merge_gap_s', 0.5)} s"),
            ("单次送模音频窗口 (max_segment_s)", f"{getattr(config, 'max_segment_s', 16.0)} s"),
            ("单条字幕目标时长 (max_cue_dur)", f"{getattr(config, 'max_cue_dur', 4.3)} s"),
            ("单条字幕最大字数 (max_cue_chars)", f"{getattr(config, 'max_cue_chars', 18)} {char_unit}"),
            ("视为停顿静音长度 (min_pause_s)", f"{getattr(config, 'min_pause_s', 0.2)} s"),
            ("字幕前后留白 (cue_pad_s)", f"{getattr(config, 'cue_pad_s', 0.1)} s"),
        ]
    if is_qwen:
        return [
            ("识别方案", "Qwen3-ASR (JA Anime/Galgame) + CTC 对齐"),
            ("VAD 语音检测阈值 (vad_threshold)", getattr(config, "vad_threshold", 0.30)),
            ("最短语音长度 (vad_min_speech_ms)", f"{getattr(config, 'vad_min_speech_ms', 100)} ms"),
            ("判定为停顿的静音 (vad_min_silence_ms)", f"{getattr(config, 'vad_min_silence_ms', 200)} ms"),
            ("切片首尾留白缓冲 (vad_speech_pad_ms)", f"{getattr(config, 'vad_speech_pad_ms', 150)} ms"),
            ("相邻片段合并间隔 (merge_gap_s)", f"{getattr(config, 'merge_gap_s', 0.5)} s"),
            ("单次送模音频窗口 (max_segment_s)", f"{getattr(config, 'max_segment_s', 16.0)} s"),
            ("单条字幕目标时长 (max_cue_dur)", f"{getattr(config, 'max_cue_dur', 4.3)} s"),
            ("单条字幕最大字数 (max_cue_chars)", f"{getattr(config, 'max_cue_chars', 21)} 字"),
            ("视为停顿静音长度 (min_pause_s)", f"{getattr(config, 'min_pause_s', 0.12)} s"),
            ("字幕前后留白 (cue_pad_s)", f"{getattr(config, 'cue_pad_start_s', 0.12)} s"),
            ("CTC 逐字发声帧对齐 (use_alignment)", "启用" if use_alignment else "停用"),
            ("动态响度归一化 (enable_loudnorm)", "启用" if getattr(config, "enable_loudnorm", True) else "停用"),
            *_onset_param_pair(config, "vad_onset_pad_ms"),
            ("纯发声待核 (nonverbal_qa)", "启用" if getattr(config, "nonverbal_qa", False) else "停用"),
        ]
    return [
        ("识别方案", "Anime Whisper (litagin/anime-whisper)"),
        ("智能句级分切 (enable_sentence_split)", "启用" if getattr(config, "enable_sentence_split", True) else "停用"),
        ("动态响度归一化 (enable_loudnorm)", "启用" if getattr(config, "enable_loudnorm", False) else "停用"),
        ("VAD 语音判定阈值 (threshold)", getattr(config, "threshold", 0.30)),
        ("最短语音片段 (min_speech_ms)", f"{getattr(config, 'min_speech_ms', 120)} ms"),
        ("判定停顿静音 (min_silence_ms)", f"{getattr(config, 'min_silence_ms', 150)} ms"),
        ("首尾留白缓冲 (speech_pad_ms)", f"{getattr(config, 'speech_pad_ms', 200)} ms"),
        ("相邻片段合并间隔 (merge_gap_s)", f"{getattr(config, 'merge_gap_s', 0.3)} s"),
        ("单次送模最长秒数 (max_segment_s)", f"{getattr(config, 'max_segment_s', 12.0)} s"),
        ("合并后最短片段 (min_speech_s)", f"{getattr(config, 'min_speech_s', 0.08)} s"),
        ("字幕首尾外扩留白 (cue_pad_s)", f"{getattr(config, 'cue_pad_s', 0.02)} s"),
        ("重复抑制 n-gram (no_repeat_ngram_size)", str(ngram)),
        ("重复惩罚因子 (repetition_penalty)", str(penalty)),
        *_onset_param_pair(config, "onset_pad_ms"),
        ("句首静音拉回 (enable_start_repair)", "启用" if getattr(config, "enable_start_repair", True) else "停用"),
        ("纯发声待核 (nonverbal_qa)", "启用" if getattr(config, "nonverbal_qa", True) else "停用"),
    ]


def build_transcription_report(
    media_name: str,
    out_filename: str,
    out_path: str,
    engine_name: str,
    output_format: str,
    elapsed_time: float,
    cue_count: int,
    char_count: int,
    is_qwen: bool,
    config: object,
    is_interrupted: bool = False,
    engine_family: str | None = None,
    engine_key: str = "",
    time_slice_desc: str = "全片完整转录",
    ngram: int = 5,
    penalty: float = 1.15,
    use_alignment: bool = True,
    missed_spans: list[dict] | None = None,
    coverage_spans: list[dict] | None = None,
    segment_stats: dict | None = None,
    align_stats: dict | None = None,
) -> str:
    family = engine_family or ("qwen" if is_qwen else "whisper")
    is_qwen = family == "qwen"
    is_whisper = family == "whisper"
    finish_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    duration_str = format_duration(elapsed_time)

    lines = [
        "============================================================",
        "🎬 影片字幕转录任务详报 (Transcription Report)",
        "============================================================",
        "【任务概览】",
        *[f"• {label}：{value}" for label, value in overview_pairs(
            media_name=media_name,
            time_slice_desc=time_slice_desc,
            out_filename=out_filename,
            out_path=out_path,
            engine_name=engine_name,
            output_format=output_format,
            duration_str=duration_str,
            cue_count=cue_count,
            char_count=char_count,
            is_interrupted=is_interrupted,
            finish_time=finish_time,
        )],
        "",
        "【执行生效参数清单】",
        *[f"• {label}：{value}" for label, value in param_pairs(
            is_qwen=is_qwen, config=config, ngram=ngram,
            penalty=penalty, use_alignment=use_alignment, engine_family=family,
            engine_key=engine_key,
        )],
    ]

    visible_missed = _visible_missed_spans(missed_spans)
    coverage = list(coverage_spans or [])
    hidden = _missed_hidden_count(missed_spans)
    hallucination_drops = int((segment_stats or {}).get("hallucination_drops", 0) or 0)
    suspect_cues = int((segment_stats or {}).get("suspect_cues", 0) or 0)
    hallucination_spans = list((segment_stats or {}).get("hallucination_spans") or [])
    nonverbal_spans = list((segment_stats or {}).get("nonverbal_spans") or [])
    nonverbal = len(nonverbal_spans)
    low_confidence = len(visible_missed) + (
        0 if not is_whisper else hallucination_drops + suspect_cues
    )
    if family != "sherpa":
        low_confidence += nonverbal

    # 对用户只保留两个组：漏检（主 VAD 没切到）和低置信（切片内异常）。
    # 纯发声是低置信组里的一个 kind，单独列出「其中」而不是再加一档计数，
    # 这样 Inspector / 质检面板 / 报告三处的「低置信」是同一个数。
    low_part = f"🔎 切片内异常 {low_confidence} 处"
    if family != "sherpa" and nonverbal:
        low_part += f"（其中纯发声 {nonverbal}）"
    quality_parts = [f"📭 未覆盖空白 {len(coverage)} 处", low_part]
    lines.append("【质检速览】" + " ｜ ".join(quality_parts))
    lines.append(
        "• 两组口径：漏检 = 字幕空白里还有像语音的声音，主 VAD 没切到；"
        "低置信 = 已切片内的空结果 / 短句 / 误删 / 纯发声，默认折叠。"
    )
    if coverage or low_confidence or nonverbal:
        lines.append(
            "• 已生成可交互队列：右下角「🔎 质检待核」可逐条试听、定位、补录、确认；"
            "本报告保留为归档与一键复制用。"
        )
    else:
        lines.append(
            "• 本次没有需要人工试听复核的片段；「🔎 质检待核」仍会保留入口。"
        )
    if not is_whisper:
        # 非 Whisper 路径没有时间戳复核这一步：明确写「不启用」，避免 0 条被读成
        # 「复查过且干净」。两个中文引擎同样如此。
        lines.append(
            f"• 引擎差异：{engine_name} 只执行「🔍 可能漏句」检查；"
            "「✂️ 误删待核 / 👂 短句待确认」依赖 Anime Whisper 的时间戳复核，本引擎不启用。"
        )
    lines.append(
        "• 队列入口常驻右下角「🔎 质检」：0 处待核时显示为「✅ 质检完成」，不会因为队列为空而消失。"
    )

    coverage_total = sum(float(span.get("dur", 0.0) or 0.0) for span in coverage)
    lines.append(
        "【未覆盖空白】" + (f"{len(coverage)} 处 / {coverage_total:.1f} 秒" if coverage else "未发现")
    )
    if coverage:
        for span in coverage:
            lines.append(
                f"• {_fmt_report_time(span.get('start', 0.0))} → {_fmt_report_time(span.get('end', 0.0))}"
                f"  ({float(span.get('dur', 0.0) or 0.0):.2f}s)"
                f"  所在空白 {float(span.get('gap_dur', 0.0) or 0.0):.1f}s"
                f"  局部 VAD {float(span.get('vad_mean', 0.0) or 0.0):.2f}"
            )
    else:
        lines.append("• 未发现（>=8s 的空白里没有达到阈值的语音候选）")

    lines.append(
        "【疑似漏句区间】" + _missed_spans_headline(visible_missed)
        + ("（有声音、但两次识别都为空 → 建议试听补录）" if visible_missed else "")
    )
    if visible_missed:
        for span in visible_missed:
            # 老记录没有 peak 字段：不显示假的 1.000，避免读成「这段很响」
            peak_txt = f"  峰值 {_span_peak(span):.3f}" if "peak" in span else ""
            lines.append(
                f"• {_fmt_report_time(span.get('start', 0.0))} → {_fmt_report_time(span.get('end', 0.0))}"
                f"  ({float(span.get('dur', 0.0)):.2f}s)  {_missed_reason_label(span.get('reason', ''))}"
                f"{peak_txt}"
            )
    else:
        lines.append("• 未发现")
    if hidden:
        lines.append(
            f"• 另有 {hidden} 处峰值低于 {MISSED_MIN_PEAK} 的近静音段未展示"
            f"（多为配乐/底噪误判，已留在 .missed.json 备查）"
        )
    lines.append("【切分点吸附】" + _cut_snap_summary(segment_stats))
    lines.append("【句首补回】" + _onset_summary(segment_stats))
    lines.append("【句首静音拉回】" + _start_repair_summary(segment_stats))
    dropped_rows = _hallucination_rows(hallucination_spans, "dropped")
    suspect_rows = _hallucination_rows(hallucination_spans, "suspect")
    if not is_whisper:
        # 非 Whisper 路径没有时间戳复核这一步：不写“未发现”，避免读成“复核过且干净”
        lines.append("【幻觉门控】该引擎不启用（仅 Anime Whisper 做时间戳复核）")
    else:
        lines.append(
            "【幻觉门控】"
            + (
                f"已丢弃 {hallucination_drops} 段经时间戳复核为空的疑似幻觉"
                "（识别出过文字但复核为空，多为脑补；若你听到台词请点「恢复原句」补回）"
                if hallucination_drops
                else "未触发（没有段落复核为空被删）"
            )
        )
        lines.extend(dropped_rows)
        lines.append(
            "【幻觉复核】"
            + (
                f"{suspect_cues} 段短/低密度结果未被丢弃，建议人工核对"
                "（字幕已保留，听一遍确认保留或删除即可）"
                if suspect_cues
                else "未触发（无短段/低密度结果需要复核）"
            )
        )
        lines.extend(suspect_rows)

    headline = _align_stats_headline(align_stats, family)
    if is_interrupted and not is_whisper and align_stats:
        headline += "（统计截至中断处）"
    lines.append(("【逐字对齐】" if family == "qwen" else "【时间轴】") + headline)

    degraded_spans = list((align_stats or {}).get("spans") or [])
    for span in degraded_spans:
        lines.append(
            f"• {_fmt_report_time(span.get('start', 0.0))} → {_fmt_report_time(span.get('end', 0.0))}"
            f"  ({float(span.get('dur', 0.0)):.2f}s)  {span.get('reason', 'unknown')}"
            f"  {int(span.get('chars', 0) or 0)} 字"
        )
    total_degraded = int((align_stats or {}).get("degraded", 0) or 0)
    if total_degraded > len(degraded_spans):
        lines.append(f"• … 另有 {total_degraded - len(degraded_spans)} 段降级未列出（仅展示前 50 段）")
    elif family == "qwen" and align_stats and align_stats.get("enabled", True) and total_degraded == 0:
        lines.append("• 无降级段")

    lines.append("============================================================")
    return "\n".join(lines)


def build_report_data(
    media_name: str,
    out_filename: str,
    out_path: str,
    engine_name: str,
    output_format: str,
    elapsed_time: float,
    cue_count: int,
    char_count: int,
    is_qwen: bool,
    config: object,
    is_interrupted: bool = False,
    engine_family: str | None = None,
    engine_key: str = "",
    time_slice_desc: str = "全片完整转录",
    ngram: int = 5,
    penalty: float = 1.15,
    use_alignment: bool = True,
    missed_spans: list[dict] | None = None,
    coverage_spans: list[dict] | None = None,
    segment_stats: dict | None = None,
    align_stats: dict | None = None,
) -> dict:
    """与 `build_transcription_report` 同参数，但返回**结构化数据**。

    改造规划 §4 的要求：「`render_report_panel` 全部改为返回 JSON，渲染交给前端」。
    新前端拿 `overview` / `params` 渲染指标胶囊，拿 `sections` 渲染明细列表；
    `raw_text` 保留纯文本，供「一键复制」与归档使用，与旧界面逐字一致。

    字段口径与文本报告完全同源（`overview_pairs` / `param_pairs` / 各 `_xxx` 助手），
    所以不会出现「网页和报告对不上」。
    """
    family = engine_family or ("qwen" if is_qwen else "whisper")
    is_qwen = family == "qwen"
    is_whisper = family == "whisper"

    raw_text = build_transcription_report(
        engine_key=engine_key,
        media_name=media_name,
        out_filename=out_filename,
        out_path=out_path,
        engine_name=engine_name,
        output_format=output_format,
        elapsed_time=elapsed_time,
        cue_count=cue_count,
        char_count=char_count,
        is_qwen=is_qwen,
        engine_family=family,
        config=config,
        is_interrupted=is_interrupted,
        time_slice_desc=time_slice_desc,
        ngram=ngram,
        penalty=penalty,
        use_alignment=use_alignment,
        missed_spans=missed_spans,
        coverage_spans=coverage_spans,
        segment_stats=segment_stats,
        align_stats=align_stats,
    )

    coverage = list(coverage_spans or [])
    visible_missed = _visible_missed_spans(missed_spans)
    hidden = _missed_hidden_count(missed_spans)
    stats = segment_stats or {}
    dropped = int(stats.get("hallucination_drops", 0) or 0)
    suspect = int(stats.get("suspect_cues", 0) or 0)
    hallucination_spans = list(stats.get("hallucination_spans") or [])
    nonverbal = len(list(stats.get("nonverbal_spans") or []))
    degraded = list((align_stats or {}).get("spans") or [])
    total_degraded = int((align_stats or {}).get("degraded", 0) or 0)

    low_confidence = len(visible_missed) + (0 if not is_whisper else dropped + suspect)
    if family != "sherpa":
        low_confidence += nonverbal
    low_part = f"🔎 切片内异常 {low_confidence} 处"
    if family != "sherpa" and nonverbal:
        low_part += f"（其中纯发声 {nonverbal}）"
    quality_parts = [f"📭 未覆盖空白 {len(coverage)} 处", low_part]
    coverage_total = sum(float(span.get("dur", 0.0) or 0.0) for span in coverage)

    sections: list[dict] = [
        {
            "id": "coverage",
            "title": "未覆盖空白",
            "headline": (
                f"{len(coverage)} 处 / {coverage_total:.1f}s" if coverage else "未发现"
            ),
            "note": (
                "字幕空白里还有像语音的声音，主 VAD 没有切到 → 优先试听补录"
                if coverage
                else ""
            ),
            "empty_text": "未发现（>=8s 的空白里没有达到阈值的语音候选）",
            "items": [
                {
                    "start": float(span.get("start", 0.0) or 0.0),
                    "end": float(span.get("end", 0.0) or 0.0),
                    "dur": float(span.get("dur", 0.0) or 0.0),
                    "time_text": (
                        f"{_fmt_report_time(span.get('start', 0.0))} → "
                        f"{_fmt_report_time(span.get('end', 0.0))}"
                    ),
                    "reason": "uncovered-energy",
                    "reason_text": f"空白 {float(span.get('gap_dur', 0.0) or 0.0):.1f}s",
                    "peak": _span_peak(span) if "peak" in span else None,
                    "text": (
                        f"局部 VAD {float(span.get('vad_mean', 0.0) or 0.0):.2f}"
                        f" / VAD 峰 {float(span.get('vad_max', 0.0) or 0.0):.2f}"
                    ),
                }
                for span in coverage
            ],
        },
        {
            "id": "missed",
            "title": "疑似漏句区间",
            "headline": _missed_spans_headline(visible_missed),
            "note": "有声音、但两次识别都为空 → 建议试听补录" if visible_missed else "",
            "empty_text": "未发现",
            "hidden": hidden,
            "hidden_text": (
                f"另有 {hidden} 处峰值低于 {MISSED_MIN_PEAK} 的近静音段未展示"
                "（多为配乐/底噪误判，已留在 .missed.json 备查）"
            )
            if hidden
            else "",
            "items": [
                {
                    "start": float(span.get("start", 0.0) or 0.0),
                    "end": float(span.get("end", 0.0) or 0.0),
                    "dur": float(span.get("dur", 0.0) or 0.0),
                    "time_text": (
                        f"{_fmt_report_time(span.get('start', 0.0))} → "
                        f"{_fmt_report_time(span.get('end', 0.0))}"
                    ),
                    "reason": str(span.get("reason", "") or ""),
                    "reason_text": _missed_reason_label(span.get("reason", "")),
                    "peak": _span_peak(span) if "peak" in span else None,
                }
                for span in visible_missed
            ],
        },
        {
            "id": "cut_snap",
            "title": "切分点吸附",
            "headline": _cut_snap_summary(segment_stats),
            "items": [],
        },
        {
            "id": "onset_pad",
            "title": "句首补回",
            "headline": _onset_summary(segment_stats),
            "items": [],
        },
        {
            "id": "start_repair",
            "title": "句首静音拉回",
            "headline": _start_repair_summary(segment_stats),
            "items": [],
        },
        {
            "id": "vad_backend",
            "title": "VAD 切分器",
            "headline": _vad_backend_summary(segment_stats),
            "note": (
                "WhisperSeg 权重缺失或下载失败时会回退 Silero 20s；"
                "回退只影响本次任务，可在「设置 → 引擎与模型」预下载后重试。"
                if isinstance((segment_stats or {}).get("vad_backend"), dict)
                and (segment_stats or {}).get("vad_backend", {}).get("fallback")
                else ""
            ),
            "items": [],
        },
    ]

    if not is_whisper:
        sections.append(
            {
                "id": "hallucination",
                "title": "幻觉门控 / 复核",
                "headline": "该引擎不启用（仅 Anime Whisper 做时间戳复核）",
                "disabled": True,
                "items": [],
            }
        )
    else:
        for section_id, title, verdict, count, empty_text in (
            (
                "hallucination_dropped",
                "幻觉门控",
                "dropped",
                dropped,
                "未触发（没有段落复核为空被删）",
            ),
            (
                "hallucination_suspect",
                "幻觉复核",
                "suspect",
                suspect,
                "未触发（无短段/低密度结果需要复核）",
            ),
        ):
            rows = [s for s in hallucination_spans if str(s.get("verdict", "")) == verdict]
            sections.append(
                {
                    "id": section_id,
                    "title": title,
                    "headline": (
                        f"{count} 段"
                        + ("经时间戳复核为空被丢弃" if verdict == "dropped" else "短/低密度结果待人工核对")
                    )
                    if count
                    else empty_text,
                    "count": count,
                    "truncated": max(0, len(rows) - HALLUCINATION_SPAN_LIMIT),
                    "items": [
                        {
                            "start": float(span.get("start", 0.0) or 0.0),
                            "end": float(span.get("end", 0.0) or 0.0),
                            "dur": float(span.get("dur", 0.0) or 0.0),
                            "time_text": (
                                f"{_fmt_report_time(span.get('start', 0.0))} → "
                                f"{_fmt_report_time(span.get('end', 0.0))}"
                            ),
                            "rule": str(span.get("rule", "") or ""),
                            "rule_text": _hallucination_rule_label(span.get("rule", "")),
                            "peak": _span_peak(span) if "peak" in span else None,
                            "text": " ".join(str(span.get("text", "")).split()),
                        }
                        for span in rows[:HALLUCINATION_SPAN_LIMIT]
                    ],
                }
            )

    if family != "sherpa" or nonverbal:
        sections.append(_nonverbal_section(stats))

    align_headline = _align_stats_headline(align_stats, family)
    if is_interrupted and not is_whisper and align_stats:
        align_headline += "（统计截至中断处）"
    sections.append(
        {
            "id": "alignment",
            "title": "逐字对齐" if family == "qwen" else "时间轴精度",
            "headline": align_headline,
            "note": (
                "「段」是 VAD 切出的语音段，不是字幕条数（一段可能拆成多条字幕）："
                "✅=CTC 逐字对齐成功；○=文本里没有可对齐的发声字符（纯符号），无需对齐；"
                "⚠️=有文本但对齐头没给出可信字符时间，句内按字数比例分配；"
                "✕=没识别出文字，已剔除（其中疑似漏句会进质检队列）。"
                if family == "qwen" and align_stats
                else ""
            ),
            "total_degraded": total_degraded,
            "items": [
                {
                    "start": float(span.get("start", 0.0) or 0.0),
                    "end": float(span.get("end", 0.0) or 0.0),
                    "dur": float(span.get("dur", 0.0) or 0.0),
                    "time_text": (
                        f"{_fmt_report_time(span.get('start', 0.0))} → "
                        f"{_fmt_report_time(span.get('end', 0.0))}"
                    ),
                    "reason": str(span.get("reason", "unknown") or "unknown"),
                    "chars": int(span.get("chars", 0) or 0),
                }
                for span in degraded
            ],
        }
    )

    finish_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "overview": [
            {"label": label, "value": value}
            for label, value in overview_pairs(
                media_name=media_name,
                time_slice_desc=time_slice_desc,
                out_filename=out_filename,
                out_path=out_path,
                engine_name=engine_name,
                output_format=output_format,
                duration_str=format_duration(elapsed_time),
                cue_count=cue_count,
                char_count=char_count,
                is_interrupted=is_interrupted,
                finish_time=finish_time,
            )
        ],
        "params": [
            {"label": label, "value": value}
            for label, value in param_pairs(
                is_qwen=is_qwen,
                config=config,
                ngram=ngram,
                penalty=penalty,
                use_alignment=use_alignment,
                engine_family=family,
                engine_key=engine_key,
            )
        ],
        "quality": {
            "headline": " ｜ ".join(quality_parts),
            "coverage": len(coverage),
            "low_confidence": low_confidence,
            "missed": len(visible_missed),
            "hidden_missed": hidden,
            "dropped": dropped,
            "suspect": suspect,
            "nonverbal": nonverbal,
            "degraded": total_degraded,
            "has_findings": bool(
                coverage or len(visible_missed) or dropped or suspect or nonverbal
            ),
            # 该引擎没有「误删 / 短句」两个时间戳复核桶（Qwen 与中文引擎都是）。
            "qwen_limited": bool(not is_whisper),
            "engine_family": family,
        },
        "sections": sections,
        "raw_text": raw_text,
    }
