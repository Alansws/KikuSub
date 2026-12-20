"""劣质音频急救：从原始立体声取音，生成候选轨并逐轨送 ASR，**只生成不写字幕**。

## 为什么是「生成 / 写入彻底分离」

急救是听感问题，不是指标问题（方案 §10.4 第 7 条）：S354 实测「纯左声道」与
「左声道 + 局部归一化」CER 同为 13.3%，而用户明确偏好前者。所以程序**不推荐、
不排序、不自动写入**——只把 4 条候选摆出来，用户逐条试听，点「采纳」才动字幕。

这与旧兜底链（`core/short_clip.py`）的关系必须说清楚：

- 旧兜底是「第一个非空就 return」的**降级链**，只要低阈值那一步出了字就提前返回；
- 急救是**候选生成**，要的是全部候选，不能被短路。
- 所以急救**不**追加到 `run_fallbacks()` 链尾，它是 `core/pipeline.py` 里的一条
  独立分支；`core/short_clip.py` 一行都不改。

## 与本模块无关的东西

`load_wav_mono` / `decode_wav_16k` / `dynaudnorm` / VAD / 断句 / 整片路径
**全部不参与**急救（方案 §5）。急救从原始媒体自己取音、自己归一化，所以那些
主路径行为逐字节不变。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import retry_quality
from . import store, stereo, variants

log = logging.getLogger(__name__)

# 送 ASR 的采样率（三个引擎族的入口都按 16k 设计）。
ASR_SAMPLE_RATE = 16000
# 一次急救最多把选区拆成多少个窗口。超过这个数就按整段处理：选区太长时逐句拆
# 会让 4 条轨的模型调用量线性膨胀（方案 §10 风险 1 要求单次 2–3 秒）。
MAX_WINDOWS = 12
# 窗口的最短时长：再短的窗口模型只会吐出气声。
MIN_WINDOW_S = 0.12

#: 候选轨的展示文案（顺序由 `variants.CANDIDATE_ORDER` 决定，不排序、不推荐）。
RECIPES: dict[str, tuple[str, str]] = {
    "L": ("只留左声道", "左声道 · 峰值归一化"),
    "R": ("只留右声道", "右声道 · 峰值归一化"),
    "M_lvl": ("单声道 + 局部电平归一化", "单声道 · 0.5s 块局部归一化 · 限幅 0.9"),
    "M": ("单声道", "单声道 · 峰值归一化"),
}

BASELINE_ID = "base"
BASELINE_LABEL = "当前稿"
BASELINE_RECIPE = "原样解码（16k 单声道 + dynaudnorm）"


class RescueError(Exception):
    """可读的急救失败（服务层直接把它变成 4xx/5xx 的 detail 文案）。"""


@dataclass
class CandidateCue:
    """一条候选字幕（时间用原片绝对时间轴）。"""

    start: float
    end: float
    text: str

    def to_dict(self) -> dict:
        return {"start": round(self.start, 3), "end": round(self.end, 3), "text": self.text}


@dataclass
class Candidate:
    """一条候选轨：该轨在选区里转出的**全部**字幕 + 可试听的音频令牌。"""

    id: str
    label: str
    recipe: str
    cues: list[CandidateCue] = field(default_factory=list)
    audio_url: str = ""
    quality: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        """整轨文本（多条字幕按换行列出；界面自己决定显示几条）。"""
        return "\n".join(cue.text for cue in self.cues if cue.text)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "recipe": self.recipe,
            "text": self.text,
            "cues": [cue.to_dict() for cue in self.cues],
            "quality": dict(self.quality),
            "audio_url": self.audio_url,
        }


@dataclass
class RescueResult:
    """一次急救的全部产物。**只读**：调用方拿它组装 `job.result`，不碰会话。"""

    start: float
    end: float
    elapsed: float
    candidates: list[Candidate] = field(default_factory=list)
    baseline_audio_url: str = ""
    baseline_text: str = ""
    channels: int = 2
    channel_stats: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "kind": "audio_rescue",
            "range": {"start": round(self.start, 3), "end": round(self.end, 3)},
            "elapsed": round(self.elapsed, 2),
            "channels": int(self.channels),
            "channel_stats": dict(self.channel_stats),
            "candidates": [item.to_dict() for item in self.candidates],
            "baseline": {
                "text": self.baseline_text,
                "audio_url": self.baseline_audio_url,
            },
        }


def plan_windows(
    cues,
    start_s: float,
    end_s: float,
    *,
    max_windows: int = MAX_WINDOWS,
    min_window_s: float = MIN_WINDOW_S,
) -> list[tuple[float, float]]:
    """把选区按**现有字幕边界**切成若干窗口；没有可用的就返回整段一个窗口。

    为什么按现有字幕切：候选条要「显示该轨的全部文本（多条字幕时按换行列出）」，
    所以每轨需要按句给出多条字幕。用现有稿的边界切，切出来的条数和用户框选的
    句数一致，采纳时不会凭空多出或吃掉句子。

    边界只做夹取，不做点对齐：选区边缘被切到的句子按选区边界收边。
    """
    lo = max(0.0, float(start_s))
    hi = float(end_s)
    if hi <= lo:
        return []
    spans: list[tuple[float, float]] = []
    for cue in cues or []:
        try:
            cue_start = float(cue.start)
            cue_end = float(cue.end)
        except (TypeError, ValueError, AttributeError):
            continue
        a = max(lo, cue_start)
        b = min(hi, cue_end)
        if b - a >= min_window_s:
            spans.append((round(a, 3), round(b, 3)))
    if not spans:
        return [(round(lo, 3), round(hi, 3))]
    spans.sort()
    # 相邻窗口之间的空档补进来：不补的话模型听不到句间的连读，句首假名会被吃掉。
    merged: list[tuple[float, float]] = []
    for span in spans:
        if merged and span[0] <= merged[-1][1] + 1e-3:
            merged[-1] = (merged[-1][0], max(merged[-1][1], span[1]))
        else:
            merged.append(span)
    if len(merged) > max(1, int(max_windows)):
        return [(round(lo, 3), round(hi, 3))]
    return merged


def _slice(audio: np.ndarray, sr: int, start_s: float, end_s: float, base_s: float) -> np.ndarray:
    """按绝对时间从窗口数组里取子段（`base_s` 是这个数组的起始绝对时间）。"""
    rate = int(sr)
    lo = max(0, int(round((float(start_s) - base_s) * rate)))
    hi = min(audio.size, int(round((float(end_s) - base_s) * rate)))
    if hi <= lo:
        return np.zeros(0, dtype=np.float32)
    return np.ascontiguousarray(audio[lo:hi], dtype=np.float32)


def _rms_dbfs(samples: np.ndarray) -> float:
    if samples.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(np.square(np.asarray(samples, dtype=np.float64)))))
    if rms <= 0.0:
        return -96.0
    return max(-96.0, 20.0 * float(np.log10(rms)))


def _compute_channel_stats(data: np.ndarray) -> dict:
    """在归一化前计算原始音频的左右声道 RMS dBFS 电平与主导耳判定。"""
    arr = np.asarray(data)
    if arr.ndim == 1 or arr.shape[1] < 2:
        mono = arr[:, 0] if arr.ndim == 2 else arr
        return {
            "channels": 1,
            "dominant": "mono",
            "L_dbfs": round(_rms_dbfs(mono), 1),
            "R_dbfs": None,
            "pan_db": 0.0,
        }
    l_dbfs = round(_rms_dbfs(arr[:, 0]), 1)
    r_dbfs = round(_rms_dbfs(arr[:, 1]), 1)
    pan_db = round(l_dbfs - r_dbfs, 1)
    if pan_db >= 6.0:
        dominant = "L"
    elif pan_db <= -6.0:
        dominant = "R"
    else:
        dominant = "balanced"
    return {
        "channels": int(arr.shape[1]),
        "dominant": dominant,
        "L_dbfs": l_dbfs,
        "R_dbfs": r_dbfs,
        "pan_db": pan_db,
    }


def _enrich_effective_dominant(channel_stats: dict, candidates: Sequence[Candidate]) -> dict:
    """结合各声道识别质量 ``quality.flag`` 计算有效主导耳 ``effective_dominant``。

    纯电平 ``dominant`` 在「一耳人声 + 另一耳同响度舔耳/喘气」时会判成 ``balanced``；
    此时若单声道恰好一耳 ``clean``、另一耳 ``noisy_sfx``/``weak``/``empty``，
    则以唯一干净单声道作为 ``effective_dominant``，防止下游误信同源混音多数投票。
    """
    stats = dict(channel_stats or {})
    base = str(stats.get("dominant") or "balanced")
    if int(stats.get("channels") or 0) < 2:
        stats["effective_dominant"] = base
        return stats
    by_id = {c.id: str((c.quality or {}).get("flag") or "") for c in candidates}
    l_flag = by_id.get("L", "")
    r_flag = by_id.get("R", "")
    noisy = {"noisy_sfx", "weak", "empty"}
    if l_flag == "clean" and r_flag in noisy:
        stats["effective_dominant"] = "L"
    elif r_flag == "clean" and l_flag in noisy:
        stats["effective_dominant"] = "R"
    else:
        stats["effective_dominant"] = base
    return stats


def build_recipes(stereo_data: np.ndarray, sr: int) -> dict[str, np.ndarray]:
    """按 §2.3 的配方生成候选单声道数组（源采样率，已做各自的归一化）。

    单声道源只出 `M` / `M_lvl`：两条一模一样的按钮只会浪费用户的时间。
    """
    split = variants.channels(stereo_data)
    mono_source = variants.is_effectively_mono(stereo_data)
    out: dict[str, np.ndarray] = {}
    if not mono_source:
        # L / R 只做峰值归一化——「能不加处理就不加」（S354 用户偏好）。
        out["L"] = variants.peak_normalize(split["L"])
        out["R"] = variants.peak_normalize(split["R"])
    out["M_lvl"] = variants.local_normalize(split["M"], sr)
    out["M"] = variants.peak_normalize(split["M"])
    return out


def run_rescue(
    media_path: str | Path,
    start_s: float,
    end_s: float,
    engine,
    config=None,
    *,
    family: str = "whisper",
    cues=None,
    cancel_event=None,
    progress=None,
    window_kwargs: dict | None = None,
    baseline_wav: Path | None = None,
) -> RescueResult:
    """生成 4 条候选（单声道源 2 条）并把每条转写成字幕。**只返回，不决定。**

    参数：
    - `engine`：与整片转写同一个引擎实例（Whisper / Qwen / Sherpa 均可，
      只要实现了 `transcribe_window(audio, config=…)`）；
    - `family`：`whisper` / `qwen` / `sherpa`，决定 `transcribe_window` 的额外参数；
    - `cues`：当前稿在选区里的字幕，用来切窗口（`plan_windows`）；
    - `baseline_wav`：可选，调用方已经解好的「原样」16k wav；不传就在这里解一份。

    失败抛 :class:`RescueError`；取消抛 `core.procutil.CommandCancelled`
    （与旧兜底链同一套语义，上层不当成失败处理）。
    """
    started = time.perf_counter()
    lo = max(0.0, float(start_s))
    hi = float(end_s)
    if hi <= lo:
        raise RescueError("选区终点必须大于起点")
    if hi - lo < MIN_WINDOW_S:
        # 与 `plan_windows` 同一条下限：太短的窗口模型只会吐气声，
        # 这里先把话说明白，不把「识别失败」甩给用户。
        raise RescueError(f"选区太短（不足 {MIN_WINDOW_S:g} 秒），急救没有意义")

    def emit(ratio: float, message: str) -> None:
        if progress is not None:
            try:
                progress(max(0.0, min(1.0, float(ratio))), message)
            except Exception:  # noqa: BLE001 - 进度只是旁路，失败不能打断急救
                log.debug("急救进度回调失败", exc_info=True)

    if cancel_event is not None and cancel_event.is_set():
        from ..procutil import CommandCancelled

        raise CommandCancelled(["rescue"])

    emit(0.02, "正在从原始音轨取立体声窗…")
    source_rate = stereo.probe_sample_rate(media_path)
    channels = stereo.probe_audio_channels(media_path)
    # 取音落盘成临时文件再读进内存：这样 ffmpeg 的一次解码就够，后续全是 numpy。
    tmp_out = store.rescue_dir() / f"_src_{store.media_fingerprint(media_path)}_{int(lo * 1000)}_{int(hi * 1000)}.tmp.wav"
    try:
        stereo.extract_window(media_path, lo, hi, tmp_out, cancel_event=cancel_event)
        import soundfile as sf

        data, actual_rate = sf.read(str(tmp_out), dtype="float32", always_2d=True)
        rate = int(actual_rate or source_rate)
    except stereo.RescueAudioError as exc:
        raise RescueError(str(exc)) from exc
    finally:
        try:
            if tmp_out.exists():
                tmp_out.unlink()
        except OSError:
            pass

    if data.size == 0:
        raise RescueError("选区内没有可用的音频样本")

    emit(0.10, "正在生成候选音轨…")
    channel_stats = _compute_channel_stats(data)
    recipes = build_recipes(data, rate)

    windows = plan_windows(cues, lo, hi)
    if not windows:
        raise RescueError("选区太短，至少需要 0.12 秒")

    extra = {}
    if family == "whisper":
        extra = dict(window_kwargs or {})

    order = [key for key in variants.CANDIDATE_ORDER if key in recipes]
    total_steps = max(1, len(order) * len(windows))
    step = 0
    candidates: list[Candidate] = []
    for key in order:
        audio = recipes[key]
        try:
            token = store.write_wav(media_path, lo, hi, key, audio, rate)
        except Exception as exc:  # noqa: BLE001 - 落盘失败要说人话
            raise RescueError(f"候选音频落盘失败（{key}）：{exc}") from exc
        label, recipe = RECIPES[key]
        candidate = Candidate(
            id=key,
            label=label,
            recipe=recipe,
            audio_url=store.url_for_token(token),
        )
        for win_start, win_end in windows:
            step += 1
            emit(0.10 + 0.85 * (step / total_steps), f"正在识别候选 {key}…")
            if cancel_event is not None and cancel_event.is_set():
                from ..procutil import CommandCancelled

                raise CommandCancelled(["rescue"])
            chunk = _slice(audio, rate, win_start, win_end, lo)
            text = _transcribe(engine, chunk, rate, config, extra)
            if text:
                candidate.cues.append(
                    CandidateCue(start=round(win_start, 3), end=round(win_end, 3), text=text)
                )
        candidate.quality = _quality(candidate.cues)
        candidates.append(candidate)

    emit(0.97, "正在准备对照组音频…")
    baseline_url = ""
    try:
        baseline_path = baseline_wav or _decode_baseline(media_path, lo, hi, cancel_event=cancel_event)
        token = store.copy_into(media_path, lo, hi, "baseline", baseline_path)
        baseline_url = store.url_for_token(token)
    except Exception:  # noqa: BLE001 - 对照组只是试听辅助，失败不该让整次急救失败
        log.warning("急救对照组音频准备失败（不影响候选）", exc_info=True)

    try:
        store.prune()
    except Exception:  # noqa: BLE001
        log.debug("急救候选目录清理失败", exc_info=True)

    elapsed = time.perf_counter() - started
    emit(1.0, "候选已就绪")
    log.info(
        "音频急救完成 | %s | %.2fs-%.2fs | 轨=%s | 窗口=%s | %.2fs",
        Path(str(media_path)).name,
        lo,
        hi,
        ",".join(item.id for item in candidates),
        len(windows),
        elapsed,
    )
    channel_stats = _enrich_effective_dominant(channel_stats, candidates)
    return RescueResult(
        start=round(lo, 3),
        end=round(hi, 3),
        elapsed=elapsed,
        candidates=candidates,
        baseline_audio_url=baseline_url,
        channels=int(channels or (2 if not variants.is_effectively_mono(data) else 1)),
        channel_stats=channel_stats,
    )


def _transcribe(engine, chunk: np.ndarray, rate: int, config, extra: dict) -> str:
    """一条候选窗口送 `transcribe_window`，返回去空白文本。

    候选已经归一化过，这里只做重采样——**不再**做任何增益（那会把「有处理 /
    没处理」的差别抹平，而那正是用户在听的差别）。
    """
    if chunk.size == 0:
        return ""
    audio = variants.mix_for_asr(chunk, rate, ASR_SAMPLE_RATE)
    if audio.size == 0:
        return ""
    window = getattr(engine, "transcribe_window", None)
    if not callable(window):
        raise RescueError("当前引擎没有窗口直送入口（transcribe_window），无法做音频急救")
    try:
        text = window(audio, config=config, **extra)
    except TypeError:
        # 有的替身 / 旧实现只接受位置参数与 audio。
        text = window(audio)
    return str(text or "").strip()


def _quality(cues: list[CandidateCue]) -> dict:
    """零正文质量标签（复用 `core/retry_quality`，与质检队列同一口径）。"""
    quality = retry_quality.assess_retry_cues(cues)
    flag = str(quality.get("quality_flag") or "empty")
    return {
        "flag": flag,
        "blank": not any(cue.text for cue in cues),
        "nonverbal": flag == "noisy_sfx",
        "repetitive": flag == "repetitive",
        "sfx_moan_count": int(quality.get("sfx_moan_count") or 0),
        "cue_count": int(quality.get("cue_count") or 0),
    }


def _decode_baseline(media_path, lo: float, hi: float, *, cancel_event=None) -> Path:
    """「原样」对照音频：与整片主路径**同一条** 16k 单声道 + dynaudnorm 解码。

    这不是候选，只是让用户能在候选条里 A/B 对比「处理前 vs 处理后」。
    """
    from ..audio_cache import ensure_wav

    return ensure_wav(
        media_path,
        loudnorm=True,
        start=lo,
        end=hi,
        cancel_event=cancel_event,
    )


__all__ = [
    "ASR_SAMPLE_RATE",
    "BASELINE_ID",
    "BASELINE_LABEL",
    "BASELINE_RECIPE",
    "Candidate",
    "CandidateCue",
    "MAX_WINDOWS",
    "MIN_WINDOW_S",
    "RECIPES",
    "RescueError",
    "RescueResult",
    "build_recipes",
    "plan_windows",
    "run_rescue",
]
