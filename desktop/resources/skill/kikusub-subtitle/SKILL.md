---
name: kikusub-subtitle
description: >
  全流程托管 KikuSub（本地日语字幕转录工作台）的字幕生产与校对任务。通过 `kikusub` CLI
  附着直连正在运行的 App（实时同步 GUI，批操作自动前置 Checkpoint 并入 200 步统一撤销栈），
  支持 Standard 模式（全片连窗亲耳听音 / 人工黄旗快车道 / 50 条分片急救）与 Sensitive Zero-Leak 模式（本机 LM Studio 零泄露闭环）。
  用户要求转录、全片精校、疑难句复核、润色/翻译、敏感片防封号处理或 KikuSub 全托管时使用。
---

# KikuSub Agent SOP（Attach-First）

通过 `kikusub` CLI 操控正在运行的 KikuSub（`<output_dir>/runtime.json` 直连，GUI 实时刷新，200 步统一 `⌘Z` 撤销栈）。命令参数、提案结构与摘要校验以 [references/cli-reference.md](references/cli-reference.md)、[references/digest.md](references/digest.md)、[references/proposal.schema.json](references/proposal.schema.json) 为准，**严禁读 KikuSub 源码**。

## 0. 全局硬约束（MUST / NEVER）

1. **工程锁定与并行作业（首步必做）**：解析命令一律加 `--json`；未启动时提示打开 KikuSub，禁猜端口。开工先 `kikusub status --json` 或 `kikusub open "<media_path>" --pin --json` 取 `project_id`：**独立子 Shell 中单次 `export KIKUSUB_PROJECT=<id>` 不跨命令持久，支持 `$GEMINI_WORKSPACE_DIR` 时用 `kikusub project pin <project_id>`（或 `open --pin`）写入会话 Pin 文件；在 `local-code-mcp` 等未设置 `$GEMINI_WORKSPACE_DIR` 的去沙箱 Shell 中直接省略 `--pin`，改用 `kikusub open "<media_path>" --json` 并在后续每条命令显式传 `--project <project_id>`**。切换作品先 `kikusub project list --only-existing --json` 取精确 `media_path` 再 `open`；已有原片与草稿时禁切去 `web_proxies/*_preview.mp4`；仅用户明确要求从零重置时直接 `kikusub project reset --yes --json`。
2. **模式分流门禁（读正文/抽帧前必判）**：
   - **Standard Mode（默认）**：只要用户未显式要求敏感模式（未提及「敏感模式 / 零泄露 / 防封号 / 本地模型」），无论题材是否涉及成人/敏感内容，一律直接走 **§1 Standard Mode SOP**，禁私自切入 `sensitive` 或反复停步询问。
   - **Sensitive Zero-Leak Mode（仅显式触发）**：仅当用户明确要求敏感隔离/本地模型时，先执行 `kikusub mode sensitive --json`，严格走 **§2 Sensitive Zero-Leak Mode SOP**。
3. **Standard 模式模型路由红线**：❌ **Standard 模式严禁调用 `kikusub local-llm polish` / `local-llm translate`**；默认不调 `kikusub ai run`。润色与翻译仅走 **Agent 本体**（`prompts render` → `propose polish/translate --apply`）；若遇内容策略限制无法继续，**立即停下如实汇报进度**，绝不降级本地模型；仅在用户明确要求自行翻译时走 `kikusub relay export --kind translate` 外带中转。
4. **撤销栈与索引防漂移铁律**：大段润色/翻译必须走 `propose` 原子批提交（禁循环单条 `edit`/`translate edit` 冲爆 200 步撤销栈）。任何改条数操作（`delete`/`insert`/`merge`/`split`/`qa adopt`）后，**必须重新执行 `kikusub cues --json` 刷新条号**再提交后续编辑或译文。
5. **范围与运行纪律**：
   - **章节锁与缺章停步**：单章作业先 `kikusub chapters list --json`；**若目标章节不存在或 `chapters` 为空，严禁自行新建覆盖全片的假章节或擅自改做全片，必须立刻停下来向用户确认目标章节/起止时间后再继续**；确认存在后 `kikusub scope set --chapter "<章名>" --json`，后续显式带 `--chapter`，转写用 `--apply replace_range`。
   - **不越界 + 导出前确认门禁**：未要求翻译不擅自翻译；未要求导出不执行 `export`。导出成片时**封装方式（`burn/soft/copy`）与字幕轨（`both/target/source`）为两项硬必填项**，缺任一项严禁猜默认值开压（样式可先跑 `kikusub export styles --json` 供选）。
   - **长任务与时间码**：macOS 无 GNU `timeout`，长任务用 `--timeout` 或 `--async` + 单路 `kikusub job wait <job_id> --json`（短超时调用方可用 `kikusub job wait <job_id> --timeout 8 --soft-timeout --json` 无报错轮询）；`handoff` 与汇报只写实际跑过的步骤；面向用户时间一律用 `MM:SS`（超 1 小时用完整 `HH:MM:SS`，禁总秒数或把 `02:21:48` 简写成 `2:21`）。

