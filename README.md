<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>给 Apple Silicon Mac 的离线字幕精校台：双引擎交叉抓错、记忆你的译风，并支持 AI 听原声改同音错字。</strong>
</p>

<p>
  <strong>简体中文</strong> ·
  <a href="README_EN.md">English</a> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=下载最新版" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/离线免费-无需_API_Key-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#真实实测">真实实测</a> ·
  <a href="#核心工作流">核心工作流</a> ·
  <a href="#ai-agent-协同校对">Agent 协作</a> ·
  <a href="#安装与使用">下载安装</a> ·
  <a href="#本地引擎与配置要求">本地引擎</a> ·
  <a href="FAQ.md">常见问题</a>
</p>

<br>

<img src="assets/images/hero-demo.gif" alt="KikuSub 15 秒核心演示：双引擎抓错、三版听音对照、AI 听原声实时修正与撤销" width="100%">

<sub>全程 Apple Silicon 本地推理，音视频不出本机、不按时长收费；内置 <code>ffmpeg</code>，下载即用。完整可视化桌面界面，无需会写代码或配置 API Key。</sub>

</div>

<br>

### 适用场景

- **🎙️ 日语精翻 / 同人音声 / 烤肉与双语 UP 主（核心场景）**：双引擎自动标出词级分歧，省去从头盲听；记住你的译风与人名表；内置 DLsite 11 项规范质检；敏感素材全程不联网、不走云端审核。
- **🤖 AI 效率流创作者（进阶可选）**：可让 Mac 端 Gemini、Claude Code、Codex 直接附着当前窗口，听原声片段改同音错字，每一步实时同步并支持 200 步 `⌘Z` 撤销。
- **📚 看生肉顺手学外语（加分功能）**：无字幕本地视频/播客出轴后，划词自动保留原句与原声切片，支持 SRS 间隔复习和导出 Anki。

<details>
<summary>查看完整核对台界面截图（自动适配浅色 / 深色模式）</summary>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 核对台（自动适配浅色与深色外观）" width="100%">
</picture>

</details>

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

## 核心工作流

### 1. 双引擎交叉抓错与三版听音对照

单引擎出轴最耗时的不是错字多，而是不知道错在哪一句。KikuSub 支持依次运行两套本地引擎，过滤标点噪音，只把真正有词级分歧的行标出来。选中任意字幕即可原地并排试听 **原声 / 当前稿朗读 / 另一引擎朗读**（支持零样本音色克隆），画面里的注释与标题也可通过 Apple Vision OCR 直接提取。

![双引擎复核与三版对照试听](assets/images/dual-view.jpg)

### 2. 译风校准库与专名词表

校对长系列作品或音声时，随手把改好的「原文 / 不理想译文 / 理想译文」存成对照样本，按作品或系列分组。后续翻译会自动带上黄金置顶样本和词偏好，不必反复粘贴长提示词，人称与口癖不跑偏；专名词表自动扫描人名与设定并一键统一。

![风格校准库与黄金置顶样本](assets/images/style.jpg)

### 3. 精准修轴、硬件压制与 DLsite 专项

滚轮微调字幕接缝、`R` 键贴合播放头、逐帧步进与 0.25×–4× 倍速核对；支持 SRT / VTT / ASS / TXT 及 Apple 硬件加速硬/软字幕压制导出；内置 DLsite 11 项规范质检、官方台本强制对齐、人声分离与双声道检测。

![成片预览、硬件压制与导出](assets/images/export.jpg)

<br>

## AI Agent 协同校对

> 全部功能都可在桌面界面内直接完成，不需要命令行或 API Key；另内置免 Key 的「一键复制给网页 AI → 粘贴回填」流程。

如果你本来就在 Mac 上用 **Gemini、Claude Code、Codex 或 Antigravity**，可以在 **偏好设置 → 本机与 Agent** 里一键启用 `kikusub` CLI 与随包技能，让 Agent 直接附着到正在运行的 KikuSub 窗口协同干活：

| 直接听原声捉同音错字 | 隐私素材可完全离线 | 实时同步，随时撤销 |
| :--- | :--- | :--- |
| 接入支持音频输入的多模态 Agent（如 Gemini）时，可按疑难黄旗自动切出原声片段，亲耳听音把同音错字改对并写回。 | 纯文本 Agent 同样可执行双引擎分歧处理、词表统一与翻译；敏感素材开启**敏感模式**后交由本机 LM Studio 离线处理，正文绝不外发。 | Agent 的每一步编辑都会实时刷新到桌面界面与底栏活动时间线，完整进入 **200 步 `⌘Z` 撤销栈**与检查点历史。 |

<br>

**完整实录演示（点击播放）：** 人工标出 2 处疑难黄旗 → Gemini 切原声听音修正 → 右侧桌面界面实时变绿并演示 `⌘Z` 撤销回退

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

<details>
<summary>查看外部 Agent 命令行示例（极客 / 自动化向，普通用户可忽略）</summary>

```bash
# 连接正在运行的 KikuSub 窗口，把重复校对交给外部 Agent
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## 顺手加分项：看生肉学外语与 SRS 复习

如果你平时会下载无字幕的外语视频或播客精听，KikuSub 也能顺手兼顾生词积累：本地出轴后，划词建卡自动保留原句、读音与原声切片；之后在新片里再次遇到同一个词，字幕列表与画面字幕会自动高亮，点一下就能重听原声；内置 SRS 间隔复习，支持导出 Anki 或离线 HTML 复习包。

![个人词库与 SRS 间隔复习](assets/images/lexicon.jpg)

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
| **Anime Whisper** | 日语 | 口语自然连贯，内置幻觉过滤，适合二次元与音声 | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日语 | 逐字强制对齐，时间轴精准，Apple Silicon MPS 加速 | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(按需)* | 中文、20+ 方言、中英混排 | 高精度中文识别，配标点、数字 ITN 与对齐 | ~1.3 GB | ≥ 8 GB |
| **TranscribePsy2-0.6B** *(按需)* | 英语及 25 种欧洲语言 | 基于 Parakeet-TDT v3 升级微调，自动判别语种，原生大小写、标点与词级时间戳 | ~670 MB | ≥ 4 GB |

> 硬件建议：单引擎 8 GB 内存起步，双引擎协同建议 12 GB 及以上内存；磁盘空间按实际勾选的模型预留（单引擎约 4–5 GB，多引擎全装约 10–15 GB）。

<br>

## 更多细节

<details>
<summary>更多界面预览（转写配置、本机引擎与硬件状态）</summary>

<br>

**本地转写与已有台本对齐**：支持单/双引擎、人声分离与官方台本强制对齐

![本地转写与已有台本对齐](assets/images/transcribe.jpg)

**本机硬件加速与引擎总览**：自动检测 Apple Silicon MPS 与各引擎就绪状态

![偏好设置：本机硬件加速与引擎总览](assets/images/settings.jpg)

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
