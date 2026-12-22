---
name: kikusub-subtitle
description: >
  全流程托管 KikuSub（本地日语字幕转录工作台）的字幕生产与校对任务。通过 `kikusub` CLI
  附着直连正在运行的 App（实时同步 GUI，批操作自动前置 Checkpoint 并入 50 步统一撤销栈），
  支持 Standard 模式（Agent 本体或人工中转）与 Sensitive Zero-Leak 模式（本机 LM Studio 零泄露闭环）。
  用户要求转录、扫漏重识、润色/翻译、敏感片防封号处理或 KikuSub 全托管时使用。
---

# KikuSub Agent SOP（Attach-First）

通过 `kikusub` CLI 操控正在运行的 KikuSub（`<output_dir>/runtime.json` 直连，GUI 实时刷新，50 步统一 `⌘Z` 撤销栈）。命令参数与返回字段以 [references/cli-reference.md](references/cli-reference.md)、[references/digest.md](references/digest.md)、[references/proposal.schema.json](references/proposal.schema.json) 为准，**严禁读 KikuSub 源码**。

---

## 0. 全局硬约束（MUST / NEVER）

1. **工程锁定与并行作业规范（首步必做）**：所有解析命令一律加 `--json`。未启动时提示用户打开 KikuSub，禁止猜端口或盲扫全盘。开工先执行 `kikusub status --json` 或 `kikusub open "<media_path>" --json` 拿到目标 `project_id` 并固定 `export KIKUSUB_PROJECT=<project_id>`（或命令显式传 `--project <project_id>`）；锁定后 CLI 全程仅作用于该目标工程，用户可在 GUI 自由切换、播放或核对其他工程，也可以随时切回同一工程实时协同，零互相覆盖。用户要求切换到导入页里的另一部作品/另一轨时，**先执行 `kikusub project list [--query <关键词>] --only-existing --json` 取精确 `media_path` 再 `kikusub open "<media_path>" --json`**（仅当列表未收录且属同目录分轨时才查看当前工程所在目录，否则向用户确认路径）。
   ```bash
   kikusub status --json && kikusub mode --json
   kikusub project list --only-existing --json  # 查已有工程的 project_id / media_path
   kikusub open "<media_path>" --json           # 打开工程并拿到 project_id，随后 export KIKUSUB_PROJECT=<id>
   ```
2. **模式分流门禁（读正文/抽帧前必判）**：
   - **Standard Mode（一律默认）**：**只要用户未显式要求敏感模式（且未提及「敏感模式 / 零泄露 / 防封号 / 本地模型」），无论作品标题或内容是否涉及成人/敏感题材，一律直接按 `standard` 模式走 §1 Standard Mode SOP**；严禁仅凭题材私自切入 `sensitive` 或反复停步询问。
   - **Sensitive Zero-Leak Mode（仅显式触发）**：仅当用户明确要求敏感模式、防封号、零泄露或本地模型处理时，**先执行 `kikusub mode sensitive --json`**，严格走 **§2 Sensitive Zero-Leak Mode SOP**。
3. **Standard 模式模型路由红线（最高优先级）**：
   - ❌ **Standard 模式严禁调用 `kikusub local-llm polish` / `local-llm translate`**（本地小模型仅限 Sensitive 隔离模式）。
   - ❌ 除非用户显式要求调软件内置云 API，否则**默认不调用 `kikusub ai run`**。
   - ✅ Standard 模式润色与翻译**只允许两条路径**：
     - **路径 A（默认 · Agent 本体）**：`prompts render` 拉取当前模板 → 分批（≤150 条）走 `kikusub propose polish/translate --apply` 原子写回。
     - **路径 B（内容策略中断 / 人工外带中转）**：若 Agent 本体受内容策略限制无法继续，**直接停下并如实汇报已完成条号与进度**，**绝不允许私自降级到本地模型**；仅在用户明确要求自行翻译时才走 `kikusub relay export` → 暂停交由用户回填 → `relay import --apply`。
