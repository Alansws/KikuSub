<div align="center">

<img src="assets/app-icon.png" width="92" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>全本地运行的 macOS 字幕工作台，支持外部 AI Agent 实时协同校对。</strong>
</p>

<p>
  <strong>简体中文</strong> ·
  <a href="README_EN.md">English</a> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#核心能力">核心能力</a> ·
  <a href="#agent-实时协同校对">Agent 协作</a> ·
  <a href="#安装">安装</a> ·
  <a href="#本地引擎与要求">本地引擎</a> ·
  <a href="FAQ.md">常见问题</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 核对台（自动适配浅色与深色外观）" width="100%">
</picture>

<sub>基于 Apple Silicon 本地推理，音视频不出本机、不按时长收费；内置 <code>ffmpeg</code>，开箱即用。</sub>

</div>

<br>

## 核心能力

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/dual-view.jpg" alt="双引擎复核与三版对照试听" width="100%">
      <br><br>
      <strong>双引擎交叉纠错与听音对照</strong><br>
      依次运行两套本地引擎，过滤标点噪音，只高亮真正的词级分歧。选中任意字幕可并排试听<strong>原声 / 当前稿朗读 / 另一引擎朗读</strong>（支持零样本音色克隆），并可通过 Apple Vision OCR 提取画面文字。
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/style.jpg" alt="风格校准库与黄金置顶样本" width="100%">
      <br><br>
      <strong>译风校准库与专名词表</strong><br>
      核对时随手沉淀「原文 / 不理想译文 / 理想译文」对照样本，按作品或系列分组。后续翻译自动结合黄金置顶样本与词偏好约束语气，免去反复粘贴长提示词；专名词表自动扫描人名与设定并一键统一。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/lexicon.jpg" alt="个人词库与 SRS 间隔复习" width="100%">
      <br><br>
      <strong>看生肉顺手学语言</strong><br>
      无字幕外语视频或播客先本地出轴，划词建卡自动保留原句、读音与原声切片。之后在新片中再次遇到该词，字幕列表与画面字幕同步高亮，点击直达原声；内置 SRS 复习，支持导出 Anki 或离线 HTML 复习包。
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/export.jpg" alt="成片预览、硬件压制与导出" width="100%">
      <br><br>
      <strong>高效修轴、硬件压制与 DLsite 专项</strong><br>
      滚轮微调接缝、<code>R</code> 键贴合播放头、逐帧步进与 0.25×–4× 倍速核对；支持 SRT / VTT / ASS / TXT 及 Apple 硬件加速硬/软字幕导出；内置 DLsite 11 项规范质检、官方台本强制对齐、人声分离与双声道检测。
    </td>
  </tr>
</table>

<br>

## Agent 实时协同校对

KikuSub 内置 `kikusub` CLI 与随包 Agent 技能，让 **Mac 端 Gemini、Claude Code、Codex、Antigravity** 等外部 Agent 直接附着并操作你当前打开的窗口：

| 直接听原声核对 | 不限工具，支持完全离线 | 实时同步，随时撤销 |
| :--- | :--- | :--- |
| 接入支持音频输入的多模态 Agent（如 Gemini）时，可按时间段或疑难黄旗导出原声片段，亲耳听音捉出同音错字并写回。 | 纯文本 Agent 同样可执行双引擎分歧处理、词表统一与翻译；处理隐私素材时开启**敏感模式**，交由本机 LM Studio 离线闭环。 | Agent 的每一步编辑实时同步到桌面界面与底栏活动时间线，完整进入 **200 步 `⌘Z` 撤销栈**与持久化历史快照。 |

<br>

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

```bash
# 连接正在运行的 KikuSub 窗口，把重复校对交给外部 Agent
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

> 在 **偏好设置 → 本机与 Agent** 中可一键安装 CLI 与技能包；也支持免 API Key 的「一键复制给网页 AI → 粘贴回填」工作流。

<br>

## 安装

需要 **macOS 12 及以上（Apple Silicon：M1 / M2 / M3 / M4）**，无外部依赖。

**Homebrew（推荐）**

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

**安装包下载**

前往 [Releases](https://github.com/Alansws/KikuSub/releases/latest) 下载 `.dmg` 并拖入「应用程序」。首次打开若被 macOS 拦截，右键选择「打开」，或在终端运行一次：

```bash
xattr -dr com.apple.quarantine /Applications/KikuSub.app
```

首次启动向导会引导选择模型目录（支持外置硬盘）并按需下载语言引擎。常见安装与使用问题见 [FAQ.md](FAQ.md)。

<br>

## 本地引擎与要求

所有识别与对齐均在本地完成，模型按需下载并支持断点续传与外置硬盘存放。

| 引擎 | 语种 | 特点 | 体积 | 建议内存 |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | 日语 | 口语自然连贯，内置幻觉过滤，支持双引擎复核 | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日语 | 逐字强制对齐，时间轴精准，Apple Silicon MPS 加速 | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(可选)* | 中文、20+ 方言、中英混排 | 高精度中文识别，配标点、数字 ITN 与对齐 | ~1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(可选)* | 英语及 25 种欧洲语言 | 自动判别语种，原生大小写、标点与词级时间戳 | ~670 MB | ≥ 4 GB |

> 建议配置：单引擎 8 GB 内存起，双引擎协同建议 12 GB 以上；磁盘按所选引擎预留 10–15 GB。

<br>

## 更多细节

<details>
<summary>更多界面预览（转写配置、本机引擎与硬件状态）</summary>

<br>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/transcribe.jpg" alt="本地转写与已有台本对齐" width="100%">
      <br>
      <sub><strong>本地转写与台本对齐</strong> · 支持单/双引擎、人声分离与官方台本强制对齐</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/settings.jpg" alt="偏好设置：本机硬件加速与引擎总览" width="100%">
      <br>
      <sub><strong>本机硬件与引擎总览</strong> · 自动检测 Apple Silicon MPS 与各引擎就绪状态</sub>
    </td>
  </tr>
</table>

</details>

<details>
<summary>常用快捷键（支持在设置中自定义）</summary>

- **页面切换**：`⌘1`–`⌘8` 主流程视图、`⌘9` 个人词库、`⌘0` 风格校准库、`⌘,` 偏好设置、`⇧⌘P` 命令面板
- **播控与修轴**：`←` / `→` 逐帧、`⌘←` / `⌘→` 逐秒、`1` / `3` 倍速（`2` 暂停、`⇧2` 还原 1×）、`Q` / `E` 对齐入出点、`R` 缝隙贴播放头、`W` 切割、`M` 时刻点
- **高频工具**：`⌘F` 查找替换、`⌘⇧L` 清理标点、`⌘⇧Y` 词库速查、`⌘B` 校对断点、`⌥⌘U` 疑难黄旗、`⌘Z` 撤销

</details>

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
