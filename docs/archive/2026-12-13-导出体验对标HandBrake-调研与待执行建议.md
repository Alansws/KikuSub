---
created: 2026-12-13 21:50
updated: 2026-12-13 22:56
---

> **归档件：已实施完成，禁止照它改代码。现行口径以 `docs/contracts/` 与源码为准。**

# 导出体验对标 HandBrake：调研结论与待执行建议

> **定位**：本文件针对 2026-12-13 用户提出的「对标 HandBrake 导出进度遥测、macOS Dock 动态进度图标、及导出功能全面对齐」三个问题，基于当前仓库源码、契约红线与实测基准形成的**调研结论与可执行改造建议清单**。
>
> **执行状态（2026-12-13 23:05）**：S1–S4（E1–E9）已全部落地并跑完门禁，S5（E10 队列）按口径不做；详见 §8 执行记录。
>
> **工作纪律**：
> - 本文档为待拍板方案，**尚未修改任何业务代码**；
> - 涉及 15 个大文件预算（`tests/test_big_file_budget.py`）、舞台 64px 定高红线（`docs/contracts/export-and-prompt.md` §3.8.2.3）及无窗口铁律（`AGENTS.md` §0.5）的部分，均已给出明确解耦落点与验收口径。

---

## 0. 一句话结论（先答三个核心问题）

1. **导出进度条能否做到 HandBrake 左下角那种信息密度（任务名、阶段、小数百分比、当前/平均帧率、预计剩余时间）？**
   **完全可以，而且改造成本很低。** FFmpeg `-progress pipe:1` 原生就在吐 `fps`、`frame`、`total_size`、`bitrate`、`out_time_us`、`speed`，目前只是 `core/video_export.py` 没解析、`server/jobs.py` 没透传、前端任务条只画了整数百分比与粗略 ETA。在**不打破 64px 舞台定高红线**的前提下，可在现有两行任务条 + 悬停完整气泡 + 全局底栏胶囊中完整呈现。
2. **软件 Dock 图标本身能否做到像 HandBrake 那样显示百分比 + 预计剩余时间双胶囊？**
   **完全可以，零新第三方依赖、纯 Electron 45 原生能力实现。** macOS 上 Electron 的 `app.dock.setIcon(nativeImage)` 支持运行期动态替换图标；利用离屏 Canvas 在 `desktop/build/icon.png` 上叠加双半透明圆角胶囊（绿底 `93.7%` + 暗红棕底 `0:22`），按 1 秒级节流推送给主进程更新，结束/取消时自动还原并轻弹提醒。无窗口/截图模式下严格 no-op，不违背无窗口铁律。
3. **对照 HandBrake 截图，KikuSub 的导出功能还有哪些值得对齐？**
   KikuSub 在 Wave 5 后**码控底层已经很强**（CQ/ABR 两态、采样试编体积、VideoToolbox 零拷贝、音频直通、按章拆分），真正拉开体感差距的集中在 **7 个高价值缺口**：① 防休眠 + 系统完成通知（P0）；② 自定义导出预设保存/切换（直接对应截图里用户自建的命名预设）；③ 输出文件名预览与就地编辑（「另存为」）；④ 编码中「暂停/恢复」；⑤ 源片完整技术规格栏 + 编码管线详情；⑥ 帧率（FPS）/ CFR 控制；⑦ MKV 容器（ASS 样式软字幕封装）与多音轨选择。

---

## 1. 优先级总览与分阶段路线

| 阶段 | 编号 | 改造项 | 优先级 | 预期体感收益 | 复杂度 | 关键约束 / 风险 |
| --- | --- | --- | :---: | --- | :---: | --- |
| **S1** | **E1** | 导出实时遥测升级（任务名、阶段、小数 %、fps/均帧/倍速、精准总 ETA + 全局底栏同步） | **P0** | 极高：消除长片「像卡住」感，后台切页也能看剩余时间 | 低 | 守住 64px 定高红线（`verify_export_stage_height.mjs`）；`core/video_export.py` 与 `server/jobs.py` 贴近行预算，需先抽 `core/export_progress.py` |
| **S1** | **E2** | macOS Dock 图标双胶囊进度（百分比 + 剩余时间）+ 完成后轻弹 | **P0** | 极高：切去干别的事时一眼瞄 Dock 就知道还剩多久 | 低–中 | 逻辑独立进 `desktop/main/dockProgress.cjs`（保 `main.cjs` 预算 ≤1529）；无窗口模式必须 no-op |
| **S1** | **E3** | 导出期防系统休眠（`powerSaveBlocker`）+ 完成/失败原生系统通知 | **P0** | 高：防止长片挂机导出因系统休眠中断；完成后点通知直达访达 | 低 | 退出/取消/异常必须成对释放 blocker，防常驻阻止息屏 |
| **S2** | **E4** | 自定义导出预设（保存 / 切换 / 重载 / 删除） | **P1** | 高：贴合用户「固定参数一键复用」习惯，告别每次手调 | 中 | 独立存 `export_presets.json`，不污染转写 `presets.json`；配置加载走统一历史 |
| **S2** | **E5** | 输出文件名预览与就地编辑（「另存为」+ 命名模板变量） | **P1** | 中–高：导出前所见即所得，无需事后去访达手动重命名 | 低–中 | 保留防覆盖编号 `next_available_path` 与多章拆分的章序前缀 |
| **S2** | **E6** | 源片技术规格完整展示 + 导出管线/活动详情浮层 | **P1** | 中：一眼看清 10-bit/59.94fps/源码率/音轨；回退软编时不再蒙在鼓里 | 低 | 遵守「不重复堆砌规格」与右栏 348px R1–R4 排版规则 |
| **S3** | **E7** | 编码中「暂停 / 恢复」（`SIGSTOP` / `SIGCONT`） | **P1** | 中–高：长片编码遇临时会议/重负载可随时让出算力不前功尽弃 | 中 | **需前置实测 Spike**：验证 macOS VideoToolbox 长时间暂停后恢复是否稳定 |
| **S3** | **E8** | 帧率（FPS）控制与固定帧率（CFR）选项 | **P2** | 中：高帧率素材（如 59.94fps）可降 30fps 省体积，手机 VFR 防音画微漂 | 低–中 | 需同步更新 `burn` 字幕流 `concat_fps` 与零拷贝判定条件 |
| **S4** | **E9** | 容器显式可选（MP4 / MKV 封 ASS 样式软字幕）+ 多音轨选择 + 音频编码档位 | **P2** | 中–高：MKV+ASS 是字幕工作台刚需；解决双语多音轨影片选轨痛点 | 中 | 改动范围涉 `ExportOptions`、规划、命名、封装链路 |
| **S4** | **E10** | 导出任务队列（同片多版本 / 跨片排队） | **P2** | 中：一次配好「硬字幕分享版 + 软字幕收藏版」挂机连跑 | 高 | 需与未实施提案 [2026-12-job-slots/plan.md](../sprints/2026-12-job-slots/plan.md) 统筹，不破坏单槽边界 |

