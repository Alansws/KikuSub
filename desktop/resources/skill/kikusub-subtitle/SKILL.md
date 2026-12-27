---
name: kikusub-subtitle
description: >
  全流程托管 KikuSub（本地日语字幕转录工作台）的字幕生产与校对任务。通过 `kikusub` CLI
  附着直连正在运行的 App（实时同步 GUI，批操作自动前置 Checkpoint 并入 500 步统一撤销栈），
  核心覆盖全片亲耳听音精校（通道 A，支持边听边译）与人工黄旗疑难句专场复核（通道 B），
  并按需支持 Sensitive 零泄露模式、50 条分片急救与个人词库/风格库资产管理。
  用户要求转录、全片精校、疑难句复核、润色/翻译、敏感片处理或 KikuSub 全托管时使用。
created: 2026-12-26 17:40
updated: 2026-12-26 17:40
---

# KikuSub Agent SOP（Attach-First）

通过 `kikusub` CLI 操控正在运行的 KikuSub（`<output_dir>/runtime.json` 直连，GUI 实时刷新，500 步统一 `⌘Z` 撤销栈）。命令参数、提案结构与摘要校验以 [references/cli-reference.md](references/cli-reference.md)、[references/digest.md](references/digest.md)、[references/proposal.schema.json](references/proposal.schema.json) 为准，**严禁读 KikuSub 源码**。

## 0. 全局硬约束（MUST / NEVER）

1. **工程锁定与并行作业（首步必做）**：解析命令一律加 `--json`；未启动时提示打开 KikuSub，禁猜端口。开工先 `kikusub status --json` 或 `kikusub open "<media_path>" --pin --json` 取 `project_id`：**独立子 Shell 中单次 `export KIKUSUB_PROJECT=<id>` 不跨命令持久，支持 `$GEMINI_WORKSPACE_DIR` 时用 `kikusub project pin <project_id>`（或 `open --pin`）写入会话 Pin 文件；在 `local-code-mcp` 等未设置 `$GEMINI_WORKSPACE_DIR` 的去沙箱 Shell 中直接省略 `--pin`，改用 `kikusub open "<media_path>" --json` 并在后续每条命令显式传 `--project <project_id>`**。切换作品先 `kikusub project list --only-existing --json` 取精确 `media_path` 再 `open`；已有原片与草稿时禁切去 `web_proxies/*_preview.mp4`；仅用户明确要求从零重置时直接 `kikusub project reset --yes --json`。
2. **模式分流门禁（读正文/抽帧前必判）**：
   - **Standard Mode（默认）**：只要用户未显式要求敏感模式（未提及「敏感模式 / 零泄露 / 防封号 / 本地模型」），无论题材如何，一律直接走本文 **Standard SOP**，禁私自切入 `sensitive` 或反复停步询问。
   - **Sensitive Zero-Leak Mode（仅显式触发）**：仅当用户明确要求敏感隔离/本地模型时，先执行 `kikusub mode sensitive --json`，**立即读取 [references/sensitive-mode.md](references/sensitive-mode.md) 并严格按该手册执行**。