4. **撤销栈与索引防漂移铁律**：
   - 全篇/大段润色或翻译**必须走 `propose` 原子批提交**（每批仅占 1 步撤销栈）；**严禁循环调用几十次单条 `edit` / `translate edit` 冲爆 50 步撤销栈**。
   - 任何改条数操作（`delete` / `insert` / `merge` / `split` / `qa adopt`）后，**必须重新执行 `kikusub cues --json` 刷新条号**，严禁沿用旧索引执行 `edit` 或 `translate edit`。
5. **范围与运行纪律**：
   - **章节锁与缺章停步**：只做单章时首步执行 `kikusub chapters list --json`；**若目标章节不存在或 `chapters` 为空，严禁自行新建覆盖全片的假章节或擅自改做全片，必须立刻停下来向用户确认目标章节/起止时间后再继续**；确认存在后执行 `kikusub scope set --chapter "<章名>" --json`，后续命令显式带 `--chapter`，转写用 `--apply replace_range`。
   - **不越界 + 导出前确认门禁**：未要求翻译不擅自翻译；未要求导出不执行 `export`。用户要求导出成片时，**封装方式（`burn/soft/copy`）与字幕轨（`both/target/source`）为两项硬必填项**——只要缺任一项（哪怕用户已答了另一项），**严禁靠历史习惯猜默认值直接开压**，必须先确认齐再执行（烧录样式可按需先跑 `kikusub export styles --json` 供选）。
   - **长任务禁 `timeout` / 多路 `sleep`**：macOS 无 GNU `timeout`，长任务用 CLI 自带 `--timeout` 或 `--async` + 单路 `kikusub job wait <job_id> --json`。
   - **诚实记录 + 规范时间码**：`handoff` 与汇报只写实际跑过的步骤；面向用户的时间一律用 `MM:SS`（超 1 小时用完整 `HH:MM:SS`，严禁输出总秒数或把 `02:21:48` 简写成 `2:21`）。
   - **开片防覆盖**：已有同片原片与草稿时，禁止 `open` 切去 `web_proxies/*_preview.mp4`。
   - **从零重置直连**：仅当用户明确要求清空重置或从零重测时，跳过旧草稿探测，直接执行 `kikusub project reset --yes --json`。

---

## 1. Standard Mode SOP

链路：`project/open → transcribe → 统一分诊（qa triage --auto-adopt）+ 定点急救 → glossary 落盘生效 → Agent 本体 propose polish → clean-fillers → Agent 本体 propose translate（或 relay 暂停） → clean-punct → qa timeline 自检 → [按需 export] → handoff 汇总`。

### 1.1 双引擎转写（会话为空时）
```bash
# 日语默认双引擎（WhisperSeg 切分，默认关闭 Demucs；仅极强 BGM 盖人声才手动评估加降噪）
kikusub transcribe --engine qwen --dual whisper --json
# 单章：kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
# 中文用 --engine firered；英语/多语用 --engine parakeet；补第二轨用 --alt-review
```

