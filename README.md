<p align="center">
  <img src="assets/app-icon.png" width="96" alt="KikuSub">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>免费、全本地运行的 macOS 字幕工作台与看生肉学语言工具</strong><br>
  <sub>面向视频创作者、独立字幕制作者、外语学习者与 DLsite 译者 · Apple Silicon 本地推理，内置译风校准库与 Agent CLI</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/badge/Release-v1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0"></a>
  <a href="FAQ.md"><img src="https://img.shields.io/badge/FAQ-常见问题-brightgreen?style=flat-square" alt="FAQ"></a>
  <a href="README_EN.md"><img src="https://img.shields.io/badge/README-English-lightgrey?style=flat-square" alt="English"></a>
</p>

<p align="center">
  <a href="#适用场景">适用场景</a> ·
  <a href="#不懂外语也能做好字幕核对">核对与 Agent</a> ·
  <a href="#译风校准与风格积累">译风校准</a> ·
  <a href="#看生肉顺手学语言">语言学习</a> ·
  <a href="#为-dlsite-译者做的专项优化">DLsite 专项</a> ·
  <a href="#支持语种与本地引擎">支持语种</a> ·
  <a href="#安装">安装</a> ·
  <a href="FAQ.md">常见问题</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 核对台（浅色与深色模式自动适配）">
</picture>

<p align="center">
  <sub>全本地 Apple Silicon 推理，音视频不出本机，不按时长收费，内置 <code>ffmpeg</code>，开箱即用。</sub>
</p>

---

## 适用场景

| 角色 | 常见痛点 | KikuSub 怎么解决 |
| --- | --- | --- |
| **视频 / 播客与独立字幕制作者** | 云端转写按时长收费；外语听不清、机翻生硬、压制字幕折腾参数 | 全本地免费出轴、双引擎交叉纠错、音色克隆听音对照、硬件加速一键压制 |
| **看生肉的语言学习者** | 生肉没字幕；查完生词转头就忘，找不到当初的语境 | 多语种本地出轴；划词建卡自动保留**原句与原声**，再遇实时高亮，点击跳回原处 |
| **DLsite 译者 / 音声本地化作者** | 官方网页工具难用；多轨音声管理混乱；规范细碎容易被打回 | 本地多轨作品集、官方台本直接对齐、内置 **DLsite 11 项规范检查**与一键修轴 |

> 第一次使用？核心流程只需三步：**拖入音视频（`⌘1`）→ 本地出字幕（`⌘2`）→ 核对翻译并导出（`⌘3` / `⌘8`）**。详见 [常见问题与快速上手指南（FAQ）](FAQ.md)。

---

## 不懂外语也能做好字幕核对

不精通目标语言时，做字幕最难的往往不是打字，而是**不知道哪里听错了、哪句翻偏了**。KikuSub 从识别、听音到 AI 协作把这部分工作拆得更直观：

1. **双引擎交叉比对，只看真正有分歧的句子**
   单引擎容易出现同音错字或漏句。KikuSub 支持依次运行两套本地引擎，或对单句重新识别；系统会自动过滤标点差异，只高亮词级分歧，并将漏句、重复、乱码和时间轴异常汇总到质检列表。
2. **看不懂原文，直接听对比**
   选中任意一句，即可并排对比**原片原声 / 当前稿朗读 / 另一引擎朗读**（支持零样本音色克隆），哪个版本更贴近原声一听便知。拿不准时，可以直接输入听到的发音线索，让 AI 结合上下文判断；画面中的标题和文字则通过 Apple Vision OCR 识别。
3. **接入外部 Agent 协同处理，你负责把关**
   内置 `kikusub` 命令行工具与配套 Agent 技能，支持 Claude Code、Codex、Antigravity 等外部 Agent 直接连接正在运行的窗口。Agent 可以按时间段截取音频核对、集中处理你标记的疑难句，或批量润色译文。**所有改动都会实时同步到界面，并进入 200 步 `⌘Z` 撤销栈与历史快照。**
