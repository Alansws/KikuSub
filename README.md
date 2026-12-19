<p align="center">
  <img src="assets/app-icon.png" width="108" alt="KikuSub Icon">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>面向日语影视、番剧、音声与生肉的 macOS 本地字幕工作台</strong><br>
  <sub>从本地识别、已有台本强制对齐、逐帧波形核对，到 AI 润色翻译与带章节的双语成片交付，全程留在你的 Mac 上完成。</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/version-1.1.0-2f6feb?style=flat-square" alt="v1.1.0">
  <a href="README_EN.md"><img src="https://img.shields.io/badge/Docs-English-lightgrey?style=flat-square" alt="English"></a>
</p>

![KikuSub 核对台：视频监看、可缩放波形时间轴、双语字幕轨道与右侧检查器](assets/images/workbench.jpg)

> 演示片源为《言叶之庭》片段，展示日语原文、中文译文与逐帧波形核对状态。

---

## 为什么做 KikuSub

处理**日语番剧、日剧、电影、Galgame 录屏与音声作品**时，通用转写工具和传统打轴软件通常各有短板：前者容易吞掉轻声气声、提前亮轴，面对密集 BGM 频出幻觉；后者则把转写、校对、AI 翻译与成片压制割裂在四五个工具之间。

**KikuSub** 是一套围绕 Apple Silicon 打造的本地化一体工作台：音视频素材不出本机，不按分钟收费，从导入素材到交付成片都在同一张 **macOS Native Pro Studio** 桌面上完成。

### 核心能力一览

| 阶段 | 核心能力 |
| --- | --- |
| **准备与入库** | 拖入视频 / 音频 / 字幕即用；仿 Final Cut Pro 三种入库策略（**保留在原位 / APFS 零额外空间拷贝到资源库 / 每次询问**）、一键「拷贝原片到资源库」与安全**重置 / 删除工程**（绝不触碰原片）；MKV / HEVC 一键生成轻量 480p 监看代理（含 8 GiB LRU 自动淘汰） |
| **转写与台本对齐** | **Anime Whisper**（长对话连贯）与 **Qwen3-ASR + CTC**（逐字精准时间轴）双主力日语引擎，可选 **FireRedASR2-AED**（中文 + 强制对齐）与 **Parakeet-TDT v3**（欧美多语）；支持 WhisperSeg / Silero 切分、Demucs 人声分离、双引擎顺序协同，以及**已有台本强制对齐** |
| **核对与复核** | 视频监看 + 连续缩放波形 + **50 步统一撤销历史**；质检待核队列与**11 类时间轴体检**（默认统一 DLsite 音声规范，支持一键 0ms 贴齐与 CLI `kikusub qa timeline`）；双引擎逐行对照与单句 AI 仲裁（支持混合罗马音空耳线索与一键复制外带提示词）；OmniVoice 本地角色音色克隆朗读与 macOS Apple Vision 画面文字扫描 |
| **AI 三车道与托管** | **锁轴润色**（1:1 保护时间码）、**重排断句**（允许重划句长与轴）、**双语翻译**（独立平行轨）三条车道；支持外部网页 AI 手动分批回填、本机 LM Studio / Ollama 零泄露闭环、软件内直调 API，以及随包 **Agent Skill + `kikusub` CLI** 全托管 |
| **跨片复利资产** | **个人词库（`⌘9`）**三视角工作台（词库 / 词族树 / FSRS-6 自适应复习台 + 原片 Opus 原声切片 + 离线交互式 HTML 复习包与 AnkiConnect / TSV 导出）；**专名术语库**与**风格校准库（`⌘0`）**按分组彻底隔离并动态注入下一部片的翻译提示词 |
| **成片与字幕交付** | 互动监看 + 波形裁切 + 多章节合并或按章拆分导出；右侧检查器「常规 / 样式 / 编码」三子页签，HandBrake 式画质优先 / 码率优先码控、VideoToolbox 零拷贝硬编、容器章节默认写入、纯音频配封面静态高清视频；所有长任务统一接入 **macOS Dock 双胶囊实时进度与 ETA** |

