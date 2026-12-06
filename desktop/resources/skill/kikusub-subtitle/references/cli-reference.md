# KikuSub CLI 命令速查（`kikusub`）

所有命令均支持全局参数：

- `--json`：输出机器可读 JSON（Agent 默认携带）
- `--runtime <path>`：显式指定 `runtime.json` 路径（默认自动发现运行中的 App）

所有请求自动附带 `X-Kikusub-Actor: cli`，写操作触发 GUI 1.5–2 秒内增量实时刷新与底栏动态提示。
**所有时间参数（`--from` / `--to` / `--start` / `--end` / `--at`）均原生支持 `MM:SS(.mmm)`（兼容 `MM >= 60` 自动进位）、`HH:MM:SS(.mmm)` 与浮点秒数**（例如 `--from 00:10.656 --to 14:05.930`）。

## 1. 状态、模式与媒体生命周期

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub project` | `--json` | 工程概览（媒体、条数、digest、模式、提案） | 正常返回（零正文） |
| `kikusub status` | `--json` | 工作区版本号、活跃任务（含 `active_local_batch` 进度）、译文轨覆盖统计（`translations` 含 `missing`/`stale`）、`last_anomaly_scan`、Agent 动态、提案状态 | 正常返回（零正文） |
| `kikusub diag` | `[--run latest\|NAME] [--list] [--anomalies] [--events]` | 面向 Agent 复盘的结构化运行诊断摘要（耗时拆解、本地 LLM 吞吐/产率、自动反模式告警） | 物理零正文，全模式可读 |
| `kikusub mode` | `[standard\|sensitive] [--no-remember]` | 查询或切换安全模式（默认按媒体指纹记忆） | 物理隔离开关 |
| `kikusub open` | `<media_path>` | 导入并绑定媒体（同步 GUI 切过去） | 书签备注脱敏 |
| `kikusub transcribe` | `[--engine E] [--dual E2] [--preset P] [--param K=V]... [--separate [vad_only\|to_asr]] [--from T1 --to T2] [--apply replace\|append\|replace_range] [--alt-review] [--label L] [--timeout S]` | 发起整片/区间/双引擎/人声分离转写并跟踪进度（支持 `qwen`/`whisper`/`firered`/`parakeet`） | 仅回统计数字，零正文 |

## 2. 全片防漏、探查与重识

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub scan-gaps` | `[--from T1 --to T2] [--min-gap 2.5] [--min-run 0.6] [--max-items 200] [--per-gap-limit N] [--no-vocals] [--sort score\|time]` | 高召回空洞扫描，同步返回 `large_gaps`（≥15s 长空档）与 `only_b_clusters`（第二轨独有台词簇） | 仅回时间/dBFS/VAD/条数，零正文 |
| `kikusub qa` | `[list\|adopt\|sync\|mark\|skip] [--kind K] [--status S] [--ids ID,...] [--skip-noisy] [--include-weak] [--limit N]` | 质检待核队列读写：`adopt --skip-noisy` 一步采纳干净 B 轨补漏并过滤拟声，`sync` 同步消除已被字幕覆盖的过期 pending | 脱敏剥离正文，`redacted: true` |
| `kikusub diff` | `[--low-sim\|--only-a\|--only-b] [--from N --to M] [--scope S] [--limit N]` | 双引擎 A/B 差异比对（按相似度升序） | 剥离 `text`/`b_text`，留 `a_index`/`b_index`/`ratio`/`a_char_count`/`b_char_count` |
| `kikusub cues` | `[--from N --to M] [--with-b] [--no-metrics]` | 字幕表 + `raw_dbfs`/`vocals_dbfs`（查 B 对照须加 `--with-b`） | 剥离正文，留条号/时间/字数/电平 |
| `kikusub cue` | `<index> [--with-b] [--evidence DIR]` | 单句详情与单帧/音频导出 | 剥离正文，禁止导出可读帧路径 |
| `kikusub probe` | `--from T1 --to T2 [--step 0.25] [--frames 4 --grid] [--max-width 960] [--audio] [--out DIR]` | 任意时间窗波形 RMS、多帧网格图与 WAV 切片 | 禁止导出帧路径，提示走 `local-llm vision` |
| `kikusub listen` | `<index> [--engine E] [--separate]` | 另一引擎只读重听单句 | 剥离重听正文，仅回状态与字数 |
| `kikusub retry` | `--from T1 --to T2 [--engine E] [--vad whisperseg\|silero] [--threshold T] [--separate [vad_only\|to_asr]] [--whole-clip] [--dry-run\|--apply] [--reject-noisy] [--reject-weak] [--label L]` | 任意区间可调参试探或原子替换写回重识（写回自动做邻句边界避让并联动消除重叠 QA）；`--reject-noisy` 拦截纯拟声/复读/空（不误伤真实短句） | 隐藏候选正文，返回 `quality_flag` 与零正文 `quality` 指标 |

