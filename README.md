<p align="center">
  <img src="assets/app-icon.png" width="104" alt="KikuSub Logo">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>面向日语影视、番剧、音声与生肉的 macOS 本地化字幕工作台</strong><br>
  <sub>从本地识别、台本对齐、逐帧波形核对、QA v2 质检，到 AI 润色翻译与 HandBrake 级成片交付，全程留在你的 Mac 上。</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/Version-1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0">
  <a href="README_EN.md"><img src="https://img.shields.io/badge/README-English-lightgrey?style=flat-square" alt="English README"></a>
</p>

<p align="center">
  <a href="#核心能力矩阵">核心能力</a> ·
  <a href="#工作流导览">工作流导览</a> ·
  <a href="#跨片复利资产">词库与风格库</a> ·
  <a href="#agent-全托管与零泄露隐私">Agent 与 CLI</a> ·
  <a href="#系统要求与安装">安装</a> ·
  <a href="#开发者指南">开发指南</a>
</p>

![KikuSub 核对台（浅色模式）：视频监看、连续缩放波形、双语字幕轨道与右侧检查器](assets/images/workbench.jpg)

> 演示片源为《言叶之庭》片段，展示日语原文、中文译文、双引擎逐字差异对照与逐帧波形核对界面。

---

## 为什么选择 KikuSub

做**日语番剧、日剧、电影、Galgame 录屏和音声作品**字幕时，通用工具往往把流程撕裂在四五个软件里：转写工具容易吞掉气声、提前亮轴、在密集 BGM 中吐出幻觉；传统打轴软件又缺本地识别、AI 协作和硬件压制能力。

**KikuSub** 将整条制作链路收进一张原生质感的 **macOS Native Pro Studio** 桌面：

- **全程本地优先**：音视频素材不出本机，不按分钟计费，内置静态 `ffmpeg` / `ffprobe`，无需折腾环境。
- **为日语与复杂声场专项调优**：WhisperSeg / Silero 切分、Demucs 人声分离仅喂 VAD、立体声单耳路由与弹性覆盖率审计，兼顾轻声气声与密集 BGM。
- **AI 协作有边界、可回退**：所有润色、重排与翻译均以对照提案交付，带源指纹防错位保护与 50 步统一撤销栈；支持外部网页 AI、本机 LM Studio / Ollama、直连 API 与外部 Agent 全托管。
- **越用越顺手**：个人词库、专名术语库、风格校准库与提示词库独立维护、跨片复用，并支持 WebSocket 实时同步与快照回滚。

```mermaid
flowchart LR
    A["01 准备<br/>受管入库 · 多引擎转写<br/>台本强制对齐"] --> B["02 核对<br/>逐帧波形 · QA v2<br/>双引擎复核 · 详报 v2"]
    B --> C["03 交付<br/>三车道 AI · 平行轨翻译<br/>VideoToolbox 压制导出"]
    D["跨片资产<br/>个人词库 · 专名库 · 风格库 · 提示词库"] -.-> B
    D -.-> C
    E["外部托管<br/>kikusub CLI + Agent Skill + 敏感模式"] -.-> A
    E -.-> B
    E -.-> C
```

---

## 核心能力矩阵