3. **Standard 模型路由红线**：❌ **Standard 模式严禁调用 `kikusub local-llm polish` / `local-llm translate`**；默认不调 `kikusub ai run`。润色与翻译仅走 **Agent 本体**（`prompts render` → `propose polish/translate --apply`）；若遇内容策略限制无法继续，**立即停下如实汇报进度**，绝不降级本地模型；仅在用户明确要求自行翻译时走 `kikusub relay export --kind translate` 外带中转。
4. **撤销栈与条号防漂移铁律**：大段润色/翻译必须走 `propose` 原子批提交（禁循环单条 `edit`/`translate edit` 冲爆 500 步撤销栈）。任何改条数操作（`delete`/`insert`/`merge`/`split`/`qa adopt`）后，**必须重新执行 `kikusub cues --json` 刷新条号**再提交后续编辑或译文。
5. **范围、导出与时间码纪律**：
   - **章节锁与缺章停步**：单章作业先 `kikusub chapters list --json`；**若目标章节不存在或 `chapters` 为空，严禁自行新建覆盖全片的假章节或擅自改做全片，必须立刻停下来向用户确认目标章节/起止时间后再继续**；确认存在后 `kikusub scope set --chapter "<章名>" --json`，后续显式带 `--chapter`，转写用 `--apply replace_range`。
   - **并行分章模式（多 Agent 同片并发）**：先读 [references/parallel-chapters.md](references/parallel-chapters.md)；开工先 `chapters claim "<章名>" --json`，后续所有命令显式带 `--chapter "<章名>" --lease <lease_id>`（章内 `1..N` 寻址），禁调 `scope set`，完工即 `chapters release --lease <lease_id> --json` 停步。
   - **不越界 + 导出前确认门禁**：未要求翻译不擅自翻译；未要求导出不执行 `export`。导出成片时**封装方式（`burn/soft/copy`）与字幕轨（`both/target/source`）为两项硬必填项**，缺任一项严禁猜默认值开压（样式可先跑 `kikusub export styles --json` 供选）。
   - **长任务与时间码**：macOS 无 GNU `timeout`，长任务用 `--timeout` 或 `--async` + 单路 `kikusub job wait <job_id> --json`（短超时调用方可用 `--timeout 8 --soft-timeout --json`）；`handoff` 与汇报只写实际跑过的步骤；面向用户时间一律用 `MM:SS`（超 1 小时用完整 `HH:MM:SS`，禁总秒数或把 `02:21:48` 简写成 `2:21`）。

## 1. 共享 · 多模态原生听觉铁律（Standard 模式）

- **落盘与试听通道**：切片优先落盘 `$GEMINI_WORKSPACE_DIR`（先 `client:list_dir("$GEMINI_WORKSPACE_DIR")` 取 `<ws>`；未设置该变量的客户端落盘当前会话临时目录）；默认导出 24kHz 48kbps 单声道 **MP3**（需无损传 `--format wav`；`export-windows` 与 `uncertain export-clips` 均已内置弱音动态增益，无需外调 ffmpeg），一律通过当前客户端支持原生音频的读文件工具试听（如 `client:view_file` / `read_file`；**严禁使用 `local-code-mcp:view_file`**，不支持 `.mp3`/`.wav`；勿硬编码 `clip.mp3` 防误听旧文件）。若当前读文件工具返回 `binary file` / `FS_NOT_TEXT` 或明确不支持音频格式，**严禁重复拷贝或改转 `.wav` 重试，立即切换通道 C（`references/text-triage-fallback.md`）**。
- **并发与清理**：并行试听上限 **≤ 3 窗**且单批总音频 ≤ 120s，听完立即删除临时切片；读切片超时先重试 1 次，仍失败必须 `handoff add` 闭环，禁静默跳过或仅口头备注。
- **按需升级听音阶梯**（平时默认最省资源：`export-windows` 与 `uncertain export-clips` 均默认 `--channels mono`，仅对局部疑难窗重切，命中缓存秒返）：
  1. 常规对白 → `--channels mono`；
  2. 歌曲伴奏 / 强 BGM / 轰鸣盖人声 → 加 `--vocals`（纯人声分离，单次 ≤ 120s）；
  3. 偏耳 / 双声道左右各说各的 → 切 `--channels lr`；
  4. 中央旁白/主声压住立体声背景对话 → 叠加 `--vocals --channels side`（先去配乐再压中央声道，单声道原片自动退回 `_M`）；仍存疑再补 `kikusub rescue` / `handoff`。
- **防误跳与气声边界**：遇嘈杂空档、质检 `missed` 或被环境音掩盖的弱人声时，先加 `--vocals` 复听确认再决定是否标 `not-speech`；能听清的背景/环境人声及有真实剧情或情绪作用的独立短回应/叹词应保留。`clean-fillers` **只剥句首、绝不删整条**；仅含无意义换气/拖尾气声的独立条目（如单条纯喘息 `ふぁぁ…` / `あー`），由 Agent 亲耳确认无剧情情绪后随 `cues-patch` 直接删除，切勿指望 `clean-fillers` 代删。

## 2. Standard 核心通道（主链路）

