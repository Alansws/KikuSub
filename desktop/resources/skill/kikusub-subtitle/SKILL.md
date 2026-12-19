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

完整命令、参数与脱敏 JSON 字段速查见 [references/cli-reference.md](references/cli-reference.md)；提案源指纹算法与
JSON Schema 见 [references/digest.md](references/digest.md) 与
[references/proposal.schema.json](references/proposal.schema.json)。

---

## 0. 启动连接、通用防呆与安全模式门禁（第一步必做）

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
- 若需新开一部影片，执行 `kikusub open "/abs/path/to/video.mp4" --json`，GUI 会自动同步切过去；**若当前工程已绑定同片原片且已有章节/草稿，不要覆盖切去 `web_proxies/*_preview.mp4` 代理文件**。

### 0.2 通用执行防呆纪律（所有模型必须遵守）

1. **绝不依赖阅读 KikuSub 源码**：用户电脑上通常只有打包好的 `KikuSub.app`，没有源码目录；所有命令参数与返回字段均以本 Skill 和 `references/cli-reference.md` 为准（不确定时用 `kikusub <cmd> --help`）。
2. **时间参数原生支持 `MM:SS` / `HH:MM:SS`**：所有 `--from`、`--to`、`--start`、`--end`、`--at` 均直接接受 `00:10.656`、`14:05.930`、`01:02:03` 或秒数，无需手动换算。
3. **macOS 环境兼容**：macOS 默认无 GNU `timeout` 命令，**禁止给命令套 `timeout`**，长任务超时一律用 CLI 自带 `--timeout` 参数。
4. **严守用户指定范围与目标（章节任务首步强制锁定作用域）**：
   - 用户只让做某一章（如「只处理章节二」）时，**开工第一步立刻锁定会话级作用域**：
     ```bash
     kikusub chapters list --json                     # 直接读 start_tc/end_tc/range_tc 与 cue_from/cue_to，绝不自己换算总秒数
     kikusub scope set --chapter "章节二" --json      # 锁定后 scan-gaps/qa/diff/cues/local-llm/handoff 自动聚焦本章
     ```
   - 后续 `transcribe / scan-gaps / qa / diff / local-llm / handoff / export` 全程显式带 `--chapter "章节二"`（或由 `active_scope` 自动聚焦）；若会话已有前序章节字幕，转写用 `--apply replace_range`；交付前用 `kikusub handoff list --chapter "章节二" --json` 汇报**本章独有**交接清单（严禁把前序章节的旧交接混进来）。
   - 用户只要求「转录 / 校对」而未提及翻译时，完成转写、补漏与润色后即可交付，**不要擅自启动整段翻译**（在结尾询问是否需要翻译即可）。
5. **严禁多路 `sleep` 后台轮询**：
   - 长任务（转写 / 压制导出）一律直接同步运行 `kikusub transcribe ...`（stderr 会实时输出段进度、速率与预计剩余 ETA），或用 `kikusub transcribe ... --async --json` 提交后**单路**执行 `kikusub job wait <job_id> --json` / `kikusub job status --json`；
   - **绝对禁止**并发创建多个 `sleep 120 / 240 / 600 ...` 后台作业轮询同一任务。
6. **诚实记录试探步骤（严禁虚报）**：
   - 登记 `kikusub handoff add` 或撰写最终交付汇报时，**只允许写实际执行过的引擎、参数与步骤**；若未实际调用过 `local-llm vision` 或未跑过 `--separate to_asr`，严禁在 `tried_attempts` 或汇报中声称已执行（服务端会自动留痕并校核真实试探记录）。
7. **给用户看的所有时间一律用 `MM:SS`（超 1 小时用完整两位小时 `HH:MM:SS`）**：
   - **严禁向用户汇报原始总秒数（如 `588.614–592.494`）**，所有返回时间区间的 CLI 命令已直接提供 `start_tc` / `end_tc` / `range_tc`，直接引用即可；
   - **严禁将超过 1 小时的时间码 `02:21:48` 截掉秒段简写成 `2:21`**（否则在视觉上与全片第 2 分 21 秒完全混淆）！写 `--label` 与最终交付汇报时必须完整保留 `HH:MM:SS`（或 `HH:MM:SS–HH:MM:SS`），详见 §5.1。

### 0.3 双安全模式分流门禁（强制执行）

在读取任何字幕正文或抽取任何画面帧**之前**，先判定当前影片的安全模式：

| 模式 | 适用场景 | 判定与动作 |
| :--- | :--- | :--- |
| **Standard Mode** | 常规动漫、电影、纪录片、播客、一般剧集 | 保持 `standard`，走 **第 1 节 Standard SOP** |
| **Sensitive Zero-Leak Mode** | 成人 / 敏感 / 隐私 / 用户提及「敏感片 / 防封号 / 零泄露 / 走本地模型 / 外部中转」 | **立即先执行 `kikusub mode sensitive --json`**（按媒体指纹持久记忆），严格走 **第 2 节 Sensitive Zero-Leak SOP** |

---

## 1. Standard Mode SOP（常规影片全托管闭环）

标准流程：`open/project → transcribe(dual) → 轻量质检(qa adopt --skip-noisy) + 声道优先纠错(rescue --engine whisper) → 按需精修(polish/translate) → clean-punct --apply → clean-fillers --apply → export → handoff 汇总`。
跨片积累的听写纠错与语块走 `kikusub lexicon`（与本片专名词表 `glossary` 是两回事，见 §1.4）。

### 1.1 导入与双引擎转写（若尚未转写）