| 模块 | 核心亮点 |
| --- | --- |
| **入库与工程管理** | 仿 Final Cut Pro 三种媒体入库策略（**保留在原位 / APFS `clonefile` 零额外空间拷贝 / 每次询问**）；**连续自动保存、播放头持久化、多工程切换零串味**；安全重置/删除工程（绝不触碰原片）；480p 轻量监看代理（8 GiB LRU 自动淘汰）与**多文件批量处理队列** |
| **多引擎识别与声场分析** | 主力日语双引擎 **Anime Whisper**（长对话连贯）与 **Qwen3-ASR + CTC**（逐字时间轴），可选 **FireRedASR2-AED**（中文 + ForcedAligner）与 **Parakeet-TDT v3**（欧美多语）；支持 **双引擎顺序协同**（≥12 GB RAM）、**立体声覆盖率审计与 VAD 验证单耳路由**、时间范围转录、已有台本强制对齐 |
| **核对台与全屏播控** | 视频监看 + 连续缩放波形 + **50 步统一撤销历史**；**IINA 级交互全屏播放**（OS 级光标桥接与防 Dock 避让）；0.25×–4× 无极倍速、逐帧步进、磁吸对齐、**区间章节与独立时刻点解耦**；**OmniVoice** 零样本角色音色克隆朗读与 **Apple Vision** 画面文字扫描 |
| **QA v2 与详报 v2** | 去噪后的 **QA v2 质检体系**（移除高误报相似度规则，保留客观乱码/复读哨兵与声学空档）；**11 类时间轴体检**（默认统一 DLsite 规范，一键 0ms 贴齐）；基于媒体指纹持久化的待核队列、**50 条分片聚焦核验**；**Report v2 项目健康度与转写详报**（持久回执生命周期，告别重启 404） |
| **AI 三车道与托管** | **锁轴润色**（1:1 锁轴 + `digest` 防错位）、**重排断句**（允许重划时间码）、**双语翻译**（独立平行轨 + 补译不扰动已审行 + `banned_zh` 后置 Lint）；支持外部手动回填、本机 LM Studio / Ollama、软件内直调 API 与 **Agent Skill + `kikusub` CLI** 全托管 |
| **跨片复利资产** | **个人词库（`⌘9`）**三视角（词库 / 词族树 / FSRS-6 复习 + 原声 Opus 切片 + 单文件离线交互 HTML 复习包与 AnkiConnect / TSV）；**专名术语库**（单趟最长匹配防叠字）；**风格校准库（`⌘0`）**按分组彻底隔离并动态注入提示词；**全局资产 WebSocket 实时同步（`⌘R`）与快照回滚（`kikusub backup`）** |
| **成片与字幕交付** | 实时 1:1 字幕叠字监看、波形裁切、多章合并或按章拆分导出；「常规 / 样式 / 编码」三子页签；HandBrake 式画质优先 / 码率优先码控、**VideoToolbox 零拷贝硬编**、HLG/HDR 自动转 Rec.709、纯音频配封面静态高清视频；**macOS Dock 双胶囊实时进度与 ETA** |

---

## 工作流导览

### 01 · 准备：专为日语声场与长片优化的本地转写

![转写页：选择产出目标、波形区间、本地识别引擎、专名词表与已有台本对齐](assets/images/transcribe.jpg)

- **三轴任务编排**：直接选择本次产出（**主稿 / 第二版 / 两版一起**）、处理范围（整片或波形拖拽区间）与识别引擎。中途取消会自动保存已完成字幕。
- **专治密集 BGM、轻声气声与提前亮轴**：默认使用 **WhisperSeg** 切分器（可选 Silero），**Demucs** 人声分离默认仅服务于 VAD 检测（`vad_only`），识别阶段仍听原声以保留日语清辅音。
- **立体声覆盖率与单耳路由**：针对双声道/ASMR 等左右声道分离素材，自动执行立体声感知的覆盖率审计、弹性多命中空档与爆簇检测，并通过 VAD 验证的立体声单耳路由降低串音漏句。
- **已有台本强制对齐**：导入现有日语剧本或台本并自动清洗后，直接做强制对齐生成时间轴，省去重复听打。
- **双引擎顺序协同**：≥12 GB 内存机型可一次性串行跑完主副双引擎，主稿进核对台、副稿进只读对照列，高能漏句自动进入质检队列。

---

### 02 · 核对：逐帧波形精修、深色护眼与双引擎对照

![KikuSub 核对台（深色模式）：低眩光暗房配色，适合长时间审片校对](assets/images/workbench-dark.jpg)

- **双模四色板 + 独立字幕字体轴**：内置浅色 / 深色双模、4 套 OKLCH 语义色板（晴海钴蓝 / 玫瑰松木 / 暮森护眼 / 暗房琥珀）与黑体 / 明朝字幕字体独立切换。
- **专业剪辑手感**：`←` / `→` 按真实帧率逐帧步进、`Q` / `E` 对齐入出点、`W` 切割字幕、`1` / `3` 无极倍速（0.25×–4×）、`M` 随时插入独立时刻点或框选建立区间章节；全屏播放重写为 **IINA 级交互**，带 OS 级光标桥接与 Dock 避让。
- **QA v2 分诊与 11 类时间轴体检**：剔除制造大量误报的字符相似度伪指标，专注客观硬信号（声学空档、真乱码/假名复读死循环、副引擎补漏）；内置前后端及 CLI 同口径的 11 类时间轴体检（CPS / CPL / 换行 / 重叠 / 极短间隙 / 专名未统一 / 未译等），支持一键 0ms 贴齐。
- **Report v2 项目健康度详报**：告别旧版重启即 404 的调试日志，基于持久回执生命周期聚合工程健康状态、双语覆盖率与 QA v2 待核摘要，每次编辑与导出前都能一眼判断能否放心交付。