总链路：`open → [transcribe] → 听音校对（通道 A 全片精校 / 通道 B 人工黄旗）→ glossary → 润色 & clean-fillers & 翻译 → clean-punct → qa timeline + qa final → [export] → handoff`。无原生音频能力的纯文本 Agent 改走 [references/text-triage-fallback.md](references/text-triage-fallback.md)。

### 2.1 双引擎转写（会话为空时）
```bash
# 日语默认双引擎（WhisperSeg 切分，默认关闭 Demucs；中文用 firered，英语/多语用 parakeet，补二轨用 --alt-review）
kikusub transcribe --engine qwen --dual whisper --json
# 单章：kikusub transcribe --engine qwen --dual whisper --chapter "<章名>" --apply replace_range --json
```

### 2.2 通道 A · 全片亲耳听音精校（支持边听边译；未打黄旗首选）
```bash
kikusub checkpoint "<按本次实际任务与区间自拟简短说明>" --json
kikusub style status --no-examples --json && kikusub glossary list --json
# 密集音声用 --window 25 --count 3；长片/含留白与 BGM 素材用 --window 50 --count 2（超 20 min 用 --to-time 分棒）
kikusub export-windows --out <ws> --from-time 00:00 --to-time 15:00 --window 50 --overlap 0.5 --count 2 --channels mono --json
```
1. **逐批连听**：先核对 `style status`（若 `active_profile` 为其他特定作品且未绑定当前工程，翻译与提交时在 `prompts render` 与 `propose translate` 显式传 `--style-profile default`，勿改全局 `active_profile` 以免影响并行会话）；单批切 2–3 窗（≤ 120s，附带当窗 A/B 轨、主译文与同源 `pending_qa`），并行试听 `files[]` 后即删临时音频；遇配乐/偏耳/旁白压背景对话按 §1 听音阶梯局部升级（`--vocals` / `--channels lr|side`），用 `next_from_tc` 推进至本棒终点。
2. **同步整理断句与随窗核销**：拆开粘连双人对话；同说话人遵守三原则：① 禁悬在助词/连体词尾硬断（如 `は/が/を/に/には/って`）；② 间隙 ≤ 0.4s 且合完 ≤ 28 字 / ≤ 5s 的完整意群优先 `merge`；③ 错把下句开头吸进上句尾时挪词并微调边界时间。听窗顺眼核完 `pending_qa`（真漏句随 `cues-patch` 插入，纯气声/非人声攒到写回节点一次 `qa mark --ids ... --status skipped --resolution not-speech`）；纯歌曲乱码与无情绪纯气声条直接删除。
3. **双红线高频写回（支持边听边校边译，保证 `stale == 0`）**：每听完 **约 4–6 分钟音频（2–3 批）或累计满 40–50 条台词，先到者即触发**，立刻落盘写回（禁久听不提交）：
   - 有 **≥ 2 处** `merge`/`delete`/`insert` 结构调整时先 `kikusub cues-patch --file /tmp/patch.json --json`，再**重新执行 `kikusub cues --json` 刷新条号**；
   - 提交本段 `propose polish --from <N> --to <M> --auto-digest --apply`（轻量补丁只需写改动项的 `i` 与 `after`，CLI 自动算 `digest`；先落盘确认好的专名进 `glossary`）；
   - **若本次任务含翻译，直接边听边译**：先对本段条号跑 `kikusub clean-fillers --from <N> --to <M> --dry-run --json`（有命中则 `--apply`，删完起点不动），再**先执行并读取** `prompts render --kind translate` 完整输出后再写译文（严禁 `> /dev/null` 空跑、写完后补跑或用 `head` 截断 JSON 输出），提交 `propose translate --lang zh-Hans --from <N> --to <M> --auto-digest --apply` 并当批清零 `style_warnings`，避免后续再清气声导致译文批量 `stale`。
4. **长片单棒接力**：单会话连续精听上限 **12–15 分钟（或约 150 条台词，先到为准）**；超 20 分钟用 `--to-time` 分棒。本棒全部写回并同步 `glossary` 后主动停步，汇报已校区间与待决项并给出下一棒起点，全片收尾再走 §3.3 质检。