```bash
kikusub open "/path/to/video.mp4" --json
# 若只做指定章节，先锁定作用域再按章转写：
kikusub scope set --chapter "<章名>" --json
# 日语推荐双引擎对照（双引擎均默认 WhisperSeg 切分，默认关闭 Demucs；仅极强 BGM 盖人声时才显式加 --separate vad_only）：
kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
# 整片首次转写（会话为空）：
kikusub transcribe --engine qwen --dual whisper --json
# 中文主力（FireRed 默认开启强制逐字对齐 + 标点 + 中文 ITN；短视频可加 --param strip_trailing_punc=true）：
kikusub transcribe --engine firered --json
# 英语 / 欧美多语：
kikusub transcribe --engine parakeet --json
```

- 已有主稿只需补第二引擎对照时：`kikusub transcribe --engine whisper --alt-review --json`。
- 长任务如需异步提交：`kikusub transcribe ... --async --json` 后单路等待 `kikusub job wait <job_id> --json`（严禁开多路 `sleep`）。

### 1.2 全片三层防漏建池（绝不单靠现有 QA）

现有 QA 默认跳过 `<8s` 空白与 `<1.5s` 短句且有 20 条上限，必须三层互补扫描：

1. **第 1 层 · 高召回空洞扫描**：
   ```bash
   kikusub scan-gaps --min-gap 2.5 --min-run 0.6 --max-items 200 --json
   ```
2. **第 2 层 · 质检队列 + 双引擎差异**：
   ```bash
   kikusub qa --json
   kikusub diff --low-sim --limit 300 --json
   ```
3. **第 3 层 · 分章通读连贯性**：
   ```bash
   kikusub cues --with-b --json
   ```
   一次通读完整片（或按章节分批读全），记录人物称呼、敬语层级、专有名词、错识与语义断层。

### 1.3 主动巡检、视听取证与定向补漏（单点上限 2 轮，绝不死循环）

拿到初稿后，不要只做机械空洞扫描——要像人类译者一样，**结合 `scan-gaps`、`qa`、`diff --low-sim` 与通读 `cues --with-b`，主动发现两类问题**：
- **物理空档**：较长时间没有字幕，但电平显示可能有人声或画面文字；
- **语义/逻辑跳脱**：相邻两句虽然时间间隔不大，但上下文突然断档、答非所问、明显缺了一句或人称/动作对不上。

对所有疑似漏句与严重分歧区间，按「**先听再看 → 定向重听 → 物理不可解才进兜底清单**」收口；**禁止对纯静音/纯音效长空档盲跑低阈值抠噪音**，也不要默认跑 Demucs `--separate to_asr`：

1. **轻量采纳 + 框选视听取证（先听后看）**：
   - 先运行 `kikusub qa adopt --skip-noisy --json` 零成本收割副稿干净漏句；
   - 对疑似漏句或逻辑跳脱的时间区间，框选区间导出音频切片与时间戳网格帧图：
     ```bash
     kikusub probe --from T1 --to T2 --frames 4 --grid --audio --out /tmp/kikusub-probe --json
     ```
     - 先看电平与音频：明显低于 `-65 dBFS` 往往是纯静音；若音频含糊、不确定说话人/动作/背景或怀疑是画面文字，**主动查看 `probe` 导出的时间戳网格帧图**（标准模式可直接看图），结合画面上下文再判断是否真有台词。
     - 若静音空档里存在有效画面提示卡/标题卡/硬字幕（或 `local-llm vision` 返回 `has_onscreen_text: true` 且 `ocr_recommended: true`），在补漏冻结前顺带跑一步：
       ```bash
       kikusub local-llm vision-ocr --from T1 --to T2 --apply --json
       ```
       默认保留干净纯文本（可选 `--prefix "【画面】"`），自动避让已有口语字幕、保持译文轨索引对齐且单步可撤；成功入轨后无需登记人耳交接，若返回 `inserted: 0`（确认仅水印/杂字）且无开口则直接跳过。
2. **常规影片首选 · 定向换引擎重听 `retry`（默认 `--dry-run` 不改会话；严禁对 `>12s` 长空档盲跑 `--whole-clip`）**：
   - 常规日语/中英文影片的疑似漏句或误识段，优先切另一引擎重听：
     ```bash
     kikusub retry --from T1 --to T2 --engine whisper --vad silero --whole-clip --dry-run --json
     ```
     （若主稿是 Whisper 则换 `--engine qwen`）；确认文本干净、上下文逻辑接得上后再加 `--apply --reject-noisy --label "补全 02:14 漏句"` 原子写回。
   - **长空档两步法铁律（`large_gaps` 必遵）**：后端 `--whole-clip` 整段直识上限为 **12 秒**（超过 **20 秒**连低阈值 VAD 兜底都会跳过）。遇到 `>12s` 长空档，**严禁直接整段跑 `retry --whole-clip`**；必须先 `kikusub probe` 看能量分布定位有声小段，再只对 **≤12s** 的有声窗跑 `retry --whole-clip`（双声道直接走下方 `rescue`）。
   - **`--separate to_asr`（Demucs）已移出默认轮次**：仅当明确存在「极强 BGM / 伴奏音乐覆盖人声」且确实需要时才手动尝试。
   - 局部微调直接用精细编辑原语：`edit`、`retime`、`merge`、`split`、`delete`、`insert`（均入 50 步统一历史）。