![双引擎复核：两套识别结果逐行只读对照，自动高亮真实差异并支持一键覆盖](assets/images/dual-view.jpg)

- **双引擎逐字差异对照**：自动忽略无意义的标点差异，只高亮真正听出不同词汇的行。
- **单句 AI 仲裁与外带提示词**：在检查器内输入空耳或混合罗马音线索，结合上下文推回合理日语；也可一键复制含前后文窗口的提示词交给任意外部模型。
- **OmniVoice 音色克隆与 Apple Vision 扫描**：截取 3–10 秒原声即可零样本克隆朗读对照；针对画面说明卡，调用原生 Apple Vision 静默扫描并聚类补录文字。

---

### 03 · 润色与翻译：边界清晰的三条 AI 车道

![AI 润色（锁轴模式）：A/B 双栏逐行对照改动，源指纹守卫防错位覆盖](assets/images/polish-view.jpg)

所有 AI 修改都以**对照提案**形态呈现，经你确认后才写入工作区，且整批支持一步 `⌘Z` 撤销：

1. **锁轴润色（`⌘5`）**：严格保持条数与时间码 1:1 不变，通过源指纹 `digest` 防止原稿变动后误覆盖。
2. **重排断句（`⌘6`）**：明确允许重划句长、条数与时间码，适合重构碎句或超长句。
3. **双语翻译（`⌘7`）**：译文写入独立平行轨，原文与轴纹丝不动；支持「补译」只补未译行，内置 `banned_zh` 翻译后置 Lint。

![双语翻译：独立平行轨译文对照，可预览本批召回的风格示范并一键应用](assets/images/translate-view.jpg)

- **三种接入方式自由切换**：无需 API Key 默认走**外部手动分批**（按最大静音间隙切批，复制提示词 → 粘回自动对齐）；隐私优先可连本机 **LM Studio / Ollama**；也可直连 API（发起前统一弹窗确认，支持秒级取消并保留已完成分块）。

---

### 04 · 交付：HandBrake 级码控与一站式出片

![导出页：实时 1:1 字幕叠字监看、波形裁切与常规/样式/编码三子页签检查器](assets/images/export.jpg)

- **实时 1:1 叠字与章节合并/拆分**：拖动波形把手或按 `I` / `O` 裁切范围；多选章节默认合并成单个成片，也可一键按章拆分导出（自动归零各章字幕与容器章节时间轴）。纯音频工程可绑定静态封面图输出低码率高清视频。
- **「常规 / 样式 / 编码」三子页签**：支持硬字幕烧录 / 软字幕封装 / 无损仅封装、短视频多画幅（9:16 / 16:9 / 3:4 / 4:5 / 1:1）、默认「画质优先」单滑杆（0–100）与「码率优先」双态码控、自定义导出预设与体积试算。
- **硬件加速与 Dock 双胶囊进度**：默认启用 **VideoToolbox 零拷贝硬编**与自动 **HLG/HDR → Rec.709**；转写、对齐、压制代理、导出成片等长任务统一在 macOS Dock 图标上显示实时进度与平滑 ETA，支持暂停/恢复与防休眠。

---

## 跨片复利资产

侧栏底部收敛四项跨工程复利资产，支持**全局版本指纹、WebSocket 实时同步（`⌘R` 重载）与持久化快照回滚（`kikusub backup`）**，外部 CLI 或桌面端任意一侧修改都能即时对齐且随时可回退。

<details open>
<summary><b>个人词库（⌘9）—— 只服务于你的查词与记忆系统</b></summary>

![个人词库：中性示例词条、自动罗马音、原声切片与卡片网格视图](assets/images/lexicon.jpg)