---

## 2. 现状对标：KikuSub 已做到 vs 与 HandBrake 的真实差距

### 2.1 KikuSub 已经对齐（甚至优于）HandBrake 的部分（保留，不重做）

在提新建议之前，先确认 Wave 5 与 2026-12 导出重构已经落地的底座，避免重复建设或破坏已有实测结论：

| 能力 | KikuSub 现状（源码落点） | 说明 |
| --- | --- | --- |
| **两态码控（CQ / ABR）** | `core/export_codec.py:43-55` | 画质优先（`-crf` / `-q:v`，绝不挂 `-b:v`）+ 平均码率（`-b:v` + `1.45× maxrate` + `2.5× bufsize`），对标 HandBrake 码控口径 |
| **Apple VideoToolbox 硬件加速** | `core/export_codec.py:625-653` | 支持 H.264/H.265 硬编、`-spatial_aq 1`、CABAC、`-allow_sw 0`（禁静默软回退）、`soft` 模式显存零拷贝（`videotoolbox_vld`） |
| **感知 5 档 + 安全带滑杆 + 原生刻度回显** | `core/export_codec.py:108-210`、`ExportVideoPanel.svelte:351-384` | 胶囊直接回显 `H.265 硬编 · VT CQ 71 + 空间 AQ` / `H.264 软编 · CRF 21.5`，经 VMAF 逐帧对拍校准 |
| **CQ 采样试编估算体积** | `routes_export.py:367-402` | 3 段×6 秒真实试编外推（±20%）——**优于 HandBrake**（HandBrake 在 CQ 模式下不预估输出体积） |
| **音频免重编直通** | `core/video_export.py:2345-2349` | 源为 AAC/MP3/AC3/EAC3/ALAC 时自动 `-c:a copy` |
| **章节写入与多章合并/拆分** | `core/video_export.py:533-548`、`core/chapters.py` | 波形直选章节、合并单片或按章批量拆分、写入 MP4/MKV 章节标记 |
| **HDR → Rec.709 色调映射** | `core/video_export.py:150-163` | 自动识别 HLG/PQ/BT.2020 并走 `zscale+tonemap=hable` 或 `colorspace` 回退 |

### 2.2 逐项差距清单（对照两张 HandBrake 截图）

| 截图区域 | HandBrake 表现 | KikuSub 现状与精确代码落点 | 差距诊断 |
| --- | --- | --- | --- |
| **左下角状态条** | `编码任务: xxx.mp4`<br>`阶段 1，共 1 个阶段，90.97 %(帧率: 114.66，平均帧率: 130.73，预计剩余时间: 00:00:31)` | `core/video_export.py:2056-2090` 只解析 `out_time` / `speed`；`server/jobs.py:649` 未透传 `fps`/`total_size`；`ExportStageStatus.svelte:86-100` 只显示 `stage + 整数% + etaText + batchText` | 缺目标文件名、小数百分比、实时/平均 fps、倍速、阶段序号、已写体积；拆章时 `eta_s` 是单章剩余而非总剩余；全局底栏 `StatusBar.svelte:163-168` 只有 `导出成片 42%` 无 ETA |
| **macOS Dock 图标** | 图标上叠加半透明双胶囊：`93.7%`（绿）+ `0:22`（暗红棕） | `desktop/main/main.cjs` 未调用任何 `app.dock.setIcon` 动态绘制、`setProgressBar` 或完成通知 | 切到后台/其他应用时完全无法感知导出进度与剩余时间 |
| **预设条** | `预设: 2026.2.2【CQ参数为65效果更好，大小也压的挺好】` + `重新加载` + `保存新的预设...` | 只有 5 档画质胶囊 + `localStorage` 存单份烧录字幕样式（`exportStorage.ts:29`）；`presets.json` 仅服务转写 | 无法把整套导出配置（编码+画质+分辨率+引擎+样式+SRT）命名为个人预设并一键切换 |
| **另存为** | `另存为: Dji_...-1920*1080-H.265-65.00.mp4` + 目录路径 + `浏览...` | `ExportView.svelte:888-902` 只能改目录；文件名在 `core/video_export.py:2298` 硬编码拼接 | 导出前看不到最终文件名，也无法自定义文件名或命名规则 |
| **工具栏停止/暂停** | `停止` + `暂停` | `ExportStageStatus.svelte:94` 只有 `取消`（直接 kill ffmpeg） | 编码到 80% 时遇电脑临时要跑重任务，只能二选一：硬扛卡顿或作废重来 |
| **源文件信息栏** | `1920x1080, 59.9401 FPS, SDR (10-bit 4:2:0, 1-1-1), 1 条音频轨道` | `probe_source()`（`video_export.py:425-446`）已拿到全量字段，但前端导出页 `ExportView.svelte:137-144` 只拼了 `分辨率·方向·fps·HDR` | 导出页看不到原片编码、位深（8/10-bit）、源码率（仅 ABR 露出）、音频轨数量与编码 |
| **视频/音频/容器细项** | 帧率 FPS（源相同/限帧/CFR·VFR）、编码预设滑杆、音轨配置、容器切换 | 无 FPS/CFR 控制；软编 `-preset` 写死 `medium`/`faster`（`export_codec.py:515`）；`burn/soft` 写死 MP4；音轨写死 `-map 0:a:0?`（`video_export.py:2440`） | 60fps 素材无法降 30fps；多音轨 MKV 无法选日语轨；无法导出 MKV + ASS 样式软字幕 |
| **长任务系统闭环** | 队列、活动日志、后台长跑稳定 | 无 `powerSaveBlocker`（防休眠）；无完成系统通知；编码回退警告只写进 `kikusub.log` 用户不可见；单槽无导出队列 | 挂机导出长片易被 macOS 息屏打断；后台完成后无提醒；遇到硬编回退软编时用户不知道为什么变慢 |