## 1. Standard Mode SOP
链路：`project/open → [transcribe] → 听音校对（通道 A 全片连窗 / 通道 B 人工黄旗 / 通道 C 50 条分片急救） → glossary → propose polish → clean-fillers → propose translate (或 relay) → clean-punct → qa timeline + qa final → [export] → handoff`。

- **共享 · 多模态原生听觉铁律（Standard 模式适用，Sensitive 物理 403 硬拦截）**：
  - 切片统一落盘 `$GEMINI_WORKSPACE_DIR`（先 `client:list_dir("$GEMINI_WORKSPACE_DIR")` 取 `<ws>`）；默认导出 24kHz 48kbps 单声道 **MP3**（需无损传 `--format wav`；`export-windows` 与 `uncertain export-clips` 均已内置弱音动态增益，无需外调 ffmpeg），一律通过 **`client:view_file`** 试听（**严禁使用 `local-code-mcp:view_file`**，不支持 `.mp3`/`.wav`；勿硬编码 `clip.mp3` 防误听旧文件）。
  - 并行试听上限 **≤ 3 窗**（默认单窗 25s；长片或留白/BGM 较多素材可用 `--window 45`–`60` 配 `--count 2`，单批总时长 ≤ 120s），听完立即删除临时音频切片；读切片超时先重试 1 次，仍失败必须 `handoff add` 闭环，禁静默跳过或仅口头备注。
  - **按需升级听音阶梯**（平时默认最省资源：`export-windows` 用 `--channels mono`，`uncertain export-clips` 用 `--channels auto`；仅对局部疑难窗重切，命中缓存秒返）：① 常规对白 → `--channels mono`；② 歌曲伴奏 / 强 BGM / 轰鸣盖人声 → 加 `--vocals`（纯人声分离，单次 ≤ 120s）；③ 偏耳 / 双声道左右各说各的 → 切 `--channels lr`；④ 中央旁白/主声压住立体声背景对话 → 叠加 `--vocals --channels side`（先去配乐再压中央声道，单声道原片自动退回 `_M`）；仍存疑再补 `rescue` / `handoff`。无原生音频读取能力的纯文本 Agent 跳过通道 A，改走通道 C（`handoff add --skip-ear`）或 Sensitive 模式。
  - **防误跳通用边界**：遇嘈杂空档、质检 `missed` 或疑似画内广播/报站时，先加 `--vocals` 复听确认再决定是否标 `not-speech`；区分无意义气声/喘息（如句首 `あっ/んっ`，留给 `clean-fillers` 清理）与有真实剧情/情绪作用的独立短回应或清晰画内广播，能听清的应保留。

### 1.1 双引擎转写（会话为空时）
```bash
# 日语默认双引擎（WhisperSeg 切分，默认关闭 Demucs；中文用 firered，英语/多语用 parakeet，补二轨用 --alt-review）
kikusub transcribe --engine qwen --dual whisper --json
# 单章：kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
```

### 1.2 听音核对双通道（按片长与底稿质量选其一；已有黄旗直奔 §1.6）

#### 通道 A · 全片亲耳听音精校（追求全片无遗漏精听 / 音声或底稿较差 / 未打黄旗首选）
```bash
kikusub checkpoint "<按本次实际任务与区间自拟简短说明>" --json
kikusub style status --json && kikusub glossary list --json
# 密集音声用 --window 25 --count 3；长片/含留白与 BGM 素材用 --window 50 --count 2（超 20 min 用 --to-time 分棒）
kikusub export-windows --out <ws> --from-time 00:00 --to-time 15:00 --window 50 --overlap 0.5 --count 2 --channels mono --json
```
1. **逐批连续听音（控窗防膨胀）**：单批切 2–3 窗且总音频 ≤ 120s（仅随附当窗 A/B 轨与主译文，不拉全片字幕），并行 `client:view_file` 试听当窗 `files[]` 后即删临时音频，排查句间漏词、双引擎同错与语气；遇配乐/偏耳/旁白压背景对话按共享听音阶梯局部升级（`--vocals` / `--channels lr|side`）或补跑 `kikusub rescue` 核实；用返回的 `next_from_tc` 推进至本棒终点。
2. **同步整理断句（双人拆 + 同人合/挪边界）**：除拆开粘连的双人对话外，同说话人断句同步遵守三原则：① 严禁悬在助词/连体词尾巴硬断（如 `は/が/を/に/には/って` 后断开）；② 间隙 ≤ 0.4s 且合完 ≤ 28 字 / ≤ 5s 的完整意群优先 `merge`，消除机械切碎；③ 切割点落错意群边界（把下句开头吸进上句尾）时顺手挪词并微调两句分界时间。
3. **双红线高频写回（禁久听不落盘）**：每听完 **约 4–6 分钟音频（2–3 批）或累计满 40–50 条台词，先到者即触发**，必须立刻落盘写回，严禁连听十余分钟只记本地日志不提交（保证软件托管动态实时刷新且防中断返工）。有 **2 处及以上** `merge`/`delete`/`insert` 结构调整时优先 `kikusub cues-patch --file /tmp/patch.json --json`（占 1 步撤销栈），再**重新执行 `kikusub cues --json` 刷新条号**；随后结合风格库与词表（**译法冲突时风格库 `term_prefs` 优先于 `glossary`**）执行 `propose polish --apply`（需译文时同步 `propose translate --apply`），并将本段游标追加写入 `/tmp/kikusub_audit_<project_id>.jsonl`。
4. **长片单棒上限与会话接力（防上下文疲劳）**：单会话连续精听上限 **12–15 分钟（或约 150 条台词，先到为准）**；片长超 20 分钟时严禁单会话硬扛到底，须用 `--to-time` 截断本棒。本棒全部写回并同步 `glossary` 后主动停步，汇报已校区间与待决项并给出下一棒续跑起点（如 `--from-time 15:00 --to-time 30:00`），由新会话接力直至全片收尾再走 §1.5 质检。

#### 通道 C · 50 条分片聚焦与局部急救（长片 / 识别底稿较干净时）
```bash
kikusub qa triage --auto-adopt --json                # 一步采纳干净补漏，确认无真乱码 garble_errors
kikusub glossary list --json && kikusub glossary discover --json
kikusub cues --with-b --from 1 --to 50 --json        # 硬卡 50 条分片，同屏附带本窗未处理 gaps 与 divergence_clusters
```
- 按 **50 条一段**翻页（`next_from`），仅对存在 `gaps`、`divergence_clusters`、`b_flag:"asymmetric_diff"` 或语义/专名冲突处，按 `<=15s` 单条执行 `kikusub rescue --from T1 --to T2 --engine whisper --json`（禁单条 shell 串联多个 `rescue`），按 `next_action` 落地：
  | `rescue --json` 返回 | 动作 |
  | :--- | :--- |
  | `adopt` | `kikusub rescue --from-job <id> --adopt <recommended_track> --json` 零重跑落盘 |
  | `skip_empty` | 仅限纯静音/空结果时 `kikusub qa mark --ids <id> --status skipped --resolution not-speech --json`；若 `ensemble` 合议项仍有非空文字，须先 Tier 3 听原声确认 |
  | `tier3_ear` 或拟入 `handoff` | 按 `export_hint` 跑 `kikusub rescue --from-job <id> --export-track L,R --out <ws>/<唯一文件名>.mp3 --json`（双轨取 **`exports[].exported_path`**，单轨取 **`export.exported_path`**），用 `client:view_file` 听清后直接 `edit`/`insert` 落盘，仍不清再 `handoff add --tried "multimodal-ear(<ID>)"` |
  | `review` | 结合上下文与 B 轨择优采纳或 `edit`；有 `export_hint` 且存疑时按上条试听确认 |
- 每读完 50 条清零本段疑点并顺手提交 1–2 段 `propose polish`，禁拉完全片再集中润色。

### 1.3 专名词表（`glossary`）与个人词库（`lexicon`）
- **`glossary`（本片法条，润色前落盘）**：仅收录真实人名/地名/机构/独创设定及译法有分歧的专名（无专名可留空，禁塞普通短语；同音听错词只挂 `--alias`）。翻译前 CLI 自动硬拦截空 `target`（`missing_target_count > 0`），须补齐或停步确认。**当风格库 `term_prefs` 与 `glossary` 译法冲突时，以当前激活风格库优先。**
  ```bash
  kikusub glossary list --json && kikusub glossary global list --json && kikusub glossary discover --json
  kikusub glossary add "规范原文" "固定译名" --alias "错写1" --note "角色名" --json
  kikusub glossary scan --json && kikusub glossary apply --json
  ```
- **同目录附属文档（简介 / README / 角色表）**：打开多轨音声/系列合集时主动检查媒体同目录附属文本；**严禁**走 `script parse` / `script align`，仅用于建库提取专名与上下文消歧，不脑补原声未说台词。
- **`lexicon`（跨片个人词库，是提示不是法条）**：`search`（人翻找，多字段子串）与 `match`（喂提示词，只认 `term` 与 `wrong_forms`）是两个口径，从不做自动全局替换：
  ```bash
  kikusub lexicon add --term ギンギン --romaji gingin --meaning "硬邦邦的" --wrong "kingking" --json
  kikusub lexicon search gingin --json && kikusub lexicon match --chapter "<章名>" --json
  kikusub lexicon export --out /tmp/lexicon.json --json
  ```

### 1.4 润色、句首清理与翻译（遵循 §0.3 模型路由红线）
1. **拉取模板与风格核对**：先 `kikusub project --json`、`kikusub prompts list --json`、`kikusub style status --json`，**核对 `active_profile` 与当前作品系列匹配**（不匹配先切换/新建）。
2. **原文润色（Agent 本体，≤150 条/批）**：猎杀同音离谱错字与乱码，有改动填简短 `note`；**严禁原文不修而在译文里脑补圆场**，未收敛词句入 `handoff` 且保守处理。
   ```bash
   kikusub prompts render --kind polish --mode dual --from 1 --to 150 --json
   kikusub propose polish --file /tmp/polish_001_150.json --apply --json
   ```
3. **句首气声清理（润色后、翻译前，仅执行一次，保证译后 `stale == 0`）**：默认安全档（`あっ / あー / んっ`），**删完起点不动**（绝不挪时间码）；`--tier all` 会连带删实义应答词，无人工确认禁用；`--dry-run` 返回 `removed_count == 0` 直接跳过 `--apply`。翻译前按需跑 `kikusub structure-check --json`，仅对跨词硬切且合完 ≤28 字/≤6s 的零间隙碎句**按条号倒序** `merge`，再刷新条号。
   ```bash
   kikusub clean-fillers --dry-run --json && kikusub clean-fillers --apply --json
   ```
4. **翻译（Agent 本体 40–60 条/批，上限 120）**：每批重新 `prompts render` 并核对 `style_count > 0`；禁互换前后行；`propose translate` 若返回 `style_warning_count > 0` 须先清零 `style_warnings` 再进 `clean-punct`；译中发现原文错字先 `edit` 回修再落译文。模糊音节须结合前后句语义核验，禁脑补相反含义。提案 JSON 须严格遵循 `references/digest.md`（真实 sha256 `digest`）与 `references/proposal.schema.json`（1-based `i`，禁含 `start`/`end`）。
   ```bash
   kikusub prompts render --kind translate --lang zh-Hans --from 1 --to 60 --json
   kikusub propose translate --lang zh-Hans --file /tmp/zh_001_060.json --apply --json
   # 仅用户明确要求人工外带时：kikusub relay export --kind translate --lang zh-Hans --by-chapters --out /tmp/kikusub-relay --json → 回填后 relay import --dir /tmp/kikusub-relay --apply --json
   ```