3. **双声道 / ASMR 强制前置门禁 · 4 候选分声道急救 `rescue`**：
   - 先看 `kikusub project --json` 的 `media.audio_channels`：只要 **`audio_channels >= 2`（双声道/立体声/ASMR/同人音声）**，遇到以下三类情况**必须优先跑 `kikusub rescue`**，严禁仅靠混合单声道 `retry` 判空或直接交接人耳：
     1. `diff --low-sim` 或通读发现的糊段、双耳重叠说话、字面不通的疑似乱码；
     2. 角色名、称呼、关键名词听不稳或疑似漏识别第二位说话人；
     3. **任何准备调用 `kikusub handoff add` 登记人耳交接的区间**（`rescue` 是 `handoff add` 的强制前置门禁）。
   ```bash
   # 只读拆 L / R / M_lvl / M 四轨重听，优先切 AnimeWhisper（不改会话）
   kikusub rescue --from T1 --to T2 --engine whisper --json
   # 确认某条候选清楚后原子采纳写回（一步入 50 步统一历史，⌘Z / undo 可撤）
   kikusub rescue --from T1 --to T2 --engine whisper --adopt R --label "声道急救 R" --json
   ```
   > 绝不按音量大小自动盲选声道（双耳场景中音量更小的一侧往往才是干净人声）；若 `whisper` 某句仍不稳，可对照再试 `--engine qwen`。
   > **严禁盲信捞回文本**：`rescue` / `retry` 捞回来的句子必须与前后文核对语义合理性——若出现与剧情毫不相干的离谱同音幻觉（例如把普通动作听成“窃贼”`盗みのくせに`），绝不可直接采纳硬翻，应复听或记入 `handoff`。
   > **长片 `rescue` 防上下文遗忘铁律**：字幕 > 150 条或片长 > 20 分钟时，严禁把全片几十上百次 `rescue` 攒在上下文里留到最后才写；必须按章节或每 **100–150 条**做「本段 `rescue` → 立刻切片 `propose polish --apply`」闭环滑窗。单批内若连续跑 `rescue` 超过 **10 次**，须先将已确认纠错写入 `/tmp/kikusub-rescue-notes-<stem>.md` 或先落盘一批 `polish`，严禁依赖上下文跨越压缩记忆。
   > **`large_gaps` 紧窗铁律**：遇到长空档，禁止直接按 12s 上限盲切 `rescue`（易卷入舔耳水声导致 R 轨漂移）；须先 `kikusub probe` 定位具体有声峰，再按 **3–6 秒紧窗**跑 `rescue`。
4. **物理人耳边界兜底（最后一道防线）**：
   - 经过「听音频 + 看画面 + 换引擎/分声道重听（双声道必须先跑 `rescue`）」（最多 2 轮）后仍物理不可收敛（极轻气声、耳语、强噪彻底覆盖）→ 立刻登记人工交接清单并跳过，继续下一处（双声道务必在 `--tried` 中记录 `rescue`）：
     ```bash
     kikusub handoff add --from T1 --to T2 \
       --reason "复听与看图后仍无法听清，需人耳确认" \
       --tried "probe(audio+frames)" --tried "rescue(whisper L/R)" --json
     ```

### 1.4 章节与词表整理（润色前先锁全片角色名与专名）

通读 `cues --with-b` 时，先盘点全片所有出场角色名与高频专名（多人/双耳音声特别注意核对是否漏掉第二位角色名）；拿不准的称呼先用 `kikusub rescue` 拆声道听实，再登记进 `glossary`：

```bash
kikusub chapters list --json
kikusub glossary list --json
kikusub glossary add "规范原文" "固定译名" --alias "错写1" --alias "错写2" --note "角色名" --json
```
> 若仅录入错写纠错或规范原文为**纯汉字**（如 `美咲`），务必使用可重复的 `--alias` 显式挂到规范名下（例如 `kikusub glossary add "美咲" "美咲" --alias "みさき" --alias "美沙紀" --note "角色名" --json`），避免纯汉字目标被误建为独立词条。

**两个词表不是一回事，别混**：`glossary` 是「本片专名必须严格统一」（按媒体指纹隔离、
上限 200 条、是法条）；个人词库是「我的语言知识」（跨片、长期、可搜、含例句，是**提示**
不是法条），走 `kikusub lexicon`：

```bash
# 收录一张卡（假名留空会自动用罗马音补：gingin → ぎんぎん）
kikusub lexicon add --term ギンギン --romaji gingin --meaning "硬邦邦的" \
  --wrong "kingking,キンキン" --example "変態ちんぽ　ギンギンしてる" \
  --source "DASS-657 01:23:41" --json
# 按假名 / 罗马音 / 错写 / 释义任一路径都能翻到同一张卡
kikusub lexicon search gingin --json
kikusub lexicon search "ギンギン" --json
# 看当前区间会命中哪些卡（只认 term 与 wrong_forms，给提示词 / Agent 用）
kikusub lexicon match --chapter "<章名>" --json
# 导出整份词库到本地文件（这是唯一的读出口，响应里只有路径与条数）
kikusub lexicon export --out /tmp/lexicon.json --json
```

> **`search` 与 `match` 是两个口径**：`search` 是人翻找（多字段子串、长尾）；
> `match` 只认 `term` 与 `wrong_forms`（最短长度 ≥2、ASCII 词边界、Top 30 固定排序），
> 因为它喂给提示词，注入错一条就是污染。**别把释义写进 `--tier` 能删的词表**——
> 个人词库从不做自动全局替换，只做「提示 + 一键采纳」。

### 1.5 原文润色、句首清理、提示词对齐翻译与长片分批防爆协议

所有提案仍由 KikuSub 服务端唯一校验层把关；通过 `--apply` 会自动前置 Checkpoint 并直接生效（若用户要求「只提提案先看」，去掉 `--apply` 即可）。

