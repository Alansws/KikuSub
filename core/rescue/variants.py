"""急救候选轨的**音频配方**：四条定死的轨道，纯 numpy、零 IO。

## 配方从哪来

不是拍脑袋，是 `outputs/eval/rescue/screenshot-5-r1/` 那 5 句的实测结论
（见 `docs/劣质音频急救-技术规划-2026-12.md` §10.2）：

| 句 | 实测最优配方 |
| --- | --- |
| S321 | 纯左声道（局部归一化反而劣化到 52%） |
| S354 | 纯左声道（用户明确偏好；与「左 + 局部归一化」CER 同为 13.3%） |
| S324 | 右声道 + 局部归一化 |
| S329 | 右声道 + 局部归一化 |

也就是说「哪一路声道」和「要不要局部归一化」是**两个正交维度**。完整做法是
2×3 = 6 条，单次转写从 4 次变 6 次。方案 §2.4 的决定是先做 **4 条**
（`L`、`R`、`M+lvl`、`M`）：`L`/`R` 只做峰值归一化已覆盖 S321/S354 的最优，
`M+lvl` 覆盖 S324/S329。6 条留作调参开关，不进默认路径。

## 为什么 L / R 不加任何 DSP

能不加处理就不加。S354 实测「纯左声道」与「左声道 + 局部归一化」CER 同为
13.3%，而用户偏好前者。急救是听感问题，不是指标问题。

## 为什么局部归一化是核心

五句的峰值比中位语声高 16–30 dB。**全局**峰值归一化被最响的那一下（贴麦的
一口大喘气）锁死，中间真正要听的人声提不上来——`load_wav_mono` 的
`0.85/max` 就是这么失效的。0.5s 块的局部归一化直接解决这一点：S324、S329
的改善全部来自这里。

## 边界

本模块**不 import 任何 IO / 模型 / 服务层**：只吃 `np.ndarray` 出 `np.ndarray`，
所以能被单测直接覆盖，也能被 `node` 之外的任何调用方复用。
"""

from __future__ import annotations

import numpy as np

# 峰值归一化的目标。0.85 而不是 1.0：留 1.5 dB 余量，后续 VAD / 模型侧的任何
# 微小增益都不会削波。
TARGET_PEAK = 0.85
# 局部归一化的块长（秒）。0.5s 是实测用的值，再短会把音节内的包络压平。
LOCAL_BLOCK_S = 0.5
# 单块最大增益（倍）。6× ≈ 15.6 dB：再高会把该块的底噪一起提成嘶声。
LOCAL_MAX_GAIN = 6.0
# 整条统一限幅上限。局部归一化会让相邻块出现台阶，统一压到 0.9 防削波。
LOCAL_CEILING = 0.9
# 低于这个峰值认为是静音：不放大（否则静音段会变成一片嘶声）。
SILENCE_PEAK = 1e-5
# 判「两路内容相同」的阈值：单声道源被 ffmpeg 复制成 L=R 时差值恒为 0。
MONO_EPS = 1e-4

#: 候选轨的展示顺序**固定**，不排序、不推荐（方案 §3「select.py 取消」）。
#: 用户手选，程序不再制造第二个真源。
CANDIDATE_ORDER = ("L", "R", "M_lvl", "M")


def channels(stereo: np.ndarray) -> dict[str, np.ndarray]:
    """把 `(frames, 2)` 立体声拆成 `{"L","R","M"}` 三条单声道。

    `M` 是 `(L+R)/2`——与播放器里听到的「居中成分」一致。**不做** `(L−R)/2`：
    实测里没有一句靠中置抵消救回来，而它会同时抹掉居中的目标人声。
    """
    data = np.asarray(stereo, dtype=np.float32)
    if data.ndim == 1:
        # 单声道文件被当成「已经是 M」：调用方不需要先判断维度。
        mono = np.ascontiguousarray(data)
        return {"L": mono, "R": mono.copy(), "M": mono}
    if data.ndim != 2:
        raise ValueError(f"立体声数组应该是 (frames, channels)，收到 {data.shape}")
    if data.shape[1] == 1:
        mono = np.ascontiguousarray(data[:, 0])
        return {"L": mono, "R": mono.copy(), "M": mono}
    left = np.ascontiguousarray(data[:, 0], dtype=np.float32)
    right = np.ascontiguousarray(data[:, 1], dtype=np.float32)
    return {"L": left, "R": right, "M": (left + right) * 0.5}


def is_effectively_mono(stereo: np.ndarray) -> bool:
    """两路内容是否相同（单声道源被 ffmpeg 复制成 L=R）。

    单声道源不存在「选边」这件事，候选条只该出 `M` / `M_lvl`。不给用户两条
    听起来一模一样、点哪条都一样的按钮。
    """
    data = np.asarray(stereo, dtype=np.float32)
    if data.ndim != 2 or data.shape[1] < 2:
        return True
    if data.shape[0] == 0:
        return True
    diff = float(np.max(np.abs(data[:, 0] - data[:, 1])))
    return diff <= MONO_EPS


def peak_normalize(x: np.ndarray, target: float = TARGET_PEAK) -> np.ndarray:
    """整条按峰值缩放 `target`（只做这一件事，不加任何滤波 / 门限）。

    峰值低于 :data:`SILENCE_PEAK` 时原样返回：把静音放大 10 万倍只会得到嘶声。
    """
    audio = np.asarray(x, dtype=np.float32)
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    if peak < SILENCE_PEAK:
        return np.ascontiguousarray(audio)
    return np.clip(audio * (float(target) / peak), -1.0, 1.0).astype(np.float32, copy=False)