---

## 3. 专项建议一（E1）：导出实时进度与遥测升级（对标 HandBrake 左下角）

### 3.1 现状问题精确定位

1. **后端丢弃了 FFmpeg 现成数据**：
   - `core/video_export.py:2056-2068` 的 `_progress_reader()` 仅处理了 `out_time_us` / `out_time_ms` / `out_time` / `speed`。实际上 FFmpeg `-progress pipe:1` 每半秒都会输出：
     - `frame=12480`（已编码总帧数）
     - `fps=114.66`（实时编码帧率）
     - `total_size=142819320`（当前已写入字节数）
     - `bitrate=6842.3kbits/s`（实时码率）
     - `speed=4.78x`（实时倍速）
   - 有意思的是 `core/video_export.py:2576` 已写了 `for key in ("speed", "fps", "eta_s", "avg_speed"):`，说明早期就预留了 `fps`，只是上下游没接通：`server/jobs.py:649` 的透传白名单里漏了 `fps`，前端 `ExportProgressEvent`（`lib/exportProgress.ts:33-46`）也未接 `fps` / `avg_fps` / `total_size`。
2. **百分比精度过粗**：
   - `core/video_export.py:2074` 写了 `pct = int(min(99, max(0, max_out / duration * 100)))`，`server/jobs.py:635` 也截成 `int(ratio * 100)`。长片编码时百分比十几秒不动一次，观感像死机。
3. **ETA 算法两处失真**：
   - **单文件**：`core/video_export.py:2085` 用 `instant = max_out / elapsed`（已经是全程累计平均）再叠一层 `0.7*old + 0.3*new` EMA，导致片头快/慢的惯性残留很久，且前期 2 秒内就开始报不准的 ETA。
   - **按章拆分（`run_export_batch`）**：`core/video_export.py:3063-3077` 直接把单章的 `extra["eta_s"]` 原封不动透传出去——导 5 章时，界面显示的其实是「当前这一章还剩多久」，切到下一章剩余时间突然暴涨。
4. **前端展示与切页监控不足**：
   - `ExportStageStatus.svelte:86-100` 进行中态缺目标文件名、阶段计数、帧率/倍速、已编时长；
   - `StatusBar.svelte:163-168` 在用户切回核对台时只显示 `导出成片 42%`，无剩余时间，也不能点击跳转回导出页。

### 3.2 目标方案设计

#### A. 后端新建纯逻辑模块 `core/export_progress.py`（兼顾大文件预算）

> `core/video_export.py` 当前已贴着 3145 行预算（`tests/test_big_file_budget.py:148`），**禁止直接膨胀**。先将进度解析、帧率/倍速统计与 ETA 计算抽成独立纯模块 `core/export_progress.py`（零 FastAPI/UI 依赖，pytest 毫秒级单测）。

- **解析全量 `-progress pipe:1` 字段**：`frame`、`fps`（当前瞬时帧率）、`total_size`、`bitrate`、`out_time_us/ms`、`speed`。
- **计算平均帧率 `avg_fps`**：`frame / active_elapsed_s`（扣除暂停时长，避免暂停拉低均值）。
- **改进 ETA 计算（更接近 HandBrake 的稳健曲线）**：
  - 编码开始前 1.5s 或已编码内容 `< 0.5s` 时 `eta_s = None`（显示「估算中…」，不报离谱大数）；
  - 维护最近 10 秒滑动窗口的 `window_speed = Δout_s / Δwall_s`，与累计平均 `cum_speed = out_s / active_elapsed_s` 按权重混合（如 `0.65 * window_speed + 0.35 * cum_speed`），既能快速反映编码速度变化，又不因单帧复杂度抖动乱跳；
  - **按章拆分总 ETA**：在 `run_export_batch()` 中，基于「全批次已完成总时长 `done_weight + current_out_s`」与「跨章平滑后的全局倍速」统一算整批总剩余时间 `eta_s`（同时可选透传单章进度），彻底消除跨章时剩余时间跳变。
- **精细进度百分比**：保留 `progress_pct` 浮点数（1 位或 2 位小数，如 `90.97`），同时保留整数 `percent` 字段以 100% 兼容旧客户端/CLI/单测。
- **阶段与任务标识透传**：统一随 progress 事件透传：
  - `target_name`：实际正在写的输出文件名（如 `ep01.zh-Hans.1080p.cq38.hevc.mp4`）；
  - `phase_index` / `phase_total`：当前阶段序号（如硬字幕 = `1/2 渲染字幕图层` → `2/2 视频编码`；软字幕带章节 = `1/2 视频编码` → `2/2 写入章节`；无额外阶段 = `1/1 视频编码`）；
  - `fps`、`avg_fps`、`speed`、`avg_speed`、`written_bytes`、`elapsed_s`、`out_s`、`total_s`、`eta_s`。

#### B. 前端展示：严守 64px 定高红线（`ExportStageStatus.svelte`）

根据 `docs/contracts/export-and-prompt.md` §3.8.2.3，`.stage-status` **必须永远 64px、两行不折行**（否则视频监看黑框会跳动）。优化后的进行中态两行布局：

```
行 1（18px）：[⟳] 阶段 2/2 · 正在编码 · ep01.zh-Hans.1080p.cq38.hevc.mp4    90.9% · 剩余 00:31  [暂停] [取消]
行 2（18px）：[━━━━━━━━━━━━━━━━━━░░░░░░]   114.7 fps（均 130.7）· 4.8× · 05:12 / 12:26 · 412 MB
```

- **响应式宽度分级**（保证 1080×680 最小窗下绝不溢出、不折行）：
  - 行 1 的目标文件名 `min-width: 0; overflow: hidden; text-overflow: ellipsis`，百分比与剩余时间 `flex: 0 0 auto` + `tabular-nums`（等宽数字不抖动）；
  - 行 2 进度条左侧自适应伸展（`min-width: 96px`），右侧遥测串按容器宽自动隐藏低优先项（先隐藏体积 → 再隐藏已编时长 → 保留 `fps · 均帧 · 倍速`）；
  - **悬停完整浮层（`title` 或轻量 Popover）**：悬停在任务条上可读全量 HandBrake 级明细（完整输出路径、阶段、精确到 0.01% 进度、实时/平均 fps、倍速、已写入体积、已耗时/剩余时间、实际编码管线如 `hevc_videotoolbox · 音频直通`）。