---

## 工作流全景

KikuSub 的侧栏按真实制作顺序分为三段主流程（**准备 → 核对 → 交付**），底部资源库收敛四项跨片资产（**个人词库 `⌘9`**、**专名术语库**、**风格校准 `⌘0`**、**提示词库**），顶栏右侧常驻独立悬空可拖动的**偏好设置窗（`⌘,`，MacWhisper 双栏 4 组 × 8 页签 + 实时搜索）**。外观采用明暗、4 套双模色板（晴海钴蓝 / 玫瑰松木 / 暮森护眼 / 暗房琥珀）与字幕字体（黑体 / 明朝）三轴独立设计。

### 1. 识别与台本对齐：专为日语对话与复杂声场打磨

![转写页：选择识别引擎、场景开关与已有台本强制对齐，专业参数默认折叠](assets/images/transcribe.jpg)

- **双主力日语引擎各司其职**：Anime Whisper 适合长对话通稿与口语连贯度；Qwen3-ASR 结合 CTC 对齐可把起止帧卡到开口瞬间，适合精修与压制。两者均在 Apple Silicon 本机运行。
- **专治密集 BGM、气声与提前亮轴**：默认搭载对环境音误检极低的 WhisperSeg 切分器（可切 Silero），配合 Demucs 人声分离（默认仅用于切分边界、识别仍听原音以保住日语清辅音）与静音边界拉回校准，避免一句轻声叹词拖出数秒空字幕。
- **已有台本强制对齐**：手里已经有日语剧本、台本或官方文本时，可在转写页「已有台本对齐」卡片中直接导入并清洗文本，通过两阶段强制对齐直接生成精确时间轴，免去重复听打。
- **双引擎顺序协同与区间续传**：在 ≥ 12 GB 内存机型上可一次任务串联主副双引擎，主稿进核对台、副稿进对照列并自动把漏句送入质检队列；支持只转写选定时间区间（默认「替换选区」保留其余字幕），中途取消自动保存已完成片段。

### 2. 核对台与双引擎复核：听不清也能有依据地改

![双引擎复核：两套识别结果逐行对照，自动屏蔽无关标点差异，行内一键试听与采纳](assets/images/dual-view.jpg)

- **视频、波形与字幕深度联动**：单击跳转、拖动超过 4 px 框选；支持 `←` / `→` 按真实帧率逐帧步进、`Q` / `E` 对齐入出点、`W` 切割字幕、`1` / `2` / `3` 无极倍速（0.25×–4×），以及从波形直接框选补字幕与多选合并。
- **质检待核与时间轴体检**：自动收集低音量、纯拟声/喘息、副引擎补漏条目；同面板内置前后端同口径的 **11 类时间轴体检**（默认统一采用 DLsite 音声规范），涵盖阅读速度（CPS）、过短/过长条、换行合规、重叠、极短间隙、专名未统一、未译与超长行宽（CPL），支持一键 0ms 贴齐与 CLI `kikusub qa timeline`。
- **双引擎对照 + 空耳线索 AI 仲裁**：将另一套引擎的识别稿并排对照，自动忽略无关标点差异，只高亮真正听出不同词汇的行。两套都没听准时，在单句仲裁卡片输入听到的空耳或混合罗马音线索，AI 会优先结合你的线索与上下文推回最合理的日语表达；不想消耗 API 时，也可一键**复制外带 AI 提示词**（可调前后文句数）交给任意网页模型。
- **长片校对细节到位**：
  - **校对断点（`⌘B` / `⇧⌘B`）**：全片唯一进度水位线，随时跳回上次校对位置，并在导入页显示进度。
  - **疑难句标记（`⌥⌘U`）与单句 WAV 导出**：任意一句可标记待回听并独立筛选，也可导出无损 PCM WAV（默认前后留 0.5 秒）供外部精听。
  - **角色音色克隆与画面文字扫描**：支持 macOS 系统语音或本地 **OmniVoice** 截取 3–10 秒原声零样本克隆朗读对照；针对画面说明卡，可调用原生 **Apple Vision** 静默扫描并聚类补录屏幕文字。
  - **区间章节与独立时刻点解耦**：按 `M` 随时插入零宽时刻点或框选建立区间章节，互不打断。

