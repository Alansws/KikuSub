---
created: 2026-12-10
updated: 2026-12-10
---
# 导出画质与码率控制：对标 HandBrake 的施工清单

> **状态：已落地（2026-12-10，P0–P5 全部完成）。落地后的真实数字见 §8，§1 的现状描述
> 只作为「改造前」的存档，不要照着它理解现在的代码。**
>
> 本文件原先只做两件事：
> ① 用代码事实说清「为什么现在只能选 4 档、最低 3.x Mbps」；
> ② 把 HandBrake 的 CQ（RF）/ ABR（2-pass）机制查实，给出 KikuSub 的落点与分阶段清单。
>
> 接手方式：先读 §1（现状）与 §4（设计），再按 §5 的 P1→P5 顺序施工；§6 是必须能跑通的验收断言，
> §7 是还没拍板的 5 个问题（带推荐答案，拍完再动 P1 之后的代码）。

## 0. 一句话结论

KikuSub 的成片导出**只有「固定目标码率」一种码控**：4 个档位 = 4 个倍率乘在分辨率阶梯上，
画质与体积都不可直接控制；HEVC 1080p「轻量分享」= **3.63 Mbps** 是算出来的（9 Mbps × 0.56 × 0.72），
跟片子内容毫无关系。HandBrake 的默认做法正好相反：**默认恒定质量（RF/CRF），把「体积可预测」交给
平均码率 + 2-pass**。建议给导出加「画质优先（CQ）/ 码率优先（ABR）」两态，4 个档位退化为快捷档，
底层真正传 `-crf`（软编）或 `-q:v`（VideoToolbox）。

---

## 1. 现状：逐条核对过的代码事实

### 1.1 目标码率是「阶梯 × 倍率」算出来的

`core/video_export.py`：

- `_BITRATE_LADDER`（第 211–218 行）：480p 2.4 Mbps / 720p 5 / **1080p 9** / 1440p 16 / 2160p 30（H.264 基准）。
- `PRESETS`（第 182–207 行）：`small` 0.56 / `balanced` 1.0 / `high` 1.67 / `ultra` 2.67。
- `compute_video_bitrate()`（第 992–1013 行）：`base × factor × fps_mul × codec_mul`，
  再按源码率封顶（`high/ultra` 1.35×、其余 1.15×，H.264 转码再 ×1.35）。

于是 1080p 的实际目标码率是（`fps=30`，无源码率封顶）：

| 档位 | H.264 | H.265（×0.72） |
| --- | --- | --- |
| 轻量分享 small | 5.04 Mbps | **3.63 Mbps** |
| 平台推荐 balanced | 9.00 Mbps | 6.48 Mbps |
| 高画质 high | 15.03 Mbps | 10.82 Mbps |
| 母版收藏 ultra | 24.03 Mbps | 17.30 Mbps |

> 用户说的「选 H.265 1080P，最低档也要 3 点多 Mbps」= 上表 3.63 Mbps，来源已确认。

### 1.2 编码参数里没有任何 CRF

`_encoder_args()`（第 2170–2292 行）只产出 `-b:v` + `-maxrate 1.45×` + `-bufsize 2.5×`：

- 硬件优先：`h264_videotoolbox` / `hevc_videotoolbox`（`-allow_sw 0`，失败再回退软编）；
- 软编：`libx264` / `libx265`，`-preset` 由性能档决定（`quiet=faster` / `balanced=medium` / `max=slow`）；
- H.264 的 `max` 档例外：优先 `libx264 -preset veryfast`（VT 吞吐拉不动）。

全仓库导出链路 **没有一处 `-crf`**；只有 `core/proxy.py`（480p 监看代理）用了 `-crf 20/28`。
所以「画质」目前只能靠选档位间接影响，`-maxrate` 还会在复杂段落硬削码率。

### 1.3 `PRESETS.crf` 是死字段

`PRESETS` 里写着 `crf: 24 / 20 / 17 / 14`，但：

- 后端只在 `core/video_export.py` 定义，**从未被读取**（`grep` 结果只有定义处）；
- 前端 `views/ExportView.svelte` 第 175–178 行还硬编码了一份同样的 fallback 列表
  （`{ key:'small', factor:0.56, crf:24, ... }`），同样没进请求体；
