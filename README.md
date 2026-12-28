<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>面向 Apple Silicon Mac 的开源日语字幕工作台：深度调优的双引擎转写架构，搭配原生 AI Agent 协作，把无字幕影片做成媲美专业字幕的双语成片。</strong>
</p>

<p>
  <a href="https://kikusub.alansws.dpdns.org"><strong>官方网站</strong></a> ·
  <strong>简体中文</strong> ·
  <a href="README_EN.md">English</a> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/离线免费-无需_API_Key-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#为什么不是普通的单引擎-whisper">双引擎架构</a> ·
  <a href="#真实实测">真实实测</a> ·
  <a href="#原生-ai-agent-协作">AI Agent 协作</a> ·
  <a href="#零基础也能从喜欢看的影片学日语">看片学语言</a> ·
  <a href="#面向真实工作流的实用设计">工作流与交付</a> ·
  <a href="#安装与使用">下载安装</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 核对台（自动适配浅色与深色模式）" width="100%">
</picture>

<sub>全程 Apple Silicon 本地转写与对齐，音视频不出本机、不按时长收费；内置 <code>ffmpeg</code>，开箱即用，无需手动调参。</sub>

</div>

<br>

## 为什么不是普通的单引擎 Whisper

很多字幕工具只是套了一层通用 Whisper 模型。实际拿去跑日语影片就会发现：不管换哪个默认版本，单模型直出的字幕往往离“直接能看”差得很远——要么切分边界生硬、漏句错轴，要么在日语大量同音词上反复听岔，而且普通用户根本无从下手调参数。

KikuSub 从一开始就围绕**日语语音的真实难点**重新设计了转写链路，并且把所有参数都预置到开箱即用的状态：

- **针对日语反复迭代的切分策略**：内置经过多轮实测打磨的 **WhisperSeg VAD** 语音切分与默认预设，无需用户手动调试阈值或边距参数，拖入影片即可稳定出轴。
- **双引擎互补架构（Qwen3-ASR + Anime Whisper）**：KikuSub 支持单引擎快速转写，但我们最推荐的方案是同时运行这两套本地引擎。经过大量影片对比测试，**Qwen3-ASR（多模态语言模型底座 + CTC 逐字对齐）** 与 **Anime Whisper（面向日语口语与二次元语音微调的声学模型）** 因为底层架构与训练侧重不同，出错的位置高度互补——一个听岔的同音词或专名，另一个往往能准确接住。

![转写配置：单引擎或双引擎一键并行，开箱即用](assets/images/transcribe.jpg)

两套引擎跑完后，KikuSub 会自动把真正存在词级分歧的条目筛出来，而不是让你在几百条字幕里盲找错字。

![双引擎交叉复核：自动聚焦词级分歧](assets/images/dual-view.jpg)

<br>

## 真实实测

以下是在 **Apple M4 Pro** 上用完整电影 **《言叶之庭》（45 分 52 秒，1080p FLAC 日语原声）** 全本地实跑的记录（零云端接口）：

| 测试项 | 实测耗时 | 相对倍速 | 后端峰值内存 | 结果统计 |
| :--- | :---: | :---: | :---: | :--- |
| **单引擎转写**（Qwen3-ASR + 逐字对齐） | **2 分 58 秒** | ~15.5× 实时 | 2.39 GB | 出轴 524 条 |
| **双引擎交叉复核**（叠加 Anime Whisper 二轨） | **合计 6 分 45 秒** | ~6.8× 实时 | 3.10 GB | 自动跳过 185 条一致项与 **111 处**标点差异，聚焦 **116 处**待核分歧 |

**实跑抓出的真实同音错字案例（已听原声核验）：**