**核心铁律（润色与翻译前必做）**：
1. **绝不凭空脑补风格**：开始润色或翻译前，必须通过 `kikusub prompts render` 拉取用户在软件中**当前选中的提示词模板**（如 `翻译 V1 / 翻译 V2`），该命令会自动拼入本片术语表（`glossary`）与当前启用的翻译风格记忆库（`style`）示例；
2. **专名落盘硬门禁**：若本片存在明确角色名或高频专名且 `kikusub glossary list` 为空，**必须**在 `prompts render` 前先调用 `kikusub glossary add` 写入人名卡（含错写别名 `--alias` 与固定译名），严禁仅在脑内统一而不落盘；
3. **绝不对长片一把梭**：字幕超过 **150 条**（常见 500–2,000 条影片）时，严禁把全片塞进单轮上下文一次性输出（极易截断、漏条或后半段遗忘提示词），必须按章节或每 **100–150 条**滑窗分批，**每批重新渲染提示词、带上前 5–10 条衔接上下文、译完立刻分段落盘**；
4. **猎杀同音离谱错字 + 严禁硬翻 ASR 乱码 + 译中回修原文**：润色阶段专门排查字面不通的同音误识（如把 `頭真っ白` 听成 `お腹も白`、把 `無能` 听成 `胸の`、短句截断）；**严禁把明显不通的 ASR 乱码硬译成中文**，遇到可疑怪句必须先跑 `rescue` / `retry` 核实或记入 `handoff`。**翻译阶段若靠上下文识破了原文听写错字，必须顺手用 `kikusub edit <index> --text "..."` 回修日语原文后再落译文**，绝不允许双语字幕里出现“译文猜对了、原文还留着错字”；
5. **`clean-fillers` 必须在「润色后、翻译前」执行**：句首气声清理只改原文，放到翻译前既避免把废话气声带进翻译，也能保证翻译与导出后 `stale == 0`；整条纯重复呼吸（如 `すーすー` / `すぅ`）受「绝不产出空条」与词边界保护，不属于句首剥离对象，按需 `delete` 或保留即可，**禁止重复多次调用 `clean-fillers`**；
6. **译前重锚提示词 + 提交前标点/禁词自检**：分批翻译时每批均重新执行 `kikusub prompts render --kind translate` 锚定当前选中提示词，每批提交前对照提示词规则自检标点（省略号、问号/感叹号）、人称称呼与禁词，防止后半段风格漂移。

**分段提案最小 JSON 契约（一次通过，零 422/409）**：
- `source.range` 写 `{"from": N, "to": M}`（1-based 闭区间），`source.count` 为该段条数（`M - N + 1`），`source.digest` 为该切片 `items[].before` 的 `sha256`（即 `"\n".join(texts)` 的 hex，或整片时直接用 `kikusub project --json` 的 `digest`）；`items[].i` 使用**全局 1-based 条号** `N..M`：
```json
{
  "version": 1,
  "kind": "translate",
  "src_lang": "ja",
  "dst_lang": "zh-Hans",
  "source": {"count": 120, "digest": "<该切片sha256>", "range": {"from": 1, "to": 120}},
  "items": [{"i": 1, "before": "原文", "after": "译文"}]
}
```
（润色提案将 `"kind"` 改为 `"polish"` 并省略 `"dst_lang"`。）

```bash
# 0) 先确认最新 digest、当前选中的提示词与风格记忆分组（绝不自己伪造 digest）
kikusub project --json
kikusub prompts list --json
kikusub style status --json

# 1) 原文润色（非敏感模式全实力：底线是全篇通顺、零逻辑跳脱、无明显同音/人名/敬语误识）
#    ≤150 条可整片渲染；>150 条按 100–150 条或章节分段渲染 + 分段提交
kikusub prompts render --kind polish --mode dual --from 1 --to 150 --json
kikusub propose polish --file /tmp/polish_001_150.json --apply --json

# 2) 翻译前先清一次句首无实义气声（只删 あっ / あー / んっ 等，时间码一条不动；放到翻译前保证零 stale）
kikusub clean-fillers --dry-run --json
kikusub clean-fillers --apply --json

# 3) 翻译（严格按软件当前选中的翻译提示词执行，例如 翻译 V1 / 翻译 V2）
#    - 短片/单章（≤150 条）：一次渲染 + 一次直应用
kikusub prompts render --kind translate --lang zh-Hans --json
kikusub propose translate --lang zh-Hans --file /tmp/zh.json --apply --json

#    - 中长片（>150 条，如 500–2,000 条）：按章节或每 100–150 条滑窗分批，逐批重新锚定当前选中提示词并立刻落盘
#      （参考前 5–10 条已译句保连贯；若发现原文仍有听写错字，先 kikusub edit 回修原文再写译文）
kikusub prompts render --kind translate --lang zh-Hans --from 1 --to 120 --json
kikusub propose translate --lang zh-Hans --file /tmp/zh_001_120.json --apply --json
kikusub prompts render --kind translate --lang zh-Hans --from 121 --to 240 --json
kikusub propose translate --lang zh-Hans --file /tmp/zh_121_240.json --apply --json

#    - 长片省 Agent 上下文备选（已配置云端/本机 OpenAI 兼容模型时，交由 KikuSub 后端分块翻译器执行）：
#      KIKUSUB_AI_KEY="sk-..." kikusub ai run --kind translate --lang zh-Hans --chunk-cues 120 --json

# 4) 少量结构改动 / 局部整段重排 / 局部补译
kikusub propose structure --file /tmp/ops.json --apply --json
kikusub propose reshape --file /tmp/new.srt --from 1 --to 150 --apply --json
kikusub translate-gap --lang zh-Hans --file /tmp/gap.json --apply --json
```

