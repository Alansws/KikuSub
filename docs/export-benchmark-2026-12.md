# 导出性能基准与结论（Phase 0 / Phase 2 实测）

本机：Apple M4 Pro（14 核：10P+4E）/ FFmpeg 9.0.2 / macOS 15。
样本：60 秒 1920×1080 H.264 + AAC 合成片；命令
`python tools/eval/bench_export.py --media <1080p-60s> --duration 60`。

## 一、优化前（基线，commit `b9b83cb`）

| 模式 | 编码 | quiet | balanced | max |
|---|---|---|---|---|
| soft | h264 | 7.50× | 7.50× | 6.37× |
| soft | hevc | 7.00× | 6.98× | 6.96× |
| burn | h264 | 6.70× | 5.96× | 6.35× |
| burn | hevc | 6.43× | 6.42× | 5.77× |

三档几乎无差异（soft hevc 7.00 / 6.98 / 6.96）——正是清单 F7 的「性能档位无感」。

## 二、优化后

| 模式 | 编码 | quiet | balanced | max | max/quiet |
|---|---|---|---|---|---|
| soft | h264 | 5.87× | 7.43× | 14.95× | **2.55** |
| soft | hevc | 6.17× | 6.93× | 11.45× | **1.86** |
| burn | h264 | 7.27× | 6.54× | 13.30× | **1.83** |
| burn | hevc | 6.91× | 7.00× | 11.45× | **1.66** |

`max / quiet ≥ 1.6×` 全部达标。

## 三、每一项的实测依据

1. **零拷贝 `videotoolbox_vld`**：`-hwaccel_output_format videotoolbox_vld` + 不传
   `-pix_fmt`（传了 FFmpeg 会插 auto_scale 并报 "Impossible to convert"）。单独启用
   收益很小（5.08s vs 5.03s）——M4 Pro 的 Media Engine 带宽不是瓶颈，**它必须和
   `-prio_speed 1` 组合**才有效。
2. **`-prio_speed 1 -power_efficient 0`**：1080p 60s HEVC 8.4s → 5.0s（+68%）。这是
   `max` 档提速的真正来源。
3. **H.264 硬编恒为 ~7.4×**，任何 VT 选项都拉不动（`-realtime` / `-prio_speed` /
   `-power_efficient` / 去 VBV 全试过）；而 `libx264 -preset veryfast` 实测 ~16×。
   因此 `max` 档 h264 **优先软编**，quiet/balanced 仍走硬编（功耗与发热优先）。
4. **`-threads N` 是隐形减速陷阱**：`libx264 -threads 2/4` 把 3.5s 拖到 7.5s（帧线程与
   lookahead 被钉死）。三档只收敛 `-filter_threads`，编码器线程交还 FFmpeg。
5. **硬字幕**：旧「17 路 `-loop 1` PNG 常驻 + 60 层嵌套 `if(between(...))` 的 crop +
   17 级 overlay」换成**单路 `ffconcat` 透明字幕流 + 1 个 overlay**。逐帧抽检
   （0.5/1.2/2.2/2.7/4.0s）颜色与时间戳完全对上（误差 ≤ 1 帧）。
   **实测踩到的坑**：concat 流若只补到最后一句（+0.1s），`overlay` 的 `shortest=1`
   会把整片一起截短——6 秒源片只出 5.23 秒。现在尾部补到 `plan.duration`，
   并由 `test_burn_subtitle_timing_and_full_duration` 逐帧锁住。字幕 PNG 渲染改为
   `ThreadPoolExecutor` 并行（quiet=2 / balanced=4 / max=min(8,cores)）。
6. **音频直通**：源为 AAC 时 `-c:a copy`，省掉整片音频重编。

## 四、未采纳（有实测依据，不是没做）

- **长片 `max` 档多 Worker 分段并行**：M4 Pro 上 2×30s 并行 5.11s / 串行 5.68s /
  单进程 60s 5.08s——硬件编码会话已把 Media Engine 吃满，并行只多 11%，却要多一次
  concat 和更高的峰值内存。不引入（清单 §P-B2 注里预留的「按基准决定」，这里就是基准结论）。
- **`libx265` 替代硬编**：`ultrafast` 7.6s、`veryfast` 18.5s，都慢于硬编 5.1s。不换。
- **去 VBV（`-q:v` 代替 `-b:v`）**：`h264` 8.18s → 7.60s，只有 7% 却让码率不可控，
  不采纳。