| 时间点 | 单引擎原始错听 | 双引擎 / 听原声修正结果 | 说明 |
| :---: | :--- | :--- | :--- |
| `11:24` | Qwen3：`お前、何事だと思ってんのよ` | `お前、何時だと思ってんのよ` | Anime Whisper 救回同音词（“什么大事” → “几点了”） |
| `30:36` | Qwen3：`最初に君に言った歌の回収歌` | `最初に君に言った歌の返し歌` | Anime Whisper 救回核心词（“回收歌” → 和歌“回歌”） |
| `30:53` | Whisper：`許可書に載ってました` | `教科書に載ってました` | Qwen3 反向救回同音词（“许可证” → “教科书”） |
| `06:09` | Qwen3 `小鼻して` / Whisper `古庭慣れして` | `子離れしてほしいぜ` | 两套引擎同时听岔成不同错词，立刻被标红，听原声一秒改对 |

<br>

## 原生 AI Agent 协作

看到“双引擎出两版字幕”，大多数人的第一反应是：**难道要我自己一条一条肉眼比对吗？**

**不需要。** 这正是 KikuSub 与传统字幕软件最核心的代差——我们从底层为 **AI Agent 协作** 设计了完整的 `kikusub` 命令行工具和随包 **Skill 使用规范**。

你甚至不需要在界面里反复点击按钮。把影片拖进软件后，直接和你的 AI Agent 对话，它读完 KikuSub 的 Skill 规范就会接管整套流程：

1. 自动调用双引擎完成转写，拿到两份互补的日语字幕；
2. 逐段比对两版分歧、修补漏句并整理断句；
3. 遇到同音词或不确定处，自动切出对应原声片段亲自听音核对；
4. 边校对边完成翻译，直接产出风格统一的中日双语字幕，并实时同步到桌面界面。

### 关于不同 AI 模型与客户端的效果说明

为了避免预期落差，这里如实说明不同客户端的实际效果差异：

- **想要做出真正媲美专业字幕的水准**：请使用**原生支持音频输入的多模态模型与客户端**（如 **Gemini**、**Antigravity**，以及支持音频工作流的 **Codex** 等）来调用 `kikusub` CLI。只有模型能真正听到原声，才能在两版引擎都拿不准的同音词、弱音或口语连读上做出准确判断。
- **使用纯文本客户端（如 Claude Code、DeepSeek 等）**：因为模型无法直接听音频，遇到靠上下文也无法唯一确定的同音词时，没法靠耳朵再确认一遍，最终精细度会略逊于支持音频输入的客户端。但依靠双引擎交叉互补、上下文推理与术语约束，产出质量依然远高于市面上普通的单引擎 Whisper 转录，用来日常看片已经足够顺畅。

<details>
<summary>查看 CLI 与 Skill 接入方式</summary>

在 KikuSub **偏好设置 → 本机与 Agent** 中一键启用 `kikusub` CLI 与随包 Skill 文档后，直接告诉你的 Agent 即可，例如：

> “用 KikuSub 的规范，把当前打开的这部片跑双引擎转写，核对完翻成中日双语字幕。”