### 1.6 标点收尾、交付导出与人工兜底汇总

```bash
# 导出前固定执行一次双轨标点收尾（默认 --pause half 单半角空格对齐官方 SRT，且保证译文 stale == 0；若未翻译改 --tracks source；整片省略 --chapter）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
# 可选收尾时间轴与专名/漏翻/单行过长自检（音声/DLsite 目标换 --preset dlsite；支持 --chapter 与作用域继承）：
kikusub qa timeline --preset standard --json
# 若检出 overlap 或 gap，可一键 0ms 贴齐（单步入统一历史栈，⌘Z / undo 可撤）：
kikusub qa timeline --align --json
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
本地模型，或经 `relay` 暂停交由用户人工外带处理。

### 2.1 零泄露铁律红线（绝对禁止违背）

- ❌ **绝不读取敏感帧原图**：严禁对敏感视频的任何截图/抽帧文件调用 `read_file` 或看图工具；视觉判断一律走 `kikusub local-llm vision`。
- ❌ **绝不让敏感正文进入外部 Agent 对话上下文**：严禁绕过 CLI 直接读取或打印 `outputs/` 下的 `*.srt`、`*.ai-*.json`、`relay` 导出文件、参考字幕正文，以及 **`outputs/local_llm_traces/` 下的任何留痕文件**（`local_llm_traces/` 仅供用户本人在本地双击 `index.html` 审计查看）。
- ❌ **绝不在命令行参数传入敏感明文**：禁止在 `sensitive` 模式下使用 `edit --text`、`insert --text`、`glossary add`。
- ❌ **绝不尝试绕过脱敏开关**：禁止为了偷看正文临时切回 `standard` 再切回 `sensitive`。

### 2.2 本地大模型调用与收敛防呆红线（防止重复跑、二轮返工与不可取消）

- **严格单向阶段门禁（先冻结补漏，再进精修，绝不回头整段返工）**：
  1. 在进入 `local-llm polish` / `translate` **之前**，必须一次性核查完 `scan-gaps` 返回的 `items`、**`large_gaps`**（≥15s 长空档）与 **`only_b_clusters`**（第二轨独有台词簇），把所有需要补漏的区间一次补齐并冻结字幕条数；
  2. 一旦开始润色或翻译，若后续确需零星增补条目，**严禁重跑全量 `polish`/`translate`**，必须改用增量参数：`kikusub local-llm polish --indices ... --apply`、`kikusub local-llm translate --lang zh-Hans --only-missing --only-stale --apply`（先看 `kikusub status --json` 的 `workspace.translations` 核对 `missing`/`stale` 计数）。
- **禁止对重型命令做 `| head`/`| tail` 截断导致重跑**：`local-llm` 任何命令加 `--out /tmp/result.json` 保存完整 JSON 再解析，**严禁为了看顶部字段而重复调用 `anomaly-scan` 或 `polish`**。
- **直接带 `--apply`，严禁空跑全量再重跑**：`local-llm polish / translate` 全程自动前置 Checkpoint（可 `kikusub undo` 一步撤回），**必须直接加 `--apply`**；若用户中途要求停止，**立即执行 `kikusub local-llm cancel --json`**（服务端会在当前批完成后安全停下并自动保存已完成批次进度，**严禁只杀 CLI 或翻源码/sleep 干等**）。
- **严禁后台 `nohup` 盲起或并发启动 `local-llm`**：服务端已加单槽互斥锁，并发调用会报 `409`；单批运行期间 `kikusub status --json` 的 `active_job` / `active_local_batch` 会实时展示当前批进度，不要误判挂掉并重复启动！
- **单档位精简调用，禁止反复重载模型**：统一通过 `kikusub local-llm load` 管理档位（每次调用本地模型前 KikuSub 会自动卸载空闲的 ASR 引擎释放显存）；默认 SOP 已移除 `arbitrate` 与 `structure`，仅当确实需要按需精修（`polish --dual` / `translate`）时切一次 `4096` 档位跑完即可，绝不在 `2048` 与 `4096` 之间来回重载 27B 模型。

### 2.3 标准盲操执行链路（严格按序执行）

1. **首步强制开启物理隔离**（必须在一切读操作之前执行）：
   ```bash
   kikusub mode sensitive --json
   ```
   确认返回 `"mode": "sensitive"`（按媒体指纹记忆，GUI 底栏自动亮起「敏感隔离」徽标）。开启后，`cues`、`cue`、`diff`、`qa`、`probe`、`listen`、`rescue`、`retry`、`transcribe`、`clean-punct`、`clean-fillers`、`fillers`、`glossary`、`lexicon`、`export srt` 全部在代码层强制脱敏（`redacted: true`，零正文、零帧路径）。

2. **盲操锁定作用域、转写与声学/双引擎扫描**：
   ```bash
   # 分章任务首步必做：先看章节时间码并锁定作用域
   kikusub chapters list --json
   kikusub scope set --chapter "<章名>" --json
   # 双引擎默认均用 WhisperSeg 切分，不默认开 Demucs（仅极端 BGM 盖人声时才显式加 --separate vad_only）
   kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
   kikusub scan-gaps --chapter "<章名>" --min-gap 2.5 --min-run 0.6 --max-items 200 --json
   kikusub qa --chapter "<章名>" --json
   kikusub diff --chapter "<章名>" --low-sim --limit 300 --json
   ```

3. **探测本机 LM Studio 状态与视觉能力（关键分流）**：
   ```bash
   kikusub local-llm status --json
   ```
   - 若 `available: false`：提示用户先启动 LM Studio 本地服务（`http://127.0.0.1:1234`），或改走下方「通道 B · 人工外带中转」。
   - 检查返回的 **`vision` 字段**：
     - **`vision: true`（支持视觉）**：执行一次 `kikusub local-llm load --context 2048 --json`，对空洞/可疑区间结合 `probe` 波形与 `kikusub local-llm vision --from T1 --to T2 --frames 4 --kind speech_check --json` 判断是否开口。
       - **画面文字按需顺带提取（物理零泄露闭环）**：当 `local-llm vision` 返回 `has_onscreen_text: true` 且 `speech_likely: false`（`ocr_recommended: true`）时，在冻结补漏前**顺带执行一步**：
         ```bash
         kikusub local-llm vision-ocr --from T1 --to T2 --apply --json
         ```
         本机 Sidecar ↔ 本机 LM Studio 闭环完成多段定位、1280px 高清单帧 OCR 与安全入轨（不覆盖已有**非空**口语、保持译文保序、单步可撤，敏感模式响应严格零正文，仅返时间段/类别/字数/置信度）。背景持续运动的实拍镜头走 `mode=vision_timeline`：Apple Vision 逐帧识别后按文本相似度切段，30s 内 5 张卡会得到 5 条各自的时间码（误差 ≤0.25s），不再压成一整条。`--max-calls 0`（默认）按文字卡数自动分配调用；返回 `vlm_verified: false` 表示本机模型未参与（Apple Vision 多帧共识兜底），此时仍需人工抽查汉字。若 `inserted > 0`，无需再把纯提示卡/标题卡写进「待人耳听音」队列，改在交付摘要中单列「自动提取画面文字 N 条（时间段）」（且会顺着后续 `clean-punct` / `translate` 一并收口）；若 `inserted == 0`（确认是台标水印/无有效文字）且无开口，直接判定静音过场跳过。
     - **`vision: false`（当前模型不支持视觉 / 缺 `mmproj`）**：**跳过所有 `local-llm vision` 调用（不要反复试错）**，走标准声学降级路径：仅凭 `probe` 波形 `raw_dbfs`/`vocals_dbfs` + `scan-gaps` VAD 峰值 + `diff` 双引擎对照来驱动重识，并在最终交付报告中向用户说明「本机模型未启用视觉头，视觉通道已跳过」。