### 2.3 通道 B · 人工疑难句专场复核（已有黄旗直奔此处）
1. **拉齐上下文与规则**：`kikusub uncertain list --status open --with-context 10 --include-rules --json`（一步取回黄旗、`note`、`context_windows[]`、本片专名与 `style_rules`；需跨分组查全局禁词或已有术语规则时用 `kikusub style search "<关键词>" --json` 或 `kikusub style status --no-examples --json`，勿拉全量样本）。
2. **全员必听原声校验原文**：无论备注写的是审译文、调风格还是重断句，一律跑 `kikusub uncertain export-clips --out <ws> --json`（默认 `--channels mono` 单轨省读，双耳同时说不同内容或疑难段按 §1 阶梯叠加 `--vocals` / `--channels lr|side`；>15s 超长句用 `export-windows` 分窗精听），并行 `client:view_file` 试听 `clips[].files[]` 先确认原文 100% 准确再修译文/时间轴/断句。
3. **原子写回并清理**：`kikusub uncertain apply --file /tmp/uncertain_fixes.json --json`（优先稳定 `cue_id`，只认 `ja_after`/`zh_after`/`start`/`end`/`status`/`agent_note`/`splits`，禁传 `text`/`translation`，完整契约见 `cli-reference.md`；确定标 `reviewed` 🟢，拿不准标 `needs_human` 🔴），随后删临时音频。

## 3. 词表、独立润色翻译与收尾交付

### 3.1 本片专名（`glossary`）与个人词库（`lexicon`）
- **`glossary`（本片法条，润色前落盘）**：仅收录真实人名/地名/机构/独创设定及译法有分歧的专名（禁塞普通短语；错写挂 `--alias`）。翻译前 CLI 自动硬拦截空 `target`（`missing_target_count > 0`），须补齐或停步确认；**风格库 `term_prefs` 与 `glossary` 冲突时以当前激活风格库优先**。媒体同目录附属文档（简介/角色表）仅作专名与消歧参考，严禁走 `script align`。
  ```bash
  kikusub glossary list --json && kikusub glossary global list --json && kikusub glossary discover --json
  kikusub glossary add "规范原文" "固定译名" --alias "错写1" --note "角色名" --json
  kikusub glossary scan --json && kikusub glossary apply --json
  ```
- **`lexicon`（跨片个人词库，是提示不是法条）**：`search`（人翻找，多字段子串）与 `match`（喂提示词，只认 `term` 与 `wrong_forms`）是两个口径，从不做自动全局替换：
  ```bash
  kikusub lexicon add --term ギンギン --romaji gingin --meaning "硬邦邦的" --wrong "kingking" --json
  kikusub lexicon search gingin --json && kikusub lexicon match --chapter "<章名>" --json
  kikusub lexicon export --out /tmp/lexicon.json --json
  ```

### 3.2 独立润色、句首气声清理与翻译（未边听边译或单跑润色/翻译时）
1. **核对风格**：先 `kikusub project --json`、`kikusub prompts list --json`、`kikusub style status --json`，**核对 `active_profile` 与当前作品匹配**；若当前激活的是其他特定作品且未绑定本工程，优先在 `prompts render` 与 `propose translate` 上显式传 `--style-profile default`（不改动全局 `active_profile`，天然并行安全；仅在单工程且用户明确要求长期切换时用 `kikusub style profile use`），禁带着无关作品风格库硬翻。
2. **原文润色（Agent 本体，≤ 150 条/批）**：有改动填简短 `note`；**严禁原文不修而在译文里脑补圆场**，模糊音节须结合前后句语义核验，未收敛词句入 `handoff`。可传 `--from <N> --to <M> --auto-digest` 走轻量补丁（JSON 仅填 `i` 与 `after`）。
   ```bash
   kikusub prompts render --kind polish --mode dual --from 1 --to 150 --json
   kikusub propose polish --file /tmp/polish_001_150.json --from 1 --to 150 --auto-digest --apply --json
   ```
3. **句首气声清理（润色后、翻译前执行一次，保证译后 `stale == 0`）**：默认安全档（`あっ / あー / んっ`），**删完起点不动**（绝不挪时间码）；`--tier all` 会连带删实义应答词，无人工确认禁用；`--dry-run` 为 0 直接跳过 `--apply`。翻译前按需跑 `kikusub structure-check --json`，跨词硬切碎句按条号倒序 `merge` 后刷新条号。
   ```bash
   kikusub clean-fillers --dry-run --json && kikusub clean-fillers --apply --json
   ```
4. **翻译（Agent 本体 40–60 条/批，上限 120）**：每批须**先执行并读取** `prompts render` 完整输出后再生成译文（严禁 `> /dev/null` 空跑、写完后补跑或用 `head` 截断 JSON 输出），并核对 `style_count > 0`；`propose translate` 若返回 `style_warning_count > 0` 须当批清零再进 `clean-punct`；译中发现原文错字先 `edit` 回修再落译文。可传 `--from <N> --to <M> --auto-digest` 自动补全 `before` 与 `digest`（完整提案仍遵循 `references/digest.md` 与 `references/proposal.schema.json`，1-based `i`，禁含 `start`/`end`）。
   ```bash
   kikusub prompts render --kind translate --lang zh-Hans --from 1 --to 60 --json
   kikusub propose translate --lang zh-Hans --file /tmp/zh_001_060.json --from 1 --to 60 --auto-digest --apply --json
   # 仅用户明确要求人工外带时：kikusub relay export --kind translate --lang zh-Hans --by-chapters --out /tmp/kikusub-relay --json
   ```

### 3.3 标点收尾、质检、导出与交付安全网
```bash
# 1) 双轨标点收尾（未翻译改 --tracks source；整片省略 --chapter）
kikusub clean-punct --chapter "<章名>" --tracks both --apply --json
# 2) 时间轴自检与 6 项红绿灯总检（全绿方可交付；拦下 pending_qa 空档/补漏须先复听确认——嘈杂/配乐段加 --vocals——再 qa mark --status skipped --resolution not-speech，禁凭记忆批量销项）
kikusub qa timeline --json && kikusub qa timeline --align --json && kikusub qa final --json
# 3) 仅在用户确认参数并要求导出时执行（封面/发光硬字幕试看与清理规范见 references/asset-workflows.md）
kikusub export srt --format SRT --track both --lang zh-Hans --json
kikusub handoff list --json
```
- **撤销与资产备份**：`kikusub checkpoint "<动态自拟说明>" --json`、`kikusub undo --json`、`kikusub history --jump N --json`；批量/破坏性修改全局资产（`lexicon`/`style`/`prompts`/`glossary_global`）前必先 `kikusub backup create --domain <domain> --label "<原因>" --json` 并在交付附回滚命令。
- **交付摘要（5 项）**：1) 模式与路径；2) 补漏/修订/译文覆盖率（`missing`/`stale`）、`clean-fillers`/`clean-punct` 与 `qa timeline`/`qa final`；3) 导出路径（若有）与撤销保障；4) 人耳交接（`range_tc` + `between_cues.label`，`MM:SS`/`HH:MM:SS`）；5) 本机模型 `trace_html`（若触发）。

## 4. 按需扩展参考（遇到对应场景再读）

| 场景 | 参考文档 |
| :--- | :--- |
| 敏感片零泄露 + 本机 LM Studio 盲操 | [references/sensitive-mode.md](references/sensitive-mode.md) |
| 并行分章模式（同片多 Agent 锁区并发） | [references/parallel-chapters.md](references/parallel-chapters.md) |
| 纯文本 Agent / 50 条分片 + `rescue` 急救（通道 C） | [references/text-triage-fallback.md](references/text-triage-fallback.md)（并行分章态下与 [references/parallel-chapters.md](references/parallel-chapters.md) 联合阅读其「并行分章模式」小节） |
| 个人词库重构与切音 / 风格库孤岛回填与融合 / 多轨整包入库 / 官方台本对齐 / 封面发光硬字幕导出 | [references/asset-workflows.md](references/asset-workflows.md) |
| 全量 CLI 命令参数与 `--json` 字段速查 | [references/cli-reference.md](references/cli-reference.md) |
| 提案源指纹 `digest` 算法与 JSON Schema | [references/digest.md](references/digest.md) · [references/proposal.schema.json](references/proposal.schema.json) |