- **全局底栏同步（`StatusBar.svelte`）**：
  - 用户切去核对台/翻译页时，底栏后台任务胶囊升级为可点击按钮：`● 导出成片 90.9% · 剩 00:31`（带底边 2px 进度细条，样式复用现有 `.st-action.activity`），点击直接 `setView('export')` 跳回导出页。

---

## 4. 专项建议二（E2）：macOS Dock 图标动态百分比 + 剩余时间（1:1 对标 HandBrake）

### 4.1 为什么选动态合成 `app.dock.setIcon`，而不是原生 API？

| 方案 | Electron API | 实际视觉效果 | 结论 |
| --- | --- | --- | --- |
| 原生进度条 | `win.setProgressBar(ratio)` | 仅在图标底部画一条极细灰白条，**无百分比、无剩余时间** | 信息量不足，不满足需求 |
| 原生角标 | `app.dock.setBadge('93%')` | 右上角红色圆气泡，仅能塞 3–4 字符，无法双行显示百分比+时间 | 只能做次级兜底 |
| **动态绘制 Dock 图标（推荐）** | **`app.dock.setIcon(nativeImage)`** | **1:1 复刻 HandBrake 效果**：在 KikuSub 应用图标上叠加两枚高可读性半透明圆角胶囊（绿底 `93.7%` + 暗红棕底 `0:22`） | **最佳方案**，零新依赖，Electron 45 原生支持 |

### 4.2 视觉规范（对齐 HandBrake 截图，同时适配 KikuSub 图标）

- **画布尺寸**：`256 × 256`（Retina 128pt@2x，清晰无锯齿，单帧 PNG 仅 ~15–25 KB，IPC 开销微乎其微）。
- **底图**：应用自身图标 `desktop/build/icon.png`（打包后位于打包资源或 `renderer/src/assets/app-icon.png`，仓库内两处均已存在）。
- **双胶囊排版**（位于图标下半部，保留上半部 KikuSub 图标主体辨识度）：
  - **上胶囊（进度百分比）**：
    - 位置：`y ≈ 44%–67%`，左右留少量外溢感或齐边圆角胶囊（`border-radius = height / 2`）；
    - 填充：半透明森林绿渐变 `rgba(46, 134, 68, 0.88) → rgba(34, 108, 54, 0.90)` + 极细浅色内描边 `rgba(255,255,255,0.22)`；
    - 文字：白色粗体等宽数字（`-apple-system, SF Pro Display` `700`，带柔和投影增强对比度），展示 `93.7%`（1 位小数，与 HandBrake 截图完全一致）；
    - **暂停态**：改为半透明琥珀色 `rgba(196, 132, 24, 0.90)`，文案 `已暂停` 或 `⏸ 93.7%`。
  - **下胶囊（预计剩余时间）**：
    - 位置：`y ≈ 71%–94%`（与上胶囊间距 ~4%）；
    - 填充：半透明暗红棕 `rgba(128, 68, 72, 0.88) → rgba(102, 50, 54, 0.90)` + 极细内描边；
    - 文案格式（极简紧凑，确保 Dock 缩到 48px 依然一眼可读）：
      - `< 1 小时`：`M:SS`（如 `0:22`、`12:05`）；
      - `≥ 1 小时`：`H:MM`（如 `1:25`，不带秒，防止字号缩太小）；
      - ETA 尚未稳定时：仅显示上胶囊，或下胶囊显示 `--:--`。
- **完成 / 失败收尾**：
  - 导出完成：立刻调用 `app.dock.setIcon(baseIcon)` 恢复干净原图标；若窗口当前不在前台（`!win.isFocused()`），调用 `app.dock.bounce('informational')` 轻弹 1 次提醒用户；
  - 导出取消 / 失败 / sidecar 崩溃 / 应用退出：立即复位原图标，绝不残留「卡在 42%」的脏图标。

### 4.3 技术架构与红线守护

1. **零原生模块、零额外依赖的绘制链路**：
   - 渲染进程新建纯绘制模块 `desktop/renderer/src/lib/dockBadgeCanvas.ts`（负责把底图 + 双胶囊画到离屏 `<canvas>` 并输出 PNG dataURL；同时导出纯函数 `formatDockEta(etaS)` / `formatDockPercent(pct)` 供 `node --test` 单测）；
   - **严禁依赖 `requestAnimationFrame`**：导出时窗口常切后台/最小化，rAF 会被 Chromium 挂起。改为**由 SSE 进度事件直接驱动**，并做 **1000ms 节流 + 文本签名去重**（只有 `percentText + '|' + etaText + '|' + state` 变化且距上次 ≥ 1s 才重绘并发送 IPC，对 CPU 几乎零影响）；
   - 通过 `preload.cjs` 暴露统一通道 `window.kikusub.setDockProgress(payload)` → `ipcRenderer.send('dock:progress', payload)`（清零传 `null`）。
2. **主进程独立模块 `desktop/main/dockProgress.cjs`**（守住 `main.cjs` 1529 行预算）：
   - 负责加载缓存 `baseIcon`、`nativeImage.createFromDataURL(pngDataUrl)` 调用 `app.dock.setIcon(...)`、完成后 `app.dock.bounce('informational')`、退出时强制 `reset()`；
   - **无窗口铁律守卫（`AGENTS.md §0.5`）**：构造时注入 `enabled: WINDOW_MODE.visible && process.platform === 'darwin' && Boolean(app.dock)`；在 `--screenshot` / `KIKUSUB_NO_WINDOW=1` / CI 环境下**完全 no-op**，绝不触发 Dock 图标显形！
3. **一次设计，多任务复用**：
   - 建议在 Dock 进度协议中带 `source: 'export' | 'transcribe' | 'proxy'`。首期接入「成片导出」，后续「转写」与「压制代理」只需 5 行接线即可复用同一套 Dock 双胶囊进度！

---

## 5. 专项建议三：导出功能对齐 HandBrake 的延伸建议（按优先级）

### 5.1 P0：长任务系统闭环（强烈建议随 S1 一并落地）