### 1.2 统一分诊与 50 条分片聚焦闭环（单点上限 2 轮）
```bash
kikusub qa triage --auto-adopt --json                # 一步采纳干净补漏，并确认无真乱码 garble_errors
kikusub glossary list --json && kikusub glossary discover --json  # 0-token 冷启动专名核查（若发现真实角色/设定专名，先落盘 glossary add + glossary apply 再进首轮 50 条润色）
kikusub cues --with-b --from 1 --to 50 --json        # CLI 硬卡 50 条分片，同屏附带本窗未处理 gaps
```
- **50 条分片聚焦**：按 **50 条一段**循环读 `kikusub cues --with-b --from N --to M --json`（`next_from` 翻页），仅对存在 `gaps`、`divergence_clusters`、`b_flag:"asymmetric_diff"` 或明显语义/专名冲突的片段，按 `<=15s` 单条执行 `kikusub rescue --engine whisper --json`（禁在单条 shell 中串联多个 `rescue`；改条数后刷新本段条号）。
- **按 CLI `next_action` 决策表落地**：
  | `rescue --json` 返回 | 动作 |
  | :--- | :--- |
  | `next_action == "adopt"` | 直接 `kikusub rescue --from-job <id> --adopt <recommended_track> --json` 零重跑落盘 |
  | `next_action == "skip_empty"` | 仅限 `rescue` 纯静音/空结果时 `kikusub qa mark --ids <id> --status skipped --resolution not-speech --json`；若 `ensemble` 合议项 `rescue` 仍有非空文字输出，Standard 模式严禁主观判 `not-speech` 跳过，须先走 Tier 3 听原声确认后再决定补录或跳过 |
  | `next_action == "tier3_ear"` 或拟入 `handoff` | **必须先走 Tier 3 原声试听（Standard 模式）**，听清直接 `edit`/`insert` 落盘，仍听不清才 `handoff add --tried "multimodal-ear(<ID>)"` |
  | `next_action == "review"` | 结合上下文与 B 轨择优采纳或 `edit`；若返回 `export_hint` 且上下文仍存疑，按 Tier 3 试听确认 |
- **Tier 3 多模态原生听觉（固定三步，零弹窗，防读旧文件）**：
  - 仅限 Standard 模式且具备音频读取能力（如 Gemini `client:view_file`）；按需触发（无硬性次数配额，每段 **≤ 15s**）：长空白/初转写扫漏保留 Tier 2 `rescue` 前置门禁；人工疑难句专场直接走 **§1.6 快车道**。凡 Tier 2 未收敛（`next_action == "tier3_ear"`）、双耳文本分歧、或发现乱码/语境明显冲突时直接听原声，严禁跳过 Tier 2 直接听原混音（长空白同样先跑 `rescue` 分出最佳单声道）。
  - **固定三步**：
    1. `client:list_dir("$GEMINI_WORKSPACE_DIR")` 取会话私有工作区绝对路径 `<ws>`；
    2. 按 `export_hint` 执行 `kikusub rescue --from-job <id> --export-track L,R --out <ws>/clip.wav --json`（双声道一步导出左右独立单声道，取 **`exports[].exported_path`**；单声道/单轨取 **`export.exported_path`**）；
    3. 并行调用 **`client:view_file("<exports[].exported_path>")`**（单轨用 `export.exported_path`；**严禁使用 `local-code-mcp:view_file`，它不支持 `.wav`；勿硬编码 `clip.wav` 防误听旧文件**）听清台词与秒级偏移，按 `clip_start + 偏移` 直接 `edit`/`insert` 落盘后立即删除切片。**读切片超时先重试 1 次，仍失败必须 `handoff add` 闭环，严禁静默放过或仅口头备注。**
  - 纯文本 Agent 无音频读取能力时，`handoff add` 显式传 `--skip-ear`。
- **每读完 50 条先清零本段疑点并顺手提交本段（或每 1–2 段）`propose polish`，严禁一口气拉完全片再集中润色。**

### 1.3 专名词表（`glossary`）与个人词库（`lexicon`）
- **`glossary`（本片法条，润色前必落盘）**：**仅收录真实人名/地名/机构/独创设定及译法有分歧的专名**（无专名允许保持为空，**禁止为凑流程塞入普通无歧义短语**；同音听错词严禁单独建正词，只挂正词 `--alias`）。存在上述专名且词表为空时，`prompts render` 前落盘并全片应用。翻译前 CLI 自动硬拦截空 `target`（`missing_target_count > 0`），需补齐或暂停确认，严禁照抄未译专名。
  ```bash
  kikusub glossary list --json && kikusub glossary global list --json  # 同系列续作先复用已有专名词表
  kikusub glossary discover --json   # 0-token 冷启动专名筛查，首轮 50 条润色前执行
  kikusub glossary add "规范原文" "固定译名" --alias "错写1" --note "角色名" --json
  kikusub glossary scan --json && kikusub glossary apply --json
  ```