### 3. AI 三条车道：先锁轴、再润色、平行轨翻译

![锁轴润色：A 为核对台当前稿、B 为参考稿，AI 终稿逐行对比，采纳后才写入工作区](assets/images/polish-view.jpg)

KikuSub 将 AI 介入拆成边界清晰的三条车道，全部以「对照提案」形态交付，绝不未经确认覆盖原稿，且支持整批一步 `⌘Z` 回退：

1. **锁轴润色（`⌘5`）**：严格保持条数与时间码 1:1 不变，只优化日语文字与标点；通过源字幕指纹（`digest`）校验，原稿一旦变动旧提案自动失效，杜绝错位覆盖。
2. **重排断句（`⌘6`）**：当原始切分本身需要重构时使用，明确允许调整句长、条数与时间码。
3. **双语翻译（`⌘7`）**：译文写入独立平行轨，日语原文与时间轴纹丝不动；支持「补译 N 条」只补未译行，不动已核对译文。

![双语翻译：平行轨译文对照，发包前可预览本批召回的风格示范与字符预算](assets/images/translate-view.jpg)

- **同一套智能分批引擎**：默认按每批 150 条在最大静音间隙处切批；调整每批条数只重切批次、绝不截断处理范围。
- **三种接入方式自由切换**：不配 API Key 默认走**外部手动通道**（一键复制分批提示词给网页模型，粘回自动对齐）；需要本地隐私闭环可指向本机 **LM Studio / Ollama**；也可配置直连 API（发起前统一弹窗确认、支持秒级中断并保留已完成分块）。
- **外部 Agent 全托管（Skill + CLI）**：在「设置 → Agent 与 AI」一键安装随包技能与 `kikusub` CLI，Claude Code / Codex 等外部 Agent 可直接附着当前桌面端完成转写、防漏扫描、润色翻译与导出，每步自动创建撤销检查点；敏感素材开启 `kikusub mode sensitive` 后由代码层强制脱敏隔离。

![设置 → Agent 与 AI：外部 Agent、本机模型与软件内 API 三段分流](assets/images/settings-ai.jpg)

### 4. 越用越合口味：个人词库 + 风格校准库

![个人词库：词库、词族树与 SRS 复习三视角，自带自动罗马音与原声切片](assets/images/lexicon.jpg)

- **个人词库（`⌘9` / `⌘⇧Y` 速查）**：面向个人记忆与查词的一级三视角工作台（**词库 / 词族 / 复习**），独立维护 50 步撤销栈。收录时自动离线生成罗马音并截取对应原片的 Opus 原声切片；支持建立母词/衍生词族树、基于 **FSRS-6** 的 4 档自适应复习、**AnkiConnect** 一键推送，以及导出**单文件离线交互式 HTML 复习包**（三主题、4 种题型、内置原声、支持复习进度无损回导）与 **Anki TSV**。个人词库只服务于人，**永不自动替换字幕，也不注入任何 AI 请求**。
- **风格校准库（`⌘0`）**：负责把你的翻译审美沉淀为可复用的强约束。将你手改后的句子以 `(原文 | AI 初译 | 理想译文)` 三元组按分组彻底隔离保存（支持单句收录、整片差异收割、跨组批量移动/复制与 50 步独立撤销）；下次翻译时自动按本批内容动态召回置顶与相关示范注入提示词，并支持一键蒸馏为新的提示词模板。

![风格校准库：对比三元组、词汇偏好与本片通过率，按分组管理并一键提炼规则](assets/images/style.jpg)

### 5. 成片与字幕交付：HandBrake 级码控与一站式出片

![导出页：实时监看叠字、波形裁切与右侧三子页签检查器](assets/images/export.jpg)