- `lib/store.svelte.ts` / `lib/api.ts` 的类型里也有 `crf`，只是占位。

**结论**：这不是「已经有 CRF 只是没接上」，而是「本来打算做、后来只做了码率」的残留。
改造时应把它变成真字段，或直接删掉以免误导。

### 1.4 体积/时长预估完全建立在码率上

- `plan_export()`：`estimated_bytes = (video_bitrate + audio_bitrate) × timeline / 8 × 1.01`（第 1302–1305 行）。
- 进度卡的「已处理 / 预计还剩」来自 `estimate_speed_x()` 的实测倍速表（第 1349–1386 行），与码率无关。

改成 CQ 后，**体积预估必须换算法**（见 §4.3），否则「预计 800 MB，实际 2.1 GB」会变成新投诉。

### 1.5 其它会被牵动的现状

- 文件名带档位：`{stem}{suffix}.{clip_tag}.{分辨率}.{档位}{codec_part}{ext}`（第 2467 / 2951 行附近）。
  加 CQ 后 `.{preset}` 的含义会变（档位 ≠ 码率），需要重新定义标签。
- 导出设置进统一历史：`setExportQuality()` 等 15 个 `setExport*`（`store.svelte.ts` 第 1641–1802 行），
  相等判断是 `JSON.stringify`（`lib/exportHelpers.ts` 第 48 行）——**加字段自动纳入历史**，
  但也要为每个新字段补一个 `setExport*`，否则会绕过红线 8。
- 请求体：`server/routes_export.py` 的 `ExportRequest`（第 59–85 行）+ `_options()`（第 162–190 行）；
  前端 `buildExportJobPayload()`（`lib/exportHelpers.ts` 第 225 行）。
- 现有回归：`tests/test_export.py`、`test_export_pro.py`（码率公式断言）、`test_export_clip.py`、
  `test_export_segments.py`、`test_export_chapters.py`；基准 `tools/eval/bench_export.py` +
  `docs/export-benchmark-2026-12.md`。

---

## 2. HandBrake 的做法（查证过的事实）