- **非台本参考资料与同目录附属文档（简介 / README / 角色表等）**：除用户随对话提供的参考文件外，**打开多轨音声/系列合集时须主动检查媒体同目录下是否存在 `read me.txt` / `README` / 作品简介 / 角色表等附属文本文档**。此类文件**严禁**当作官方台本执行 `script parse` / `script align`；须在首轮 `glossary` 建库前通读提取明确的角色名与专有设定词写入词表（同目录多轨/多集默认自动按 `series` 共享，跨目录同系列复用可走 `glossary global promote`），并在润色与翻译阶段作为上下文消歧依据，不脑补原声中未说出的台词。
- **`lexicon`（跨片个人词库，是提示不是法条）**：`search`（给人翻找，多字段子串）与 `match`（喂提示词，只认 `term` 与 `wrong_forms`）是两个口径，从不做自动全局替换：
  ```bash
  kikusub lexicon add --term ギンギン --romaji gingin --meaning "硬邦邦的" --wrong "kingking" --json
  kikusub lexicon search gingin --json
  kikusub lexicon match --chapter "<章名>" --json
  kikusub lexicon export --out /tmp/lexicon.json --json
  ```

### 1.4 润色、句首清理与翻译（严禁走 `local-llm`）
1. **拉取模板与状态**：先 `kikusub project --json`、`kikusub prompts list --json`、`kikusub style status --json`，**核对 `active_profile` 与当前作品系列匹配**（不匹配先切换/新建），绝不脑补风格。
2. **原文润色（Agent 本体，≤150 条/批）**：猎杀同音离谱错字与乱码，严禁放过字面不通的词；有改动须填简短 `note`。**语义核验**：**严禁原文不修而在译文里脑补圆场**；遇语法残缺或与上下文明显冲突的实词，先对照 B 轨 / `rescue` / 听原声，不收敛则入 `handoff` 且正文保守处理、不强塞荒谬实词。已转入 `handoff` 的未收敛词句严禁在译文中强行意译为离谱实词。
   ```bash
   kikusub prompts render --kind polish --mode dual --from 1 --to 150 --json
   kikusub propose polish --file /tmp/polish_001_150.json --apply --json
   ```
3. **句首气声清理（润色后、翻译前，仅执行一次，保证译后 `stale == 0`）**：
   - 默认仅走安全档（`あっ / あー / んっ`），**删完起点不动**（绝不挪时间码）；`--tier all` 会连带删实义应答词，无人工确认禁用；整条纯呼吸受非空保护，若 `--dry-run` 返回 `removed_count == 0` 直接跳过 `--apply`。
   ```bash
   kikusub clean-fillers --dry-run --json
   kikusub clean-fillers --apply --json
   ```
   - **零间隙碎句合并（翻译前按需）**：跑 `kikusub structure-check --json` 检出零间隙碎片（并顺手核对润色中发现的跨词切断零间隙相邻条）；仅对跨词/跨语法硬切或合完后仍精炼（≤ 28 字、≤ 6s）的条目，**按条号从大到小倒序**执行 `kikusub merge`，完成后重新 `kikusub cues --json` 刷新条号再进翻译。
4. **翻译（二选一，严禁降级 `local-llm`）**：
   - **路径 A（默认 · Agent 本体分批）**：建议 `40–60` 条/批（上限 120），每批重新 `prompts render` 并核对 `style_count > 0`；逐条核对时间轴顺序，禁互换前后行；`propose translate` 若返回 `style_warning_count > 0` 须先清零 `style_warnings` 再进 `clean-punct`；译中发现原文错字先 `edit` 回修再落译文。模糊音节须结合前后句语义核验，禁脑补相反含义；孤立短句结合上下文纠正明显同音听偏。
     ```bash
     kikusub prompts render --kind translate --lang zh-Hans --from 1 --to 60 --json
     kikusub propose translate --lang zh-Hans --file /tmp/zh_001_060.json --apply --json
     ```
   - **路径 B（内容策略中断 / 人工外带中转）**：若 Agent 本体受内容策略限制无法继续，**直接停下并如实汇报已完成条号与进度**，严禁降级 `local-llm`；仅在用户明确要求自行翻译时，才导出中转包并暂停交由用户回填：
     ```bash
     kikusub relay export --kind translate --lang zh-Hans --by-chapters --out /tmp/kikusub-relay --json
     # 用户回填完成后：
     kikusub relay import --dir /tmp/kikusub-relay --apply --json
     ```
   - **提案最小 JSON 契约（零 422/409）**：`version: 1`、`kind: "polish"|"translate"`、`src_lang: "ja"`（翻译加 `dst_lang: "zh-Hans"`）、`source: {count, digest, range: {from, to}}`（`digest` 为切片 `items[].before` 的真实 sha256，绝不伪造）、`items: [{i, before, after}]`（1-based 全局条号，禁止含 `start`/`end`）。