4. **盲操补漏与声道优先急救（原生 `qa adopt` + `rescue --engine whisper` 优先，禁盲扫长纯音效）**：
   - **第一步：先用原生 `qa adopt` 零成本收割 Whisper 副稿干净补漏（绝不要绕过 `qa adopt` 去手写几十次 `retry`）**：
     ```bash
     kikusub qa adopt --chapter "<章名>" --skip-noisy --json
     ```
     分章 `replace_range` 转写已自动区间合并 QA 队列且不再脱离；服务端会在本地用 `retry_quality` 逐条筛查待核 `ensemble`（B 轨独有）条目，仅采纳 `clean` 台词并自动做邻居边界避让写回，同时把纯拟声/复读标为 `not-speech`、联动更新右侧质检列表（全程零正文泄露、一步 `⌘Z` 可撤回）。
   - **第二步：声道优先处理低相似度/糊段与真实高可信漏句**：
     - 对双引擎严重分歧（`diff --low-sim` 极低相似度片段）或声学确认有人声的立体声/双耳区间，**首选 4 候选分声道急救**：
       ```bash
       kikusub rescue --from T1 --to T2 --engine whisper --json
       ```
       敏感模式下强制脱敏（`redacted: true`，仅返回各轨 `id / label / cue_count / char_count / quality`）；若某轨清晰且 `quality.flag == "clean"`（可按需告知用户在软件内打开同一选区的「音频急救」候选条试听/一键切 AnimeWhisper 采纳，或明确指定 `--adopt <ID>` 走本地回环原子写回）。
     - **禁止对长纯音效/舔耳 `large_gaps` 盲跑 `--threshold 0.05` 抠噪音**；仅对有明确人声证据的常规单声道漏句做定向 `retry --engine whisper --vad silero --whole-clip --dry-run --json`，确认 `quality_flag == "clean"` 后改 `--apply --reject-noisy` 写回；**默认移除 `--separate to_asr`（Demucs）轮次**，仅在极强 BGM 覆盖人声时作为手动选项。
   - **第三步：诚实登记人耳交接 + 同步 QA 队列 + 冻结补漏**：
     - 仍未收敛的片段汇总成 UTF-8 JSON 数组文件再用 `kikusub handoff add --file /tmp/handoffs.json --json` 一次性批量登记（**`tried` 必须如实填写实际跑过的步骤，绝不编造未执行的参数或视觉调用**）；
     - 执行 `kikusub qa sync --chapter "<章名>" --json` 清理已覆盖的过期待核项，**至此冻结补漏**。

5. **按需精修（默认瘦身：已砍默认 `arbitrate` 与 `structure`，`polish --dual` 降为按需）**：

   > **消融实证瘦身规则（严禁无脑空转）**：
   > - ❌ **默认不再执行 `local-llm arbitrate`**：耗时最长、与 `polish --dual` 高度重叠，且在双引擎俱糊的耳语/舔耳段高概率触发严重脑补幻觉；仅保留在 `cli-reference.md` 作为用户显式指定单句时的按需工具。
   > - ❌ **默认不再执行 `local-llm structure`**：常规转写零精度收益且可能硬拼碎句；仅当用户明确要求合并碎句，或 `kikusub structure-check --chapter "<章名>" --json` 检出大量重复/极短碎片时才按需执行。
   > - 🟡 **`local-llm polish --dual` 降级为按需精修**：核心价值在「**清晰段同音/汉字纠错**」。若用户只要求快速出高质量初稿，或音轨含大量双耳/糊段，完成双引擎转写 + 必要区间 `rescue` + 收尾清理即可直接交付，**不要在双轨俱糊段强行跑全量本地润色**。

   - **通道 A · 本机 LM Studio 按需短批精修（统一 `4096` 档位，无需来回重载模型）**
     ```bash
     kikusub local-llm load --context 4096 --json
     # (a) 仅在清晰段需要同音/汉字精修时按需执行（限定本章，服务端有 409 跨章防误覆护栏）
     kikusub local-llm polish --chapter "<章名>" --batch-size 12 --context 4096 --dual --apply --out /tmp/kikusub-polish.json --label "本地短批润色" --json
     # (b) 仅当用户明确要求翻译时执行：默认加 --chapter 与 --only-missing --only-stale，严禁覆盖前序已完成译文（裸跑全量会被服务端 409 硬拦截）
     kikusub local-llm translate --chapter "<章名>" --lang zh-Hans --only-missing --only-stale --batch-size 12 --context 4096 --apply --out /tmp/kikusub-translate.json --label "本地短批翻译" --json
     ```
     > **避免冗余**：若已准备执行 `polish --dual`，无需再前置跑全量 `anomaly-scan`；`anomaly-scan` 仅用于「先快速体检再 `polish --from-anomalies --apply` 精准局部精修」的轻量路径（结果自动缓存于会话，绝不重复跑）。
     > **中断与增量**：用户喊停时立刻 `kikusub local-llm cancel --json`（自动保留已完成批次）；后续补译只跑 `kikusub local-llm translate --lang zh-Hans --only-missing --only-stale --apply --json`。

   - **通道 B · 人工外带中转接力（用户希望手动丢给外部平台或本机无 LM Studio 时）**
     1. 导出中转包（CLI 只输出目录与批次数，**严禁读取导出文件内容**）：
        ```bash
        kikusub relay export --kind translate --lang zh-Hans --by-chapters --out /tmp/kikusub-relay --json
        ```
     2. 向用户报告导出目录路径与总批次数，**暂停执行**，请用户手动将 `batch-XX-input.txt` 送外部平台处理并把结果填回对应的 `batch-XX-output.txt`。
     3. 用户确认填完后执行校验回填（自动核验条数、序号、源指纹 `digest` 409 防过期，且彻底丢弃外部时间轴守卫 D-1）：
        ```bash
        kikusub relay import --dir /tmp/kikusub-relay --apply --json
        ```

6. **标点收尾、词表、导出、人工交接与留痕路径**：
   - **导出前固定标点清理**（润色/翻译完成后、导出 SRT 之前执行；单步压入统一历史栈、译文自动保持 `stale == 0`、敏感模式零正文回显；若未翻译改 `--tracks source`，整片省略 `--chapter`）：
     ```bash
     kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
     ```
   - **句首语气词收尾**（标点清理之后、导出之前；同样单步可撤、同样零正文）：
     ```bash
     kikusub clean-fillers --chapter "<章名>" --dry-run --json   # 先看命中条数与统计
     kikusub clean-fillers --chapter "<章名>" --apply --json     # 再写回
     ```
     **句首语气词不是台词，删完起点不动**（V1 只改文本，不挪 `start`/`end`——按删掉的字数比例推起点一定会切字）。
     默认只走安全档（`あっ / あー / んっ / ちゅ…` 这类纯气声）；`--tier all` 会连 `あ / ん / うん / いや / あの`
     一起删，那些可能是应答或实义，**没有人工确认不要加**。人审时用 `--indices 12,40-44` 只应用选中的条号。
     反复出现的坑用词表收口：`kikusub fillers mute あー`（以后别删）、`kikusub fillers add うぅ`（归安全档）。
     敏感模式下 `clean-fillers` 与 `fillers` 都只回条数；`fillers add` 的明文参数会被直接拒绝。
   - 词表走文件不回显：`kikusub glossary list --out /tmp/glossary.json --json` / `kikusub glossary set --file /tmp/glossary.json --json`（严禁读取其中敏感词进对话）。
   - 个人词库同样只走文件：`kikusub lexicon add --file /tmp/cards.json --json`、`kikusub lexicon export --out /tmp/lexicon.json --json`；
     `search` / `match` / `export` 只回条数与 id 摘要（`redacted: true`），`add` 的明文参数（`--term` / `--meaning` / `--wrong` …）
     会被直接拒绝——命令行参数会进 shell history 与进程列表，那两处都不是本机隔离的一部分。**严禁把 `--out` 文件里的词条读进对话**。
   - 导出与汇总（分章任务务必按章筛选交接清单）：
     ```bash
     kikusub export srt --chapter "<章名>" --track both --lang zh-Hans --json  # 仅原文改 --track source；整片省略 --chapter
     kikusub handoff list --chapter "<章名>" --json                             # 只看本章交接（顶层同时给 shown 与 total_all）
     kikusub local-llm traces --limit 5 --json                                  # 仅取本地回放页 HTML 路径供用户自行查看，严禁读正文
     kikusub diag --anomalies --json                                            # 默认按当前场次隔离汇总（加 --day 看全天），检查反模式告警
     ```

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

### 5.1 交付给用户的收尾摘要（强制时间格式规范）

完成整片或阶段任务后，简明汇报 5 项（不要贴整份 JSON 或长段字幕；`sensitive` 模式严禁出现任何台词正文）：