def local_normalize(
    x: np.ndarray,
    sr: int,
    *,
    block: float = LOCAL_BLOCK_S,
    target: float = TARGET_PEAK,
    max_gain: float = LOCAL_MAX_GAIN,
    ceiling: float = LOCAL_CEILING,
) -> np.ndarray:
    """按 `block` 秒切块，逐块把峰值拉到 `target`，再统一限幅。

    定义（方案 §3.2 写死，别自由发挥）：

    1. 按 `block` 秒切块；
    2. 每块 `gain = min(max_gain, target / block_peak)`；
    3. 整条乘完后统一限幅到 `≤ceiling`（防削波）；
    4. `block_peak < SILENCE_PEAK` 的块**不放大**（静音段不变噪声）。

    这正是「全局峰值归一化被最响的一下锁死」的解药：一块里的一口喘气只影响
    这一块，不会再拖住整条窗口的增益。
    """
    audio = np.asarray(x, dtype=np.float32)
    if audio.size == 0:
        return np.ascontiguousarray(audio)
    rate = int(sr)
    if rate <= 0:
        raise ValueError(f"采样率必须为正数，收到 {sr}")
    block_samples = max(1, int(round(float(block) * rate)))
    total = audio.size
    gains = np.ones(total, dtype=np.float32)
    for start in range(0, total, block_samples):
        end = min(total, start + block_samples)
        chunk = audio[start:end]
        peak = float(np.max(np.abs(chunk))) if chunk.size else 0.0
        if peak < SILENCE_PEAK:
            continue
        gains[start:end] = min(float(max_gain), float(target) / peak)
    scaled = audio * gains
    return np.clip(scaled, -float(ceiling), float(ceiling)).astype(np.float32, copy=False)


def lowpass(x: np.ndarray, sr: int, cutoff_hz: float, *, half_taps: int = 24) -> np.ndarray:
    """窗函数 sinc 低通（降采样前的抗混叠）。

    为什么自己写而不是引入 scipy：`requirements.txt` 里没有 scipy，打包体积与
    平台轮子都不该为了一条 30 行的滤波而增加。24 个半抽头（49 抽头）在这个
    用途上足够：通带到截止点前 1 kHz 平坦，阻带衰减约 60 dB。
    """
    audio = np.asarray(x, dtype=np.float32)
    if audio.size == 0 or float(cutoff_hz) <= 0:
        return np.ascontiguousarray(audio)
    rate = float(sr)
    if rate <= 0:
        raise ValueError(f"采样率必须为正数，收到 {sr}")
    # 归一化到 Nyquist：sinc 的自变量用「周期数」。
    normalized = max(1e-6, min(0.4999, float(cutoff_hz) / rate))
    half = max(2, int(half_taps))
    taps = np.arange(-half, half + 1, dtype=np.float64)
    kernel = 2.0 * normalized * np.sinc(2.0 * normalized * taps)
    kernel *= np.blackman(kernel.size)
    total = float(kernel.sum())
    if total == 0.0:
        return np.ascontiguousarray(audio)
    kernel /= total
    # 'same' 保持长度不变，端点按零延拓处理（窗口本身已经两端淡出）。
    filtered = np.convolve(audio.astype(np.float64), kernel, mode="same")
    return filtered.astype(np.float32, copy=False)


def resample(x: np.ndarray, sr: int, target_sr: int) -> np.ndarray:
    """重采样到 `target_sr`：先低通抗混叠，再做线性插值。

    只服务「把 44.1k 候选送进 16k 的 ASR 入口」这一件事。降采样前必须低通
    （否则 8 kHz 以上的能量会折叠回语音带，实测会直接毁掉识别）。升采样时
    低通截止点跟着目标走，不额外削高频。
    """
    audio = np.asarray(x, dtype=np.float32)
    src = int(sr)
    dst = int(target_sr)
    if src <= 0 or dst <= 0:
        raise ValueError(f"采样率必须为正数，收到 {sr} → {target_sr}")
    if src == dst or audio.size == 0:
        return np.ascontiguousarray(audio)
    if dst < src:
        # 截止点取目标 Nyquist 的 90%：给滤波器滚降留出余量。
        audio = lowpass(audio, src, 0.45 * dst)
        positions = np.arange(0, audio.size, src / dst, dtype=np.float64)
    else:
        # 升采样：先按源 Nyquist 低通，再插值（去掉镜像）。
        audio = lowpass(audio, src, 0.45 * src)
        positions = np.arange(0, audio.size, src / dst, dtype=np.float64)
    positions = positions[positions < audio.size - 1]
    if positions.size == 0:
        return np.zeros(0, dtype=np.float32)
    base = np.arange(audio.size, dtype=np.float64)
    out = np.interp(positions, base, audio.astype(np.float64))
    return out.astype(np.float32, copy=False)


def mix_for_asr(x: np.ndarray, sr: int, target_sr: int = 16000) -> np.ndarray:
    """候选单声道 → 送 ASR 的数组：重采样 + 峰值保护（不再做任何归一化）。

    归一化已经在候选配方里做完了；这里再归一化一次会让「L 有处理 / L 没处理」
    这两种候选的差异被抹平，而那正是用户在听的差别。
    """
    audio = resample(x, sr, target_sr)
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    # 只防越界，不提增益：候选已经归一化过，这里出现 >1 说明重采样过冲。
    if peak > 1.0:
        audio = audio / peak
    return np.ascontiguousarray(audio, dtype=np.float32)


__all__ = [
    "CANDIDATE_ORDER",
    "LOCAL_BLOCK_S",
    "LOCAL_CEILING",
    "LOCAL_MAX_GAIN",
    "MONO_EPS",
    "SILENCE_PEAK",
    "TARGET_PEAK",
    "channels",
    "is_effectively_mono",
    "local_normalize",
    "lowpass",
    "mix_for_asr",
    "peak_normalize",
    "resample",
]