- **互动监看 + 波形裁切 + 章节合并/拆分**：在导出页直接按 `I` / `O`、拖动波形把手或点选章节色条确定范围；多选章节默认合并成单个成片，也可一键切换「按章拆分导出」（自动归零各章字幕与容器章节时间轴）。纯音频工程可绑定静态封面图，以极低码率输出高清带字视频。
- **清晰的「常规 / 样式 / 编码」三子页签**：
  - **常规**：烧录硬字幕 / 软字幕封装 / 几秒无损仅封装、原文/译文/双语轨道、容器章节默认写入开关、短视频画幅（9:16 / 16:9 / 3:4 / 4:5 / 1:1，含居中裁切 / 模糊背景 / 黑边保留）与 iPhone 竖屏方向自动识别。
  - **样式**：内置 6 套常用字幕预设并支持实时 1:1 画面叠字与特写预览；双语 SRT 严格按同时间轴分离两轨输出。
  - **编码**：默认「画质优先」单滑杆（0–100，映射软编 `-crf` / 硬编 `-q:v`），支持体积试算与自定义导出预设；需要卡体积可切「码率优先」。默认启用 **VideoToolbox 硬件零拷贝编解码**、自动 **HLG/HDR 转 Rec.709**，并提供「后台流畅 / 平衡 / 性能拉满」三档 CPU 占用控制。
- **Dock 双胶囊实时进度**：转写、台本对齐、压制监看代理、导出成片等所有长耗时任务统一在 macOS Dock 图标上显示双胶囊进度条与平滑 ETA，支持暂停/恢复与防休眠。

### 6. 工程持久化、受管媒体库与三层存储治理

- **仿 Final Cut Pro 媒体入库与工程管理**：在「设置 → 路径与存储」中可自由选择 **保留在原位**（默认，零额外占用）、**拷贝到资源库**（macOS APFS 同卷优先走 `clonefile` 写时复制，秒级完成且初始零额外空间，原片移动或删除后工程依然完整可用）或 **每次导入询问**；导入页右键支持一键「拷贝原片到资源库」、**重置工程**与**删除工程**（彻底清理快照与边车缓存，绝不触碰原始媒体）。
- **FCP 连续自动保存与后台任务退出防护**：每个工程自动防抖持久化字幕、多语译文、章节、断点、疑难标记、导出参数、AI 草稿与播放头位置，切工程零串味；退出时先检查后台活跃任务并触发渲染层快速落盘，再展示结构化分级清理弹窗（勾选=清理），受管媒体库与工程快照永不进入自动清理。

![设置页：硬件加速、模型管理与存储治理状态一目了然](assets/images/settings.jpg)

---

## 系统要求与安装