### 1.5 标点收尾、时间轴自检与按需导出
```bash
# 1) 双轨标点收尾（未翻译改 --tracks source；整片省略 --chapter）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
# 2) 收尾必跑时间轴自检与 6 项红绿灯总检（garble error / glossary missing_target / timeline error / translation missing|stale / style_memory warning / pending_qa 高置信待核销项；全绿方可交付，确认无台词用 qa mark --status skipped --resolution not-speech 销项）
kikusub qa timeline --json
kikusub qa timeline --align --json
kikusub qa final --json
# 3) 仅在用户需要导出时执行（未要求导出则跳过）
kikusub export srt --format SRT --track both --lang zh-Hans --json
kikusub handoff list --json
```

### 1.6 人工疑难句专场复核 SOP（Human → Agent Fast-Track）
`uncertain`（Human → Agent）与 `handoff`（Agent → Human）构成对称双向闭环：
1. **拉齐上下文与规则**：`kikusub uncertain list --status open --with-context 10 --include-rules --json` 一步取回黄旗、人工备注（`note`）、前后 10 句、专名词表与风格规则（`style_rules` 已直接带出当前激活分组的 `term_prefs` 与命中 `examples`，无需额外全量拉 `style status`；敏感模式自动脱敏含规则正文）；语境仍不够时再用 `cues`/`translate list --from/--to` 扩窗。
2. **全员必听原声校验原文**：无论人工备注写的是审译文、调风格还是重断句，一律执行 `kikusub uncertain export-clips --out <ws> --json` 切出归一化 `L,R` WAV 并并行 `client:view_file` 试听，先确认日语原文 100% 准确无漏听/误听，再处理译文、时间轴或断句（强 BGM 才补跑 `rescue`）。如遇极少数人工合并的 >15s 超长疑难句，`export-clips` 仍按整段导出 L/R WAV，Agent 可自行用 `ffmpeg silencedetect` 探停顿气口后分段试听。
3. **原子写回并清理**：`kikusub uncertain apply --file /tmp/uncertain_fixes.json --json`（优先传稳定 `cue_id` 防条号漂移；确定标 `reviewed` 🟢，拿不准标 `needs_human` 🔴 且不擅自覆写；`diff` 由后端自动算；默认 `?compact=1` 返回零正文摘要），随后立即删临时 WAV；用户悬停绿/红旗核对后再点「确认销旗」（`⌘Z` 可撤回）。JSON 契约（**禁 `text`/`translation`，`extra="forbid"` 会 422**）：`{"items": [{"cue_id": "...", "ja_after?": "...", "zh_after?": "...", "start?": 239.05, "end?": 242.291, "status": "reviewed|needs_human", "agent_note": "..."}]}`；需原地一拆多改传 `splits: [{start, end, ja_after, zh_after?, status?, agent_note?}, ...]`（2..10 段，原子拆句+双语对齐+子句继承绿旗，整批仅占 1 步撤销栈）。

---

## 2. Sensitive Zero-Leak Mode SOP

用于成人/敏感/隐私影片，物理防止任何敏感画面与正文进入外部 Agent 上下文。Agent 仅作**盲操调度官**（只看时间轴、dBFS、VAD、字数、相似度、状态码），视觉与文本处理全留本机 `127.0.0.1` LM Studio 或经 `relay` 交用户外带。

