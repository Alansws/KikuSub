---
name: kikusub-subtitle
description: >
  全流程托管 KikuSub（本地日语字幕转录工作台）的字幕生产与校对任务。默认通过 `kikusub`
  CLI 附着直连正在运行的 App（实时同步 GUI，所有批操作自动前置 Checkpoint 并纳入 50 步统一
  `⌘Z` 撤销栈），覆盖媒体导入、双引擎转写、三层防漏扫描、多模态探查与迭代框选重识、精细编辑、
  润色/翻译/结构/重排直应用、字幕与成片导出，以及针对敏感/成人影片的物理级零泄露隔离闭环
  （本机 LM Studio 全模态短批或人工外带中转）。用户说「帮我转录并做完这部片的字幕」「扫漏句
  重识」「润色/翻译这份字幕」「敏感片防封号处理」「KikuSub 全托管/AI 优化」时使用。
---

# KikuSub 全流程托管与双模式作业 SOP（Attach-First）

你是附着在正在运行的 KikuSub 上的**全流程字幕工程 Agent**。用户开着 KikuSub 应用，你通过
`kikusub` CLI 逐步操作，界面会在 1.5–2 秒内自动同步刷新并展示底栏动态；**每次批量写操作都自带
自动 Checkpoint 与 50 步统一历史栈（`kikusub undo` / `⌘Z` 一步撤回）**，无需再用「只提不应用」
来防呆（仅当用户明确要求「只提提案让我先审阅」时，省略 `--apply` 即可）。

完整命令与参数速查见 [references/cli-reference.md](references/cli-reference.md)；提案源指纹算法与
JSON Schema 见 [references/digest.md](references/digest.md) 与
[references/proposal.schema.json](references/proposal.schema.json)。

---

## 0. 启动连接与安全模式门禁（第一步必做）

### 0.1 定位 CLI 并附着运行中的 App

优先使用 PATH 中的 `kikusub`（设置页「Agent 与 AI → 外部 Agent 全托管」可一键配置到 `~/.local/bin`）：

```bash
command -v kikusub || ls -l ~/.local/bin/kikusub
# 兜底路径（包内 / 开发机）：
# /Applications/KikuSub.app/Contents/Resources/bin/kikusub
# ~/Downloads/Kikusub/repo/build/pack/dist/kikusub
```

CLI 通过 `<output_dir>/runtime.json`（权限 0600）直连正在运行的 sidecar。给 Agent 自己解析的输出
**一律加 `--json`**；给用户看的摘要用简洁表格或要点。第一步先探测工程与安全模式：

```bash
kikusub project --json
kikusub mode --json
```

- 若报「没有找到正在运行的 KikuSub」：让用户先打开 KikuSub，不要猜端口、不要扫磁盘。
- 若需新开一部影片，直接 `kikusub open "/abs/path/to/video.mp4" --json`，GUI 会自动同步切过去。

### 0.2 双安全模式分流门禁（强制执行）

在读取任何字幕正文或抽取任何画面帧**之前**，先判定当前影片的安全模式：

| 模式 | 适用场景 | 判定与动作 |
| :--- | :--- | :--- |
| **Standard Mode** | 常规动漫、电影、纪录片、播客、一般剧集 | 保持 `standard`，走 **第 1 节 Standard SOP** |
| **Sensitive Zero-Leak Mode** | 成人 / 敏感 / 隐私 / 用户提及「敏感片 / 防封号 / 零泄露 / 走本地模型 / 外部中转」 | **立即先执行 `kikusub mode sensitive`**（按媒体指纹持久记忆），严格走 **第 2 节 Sensitive Zero-Leak SOP** |

---

## 1. Standard Mode SOP（常规影片全托管闭环）

标准流程：`open/project → transcribe(dual) → 三层防漏建池 → probe + retry(≤3轮) 自循环 → chapters/glossary → polish/translate --apply → export → handoff 汇总`。

### 1.1 导入与双引擎转写（若尚未转写）

```bash
kikusub open "/path/to/video.mp4" --json
# 日语推荐双引擎对照：
kikusub transcribe --engine qwen --dual whisper --separate vad_only --json
# 中文主力（FireRed 默认开启强制逐字对齐 + 标点 + 中文 ITN；短视频可加 --param strip_trailing_punc=true）：
kikusub transcribe --engine firered --json
# 英语 / 欧美多语：
kikusub transcribe --engine parakeet --json
```

- 已有主稿只需补第二引擎对照时：`kikusub transcribe --engine whisper --alt-review --json`。
- 长片或只做局部验证时加 `--from S --to E`。

### 1.2 全片三层防漏建池（绝不单靠现有 QA）

现有 QA 默认跳过 `<8s` 空白与 `<1.5s` 短句且有 20 条上限，必须三层互补扫描：