4. **灵活接入 AI，敏感素材可完全离线**
   支持三种接入方式：一键复制给网页端 AI 处理后粘贴回填（免 API Key）、直连 API，或开启**敏感模式**将正文与画面限制在本地，交由本机 LM Studio 离线处理。

![双引擎复核与逐字差异对照](assets/images/dual-view.jpg)

```bash
# 通过 CLI 连接正在运行的 KikuSub 实例
kikusub open "/path/to/voice_track.wav" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

---

## 译风校准与风格积累

很多字幕的问题不在于原文识别不准，而在于译文腔调生硬、前后风格不统一。每次新开对话都重新贴一遍翻译要求，既繁琐也难以稳定。

KikuSub 可以把你的改稿习惯沉淀为本地风格库，持续复用到后续项目：

- **修改即沉淀为范例（风格校准库 `⌘0`）**：在核对台改完译文后，可随手保存为 `原文 / 原始译文 / 理想译文` 对照样本，并按作品或系列分组管理。
- **翻译时按语境动态参考**：后续翻译同类对白时，系统会自动结合置顶范例、高频词汇偏好与本批最相关的历史改法，约束输出语气，不必靠空泛的形容词反复提示。
- **从历史修改中归纳规则**：样本积累到一定数量后，既可以用内置分析提取规律，也可以让 Agent 通过 CLI 整理风格库，总结成可复用的提示词模板。
- **专名词表统一称呼与设定**：自动扫描人名和专有名词，全片一键统一；若词表与当前作品激活的风格偏好冲突，以风格库为准。

![风格校准库：对比三元组与置顶范例](assets/images/style.jpg)

---

## 为 DLsite 译者做的专项优化

针对音声、ASMR、同人游戏和视频本地化场景，补齐了网页端工具普遍欠缺的本地效率功能：

- **内置 DLsite 11 项规范检查**：自动检测 `1.0s–12.0s` 时长、CPS 语速、单行字数、多人对白 `- ` 换行豁免、禁止「以下略 / 同上」等省略占位、非法控制符与标签、译者署名残留、专名不统一及漏翻，支持一键修轴对齐。
- **已有官方台本直接对齐**：拿到台本文件或文本后，选用 DLsite 规范预设即可强制对齐生成时间轴，省去从头听打。
- **多轨作品集管理**：同一部作品的多条音轨归入同一个作品集，自动共享专名词表与风格分组。
- **复杂声场与音声适配**：内置人声分离以减少密集 BGM 造成的误检，支持立体声双声道覆盖检测防止偏耳漏句，并可智能过滤纯喘息与拟声词（保留待核开关）。
- **高效率核对与交付**：支持波形滚轮微调接缝（`R` 键贴合播放头）、逐帧步进、0.25×–4× 无级倍速、IINA 风格全屏；支持 SRT / VTT / ASS / TXT 导出、按章合并或拆分，以及纯音频自动配封面与硬字幕压制（Apple 硬件加速 + Dock 实时进度）。

![预览与成片导出](assets/images/export.jpg)

---

## 看生肉顺手学语言

没有字幕的外语影片、播客或视频，可以先本地生成字幕，再边看边积累生词：

- **划词建卡，自动保留原句和原声**：遇到生词直接划词收录，自动保留当前句上下文、裁剪原片音频片段并补充读音，无需切去外部词典手动复制。
- **再次遇到时自动高亮，点击跳回语境**：只要词库里收过这个词，之后在任意字幕或新影片里再次出现，字幕列表和画面字幕都会实时高亮；悬停查看释义与遇见次数，**点一下直接跳回词卡，重听当初的原句和原声**。
- **轻量化复习与导出**：支持词族整理、内置 SRS 间隔重复闪卡、一键导出 Anki，也可生成零外链的单文件离线 HTML 复习包（支持离线复习进度回导）。个人词库与 AI 翻译完全隔离，不会影响译文生成。

![个人词库](assets/images/lexicon.jpg)

---

## 支持语种与本地引擎

所有识别与对齐均在本地完成，按需下载模型（支持放在外置硬盘并断点续传）：

| 引擎 | 支持语种 | 特点 | 体积 | 建议内存 |
| --- | --- | --- | --- | --- |
| **Anime Whisper** | 日语 | 口语自然连贯，内置幻觉过滤，支持双引擎复核 | 约 2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日语 | 逐字对齐，时间轴精准，Apple Silicon MPS 加速，支持复核 | 约 3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(可选装)* | 中文、20+ 方言、中英混排 | 高精度中文识别，配标点模型、数字 ITN 与 Qwen3 强制对齐 | 约 1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(可选装)* | 英语及 25 种欧洲语言 | 自动判别语种，原生输出大小写、标点与词级时间戳 | 约 670 MB | ≥ 4 GB |

---

## 安装

> 当前版本 **v1.1.0** · 更新日志见 [Releases](https://github.com/Alansws/KikuSub/releases)

| 项目 | 要求 |
| --- | --- |
| **系统** | macOS 12 及以上（Apple Silicon：M1 / M2 / M3 / M4） |
| **内存** | 单引擎 8 GB 起；双引擎协同建议 ≥ 12 GB |
| **磁盘** | 建议预留 10–15 GB（视下载的语言引擎而定，支持外置硬盘） |
| **外部依赖** | 无，安装包已内置 `ffmpeg` / `ffprobe` |

**方式一：下载安装包（推荐）**

1. 前往 [Releases](https://github.com/Alansws/KikuSub/releases) 下载最新版本 `.dmg`，将 `KikuSub.app` 拖入「应用程序」。
2. 首次打开若触发 macOS 安全提示，右键选择「打开」，或在终端执行一次：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```