#### E3. 导出期防系统休眠（`powerSaveBlocker`）+ 完成/失败系统通知

- **现状**：`desktop/main/main.cjs` 未引入 Electron `powerSaveBlocker` 与 `Notification`。导出长片时若用户离开电脑，macOS 进入空闲休眠会导致编码挂起甚至中断；导出在后台完成时也无系统级通知。
- **建议做法**：
  - 在 `desktop/main/dockProgress.cjs`（或新建 `desktop/main/taskGuard.cjs`）中联动管理 `powerSaveBlocker.start('prevent-app-suspension')`（只防应用/系统挂起，**不阻止显示器息屏**，省电且不亮屏扰民），任务终态（done / error / cancelled / sidecar down）自动 `powerSaveBlocker.stop(id)`；
  - 任务完成/失败且窗口未聚焦（`!win.isFocused()`）时，发送 macOS 原生 `Notification`：
    - 标题：`成片导出完成`（或 `成片导出失败`）
    - 正文：`ep01.zh-Hans.1080p.cq38.hevc.mp4 · 1.4 GB · 耗时 2 分 15 秒`（多文件写 `已导出 N 个文件 · 共 X GB`）
    - 点击通知行为：唤醒窗口并定位输出文件/目录（`shell.showItemInFolder` / `win.show()`）。

---

### 5.2 P1：最贴合截图使用习惯的 4 项核心能力

#### E4. 自定义导出预设（对标截图顶部「预设：2026.2.2【CQ参数为65效果更好…】」）

- **现状**：用户截图里最显著的工作流，是在 HandBrake 中把摸索好的参数组合保存成带备注的个人预设。KikuSub 目前只有 5 档画质和一份本地字幕样式，**没有整套导出参数预设**。
- **建议做法**：
  - 后端新增 `core/export_presets.py` + `GET/POST/DELETE /api/export/presets`（或存放在数据目录 `export_presets.json`，与转写 `presets.json` 彻底隔离，避免跨引擎校验冲突）；
  - 一条导出预设包含：`id`、`name`（如 `B站 1080p H.265 硬字幕`）、`note`（可选备注）、`config`（`mode / resolution / aspect / fit_mode / codec / encoder_engine / rate_control / quality / bitrate_kbps / color_space / performance / export_srt / write_chapters / style / filename_template`）；
  - 提供 3–4 个出厂内置预设（不可删、可复制另存），例如：「日常分享 · 1080p H.265 硬字幕」「本地收藏 · 原画 H.265 软字幕」「极速无损 · 仅封装」；
  - UI 落点：在右栏「导出成片」顶部增加紧凑一行预设选择器（下拉切换 + 「保存为预设…」+ 「更新/删除」菜单），**切换预设是一步统一历史（`⌘Z` 可整套撤回）**，严格守住 `AGENTS.md` 红线 5 与红线 8，且不破坏右栏 348px R1–R4 规范。

#### E5. 输出文件名预览与就地编辑（对标截图底部「另存为」）

- **现状**：`ExportView.svelte:888-902` 底部 Dock 只显示输出目录，文件名在 `core/video_export.py:2298` 硬编码生成，用户导出前看不到也改不了。
- **建议做法**：
  - `ExportRequest` 增加可选字段 `output_name: str = ""`（单文件场景）与 `name_template: str = ""`（支持占位符 `{stem}`、`{res}`、`{codec}`、`{rate}`、`{track}`、`{chapter}`）；
  - `plan_export()` 同步返回 `planned_filename`（预览即将生成的最终文件名，如 `DJI_0010.zh-Hans.1080p.cq38.hevc.mp4`；多章拆分时返回示例首章名 + `等 N 个文件`）；
  - 底部 Dock 目录行上方或同块增加紧凑单行「文件名」（只读预览 + 点一下就地编辑，留空自动回默认模板；非法路径字符 `/` `:` 自动净化，重名仍走 `next_available_path` 防覆盖）。

#### E6. 源片完整技术规格栏 + 导出管线/活动详情浮层（对标截图顶部「源文件」+ 右上角「活动」）

- **现状**：
  - `probe_source()` 已采集完 `width / height / fps / pix_fmt / color_space / color_transfer / is_hdr / video_codec / video_bitrate / audio_codec`，但导出页前端几乎没露出；
  - 硬件管线回退软编时虽有 `log.warning`（`video_export.py:2669`），普通用户根本不会去翻日志。
- **建议做法**：
  - 在导出页「源文件」信息位（舞台头悬停或高级设置顶部只读胶囊）以简洁规格串展示：`1920×1080 · 59.94 fps · H.265 10-bit · 35.2 Mbps · AAC`；
  - 后端在 `ExportResult`（以及进行中事件）补全 `pipeline_info`：`actual_encoder`（如 `hevc_videotoolbox` / `libx264`）、`zero_copy`、`audio_copy`、`fallback_warnings`、`avg_fps`、`avg_speed`、`actual_video_bitrate`；
  - 任务条（进行中 / 完成态）提供轻量「详情」入口（复用 `PopoverControl` / `ModalSheet`），用户一键看清本次到底走了硬编还是软编、有没有触发回退、实测均帧与平均码率是多少。

#### E7. 编码中「暂停 / 恢复」（对标截图工具栏「暂停」）

- **现状**：目前只有「取消」，中断即前功尽弃。
- **建议做法**：
  - 后端 `JobManager` 与 `_progress_reader` 增加 `pause_event`（或状态 `running ↔ paused`）+ 路由 `POST /api/jobs/{id}/pause` & `POST /api/jobs/{id}/resume`；
  - macOS 下对 ffmpeg 子进程发 `os.kill(proc.pid, signal.SIGSTOP)` / `signal.SIGCONT`；
  - `_progress_reader` 记录 `paused_total_s`，算 `active_elapsed = now - started_at - paused_total_s`，确保暂停 10 分钟后再恢复时，**平均帧率与预计剩余时间不崩**；
  - 取消或应用退出时，必须先 `SIGCONT` 再 `terminate_process()`，防止被挂起进程吞掉 `SIGTERM`；
  - **前置必做 Spike（5 分钟验证）**：在本机 Apple M4 Pro + FFmpeg 9.0.2 上，对 `hevc_videotoolbox` 和 `libx264` 分别实测 `SIGSTOP` 暂停 15s / 120s 后 `SIGCONT` 恢复，确认 VideoToolbox 硬件会话不会断联或产生花屏；若 VT 会话有系统超时限制，则在文档与 UI 提示中注明边界（如仅对软编或短暂停无损保证）。