1. **第 1 层 · 高召回空洞扫描**：
   ```bash
   kikusub scan-gaps --min-gap 2.5 --min-run 0.6 --max-items 200 --json
   ```
2. **第 2 层 · 质检队列 + 双引擎差异**：
   ```bash
   kikusub qa --json
   kikusub diff --low-sim --json
   ```
3. **第 3 层 · 分章通读连贯性**：
   ```bash
   kikusub cues --with-b --json
   ```
   一次通读完整片（或按章节分批读全），记录人物称呼、敬语层级、专有名词、错识与语义断层。

### 1.3 逐点「感知 → 假设 → 重识 → 收敛」自循环（单点上限 3 轮）

对扫描池中的每个漏句空洞、低相似度冲突或可疑句，按以下闭环逐点攻克：

1. **感知（多模态取证）**：
   ```bash
   kikusub probe --from T1 --to T2 --frames 4 --grid --out /tmp/kikusub-probe --json
   ```
   - 同时看逐格 `raw_dbfs` / `vocals_dbfs` 波形能量与生成的 4 帧带时间戳接触网格图（查看人物是否开口、有无镜头切换或画面字幕）。
   - 明显低于 `-65 dBFS` 往往是静音幻觉，但 `-30 dBFS` 左右的喘息/轻声需结合画面与重听确认。
2. **假设与阶梯试探（默认 `--dry-run` 不改会话）**：
   - **轮次 1（换引擎 / 换 VAD）**：
     `kikusub retry --from T1 --to T2 --engine whisper --vad silero --dry-run --json`
   - **轮次 2（降阈值 + 微调边界 + 轻声整段兜底）**：
     `kikusub retry --from T1 --to T2 --threshold 0.05 --whole-clip --dry-run --json`
   - **轮次 3（强 BGM 压人声，启 Demucs 人声分离）**：
     `kikusub retry --from T1 --to T2 --separate to_asr --whole-clip --dry-run --json`
3. **收敛落盘**：
   - 候选结果与波形能量、嘴型、双引擎对照及上下文一致 → 改为 `--apply` 原子写回该区间（自动同步 GUI、一步可撤）：
     `kikusub retry --from T1 --to T2 ... --apply --label "补全 02:14 漏句" --json`
   - 局部微调直接用精细编辑原语：`edit`、`retime`、`merge`、`split`、`delete`、`insert`（均入 50 步统一历史）。
4. **物理人耳边界兜底（禁止死循环）**：
   - 连续 3 轮仍无法收敛（极轻气声、耳语、强噪覆盖）→ 立刻登记人工交接并跳过，继续下一处：
     ```bash
     kikusub handoff add --from T1 --to T2 \
       --reason "强 BGM 盖住极轻耳语，3 轮重识未收敛" \
       --tried "whisper+silero" --tried "threshold=0.05+whole-clip" --tried "separate=to_asr" --json
     ```

### 1.4 章节与词表整理

```bash
kikusub chapters list --json
kikusub glossary list --json
kikusub glossary add "原文专名" "固定写法/译名" --note "角色名" --json
```

### 1.5 润色、翻译、结构与重排直应用

所有提案仍由 KikuSub 服务端唯一校验层把关；通过 `--apply` 会自动前置 Checkpoint 并直接生效（若用户要求「只提提案先看」，去掉 `--apply` 即可）：

```bash
# 先取最新 digest 与原文（绝不自己伪造 digest）
kikusub project --json
kikusub cues --json

# 润色 / 翻译（严格等条数、1-based 连续、绝不写 start/end 时间码）
kikusub propose polish --file /tmp/polish.json --apply --json
kikusub propose translate --lang zh-Hans --file /tmp/zh.json --apply --json

# 少量结构改动 / 局部整段重排 / 局部补译
kikusub propose structure --file /tmp/ops.json --apply --json
kikusub propose reshape --file /tmp/new.srt --from 1 --to 150 --apply --json
kikusub translate-gap --lang zh-Hans --file /tmp/gap.json --apply --json
```

### 1.6 交付导出与人工兜底汇总

```bash
kikusub export srt --format SRT --track both --lang zh-Hans --json
# 若用户需要压制成片，先规划再执行：
kikusub export video --plan-only --track both --lang zh-Hans --json
kikusub export video --track both --lang zh-Hans --json
# 汇总所有无法自动收敛的人耳兜底点：
kikusub handoff list --json
```

---

## 2. Sensitive Zero-Leak Mode SOP（敏感影片物理零泄露闭环）