- **三视角工作台**：词库 / 词族树 / **FSRS-6 自适应复习台**，独立维护 50 步撤销栈；卡片支持单击零延迟开关详情抽屉、双击就地编辑释义。
- **原声切片与离线复习包**：收录时离线生成罗马音并截取原片 Opus 原声切片；支持 **AnkiConnect** 一键推送、**Anki TSV** 导出，以及**单文件离线交互式 HTML 复习包**（三主题、4 种题型、内置原声、复习进度无损回导）。
- **硬边界**：个人词库仅用于学习记忆，**永不自动替换字幕，也不注入任何 AI 请求**。

</details>

<details open>
<summary><b>风格校准库（⌘0）—— 把你的翻译审美沉淀为强约束</b></summary>

![风格校准库：按分组管理的对比三元组、黄金置顶、命中统计与规则提炼](assets/images/style.jpg)

- **分组彻底隔离**：以 `(日语原文 | AI 初译 | 理想译文)` 三元组保存手改偏好，支持整片差异收割、批量移动/复制与 50 步独立撤销。
- **动态召回注入**：下次翻译时自动按本批字幕内容召回置顶与相关示范注入提示词，并支持一键蒸馏为新的提示词模板。

</details>

---

## Agent 全托管与零泄露隐私

在悬空的 **MacWhisper 双栏偏好设置（`⌘,`）→ 本机与 Agent** 中，一键安装随包 **`kikusub` CLI** 与 **`kikusub-subtitle` Skill**。

![偏好设置（本机与 Agent）：一键管理 CLI、Agent 技能与本机 LM Studio 连接](assets/images/settings-ai.jpg)

- **外部 Agent 附着直连**：支持 Antigravity、Claude Code、Codex 等外部 Agent 直接附着运行中的桌面端，实时同步 GUI 状态；每次批改自动前置检查点，随时可撤销。
- **50 条分片聚焦闭环**：CLI `cues --with-b` 与 QA v2 分诊协同，挂载当前窗口待查空档与双轨上下文，`insert` / `rescue` 变更即时同步 QA 状态，终检通过原子 `qa final` 收口。
- **敏感模式零泄露硬隔离**：执行 `kikusub mode sensitive` 后，代码层强制脱敏并拒绝向远端 URL 发包，配合本机 **LM Studio** 完成完全离线的字幕生产闭环。

---

## 原生偏好设置与存储治理

![偏好设置（转写引擎）：Apple Silicon 硬件探测、模型占用分布与引擎实测对比](assets/images/settings.jpg)

- **MacWhisper 双栏偏好设置（`⌘,`）**：4 组 × 8 页签 + 实时搜索，悬空可拖动，完整呈现 Apple Silicon 算力状态、模型磁盘占用与四引擎速度/时间轴/内存实测条。
- **工程级退出防护**：退出时自动检测后台活跃任务并触发渲染层快速落盘，再展示结构化分级清理弹窗（勾选=清理）；受管媒体库与工程快照永不进入自动清理。
- **无损体积瘦身**：持续裁剪 sidecar 冻结包中的实证死依赖与冗余语料数据，保持桌面端轻快。

---

## 系统要求与安装