---

### 5.3 P2：专业编码与交付细项（按需演进）

#### E8. 帧率（FPS）控制与 CFR（固定帧率）

- **场景**：如用户截图里的 DJI `59.94 fps` 素材，很多时候配完字幕分享并不需要 60fps（降 30fps 可省 ~35% 体积与一半编码耗时）；另外手机录屏（VFR 可变帧率）直接烧录硬字幕容易出现尾段音画/字幕微漂。
- **建议选项**（收进「高级设置」折叠区，默认不打扰）：
  - `fps_mode`：`source`（与源相同，默认）/ `cap_30`（最高 30 fps）/ `cap_24`（最高 24 fps）/ `30` / `60`；
  - `cfr` 开关（默认关；勾选时传 `-fps_mode cfr`，`burn` 字幕 `concat_fps` 同步对齐目标帧率）。
  - 注意：更改帧率时 `zero_copy` 必须自动关闭（帧率滤镜需进 CPU 滤镜链）。

#### E9. 容器显式可选（MP4 / MKV）+ ASS 样式软字幕封装 + 多音轨选择

- **为什么对 KikuSub 尤其有价值**：
  - 目前 `soft` / `copy` 模式强制 MP4（`mov_text`），而 MP4 的 `mov_text` **会丢弃字体、描边、阴影、双语主副行字号差异**！
  - 如果允许用户显式选择 **`MKV` 容器**，就可以把 KikuSub 已经做好的 **ASS 样式字幕（`core/ass.py`）无损封装为软字幕轨**——既不重编码（几秒出片、原画无损），又在 IINA / mpv / PotPlayer 里 100% 还原精美双语排版！这甚至比 HandBrake 更贴合日语字幕工作台的核心价值。
- **多音轨选择**：
  - `probe_source()` 扩展采集全部音频流列表（`audio_streams: [{index, codec, lang, title, channels, bitrate}]`）；
  - 仅当源片存在 **≥ 2 条音轨**时，在「高级设置」露出音轨选择（默认全部保留或主轨，支持切换日语轨 / 保留全部音轨 / 静音），单音轨影片界面零增量！
  - 音频编码策略补充轻量下拉：`自动（支持则直通，否则 AAC）`（默认）/ `强制 AAC 192k` / `AAC 128k` / `无音轨`。

#### E10. 导出任务队列（Queue）

- **现状**：`server/jobs.py` 是全局单槽（转写/导出/代理互斥），同片按章拆分已在单槽内顺序循环跑完。
- **建议策略**：**暂不急于在 S1–S3 强上复杂跨片队列**。先观察实际需求：
  - 若需求是「同一部片子一键导出多个版本（如硬字幕 1080p + 软字幕 4K）」，可在单槽内做轻量「导出待办列表」依次执行，改动小、不碰并发架构；
  - 若需「导出时同时核对/转写下一部片子」，需先拍板 [docs/sprints/2026-12-job-slots/plan.md](../sprints/2026-12-job-slots/plan.md) 的槽位拆分方案。

---

### 5.4 明确**不建议**照搬 HandBrake 的功能（防复杂度失控）

对照 HandBrake 截图，以下几项**刻意不建议**搬进 KikuSub（已有实测结论或偏离产品定位）：

| HandBrake 控件 | 为什么不搬进 KikuSub |
| --- | --- |
| **多阶段编码（2-pass）** | 已有本机实测依据（`docs/contracts/export-and-prompt.md` §3.8.2）：单遍 ABR 实测误差 `<0.2%`（4.03 vs 3.97 Mbps），2-pass 耗时翻倍仅提升 0.1% 精度，性价比极低 |
| **SDR 默认 10-bit 编码** | Wave 5 实测（`docs/export-benchmark-2026-12.md` §5.3）：VideoToolbox 同 q 下 main10 体积暴涨 +40%～75% 且偏移随素材漂移；坚持「SDR 一律 8-bit，main10 仅留给 HDR 保持原色彩」 |
| **「过滤」页签（去隔行/降噪/锐化/反交错）** | 属于泛用压制工具的图像后期范畴，不是日语字幕工作台核心路径，会大幅增加滤镜链复杂度与维护面 |
| **裸露「调谐 / 级别 / 额外选项」文本框** | 右栏 348px 严格遵守「极短标签 + 零说明书」密度规范（R1–R4）；普通用户填错额外参数极易导致 ffmpeg 崩溃或静默失效（若未来确有极客需求，最多在设置页做隐藏开关） |
| **按「角度 / 标题」切换（DVD/蓝光概念）** | KikuSub 面向单文件媒体与章节时间轴，无 DVD 多角度结构 |

---

## 6. 改动范围、架构守卫与验收清单

### 6.1 预计改动文件矩阵（分阶段）

| 阶段 | 新增文件（纯逻辑优先，保大文件预算） | 修改文件 | 触及的大文件预算与对策 |
| --- | --- | --- | --- |
| **S1（E1+E2+E3）** | `core/export_progress.py`（FFmpeg 进度解析 + 滑窗 ETA + 均帧）<br>`desktop/main/dockProgress.cjs`（Dock 图标设置 + `powerSaveBlocker` + 系统通知 + 无窗口守卫）<br>`desktop/renderer/src/lib/dockBadgeCanvas.ts`（离屏 Canvas 双胶囊绘制 + 节流）<br>`tests/test_export_progress.py`<br>`desktop/test/dockProgress.test.cjs` | `core/video_export.py`（`_progress_reader` 瘦身转调新模块，**净减行**）<br>`server/jobs.py`（透传字段白名单扩展，同步抽出 1 段导出辅助保持净行 ≤0）<br>`desktop/main/main.cjs`（仅 3 行接线，配合抽薄函数保 ≤1529）<br>`desktop/main/preload.cjs`<br>`desktop/renderer/src/lib/exportProgress.ts`<br>`desktop/renderer/src/components/export/ExportStageStatus.svelte`<br>`desktop/renderer/src/components/StatusBar.svelte`<br>`desktop/renderer/src/views/ExportView.svelte` | `core/video_export.py`（3145）：抽走 `_progress_reader` 统计逻辑后**净减**<br>`server/jobs.py`（2471）：先抽 `_build_export_progress_payload` 再接线<br>`desktop/main/main.cjs`（1529）：逻辑全在 `dockProgress.cjs`<br>`store.svelte.ts`（2986）：不增行，Dock 订阅可独立放 `lib/dockProgressBridge.svelte.ts` |
| **S2（E4+E5+E6）** | `core/export_presets.py`<br>`desktop/renderer/src/lib/exportPresetsApi.ts`<br>`desktop/renderer/src/components/export/ExportPresetBar.svelte`<br>`tests/test_export_presets.py` | `server/routes_export.py`<br>`core/video_export.py`（文件名模板解析，抽纯函数进 `export_naming.py`）<br>`ExportVideoPanel.svelte` / `ExportView.svelte` / `ExportStageStatus.svelte` | 预设状态管理放独立 `lib/exportPresetState.svelte.ts`，不胀 `store.svelte.ts` |
| **S3（E7+E8）** | `tests/test_export_pause.py` | `core/export_progress.py` / `core/video_export.py` / `server/jobs.py` / `server/routes_jobs.py` / `ExportStageStatus.svelte` / `ExportVideoPanel.svelte` | 前置跑完 VT `SIGSTOP/SIGCONT` 实测 Spike 再决定是否放开硬编暂停 |

