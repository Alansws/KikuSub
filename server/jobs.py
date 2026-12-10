"""异步任务：转写任务的注册、进度广播、取消。

替代旧实现里 `manual_transcode_proxy_generator` / `transcribe_media` 那套
「Gradio 流式生成器 + queue.Queue」的写法。职责分工：

- 编排在 `core.pipeline`（与旧界面共用同一份）；
- 这里只管任务生命周期与事件分发：线程里跑 pipeline，进度转成事件推给订阅者；
- 单槽并发沿用 `core.jobs.JobRegistry`（这套并发加固已经是对的，别改）。

**为什么要保留事件历史**：WebSocket 可能在任务开跑之后才连上（前端先发 POST 再开
WS，中间有几十毫秒），新订阅者必须先收到一条快照，否则界面会一直停在 0%。
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from core import proxy
from core.jobs import CancelToken, JobBusy, JobRegistry
from core.procutil import CommandCancelled
from core.paths import OUTPUT_DIR

log = logging.getLogger("kikusub.server.jobs")

EVENT_HISTORY = 200
JOB_RETENTION = 64

# 终态事件：订阅者收到这些就可以关掉连接了。
TERMINAL_EVENTS = {"done", "error", "cancelled"}
_PROGRESS_SEG_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*(段|条|批|窗)")
_PASS_PREFIX_RE = re.compile(r"(\[\d+/\d+\])")


def _range_replaces_cue(cue, start_s: float, limit: float) -> bool:
    """判断旧字幕是否真的被这次区间重转“覆盖”，而不是只在边缘被切到。

    旧逻辑是 ``cue.end <= start + 0.02 or cue.start >= limit - 0.02``，
    只要区间跨过句子的第一个字，整句就会被删掉。QA「补录」的区间末通常只比
    下一句开头多 0.2–0.3s 的 padding；这会把下一句整条误删。

    这里沿用 ``_audit_cue_overlaps`` 的口径：覆盖超过该句一半，或这句话的
    中点落在区间内，才算替换；只在边缘被切到的小比例重叠必须保留。
    """
    overlap = min(float(cue.end), limit) - max(float(cue.start), start_s)
    if overlap <= 0:
        return False
    cue_dur = max(0.001, float(cue.end) - float(cue.start))
    midpoint = (float(cue.start) + float(cue.end)) / 2.0
    return overlap / cue_dur >= 0.5 or (start_s <= midpoint <= limit)


def _range_similarity(
    old_cues,
    fresh_cues,
    start_s: float | None,
    end_s: float | None,
) -> tuple[int, float | None]:
    """比较旧字幕区间与本次新识别字幕的覆盖条数和文本相似度（不改写会话）。"""
    if start_s is None:
        return 0, None
    limit = end_s if end_s is not None else float("inf")
    old_in_range = [cue for cue in old_cues if _range_replaces_cue(cue, start_s, limit)]
    old_text = "".join(str(cue.text or "").strip() for cue in old_in_range)
    new_text = "".join(str(cue.text or "").strip() for cue in fresh_cues)
    if not old_text and not new_text:
        ratio = 1.0
    elif not old_text or not new_text:
        ratio = 0.0
    else:
        ratio = round(difflib.SequenceMatcher(None, old_text, new_text).ratio(), 4)
    return len(old_in_range), ratio


_CLAMP_TRIM_RE = re.compile(r"[\.\-—―~～♪♫\"'`]+")


def _clean_text_key(text: str) -> str:
    """轻量文本归一：去标点空白 + 片假名转平假名，用于邻句泄露与去重比对。"""
    from core.dual_review import compare_key, fold_kana

    return _CLAMP_TRIM_RE.sub("", fold_kana(compare_key(text, ignore_punct=True)))


def _clip_retry_request_to_gap(
    review_cues,
    start_s: float,
    end_s: float,
    *,
    pad_s: float = 0.05,
    min_gap_s: float = 0.6,
) -> tuple[float, float, bool]:
    """短选区 retry 音频窗安全边界保护。

    当请求 `[start_s, end_s]` 轻微切入未被 `_range_replaces_cue` 判定替换的邻句、
    且内部剩余空档 >= `min_gap_s` 时，将送入 ASR 的实际起止夹紧到
    `[left.end + pad_s, right.start - pad_s]`，从源头杜绝引擎听到邻句尾巴。
    """
    if not review_cues or end_s <= start_s:
        return start_s, end_s, False
    kept = [cue for cue in review_cues if not _range_replaces_cue(cue, start_s, end_s)]
    new_s = float(start_s)
    new_e = float(end_s)
    left_clips = [
        float(c.end) for c in kept if float(c.start) < start_s < float(c.end)
    ]
    if left_clips:
        new_s = max(left_clips) + pad_s
    right_clips = [
        float(c.start) for c in kept if float(c.start) < end_s < float(c.end)
    ]
    if right_clips:
        new_e = min(right_clips) - pad_s
    if (new_s > start_s or new_e < end_s) and (new_e - new_s) >= min_gap_s:
        return round(new_s, 3), round(new_e, 3), True
    return start_s, end_s, False


def _clamp_fresh_to_kept(
    kept,
    fresh,
    *,
    min_dur: float = 0.25,
    max_eaten_ratio: float = 0.60,
    strict: bool = True,
):
    """将局部重识出的新句边界夹紧到邻近保留句之间，并拦截残片/邻句尾音泄露/邻句重复。

    三道安全护栏（`strict=True` 时生效，面向短选区补漏，不影响整章正式转写）：
    1. **夹紧过量丢弃**：若夹紧后 `e - s < min_dur`（默认 0.25s）、`s >= e` 或被左右
       `kept` 吃掉比例 > 60%，直接丢弃碎片，不再反向拉长制造 50ms 幽灵条；
    2. **跨界文本泄露拦截**：若原始区间侵入左/右 `kept` 邻句超过 0.05s，且归一化文本
       与被侵入邻句相似度 >= 0.55、为其前缀/尾缀、或仅为 <=3 字短句，判为泄露并丢弃；
    3. **邻句严格去重**：即使未发生时间侵入，若夹紧后与紧邻 `kept` 间隔 <= 0.5s 且
       归一化文本完全一致或为其 >=3 字前缀/尾缀，丢弃。
    """
    from core.subtitles import SubtitleCue

    if not kept or not fresh:
        return list(fresh)
    effective_min_dur = float(min_dur) if strict else 0.05
    out = []
    for cue in fresh:
        s0, e0 = float(cue.start), float(cue.end)
        orig_dur = max(0.0, e0 - s0)
        s, e = s0, e0
        covered = False
        invaded_neighbors = []
        for other in kept:
            os, oe = float(other.start), float(other.end)
            # 完全落入某条保留句内部
            if os <= s0 and oe >= e0:
                covered = True
                break
            # 左邻句尾巴探入新句开头
            if oe > s and os < s:
                if s0 < oe - 0.05:
                    invaded_neighbors.append(other)
                s = oe
            # 右邻句开头探入新句结尾
            if os < e and oe > e:
                if e0 > os + 0.05:
                    invaded_neighbors.append(other)
                e = os
        if covered or s >= e:
            continue

        clamped_dur = e - s
        if clamped_dur < effective_min_dur:
            continue
        if strict and orig_dur > 0.0 and (orig_dur - clamped_dur) / orig_dur > max_eaten_ratio:
            continue

        if strict:
            fk = _clean_text_key(cue.text)
            if invaded_neighbors:
                leaked = False
                for nb in invaded_neighbors:
                    nk = _clean_text_key(nb.text)
                    if not fk:
                        leaked = True
                        break
                    if len(fk) <= 3:
                        leaked = True
                        break
                    if nk:
                        sim = difflib.SequenceMatcher(None, fk, nk, autojunk=False).ratio()
                        if (
                            sim >= 0.55
                            or nk.endswith(fk)
                            or nk.startswith(fk)
                            or fk.endswith(nk)
                            or fk.startswith(nk)
                        ):
                            leaked = True
                            break
                if leaked:
                    continue

            if fk:
                dup = False
                for other in kept:
                    gap = max(0.0, s - float(other.end), float(other.start) - e)
                    if gap > 0.5:
                        continue
                    nk = _clean_text_key(other.text)
                    if not nk:
                        continue
                    if fk == nk or (len(fk) >= 3 and (nk.endswith(fk) or nk.startswith(fk))):
                        dup = True
                        break
                if dup:
                    continue

        out.append(SubtitleCue(round(s, 3), round(e, 3), cue.text))
    return out


def merge_replace_range(
    review_cues,
    fresh,
    start_s: float,
    end_s: float | None,
    *,
    strict_clamp: bool = True,
):
    """``replace_range`` 的纯函数版本：只替换真正被区间覆盖的旧字幕，并对新句做邻句边界避让。"""
    from core.cues import _unique_sorted_cues

    limit = end_s if end_s is not None else float("inf")
    kept = [cue for cue in review_cues if not _range_replaces_cue(cue, start_s, limit)]
    clamped = _clamp_fresh_to_kept(kept, fresh, strict=strict_clamp)
    # 空文本分两种，必须区别对待（2026-12-11 顺查）：
    # - **旧表里的**空条是用户点「添加空字幕」的占位条，还没打字，必须活下来；
    #   旧实现让它过一遍过滤空文本的函数，于是插一条空字幕之后，任何一次不相干的
    #   区间操作（急救采纳 / 转写选区 / 追加转写）都会把它静默删掉。
    # - **新句里的**空文本是「这条轨没听出字」，仍然丢掉——那不是占位条。
    clamped = [cue for cue in clamped if str(cue.text or "").strip()]
    return _unique_sorted_cues([*kept, *clamped], keep_empty=True)


def first_cue_in_range(cues, start_s: float, end_s: float | None) -> int | None:
    """时间轴里第一条与区间真正重叠的字幕（0 基）。

    区间起点带 padding，可能落在新句之前；如果前端只按 ``start_s`` 跳转，
    ``play.time`` 不在任何 cue 里，表格与检查器就不会同步。
    """
    limit = end_s if end_s is not None else float("inf")
    for index, cue in enumerate(cues):
        if float(cue.end) > start_s and float(cue.start) < limit:
            return index
    return None


def target_cue_index(merged, fresh, start_s: float, end_s: float | None) -> int | None:
    """这次局部转写完成后，核对台应该选中的那一条在合并时间轴里的下标。

    优先认 ``fresh``（这次模型真正转出来的）里的第一条：区间边缘可能留着上一句
    的尾巴，直接扫 ``merged`` 会选中邻句，而不是用户期待的新句。
    """
    fresh_hit = first_cue_in_range(fresh, start_s, end_s)
    if fresh_hit is not None:
        wanted = fresh[fresh_hit]
        limit = end_s if end_s is not None else float("inf")
        for index, cue in enumerate(merged):
            if (
                cue.start == wanted.start
                and cue.end == wanted.end
                and cue.text == wanted.text
            ):
                return index
        # 若新句经过邻句边界夹紧，起止时间会微调，按文本 + 区间命中定位
        for index, cue in enumerate(merged):
            if (
                cue.text == wanted.text
                and float(cue.end) > start_s
                and float(cue.start) < limit
            ):
                return index
    return first_cue_in_range(merged, start_s, end_s)


class JobNotFound(KeyError):
    pass


class JobConflict(RuntimeError):
    """已有重任务在跑（单槽约束）。"""


@dataclass
class JobRecord:
    id: str
    kind: str
    status: str = "queued"
    ratio: float = 0.0
    percent: int = 0
    stage: str = ""
    error: str = ""
    result: dict | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    scope_label: str = ""
    model: str = ""
    cancelable: bool = True
    eta_s: float | None = None
    rate_label: str = ""
    _seg_key: str = field(default="", repr=False)
    _seg_samples: deque = field(default_factory=lambda: deque(maxlen=10), repr=False)
    token: CancelToken | None = None
    events: deque = field(default_factory=lambda: deque(maxlen=EVENT_HISTORY))
    # 订阅者 = (队列, 该订阅者所在的事件循环)。必须逐订阅者记录循环：
    # 建任务的请求循环和等 WS 帧的循环不一定是同一个（测试客户端甚至是每请求一个）。
    subscribers: list[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = field(default_factory=list)
    loop: asyncio.AbstractEventLoop | None = None

    def update_telemetry(self, ratio: float, stage: str, *, now: float | None = None) -> None:
        """按阶段内段/条数滑动窗口（兜底比例）推算吞吐速率与剩余时间 ETA。"""
        ts = float(now if now is not None else time.time())
        elapsed = max(0.0, ts - self.started_at) if self.started_at else 0.0
        m = _PROGRESS_SEG_RE.search(str(stage or ""))
        if m:
            done = int(m.group(1))
            total = int(m.group(2))
            unit = m.group(3)
            pm = _PASS_PREFIX_RE.search(str(stage or ""))
            pass_tag = pm.group(1) if pm else ""
            key = f"{pass_tag}:{total}:{unit}"
            if key != self._seg_key:
                self._seg_key = key
                self._seg_samples.clear()
                if done >= 0:
                    self._seg_samples.append((ts, done))
            elif not self._seg_samples or done > self._seg_samples[-1][1]:
                self._seg_samples.append((ts, done))
            if len(self._seg_samples) >= 2 and total > 0:
                dt = self._seg_samples[-1][0] - self._seg_samples[0][0]
                dd = self._seg_samples[-1][1] - self._seg_samples[0][1]
                if dt > 0.05 and dd > 0:
                    rate = dd / dt
                    self.rate_label = (
                        f"{rate:.1f} {unit}/秒" if rate >= 0.5 else f"{rate * 60.0:.1f} {unit}/分"
                    )
                    rem = max(0, total - done)
                    if pass_tag == "[1/2]":
                        self.eta_s = round((rem + total) / rate, 1)
                    else:
                        self.eta_s = round(rem / rate, 1)
                    return
        if ratio > 0.03 and ratio < 1.0 and elapsed >= 2.0:
            self.eta_s = round(min(36000.0, elapsed * (1.0 - ratio) / ratio), 1)
        elif ratio >= 1.0:
            self.eta_s = 0.0

    def snapshot(self) -> dict:
        elapsed_s = (
            round(max(0.0, (self.finished_at or time.time()) - self.started_at), 2)
            if self.started_at
            else 0.0
        )
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "ratio": self.ratio,
            "percent": self.percent,
            "stage": self.stage,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed": elapsed_s,
            "elapsed_s": elapsed_s,
            "eta_s": 0.0 if self.finished_at else self.eta_s,
            "rate_label": self.rate_label,
            "scope_label": self.scope_label,
            "model": self.model,
            "cancelable": bool(self.cancelable and not self.finished_at and self.status in {"queued", "running"}),
            "result": self.result,
        }


class JobManager:
    def __init__(
        self,
        output_dir: Path | None = None,
        runner=None,
        on_heavy_job=None,
        idle_releaser=None,
        engine_resolver=None,
        settings_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, JobRecord] = {}
        self._registry = JobRegistry()
        self._output_dir = Path(output_dir or OUTPUT_DIR)
        # 应用设置的位置：AI 润色要读 `lexicon_inject` 决定要不要注入个人词库。
        # 由 `create_app` 传进来（测试里指向 tmp），不在这里再猜一次。
        self._settings_path = Path(settings_path) if settings_path else None
        # 可注入的编排入口：默认走 core.pipeline（**延迟导入**——它会把 torch 拉进来，
        # 而服务层启动时不该付这 7 秒），测试里换成替身。
        self._runner = runner
        # 重任务开跑前让路：TTS 的克隆模型和 ASR 抢同一块统一内存，转写/导出前
        # 必须先卸载。这里用回调而不是直接 import core.tts，避免服务层耦合。
        self._on_heavy_job = on_heavy_job
        # ASR 引擎的空闲卸载：换引擎复核不该句句冷启动，也不该两个引擎常驻。
        # 默认不自动起线程，第一次 touch 时才起（测试里不会凭空多线程）。
        from core.engine_idle import EngineIdleReleaser

        self._idle = idle_releaser or EngineIdleReleaser()
        # 复核要拿到「另一个引擎」的实例；默认走 core.pipeline 的进程内单例，
        # 测试里换成替身（替身只需实现 transcribe_window）。
        self._engine_resolver = engine_resolver

    @property
    def idle(self):
        return self._idle

    # -- 生命周期 -----------------------------------------------------------

    def start_transcribe(
        self,
        request,
        *,
        session=None,
        apply: str = "replace",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        checkpoint_label: str | None = None,
        actor: str = "",
        scope_label: str = "",
        reject_noisy: bool = False,
        reject_weak: bool = False,
        drop_noisy_cues: bool = False,
    ) -> JobRecord:
        from core import engines as engine_registry

        eng_key = str(getattr(request, "engine_key", "") or "")
        eng_label = engine_registry.get(eng_key).short_label if eng_key in engine_registry.KEYS else eng_key
        eff_scope = str(scope_label or "").strip()
        if not eff_scope and session is not None and isinstance(getattr(session, "active_scope", None), dict):
            eff_scope = str(session.active_scope.get("label") or "").strip()
        job = self._launch(
            "transcribe",
            str(request.media_path.name),
            session_id,
            loop,
            scope_label=eff_scope,
            model=eng_label,
        )
        self._spawn(
            self._run_transcribe,
            job,
            request,
            session,
            apply,
            checkpoint_label,
            actor,
            reject_noisy,
            reject_weak,
            drop_noisy_cues,
        )
        return job

    def start_dual(
        self,
        primary_request,
        secondary_request,
        *,
        session=None,
        apply: str = "replace",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        actor: str = "",
        scope_label: str = "",
    ) -> JobRecord:
        """一个 job 内顺序跑两个引擎：Pass A 主稿，Pass B 第二列只读。"""
        from core import engines as engine_registry

        primary = engine_registry.get(primary_request.engine_key).short_label
        secondary = engine_registry.get(secondary_request.engine_key).short_label
        eff_scope = str(scope_label or "").strip()
        if not eff_scope and session is not None and isinstance(getattr(session, "active_scope", None), dict):
            eff_scope = str(session.active_scope.get("label") or "").strip()
        job = self._launch(
            "dual",
            f"{primary} → {secondary}",
            session_id,
            loop,
            scope_label=eff_scope,
            model=f"{primary} → {secondary}",
        )
        self._spawn(self._run_dual, job, primary_request, secondary_request, session, apply, actor)
        return job

    def start_compare(
        self,
        media_path: Path,
        engine_key: str,
        engine_config,
        windows: list[dict],
        *,
        media_id: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
        separate_vocals: bool = False,
    ) -> JobRecord:
        """用另一个引擎把若干字幕窗口各听一遍；只回文本，不落盘、不写回会话。

        与转写共用单槽：它同样要吃满 GPU。结果不进 `session.cues`——采用哪一份是
        用户在核对台的决定，服务端不替用户改字幕。

        ``separate_vocals=True`` 时每个窗口先跑 Demucs，只用分离人声送识别
        （CLI `kikusub listen --separate`）。分离缓存按窗口区间复用。
        """
        from core import engines as engine_registry

        name = engine_registry.get(engine_key).label
        job = self._launch("compare", f"{name} × {len(windows)} 条", session_id, loop)
        self._spawn(
            self._run_compare,
            job,
            Path(media_path),
            engine_key,
            engine_config,
            windows,
            media_id,
            separate_vocals,
        )
        return job

    def start_proxy(
        self,
        media_path: Path,
        *,
        media_id: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """压制 480p 监看代理。与转写共用单槽：两者都吃满 CPU/GPU，不能并行。"""
        job = self._launch("proxy", Path(media_path).name, session_id, loop)
        self._spawn(self._run_proxy, job, Path(media_path), media_id)
        return job

    def start_download(
        self,
        engine_key: str,
        *,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """下载/补齐某个引擎的模型权重。

        与转写共用单槽：下载会持续吃网络与磁盘，和转写并跑只会让两边都变慢。
        """
        job = self._launch("download", engine_key, session_id, loop)
        self._spawn(self._run_download, job, engine_key)
        return job

    # -- 成片导出 ------------------------------------------------------------

    def start_export(
        self,
        *,
        media_path: Path,
        info,
        options,
        cues,
        translation_texts: list[str] | None,
        out_dir: Path,
        chapters: list | None = None,
        session=None,
        actor: str = "",
        scope_label: str = "",
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """导出带字幕的成片。与转写共用单槽：编码会吃满 CPU/GPU。"""
        job = self._launch(
            "export",
            Path(media_path).name,
            session_id,
            loop,
            scope_label=str(scope_label or "").strip(),
            model=str(getattr(options, "codec", "") or "ffmpeg"),
        )
        self._spawn(
            self._run_export,
            job,
            Path(media_path),
            info,
            options,
            list(cues),
            list(translation_texts or []),
            Path(out_dir),
            list(chapters or []),
            session,
            actor,
        )
        return job

    def _run_export(
        self,
        job: JobRecord,
        media_path: Path,
        info,
        options,
        cues,
        translation_texts: list[str],
        out_dir: Path,
        chapters: list | None = None,
        session=None,
        actor: str = "",
    ) -> None:
        from core import video_export

        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        try:
            def on_progress(ratio: float, stage: str, extra: dict) -> None:
                ratio = max(job.ratio, max(0.0, min(1.0, float(ratio))))
                job.ratio = ratio
                job.percent = int(ratio * 100)
                job.stage = str(stage or job.stage)
                payload = {
                    "type": "progress",
                    "ratio": round(ratio, 4),
                    "percent": job.percent,
                    "stage": job.stage,
                    "job_percent": job.percent,
                }
                if extra.get("out_s") is not None:
                    payload["out_s"] = round(float(extra["out_s"]), 2)
                if extra.get("speed"):
                    payload["speed"] = str(extra["speed"])
                # 按章拆分：把当前章号 / 章名透传给进度卡（单文件导出时为空）。
                for key in ("batch_index", "batch_total", "current_label", "eta_s", "avg_speed"):
                    if extra.get(key) is not None:
                        payload[key] = extra[key]
                self._emit(job, payload)

            result = video_export.run_export(
                media_path,
                cues,
                info,
                options,
                out_dir,
                translation_texts=translation_texts,
                chapters=list(chapters or []),
                on_progress=on_progress,
                cancel_event=job.token,
            )
            job.ratio = 1.0
            job.percent = 100
            outputs = list(result.get("outputs") or [])
            job.stage = f"已按章导出 {len(outputs)} 个文件" if len(outputs) > 1 else "成片已导出"
            job.result = result
            job.status = "done"
            job.finished_at = time.time()
            if actor and session is not None:
                session.note_activity(
                    source=actor,
                    label=(
                        f"导出成片完成：{result.get('name') or Path(media_path).name}"
                        f"（按章拆分 {len(outputs)} 个文件）"
                        if len(outputs) > 1
                        else f"导出成片完成：{result.get('name') or Path(media_path).name}"
                    ),
                    category="export",
                    stage="export",
                    scope_label=job.scope_label,
                    delta=f"{float(result.get('size') or 0) / 1024**2:.1f} MB",
                )
            self._emit(job, {"type": "done", "job": job.snapshot()})
            log.info(
                "成片导出完成 | job=%s | %s | %.1f MB | %.1fs%s",
                job.id,
                result.get("name"),
                float(result.get("size") or 0) / 1024**2,
                float(result.get("elapsed") or 0),
                f" | 按章拆分 {len(outputs)} 个文件" if len(outputs) > 1 else "",
            )
        except CommandCancelled:
            job.status = "cancelled"
            job.error = "任务已取消"
            job.finished_at = time.time()
            self._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = str(exc) or exc.__class__.__name__
            job.finished_at = time.time()
            log.warning("成片导出失败 | job=%s | %s", job.id, job.error)
            self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        finally:
            self._registry.finish(job.token)

    # -- AI 生成（润色 / 翻译）----------------------------------------------

    def start_ai_polish(
        self,
        *,
        session,
        config,
        chunk_cues: int,
        context_cues: int,
        lang: str,
        source_path: str,
        out_path: Path,
        dual: bool = False,
        cue_span: tuple[int, int] | None = None,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """生成一份润色提案。

        与转写共用单槽：真跑起来也是长时间把机器占住，而且会读写同一个会话。
        ``config`` 里带着 api_key，**只作为线程参数存在**，绝不进 JobRecord。
        """
        job = self._launch("ai-polish", "AI 润色", session_id, loop)
        self._spawn(
            self._run_ai_generation,
            job,
            session,
            config,
            {
                "kind": "polish",
                "lang": lang,
                "chunk_cues": chunk_cues,
                "context_cues": context_cues,
                "source_path": source_path,
                "dual": bool(dual),
                "cue_span": cue_span,
            },
            out_path,
        )
        return job

    def start_ai_translate(
        self,
        *,
        session,
        config,
        dst_lang: str,
        chunk_cues: int,
        context_cues: int,
        source_path: str,
        out_path: Path,
        cue_span: tuple[int, int] | None = None,
        indices: list[int] | None = None,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """生成一份翻译提案（只产提案，落轨由 /api/translations 负责）。"""
        job = self._launch("ai-translate", "AI 翻译", session_id, loop)
        self._spawn(
            self._run_ai_generation,
            job,
            session,
            config,
            {
                "kind": "translate",
                "dst_lang": dst_lang,
                "chunk_cues": chunk_cues,
                "context_cues": context_cues,
                "source_path": source_path,
                "cue_span": cue_span,
                "indices": list(indices) if indices else None,
            },
            out_path,
        )
        return job

    def _write_partial_ai_proposal(
        self,
        job: JobRecord,
        exc: BaseException,
        ctx: dict,
        out_path: Path,
    ) -> Path | None:
        """把取消时已完成的分块落成一份**部分提案**；没有已完成块时返回 None。

        「部分」体现在两处：`proposal["partial"] = True`，以及未完成条目的
        `note` 写成「未完成（已停止）」。应用链路照常，因为 `after == before`
        的条目本来就不会改动任何东西。
        """
        from core import ai_polish
        from core.textio import write_text_atomic

        partial = getattr(exc, "partial", None)
        if not partial or not ctx:
            return None
        try:
            proposal = ai_polish.build_partial_proposal(
                ctx["texts"],
                partial,
                ctx["cfg"],
                lang=str(ctx["kwargs"].get("lang") or "ja"),
                entry=str(ctx["kwargs"].get("entry") or "in-app"),
                source_path=str(ctx["kwargs"].get("source_path") or ""),
                texts_b=ctx["kwargs"].get("texts_b"),
                cue_span=ctx["kwargs"].get("cue_span"),
                total_chunks=max(1, len(partial)),
            )
        except Exception:  # noqa: BLE001 - 写部分提案失败不能盖掉「已取消」这个事实
            log.warning("部分提案组装失败 | job=%s", job.id, exc_info=True)
            return None
        if not proposal:
            return None
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(out_path, ai_polish.proposals.dump_proposal(proposal))
        except Exception:  # noqa: BLE001
            log.warning("部分提案写盘失败 | job=%s | %s", job.id, out_path, exc_info=True)
            return None
        return out_path

    def _run_ai_generation(
        self,
        job: JobRecord,
        session,
        config,
        params: dict,
        out_path: Path,
    ) -> None:
        from core import (
            ai_client,
            ai_polish,
            ai_proposal,
            ai_translate,
            glossary as glossary_store,
            lexicon as lexicon_store,
            sensitive as sensitive_mode,
            settings as settings_store,
        )
        from core.textio import write_text_atomic

        kind = str(params.get("kind") or "polish")
        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        all_cues = list(getattr(session, "review_cues", []) or [])
        total_cues = len(all_cues)
        span = params.get("cue_span")
        if span and total_cues > 0:
            first = max(1, min(int(span[0]), total_cues))
            last = max(first, min(int(span[1]), total_cues))
        else:
            first, last = 1, total_cues
        # 片段模式：这一段的文本就是提案的 source（digest 只绑这一段），
        # items 的 i 仍是全片序号（界面 #i / 分段回填同一坐标系）。
        cue_span = (first, last) if (first, last) != (1, total_cues) else None
        cues = all_cues[first - 1 : last]
        texts = [cue.text for cue in cues]

        def progress(ratio: float, stage: str) -> None:
            self._progress(job, ratio, stage)

        # 取消时用它把「已完成的分块」写成部分提案（清单 §2.1：取消不作废）。
        partial_ctx: dict = {}

        # 单槽必须占到最后一步（含写盘）才释放：中途放开会让新任务踩进同一个会话。
        try:
            if not texts:
                raise ai_client.AiError("当前没有可处理的字幕")
            user_glossary_entries = glossary_store.load_glossary(
                getattr(config, "output_dir", out_path.parent),
                getattr(session, "media_path", "") or "",
            )
            user_glossary = [entry.to_dict() for entry in user_glossary_entries]
            # 个人词库：只有开关为 `polish` 且本批次真有命中时才带上块；翻译路径
            # 恒为空（执行方案 §2.6 的 D-3：翻译最怕串题材）。
            lexicon_block = ""
            if kind != "translate":
                current = (
                    settings_store.load_settings(self._settings_path)
                    if self._settings_path
                    else settings_store.load_settings()
                )
                if str(current.get("lexicon_inject") or "off") == "polish":
                    hits = lexicon_store.match_cards(texts).get("items") or []
                    by_id = {card.id: card for card in lexicon_store.load_cards()}
                    full = [
                        {"card": by_id[str(item.get("id"))].to_dict(), "count": item.get("count")}
                        for item in hits
                        if str(item.get("id") or "") in by_id
                    ]
                    if full:
                        is_sensitive = (
                            getattr(session, "mode", "") == sensitive_mode.MODE_SENSITIVE
                        )
                        lexicon_block = lexicon_store.format_prompt_block(
                            full, sensitive=is_sensitive
                        )
                        log.info(
                            "lexicon_inject count=%d sensitive=%s",
                            len(full),
                            is_sensitive,
                        )
            if kind == "translate" and params.get("indices"):
                target_indices = [
                    int(i) for i in params["indices"] if 1 <= int(i) <= total_cues
                ]
                if not target_indices:
                    raise ai_client.AiError("没有可补译的字幕条目")
                gap_texts = [all_cues[i - 1].text for i in target_indices]
                proposal, warnings, _glossary = ai_translate.run_translate(
                    gap_texts,
                    config,
                    dst_lang=str(params.get("dst_lang") or ""),
                    chunk_cues=int(params.get("chunk_cues") or 120),
                    context_cues=int(params.get("context_cues") or 0),
                    source_path=str(params.get("source_path") or ""),
                    user_glossary=user_glossary,
                    cancel=job.token,
                    on_progress=progress,
                )
                gap_items = [
                    {
                        "i": target_indices[idx],
                        "before": gap_texts[idx],
                        "after": item["after"],
                    }
                    for idx, item in enumerate(proposal["items"])
                ]
                job.ratio = 1.0
                job.percent = 100
                job.stage = "补译建议已生成"
                job.result = {
                    "gap": True,
                    "kind": "translate",
                    "dst_lang": str(proposal.get("dst_lang") or ""),
                    "indices": target_indices,
                    "items": gap_items,
                    "count": len(gap_items),
                    "warnings": list(warnings or [])[:5],
                    "pending_apply": True,
                }
                job.status = "done"
                job.finished_at = time.time()
                self._emit(job, {"type": "done", "job": job.snapshot()})
                log.info(
                    "AI 补译完成 | job=%s | %d 条",
                    job.id,
                    len(gap_items),
                )
                return
            if kind == "translate":
                proposal, warnings, _glossary = ai_translate.run_translate(
                    texts,
                    config,
                    dst_lang=str(params.get("dst_lang") or ""),
                    chunk_cues=int(params.get("chunk_cues") or 120),
                    context_cues=int(params.get("context_cues") or 0),
                    source_path=str(params.get("source_path") or ""),
                    cue_span=cue_span,
                    user_glossary=user_glossary,
                    cancel=job.token,
                    on_progress=progress,
                )
            else:
                dual = bool(params.get("dual"))
                alt = getattr(session, "alt_review", None) if dual else None
                if dual and (alt is None or not alt.cues):
                    raise ai_client.AiError("当前没有第二版字幕，无法做双源润色")
                polish_kwargs = {
                    "chunk_cues": int(params.get("chunk_cues") or 200),
                    "context_cues": int(params.get("context_cues") or 0),
                    "lang": str(params.get("lang") or "ja"),
                    "model": config.model,
                    "entry": "in-app",
                    "source_path": str(params.get("source_path") or ""),
                    "texts_b": [cue.text for cue in alt.cues] if alt is not None else None,
                    "cues_a": cues,
                    "cues_b": list(alt.cues) if alt is not None else None,
                    "cue_span": cue_span,
                    "glossary": user_glossary,
                    "lexicon": lexicon_block,
                    "cancel": job.token,
                    "on_progress": progress,
                }
                partial_ctx = {"texts": texts, "cfg": config, "kwargs": polish_kwargs}
                proposal, warnings = ai_polish.run_polish(texts, config, **polish_kwargs)

            changed = sum(1 for item in proposal["items"] if item["after"] != item["before"])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(out_path, ai_proposal.dump_proposal(proposal))

            job.ratio = 1.0
            job.percent = 100
            job.stage = "提案已生成"
            job.result = {
                "proposal_path": str(out_path),
                "kind": kind,
                "count": len(texts),
                "range": {"from": first, "to": last, "count": len(texts)} if cue_span else None,
                "changed": changed,
                "chunks": int(proposal.get("chunks") or 1),
                "warnings": list(warnings or [])[:5],
                "pending_apply": True,
                "mode": "dual" if params.get("dual") else "single",
            }
            if kind == "translate":
                job.result["dst_lang"] = str(proposal.get("dst_lang") or "")
                job.result["glossary"] = len(proposal.get("glossary") or [])
            job.status = "done"
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            log.info(
                "AI %s 完成 | job=%s | %d 条 | 改动 %d 处 | 输出=%s",
                kind,
                job.id,
                len(texts),
                changed,
                out_path.name,
            )
        except (ai_polish.AiPolishCancelled, ai_client.AiCancelled) as exc:
            # 取消**不销毁已完成的工作**：把跑完的块写成部分提案，界面照常能看
            # diff、能把已完成的改动应用掉（清单 §2.1 第三条）。
            partial_path = self._write_partial_ai_proposal(job, exc, partial_ctx, out_path)
            job.status = "cancelled"
            job.error = "任务已取消"
            job.finished_at = time.time()
            if partial_path:
                job.result = {**(job.result or {}), "partial": True, "proposal_path": str(partial_path)}
            self._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
            log.info("AI 任务已取消 | job=%s | partial=%s", job.id, bool(partial_path))
        except Exception as exc:  # noqa: BLE001 - 任务失败要变成可读状态，不能抛穿线程
            job.status = "error"
            job.error = str(exc) or exc.__class__.__name__
            job.finished_at = time.time()
            self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
            log.warning("AI 任务失败 | job=%s | %s", job.id, job.error)
        finally:
            self._registry.finish(job.token)

    def start_asset_download(
        self,
        asset_key: str,
        *,
        session_id: str = "",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> JobRecord:
        """下载可选资产（目前只有 WhisperSeg 切分器）；与转写共用单槽。"""
        job = self._launch("download", f"vad:{asset_key}", session_id, loop)
        self._spawn(self._run_asset_download, job, asset_key)
        return job

    def _run_download(self, job: JobRecord, engine_key: str) -> None:
        from core import engines

        spec = engines.get(engine_key)
        self._run_fetch(
            job,
            result_field="engine",
            result_value=engine_key,
            directory=engines.model_dir(spec),
            approx_bytes=spec.approx_bytes,
            unit="GB",
            label="模型",
            ensure=lambda cb: engines.ensure_model(engine_key, progress_cb=cb),
            installed=lambda: engines.is_installed(spec),
            size_fn=lambda: engines.dir_size(engines.model_dir(spec), ttl_s=0),
            log_label=f"engine={engine_key}",
        )

    def _run_asset_download(self, job: JobRecord, asset_key: str) -> None:
        from core import forced_aligner, vad

        if asset_key == vad.WHISPERSEG_KEY:
            asset = vad.whisperseg_asset()
            directory = Path(asset["model_dir"])
            self._run_fetch(
                job,
                result_field="asset",
                result_value=asset_key,
                directory=directory,
                approx_bytes=int(asset["approx_bytes"]),
                unit="MB",
                label="切分器",
                ensure=lambda cb: vad.ensure_whisperseg(progress_cb=cb),
                installed=lambda: vad.whisperseg_ready(directory),
                size_fn=lambda: vad._dir_bytes(directory),
                log_label=f"asset={asset_key}",
            )
            return

        if asset_key == forced_aligner.ALIGNER_KEY:
            asset = forced_aligner.aligner_asset()
            directory = Path(asset["model_dir"])
            self._run_fetch(
                job,
                result_field="asset",
                result_value=asset_key,
                directory=directory,
                approx_bytes=int(asset["approx_bytes"]),
                unit="GB",
                label="对齐模型",
                ensure=lambda cb: forced_aligner.ensure_aligner(progress_cb=cb),
                installed=lambda: forced_aligner.aligner_ready(directory),
                size_fn=lambda: forced_aligner._dir_bytes(directory),
                log_label=f"asset={asset_key}",
            )
            return

        job.status = "error"
        job.error = f"未知可选资产：{asset_key}"
        job.finished_at = time.time()
        self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        self._registry.finish(job.token)

    def _run_fetch(
        self,
        job: JobRecord,
        *,
        result_field: str,
        result_value: str,
        directory: Path,
        approx_bytes: int,
        unit: str,
        label: str,
        ensure,
        installed,
        size_fn,
        log_label: str,
    ) -> None:
        """模型/资产下载的共同壳：磁盘增长估进度、done/error 落 job、释放单槽。"""
        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        stop = threading.Event()
        monitor = None
        try:
            if installed():
                job.stage = f"{label}已就绪"
            else:
                expected = max(1, approx_bytes)
                divisor = 1024**3 if unit == "GB" else 1024**2

                def monitor_size() -> None:
                    # 下载器不提供可靠进度，靠磁盘增长估算总进度；只报单调值。
                    while not stop.wait(0.8):
                        size = size_fn()
                        ratio = min(0.97, 0.02 + size / expected * 0.95)
                        self._progress(
                            job,
                            ratio,
                            f"正在下载{label} {size / divisor:.2f} / "
                            f"{approx_bytes / divisor:.1f} {unit}",
                        )

                monitor = threading.Thread(
                    target=monitor_size, daemon=True, name=f"kikusub-dl-{job.id}"
                )
                monitor.start()

                def on_progress(ratio: float, stage: str) -> None:
                    # 下载器只在开始时给一帧「正在连接镜像」，不要用它覆盖磁盘估算
                    if stage:
                        job.stage = stage
                        self._emit(
                            job,
                            {
                                "type": "progress",
                                "ratio": round(job.ratio, 4),
                                "percent": job.percent,
                                "stage": stage,
                            },
                        )

                ensure(on_progress)

            if not installed():
                raise RuntimeError(
                    "下载结束后仍没有找到完整权重，请检查网络或代理后重试。"
                )
            stop.set()
            if monitor is not None:
                monitor.join(timeout=2)
            size = size_fn()
            job.ratio = 1.0
            job.percent = 100
            job.stage = f"{label}下载完成"
            job.result = {
                result_field: result_value,
                "installed": True,
                "size_bytes": size,
                "model_dir": str(directory),
            }
            job.status = "done"
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            log.info(
                "%s下载完成 | %s | size=%.2fMB | dir=%s",
                label,
                log_label,
                size / 1024**2,
                directory,
            )
        except Exception as exc:  # noqa: BLE001
            stop.set()
            job.status = "error"
            job.error = str(exc)
            job.finished_at = time.time()
            log.exception("%s下载失败 | %s", label, log_label)
            self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        finally:
            stop.set()
            if monitor is not None:
                monitor.join(timeout=1)
            self._registry.finish(job.token)

    def _launch(
        self,
        kind: str,
        label: str,
        session_id: str,
        loop: asyncio.AbstractEventLoop | None,
        *,
        scope_label: str = "",
        model: str = "",
    ) -> JobRecord:
        # 先释放 TTS 再占单槽：即使后面 JobBusy 失败，提前卸载也不会有副作用。
        if self._on_heavy_job is not None and kind in {
            "transcribe",
            "proxy",
            "export",
            "compare",
            "dual",
        }:
            try:
                self._on_heavy_job(f"{kind} 启动")
            except Exception:  # noqa: BLE001 —— 释放失败不能挡住真正的任务
                log.warning("释放 TTS 模型失败", exc_info=True)
        try:
            token = self._registry.start(session_id or "api", label=label)
        except JobBusy as exc:
            raise JobConflict(str(exc)) from exc
        job = JobRecord(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            token=token,
            loop=loop,
            scope_label=scope_label,
            model=model,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._prune_locked()
        return job

    def _spawn(self, target, job: JobRecord, *args) -> None:
        threading.Thread(
            target=target,
            args=(job, *args),
            daemon=True,
            name=f"kikusub-job-{job.id}",
        ).start()

    def _run_compare(
        self,
        job: JobRecord,
        media_path: Path,
        engine_key: str,
        engine_config,
        windows: list[dict],
        media_id: str = "",
        separate_vocals: bool = False,
    ) -> None:
        from core import engines as engine_registry
        from core.second_opinion import transcribe_windows

        job.status = "running"
        job.started_at = time.time()
        name = engine_registry.get(engine_key).label
        self._emit(job, {"type": "start", "job": job.snapshot()})
        started = time.time()
        try:
            # 复核要装另一个引擎：先把别的引擎让出去（本次要用的那个若已常驻则保留）。
            self._idle.release_others(engine_key, reason="另一引擎复核")
            self._progress(job, 0.02, f"正在加载 {name}（换引擎约 20–40 秒）…")

            def on_window(done: int, total: int) -> None:
                ratio = 0.05 + 0.93 * (done / max(1, total))
                self._progress(job, ratio, f"正在用 {name} 复核第 {done}/{total} 条…")

            if separate_vocals:
                with self._idle.hold(engine_key, reason="另一引擎复核"):
                    texts = self._transcribe_windows_separated(
                        job, media_path, engine_key, engine_config, windows, on_window
                    )
            else:
                with self._idle.hold(engine_key, reason="另一引擎复核"):
                    texts = transcribe_windows(
                        self._resolve_engine(engine_key),
                        windows,
                        media_path=media_path,
                        config=engine_config,
                        progress_cb=on_window,
                        cancel_event=job.token,
                    )
            job.ratio = 1.0
            job.percent = 100
            job.stage = f"{name} 复核完成"
            job.result = {
                "kind": "compare",
                "engine": engine_key,
                "engine_name": name,
                "media_id": media_id,
                "elapsed": round(time.time() - started, 2),
                "separate": bool(separate_vocals),
                "texts": texts,
            }
            job.status = "done"
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            log.info("复核完成 | job=%s | engine=%s | 条数=%s", job.id, engine_key, len(texts))
        except CommandCancelled:
            job.status = "cancelled"
            job.error = "复核已取消"
            job.finished_at = time.time()
            self._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = str(exc)
            job.finished_at = time.time()
            log.exception("复核失败 | job=%s", job.id)
            self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        finally:
            # 留着别立刻卸：用户很可能接着复核下一条。空闲超时由 EngineIdleReleaser 负责。
            self._idle.touch(engine_key)
            self._registry.finish(job.token)

    def _transcribe_windows_separated(
        self,
        job: JobRecord,
        media_path: Path,
        engine_key: str,
        engine_config,
        windows: list[dict],
        on_window,
    ) -> list[dict]:
        """先分离每个窗口的人声，再把分离轨送引擎（`listen --separate`）。

        分离与 ASR 不同时常驻：先把当前 ASR 引擎的显存让出来，分离完再按需加载。
        缓存键是窗口区间，所以同一句反复「重听」不会反复跑 Demucs。
        """
        from core import audio_cache, separate as separate_mod
        from core.transcribe import load_audio_for_transcription

        if not separate_mod.available():
            raise RuntimeError("人声分离依赖未安装（缺少 demucs）。")
        self._idle.release_now("人声分离前让出显存")
        self._progress(job, 0.04, "正在准备人声分离（Demucs htdemucs）…")
        engine = self._resolve_engine(engine_key)
        loudnorm = bool(getattr(engine_config, "enable_loudnorm", True))
        results: list[dict] = []
        total = len(windows)
        for position, window in enumerate(windows):
            if job.token is not None and job.token.is_set():
                from core.procutil import CommandCancelled

                raise CommandCancelled("复核已取消")
            start = float(window["start"])
            end = float(window["end"])
            ratio = 0.06 + 0.9 * (position / max(1, total))

            def _progress(part: float, message: str) -> None:
                self._progress(job, ratio + 0.9 / total * max(0.0, min(1.0, part)), message)

            vocals = audio_cache.ensure_vocals_wav(
                media_path,
                start=start,
                end=end,
                separator=separate_mod.separate_to_wav,
                cancel_event=job.token,
                progress_cb=_progress,
            )
            audio = load_audio_for_transcription(vocals, enable_loudnorm=loudnorm)
            text = engine.transcribe_window(audio, config=engine_config)
            results.append(
                {
                    "index": int(window.get("index", position)),
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "text": (text or "").strip(),
                }
            )
            on_window(position + 1, total)
        return results

    def _resolve_engine(self, engine_key: str):
        if self._engine_resolver is not None:
            return self._engine_resolver(engine_key)
        from core.pipeline import resolve_engine

        return resolve_engine(engine_key)

    def _run_proxy(self, job: JobRecord, media_path: Path, media_id: str = "") -> None:
        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        try:
            result = proxy.run_proxy_job(
                media_path,
                on_progress=lambda event: self._proxy_progress(job, event),
                cancel_event=job.token,
                output_dir=self._output_dir,
            )
            job.ratio = 1.0
            job.percent = 100
            job.stage = "代理已就绪"
            job.result = {"proxy": result.to_dict(), "media_id": media_id}
            job.status = "done"
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            log.info("代理任务完成 | job=%s | %s", job.id, result.path.name)
        except CommandCancelled:
            job.status = "cancelled"
            job.error = "任务已取消"
            job.finished_at = time.time()
            self._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = str(exc)
            job.finished_at = time.time()
            log.exception("代理任务失败 | job=%s", job.id)
            self._emit(job, {"type": "error", "message": job.error, "job": job.snapshot()})
        finally:
            self._registry.finish(job.token)

    def _proxy_progress(self, job: JobRecord, event: dict) -> None:
        percent = event.get("percent")
        if percent is not None:
            # 与转写一致：只取单调最大值，进度条绝不倒走
            job.ratio = max(job.ratio, max(0.0, min(1.0, percent / 100.0)))
            job.percent = int(job.ratio * 100)
        job.stage = str(event.get("stage") or job.stage)
        self._emit(job, {"type": "progress", **event, "job_percent": job.percent})

    def _run_transcribe(
        self,
        job: JobRecord,
        request,
        session=None,
        apply: str = "replace",
        checkpoint_label: str | None = None,
        actor: str = "",
        reject_noisy: bool = False,
        reject_weak: bool = False,
        drop_noisy_cues: bool = False,
    ) -> None:
        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        try:
            runner = self._runner
            if runner is None:
                from core.pipeline import run_transcription

                runner = run_transcription
            # 整片任务开始前把另一个引擎让出去（本轮要用的这个保留，避免自削一刀）。
            engine_key = str(getattr(request, "engine_key", "") or "")
            if engine_key:
                self._idle.release_others(engine_key, reason="整片任务开始")
            # 短选区 retry 音频窗安全边界保护：若请求起止轻微切入保留邻句且空档 >= 0.6s，
            # 自动内缩到 [left.end + 0.05, right.start - 0.05]，从源头杜绝引擎听到邻句尾巴。
            clipped_to_gap = False
            if (
                session is not None
                and not getattr(request, "alt_review", False)
                and apply in {"dry_run", "replace_range"}
                and not bool(getattr(request, "write_audit", False))
                and getattr(request, "start_s", None) is not None
                and getattr(request, "end_s", None) is not None
            ):
                with session.lock:
                    existing_cues = list(session.review_cues)
                eff_s, eff_e, clipped_to_gap = _clip_retry_request_to_gap(
                    existing_cues, float(request.start_s), float(request.end_s)
                )
                if clipped_to_gap:
                    request.start_s = eff_s
                    request.end_s = eff_e
            # 字幕的落盘目录由设置里的「导出文件夹」决定；漏句清单 / 质检队列 /
            # 代理缓存仍然留在 output_dir（运行数据与用户交付物分开）。
            out_dir = Path(getattr(request, "export_dir", None) or self._output_dir)
            # 租约：整片转写可能跑几分钟到几十分钟，期间没有 touch 落地。没有租约时
            # 空闲巡检会把正在解码的引擎卸掉 → `'NoneType' object is not callable`
            # （2026-11-26 真机事故，core/transcribe.py:1708）。租约期内的卸载请求
            # 由 EngineIdleReleaser 一律跳过，退出时重新计时。
            with self._idle.hold(engine_key, reason="整片任务"):
                result = runner(
                    request,
                    on_progress=lambda ratio, stage: self._progress(job, ratio, stage),
                    cancel_event=job.token,
                    output_dir=out_dir,
                )
            job.ratio = 1.0
            job.percent = 100
            job.result = result.to_dict()
            job.result["media_id"] = request.media_id
            job.result["export_dir"] = str(out_dir)
            job.result["clipped_to_gap"] = clipped_to_gap
            # 会话是服务端唯一真源：任务跑完必须把字幕写回去，否则前端
            # `/api/cues` 永远是空的（表现为「转写完成但核对台没有字幕」）。
            # `dry_run` 是只读试探：返回候选字幕与元数据，绝不改动会话状态。
            if apply == "dry_run":
                job.result.update(
                    self._dry_run_summary(
                        session,
                        request,
                        result.cues,
                        job,
                        drop_noisy_cues=drop_noisy_cues,
                        rescue=getattr(result, "rescue", None),
                    )
                )
            elif session is not None:
                if getattr(request, "alt_review", False):
                    job.result.update(self._apply_alt_review(session, request, result.cues, job))
                else:
                    job.result.update(
                        self._apply_cues(
                            session,
                            request,
                            result.cues,
                            apply,
                            job,
                            checkpoint_label=checkpoint_label,
                            actor=actor,
                            reject_noisy=reject_noisy,
                            reject_weak=reject_weak,
                            drop_noisy_cues=drop_noisy_cues,
                        )
                    )
            # 终态必须在 result 填完之后才发布：轮询方看到 status=done 就会去读
            # result，先置 done 会让它读到缺了 alt_review / cues 的中间态。
            # 2026-11-26 CI 上 `test_alt_review_does_not_touch_primary` 偶发
            # `KeyError: 'alt_review'` 就是这个竞态——本机快一档时窗口太小没撞上。
            effective_apply = (
                "dry_run"
                if (apply == "dry_run" or bool((job.result or {}).get("dry_run")))
                else apply
            )
            if session is not None and apply in {"dry_run", "replace_range"} and getattr(request, "start_s", None) is not None:
                s0 = float(request.start_s)
                s1 = float(request.end_s) if getattr(request, "end_s", None) is not None else s0 + 5.0
                eng = str(getattr(request, "engine_key", "") or "")
                sep = bool(getattr(request, "separate_vocals", False))
                sep_mode = str(getattr(request, "separate_mode", "vad_only") or "vad_only")
                qual = (job.result or {}).get("quality") if isinstance(job.result, dict) else {}
                q_flag = (qual or {}).get("quality_flag") if isinstance(qual, dict) else ""
                sep_tag = f" separate={sep_mode}" if sep else ""
                effective_cues_cnt = len((job.result or {}).get("cues") or []) if isinstance(job.result, dict) else len(result.cues)
                session.record_attempt(
                    "retry",
                    s0,
                    s1,
                    f"{eng}{sep_tag} ({effective_apply}, {effective_cues_cnt}条{f', {q_flag}' if q_flag else ''})",
                    {
                        "engine": eng,
                        "apply": effective_apply,
                        "separate_vocals": sep,
                        "separate_mode": sep_mode if sep else "",
                        "short_clip_fallback": bool(getattr(request, "short_clip_fallback", False)),
                        "cue_count": effective_cues_cnt,
                        "quality_flag": q_flag,
                        "rejected_reason": (job.result or {}).get("rejected_reason") if isinstance(job.result, dict) else None,
                    },
                )
            job.status = "done"
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            if actor == "cli":
                try:
                    from core import agent_diag

                    media_p = (
                        getattr(session, "media_path", "")
                        if session is not None
                        else str(getattr(request, "media_path", "") or "")
                    )
                    stem = Path(media_p).stem if media_p else "session"
                    is_formal_rng = (
                        apply == "replace_range"
                        and bool(getattr(request, "write_audit", False))
                    )
                    op_name = (
                        "retry"
                        if (apply == "dry_run" or (apply == "replace_range" and not is_formal_rng))
                        else "transcribe"
                    )
                    qual = (job.result or {}).get("quality") if isinstance(job.result, dict) else None
                    run_id = str(getattr(session, "diag_run_id", "") or "") if session is not None else ""
                    active_scope = getattr(session, "active_scope", None) if session is not None else None
                    scope_label = str(active_scope.get("label") or "") if isinstance(active_scope, dict) else ""
                    rec = agent_diag.AgentRunRecorder(
                        self.output_dir,
                        media_stem=stem,
                        run_id=run_id,
                        scope_label=scope_label,
                    )
                    rec.record(
                        op=op_name,
                        actor=actor,
                        method="JOB",
                        path=f"/api/jobs/{job.id}",
                        http_status=200,
                        ok=True,
                        elapsed_ms=int(max(0.0, (job.finished_at - job.started_at) * 1000)),
                        params={
                            "job_id": job.id,
                            "engine": str(getattr(request, "engine_key", "") or ""),
                            "apply": apply,
                            "start": getattr(request, "start_s", None),
                            "end": getattr(request, "end_s", None),
                            "from": getattr(request, "start_s", None),
                            "to": getattr(request, "end_s", None),
                            "chapter": scope_label or None,
                            "whole_clip": bool(getattr(request, "short_clip_fallback", False)),
                        },
                        state_after={
                            "cue_count": len(session.review_cues) if session is not None else 0,
                            "workspace_revision": getattr(session, "workspace_revision", 0) if session is not None else 0,
                            "mode": getattr(session, "mode", "standard") if session is not None else "standard",
                            "scope_label": scope_label,
                            "session_run_id": run_id,
                        },
                        metrics={
                            "applied": effective_apply != "dry_run",
                            "fresh_count": len((job.result or {}).get("cues") or []) if isinstance(job.result, dict) else len(result.cues),
                            "added": (job.result or {}).get("added", 0) if isinstance(job.result, dict) else 0,
                            "quality_flag": (qual or {}).get("quality_flag") if isinstance(qual, dict) else None,
                            "effective_char_count": (qual or {}).get("effective_char_count") if isinstance(qual, dict) else None,
                            "sfx_moan_ratio": (qual or {}).get("sfx_moan_ratio") if isinstance(qual, dict) else None,
                            "repeat_cue_ratio": (qual or {}).get("repeat_cue_ratio") if isinstance(qual, dict) else None,
                        },
                        session_run_id=run_id,
                        scope_label=scope_label,
                    )
                except Exception:  # noqa: BLE001
                    log.debug("记录 CLI 任务诊断事件失败", exc_info=True)
            # 空闲计时已由上面的 `hold` 退出时刷新，这里不再重复 touch。
            log.info(
                "任务完成 | job=%s | cues=%s | apply=%s | session=%s",
                job.id,
                len(result.cues),
                apply,
                getattr(session, "id", "-"),
            )
        except Exception as exc:  # noqa: BLE001 —— 任何失败都要变成事件，不能只留在线程里
            cancelled = bool(job.token is not None and job.token.is_set())
            job.status = "cancelled" if cancelled else "error"
            job.error = "任务已取消" if cancelled else str(exc)
            job.finished_at = time.time()
            if not cancelled:
                log.exception("任务失败 | job=%s", job.id)
            self._emit(
                job,
                {
                    "type": "cancelled" if cancelled else "error",
                    "message": job.error,
                    "job": job.snapshot(),
                },
            )
        finally:
            # 槽位由真正停止工作的 worker 释放（与旧实现同一套语义）
            self._registry.finish(job.token)

    def _run_dual(
        self,
        job: JobRecord,
        primary_request,
        secondary_request,
        session=None,
        apply: str = "replace",
        actor: str = "",
    ) -> None:
        """顺序跑两个引擎：A 写主稿，B 写第二列；B 取消/失败都不影响 A。"""
        import gc
        import json

        from core import memory

        job.status = "running"
        job.started_at = time.time()
        self._emit(job, {"type": "start", "job": job.snapshot()})
        primary_key = str(getattr(primary_request, "engine_key", "") or "")
        secondary_key = str(getattr(secondary_request, "engine_key", "") or "")
        out_dir = Path(
            getattr(primary_request, "export_dir", None) or self._output_dir
        )

        def pass_progress(lo: float, hi: float, label: str):
            def cb(ratio: float, stage: str) -> None:
                self._progress(
                    job,
                    lo + (hi - lo) * max(0.0, min(1.0, float(ratio))),
                    f"{label} · {stage}",
                )

            return cb

        try:
            # 任务开始前的硬闸门：8GB 机型直接拒绝，16GB 放行；不等到 Pass A 跑完。
            blocked = memory.dual_memory_error()
            if blocked:
                raise RuntimeError(blocked)

            runner = self._runner
            if runner is None:
                from core.pipeline import run_transcription

                runner = run_transcription

            self._progress(job, 0.01, "[1/2] 主引擎 · 准备转写…")
            with self._idle.hold(primary_key, reason="双引擎 Pass A"):
                result_a = runner(
                    primary_request,
                    on_progress=pass_progress(0.02, 0.47, "[1/2] 主引擎"),
                    cancel_event=job.token,
                    output_dir=out_dir,
                )
            job.result = result_a.to_dict()
            apply_info: dict = {}
            if session is not None:
                apply_info = self._apply_cues(
                    session, primary_request, result_a.cues, apply, job, actor=actor
                )
                job.result.update(apply_info)

            if result_a.interrupted:
                job.status = "cancelled"
                job.error = "任务已取消（主稿已保存已完成部分）"
                job.finished_at = time.time()
                self._emit(job, {"type": "cancelled", "message": job.error, "job": job.snapshot()})
                return

            # 释放主引擎并让出统一内存；这里只做预释放，不用 available 硬拦。
            self._progress(job, 0.48, "切换模型，释放显存…")
            try:
                from core.pipeline import release_engine

                release_engine(primary_key)
            except Exception:  # noqa: BLE001 - 释放失败仍要继续跑 B
                log.warning("释放主引擎失败 | engine=%s", primary_key, exc_info=True)
            gc.collect()
            available_ram_gb = memory.available_ram_gb()
            try:
                import torch

                if torch.backends.mps.is_available():
                    torch.mps.empty_cache()
                elif torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001
                log.debug("清理设备缓存失败", exc_info=True)

            secondary_request.alt_review = True
            secondary_request.write_audit = False
            self._progress(job, 0.50, "[2/2] 副引擎复核 · 准备转写…")
            try:
                with self._idle.hold(secondary_key, reason="双引擎 Pass B"):
                    result_b = runner(
                        secondary_request,
                        on_progress=pass_progress(0.51, 0.95, "[2/2] 副引擎复核"),
                        cancel_event=job.token,
                        output_dir=out_dir,
                    )
            except CommandCancelled:
                result_b = None
            except Exception as exc:  # noqa: BLE001 - B 失败不连累 A
                log.exception("副引擎失败 | engine=%s", secondary_key)
                job.result.update({
                    "dual": True,
                    "primary_engine": primary_key,
                    "secondary_engine": secondary_key,
                    "primary_cues": len(result_a.cues),
                    "secondary_error": str(exc),
                    "summary": (
                        f"主稿 {len(result_a.cues)} 条已保留；"
                        f"副引擎失败：{exc}"
                    ),
                })
                job.status = "done"
                job.ratio = 1.0
                job.percent = 100
                job.stage = "副引擎失败，主稿已保留"
                job.finished_at = time.time()
                self._emit(job, {"type": "done", "job": job.snapshot()})
                return

            cancelled = bool(result_b is None or result_b.interrupted or job.token.is_set())
            if cancelled:
                # 副稿没跑完：保留旧第二列（如果有），不写半份 B。
                job.result.update({
                    "dual": True,
                    "primary_engine": primary_key,
                    "secondary_engine": secondary_key,
                    "primary_cues": len(result_a.cues),
                    "secondary_cancelled": True,
                    "summary": (
                        f"主稿已完整保留（{len(result_a.cues)} 条），副引擎已取消"
                    ),
                })
                job.status = "done"
                job.ratio = 1.0
                job.percent = 100
                job.stage = "主稿已完整保留，副引擎已取消"
                job.finished_at = time.time()
                self._emit(job, {"type": "done", "job": job.snapshot()})
                return

            if not result_b.cues:
                job.result.update({
                    "dual": True,
                    "primary_engine": primary_key,
                    "secondary_engine": secondary_key,
                    "primary_cues": len(result_a.cues),
                    "secondary_error": "副引擎未产出字幕，第二列保持不变",
                    "summary": (
                        f"主稿 {len(result_a.cues)} 条已保留；副引擎没有产出字幕"
                    ),
                })
                job.status = "done"
                job.ratio = 1.0
                job.percent = 100
                job.stage = "副引擎无结果，主稿已保留"
                job.finished_at = time.time()
                self._emit(job, {"type": "done", "job": job.snapshot()})
                return

            # _apply_alt_review 从 job.result 读第二版的文件名/路径，先临时换过去。
            job.result = result_b.to_dict()
            alt_info = (
                self._apply_alt_review(session, secondary_request, result_b.cues, job)
                if session is not None
                else {}
            )

            from core.audit import (
                make_audit_payload,
                merge_ensemble_items,
                write_audit_payload,
            )
            from core.ensemble import build_ensemble_suggestions

            self._progress(job, 0.96, "正在整理补漏建议…")
            suggestions = build_ensemble_suggestions(
                result_a.cues,
                result_b.cues,
                engine=secondary_key,
            )
            final = result_a.to_dict()
            final.update(apply_info)
            payload_raw = str(final.get("audit_payload") or "")
            base_raw = (
                str(session.qa_payload or "")
                if (session is not None and apply == "replace_range" and session.qa_payload)
                else payload_raw
            )
            if suggestions and base_raw:
                try:
                    parsed = json.loads(base_raw)
                    items = merge_ensemble_items(
                        list(parsed.get("items") or []),
                        suggestions,
                        result_a.cues,
                    )
                    cue_total = (
                        len(session.review_cues)
                        if (session is not None and apply == "replace_range")
                        else int(parsed.get("latest_cue_count") or len(result_a.cues))
                    )
                    merged = make_audit_payload(
                        str(parsed.get("media") or ""),
                        items,
                        parsed.get("statuses") or {},
                        cue_total,
                        int(parsed.get("hidden_missed") or 0),
                        int(parsed.get("revision") or 0) + 1,
                        None,
                        engine=str(parsed.get("engine") or primary_key),
                        phase=str(parsed.get("phase") or "done"),
                        scanned=parsed.get("scanned") or {},
                        transcribed_at=parsed.get("transcribed_at") or time.time(),
                    )
                    final["audit_payload"] = merged
                    write_audit_payload(primary_request.media_path, merged)
                    if session is not None:
                        session.set_qa_payload(merged, bump=True)
                except Exception:  # noqa: BLE001 - 建议整理失败不应毁掉主稿
                    log.exception("合并 ensemble 质检项失败")

            summary = (
                f"主稿 {len(result_a.cues)} 条 / 第二列 {len(result_b.cues)} 条 / "
                f"新增 {len(suggestions)} 条补漏建议"
            )
            report = final.get("report")
            if isinstance(report, dict):
                from core.subtitles import format_srt_timestamp

                rows = [
                    {
                        "start": item["start"],
                        "end": item["end"],
                        "dur": item["duration"],
                        "time_text": (
                            f"{format_srt_timestamp(item['start']).replace(',', '.')} → "
                            f"{format_srt_timestamp(item['end']).replace(',', '.')}"
                        ),
                        "text": item["text"],
                        "rule_text": "副引擎补漏",
                    }
                    for item in suggestions[:20]
                ]
                report.setdefault("sections", []).append({
                    "id": "dual",
                    "title": "双引擎协同",
                    "headline": summary,
                    "note": "副稿只进第二列；以下条目经时间排重与置信度筛选，采纳后插回主稿。",
                    "items": rows,
                    "truncated": max(0, len(suggestions) - 20),
                })
                report.setdefault("quality", {})["ensemble"] = len(suggestions)
            final.update({
                "dual": True,
                "primary_engine": primary_key,
                "secondary_engine": secondary_key,
                "primary_cues": len(result_a.cues),
                "secondary_cues": len(result_b.cues),
                "ensemble_count": len(suggestions),
                "alt_summary": alt_info,
                "available_ram_gb": available_ram_gb,
                "summary": summary,
            })
            job.result = final
            job.status = "done"
            job.ratio = 1.0
            job.percent = 100
            job.stage = summary
            job.finished_at = time.time()
            self._emit(job, {"type": "done", "job": job.snapshot()})
            if secondary_key:
                self._idle.touch(secondary_key)
            log.info(
                "双引擎完成 | primary=%s | secondary=%s | A=%d | B=%d | ensemble=%d",
                primary_key,
                secondary_key,
                len(result_a.cues),
                len(result_b.cues),
                len(suggestions),
            )
        except Exception as exc:  # noqa: BLE001
            cancelled = bool(job.token is not None and job.token.is_set())
            job.status = "cancelled" if cancelled else "error"
            job.error = "任务已取消" if cancelled else str(exc)
            job.finished_at = time.time()
            if not cancelled:
                log.exception("双引擎任务失败 | job=%s", job.id)
            self._emit(
                job,
                {
                    "type": "cancelled" if cancelled else "error",
                    "message": job.error,
                    "job": job.snapshot(),
                },
            )
        finally:
            self._registry.finish(job.token)

    @staticmethod
    def _rescue_baseline_text(session, start_s, end_s) -> str:
        """急救候选条里「当前稿」那一行：选区里现有字幕的**原文**（只读）。

        它只是对照，不是推荐依据。文字与音频分开给：音频是「原样（16k 单声道 +
        dynaudnorm）解码」的试听件，文字是当前稿——两者对应同一段但来源不同，
        用户才能判断「候选比现在这句好多少」。
        """
        if session is None or start_s is None:
            return ""
        limit = float(end_s) if end_s is not None else float("inf")
        try:
            with session.lock:
                cues = [
                    cue
                    for cue in session.review_cues
                    if _range_replaces_cue(cue, float(start_s), limit)
                ]
        except Exception:  # noqa: BLE001 - 对照文字读不到不影响候选
            return ""
        return "\n".join(str(cue.text or "").strip() for cue in cues if str(cue.text or "").strip())

    def _dry_run_summary(
        self,
        session,
        request,
        cues,
        job=None,
        *,
        drop_noisy_cues: bool = False,
        rescue=None,
    ) -> dict:
        """试探重识摘要：只读取原区间对照计算指标，绝不写回或推进工作区版本。"""
        from core.cues import _unique_sorted_cues
        from core.retry_quality import assess_retry_cues, filter_noisy_cues

        raw_fresh = _unique_sorted_cues(cues)
        start_s = getattr(request, "start_s", None)
        end_s = getattr(request, "end_s", None)
        would_replace = 0
        similarity: float | None = None
        session_cue_count = 0
        dropped_noisy = 0
        fresh = raw_fresh
        if session is not None:
            with session.lock:
                session_cue_count = len(session.review_cues)
                if start_s is not None:
                    limit = end_s if end_s is not None else float("inf")
                    kept = [
                        cue
                        for cue in session.review_cues
                        if not _range_replaces_cue(cue, start_s, limit)
                    ]
                    fresh = _clamp_fresh_to_kept(kept, raw_fresh, strict=True)
                if drop_noisy_cues:
                    fresh, dropped_noisy = filter_noisy_cues(fresh)
                would_replace, similarity = _range_similarity(
                    session.review_cues, fresh, start_s, end_s
                )
        elif drop_noisy_cues:
            fresh, dropped_noisy = filter_noisy_cues(fresh)
        quality = assess_retry_cues(fresh)
        job_result = getattr(job, "result", None) or {}
        seg_stats = job_result.get("segment_stats") or {}
        summary = {
            "applied": "dry_run",
            "dry_run": True,
            "engine": str(getattr(request, "engine_key", "") or ""),
            "range": {"start": start_s, "end": end_s},
            "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
            "cue_count": len(fresh),
            "char_count": sum(len(c.text) for c in fresh),
            "quality": quality,
            "would_replace": would_replace,
            "similarity": similarity,
            "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
            "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
            "dropped_noisy": dropped_noisy,
            "session_cue_count": session_cue_count,
        }
        if rescue is not None:
            # 音频急救：候选与「当前稿对照文字」一起给。**绝不进会话**——
            # 渲染层拿它弹候选条，用户点「采纳」才走 /api/cues/apply-range 写入。
            payload = rescue.to_dict()
            payload["baseline"]["text"] = self._rescue_baseline_text(
                session, start_s, end_s
            )
            summary["rescue"] = payload
            summary["dry_run"] = True
        return summary

    def _apply_cues(
        self,
        session,
        request,
        cues,
        apply: str,
        job=None,
        *,
        checkpoint_label: str | None = None,
        actor: str = "",
        reject_noisy: bool = False,
        reject_weak: bool = False,
        drop_noisy_cues: bool = False,
    ) -> dict:
        """把一次转写的结果合并进会话。返回给前端的状态摘要。

        三种语义（对应转写页的「结果处理」与核对台的局部重转）：

        - `replace`：整片覆盖核对台；
        - `append`：与现有时间轴合并去重，用于「局部转写后添加」；
        - `replace_range`：只替换该区间内的旧字幕，其余原样保留——单句/选区重转
          走这条，用户不会因为重转一句而丢掉整张表。

        `review_source` 只在整片/追加这类「产生新一版转写」时改写；单句/选区
        修正保留原来的来源，右侧报告才能继续对应整片那次任务。
        """
        from core.cues import _unique_sorted_cues
        from core.retry_quality import assess_retry_cues, filter_noisy_cues

        raw_fresh = _unique_sorted_cues(cues)
        start_s = getattr(request, "start_s", None)
        end_s = getattr(request, "end_s", None)
        is_formal_range = (
            apply == "replace_range"
            and start_s is not None
            and (
                bool(getattr(request, "write_audit", False))
                or (job is not None and getattr(job, "kind", "") == "dual")
            )
        )
        dropped_noisy = 0
        with session.lock:
            before = len(session.review_cues)
            similarity: float | None = None
            would_replace = 0
            if apply == "append":
                fresh = raw_fresh
                merged = _unique_sorted_cues([*session.review_cues, *fresh], keep_empty=True)
            elif apply == "replace_range" and start_s is not None:
                limit = end_s if end_s is not None else float("inf")
                kept = [
                    cue
                    for cue in session.review_cues
                    if not _range_replaces_cue(cue, start_s, limit)
                ]
                fresh = _clamp_fresh_to_kept(kept, raw_fresh, strict=not is_formal_range)
                if not is_formal_range and drop_noisy_cues:
                    fresh, dropped_noisy = filter_noisy_cues(fresh)
                would_replace, similarity = _range_similarity(session.review_cues, fresh, start_s, end_s)
                merged = _unique_sorted_cues([*kept, *fresh], keep_empty=True)
            else:
                fresh = raw_fresh
                merged = fresh
            quality = assess_retry_cues(fresh)
            job_result = getattr(job, "result", None) or {}
            seg_stats = job_result.get("segment_stats") or {}

            # 单趟门控：短选区 replace_range 若触发 reject_noisy / reject_weak，
            # 自动退化为 dry_run，绝不写回会话或推进历史栈。
            if (
                apply == "replace_range"
                and start_s is not None
                and not is_formal_range
                and (reject_noisy or reject_weak)
            ):
                blocked: set[str] = set()
                if reject_noisy:
                    blocked.update({"empty", "noisy_sfx", "repetitive"})
                if reject_weak:
                    blocked.update({"empty", "weak"})
                q_flag = str(quality.get("quality_flag") or "clean")
                if q_flag in blocked:
                    return {
                        "applied": "dry_run",
                        "dry_run": True,
                        "rejected_reason": q_flag,
                        "engine": str(getattr(request, "engine_key", "") or ""),
                        "range": {"start": start_s, "end": end_s},
                        "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
                        "cue_count": len(fresh),
                        "fresh_count": len(fresh),
                        "char_count": sum(len(c.text) for c in fresh),
                        "quality": quality,
                        "would_replace": would_replace,
                        "similarity": similarity,
                        "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
                        "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
                        "dropped_noisy": dropped_noisy,
                        "session_cue_count": before,
                    }

            session.latest_cues = list(fresh)
            if apply == "replace_range" and start_s is not None:
                limit = end_s if end_s is not None else float("inf")
                default_label = (
                    f"局部转写 {start_s:.1f}s–{limit:.1f}s"
                    if end_s is not None
                    else f"局部转写 {start_s:.1f}s 起"
                )
            elif apply == "append":
                default_label = f"追加转写（{len(fresh)} 条）"
            else:
                default_label = f"整片转写（{len(merged)} 条）"
            custom_label = str(checkpoint_label or "").strip()[:120]
            label = custom_label or default_label
            # 区分「正式分章/区间转写」（write_audit=True 或 dual 任务）与「短选区局部补漏重试」：
            # - 短选区补漏（retry）：保留原队列，只把区间内被补齐的 pending 漏检项联动标为 done (filled)；
            # - 正式分章转写（replace_range + write_audit/dual）：按区间合并新产出的 QA 队列
            #   （保留其他章节旧项、替换本区间项）并将 draft/空来源升级为 transcription，解除 QA 脱离。
            media_p = session.media_path or str(getattr(request, "media_path", "") or "")
            review_kind = str((session.review_source or {}).get("kind") or "")
            qa_synced = 0
            if apply == "replace_range" and start_s is not None and fresh and not is_formal_range:
                from .routes_qa import is_qa_detached

                if media_p and not is_qa_detached(session, media_p):
                    try:
                        from core import qa as qa_core
                        from core.audit import load_audit_payload

                        cur_qa = session.qa_payload or load_audit_payload(media_p)
                        hi = float(end_s) if end_s is not None else max(float(c.end) for c in fresh)
                        new_qa, qa_synced = qa_core.reconcile_qa_range(
                            cur_qa,
                            media_p,
                            float(start_s),
                            hi,
                            status="done",
                            resolution="filled",
                            kinds={"coverage", "missed", "ensemble"},
                            cue_count=len(merged),
                        )
                        if qa_synced > 0:
                            session.set_qa_payload(new_qa, bump=True)
                    except Exception:  # noqa: BLE001 - QA 联动绝不阻断补录写回
                        log.debug("局部补录联动更新 QA 队列失败", exc_info=True)
            if is_formal_range:
                audit_payload = str(job_result.get("audit_payload") or "")
                if audit_payload:
                    try:
                        from core.audit import (
                            load_audit_payload,
                            merge_audit_payload_range,
                            write_audit_payload,
                        )

                        cur_qa = session.qa_payload or (load_audit_payload(media_p) if media_p else "")
                        merged_qa = merge_audit_payload_range(
                            cur_qa,
                            audit_payload,
                            float(start_s),
                            end_s,
                            cue_count=len(merged),
                        )
                        if media_p:
                            write_audit_payload(media_p, merged_qa)
                        session.set_qa_payload(merged_qa, bump=True)
                    except Exception:  # noqa: BLE001 - QA 区间合并不阻断主稿写回
                        log.debug("分章转写区间合并 QA 队列失败", exc_info=True)
            elif apply != "replace_range" and getattr(request, "write_audit", False):
                audit_payload = str(job_result.get("audit_payload") or "")
                if audit_payload:
                    session.set_qa_payload(audit_payload, bump=True)
            source = None
            if (
                apply != "replace_range"
                or (is_formal_range and review_kind != "import")
            ) and job is not None:
                source = {
                    "kind": "transcription",
                    "engine": str(getattr(request, "engine_key", "") or ""),
                    "name": Path(str(job_result.get("out_filename") or "")).name,
                    "path": str(job_result.get("out_path") or ""),
                    "job_id": job.id,
                    "at": time.time(),
                    "apply": apply,
                }
            # 局部转写保留译文轨（按位置搬移，新条目留空待译）；整片 / 追加转写
            # 的时间轴整体换了，旧轨搬过去只会张冠李戴，仍然整轨丢弃。
            session.replace_review(
                merged,
                label=label,
                source=source,
                keep_translations=apply == "replace_range" and start_s is not None,
            )
            session.updated_at = time.time()
            # 前端据此把底部表格 / 右侧检查器直接定位到**这次新转出的第一句**。
            # 只给时间区间不够：padding 会让区间起点落在新句之前，play.time 不在
            # 任何 cue 里，cueIndex 为 -1，界面就不会同步（用户报过这个 bug）。
            target_index = None
            if apply == "replace_range" and start_s is not None:
                target_index = target_cue_index(merged, fresh, start_s, end_s)
            if actor:
                is_short_retry = (
                    apply == "replace_range"
                    and not bool(getattr(request, "write_audit", False))
                )
                added_cnt = max(0, len(merged) - before)
                delta_str = f"+{added_cnt} 条" if added_cnt > 0 else f"{len(fresh)} 条"
                session.note_activity(
                    source=actor,
                    label=label,
                    category="retry" if is_short_retry else "transcribe",
                    stage="retry" if is_short_retry else "transcribe",
                    scope_label=getattr(job, "scope_label", "") if job is not None else "",
                    delta=delta_str,
                    focus_index=target_index,
                    focus_time=start_s,
                )
            return {
                "applied": apply,
                "engine": str(getattr(request, "engine_key", "") or ""),
                "checkpoint_label": label,
                "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
                "cue_count": len(merged),
                "fresh_count": len(fresh),
                "char_count": sum(len(c.text) for c in fresh),
                "quality": quality,
                "added": max(0, len(merged) - before),
                "qa_synced": qa_synced,
                # 被本区间替换掉的旧条数：前端据此区分「新增」与「更新」
                "removed": max(0, before + len(fresh) - len(merged)),
                # 这次应在核对台选中的第一条新字幕（0 基）；无结果时 None
                "target_index": target_index,
                "similarity": similarity,
                "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
                "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
                "dropped_noisy": dropped_noisy,
            }

    def _apply_alt_review(self, session, request, cues, job=None) -> dict:
        """把一次整片转写写进「双引擎复核」第二列，**核对台零改动**。

        第二版按媒体身份落盘（sidecar），切走再切回会自动恢复；它不进 50 步
        history——参考文档不是工作区状态。
        """
        from core.cues import _unique_sorted_cues

        fresh = _unique_sorted_cues(cues)
        job_result = getattr(job, "result", None) or {}
        with session.lock:
            source = {
                "kind": "transcription",
                "engine": str(getattr(request, "engine_key", "") or ""),
                "name": Path(str(job_result.get("out_filename") or "")).name,
                "path": str(job_result.get("out_path") or ""),
                "job_id": job.id if job is not None else "",
                "at": time.time(),
                "apply": "alt_review",
            }
            media_path = session.media_path or str(getattr(request, "media_path", "") or "")
            replace_range = None
            if getattr(request, "alt_review_range", False) and request.start_s is not None:
                replace_range = (float(request.start_s), request.end_s)
            session.set_alt_review(
                engine=str(getattr(request, "engine_key", "") or ""),
                cues=fresh,
                source=source,
                params=dict(getattr(request, "param_values", {}) or {}),
                media_path=media_path,
                output_dir=self._output_dir,
                replace_range=replace_range,
            )
            return {
                "applied": "alt_review_range" if replace_range else "alt_review",
                "alt_review": True,
                "alt_engine": str(getattr(request, "engine_key", "") or ""),
                "alt_count": len(fresh),
                "cue_count": len(session.review_cues),
                "added": 0,
                "removed": 0,
                "target_index": None,
            }

    def _progress(self, job: JobRecord, ratio: float, stage: str) -> None:
        # 引擎可能先报 2%（抽音频）再报 1%（载模型）；保持单调，避免进度倒退。
        ratio = max(job.ratio, max(0.0, min(1.0, float(ratio))))
        job.ratio = ratio
        job.percent = int(ratio * 100)
        job.stage = stage
        job.update_telemetry(ratio, stage)
        elapsed_s = (
            round(max(0.0, time.time() - job.started_at), 2) if job.started_at else 0.0
        )
        self._emit(
            job,
            {
                "type": "progress",
                "ratio": round(ratio, 4),
                "percent": job.percent,
                "stage": stage,
                "elapsed_s": elapsed_s,
                "eta_s": job.eta_s,
                "rate_label": job.rate_label,
            },
        )

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job.token is None or job.finished_at:
            return False
        job.token.cancel()
        job.status = "cancelling"
        self._emit(job, {"type": "cancelling", "message": "已发送取消指令"})
        return True

    def cancel_all(self, reason: str = "应用正在退出") -> int:
        """退出/父进程消失时向所有在跑的任务发取消信号。

        真正的进程终止由 ``core.procutil.terminate_all_processes()`` 完成：
        这里只把令牌置位，让 worker 线程走了 ``terminate`` 分支，把
        ``.part.mp4`` 清掉，不留下半成品。
        """
        count = 0
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            if job.token is None or job.finished_at:
                continue
            job.token.cancel()
            job.status = "cancelling"
            count += 1
            self._emit(job, {"type": "cancelling", "message": reason})
        return count

    # -- 查询 / 订阅 --------------------------------------------------------

    def get(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFound(job_id)
        return job

    def latest_completed(self, kind: str | tuple[str, ...] | None = None) -> JobRecord | None:
        """最近一次成功完成的任务，供 /api/report 与前端恢复上次结果。"""
        kinds = None if kind is None else ({kind} if isinstance(kind, str) else set(kind))
        with self._lock:
            done = [
                job
                for job in self._jobs.values()
                if job.status == "done" and (kinds is None or job.kind in kinds)
            ]
        if not done:
            return None
        return max(done, key=lambda job: job.finished_at)

    def active(self) -> JobRecord | None:
        with self._lock:
            for job in self._jobs.values():
                if not job.finished_at:
                    return job
        return None

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop | None = None) -> asyncio.Queue:
        """返回一个事件队列，并立刻塞入快照（必要时补一条终态）。

        **竞态**：前端先 POST 建任务、再开 WS，中间那几十毫秒里任务可能已经跑完
        （短片、或者替身引擎）。此时只发快照，订阅者会永远等不到终态事件而挂住。
        所以这里在任务已结束时，把历史里的最后一条终态事件一并补投。
        """
        job = self.get(job_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=EVENT_HISTORY)
        with self._lock:
            job.subscribers.append((queue, loop or job.loop))
        queue.put_nowait({"type": "snapshot", "job": job.snapshot()})
        if job.finished_at:
            for event in reversed(job.events):
                if event.get("type") in TERMINAL_EVENTS:
                    queue.put_nowait(event)
                    break
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue) -> None:
        try:
            job = self.get(job_id)
        except JobNotFound:
            return
        with self._lock:
            job.subscribers = [item for item in job.subscribers if item[0] is not queue]

    # -- 内部 ---------------------------------------------------------------

    def _emit(self, job: JobRecord, event: dict) -> None:
        job.events.append(event)
        with self._lock:
            subscribers = list(job.subscribers)
        for queue, loop in subscribers:
            if loop is not None and loop.is_running():
                try:
                    loop.call_soon_threadsafe(_offer, queue, event)
                except RuntimeError:
                    # 事件循环已关闭（进程收尾），静默丢弃即可
                    pass
            else:
                _offer(queue, event)

    def _prune_locked(self) -> None:
        if len(self._jobs) <= JOB_RETENTION:
            return
        finished = sorted(
            (job for job in self._jobs.values() if job.finished_at),
            key=lambda job: job.finished_at,
        )
        for job in finished[: len(self._jobs) - JOB_RETENTION]:
            self._jobs.pop(job.id, None)


def _offer(queue: asyncio.Queue, event: dict) -> None:
    """非阻塞投递；队列满说明消费端跟不上，丢掉最旧的一条。"""
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        try:
            queue.get_nowait()
            queue.put_nowait(event)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass
