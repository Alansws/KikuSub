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

1. **附着探测（首步必做）**：所有解析命令一律加 `--json`。未启动时提示用户打开 KikuSub，禁止猜端口或扫磁盘。多文件串行且用户需在 GUI 自由切看时，先 `kikusub session new --json` 并 `export KIKUSUB_SESSION=<id>`；单片交互保持默认附着。
   ```bash
   command -v kikusub || ls -l ~/.local/bin/kikusub
   kikusub project --json && kikusub mode --json
   ```
2. **模式分流门禁（读正文/抽帧前必判）**：
   - **Standard Mode**（默认，或用户明确要求「不开敏感模式」）：保持 `standard`，走 **§1 Standard Mode SOP**。
   - **Sensitive Zero-Leak Mode**（成人/敏感/隐私，或用户提及敏感片/防封号/零泄露/本地模型）：**先执行 `kikusub mode sensitive --json`**，严格走 **§2 Sensitive Zero-Leak Mode SOP**。
3. **Standard 模式模型路由红线（最高优先级）**：
   - ❌ **Standard 模式严禁调用 `kikusub local-llm polish` / `local-llm translate`**（本地小模型仅限 Sensitive 隔离模式）。
   - ❌ 除非用户显式要求调软件内置云 API，否则**默认不调用 `kikusub ai run`**。
   - ✅ Standard 模式润色与翻译**只允许两条路径**：
     - **路径 A（默认 · Agent 本体）**：`prompts render` 拉取当前模板 → 分批（≤150 条）走 `kikusub propose polish/translate --apply` 原子写回。
     - **路径 B（人工外带中转）**：若 Agent 本体受内容策略限制无法直翻，或用户要求自行翻译，立刻执行 `kikusub relay export` 并**暂停交由用户复制粘贴回填**，再 `relay import --apply`；**绝不允许私自降级到本地模型**。
4. **撤销栈与索引防漂移铁律**：
   - 全篇/大段润色或翻译**必须走 `propose` 原子批提交**（每批仅占 1 步撤销栈）；**严禁循环调用几十次单条 `edit` / `translate edit` 冲爆 50 步撤销栈**。
   - 任何改条数操作（`delete` / `insert` / `merge` / `split` / `qa adopt`）后，**必须重新执行 `kikusub cues --json` 刷新条号**，严禁沿用旧索引执行 `edit` 或 `translate edit`。
5. **范围与运行纪律**：
   - **章节锁与缺章停步**：只做单章时首步执行 `kikusub chapters list --json`；**若目标章节不存在或 `chapters` 为空，严禁自行新建覆盖全片的假章节或擅自改做全片，必须立刻停下来向用户确认目标章节/起止时间后再继续**；确认存在后执行 `kikusub scope set --chapter "<章名>" --json`，后续命令显式带 `--chapter`，转写用 `--apply replace_range`。
   - **不越界**：未要求翻译不擅自翻译；未要求导出不执行 `export`。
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
- **分片聚焦与当场三选一闭环**：按 **50 条一段**循环推进（`next_from` 翻页），在当前窗口内直读 A/B 双轨与 `gaps`（遇带 `[!]` / `b_flag:"asymmetric_diff"` 的 A/B 严重非对称分歧句优先复听核验；上下文明显未完结且紧随长空白可定向 `rescue` 核查）。对发现的声学空档、听糊或上下文冲突句，按 `<=12s` 切窗逐条跑四声道 `rescue` 复听核验（**严禁在单条 shell 命令中串联多个 `rescue`**），并当场三选一落盘消项：
  1. **听清且合乎上下文** → `kikusub rescue --from-job <job_id> --adopt <ID> --json`（零重跑复用已有候选）或 `kikusub insert` 填回（自动消项 `qa_synced`；改条数后刷新本段条号）；
  2. **确认非台词 / 纯噪音** → `kikusub qa mark --ids <id> --status skipped --resolution not-speech --json`（立即消项）；
  3. **2 轮复听仍不收敛或专名多候选冲突** → `kikusub handoff add --from T1 --to T2 --reason "复听仍不可收敛" --tried "rescue(whisper L/R)" --json`（自动消项，严禁脑补硬写）。
  - 若 `coverage` 空档携带 `sub_spans`：总跨度 `<=12s` 的 `burst-cluster` 先整簇跑 1 次 `rescue` 探路——全 `empty`/`noisy_sfx` 直接 `skipped/not-speech` 止损；仅确认有台词需拆分时再按子岛 `insert` 或升级 Tier 3；跨度 `>12s` 时连续 2 个 `<0.6s` 子岛复听全 `empty` 即收口止损，其余同级 `weak` 精确坐标入 `handoff`，严禁把含多次停顿的 `>5s` 空白糊成单条。
- **Tier 3 多模态原生听觉升级（仅 Standard Mode + 具备音频读取能力的 Agent）**：仅当满足以下 4 类信号之一时升级：1) Tier 2 仍不收敛拟入 `handoff`；2) 全片仅 1–2 次的疑似专名/角色名冲突（剥离入 `handoff` 前先听一耳并落盘词表）；3) `<=4` 字高风险短句语义违和；4) `burst-cluster` 需逐词切分。**严禁跳过 Tier 2 直接听原混音**：先按 `effective_dominant`（或 `M_lvl`）选唯一最佳单轨（`<=15s`），执行 `kikusub rescue --from-job <job_id> --export-track <ID> --out .kikusub_tmp/clip.wav --json`（或末尾用 `--token <16hex> --out ...`）导出试听，落盘后立刻删除临时文件；单片软上限 `<=10` 次，仍无法辨认如实入 `handoff`（`--tried "multimodal-ear(L)"`）；纯文本 Agent 与 `sensitive` 模式严禁触发。
- **本段疑点清零后**顺手提交本段（或每 1–2 段）`propose polish`，再进下一批 50 条；严禁攒到全片末尾一次性写回。
- **双声道选轨铁律（`audio_channels >= 2`）**：先看各候选 `quality.flag` 与 `channel_stats.effective_dominant`（再看 `dominant` 与 `b_track`）：只要单声道 `[L]`/`[R]` 之一为 `clean` 而另一耳为 `noisy_sfx`/`weak`/`empty`，**即使 `dominant == balanced` 也以该唯一干净单声道为准**；**严禁把同源混音 `B + M + M_lvl` 当成“多数投票”否决唯一干净单声道 `[L]`/`[R]`**；双引擎在同一干净单声道一致命中的词，禁无证据退回混音轨。长 JSON 输出落 `/tmp` 复用，禁止同区间重复推理；`listen` 仅对 `reviewable: true` 引擎调用；`delete` 留下 `>1.5s` 断档须 `retime` 补齐，修正角色名同步 `glossary add --alias`。单声道常规漏句用 `kikusub retry --from T1 --to T2 --engine whisper --vad silero --whole-clip --dry-run --json`，核验干净再 `--apply --reject-noisy`。

### 1.3 专名词表（`glossary`）与个人词库（`lexicon`）
- **`glossary`（本片法条，润色前必落盘）**：**仅收录真实人名/地名/机构/独创设定及译法有分歧的专名**（无专名允许保持为空，**禁止为凑流程塞入普通无歧义短语**；同音听错词严禁单独建正词，只挂正词 `--alias`）。存在上述专名且词表为空时，`prompts render` 前落盘并全片应用。翻译前 CLI 自动硬拦截空 `target`（`missing_target_count > 0`），需补齐或暂停确认，严禁照抄未译专名。
  ```bash
  kikusub glossary list --json && kikusub glossary global list --json  # 同系列续作先复用已有专名词表
  kikusub glossary discover --json   # 0-token 冷启动专名筛查，首轮 50 条润色前执行
  kikusub glossary add "规范原文" "固定译名" --alias "错写1" --note "角色名" --json
  kikusub glossary scan --json && kikusub glossary apply --json
  ```
- **`lexicon`（跨片个人词库，是提示不是法条）**：`search`（给人翻找，多字段子串）与 `match`（喂提示词，只认 `term` 与 `wrong_forms`）是两个口径，从不做自动全局替换：
  ```bash
  kikusub lexicon add --term ギンギン --romaji gingin --meaning "硬邦邦的" --wrong "kingking" --json
  kikusub lexicon search gingin --json
  kikusub lexicon match --chapter "<章名>" --json
  kikusub lexicon export --out /tmp/lexicon.json --json
  ```