```bash
# Agent 在后台自动执行的典型链路（用户无需手敲）
kikusub open "/path/to/video.mp4" --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub export-windows --out /tmp/clips --from-time 00:00 --window 50 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## 零基础也能从喜欢看的影片学日语

哪怕你**完全不会日语**，也可以用 KikuSub 处理想看却没有字幕的影片：拖进去交给 AI Agent，就能直接拿到一份质量媲美专业字幕（很多时候甚至比一些粗糙的现成字幕更准确）的双语字幕。

- **双击直接全屏看片**：KikuSub 内置播放引擎，核对台画面双击即可全屏播放，看片不需要来回切外部播放器。
- **边看边顺手积累**：看片时顺手把极少数不满意的译法微调一下，译风偏好会随你的习惯越来越顺手；遇到想记住的生词，直接收进**个人词库卡片**（保留原句、读音与原声切片），不需要枯燥背单词，直接从你喜欢看的影片里自然学语言。

![个人词库：边看片边沉淀原句与原声生词卡](assets/images/lexicon.jpg)

<br>

## 面向真实工作流的实用设计

像 **Aegisub**、**Subtitle Edit**、**Arctime** 这些传统主流字幕软件，在手动波形打轴或特效排版上非常成熟，但在面对几十分钟到几小时的长片精校时，很多高频痛点并没有专门照顾。KikuSub 在这些实际环节做了针对性补齐：

- **校对断点**：长片做不到一口气校完，随手打下一个校对断点，下次重新打开软件立刻回到上次停下的位置，不用翻找时间轴。
- **自定义章节与实时进度统计**：可以按剧情或段落自由划分章节，软件会自动统计每个章节共有多少条字幕、已经翻译了多少条，整体进度一目了然；配合 AI Agent 时，也支持按章节推进。
- **从导入到交付一条龙**：支持导出 SRT / VTT / ASS / TXT 双语或单语字幕，也内置 Apple 硬件加速的硬字幕 / 软字幕压制导出，从原片拖入到成片交付在一个软件里全部完成。

![导出与压制：字幕文件与硬/软字幕成片一站式交付](assets/images/export.jpg)

<br>

## 安装与使用

需要 **macOS 12 及以上（Apple Silicon：M1 / M2 / M3 / M4）**，内置 `ffmpeg`，无外部依赖。

### 方式一：直接下载安装包（推荐）

1. 前往 [Releases 最新版](https://github.com/Alansws/KikuSub/releases/latest) 下载 `.dmg`，打开后将 `KikuSub.app` 拖入「应用程序」。
2. 首次打开若 macOS 提示无法验证开发者，右键应用选择「打开」，或在终端运行一次：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. 首次启动向导会引导选择模型保存目录（支持外置硬盘），**按需勾选你用到的语言引擎即可，无需全部下载**。

### 方式二：Homebrew 安装

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

常见安装与使用问题见 [FAQ.md](FAQ.md)。

<br>

## 本地引擎与配置要求

所有识别与对齐都在本机完成，模型按需下载、支持断点续传与外置硬盘存放。如果只做单引擎日语精校，下载一个模型（约 2.8–3.8 GB）即可开跑。

| 引擎 | 语种 | 特点 | 体积 | 建议内存 |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | 日语 | 日语口语与二次元语音微调，衔接自然 | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日语 | 多模态语言模型 + 逐字强制对齐，汉字与时间轴精准 | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(按需)* | 中文、方言、中英混排 | 高精度中文识别，配标点、数字规范与对齐 | ~1.3 GB | ≥ 8 GB |
| **TranscribePsy2-0.6B** *(按需)* | 英语及 25 种欧洲语言 | 自动判别语种，原生大小写、标点与词级时间戳 | ~670 MB | ≥ 4 GB |

> 硬件建议：单引擎 8 GB 内存起步，双引擎协同建议 12 GB 及以上内存；磁盘空间按实际勾选的模型预留（双日语引擎约 7 GB）。

<br>

<details>
<summary>从源码运行与构建</summary>

```text
core/       Python 算法内核（转写、对齐、质检、导出、词库、风格库）
server/     FastAPI 本地服务层（API、WebSocket、持久化与历史快照）
desktop/    Electron 主进程 + Svelte 5 渲染层 + 随包 Agent 技能
tools/      检查脚本、无窗口截图、打包脚本与 kikusub CLI
tests/      pytest 自动化回归测试
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# 打包与全量检查
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

开发规范见 [`AGENTS.md`](AGENTS.md)、[`DESIGN.md`](DESIGN.md) 与 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

</details>

---

## 开源许可

- 源代码基于 [MIT License](LICENSE) 开源。
- 各语音与对齐模型权重遵循其上游许可协议，请仅处理拥有合法使用权的音视频素材。
- 安装包内置来自 [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 的静态 `ffmpeg` / `ffprobe`（GPLv3），许可与校验文件位于 `Contents/Resources/bin/`，源码见 [ffmpeg.org](https://ffmpeg.org/download.html)。