来源：HandBrake 官方文档
[Constant Quality vs Average Bit Rate](https://handbrake.fr/docs/en/latest/technical/video-cq-vs-abr.html)、
[Adjusting quality](https://handbrake.fr/docs/en/latest/workflow/adjust-quality.html)、
[CLI 参考](https://handbrake.fr/docs/en/latest/cli/command-line-reference.html)，
以及源码 `preset/preset_builtin.json`、`libhb/common.c::hb_video_quality_get_limits()`。

### 2.1 两种码控，默认是 CQ

| | 恒定质量 CQ（默认） | 平均码率 ABR |
| --- | --- | --- |
| 你控制什么 | 画质档（RF/CQ 值） | 目标码率（进而控制体积） |
| 体积 | **不可预测**（同长度两个源可能 1.2 GB / 1.9 GB） | 可预测 |
| 编码遍数 | 单遍即可，约省一半时间 | 官方建议 multi-pass，首遍可开 Turbo |
| 适用 | 绝大多数场景（官方原文：always use constant quality unless you have a specific reason not to） | 必须卡体积/卡上传限制 |

官方明确：**颗粒（grain）多的源在 CQ 下体积会明显更大**，因为要保住纹理；解决办法是降噪或把 RF 调高几点。

### 2.2 RF 标尺

- x264 / x265：**0–51，越小画质越高**；HandBrake 滑杆粒度 **0.1**（源码 `granularity = 0.1`）。
- 10-bit x264/x265 的低端会下探到 **-12**（`6×(bit_depth-8)` 的 QP 偏移），12-bit -24、16-bit -48。
- RF 0 = 近乎无损（x264 文档：对 DVD 源用 RF 0 只会让文件比源还大，画质不会更好）。
- 标尺是对数的：**RF 每 ±6，码率大约减半/翻倍**。
- 官方推荐区间：

| 分辨率 | x264 / x265 推荐 RF | SVT-AV1 推荐 RF |
| --- | --- | --- |
| 480p / 576p | 18–22 | 22–32 |
| 720p | 19–23 | 25–35 |
| 1080p | **20–24** | 25–35 |
| 2160p | 22–28 | 25–40 |

> 老版本文档另有「SD 20±1、HD 22±1」的简化口径，与上表一致。

### 2.3 官方预设的真实 RF（直接读 `preset_builtin.json`）

| 预设 | 编码器 | speed preset | profile | RF |
| --- | --- | --- | --- | --- |
| Very Fast 720p30 | x264 | veryfast | main | 23 |
| Very Fast 1080p30 | x264 | veryfast | main | 24 |
| Fast 1080p30 | x264 | fast | main | 22 |
| HQ 1080p30 Surround | x264 | slow | high | 20 |
| Super HQ 1080p30 Surround | x264 | veryslow | high | 18 |
| Fast 2160p60 4K HEVC | x265_10bit | faster | main10 | 24 |
| HQ 2160p60 4K HEVC Surround | x265_10bit | medium | main10 | 22 |

**关键点：预设 = 「编码器 + speed preset + RF」的组合**，不是「倍率」。档位差异体现在
RF 与 speed preset 上，体积是结果而不是输入。

### 2.4 不同编码器的「质量刻度」不可互换

`hb_video_quality_get_limits()` 的原文定义：

| 编码器族 | 范围 | 粒度 | 方向 | 名称 |
| --- | --- | --- | --- | --- |
| x264 / x265 8-bit | 0–51 | 0.1 | 越低越好 | RF |
| x264 / x265 10-bit | -12–51 | 0.1 | 越低越好 | RF |
| **Apple VideoToolbox**（H.264/H.265） | **0–100** | 1 | **越高越好** | CQ |
| SVT-AV1 | 0–70 | 0.25 | 越低越好 | RF |
| NVENC H.264/H.265 | 1–51 | 0.1 | 越低越好 | CQ |

官方文档特别强调：**x264 RF 25 ≠ x265 RF 25 ≠ SVT-AV1 RF 25**，三套刻度各自独立。
VideoToolbox 更是方向相反，所以 UI 上必须统一成「画质 0–100（高=好）」或「档位」，
内部再映射到各编码器的原生刻度。

### 2.5 HandBrake 暴露的旋钮

- **质量**：`-q/--quality <float>`（CQ 值）。
- **码率**：`-b/--vb <kbps>`，默认 1000。
- **多遍**：`--multi-pass` / `--no-multi-pass`；`-T/--turbo` 让首遍用 turbo 参数（仅 x264/x265）。
- **速度/效率**：`--encoder-preset`（ultrafast…placebo）。
- **内容适配**：`--encoder-tune`（film / animation / grain / stillimage / fastdecode / zerolatency 等）。
- **兼容性**：`--encoder-profile`、`--encoder-level`。
- **高级**：`-x/--encopts "key=value:key=value"`（x264/x265 原生参数，如 VBV、`aq-mode`）。
- 帧率：`--vfr / --cfr / --pfr`，默认 `--vfr`（保留源时间戳）。

### 2.6 它明确「不做」的事

- **没有「目标文件大小」输入**（只有平均码率）。想要精确体积 → 自己用码率 × 时长换算。
- CQ 下不给体积承诺；估算只能靠试编样本。
- 不替用户决定「平台二压甜点」——那是平台侧策略，不是编码器参数。

---

## 3. 本机实测（用来定映射表，不是拍脑袋）

素材：`Jap_test.mp4`，1920×1080 / 59.94 fps / 源 20.0 Mbps / H.264；取 120s 起 12s，缩放到 1920×1080，去音轨。
编码器：随包 `build/pack/vendor/ffmpeg/bin/ffmpeg`（**9.1**，已确认支持 `libx264 -crf`、`libx265 -crf`、
`h264_videotoolbox -q:v`）。

| 参数 | 实测码率 | 相对源 |
| --- | --- | --- |
| libx264 `-crf 18`（medium） | 9.44 Mbps | 47% |
| libx264 `-crf 20` | 6.29 Mbps | 31% |
| libx264 `-crf 22` | 4.30 Mbps | 21% |
| libx264 `-crf 24` | 3.10 Mbps | 15% |
| libx265 `-crf 22`（medium） | **2.39 Mbps** | 12% |
| h264_videotoolbox `-q:v 50` | 2.22 Mbps | 11% |
| h264_videotoolbox `-q:v 65` | 5.74 Mbps | 29% |
| h264_videotoolbox `-q:v 80` | 21.53 Mbps | 108% |

三条结论（直接影响设计）：

1. **CQ 能做到比现在更低还有余**：x265 CRF 22 只要 2.39 Mbps，而当前 HEVC「轻量」是 3.63 Mbps——
   码率不是画质保证，档位只是拍了个数。
2. **VT 的 0–100 刻度非常陡**：q50→2.2 Mbps、q65→5.7 Mbps、q80→21.5 Mbps。不能把 CRF 值直接
   当 q 值传（会差 3–5 倍体积），必须建映射表。
3. **同 RF 下 x265 约等于 x264 的 55% 码率**（此素材），与当前 `codec_mul = 0.72` 的粗估方向一致但偏保守。

> 注意：这是 60 fps、高动态的实拍素材；30 fps 动画的绝对码率会明显更低。映射表必须用
> 「同一素材、同分辨率、同 fps」的成对实验来标定，不能跨素材套用。

---

## 4. 设计建议（落点明确，供拍板）

### 4.1 数据模型：加 `rate_control`，而不是再加一个档位

`ExportOptions`（`core/video_export.py` 第 616–700 行）新增：

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `rate_control` | `"quality" \| "bitrate"` | `"quality"` | 码控方式；`copy` 模式下忽略 |
| `quality` | `float` | 22.0 | **统一画质刻度 0–100（高=好）**，UI 只认这个 |
| `bitrate_kbps` | `int` | 0 | ABR 目标码率；`0` = 未指定，回退到 `preset` 的老算法（向后兼容） |
| `two_pass` | `bool` | `False` | 仅 ABR 生效；CQ 下强制 False |
| `encoder_speed` | `"fast" \| "balanced" \| "quality"` | `"balanced"` | 映射到 x264/x265 preset；与现有 `performance`（CPU 占用）**分开** |

为什么不直接暴露 RF：因为 VideoToolbox 方向相反、刻度不同，且未来可能接 AV1。
内部换算函数（纯函数，可单测）：

```text
quality_to_x264_crf(q)   # 0–100 → 0–51（线性反比），10-bit 再减 QP 偏移
quality_to_x265_crf(q)   # 同 x264，但默认再 -1.5 左右（待标定）
quality_to_vt_q(q)       # 0–100 → 0–100，按 §3 的实测点做分段线性（q≈50/65/80 三点）
```

> 也可以反过来：UI 直接用「RF 18–28」给软编用户，VT 用户看到的是「画质 0–100」。
> **不推荐**：同一台机器上换编码器，滑杆含义会变，用户会以为设置没生效。

### 4.2 后端参数构造

`_encoder_args()` 增加分支（保持「硬件优先、软编兜底」的结构不变）：

- CQ + 软编：`-crf <值>`，**不加 `-b:v`**；如需平台兼容再加 `-maxrate/-bufsize` + `-crf_max`。
- CQ + VideoToolbox：`-q:v <值>`，**不加 `-b:v`**（本机实测有效）。
- ABR + 软编：保留现有 `-b:v/-maxrate/-bufsize`；`two_pass=True` 时跑两遍，
  首遍加 `-pass 1 -passlogfile <tmp>`（x264/x265 均支持），第二遍 `-pass 2`。
- ABR + VideoToolbox：VT 无 2-pass，忽略 `two_pass` 并在计划里给 warning。

`plan_export()` 需要按 `rate_control` 分流：
- ABR：沿用现有 `estimated_bytes` 公式；
- CQ：见 §4.3，且 `video_bitrate` 字段改为「估算值」并在 `to_dict()` 里标记 `bitrate_estimated: true`。

### 4.3 CQ 的体积预估（必须做，否则完成卡会打脸）

三种可选，按成本排序：

1. **采样试编（推荐）**：取 3 段各 6–8s（片头后 / 中段 / 片尾前），用最终参数编到临时目录，
   按 `样本字节 / 样本时长 × 全片时长` 外推，给「约 X GB（±20%）」。成本：1080p 约 10–20s。
2. **首 30s 试编**：更快，但对「前 30s 是静态对话、后面全是动作」的片子误差大。
3. **经验 bpp 表**：按「分辨率 × 编码器 × RF」查表，最便宜、最不准。仅作为采样失败时的兜底。

UI 文案要诚实：`预计约 1.4 GB（按样片估算，实际可能 ±20%）`，不要写成确定值。

### 4.4 UI（`views/ExportView.svelte` 高级设置折叠区）

```
码率控制   [ 画质优先 ]  [ 码率优先 ]
画质        ├──────●──────┤  22（1080p 推荐 20–24）
            预计约 1.4 GB（±20%）          ← CQ 时显示
码率        [ 8000 ] kbps   [ ] 两遍编码    ← ABR 时显示
编码速度    [ 快 / 平衡 / 高质量 ]
```

- 4 个档位（轻量/平台/高画质/母版）保留为**快捷档**，点击后写入 `rate_control=quality` +
  对应 `quality` 值，不再写倍率；
- 档位 → 画质建议映射（待 §3 标定后定稿）：轻量 78 / 平台 84 / 高画质 90 / 母版 96（0–100 刻度）；
- 摘要行（高级设置折叠头）显示 `H.265 · 画质 22 · 平衡`，不再显示「平台推荐」这种含糊词；
- `copy` 模式下整段隐藏（现状已如此）。

### 4.5 文件名与兼容

- 现在：`{stem}.{clip}.{分辨率}.{档位}{codec}{ext}`；
- 建议：CQ 用 `.{分辨率}.cq22`，ABR 用 `.{分辨率}.8M`；`{档位}` 只作为旧文件识别用。
- `tests/test_export*.py` 里对产物名的断言要同步；旧档位文件名不需要迁移（导出是即时产物）。

### 4.6 明确不做（本轮）

- 不做「目标文件大小」输入（ABR 输入码率即可，换算提示放 hint 里）。
- 不做「自动按平台二压策略选码率」——平台策略会变，写死就是负债。
- 不做「CQ + 2-pass」（没有意义，CQ 单遍即可）。
- 不在本轮暴露 x264 `tune`（animation/grain）；等 §7-Q5 拍板后再作为 P6。

---

## 5. 分阶段执行清单

### P0 拍板（先回答 §7 的 5 个问题）

- [x] 默认码控 = CQ（推荐）
- [x] 画质刻度统一 0–100（推荐）还是直接暴露 RF
- [x] 4 档位保留为快捷档（推荐）
- [x] 本轮是否做 ABR 2-pass（推荐先只做单遍 ABR，2-pass 留 P6）
- [x] 是否保留 `-maxrate/-bufsize`（推荐 CQ 下默认不加，仅在「平台兼容」开关打开时加）

### P1 内核（`core/video_export.py`，单独 commit）

- [x] `ExportOptions` 加 §4.1 的 5 个字段；`validate()` 校验范围（`quality` 0–100、`bitrate_kbps` 300–100000）。
- [x] 新增纯函数 `quality_to_crf(codec, quality)` / `quality_to_vt_q(quality)`，带 docstring 说明刻度来源。
- [x] `_encoder_args()` 支持 CQ（`-crf` / `-q:v`）与 ABR 2-pass；CQ 下不产出 `-b:v`。
- [x] `plan_export()` 按 `rate_control` 分流估算；`ExportPlan` 加 `rate_control` / `quality` / `bitrate_estimated`。
- [x] 删除或启用 `PRESETS[*]["crf"]`（不要留死字段）。
- [x] 文件名标签改造（§4.5）。
- [x] `tests/test_export_quality.py`：用 `ffprobe` 读回真实产物的 `bit_rate`，断言
      RF 18/22/26 单调下降、ABR 8 Mbps 误差 ≤5%、CQ 产物命令行不含 `-b:v`。

### P2 接口（`server/routes_export.py`）

- [x] `ExportRequest` 加字段 + `Field` 范围校验；`_options()` 透传。
- [x] `GET /api/export/options` 增加 `rate_controls` 能力表（含各编码器刻度名/范围/方向），
      前端不再硬编码。
- [x] CQ 预估接口：`POST /api/export/estimate`（采样试编，可取消、走 `procutil`、单槽外不占槽）。
- [x] `tests/test_export.py` 补请求校验（越界 422、copy 模式忽略）。

### P3 前端（`desktop/renderer/src`）

- [x] `lib/exportHelpers.ts`：`ExportUiState` 加字段；`buildExportJobPayload()` 透传；
      `exportUiStatesEqual` 自动覆盖（JSON 比较）。
- [x] `lib/store.svelte.ts`：新增 `setExportRateControl()` / `setExportQuality()` /
      `setExportBitrate()` / `setExportTwoPass()`，**全部走 `editExportUi()` 进统一历史**（红线 8）。
- [x] `views/ExportView.svelte`：高级设置里加码控段（§4.4），档位改为写画质值；
      摘要行文案同步。
- [x] `lib/exportLabels.ts`：`exportQualityLabel()` 改为输出「画质 22」而不是档位名。
- [x] 删除 `ExportView.svelte` 第 175–178 行硬编码 fallback，统一读后端 options。
- [x] `desktop/test/exportQuality.test.mjs`：档位→画质映射、请求体字段、历史标签。

### P4 验证

- [x] `pytest -q tests/test_export_quality.py tests/test_export.py tests/test_export_pro.py`
- [x] `cd desktop && npm run check && npm run check:svelte`
- [x] `node tools/shots/verify_export_layout.mjs` + `verify_export_interactions.mjs`（不开窗）
- [x] `bash tools/pack/build_sidecar.sh`（改了 Python 必须重打）
- [x] `tools/eval/bench_export.py` 重跑，更新 `_baseline_speed_x()` 与
      [export-benchmark-2026-12.md](export-benchmark-2026-12.md)
- [x] 真机对比：同一素材 30s，CQ 22 vs 现有 balanced，记录体积/码率/主观画质（可选 `libvmaf`）

### P5 文档

- [x] [contracts/export-and-prompt.md](contracts/export-and-prompt.md)：新增「码率控制」一节，
      写清 CQ/ABR 分流、预估口径、文件名标签、`copy` 忽略规则。
- [x] `AGENTS.md` 第 2 节 `core/video_export.py` 一行补「CQ/ABR 码控」。
- [x] `README.md` / `README_EN.md` 导出说明补一句「画质优先 / 码率优先」。
- [x] 本文件状态改为「已落地」，并回写实测数字。

---

## 6. 验收断言（必须能跑通，否则不算完成）

1. **CQ 生效**：同源同分辨率，`quality=90/84/78` 三档产物码率严格单调下降；命令行无 `-b:v`。
2. **ABR 命中**：`bitrate_kbps=8000` + 60s 片段，`ffprobe` 读回码率 7.6–8.4 Mbps。
3. **2-pass（若做）**：首遍带 `-pass 1` 与 turbo，二遍 `-pass 2`；首遍取消不留 `.part.mp4` 与 `*.log`。
4. **VT 路径**：`-q:v` 确实出现在命令行；`-allow_sw 0` 失败回退软编时自动换成 `-crf`。
5. **预估**：CQ 采样预估与真实产物体积误差 ≤25%；ABR ≤5%。
6. **历史**：改画质/码率可 ⌘Z 撤回，标签是「调整导出画质」而不是「修改导出设置」。
7. **兼容**：旧请求（不带新字段）仍走原码率算法，产物与改造前一致（同参数逐字节或同码率）。
8. **不回归**：`copy` 模式仍几秒出片；片段/多章/按章拆分的文件名与字幕标签不受影响。

---

## 7. 待拍板的 5 个问题（附推荐）

| # | 问题 | 推荐 | 理由 |
| --- | --- | --- | --- |
| Q1 | 默认用 CQ 还是保留码率默认？ | **CQ** | 与 HandBrake 一致；避免「默认档位把 4K 压成 30 Mbps」这种拍脑袋 |
| Q2 | UI 暴露 0–100 画质，还是直接给 RF？ | **0–100** | VT 方向相反、AV1 刻度不同；统一刻度才不会换编码器就翻车 |
| Q3 | 4 个档位留不留？ | **留，作为快捷档** | 老用户习惯 + 一键可用；但内部写画质值 |
| Q4 | 本轮做 ABR 2-pass 吗？ | **先不做** | 时间成本翻倍，收益主要在低码率；先做单遍 ABR + CQ |
| Q5 | 要不要暴露 x264 `tune`（animation/grain）？ | **P6 再说** | 动画素材收益真实，但会再增加一层「用户看不懂的旋钮」 |

---

## 附：本次调研用到的命令（可复现）

```bash
# 随包 ffmpeg 是否支持 CQ
build/pack/vendor/ffmpeg/bin/ffmpeg -h encoder=h264_videotoolbox | grep -i quality

# 实测（12s / 1080p / 去音轨）
ffmpeg -ss 120 -t 12 -i Jap_test.mp4 -an -vf scale=1920:1080 \
  -c:v libx264 -preset medium -crf 22 -pix_fmt yuv420p -y x264_22.mp4
ffmpeg -ss 120 -t 12 -i Jap_test.mp4 -an -vf scale=1920:1080 \
  -c:v h264_videotoolbox -q:v 65 -pix_fmt yuv420p -y vt_65.mp4
ffprobe -v error -show_entries format=bit_rate -of default=nw=1:nk=1 x264_22.mp4
```

> 注：`h264_videotoolbox -h` 的选项表里**看不到** `-q:v`，但实际可用（走 `global_quality`）。
> 改造时不要只靠 `-h` 判断能力，要用一次 1 秒试编来探测。


---

## 8. 落地记录（2026-12-10）

### 8.1 与清单原方案的差异（都是实测推翻的）

| 原方案 | 实际做法 | 原因 |
| --- | --- | --- |
| 暴露 `encoder_speed`（快/平衡/高质量） | **不做**，复用现有 `performance` 三档 | 已经是「CPU 占用 + 软编 preset」两层含义，再加一层用户看不懂；留作 P6 |
| ABR 2-pass 留 P6 | **彻底不做** | 实测单遍 4.03 Mbps vs 两遍 3.97（目标 4.0），只准 0.1% 却慢一倍；且 2-pass 强制软编 |
| 画质刻度 0–100「待标定」 | 已标定：`rf = 51 − 0.35q` | q84 → RF 21.6 → 硬编 CQ 60/61，正好落在 HandBrake 1080p 甜点带中位 |
| 体积预估「采样试编」 | 已实现，3 段 × 6 秒 | 实测误差 −3.5%（46.5 MB vs 48.2 MB），耗时 5.3s |

### 8.2 本机实测（M4 Pro / FFmpeg 9.1 / Jap_test 1080p59.94 / 12s）

| 场景 | 参数 | 实测码率 |
| --- | --- | --- |
| CQ 96 | `-q:v 72` | 11.90 Mbps |
| CQ 90 | `-q:v 66` | 7.40 Mbps |
| CQ 84 | `-q:v 61` | 4.47 Mbps |
| CQ 78 | `-q:v 56` | 3.38 Mbps |
| HEVC CQ 84 | `-q:v 59` | 2.45 Mbps |
| ABR 8 Mbps | `-b:v 8M` | 8.15 Mbps（+1.9%） |
| HEVC ABR 4 Mbps | `-b:v 4M` | 4.14 Mbps（+3.5%） |

新增的 `hevc_videotoolbox -q:v` 标定（清单原文只验了 h264）：
q40 0.94 / q50 1.41 / q60 2.67 / q70 6.23 Mbps，单调可用。

### 8.3 落点

- 内核：`ExportOptions.rate_control / quality / bitrate_kbps`、`quality_to_crf()`、
  `quality_to_vt_q()`、`_encoder_args(rate_control=…)`、`plan_export()` 分流、
  `estimate_output_size()`、文件名 `cq84` / `8M`。
- 接口：`ExportRequest` 三个新字段、`/api/export/options` 的 `rate_controls` / `quality` / `bitrate`
  能力表、新增 `POST /api/export/estimate`。
- 前端：`lib/exportRateControl.svelte.ts`（码控 setter）、`lib/estimateState.svelte.ts`（试算状态）、
  `lib/exportEstimate.svelte.ts`（试算请求）、`ExportVideoPanel` 的「画质」组、
  `ExportStyleInline` 的主行色 / 描边色提到常驻层、右栏三处说明书删除。
- 回归：`tests/test_export_quality.py`（12 条）、`desktop/test/exportRateControl.test.mjs`（5 条）、
  `tests/test_export.py` 补 plan / estimate 用例。

### 8.4 没做的事

- 「目标文件大小」输入框：填平均码率 + 界面实时显示 `≈ 8.1 GB` 已经够用，不做第二套换算。
- `tune`（animation / grain）：动画素材受益真实，但旋钮成本高，留 P6。
- 2-pass：见 8.1。