### 2.1 零泄露红线（绝对禁止）
- ❌ **绝不读取敏感帧原图**：严禁对截图/抽帧调用读图工具，视觉判断一律走 `kikusub local-llm vision`。
- ❌ **绝不让敏感正文进入对话上下文**：严禁读取 `outputs/` 下 `*.srt`、`*.ai-*.json`、`relay` 文件、参考字幕及 `outputs/local_llm_traces/`。
- ❌ **绝不在命令行传敏感明文**：禁止 `edit --text`、`insert --text`、`glossary add <明文>`、`lexicon add --term`、`fillers add <明文>`（词表/词库一律走 `--file` / `--out` 且禁读文件正文）。
- ❌ **绝不临时切回 `standard` 偷看正文**。

### 2.2 盲操收敛红线
- **单向冻结**：先一次性跑 `qa triage --auto-adopt --json` 完成补漏采纳与分诊并冻结条数，再进精修；后续零星增补只走 `--indices` 或 `--only-missing --only-stale`，严禁重跑全量。
- **单槽与 `--apply`**：重型 `local-llm` 加 `--out /tmp/result.json` 防截断重跑；必须直接带 `--apply`（自带 Checkpoint）；长批推荐 `--async` + 单路 `kikusub local-llm wait <batch_id> --json`，**严禁轮询 `history` 探活**；用户喊停立刻 `kikusub local-llm cancel --json`；禁止 `nohup`/并发启动（单槽锁会报 409）。
- **消融瘦身**：❌ **默认不再执行 `local-llm arbitrate`**；❌ **默认不再执行 `local-llm structure`**（仅当 `structure-check` 检出大量碎片或用户明确要求时按需调用）；🟡 `local-llm polish --dual` 降为清晰段按需精修（统一 `4096` 档位，禁止在 `2048`/`4096` 间反复重载）。

### 2.3 盲操执行链路
```bash
# 1) 首步物理隔离 + 作用域 + 转写与统一分诊（零正文脱敏）
kikusub mode sensitive --json
kikusub chapters list --json && kikusub scope set --chapter "<章名>" --json
kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
kikusub qa triage --chapter "<章名>" --auto-adopt --json

# 2) 探测本机 LM Studio（vision: true 时 load 2048 用 vision / vision-ocr；false 则跳过视觉走声学降级）
kikusub local-llm status --json

# 3) 盲操定点急救（禁盲扫声学空档；仅对高价值断层定点 rescue）
kikusub rescue --from T1 --to T2 --engine whisper --json
# 不可收敛批量登记后同步 QA 冻结补漏：
kikusub handoff add --file /tmp/handoffs.json --json
kikusub qa sync --chapter "<章名>" --json

# 4) 精修 + 句首清理 + 翻译（通道 A：本机 LM Studio 统一 4096 档位；或通道 B：relay export 暂停交用户外带）
kikusub local-llm load --context 4096 --json
kikusub local-llm polish --chapter "<章名>" --batch-size 12 --context 4096 --dual --apply --async --json
kikusub local-llm wait <batch_id> --out /tmp/kikusub-polish.json --json
kikusub clean-fillers --chapter "<章名>" --dry-run --json
kikusub clean-fillers --chapter "<章名>" --apply --json
kikusub local-llm translate --chapter "<章名>" --lang zh-Hans --only-missing --only-stale --batch-size 12 --context 4096 --apply --async --json
kikusub local-llm wait <batch_id> --out /tmp/kikusub-translate.json --json

# 5) 标点清理与收尾质检（词库只走文件：kikusub lexicon add --file /tmp/cards.json --json）
# 注：敏感模式下 pending_qa 无法读正文/试听，无法收敛的项批量 handoff add --file 后 qa mark --status skipped 销项
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
kikusub qa timeline --align --json
kikusub qa final --json

# 6) 按需导出与汇总
kikusub export srt --chapter "<章名>" --track both --lang zh-Hans --json
kikusub handoff list --chapter "<章名>" --json
kikusub local-llm traces --limit 5 --json
kikusub diag --anomalies --json
```