> 当前版本 **v1.1.0**（Apple Silicon / macOS 12+），完整版本说明见 [Releases](https://github.com/Alansws/KikuSub/releases)。

| 项目 | 要求 |
| --- | --- |
| **设备与系统** | Apple Silicon（M1 / M2 / M3 / M4 系列）Mac，macOS 12 及以上 |
| **内存** | 8 GB 起可流畅运行单引擎（Anime Whisper 峰值约 6.7 GB / Qwen3-ASR 约 5.1 GB）；双引擎顺序协同需 ≥12 GB |
| **磁盘空间** | 建议预留 15 GB（主力双模型约 6.6 GB + 监看代理与导出缓存） |
| **前置依赖** | **零前置依赖**：正式包已内置静态 `ffmpeg` / `ffprobe` 与 `kikusub` CLI，无需安装 Homebrew |

### 安装步骤

1. 从 [Releases](https://github.com/Alansws/KikuSub/releases) 下载最新版本，将 `KikuSub.app` 拖入「应用程序」。
2. 应用使用 ad-hoc 自签名，首次打开如遇 macOS 安全拦截，请右键「打开」，或在终端执行一次：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. 首次启动向导会引导选择模型目录（支持外置硬盘）并按需下载语言模型，支持断点续传与镜像加速（可用 `HF_ENDPOINT` 环境变量切换直连 Hugging Face）。

---

## 开发者指南

<details>
<summary><b>可选多语引擎与常用快捷键速查</b></summary>

- **可选引擎**（默认停用，在「偏好设置 → 转写引擎」按需下载）：
  - **FireRedASR2-AED**（约 1.35 GB，含 FireRedPunc 标点恢复）：中文主力引擎，搭配 **Qwen3-ForcedAligner-0.6B**（约 1.85 GB，MPS 加速）提供毫秒级强制对齐与中文 ITN 规范化。
  - **Parakeet-TDT v3**（约 670 MB）：英语及 25 种欧洲语言，ONNX CPU 推理。
- **高频快捷键**（可在快捷键面板全部自定义）：
  - 导航：`⌘1`…`⌘8` 工作流视图、`⌘9` 个人词库、`⌘0` 风格校准、`⌘,` 偏好设置、`⇧⌘P` 命令面板
  - 播控精修：`←` / `→` 逐帧、`⌘←` / `⌘→` 逐秒、`1` / `3` 无极倍速（`2` 暂停、`⇧2` 归 1×）、`⇧Space` 试听当前句、`Q` / `E` 对齐入出点、`W` 切割、`N` 磁吸、`M` 插入时刻点
  - 效率工具：`⌘F` 查找替换、`⌘⇧L` 批量清理标点、`⌘⇧J` 清理句首语气词、`⌘⇧Y` 词库速查、`⌘B` / `⇧⌘B` 校对断点、`⌥⌘U` 标记疑难句、`⌘Z` 50 步统一撤销

</details>

<details>
<summary><b>仓库架构、源码运行、打包与质量门禁</b></summary>

```text
core/       纯 Python 算法内核（无 UI / Web 框架依赖）：VAD、识别、台本对齐、QA v2、Report v2、词库、风格库与导出规划
server/     FastAPI 本地服务层（Electron sidecar）：REST / WebSocket / 媒体 Range 流、持久化与快照回滚
desktop/    Electron 主进程 + Svelte 5 渲染层（macOS Native Pro Studio 桌面壳与随包 Agent Skill）
tools/      四层门禁（tier.sh）、无窗口截图回归（shots/）、评测台（eval/）、打包脚本（pack/）与外部 CLI（kikusub/）
assets/     应用图标源、社交预览卡与 README 公开截图
tests/      pytest 回归测试套件（含边界守卫、双端契约夹具与核心回归测试）
```

**源码开发运行**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg                    # 开发态需系统 ffmpeg

cd desktop && npm install && npm run build && npm start
```

> 工程规范、前端设计规范与开发协作流程见 [`AGENTS.md`](AGENTS.md)、[`DESIGN.md`](DESIGN.md)、[`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`desktop/README.md`](desktop/README.md)。

**打包 `.app` 与全量门禁**

```bash
bash tools/pack/fetch_ffmpeg.sh        # 首次打包下载随包静态 ffmpeg / ffprobe
bash tools/pack/rebuild.sh             # 构建 sidecar 与渲染层，装配并自签 .app（默认无窗口）
bash tools/pack/verify_bundled_ffmpeg.sh

source .venv/bin/activate
bash tools/check/tier.sh l0            # 静态守卫（~6s）
bash tools/check/tier.sh l2            # 合并前全量门禁（pytest + ruff + tsc + svelte-check + test:main）
```

</details>

---

## 开源许可

- KikuSub 本体源代码基于 [MIT License](LICENSE) 开源。
- 所涉及的 AI 语音识别、强制对齐与音色克隆模型权重遵循各自上游仓库的许可协议，请仅处理你有合法使用权的音视频素材。
- 打包分发的 `.app` 内附带来自 [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 的静态构建 `ffmpeg` / `ffprobe`（**GPLv3**）；完整许可文本、来源与 `sha256` 校验信息随包保存在 `Contents/Resources/bin/`，上游源码见 [ffmpeg.org](https://ffmpeg.org/download.html)。
