<p align="center">
  <img src="assets/app-icon.png" width="96" alt="KikuSub">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>专为日语影视、番剧与音声打造的 macOS 本地字幕工作台</strong><br>
  <sub>识别、对轴、校对、AI 翻译、压制导出，全部在你的 Mac 上完成。</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/Version-1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0">
  <a href="README_EN.md"><img src="https://img.shields.io/badge/README-English-lightgrey?style=flat-square" alt="English"></a>
</p>

![KikuSub 核对台](assets/images/workbench.jpg)

---

## 核心功能

KikuSub 把过去分散在好几个工具里的字幕制作流程收进一个原生桌面应用。音视频不出本机，不按分钟收费，内置 `ffmpeg`，开箱即用。

| | 功能 | 说明 |
| --- | --- | --- |
| **识别** | 多引擎本地转写 | 内置 Anime Whisper 与 Qwen3-ASR，另可选装中文与欧美多语引擎 |
| **对齐** | 已有台本直接打轴 | 导入剧本或官方文本即可生成精确时间轴，免去重复听打 |
| **核对** | 视频波形逐帧精修 | 逐帧步进、磁吸对齐、无极倍速、200 步撤销与里程碑，支持全屏播控 |
| **质检** | 自动查错与双引擎对照 | 自动找出漏句、乱码、复读与时间轴问题，支持两套识别结果并排对比 |
| **AI 辅助** | 润色、重排与翻译 | 改动前先逐行预览再采纳；支持网页复制粘贴、本地模型与直连 API |
| **积累** | 词库、专名与翻译风格 | 个人词库支持原声切片与复习；手改译文沉淀为风格示范，越翻越顺手 |
| **交付** | 字幕与成片一键导出 | 实时字幕叠字预览、章节合并或拆分、硬件加速压制、Dock 进度条 |
| **自动化** | 命令行与 Agent 托管 | 可连接 Claude Code 等外部工具自动处理，支持本地离线隐私模式 |

---

## 界面与流程

**导入与转写** → **核对与校对** → **AI 润色与翻译** → **导出成片**

### 1. 本地转写与台本对齐

![转写页](assets/images/transcribe.jpg)

- 支持只转写选中片段、中途取消自动保存已识别内容。
- 默认开启人声分离辅助切分，减少密集 BGM 下的误检和提前亮轴。
- 针对左右声道分离的立体声素材，自动检查双耳覆盖并补漏。
- 内存 ≥ 12 GB 时可一次顺序运行双引擎，主稿核对、副稿对照。

---

### 2. 逐帧核对、深色模式与双引擎复核

![深色核对台](assets/images/workbench-dark.jpg)

- **浅色 / 深色双外观**，另有 4 套配色、多种字幕预览样式预设与黑体 / 明朝字体可独立切换，核对时支持词库词条实时高亮。
- **高效剪辑操作**：逐帧步进、切割、多句合并重拆、对齐入出点、5 档预设 / 0.25×–4× 无极倍速与 IINA 手感全屏播放。
- **自动质检**：集中列出声学空档、乱码/复读、过短过长、阅读速度超标、重叠与专名不统一，支持一键贴齐。
- **实用小工具**：单句声音克隆朗读对比、Apple Vision 画面文字识别、疑难句三态协同与备注浮层、单句音频导出。

![双引擎复核](assets/images/dual-view.jpg)

- 并排比较两套识别结果，自动忽略标点差异，只高亮真正不同的词汇。
- 不确定怎么听时，输入你的听感线索即可让 AI 结合上下文帮你判断。

---

### 3. AI 润色、重排与双语翻译

![AI 润色](assets/images/polish-view.jpg)

所有 AI 修改都先展示对照预览，确认后才写入，随时可一步撤销：

- **锁轴润色（`⌘5`）**：不改条数和时间码，只打磨文字与标点。
- **重排断句（`⌘6`）**：重新切分句长与时间轴。
- **双语翻译（`⌘7`）**：写入独立译文轨，原文不动；支持只补译空白行。

![双语翻译](assets/images/translate-view.jpg)

- **三种用法任选**：无需 API Key 即可一键复制给网页 AI 再粘回；隐私素材可连本机 LM Studio / Ollama；也可直连 API，随时中断并保留已完成部分。

---

### 4. 预览与导出

![导出页](assets/images/export.jpg)

- 画面实时叠字预览，直接在波形上拖选导出区间。
- 多选章节可合并成单个视频，也可一键按章拆分成多个文件。
- 支持硬字幕烧录、软字幕封装、无损仅封装，以及纯音频自动继承封面图输出高清视频；内置 6 套字幕样式预设（界面与命令行同步支持）。
- 支持画质优先 / 码率优先调节、Apple 硬件加速与 Dock 图标实时进度和剩余时间。