---

## 3. 撤销安全网与交付规范

- **统一历史**：大改前可 `kikusub checkpoint "<说明>" --json`；回退用 `kikusub undo --json`、`kikusub history --jump N --json`。
- **全局资产备份硬规则**：执行任何批量/破坏性资产修改（`lexicon merge/batch-delete/tags rename/delete/update`、`style delete/batch-delete/profile delete/import`、`prompts update/delete`、`glossary global set`）前，**必须先执行** `kikusub backup create --domain <domain> --label "<原因>" --json`，并在交付回复中附上本次 `snapshot_id` 与一键回滚命令 `kikusub backup restore <domain> <snapshot_id> --yes`（恢复前自动生成 `pre_restore` 备份，支持 `latest`）。
- **交付摘要（5 项，简明无废话，`sensitive` 零正文）**：
  1. 模式与执行路径（Standard 本体 / Relay 中转 / Sensitive 本机模型）；
  2. 补漏、修订、翻译覆盖率（`missing`/`stale`）、`clean-fillers`/`clean-punct` 与 `qa timeline` 自检结果；
  3. 导出路径（未导出则写明未导出）及撤销保障；
  4. 人耳交接清单（引用 `range_tc` + `between_cues.label`，完整 `MM:SS` / `HH:MM:SS`）；
  5. 若走本机模型，附 `trace_html` 路径供用户自行查验。

## 4. 进阶资产、多轨整包与台本工作流

### 4.1 多轨作品文件夹整包入库与分轨接力 SOP
面对多轨音声合集（如含 `本編` / `効果音なし` / `特典` 的目录）：
1. **盘点目录（严禁读封面图）**：优先选取正片（有 SE 版）音轨，跳过特典/无 SE 重复轨；**严禁读取任何封面/插画图片**（封面由用户在 GUI 手动导入）。
2. **一键整包入库**：执行 `kikusub collection create --name "<作品名>" --root-dir "<正片目录>" --new-style-profile "<作品名>" --inherit-default <track1> <track2> ... --json`，拿到 `collection_id` 与有序 `members[].project_id`。
3. **每次 1–2 轨串行接力（先不导出）**：按顺序取 `export KIKUSUB_PROJECT=<project_id>`，走标准 §1 Standard Mode SOP 精修 1–2 轨即向用户汇报进度并等待听审/确认，严禁单轮上下文一口气全自动塞入整包全部音轨；同文件夹成员自动共享 `glossary` 与绑定的 `style_profile`。
4. **假台本 PDF 参考**：若目录下存在 `台本(仮).pdf` 等假台本，仅在润色/专名消歧时直接读取作上下文参考，**不走 `script align`**。

详细资产 SOP 见 `references/asset-workflows.md`：
- **个人词库深度整理 & 双语词块切音**：`kikusub lexicon export --out` / `update --file --dry-run` / `family` / `tags` / `near-forms` / `backfill-romaji` / `capture-clip --file`
- **多风格库融合 → 翻译 V3 提示词写回**：`kikusub style export --profiles p1,p2 --out` / `import` / `batch-move` / `batch-pin` → `kikusub prompts create --category translate --file v3.txt --dry-run`
- **官方台本清洗对齐 & 风格收割纪律**：`kikusub script parse --file <txt|docx> --out cleaned.txt` → `kikusub script align --file cleaned.txt --preset dlsite --json` → `kikusub qa timeline --align --json` + `kikusub qa list --json` 核销残差 → `qa final --json`；收割时关注 `style candidates --json` 的 `skipped_source_changed`（原文已改/拆并已自动过滤）
- **风格库 / 词表 / 内存**：`kikusub style status|profiles|preview|mine`、`kikusub glossary discover|scan|apply|global`、`kikusub system memory|release|unload-llm --managed-only`