1. **安全模式与执行路径**：Standard / Sensitive（本机 LM Studio 或 Relay 中转；若本地模型不支持视觉需如实说明）；
2. **补漏与修订数字**：检出空洞/冲突数、重识收敛写回数、自动提取画面文字条数与时间段（若有）、仲裁与润色修改条数、翻译覆盖率（若执行了翻译），以及标点清理条数（原文 / 译文）；
3. **导出与撤销保障**：已落盘的字幕/成片路径（分章导出 `export srt --chapter` 默认归零为片段相对时间 `clip_relative` 配单章切片视频；如需直接挂全片播放器校对可加 `--keep-absolute` 保留原片绝对时间轴，并在汇报中写明 `timeline` 与 `first_cue_tc`–`last_cue_tc`），以及已在 KikuSub 内实时生效（可随时 `⌘Z` 或 `kikusub history` 回退）；
4. **人工兜底清单（若有）——硬性时间格式**：
   - **严禁输出原始总秒数（如 `588.614–592.494`）**！所有汇报给用户的时间区间与时间点一律使用 **`MM:SS`（超过 1 小时必须使用完整两位小时 `HH:MM:SS`）**；
   - **严禁将超 1 小时的时间码 `02:21:48` 截掉秒段简写成 `2:21` 或 `2:21–2:22`**（否则与第 2 分钟完全混淆）；写 `--label`、重识说明与收尾汇报时均须保留完整 `HH:MM:SS`（或 `HH:MM:SS–HH:MM:SS`）；
   - 直接引用 `kikusub handoff list --json` 返回的 `range_tc`（或 `range_tc_precise`）与 `between_cues.label`（例：**`09:48–09:52`（精确 `09:48.614–09:52.494`，位于 #162 与 #163 之间）**，或长片 **`02:21:48–02:22:00`**），加上原因与已试参数，并告知用户可在软件右侧 **「质检待核 → 人耳交接」** 页签中一键跳转试听与标记解决；
5. **本地模型交互回放页（若走了本机 LM Studio）**：附上 `trace_html`（来自 `local-llm` 返回或 `kikusub local-llm traces --json`），方便用户自行双击打开浏览器核查发给本机模型的完整上下文与输出。

### 5.2 常见问题

- **报「没有找到正在运行的 KikuSub」**：App 未启动或尚未建立会话；请用户先打开 KikuSub 主窗口。
- **报 409「已有本地批处理任务正在进行中」**：上一批 `local-llm` 仍在跑，用 `kikusub status --json` 看 `active_local_batch` 进度并等待其结束，切勿重复启动。
- **报 409「源文本已变化 / 字幕已变化」**：用户或前序步骤修改了字幕；重新取 `project` 与 `cues` 后重试。
- **报 422「当前本地模型不支持视觉输入（缺少 mmproj）」**：当前 LM Studio 模型为纯文本版；跳过 `local-llm vision` 改走声学/VAD/双引擎降级路径，并在收尾摘要中告知用户。
- **报 422「条数不符」**：润色/翻译合并或遗漏了条目；逐条按 1-based 条号重新生成。
- **`local-llm` 报连不上或 403**：确认 LM Studio 已启动本地服务（默认 `http://127.0.0.1:1234/v1`）且目标地址为本机 loopback；`local-llm vision` 与 `local-batch` 拒绝向非 loopback 远程地址发送敏感数据。
- **GUI 没看到改动**：用户正在输入框编辑时会暂缓覆盖并在底栏弹出「外部已更新 · 刷新」按钮，点一下或移出焦点即可拉齐。

---

## 6. 进阶闭环能力（批量队列 / 台本对齐 / 风格库 / 词表 v2 / 内存控制）

- **多片批量作业**：用 `kikusub batch enqueue <paths...> --json` 入队（默认不传 `--steps` 保持后端极简 `["transcribe"]`），配合 `kikusub batch wait --json` 单路阻塞等待完成，支持 `pause / resume / retry-failed / config / clear`。
- **有台本优先强制对齐**：`kikusub script parse --file <txt|docx> --json` 清洗台本后，直接 `kikusub script align --file <txt|docx> --separate --json` 强制对齐到媒体时间轴。
- **翻译前风格库与专名巡检**：
  - 查/切翻译风格分组：`kikusub style status --json` / `kikusub style profiles activate <id>` / `kikusub style preview --json`；译后可 `style mine` 收割三元组或 `style distill-local` 本机蒸馏。
  - 专名词表 v2：`kikusub glossary discover`（0-token 冷启动）→ `glossary scan`（全片巡检）→ `glossary apply`（自动前置检查点一步替换）→ `glossary global list/promote/match`。
- **单句译文精修与核对台高频编辑**：无需整份提案 JSON，直接 `kikusub translate edit <index> --lang <lang> --text <str>` 或 `translate replace --lang <lang> --find ... --replace ... --apply`（敏感模式走 `--file`）；另有 `cues-import`、`replace-all`、`uncertain`、`draft`、`alt promote`、`bookmark`。
- **内存控管（16GB 机防换页）**：长链路前后执行 `kikusub system memory --json`，必要时 `kikusub system release --json` 或 `kikusub system unload-llm --managed-only --json` 释放常驻模型。
- **云端 AI 与导出/词库进阶**：`kikusub ai config|test|models|arbitrate|translate-cue|run`、`kikusub export options|presets|estimate|audio-clip`、`kikusub lexicon delete|autofill|merge|batch-tag|review-queue|review-grade`、`kikusub anki status|push --deck <name>`。