**方式二：通过 Homebrew 安装**

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

首次启动向导会引导选择模型目录（支持外置硬盘）并按需下载语言引擎；软件内置轻量版本更新提醒，可在「偏好设置 → 环境与诊断」随时检查新版。遇到安装或模型下载问题，请先查看 [常见问题指南（FAQ）](FAQ.md)。

---

## 更多细节

<details>
<summary><b>更多界面预览（转写、双语翻译、引擎与 Agent 设置）</b></summary>

<br>

**本地转写与已有台本对齐**
![转写页](assets/images/transcribe.jpg)

**双语翻译（支持风格校准、改稿入库与网页 AI 免 Key 中转）**
![双语翻译](assets/images/translate-view.jpg)

**偏好设置：转写引擎与本机硬件加速总览**
![偏好设置：转写引擎](assets/images/settings.jpg)

**偏好设置：本机模型与 Agent CLI 一键配置**
![偏好设置：本机与 Agent](assets/images/settings-ai.jpg)

</details>

<details>
<summary><b>常用快捷键（支持在设置中自定义）</b></summary>

- **页面切换**：`⌘1`–`⌘8` 主流程视图、`⌘9` 个人词库、`⌘0` 风格校准库、`⌘,` 偏好设置、`⇧⌘P` 命令面板
- **播控与修轴**：`←` / `→` 逐帧、`⌘←` / `⌘→` 逐秒、`1` / `3` 倍速（`2` 暂停、`⇧2` 还原 1×）、`Q` / `E` 对齐入出点、`R` 缝隙贴播放头、`W` 切割、`M` 时刻点
- **高频工具**：`⌘F` 查找替换、`⌘⇧L` 清理标点、`⌘⇧Y` 词库速查、`⌘B` 校对断点、`⌥⌘U` 疑难黄旗、`⌘Z` 撤销

</details>

<details>
<summary><b>从源码运行与构建</b></summary>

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

- KikuSub 源代码基于 [MIT License](LICENSE) 开源。
- 各语音与对齐模型权重遵循其上游协议，请仅处理你拥有合法使用权的音视频素材。
- 安装包内置来自 [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 的静态 `ffmpeg` / `ffprobe`（**GPLv3**），许可文件与校验信息位于 `Contents/Resources/bin/`，源码见 [ffmpeg.org](https://ffmpeg.org/download.html)。