### 1.5 标点收尾、时间轴自检与按需导出
```bash
# 1) 双轨标点收尾（未翻译改 --tracks source；整片省略 --chapter）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
# 2) 收尾必跑时间轴自检与 6 项红绿灯总检（全绿方可交付；确认无台词用 qa mark --status skipped --resolution not-speech 销项）
kikusub qa timeline --json && kikusub qa timeline --align --json && kikusub qa final --json
# 3) 仅在用户确认参数并要求导出时执行（封面+硬字幕推荐内置 neon-glow 预设，不再绕道外部 ffmpeg）
kikusub export srt --format SRT --track both --lang zh-Hans --json
kikusub export video --project <pid> --mode burn --track target --lang zh-Hans \
  --resolution 1080p --codec h264 --style-preset neon-glow --out-dir ~/Downloads --no-srt --json
# 如需自定义发光配色，叠加 --style-json '{"glow":true,"glow_color":"#CC22C8","glow_radius":1.0,"fill":"#FFF5FC","outline_color":"#B91AB5"}'
# 若用户对字幕颜色/风格有主观偏好，先用 --from 00:00 --to 01:30 导出 1–2 分钟单轨短片供验收；最终全轨导出完成后，自动清理旧版全片与临时试看片段，保持下载目录整洁。
kikusub handoff list --json
```

### 1.6 人工疑难句专场复核 SOP（通道 B · Human → Agent Fast-Track）
1. **拉齐上下文与规则**：`kikusub uncertain list --status open --with-context 10 --include-rules --json` 一步取回黄旗、`note`、去重聚窗 `context_windows[]`、专名词表与 `style_rules`（已含当前激活分组 `term_prefs` 与命中 `examples`，无需全量拉 `style status`）。
2. **全员必听原声校验原文**：无论备注写的是审译文、调风格还是重断句，一律按共享听觉铁律跑 `kikusub uncertain export-clips --out <ws> --json`（默认 `--channels auto`，疑难段按共享阶梯叠加 `--vocals` / `--channels lr|side`），并行 `client:view_file` 试听 `clips[].files[]` 先确认原文 100% 准确再修译文/时间轴/断句；>15s 超长句按需用 `export-windows` 分窗精听。
3. **原子写回并清理**：`kikusub uncertain apply --file /tmp/uncertain_fixes.json --json`（优先稳定 `cue_id`；确定标 `reviewed` 🟢，拿不准标 `needs_human` 🔴；默认 `?compact=1`），随后删临时音频切片。JSON 契约（禁 `text`/`translation`，`extra="forbid"` 会 422）：`{"project_id": "<project_id>", "items": [{"cue_id": "...", "ja_after?": "...", "zh_after?": "...", "start?": 239.05, "end?": 242.291, "status": "reviewed|needs_human", "agent_note": "..."}]}`；一拆多传 `splits: [{start, end, ja_after, zh_after?, status?, agent_note?}, ...]`（2..10 段）。

## 2. Sensitive Zero-Leak Mode SOP
用于成人/敏感/隐私影片，物理防止敏感画面与正文进入外部 Agent 上下文，仅以时间轴、dBFS、VAD、字数、状态码调度，视觉与文本处理留本机 `127.0.0.1` LM Studio 或经 `relay` 外带。
### 2.1 零泄露红线（绝对禁止）
- ❌ **绝不读取敏感帧原图**（视觉判断一律走 `kikusub local-llm vision`）；❌ **绝不让敏感正文进入对话上下文**（禁读 `outputs/` 下 `*.srt`、`*.ai-*.json`、`relay`、参考字幕及 `local_llm_traces/`）；❌ **绝不在命令行传敏感明文**（禁 `edit --text`/`insert --text`/`glossary add <明文>`/`lexicon add --term`/`fillers add <明文>`，词表/词库一律走 `--file` / `--out` 且禁读正文）；❌ **绝不临时切回 `standard` 偷看正文**。

### 2.2 盲操收敛红线
- **单向冻结**：先一次性 `qa triage --auto-adopt --json` 冻结条数再精修；后续增补只走 `--indices` 或 `--only-missing --only-stale`，禁重跑全量。
- **单槽与 `--apply`**：重型 `local-llm` 加 `--out /tmp/result.json` 与 `--apply`；长批用 `--async` + 单路 `kikusub local-llm wait <batch_id> --json`，禁轮询 `history` 或并发启动（409）；用户喊停立刻 `kikusub local-llm cancel --json`。
- **消融瘦身**：❌ **默认不再执行 `local-llm arbitrate`**；❌ **默认不再执行 `local-llm structure`**（仅 `structure-check` 检出大量碎片或用户明确要求时按需调用）；🟡 `local-llm polish --dual` 统一 `4096` 档位按需精修，禁在 `2048`/`4096` 间反复重载。