## 3. 精细编辑、提案应用与历史安全网

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub edit` | `<index> [--text T] [--start T1] [--end T2] [--label L]` | 修改单条字幕文本或时间（1-based） | 禁止 `--text` 明文传参，允许改时间 |
| `kikusub retime` | `<index> [--start T1] [--end T2] [--label L]` | 调整单条字幕起止时间 | 正常可用 |
| `kikusub merge` | `<i1> <i2> [...]` | 合并连续多条字幕（一步可撤） | 正常可用 |
| `kikusub split` | `<index> --at <T>` | 在指定时间点拆分一条字幕 | 正常可用 |
| `kikusub delete` | `<i1> [i2 ...]` | 删除一条或多条字幕（一步可撤） | 正常可用 |
| `kikusub insert` | `[--after N] --start T1 --end T2 [--text T] [--label L]` | 插入新字幕 | 禁止 `--text` 明文传参 |
| `kikusub propose` | `{polish\|translate\|structure\|reshape} --file F [--lang L] [--from N --to M] [--apply]` | 提交提案；加 `--apply` 自动打检查点并直接生效 | 建议改走 `local-llm` 或 `relay` |
| `kikusub translate-gap` | `--lang L --file F [--apply]` | 补译回填（只写显式条号，不动已核对译文） | 建议改走 `local-llm` 或 `relay` |
| `kikusub checkpoint` | `<label>` | 在统一历史栈打命名检查点 | 正常可用 |
| `kikusub undo` / `redo` | — | 撤销 / 重做（与软件 `⌘Z` / `⇧⌘Z` 同步） | 正常可用 |
| `kikusub history` | `[--limit N] [--jump ID]` | 查看统一历史栈或跳回指定步骤 | 正常可用 |

## 4. 本地模型（LM Studio `127.0.0.1` 零泄露闭环）

> 所有 `local-llm` 写任务均自带自动 Checkpoint，推荐直接加 `--apply` 避免重复推理；服务端自带单槽互斥锁（并发报 `409`），并在推理前自动释放空闲 ASR 权重，同时将完整交互上下文私密落盘到本地 `local_llm_traces/`（生成离线 `index.html` 供用户查看，Agent 禁止读取正文）。

| 命令 | 常用参数 | 说明 |
| :--- | :--- | :--- |
| `kikusub local-llm status` | `[--base-url U] [--model M]` | 探测本机 LM Studio 模型、上下文档位与 **`vision` 布尔能力** |
| `kikusub local-llm load` | `--context {2048\|4096\|8192} [--base-url U] [--model M]` | 按需卸载并重载到目标上下文档位（同步释放空闲 ASR 显存） |
| `kikusub local-llm vision` | `--from T1 --to T2 [--frames 4] [--kind speech_check\|scene_text\|speaker_switch] [--max-width 768] [--ensure-context]` | 服务端内存抽网格图直发本机 LM Studio，只回脱敏结构化 JSON（纯文本模型前置返回 422 提示） |
| `kikusub local-llm arbitrate` | `<i1> [i2 ...] [--lang ja] [--hint H] [--context 2048] [--apply] [--label L]` | 归集单句/多句深度仲裁（推荐 `2048` 档位，直接 `--apply`） |
| `kikusub local-llm polish` | `[--from N --to M] [--indices 1,5,10-14] [--from-anomalies] [--batch-size 12] [--context 4096] [--dual] [--apply] [--no-partial-save] [--out F] [--label L]` | 稀疏 diff 短批润色（仅输出改后条目，提速 6–10×；支持增量条号与中断保存已完成批次） |
| `kikusub local-llm translate` | `--lang zh-Hans [--src-lang ja] [--from N --to M] [--indices ...] [--only-missing] [--only-stale] [--batch-size 12] [--context 4096] [--apply] [--no-partial-save] [--out F] [--label L]` | 紧凑单行短批翻译并写入平行译文轨（支持 `--only-missing` / `--only-stale` 增量补译与中断保存） |
| `kikusub local-llm anomaly-scan` | `[--from N --to M] [--batch-size 15] [--context 4096] [--out F]` | 本地短批语义异常巡检（结果自动缓存在会话，供 `polish --from-anomalies` 复用，零正文） |
| `kikusub local-llm cancel` | `[--json]` | 协作取消当前运行中的本地短批任务（当前批结束后立即停下并默认保存已完成批次） |
| `kikusub local-llm traces` | `[--limit 30]` | 列出本地 LM Studio 完整交互留痕回放页 `index.html` 路径与统计（零正文） |

## 5. 人工外带中转、交接队列、工程管理与导出

| 命令 | 常用参数 | 说明 |
| :--- | :--- | :--- |
| `kikusub relay export` | `--kind {polish\|translate} [--lang zh-Hans] [--dual] [--by-chapters\|--batch-size 150] [--from N --to M] --out DIR` | 导出分批输入与空壳输出文件 + 源指纹清单（零 stdout 正文） |
| `kikusub relay import` | `--dir DIR [--apply] [--no-save] [--label L]` | 校验用户填回文件（条数/序号/409 指纹/零时间轴篡改）并导入应用 |
| `kikusub handoff` | `{add\|list\|resolve\|delete\|clear}`（`add --from T1 --to T2 --reason R [--tried T]...` 或 `add --file batch.json`） | 登记/查看/解决人耳兜底片段（软件右侧「质检待核 → 人耳交接」可见，登记时自动联动重叠 QA 项为「已转人耳」）；`list --json` 直接返回 `range_tc`、`range_tc_precise` 与 `between_cues.label` |
| `kikusub chapters` | `{list\|set --file F [--label L]}` | 读写工程章节边界（一步可撤） |
| `kikusub glossary` | `{list [--out F] \| add SRC DST [--note N] \| set --file F}` | 读写专名词表（敏感模式用 `list --out` 与 `set --file`，禁用 `add`） |
| `kikusub export srt` | `[--format SRT\|VTT\|TXT\|ASS] [--track source\|target\|both] [--lang zh-Hans] [--from T1 --to T2]` | 导出字幕文件（敏感模式零正文回显） |
| `kikusub export video` | `[--plan-only] [--mode burn\|soft\|copy] [--track source\|target\|both] [--lang zh-Hans] [--preset P] [--resolution R] [--codec h264\|hevc] [--from T1 --to T2]` | 规划或压制带字幕成片 |

## 6. 脱敏模式核心命令 `--json` 字段速查（勿猜键名）

- **`kikusub local-llm status --json`**：`available`, `loaded`, `model`, `context_length`, `max_context_length`, **`vision`**（`true` / `false` / `null`）
- **`kikusub status --json`**：`workspace.cue_count`, `workspace.alt_cue_count`, `workspace.workspace_revision`, `workspace.mode`, **`workspace.translations[lang]`**（`total`/`translated`/`missing`/`stale`/`missing_indices`/`stale_indices`）, `workspace.last_anomaly_scan`, `workspace.active_job`, `workspace.active_local_batch`
- **`kikusub retry --json`**：`cue_count`, `char_count`, **`quality_flag`**（`clean`/`noisy_sfx`/`repetitive`/`weak`/`empty`）, **`quality`**（`effective_char_count`/`punct_only_count`/`sfx_moan_ratio`/`dup_adjacent_count`/`repeat_cue_ratio`）, `short_clip_fallback`, `similarity`, `rejected_reason`
- **`kikusub diff --low-sim --limit 300 --json`**：`stats`（`a_count`, `b_count`, `same`, `diff`, `only_a`, `only_b`）；`items[]` 含 `kind`（`diff`/`only_a`/`only_b`）、`a_index`、`b_index`、`start`、`end`、`ratio`、`a_char_count`、`b_char_count`
- **`kikusub cues --with-b --json`**：`items[]` 含 `i`、`start`、`end`、`raw_dbfs`、`vocals_dbfs`、`char_count`；**加 `--with-b` 才含 `b_char_count`、`b_kind`、`b_ratio`**
- **`kikusub scan-gaps --json`**：`items[]`（含 `range_tc`/`vad_mean`/`raw_dbfs`/`score`）、**`large_gaps[]`**（≥15s 长空档含 `only_b_count`/`only_b_chars`）、**`only_b_clusters[]`**（第二轨独有台词簇）
- **`kikusub diag --json`**：`digest`（含 `wall_s`/`active_api_s`/`cue_trajectory`/`ops_breakdown`/`local_llm`/`anomalies`/`timeline`/`files`），零正文
- **`kikusub handoff list --json`**：`items[]` 含 `id`、`status`、**`range_tc`**（如 `"09:48–09:52"`）、**`range_tc_precise`**（如 `"09:48.614–09:52.494"`）、**`between_cues.label`**（如 `"位于 #162 与 #163 之间"`）、`reason`、`tried_attempts`