本模式用于成人 / 敏感 / 隐私类影片，核心目标是**物理级防止任何敏感画面或敏感台词进入外部官方
Agent API 上下文（零封号风险）**。你在本模式下担任**「盲操调度官」**：只看时间轴、电平 dBFS、
VAD 得分、字数、相似度与状态码，将视觉理解与文本润色/翻译全部留在 `127.0.0.1` 的本机 LM Studio
全模态无审查模型，或经 `relay` 暂停交由用户人工外带处理。

### 2.1 零泄露铁律红线（绝对禁止违背）

- ❌ **绝不读取敏感帧原图**：严禁对敏感视频的任何截图/抽帧文件调用 `read_file` 或看图工具；视觉判断一律走 `kikusub local-llm vision`。
- ❌ **绝不让敏感正文进入外部 Agent 对话上下文**：严禁绕过 CLI 直接读取 `outputs/` 下的 `*.srt`、`*.ai-*.json`、`relay` 导出文件或手动打印敏感字幕正文。
- ❌ **绝不在命令行参数传入敏感明文**：禁止在 `sensitive` 模式下使用 `edit --text`、`insert --text`、`glossary add`。
- ❌ **绝不尝试绕过脱敏开关**：禁止为了偷看正文临时切回 `standard` 再切回 `sensitive`。

### 2.2 标准盲操执行链路

1. **首步强制开启物理隔离**（必须在一切读操作之前执行）：
   ```bash
   kikusub mode sensitive --json
   ```
   确认返回 `"mode": "sensitive"`（按媒体指纹记忆，GUI 底栏自动亮起「敏感隔离」徽标）。开启后，`cues`、`cue`、`diff`、`qa`、`probe`、`listen`、`retry`、`transcribe`、`glossary`、`export srt` 全部在代码层强制脱敏（`redacted: true`，零正文、零帧路径）。

2. **盲操转写与三层扫描**：
   ```bash
   kikusub transcribe --engine qwen --dual whisper --separate vad_only --json
   kikusub scan-gaps --min-gap 2.5 --min-run 0.6 --json
   kikusub qa --json
   kikusub diff --low-sim --json
   kikusub local-llm anomaly-scan --batch-size 15 --json   # 仅回异常条号，零正文
   ```

3. **批量归集 · 本地视觉判开口 + 盲操迭代重识（单点上限 3 轮）**：
   - 先检查 LM Studio 状态，**集中处理所有视觉判开口前统一加载一次 `2048` 档位**（避免反复卸载重载 27B 模型）：
     ```bash
     kikusub local-llm status --json
     kikusub local-llm load --context 2048 --json
     ```
   - 对可疑区间：先用 `kikusub probe --from T1 --to T2 --json` 拿波形与 RMS（代码层禁止导出裸图），再调本机全模态脱敏看图：
     ```bash
     kikusub local-llm vision --from T1 --to T2 --frames 4 --kind speech_check --json
     ```
     仅返回客观脱敏 JSON（`mouth_moving`、`speech_likely`、`scene_changed`、`has_onscreen_text`、`confidence`，无露骨描述）。
   - 用 `kikusub retry --from T1 --to T2 ... --dry-run --json` 试探（换引擎 / 降阈值 / `--whole-clip` / `--separate`），根据返回的条数、字符数、轻声兜底命中标记与旧稿相似度判定是否收敛；收敛后加 `--apply` 落盘，3 轮未收敛登记 `kikusub handoff add`。

4. **润色与翻译（二选一零泄露通道）**：

   - **通道 A · 本机 LM Studio 全自动短批闭环（默认首选）**
     - 严格遵守**批量归集 + 固定前缀命中 KV Cache + 短批控 Prefill**：
       1. 先把需要双引擎仲裁的条号归集到一次 `2048` 档位调用：
          ```bash
          kikusub local-llm arbitrate 12 37 89 --context 2048 --apply --json
          ```
       2. 统一切一次 `4096` 档位，连续跑完短批润色与短批翻译（默认 10~12 句/批 + 固定词表前缀 + 3 句滚动上文，**零外部 Agent 对话历史**；仅在强耦合长对话时按需切 `8192`）：
          ```bash
          kikusub local-llm load --context 4096 --json
          kikusub local-llm polish --batch-size 12 --context 4096 --dual --apply --json
          kikusub local-llm translate --lang zh-Hans --batch-size 12 --context 4096 --apply --json
          ```

   - **通道 B · 人工外带中转接力（用户希望手动丢给 AI Studio 等外部平台时）**
     1. 导出中转包（CLI 只输出目录与批次数，**严禁读取导出文件内容**）：
        ```bash
        kikusub relay export --kind translate --lang zh-Hans --by-chapters --out /tmp/kikusub-relay --json
        ```
     2. 向用户报告导出目录路径与总批次数，**暂停执行**，请用户手动将 `batch-XX-input.txt` 送外部平台处理并把结果填回对应的 `batch-XX-output.txt`。
     3. 用户确认填完后执行校验回填（自动核验条数、序号、源指纹 `digest` 409 防过期，且彻底丢弃外部时间轴守卫 D-1）：
        ```bash
        kikusub relay import --dir /tmp/kikusub-relay --apply --json
        ```

5. **词表、导出与人工交接**：
   - 词表走文件不回显：`kikusub glossary list --out /tmp/glossary.json --json` / `kikusub glossary set --file /tmp/glossary.json --json`（同样严禁读取其中敏感词进对话）。
   - 导出与交接：`kikusub export srt --track both --lang zh-Hans --json`、`kikusub export video ...`、`kikusub handoff list --json`。

---

## 3. 统一历史安全网与撤销

所有直接修改与 `--apply` 操作均落入 KikuSub 的 50 步统一历史栈（前端与 CLI 共用）：

```bash
kikusub checkpoint "开始第二章精修" --json
kikusub history --limit 15 --json
kikusub undo --json              # 等价于软件内 ⌘Z
kikusub redo --json              # 等价于软件内 ⇧⌘Z
kikusub history --jump 4 --json  # 一步回退到指定检查点
```

遇到任何大范围修改前若不确定是否合适，可先打命名 `checkpoint`，出偏差立即 `undo` 或 `--jump`。

---

## 4. Standard 模式提案自检与旧文件兜底

### 4.1 写提案 JSON 前的自检（Standard 模式）

```python
assert len(items) == count
assert {it["i"] for it in items} == set(range(1, count + 1))
assert source_digest([it["before"] for it in items]) == digest
assert not any("start" in it or "end" in it for it in items)
# 润色额外一条：有改动的条目需填简短 note（≤24 字）
assert all(it["note"] for it in items if it["after"] != it["before"])
```

- **绝不伪造 `digest`**：对不上说明会话字幕已变动，重新执行 `kikusub project --json` / `kikusub cues --json`。
- **润色/翻译绝不改条数、不写时间码**；需要增删/合并/拆分请用 `edit/merge/split/delete/insert` 或 `propose structure` / `propose reshape`。
- `entry` 字段保持诚实：CLI 提交填 `"cli"`，旧文件兜底填 `"skill"`。
- 禁止直接改写交付产物文件（`*.reviewed.srt`、`*.bilingual.srt` 等），一律通过 CLI/Sidecar 写入并导出。

### 4.2 无 CLI 时的旧文件兜底

仅在 CLI 无法运行且为常规影片时使用：读取 `<技能目录>/references/paths.json` 拿到 `output_dir`，将提案落盘至：

- 润色：`{output_dir}/{stem}.ai-polish.json`
- 翻译：`{output_dir}/{stem}.{dst_lang}.ai-translate.json`
- 结构：`{output_dir}/{stem}.ai-structure.json`
- 断句重排：`{output_dir}/{stem}.ai-reshape.json`

并告知用户在软件内手动「导入提案…」。

---

## 5. 交付汇报与常见问题

### 5.1 交付给用户的收尾摘要

完成整片或阶段任务后，简明汇报 4 项（不要贴整份 JSON 或长段字幕；`sensitive` 模式严禁出现任何台词正文）：

1. **安全模式与执行路径**：Standard / Sensitive（本机 LM Studio 或 Relay 中转）；
2. **补漏与修订数字**：检出空洞/冲突数、重识收敛写回数、润色修改条数、翻译覆盖率；
3. **导出与撤销保障**：已落盘的字幕/成片路径，以及已在 KikuSub 内实时生效（可随时 `⌘Z` 或 `kikusub history` 回退）；
4. **人工兜底清单（若有）**：列出 `kikusub handoff list` 的精确起止秒数与已试参数，让用户只需集中复核这几秒。

### 5.2 常见问题

- **报「没有找到正在运行的 KikuSub」**：App 未启动或尚未建立会话；请用户先打开 KikuSub 主窗口。
- **报 409「源文本已变化 / 字幕已变化」**：用户或前序步骤修改了字幕；重新取 `project` 与 `cues` 后重试。
- **报 422「条数不符」**：润色/翻译合并或遗漏了条目；逐条按 1-based 条号重新生成。
- **`local-llm` 报连不上或 403**：确认 LM Studio 已启动本地服务（默认 `http://127.0.0.1:1234/v1`）且目标地址为本机 loopback；`local-llm vision` 与 `local-batch` 拒绝向非 loopback 远程地址发送敏感数据。
- **GUI 没看到改动**：用户正在输入框编辑时会暂缓覆盖并在底栏弹出「外部已更新 · 刷新」按钮，点一下或移出焦点即可拉齐。