### 2.3 盲操执行链路
```bash
# 1) 物理隔离 + 作用域 + 转写与统一分诊（零正文脱敏）
kikusub mode sensitive --json
kikusub chapters list --json && kikusub scope set --chapter "<章名>" --json
kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
kikusub qa triage --chapter "<章名>" --auto-adopt --json
# 2) 探测本机 LM Studio（vision: true 时 load 2048 用 vision / vision-ocr）+ 定点急救
kikusub local-llm status --json
kikusub rescue --from T1 --to T2 --engine whisper --json
kikusub handoff add --file /tmp/handoffs.json --json && kikusub qa sync --chapter "<章名>" --json
# 3) 精修 + 句首清理 + 翻译（本机 LM Studio 统一 4096；或 relay export 交用户外带）
kikusub local-llm load --context 4096 --json
kikusub local-llm polish --chapter "<章名>" --batch-size 12 --context 4096 --dual --apply --async --json
kikusub local-llm wait <batch_id> --out /tmp/kikusub-polish.json --json
kikusub clean-fillers --chapter "<章名>" --dry-run --json && kikusub clean-fillers --chapter "<章名>" --apply --json
kikusub local-llm translate --chapter "<章名>" --lang zh-Hans --only-missing --only-stale --batch-size 12 --context 4096 --apply --async --json
kikusub local-llm wait <batch_id> --out /tmp/kikusub-translate.json --json
# 4) 标点收尾、质检与按需导出（词库只走文件：kikusub lexicon add --file /tmp/cards.json --json）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
kikusub qa timeline --align --json && kikusub qa final --json
kikusub export srt --chapter "<章名>" --track both --lang zh-Hans --json
kikusub handoff list --chapter "<章名>" --json && kikusub local-llm traces --limit 5 --json && kikusub diag --anomalies --json
```

## 3. 撤销安全网与交付规范
- **统一历史**：`kikusub checkpoint "<说明>" --json`（说明须由 Agent 根据当次实际执行的任务、区间或动作动态自拟，禁照抄文档示例文案）、`kikusub undo --json`、`kikusub history --jump N --json`。
- **全局资产备份硬规则**：批量/破坏性资产修改（`lexicon merge/batch-delete/tags`、`style delete/batch-delete/profile delete/import`、`prompts update/delete`、`glossary global set`）前必先 `kikusub backup create --domain <domain> --label "<原因>" --json`，交付附 `snapshot_id` 与回滚命令。
- **交付摘要（5 项，`sensitive` 零正文）**：1) 模式与路径；2) 补漏/修订/译文覆盖率（`missing`/`stale`）、`clean-fillers`/`clean-punct` 与 `qa timeline`/`qa final`；3) 导出路径（若有）与撤销保障；4) 人耳交接（`range_tc` + `between_cues.label`，`MM:SS`/`HH:MM:SS`）；5) 本机模型 `trace_html`。

## 4. 进阶资产、多轨整包与台本工作流
- **多轨整包入库与分轨接力**：盘点目录优先选正片（有 SE 版，严禁读封面图）→ `kikusub collection create --name "<作品名>" --root-dir "<正片目录>" --new-style-profile "<作品名>" --inherit-default <track1> <track2> ... --json` → 按序锁定 `project_id`（`project pin`/`--project`，同 §0.1）每次串行精修 1–2 轨即汇报等确认（同目录自动共享 `glossary` 与 `style_profile`；`台本(仮).pdf` 仅作参考不走 `script align`）。
- **风格校准库孤岛条目全量回填**：每次整理或扩充某 `profile` 时，必须先全量扫描该分组下用户手动添加的历史条目，检查是否存在 `terms`（词锚）为空或 `reason` 为空的「孤岛条目」；发现后先执行 `kikusub backup create --domain style --label "<按本次整理对象与目的自拟原因>" --json`，再逐条通过 `kikusub style update <sty_id> --terms "词1,词2" --reason "<改写原因>" --json` 回填，确保历史手动范例都能被翻译检索召回。
- **详细资产 SOP 见 `references/asset-workflows.md`**：个人词库重构与双语切音（`lexicon export/update/family/tags/capture-clip`）、多风格融合与提示词 V3（`style export/import/batch-move` → `prompts create`）、官方台本对齐与收割（`script parse` → `script align --preset dlsite` → `qa timeline --align` → `qa final`）、以及 `style status|profiles|preview|mine`、`glossary discover|scan|apply|global`、`system memory|release|unload-llm`。