> 当前版本 **v1.1.0**（Apple Silicon / macOS 12+），完整更新记录见 [Releases](https://github.com/Alansws/KikuSub/releases)。

- **设备**：Apple Silicon（M1 / M2 / M3 / M4 系列）Mac，macOS 12 或更高版本
- **内存**：8 GB 起步即可流畅运行单引擎转写（Anime Whisper 峰值约 6.7 GB，Qwen3-ASR 约 5.1 GB）；开启「双引擎顺序协同」需 12 GB 及以上内存
- **磁盘空间**：建议预留 15 GB（两套主力日语模型合计约 6.6 GB，外加监看代理与导出空间）
- **零前置依赖**：正式安装包已内置音视频处理组件，**无需手动安装 Homebrew 或 ffmpeg**

### 安装步骤

1. 前往 [Releases](https://github.com/Alansws/KikuSub/releases) 下载最新安装包，将 `KikuSub.app` 拖入「应用程序」。
2. **首次打开授权**：应用使用 ad-hoc 自签名，首次打开如遇 macOS 安全提示，请右键应用图标选择「打开」，或在终端执行一次：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. **初始化模型目录**：首次启动向导会引导你选择模型存放目录（支持外置硬盘）并勾选所需语言模型，支持断点续传与国内镜像加速（可通过 `HF_ENDPOINT` 环境变量切换直连 Hugging Face）。

---

## 进阶说明与开发者指南

<details>
<summary><b>可选多语引擎与常用快捷键速查</b></summary>

- **可选引擎**（默认停用，在「设置 → 引擎与模型」按需下载启用）：
  - **FireRedASR2-AED**（约 1.35 GB，含 FireRedPunc 标点恢复）：中文主力引擎，默认搭配 **Qwen3-ForcedAligner-0.6B**（约 1.85 GB，MPS 加速）做毫秒级逐字/词强制对齐，内置中文数字/时刻 ITN 规范化与多线程批解码。
  - **Parakeet-TDT v3**（约 670 MB）：覆盖英语及 25 种欧洲语言，ONNX CPU 运行。
- **高频快捷键**（可在 `⌘K` 面板中全部自定义）：
  - 视图切换：`⌘1`…`⌘8` 四段工作流与工具视图、`⌘9` 个人词库、`⌘0` 风格校准、`⌘,` 偏好设置
  - 播放与精修：`←` / `→` 逐帧、`⌘←` / `⌘→` 逐秒、`1` / `3` 无极调速（`2` 暂停、`⇧2` 归 1×）、`⇧Space` 试听当前句、`Q` / `E` 对齐入出点、`W` 切割、`N` 磁吸对齐、`M` 插入时刻点
  - 效率工具：`⌘F` 查找替换、`⌘⇧L` 批量清理标点（原文/译文/两轨）、`⌘⇧J` 清理句首语气词、`⌘⇧Y` 词库速查、`⌘B` / `⇧⌘B` 校对断点、`⌥⌘U` 标记疑难句、`⌘Z` 50 步统一撤销

</details>

<details>
<summary><b>架构概览、源码运行与打包测试</b></summary>

**仓库结构**

```text
core/       纯 Python 算法内核（无 UI / Web 框架依赖）：VAD、识别、台本强制对齐、断句、提案校验、词库、风格库、存储与导出规划
server/     FastAPI 本地服务层（Electron sidecar）：REST / WebSocket / 媒体流与工作区持久化
desktop/    Electron 主进程 + Svelte 5 渲染层（macOS Native Pro Studio 桌面界面与随包 Agent 技能）
tools/      四层门禁（tier.sh）、无窗口截图回归（shots/）、评测台（eval/）、打包脚本（pack/）与外部 CLI（kikusub/）
assets/     应用图标源、社交预览卡与 README 公开截图
tests/      pytest 回归测试套件（含双端契约夹具与 P0 regression 防线）
```

**开发环境运行**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
brew install ffmpeg                    # 开发态需本机 ffmpeg

cd desktop && npm install && npm run build && npm start
```

> 工程规范、前端设计规范与无窗口自动化验收纪律见 [`AGENTS.md`](AGENTS.md)、[`DESIGN.md`](DESIGN.md) 与 [`CONTRIBUTING.md`](CONTRIBUTING.md)；桌面外壳细节见 [`desktop/README.md`](desktop/README.md)。

**打包为独立 `.app` 与全量门禁**

```bash
bash tools/pack/fetch_ffmpeg.sh        # 首次打包下载随包静态 ffmpeg / ffprobe
bash tools/pack/rebuild.sh             # 构建 sidecar 与渲染层，装配并自签 .app（默认不弹窗）
bash tools/pack/verify_bundled_ffmpeg.sh

source .venv/bin/activate
bash tools/check/tier.sh l0            # 静态守卫（~6s）
bash tools/check/tier.sh l2            # 合并前全量门禁（pytest + ruff + tsc + svelte-check + test:main）
```

</details>

---

## 开源许可

- KikuSub 本体源代码基于 [MIT License](LICENSE) 开源。
- 所涉及的 AI 语音、对齐与声音克隆模型权重遵循各自上游仓库的许可协议，请仅处理你有合法使用权的音视频素材。
- 打包分发的 `.app` 内附带来自 [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 的静态构建 `ffmpeg` / `ffprobe`（FFmpeg 9.1，采用 **GPLv3** 协议）；完整许可文本、来源与 sha256 校验信息随包保存在 `Contents/Resources/bin/`，上游源码见 [ffmpeg.org](https://ffmpeg.org/download.html)。