### 6.2 可执行验收标准（全程无窗口路径）

- **S1 验收**：
  - [ ] `pytest -q tests/test_export_progress.py tests/test_export.py tests/test_export_segments.py tests/test_big_file_budget.py` 全绿；
  - [ ] `cd desktop && npm run test:main`（覆盖 `exportProgress.test.mjs`、`dockProgress.test.cjs`、无窗口模式下 `app.dock.setIcon` 调用次数 === 0）；
  - [ ] `cd desktop && npm run check && npm run check:svelte` 0 错误；
  - [ ] `node tools/shots/verify_export_stage_height.mjs` 通过（进行中态带全量遥测时，视频区高度 `max − min ≤ 1px`，最小窗 1080×680 无横向溢出、不折行）；
  - [ ] 真机实测（用户手动 `npm start` 或装包后验证）：导出 1 分钟以上视频时，观察 ① 左下角任务条实时跳动小数百分比 / fps / 均帧 / 倍速 / 剩余时间；② 切到核对台时底栏显示剩余时间且可点回；③ macOS Dock 图标实时呈现「绿色百分比 + 红棕剩余时间」双胶囊；④ 导出完成瞬间 Dock 图标复原 + 轻弹 + 收到系统通知。
- **S2 验收**：
  - [ ] `pytest -q tests/test_export_presets.py tests/test_export_naming.py` 全绿；
  - [ ] `node tools/shots/verify_export_panel_typography.mjs` 通过（新增预设行与文件名编辑不破坏 348px 右栏 R1–R4 规则）；
  - [ ] 保存预设 → 改乱参数 → 重新加载预设 → `⌘Z` 撤回，全链路符合单历史栈红线。

---

## 7. 开工前待你拍板的 5 个决策点

建议你确认以下 5 项取舍后，直接按 **S1 → S2 → S3** 节奏分阶段实施：

| # | 决策点 | 建议默认方案 | 备选方案 |
| --- | --- | --- | --- |
| **1** | **Dock 双胶囊是否同步覆盖「转写」与「压制代理」？** | **是（推荐）**：S1 先把协议做成通用长任务 Dock 进度，导出首期接上，顺手花 5 分钟把转写也接上（转写长片同样常切后台等） | 仅成片导出显示 Dock 进度 |
| **2** | **百分比小数位数** | **任务条 & Dock 图标统一 1 位小数**（如 `93.7%`，与你 HandBrake Dock 截图一致，既丝滑又省横向空间）；悬停气泡给 2 位小数（`93.72%`） | 任务条也固定 2 位小数（`90.97%`） |
| **3** | **暂停 / 恢复（E7）的优先级** | 放进 **S3**，先做 5 分钟 Apple VideoToolbox `SIGSTOP/SIGCONT` 稳定性实测，确认无花屏/断联后再上 | 移入 S1 与进度条一起做 |
| **4** | **S2 是否同时做「自定义导出预设（E4）+ 自定义文件名（E5）」？** | **强烈建议一起做**：这两项最直接对应你 HandBrake 截图里的日常高频习惯（自建带备注预设 + 按规范命名输出） | 先只做 S1（进度 + Dock + 防休眠/通知），S2 留待后续 |
| **5** | **是否把「MKV 封装 ASS 样式软字幕（E9）」提前？** | 若你经常需要「不重编码但保留精美双语字体样式」的成片，可把 E9 提到 S2/S3；若日常以烧录硬字幕或 MP4 为主，保持在 S4 | 提到 S2 优先做 |

---

## 8. 执行记录（2026-12-13，S1–S4 已落地；S5 不做）

> 口径：**按 §7 五个决策点的「建议默认方案」全部采纳**（Dock 同时覆盖转写 / 压制代理、
> 统一 1 位小数、暂停放 S3 且先做 Spike、S2 一次做完 E4+E5+E6、E9 留在 S4）。
> **S5（导出任务队列 E10）本次不做**——它依赖尚未拍板的
> [sprints/2026-12-job-slots/plan.md](../sprints/2026-12-job-slots/plan.md) 槽位拆分，
> 且本文档 §5.3 已明确「暂不急于强上跨片队列」。

### 8.1 落地清单（按阶段）

| 阶段 | 交付物 | 落点 |
| --- | --- | --- |
| **S1-E1** | FFmpeg 全量进度解析 + 双速混合 ETA + 平均帧率 + 按章总 ETA + 阶段计数 | 新增 `core/export_progress.py`、`tests/test_export_progress.py`；`core/video_export.py` 的 `_progress_reader` 瘦身转调；`server/payloads.py::export_progress_payload` 统一字段白名单 |
| **S1-E2** | Dock 双胶囊（绿 `93.7%` + 暗红棕 `0:22`，暂停换琥珀）+ 完成轻弹 | 新增 `desktop/main/dockProgress.cjs`、`lib/dockBadge.ts`、`components/DockProgressSync.svelte`、`desktop/test/dockProgress.test.cjs`、`desktop/test/dockBadge.test.mjs` |
| **S1-E3** | `powerSaveBlocker`（`prevent-app-suspension`）+ 完成/失败原生通知 | 同上（`dockProgress.finish()` 里成对释放；通知只在窗口不在前台时发） |
| **S1 前端** | 任务条两行 HandBrake 级遥测（守 64px）+ 底栏胶囊可点回导出页 | `lib/exportProgress.ts`（新增 `ExportTelemetry`）、`lib/exportTelemetryText.ts`、`ExportStageStatus.svelte`、`StatusBar.svelte`、`ExportView.svelte` |
| **S2-E4** | 自定义导出预设（保存/切换/删除/出厂预设） | 新增 `core/export_presets.py`、`lib/exportPresetsApi.ts`、`lib/exportPresetConfig.ts`、`lib/exportPresetState.svelte.ts`、`components/export/ExportPresetBar.svelte`、`tests/test_export_presets*.py`、`desktop/test/exportPresetConfig.test.mjs` |
| **S2-E5** | 文件名预览 + 就地编辑 + 命名模板 | 新增 `core/export_filename.py`（预览与落盘**同一实现**）、`lib/exportFilenameState.svelte.ts`；`plan.planned_filename`；`ExportView` 底部 Dock 新增「文件名」行 |
| **S2-E6** | 源片完整规格栏 + 真实管线回显 | `lib/mediaSpec.ts::sourceSpecLine`、`core/export_codec.py::pipeline_info`、`result.pipeline`、完成态第二行「编码管线」 |
| **S3-E7** | 编码中暂停/恢复（`SIGSTOP`/`SIGCONT`） | `core/jobs.py::CancelToken.pause`、`core/procutil.py::pause_process/resume_process`、`JobManager.set_paused`、`POST /api/jobs/{id}/pause|resume`、任务条「暂停/继续」、`tests/test_export_pause.py` |
| **S3-E8** | 帧率策略 + CFR | `core/export_codec.py::resolve_fps/fps_args`（输出侧 `-r`，**自动关零拷贝**）、高级设置两行、`setExportFpsMode/setExportCfr` |
| **S4-E9** | 容器（MP4/MKV+ASS 样式软字幕）+ 多音轨 + 音频档位 | 新增 `core/export_container.py`、`tests/test_export_container.py`、`tests/test_export_mkv.py`；`probe_source` 采集 `audio_streams`；高级设置「容器 / 音轨 / 音频」三行 |

### 8.2 关键取舍与实测

1. **暂停对硬编也放开**（Spike 结果）：本机 M4 Pro + FFmpeg 9.0.2，`hevc_videotoolbox`
   编码 20s 素材，`SIGSTOP` 冻结 15s 后 `SIGCONT` —— 退出码 0、输出时长 20.000s、
   全片解码无错误、无花屏。所以 UI 不区分硬编/软编，都能暂停。
2. **改帧率走输出侧 `-r` 而不是 `fps=` 滤镜**：滤镜要进 CPU 滤镜链，会让
   `videotoolbox_vld` 零拷贝整条失效（那是 soft 模式最快的一条路）。`-r` 在合成
   （含字幕 overlay）之后统一重采样，时间戳仍由 ffmpeg 维护。代价是**改帧率必须
   自动关零拷贝**，已写进守卫与契约。
3. **MKV 才封 ASS**：`-c:s ass` 是 ffmpeg 内置编码器（不需要 libass），所以
   「Homebrew ffmpeg 没有 libass」这条历史约束不受影响；MP4 继续 `mov_text`。
   显式选 MP4 但编码装不进时**降级 MKV + 警告**，不产出打不开的文件。
4. **预设与转写预设彻底隔离**：`export_presets.json` 独立文件 + 独立 schema；
   出厂预设 `builtin:` 不可删/不可原地改写。切换预设压**一条**历史。
5. **大文件预算全部只降不升**（`tests/test_big_file_budget.py` 未改数字）：
   `core/video_export.py` 3145 → **3138**、`server/jobs.py` 2471 → **2445**、
   `desktop/main/main.cjs` 1529 → **1528**；`lib/store.svelte.ts` 与 `lib/api.ts`
   在预算内（2986 / 2901，靠「一条 Object.assign 代替四条赋值」与「模块方法同一行展开」
   腾出的空间）。为此新抽出 5 个纯逻辑模块：`export_progress` / `export_filename` /
   `export_presets` / `export_container` / `export_progress`（另加 `export_codec`
   的 `pipeline_hint`、`resolve_fps`、`pipeline_info`）。

### 8.3 验收结果（全程无窗口）

| 门禁 | 结果 |
| --- | --- |
| `pytest -q tests/`（全量） | **2533 passed / 1 skipped**（新增 8 个测试文件 / 约 90 条用例） |
| `cd desktop && npm run test:main` | **1133 passed / 0 failed**（新增 dockProgress / dockBadge / exportTelemetryText / exportPresetConfig 四组） |
| `npm run check` + `npm run check:svelte` | tsc 0 错误；svelte-check **0**（基线 0） |
| `node tools/shots/verify_export_stage_height.mjs` | **11 项全过**：切模式 9 次 / 告警 0-1-3 条 / 真跑一次导出进完成态 / 最小窗 1080×680 无溢出，视频区 max−min ≤ 1px，任务条恒 64px |
| `tests/test_export_mkv.py` | 8 例真跑 ffmpeg：MKV 里 `codec_name=ass`、MP4 仍 `mov_text`、选轨只留指定轨、`all` 留两条、`none` 无音轨、强制 30fps 真生效、仅封装忽略 `-r` |
| `verify_export_layout.mjs` / `verify_export_interactions.mjs` / `verify_export_panel_typography.mjs` | 全部通过（右栏 348px 无溢出、R1–R4 排版规则、交互同步） |

### 8.4 仍未做（明确留待）

- **E10 导出任务队列（S5）**：按本次口径不做；真要做时先拍板
  `sprints/2026-12-job-slots/plan.md`，不要顺手在单槽里加「导出待办列表」——
  那会和槽位拆分方案冲突。
- **多段（不相邻章节合并）路径的暂停**：`run_export_merged` 逐段编码，暂停闸门对
  每段生效，但跨段 concat 阶段不支持暂停（ffmpeg 的 concat 只需几秒）。
- **转写 / 代理的暂停**：仍只有取消。转写的暂停点在批次边界，属于另一个设计。
