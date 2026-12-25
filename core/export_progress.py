"""FFmpeg ``-progress pipe:1`` 的解析与 ETA 估计（纯逻辑，零 I/O / 零 UI 依赖）。

为什么单独成模块：``core/video_export.py`` 贴着行数预算（`tests/test_big_file_budget.py`），
而「一条进度行该更新哪些数、剩余时间怎么算」完全是纯计算。抽出来之后：

* ``video_export._progress_reader`` 只负责起进程、读队列、看取消令牌；
* 这里可以毫秒级单测（不需要 ffmpeg），ETA 曲线也能被钉死。

对齐 HandBrake 的四个读数：**小数百分比 / 实时帧率 / 平均帧率 / 剩余时间**。
FFmpeg 每半秒吐一遍：``frame`` / ``fps`` / ``total_size`` / ``bitrate`` /
``out_time_us`` / ``out_time_ms`` / ``out_time`` / ``speed`` / ``progress``。
历史实现只用了 ``out_time`` 与 ``speed``，其余全丢——这是「进度条信息太少」的根因。

ETA 口径（2026-12-13 重做）：

1. 片头 1.5s 内或已编内容 < 0.5s 时不给 ETA（界面显示「估算中…」），
   避免开局报一个离谱的大数；
2. 速度取**双速混合**：最近 10s 滑动窗口的瞬时倍速（``window``）与累计平均
   倍速（``cum``）按 0.65 / 0.35 混合——纯瞬时会被单帧复杂度抖得乱跳，
   纯累计在片头慢、后面快时又迟迟不收敛；
3. 平均帧率用 ``frame / active_elapsed``，其中 ``active_elapsed`` **扣掉暂停时长**，
   否则暂停 10 分钟会把均帧和剩余时间一起带崩；
4. 按章拆分（``run_export_batch``）用 :func:`batch_eta_s` 按「全批次已编秒数」
   统一算总剩余，不再把单章 ETA 原样透传（旧实现切章时剩余时间会突然暴涨）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

# 片头保护：这段时间内不报 ETA（分母还没稳定）。
WARMUP_S = 1.5
# 已编内容不足这个秒数时也不报（FFmpeg 的 out_time 起步几行常常是 0）。
MIN_OUT_S = 0.5
# 滑动窗口长度（秒）：足够抹平单帧抖动，又能跟上速度变化。
WINDOW_S = 10.0
# 窗口速度 / 累计速度的混合权重。
WINDOW_WEIGHT = 0.65
# 两次上报的最小间隔（秒）：FFmpeg 每 0.5s 一行，这里再压一档，前端不会白抖。
EMIT_INTERVAL_S = 0.25
# 百分比不变时的最长静默（秒）：长片百分比十几秒不动会像卡死，这里强制刷新读数。
SAME_PCT_REFRESH_S = 1.5


def parse_speed(text: str) -> float:
    """``"4.78x"`` → ``4.78``；``"N/A"`` / 空串 → ``0.0``。"""
    raw = str(text or "").strip().lower()
    if not raw or raw in {"n/a", "nan"}:
        return 0.0
    if raw.endswith("x"):
        raw = raw[:-1]
    try:
        value = float(raw)
    except ValueError:
        return 0.0
    return value if value > 0 else 0.0


def parse_seconds(text: str) -> float:
    """``HH:MM:SS.mmm`` → 秒；格式不对返回 ``0.0``（不要抛，进度行不该打断导出）。"""
    parts = str(text or "").strip().split(":")
    if len(parts) != 3:
        return 0.0
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except ValueError:
        return 0.0


def format_eta_short(eta_s: float | None) -> str:
    """Dock 胶囊用的极简剩余时间：``0:22`` / ``12:05`` / ``1:25``。

    ≥ 1 小时只到分钟（``H:MM``）：Dock 缩到 48px 时秒数根本看不清，多一位数字
    只会把字号挤小。未知返回 ``--:--``。
    """
    if eta_s is None or eta_s < 0:
        return "--:--"
    total = int(round(eta_s))
    if total >= 3600:
        return f"{total // 3600}:{(total % 3600) // 60:02d}"
    return f"{total // 60}:{total % 60:02d}"


def mix_speed(window_speed: float, cumulative_speed: float) -> float:
    """双速混合；任一为 0 时退化成另一个（片头还没有窗口样本）。"""
    if window_speed <= 0:
        return max(0.0, cumulative_speed)
    if cumulative_speed <= 0:
        return max(0.0, window_speed)
    return WINDOW_WEIGHT * window_speed + (1.0 - WINDOW_WEIGHT) * cumulative_speed


def batch_eta_s(done_s: float, total_s: float, speed_x: float) -> float | None:
    """整批总剩余时间：``(总时长 − 已编总时长) / 倍速``。

    旧实现把单章的 ``eta_s`` 原样透传，导 5 章时界面显示的是「这一章还剩多久」，
    切到下一章剩余时间突然暴涨。按批次统一算才是用户要的那个数。
    """
    if total_s <= 0 or speed_x <= 0:
        return None
    remaining = max(0.0, float(total_s) - max(0.0, float(done_s)))
    if remaining <= 0:
        return 0.0
    return remaining / speed_x


@dataclass(slots=True)
class ProgressSnapshot:
    """一次进度上报的全量读数（字段名与前端 ``ExportProgressEvent`` 对齐）。"""

    out_s: float = 0.0
    frame: int = 0
    fps: float = 0.0
    avg_fps: float = 0.0
    speed_x: float = 0.0
    avg_speed_x: float = 0.0
    written_bytes: int = 0
    bitrate_kbps: float = 0.0
    percent: float = 0.0
    eta_s: float | None = None
    elapsed_s: float = 0.0
    active_elapsed_s: float = 0.0

    def to_extras(self) -> dict:
        """塞进 ``on_progress(..., extras)`` 的字典；空值不占键（前端按缺省处理）。"""
        payload: dict = {"out_s": round(self.out_s, 3), "progress_pct": self.percent}
        if self.fps > 0:
            payload["fps"] = round(self.fps, 2)
        if self.avg_fps > 0:
            payload["avg_fps"] = round(self.avg_fps, 2)
        if self.speed_x > 0:
            payload["speed_x"] = round(self.speed_x, 3)
        if self.avg_speed_x > 0:
            payload["avg_speed"] = round(self.avg_speed_x, 3)
        if self.written_bytes > 0:
            payload["total_size"] = int(self.written_bytes)
        if self.bitrate_kbps > 0:
            payload["bitrate_kbps"] = round(self.bitrate_kbps, 1)
        if self.frame > 0:
            payload["frame"] = int(self.frame)
        if self.eta_s is not None:
            payload["eta_s"] = round(max(0.0, self.eta_s), 2)
        if self.elapsed_s > 0:
            payload["elapsed_s"] = round(self.elapsed_s, 2)
        return payload


class ProgressTracker:
    """把 ``key=value`` 进度行喂成读数。

    典型用法::

        tracker = ProgressTracker(duration=plan.duration)
        tracker.feed("out_time_us", "1234567")
        snap = tracker.snapshot()          # 内部自己取 time.monotonic()

    时间源可注入（``clock``），单测因此完全确定。
    """

    def __init__(
        self,
        duration: float = 0.0,
        *,
        clock=time.monotonic,
        emit_interval: float = EMIT_INTERVAL_S,
        warmup_s: float = WARMUP_S,
    ) -> None:
        self.duration = max(0.0, float(duration or 0.0))
        self._clock = clock
        self._emit_interval = emit_interval
        self._warmup_s = warmup_s
        self._started = clock()
        self._last_emit = 0.0
        self._last_pct = -1.0
        self._paused_total = 0.0
        self._paused_at: float | None = None

        self.out_s = 0.0
        self.frame = 0
        self.fps = 0.0
        self.speed_x = 0.0
        self.written_bytes = 0
        self.bitrate_kbps = 0.0
        # 滑动窗口样本：(wall_clock, out_s)
        self._samples: list[tuple[float, float]] = []

    # -- 状态 ---------------------------------------------------------------

    def now(self) -> float:
        """当前时钟读数（注入的 ``clock``）。"""
        return self._clock()

    def note_pause(self) -> None:
        """记录暂停起点（``SIGSTOP``）。重复调用无副作用。"""
        if self._paused_at is None:
            self._paused_at = self._clock()

    def note_resume(self) -> None:
        """记录恢复（``SIGCONT``），把暂停时长累计进 ``paused_total_s``。"""
        if self._paused_at is not None:
            self._paused_total += max(0.0, self._clock() - self._paused_at)
            self._paused_at = None

    @property
    def paused_total_s(self) -> float:
        extra = 0.0
        if self._paused_at is not None:
            extra = max(0.0, self._clock() - self._paused_at)
        return self._paused_total + extra

    def active_elapsed_s(self, now: float | None = None) -> float:
        """扣掉暂停时长的有效耗时（均帧与 ETA 的分母）。"""
        moment = self._clock() if now is None else now
        return max(0.0, moment - self._started - self.paused_total_s)

    # -- 输入 ---------------------------------------------------------------

    def feed(self, key: str, value: str) -> bool:
        """喂一行 ``key=value``；返回 ``True`` 表示这一行让读数真的变了。"""
        name = str(key or "").strip()
        raw = str(value or "").strip()
        if not name:
            return False
        changed = False
        if name in ("out_time_us", "out_time_ms"):
            # `out_time_ms` 在 ffmpeg 里实际也是微秒（历史命名），别按毫秒换算。
            try:
                seconds = float(raw) / 1_000_000.0
            except ValueError:
                return False
            if seconds > self.out_s:
                self.out_s = seconds
                changed = True
        elif name == "out_time":
            seconds = parse_seconds(raw)
            if seconds > self.out_s:
                self.out_s = seconds
                changed = True
        elif name == "frame":
            try:
                count = int(float(raw))
            except ValueError:
                return False
            if count != self.frame:
                self.frame = max(0, count)
                changed = True
        elif name == "fps":
            try:
                rate = float(raw)
            except ValueError:
                return False
            if rate >= 0:
                self.fps = rate
                changed = True
        elif name == "total_size":
            try:
                size = int(float(raw))
            except ValueError:
                return False
            if size >= 0:
                self.written_bytes = size
                changed = True
        elif name == "bitrate":
            # `6842.3kbits/s` → 6842.3（只留数字部分）
            digits = "".join(ch for ch in raw if ch.isdigit() or ch in ".-")
            try:
                rate = float(digits)
            except ValueError:
                return False
            if rate >= 0:
                self.bitrate_kbps = rate
                changed = True
        elif name == "speed":
            speed = parse_speed(raw)
            if speed > 0:
                self.speed_x = speed
                changed = True
        return changed

    # -- 输出 ---------------------------------------------------------------

    def percent(self) -> float:
        """浮点百分比（2 位小数）；时长未知时返回 0。"""
        if self.duration <= 0:
            return 0.0
        return round(min(99.99, max(0.0, self.out_s / self.duration * 100.0)), 2)

    def window_speed(self, now: float | None = None) -> float:
        """最近 :data:`WINDOW_S` 秒的实际推进倍速（Δ已编秒数 / Δ墙钟秒）。"""
        if len(self._samples) < 2:
            return 0.0
        moment = self._clock() if now is None else now
        cutoff = moment - WINDOW_S
        recent = [(wall, out) for wall, out in self._samples if wall >= cutoff]
        if len(recent) < 2:
            return 0.0
        first_wall, first_out = recent[0]
        last_wall, last_out = recent[-1]
        span = last_wall - first_wall
        if span <= 0.2:
            return 0.0
        return max(0.0, (last_out - first_out) / span)

    def snapshot(self, now: float | None = None) -> ProgressSnapshot:
        """算出这一刻的读数（不改内部状态，可反复调用）。"""
        moment = self._clock() if now is None else now
        active = self.active_elapsed_s(moment)
        cum_speed = (self.out_s / active) if active > 0.5 and self.out_s > 0 else 0.0
        window = self.window_speed(moment)
        speed = mix_speed(window, cum_speed)
        avg_fps = (self.frame / active) if active > 0.5 and self.frame > 0 else 0.0
        eta: float | None = None
        if (
            self.duration > 0
            and active >= self._warmup_s
            and self.out_s >= MIN_OUT_S
            and speed > 0
        ):
            eta = max(0.0, (self.duration - self.out_s) / speed)
        return ProgressSnapshot(
            out_s=self.out_s,
            frame=self.frame,
            fps=self.fps,
            avg_fps=avg_fps,
            speed_x=self.speed_x,
            avg_speed_x=speed,
            written_bytes=self.written_bytes,
            bitrate_kbps=self.bitrate_kbps,
            percent=self.percent(),
            eta_s=eta,
            elapsed_s=max(0.0, moment - self._started),
            active_elapsed_s=active,
        )

    def sample(self, now: float | None = None) -> None:
        """把当前 ``out_s`` 记进滑动窗口（只在真正上报时调用，避免无意义样本）。"""
        moment = self._clock() if now is None else now
        self._samples.append((moment, self.out_s))
        cutoff = moment - WINDOW_S * 2
        if len(self._samples) > 64:
            self._samples = [(wall, out) for wall, out in self._samples if wall >= cutoff][-64:]

    def should_emit(self, now: float | None = None) -> bool:
        """节流：0.25s 一次；百分比长期不动时最多静默 1.5s（否则看起来像卡死）。"""
        moment = self._clock() if now is None else now
        if moment - self._last_emit < self._emit_interval:
            return False
        pct = self.percent()
        if abs(pct - self._last_pct) < 0.005 and moment - self._last_emit < SAME_PCT_REFRESH_S:
            return False
        self._last_emit = moment
        self._last_pct = pct
        return True

    def mark_emitted(self) -> None:
        """外部强制上报后同步节流状态（阶段切换时用）。"""
        self._last_emit = self._clock()
        self._last_pct = self.percent()


# 阶段名（对齐 HandBrake 的「阶段 N，共 M 个阶段」）。
PHASE_BURN_LAYER = "渲染字幕图层"
PHASE_ENCODE = "视频编码"
PHASE_CHAPTERS = "写入章节"


def phase_for(
    mode: str,
    ratio: float,
    progress_base: float,
    stage: str,
    *,
    has_chapter_phase: bool = False,
) -> tuple[int, int, str]:
    """当前处于第几阶段 / 共几阶段 / 阶段名。

    * 烧录硬字幕：``1/2 渲染字幕图层`` → ``2/2 视频编码``（前 10% 是图层渲染）；
    * 软字幕 / 仅封装且要写章节：``1/2 视频编码`` → ``2/2 写入章节``；
    * 其余：``1/1 视频编码``。

    纯函数，返回 ``(index, total, label)``；界面直接显示，不再各自推算。
    """
    if mode == "burn" and progress_base > 0:
        if ratio < progress_base:
            return 1, 2, PHASE_BURN_LAYER
        return 2, 2, PHASE_ENCODE
    if has_chapter_phase:
        # 只认 remux 阶段自己那句「正在写入章节…」：编码阶段的文案是
        # 「正在编码（章节随后写入）…」，按「章节」二字判断会把它误判成第二阶段。
        if PHASE_CHAPTERS in str(stage or ""):
            return 2, 2, PHASE_CHAPTERS
        return 1, 2, PHASE_ENCODE
    return 1, 1, PHASE_ENCODE


def pump(tracker: ProgressTracker, on_progress, duration: float) -> None:
    """节流 + 上报（读线程每取到一行进度就调一次）。

    把「该不该报 / 报什么」收在一处：``video_export._progress_reader`` 因此只剩
    「起进程、读队列、看令牌」。``on_progress`` 是普通可调用对象，本模块不 import
    任何 UI / 服务层。
    """
    now = tracker.now()
    if not tracker.should_emit(now):
        return
    tracker.sample(now)
    if on_progress is None:
        return
    snap = tracker.snapshot(now)
    extras = snap.to_extras()
    if snap.speed_x > 0:
        # 旧字段（字符串 `4.78x`）保留给历史客户端；新界面读 `speed_x`。
        extras["speed"] = f"{snap.speed_x:.2f}x"
    on_progress(snap.out_s, int(snap.percent) if duration > 0 else None, extras)


def apply_batch_eta(payload: dict, done_s: float, total_s: float) -> None:
    """按整批口径覆盖 ``payload["eta_s"]``（单章 ETA 会让切章时剩余时间暴涨）。"""
    eta = batch_eta_s(done_s, total_s, float(payload.get("avg_speed") or 0.0))
    if eta is not None:
        payload["eta_s"] = round(eta, 2)