### 1.4 润色、句首清理与翻译（严禁走 `local-llm`）
1. **拉取模板与状态**：先 `kikusub project --json`、`kikusub prompts list --json`、`kikusub style status --json`，**核对 `active_profile` 与当前作品系列匹配**（不匹配先切换/新建），绝不脑补风格。
2. **原文润色（Agent 本体，≤150 条/批）**：猎杀同音离谱错字与乱码，严禁放过字面不通的词；有改动须填简短 `note`。**语义荒谬熔断**：润色/翻译若出现与人设或场景明显冲突的词（如主被动反转、全片仅现 1 次且各声道拼写不一的疑似人名），禁止硬翻，先按读音反推，不收敛则入 `handoff` 且正文保守处理、不强塞荒谬实词。已转入 `handoff` 的未收敛词句严禁在译文中强行意译为离谱实词。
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
4. **翻译（二选一，严禁降级 `local-llm`）**：
   - **路径 A（默认 · Agent 本体分批）**：建议 `40–60` 条/批（上限 120），每批重新 `prompts render` 并核对 `style_count > 0`；逐条核对时间轴顺序，禁互换前后行；`propose translate` 若返回 `style_warning_count > 0` 须先清零 `style_warnings` 再进 `clean-punct`；译中发现原文错字先 `edit` 回修再落译文。**拟声词顺承语境意译**时须先核对前后句语义，模糊音节禁脑补相反含义，纯呼吸/亲吻声直译拟声；孤立短句结合前后文直接纠正明显同音听偏。
     ```bash
     kikusub prompts render --kind translate --lang zh-Hans --from 1 --to 60 --json
     kikusub propose translate --lang zh-Hans --file /tmp/zh_001_060.json --apply --json
     ```
   - **路径 B（人工外带中转）**：Agent 无法直翻或用户要求自行翻译时，导出中转包并**暂停交由用户处理**：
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
# 2) 收尾必跑时间轴自检与 5 项红绿灯总检（garble error / glossary missing_target / timeline error / translation missing|stale / style_memory warning，不含声学空档；全绿方可交付）
kikusub qa timeline --json
kikusub qa timeline --align --json
kikusub qa final --json
# 3) 仅在用户需要导出时执行（未要求导出则跳过）
kikusub export srt --format SRT --track both --lang zh-Hans --json
kikusub handoff list --json
```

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
- **单槽与 `--apply`**：重型 `local-llm` 加 `--out /tmp/result.json` 防截断重跑；必须直接带 `--apply`（自带 Checkpoint）；用户喊停立刻 `kikusub local-llm cancel --json`；禁止 `nohup`/并发启动（单槽锁会报 409）。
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

# 4) 精修/翻译（通道 A：本机 LM Studio 统一 4096 档位；或通道 B：relay export 暂停交用户外带）
kikusub local-llm load --context 4096 --json
kikusub local-llm polish --chapter "<章名>" --batch-size 12 --context 4096 --dual --apply --out /tmp/kikusub-polish.json --json
kikusub local-llm translate --chapter "<章名>" --lang zh-Hans --only-missing --only-stale --batch-size 12 --context 4096 --apply --out /tmp/kikusub-translate.json --json

# 5) 标点与句首清理（词库只走文件：kikusub lexicon add --file /tmp/cards.json --json）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
kikusub clean-fillers --chapter "<章名>" --dry-run --json
kikusub clean-fillers --chapter "<章名>" --apply --json
kikusub qa timeline --json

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

## 4. 进阶资产与台本工作流
详细 SOP 见 `references/asset-workflows.md`：
- **个人词库深度整理 & 双语词块切音**：`kikusub lexicon export --out` / `update --file --dry-run` / `family` / `tags` / `near-forms` / `backfill-romaji` / `capture-clip --file`
- **多风格库融合 → 翻译 V3 提示词写回**：`kikusub style export --profiles p1,p2 --out` / `import` / `batch-move` / `batch-pin` → `kikusub prompts create --category translate --file v3.txt --dry-run`
- **官方台本清洗对齐 & 风格收割纪律**：`kikusub script parse --file <txt|docx> --out cleaned.txt` → `kikusub script align --file cleaned.txt --preset dlsite --json` → `kikusub qa timeline --json`；收割时关注 `style candidates --json` 的 `skipped_source_changed`（原文已改/拆并的句子已被自动过滤）
- **风格库 / 词表 / 内存**：`kikusub style status|profiles|preview|mine`、`kikusub glossary discover|scan|apply|global`、`kikusub system memory|release|unload-llm --managed-only`