---

## 个人词库与风格库

![个人词库](assets/images/lexicon.jpg)

- **个人词库（`⌘9`）**：收录生词时自动生成罗马音并截取原片音频，支持词族整理、间隔复习、推送 Anki，以及导出单文件离线 HTML 复习包。词库仅用于学习，不会改动字幕或发送给 AI。

![风格校准库](assets/images/style.jpg)

- **风格校准库（`⌘0`）**：保存「原文 / AI 初译 / 你的译文」对照样例，按分组管理；下次翻译时自动引用相关示例，也可以提炼成可复用的提示词模板。

---

## 偏好设置与外部工具

![偏好设置：转写引擎](assets/images/settings.jpg)

- 双栏偏好设置窗口（`⌘,`），支持搜索设置项，直观查看硬件加速、磁盘占用与各引擎表现。
- 工程自动保存，切换工程互不干扰；退出时可选清理临时缓存，不会误删原片。

![偏好设置：本机与 Agent](assets/images/settings-ai.jpg)

- 在 **本机与 Agent** 页一键安装命令行工具 `kikusub` 与配套技能，让 Antigravity、Claude Code、Codex 等工具直接协助处理字幕；Agent 动态抽屉支持一键回退至任意历史里程碑。
- 开启敏感模式后强制离线脱敏，配合本机 LM Studio 使用。

---

## 安装

> 当前版本 **v1.1.0** · 完整更新说明见 [Releases](https://github.com/Alansws/KikuSub/releases)

| 项目 | 要求 |
| --- | --- |
| **系统** | macOS 12 及以上（Apple Silicon：M1 / M2 / M3 / M4） |
| **内存** | 单引擎建议 8 GB 起；双引擎协同需 ≥ 12 GB |
| **磁盘** | 建议预留 15 GB（含日语双模型与缓存） |
| **依赖** | 无需安装 Homebrew 或 ffmpeg，安装包已内置 |

1. 从 [Releases](https://github.com/Alansws/KikuSub/releases) 下载最新版本，将 `KikuSub.app` 拖入「应用程序」。
2. 若首次打开提示安全限制，右键应用选择「打开」，或在终端执行一次：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. 首次启动向导会引导选择模型目录（支持外置硬盘）并按需下载模型，支持断点续传。

---

## 开发者指南

<details>
<summary><b>可选引擎与常用快捷键</b></summary>

- **可选引擎**（在「偏好设置 → 转写引擎」按需下载）：
  - **FireRedASR2-AED**（约 1.35 GB）：中文识别，搭配 Qwen3-ForcedAligner（约 1.85 GB）提供精确时间轴。
  - **Parakeet-TDT v3**（约 670 MB）：英语及 25 种欧洲语言。
- **常用快捷键**（支持自定义）：
  - 切换页面：`⌘1`–`⌘8`、`⌘9` 个人词库、`⌘0` 风格校准库、`⌘,` 偏好设置、`⇧⌘P` 命令面板
  - 播放编辑：`←`/`→` 逐帧、`⌘←`/`⌘→` 逐秒、`1`/`3` 倍速（`2` 暂停、`⇧2` 还原 1×）、`Q`/`E` 对齐入出点、`W` 切割、`M` 插入时刻点
  - 常用工具：`⌘F` 查找替换、`⌘⇧L` 清理标点、`⌘⇧Y` 词库速查、`⌘B` 校对断点、`⌥⌘U` 疑难标记、`⌘Z` 撤销

</details>

<details>
<summary><b>目录结构、源码运行与构建</b></summary>

```text
core/       Python 算法内核（识别、对齐、质检、导出、词库、风格库）
server/     FastAPI 本地服务层（API、WebSocket、持久化与快照）
desktop/    Electron 主进程 + Svelte 5 前端界面 + 随包技能
tools/      检查脚本、无窗口截图、打包脚本与 kikusub CLI
assets/     图标、社交预览与 README 截图
tests/      pytest 自动化测试
```

```bash
# 开发环境运行
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# 打包与测试
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

开发规范见 [`AGENTS.md`](AGENTS.md)、[`DESIGN.md`](DESIGN.md)、[`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`desktop/README.md`](desktop/README.md)。

</details>

---

## 开源许可

- KikuSub 源代码基于 [MIT License](LICENSE) 开源。
- 语音与对齐模型权重遵循各自上游协议，请仅处理你有合法使用权的素材。
- 安装包内附带来自 [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 的静态 `ffmpeg` / `ffprobe`（**GPLv3**），完整许可与校验信息位于 `Contents/Resources/bin/`，源码见 [ffmpeg.org](https://ffmpeg.org/download.html)。
