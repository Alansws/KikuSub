# KikuSub CLI 命令速查（`kikusub`）

所有命令均支持全局参数：

- `--json`：输出机器可读 JSON（Agent 默认携带）
- `--runtime <path>`：显式指定 `runtime.json` 路径（默认自动发现运行中的 App）
- `--session <id>`：覆盖会话 ID（也可设环境变量 `KIKUSUB_SESSION`）；用于多工程隔离后台 CLI，不抢占 GUI 当前窗口

所有请求自动附带 `X-Kikusub-Actor: cli`，写操作触发 GUI 1.5–2 秒内增量实时刷新与底栏动态提示。
**所有时间参数（`--from` / `--to` / `--start` / `--end` / `--at`）均原生支持 `MM:SS(.mmm)`（兼容 `MM >= 60` 自动进位）、`HH:MM:SS(.mmm)` 与浮点秒数**（例如 `--from 00:10.656 --to 14:05.930`）。

## 1. 状态、模式与媒体生命周期

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub session` | `new [--json]` | 本地生成独立 CLI 会话 ID（`cli-<12位hex>`）并给出 `export KIKUSUB_SESSION=<id>` 提示，不强依赖 GUI 会话已存在 | 正常返回（零正文） |
| `kikusub project` | `[reset --yes] [--json]` | 工程概览（媒体、条数、digest、模式、`active_scope`、提案）；`reset --yes` 清空当前工程草稿与任务状态（仅用户要求从零重置时使用） | 正常返回（零正文） |
| `kikusub status` | `--json` | 工作区版本号、活跃任务（含 `active_job` / `active_local_batch` ETA 与速率）、`active_scope`、`agent_timeline`、`trace_html`、译文轨覆盖统计（`translations` 含 `missing`/`stale`）、`last_anomaly_scan` | 正常返回（零正文） |
| `kikusub scope` | `{set --chapter C \| set --from T1 --to T2 [--label L] \| show \| clear}` | 锁定/查看/解除会话级活跃作用域；锁定后 `scan-gaps`/`qa`/`diff`/`cues`/`local-llm`/`handoff` 默认聚焦该章 | 正常返回（零正文） |
| `kikusub job` | `{status [ID] \| wait [ID] [--timeout S] [--interval S] \| cancel [ID]}` | 查看、单路阻塞等待（stderr 实时输出速率与 ETA）或取消后台长任务（**严禁多路 `sleep` 轮询**） | 脱敏剥离 `cues`，零正文 |
| `kikusub diag` | `[--run latest\|NAME] [--day] [--list] [--anomalies] [--events]` | 面向 Agent 复盘的结构化运行诊断摘要（默认按当前场次隔离，`--day` 聚合全天同片；含耗时拆解、吞吐与反模式告警） | 物理零正文，全模式可读 |
| `kikusub mode` | `[standard\|sensitive] [--no-remember]` | 查询或切换安全模式（默认按媒体指纹记忆） | 物理隔离开关 |
| `kikusub open` | `<media_path>` | 导入并绑定媒体（同步 GUI 切过去） | 书签备注脱敏 |
| `kikusub transcribe` | `[--engine E] [--dual E2] [--chapter C] [--from T1 --to T2] [--preset P] [--param K=V]... [--separate [vad_only\|to_asr]] [--apply replace\|append\|replace_range] [--async] [--alt-review] [--label L] [--timeout S]` | 发起整片/分章/双引擎转写（默认关闭 Demucs，stderr 输出实测速率与 ETA；`--async` 立即返回 `job_id` 供 `job wait` 等待；返回含 `start_tc`/`end_tc`/`range_tc`） | 仅回统计数字，零正文 |

## 2. 全片防漏、探查与重识

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub scan-gaps` | `[--chapter C] [--from T1 --to T2] [--all] [--min-gap 2.5] [--min-run 0.6] [--max-items 200] [--per-gap-limit N] [--no-vocals] [--sort score\|time]` | 高召回空洞扫描（支持 `--chapter` 与 `active_scope` 继承），同步返回 `large_gaps`、`only_b_clusters` 与 `recommended_next`（存在待核 B 轨时推荐 `qa adopt`） | 仅回时间/dBFS/VAD/条数，零正文 |
| `kikusub qa` | `[list\|adopt\|sync\|mark\|skip\|timeline] [--preset dlsite\|standard] [--align] [--chapter C] [--from T1 --to T2] [--all] [--kind K] [--status S] [--ids ID,...] [--skip-noisy] [--include-weak] [--limit N] [--label L]` | 质检待核队列与时间轴自检：`adopt --chapter C --skip-noisy` 一步采纳干净 B 轨补漏，`sync` 消除过期 pending，`timeline` 默认采用 DLsite 官方规范执行全 11 类时间轴/专名/漏翻/过长体检（无需手传 `--preset`；加 `--align` 一键 0ms 贴齐重叠与极短间隙，单步可撤） | 脱敏剥离正文与 detail，`redacted: true` |
| `kikusub diff` | `[--chapter C] [--from-time T1 --to-time T2] [--all] [--low-sim\|--only-a\|--only-b] [--include-kana-only] [--from N --to M] [--scope S] [--limit N]` | 双引擎 A/B 差异比对（默认折叠片/平假名计算相似度；`--low-sim` 默认跳过 `kana_only` 假冲突，加 `--include-kana-only` 可查看） | 剥离 `text`/`b_text`，留 `a_index`/`b_index`/`ratio`/`kana_only`/`a_char_count`/`b_char_count` |
| `kikusub structure-check` | `[--chapter C] [--from N --to M] [--from-time T1 --to-time T2] [--all] [--batch-size 18]` | 纯规则字幕结构快速体检（检出 `zero_gap_fragment`/`adjacent_dup`/`sliver_cue`，零 LLM 成本，用于决定是否触发 `local-llm structure`） | 全程物理零正文（仅回条号/时长/间隙/原因码） |
| `kikusub cues` | `[--chapter C] [--from-time T1 --to-time T2] [--from N --to M] [--all] [--with-b] [--no-metrics]` | 字幕表 + `raw_dbfs`/`vocals_dbfs` + `start_tc`/`end_tc`（`--from/--to` 为 1-based 条号；带 `--with-b` 时硬卡 50 条分片并同屏返回本窗未处理 `gaps`） | 剥离正文，留条号/时间码/字数/电平（`gaps` 亦脱敏为 `char_count`） |
| `kikusub cue` | `<index> [--with-b]` | 单句详情与电平证据 | 剥离正文 |
| `kikusub probe` | `--from T1 --to T2 [--step 0.25] [--frames 4 --grid] [--max-width 960] [--out DIR]` | 任意时间窗波形 RMS 与多帧网格图（返回同时含 `from_tc`/`to_tc`/`range_tc`） | 禁止导出帧路径，提示走 `local-llm vision` |
| `kikusub retry` | `--from T1 --to T2 [--engine E] [--vad whisperseg\|silero] [--threshold T] [--separate [vad_only\|to_asr]] [--whole-clip] [--dry-run\|--apply] [--save-file] [--reject-noisy] [--reject-weak] [--label L]` | 任意区间可调参试探或原子替换写回重识（默认零碎片不向 `outputs/` 写独立 SRT；自动邻句避让并联动消除重叠 QA；返回含 `start_tc`/`end_tc`/`range_tc`） | 隐藏候选正文，返回 `quality_flag` 与零正文 `quality` 指标 |
| `kikusub rescue` | `{--from T1 --to T2 [--engine whisper\|qwen] \| --from-job JOB_ID \| --token 16HEX} [--adopt L\|R\|M_lvl\|M] [--export-track L,R\|L\|R\|M_lvl\|M] [--out PATH] [--label L] [--timeout S]` | 分声道 4 候选急救（`L` / `R` / `M_lvl` / `M`），默认只读试探绝不改会话；`--from-job` 零重跑复用已有结果并支持 `--adopt`/`--export-track`；Standard 模式下 `--export-track` 支持逗号多轨如 `L,R`（一步导出 `*_L.wav`、`*_R.wav` 并返回 `exports[]` + 兼容 `export`），`--token` 可导出单轨 WAV（`--out` 转绝对路径）；长窗（≥2.5s）短残片（有效字数 ≤4）自动降级为 `review` 防盲目采纳 | 强制 `redacted: true`，剥离 `text`/`cues[].text`/`baseline.text`/`audio_url`/`audio_token`，仅回各轨 `id`/`label`/`cue_count`/`char_count`/`quality`；`--adopt` 可原子写回；`--export-track` / `--token` 硬拒 |

## 3. 精细编辑、提案应用与历史安全网

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub edit` | `<index> [--text T] [--start T1] [--end T2] [--label L]` | 修改单条字幕文本或时间（1-based）；改原文导致译文轨过期时返回 `stale_translations` 与 `hint`（敏感模式仅提示补译不含 `--text`） | 禁止 `--text` 明文传参，允许改时间 |
| `kikusub merge` | `<i1> <i2> [...]` | 合并连续多条字幕（一步可撤） | 正常可用 |
| `kikusub split` | `<index> --at <T>` | 在指定时间点拆分一条字幕 | 正常可用 |
| `kikusub delete` | `<i1> [i2 ...]` | 删除一条或多条字幕（一步可撤） | 正常可用 |
| `kikusub insert` | `[--after N] --start T1 --end T2 [--text T] [--label L]` | 插入新字幕 | 禁止 `--text` 明文传参 |
| `kikusub clean-punct` | `[--chapter C] [--from N --to M] [--from-time T1 --to-time T2] [--all] [--tracks source\|target\|both] [--lang zh-Hans] [--mid delete\|half\|full] [--ellipsis trailing\|all\|keep] [--target-ellipsis trailing\|all\|keep] [--pause half\|wide\|keep] [--no-collapse] [--dry-run\|--apply] [--label L]` | 内核化双轨标点清理（`--pause` 默认 `half` 单半角空格对齐官方 SRT；清行尾 `！？!?` 前省略号、中文半角问叹转全角、句中单 `…` 规范为 `……`；双轨单步可撤且译文 `stale == 0`） | 物理零正文回显，仅回统计计数（`redacted: true`） |
| `kikusub clean-fillers` | `[--chapter C] [--from N --to M] [--from-time T1 --to-time T2] [--all] [--tier safe\|all] [--indices 12,40-44] [--dry-run\|--apply] [--label L]` | 句首语气词清理（只删 `あっ / あー / んっ / ちゅ…` 这类没有实义的气声；**时间码一条不动**，V1 只改文本；一步压入统一历史栈；`--indices` 是 1-based，供人审后只应用选中条号） | 零正文回显，`--json` 只回结构与统计，不回 `hits` / `samples` |
| `kikusub fillers` | `{list\|add\|mute\|unmute\|remove} [term]` | 用户句首词表读写：`add` **没有 `--tier`**（新加的词一律归安全档），要「加了但不删」用 `mute` | `list` 只回条数；`add` 明文参数被拒（与 `glossary add` 同守卫） |
| `kikusub propose` | `{polish\|translate\|structure\|reshape} --file F [--lang L] [--from N --to M] [--apply]` | 提交提案；`translate` 提交后自动执行风格库零-token 质检并在 JSON 返回 `style_warnings`/`style_warning_count`（敏感模式脱敏仅回 `i`/`kind`）；加 `--apply` 自动打检查点并直接生效 | 建议改走 `local-llm` 或 `relay` |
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
| `kikusub local-llm vision` | `--from T1 --to T2 [--frames 4] [--kind speech_check\|scene_text\|speaker_switch] [--max-width 768] [--ensure-context]` | 服务端内存抽网格图直发本机 LM Studio，返回脱敏结构化 JSON（含 `text_frames` 与 `ocr_recommended`；纯文本模型前置返回 422 提示） |
| `kikusub local-llm vision-ocr` | `--from T1 --to T2 [--apply] [--prefix P] [--max-calls 0] [--no-replace-empty] [--no-vision-fallback] [--max-edge 1280] [--step 0.5] [--no-resolve-handoff] [--handoff-id ID] [--ensure-context]` | 画面文字多段定位 + 1280px 无水印高清单帧 OCR。**动态实拍镜头里连续多张解说卡**（如 30s 内 5 张）会按 macOS 原生 Apple Vision 逐帧识别切出各自的出现/隐藏时间（误差 ≤0.25s），再逐段优选代表帧送 VLM 精校；滤除角标/台标/编码水印，防音频碰撞，译文保序单步可撤，联动消化视觉/静音 handoff；敏感模式零正文。`--max-calls 0`（默认）按文字卡数自动分配；选区内**空占位字幕块**默认原地替换成多条（`--no-replace-empty` 关闭） |
| `kikusub local-llm structure` | `[--chapter C] [--from N --to M] [--from-time T1 --to-time T2] [--all] [--full] [--batch-size 18] [--context 4096] [--apply] [--out F] [--label L]` | 本地模型局部结构整理（默认仅扫 `structure-check` 可疑窗口，零碎片直接跳过；只放行 `merge`/`delete`/`replace_text`，经 `ai_structure` 唯一校验层单步写回可撤） |
| `kikusub local-llm arbitrate` | `<i1> [i2 ...] [--chapter C] [--lang ja] [--hint H] [--context 2048] [--apply] [--label L]` | 归集单句/多句深度仲裁（推荐 `2048` 档位，直接 `--apply`；内置读音防脑补与防邻句重复守卫） |
| `kikusub local-llm polish` | `[--chapter C] [--from-time T1 --to-time T2] [--from N --to M] [--indices 1,5,10-14] [--from-anomalies] [--all] [--force-overwrite] [--batch-size 12] [--context 4096] [--dual] [--apply] [--async] [--no-partial-save] [--out F] [--label L]` | 稀疏 diff 短批润色（支持 `--chapter` 与跨章 409 防误覆护栏；自动实时推送进度计数器/ETA 到 GUI 抽屉；`--async` 立即返回 `batch_id`） |
| `kikusub local-llm translate` | `--lang zh-Hans [--chapter C] [--from-time T1 --to-time T2] [--src-lang ja] [--from N --to M] [--indices ...] [--only-missing] [--only-stale] [--all] [--force-overwrite] [--batch-size 12] [--context 4096] [--apply] [--async] [--no-partial-save] [--out F] [--label L]` | 紧凑单行短批翻译并写入平行译文轨（默认推荐 `--chapter` + `--only-missing --only-stale`；裸覆盖已有译文会被 409 硬拦截；`--async` 立即返回 `batch_id`） |
| `kikusub local-llm wait` | `[batch_id] [--timeout 1800] [--interval 2.0] [--out F] [--quiet]` | 单路轮询 `GET /api/ai/local-batch/status` 等待异步本地短批完成并写 `--out`（`error`/`idle`/超时非零退出） |
| `kikusub local-llm anomaly-scan` | `[--chapter C] [--from-time T1 --to-time T2] [--from N --to M] [--all] [--batch-size 15] [--context 4096] [--out F]` | 本地短批语义异常巡检（结果自动缓存在会话，供 `polish --from-anomalies` 复用，零正文） |
| `kikusub local-llm cancel` | `[--json]` | 协作取消当前运行中的本地短批任务（当前批结束后立即停下并默认保存已完成批次） |
| `kikusub local-llm traces` | `[--limit 30]` | 列出本地 LM Studio 完整交互留痕回放页 `index.html` 路径与统计（零正文） |

## 5. 人工外带中转、交接队列、工程管理与导出

| 命令 | 常用参数 | 说明 |
| :--- | :--- | :--- |
| `kikusub relay export` | `--kind {polish\|translate} [--lang zh-Hans] [--dual] [--by-chapters\|--batch-size 150] [--from N --to M] --out DIR` | 导出分批输入与空壳输出文件 + 源指纹清单（零 stdout 正文） |
| `kikusub relay import` | `--dir DIR [--apply] [--no-save] [--label L]` | 校验用户填回文件（条数/序号/409 指纹/零时间轴篡改）并导入应用 |
| `kikusub handoff` | `{add\|list\|resolve\|delete\|clear}`（`list [--chapter C] [--from T1 --to T2] [--all]`；`add --from T1 --to T2 --reason R [--tried T]... [--skip-ear]` 或 `add --file batch.json [--skip-ear]`） | 登记/查看/解决人耳兜底片段（Standard 模式前置多模态试听门禁 `HANDOFF_EAR_REQUIRED`，纯文本 Agent 显式加 `--skip-ear`；Sensitive 模式不触发。支持按章节过滤，返回 `shown`/`total_all`/`chapter_title`/`range_tc`/`range_tc_precise`/`between_cues.label`） |
| `kikusub chapters` | `{list \| set --file F \| add --from T1 [--to T2] [--title S] [--auto-renumber] \| rename ID --to S \| remove ID \| renumber [--all] \| split ID --at T}` | 原子读写工程章节边界（全部写操作单步入统一历史栈、支持 `kikusub undo` 撤回并自动同步活跃作用域标题；`list --json` 自带 `start_tc`/`end_tc`/`range_tc`、`out_of_order_numbers`、`uncovered_gaps` 及实时 `coverage`） |
| `kikusub glossary` | `{list [--out F] \| add [SRC DST] [--canonical C] [--target T] [--alias A]... [--alias-only] [--note N] \| set --file F \| scan \| apply}` | 读写与应用**本片**专名词表（支持 `--canonical`/`--target` 无位置参数写法与 `--alias-only`；`set --file` 同时兼容 `entities`（允许空 `target`）与 `entries` 并透传 `scope`；`scan` / `apply` 默认面向全片生效，不接受 `--chapter`；敏感模式用 `list --out` 与 `set --file`，禁用 `add`） |
| `kikusub lexicon` | `search [QUERY] [--kind K] [--limit N] [--out F]` / `add --term T [--reading R] [--romaji R] [--meaning M] [--preferred Z] [--wrong W1,W2] [--example JP] [--example-zh ZH] [--source S] [--kind mishearing\|chunk\|term]` / `add --file F` / `export --out F [--format json\|csv]` / `match [--chapter C] [--from N --to M] [--from-time T1 --to-time T2] [--all] [--file F]` | **跨片**个人词库（可搜、可积累、含例句，是提示不是法条）。`add` 的假名留空会用罗马音自动补；`search` 多字段子串（人翻找），`match` **只认 `term` 与 `wrong_forms`**（给提示词 / Agent，最短 ≥2、ASCII 词边界、Top 30）；`export` 必须给 `--out`，响应只回路径与条数 | `search`/`match`/`export` 只回条数与 id 摘要（`redacted: true`）；`add` 明文参数被拒，只许 `--file` |
| `kikusub export srt` | `[--chapter C] [--format SRT\|VTT\|TXT\|ASS] [--track source\|target\|both] [--lang zh-Hans] [--from T1 --to T2] [--keep-absolute]` | 导出字幕文件（分章/片段默认归零 `timeline=clip_relative` 配切片视频，加 `--keep-absolute` 保留原片绝对时间轴；敏感模式零正文回显；返回含 `timeline`/`first_cue_tc`/`last_cue_tc`/`start_tc`/`end_tc`/`range_tc`） |
| `kikusub export video` | `[--plan-only] [--chapter C] [--mode burn\|soft\|copy] [--track source\|target\|both] [--lang zh-Hans] [--preset P] [--resolution R] [--codec h264\|hevc] [--from T1 --to T2]` | 规划或压制带字幕成片 |

## 6. 脱敏模式核心命令 `--json` 字段速查（勿猜键名）

- **`kikusub local-llm status --json`**：`available`, `loaded`, `model`, `context_length`, `max_context_length`, **`vision`**（`true` / `false` / `null`）
- **`kikusub local-llm vision --json`**：`mouth_moving`, `speech_likely`, `scene_changed`, `has_onscreen_text`, `onscreen_text`（敏感模式固定 `null`）, **`text_frames`**（1-based 命中帧号数组）, **`ocr_recommended`**（`has_onscreen_text && !speech_likely`）, `speaker_switched`, `confidence`, `range_tc`, `trace_html`
- **`kikusub local-llm vision-ocr --json`**：`mode`（`static_plateau` / `vision_timeline` / `dynamic_grid`）, `vision_runs`（Apple Vision 切出的文字卡段数）, `found`, `inserted`, `applied`, `vlm_calls`, `truncated_by_budget`（候选多于调用上限，后半段未精校）, `vlm_verified`（`false` = 本机模型没参与，文本来自 Apple Vision 多帧共识）, `replaced_empty_cues`（被原地替换的空占位块数）, `skipped_collisions`, `handoff_resolved`, `handoff_resolved_ids`, `segments[]`（敏感模式零正文，仅含 `start`/`end`/`start_tc`/`end_tc`/`range_tc`/`text_kind`/`language`/`char_count`/`line_count`/`confidence`/`applied`/`cue_index`）, `redacted`, `cue_count`, `trace_html`
- **`kikusub status --json`**：`workspace.cue_count`, `workspace.alt_cue_count`, `workspace.workspace_revision`, `workspace.mode`, `workspace.active_scope`, **`workspace.translations[lang]`**（`total`/`translated`/`missing`/`stale`/`missing_indices`/`stale_indices`）, `workspace.last_anomaly_scan`, `workspace.active_job`（含 `elapsed_s`/`eta_s`/`rate_label`/`scope_label`/`model`/`cancelable`）, `workspace.active_local_batch`（含 `done_batches`/`total_batches`/`current_range`/`changed_so_far`/`split_recoveries`/`eta_s`）, `workspace.agent_timeline[]`, `workspace.trace_html`
- **`kikusub chapters list --json`**：`marks[]` / `chapters[]` 均含 `id`、`title`、`start`、`end`、**`start_tc`**、**`end_tc`**、**`range_tc`** 与 `coverage`（`cue_from`/`cue_to`/`cue_count`/`translated_count`/`missing_count`/`stale_count`/`handoff_pending`/`qa_pending`）；顶层另含 `out_of_order_numbers`、`uncovered_gaps[]`、`active_scope`
- **`kikusub retry --json`**：`range`（含 `start_tc`/`end_tc`/`range_tc`）, `cue_count`, `char_count`, **`quality_flag`**（`clean`/`noisy_sfx`/`repetitive`/`weak`/`empty`）, **`quality`**（`effective_char_count`/`punct_only_count`/`sfx_moan_ratio`/`dup_adjacent_count`/`repeat_cue_ratio`）, `short_clip_fallback`, `similarity`, `rejected_reason`（轻声空档降阈值探测用 `retry --threshold <val>`，`rescue` 不走 VAD）
- **`kikusub qa garble --json`**：`errors[]`, `warnings[]`（含跨行促音拆字警告 `split_sokuon_boundary`，附 `next_cue_index`；不阻塞任何门禁）, `counts`（`error`/`warn`/`total`/`exempted`）, `scope`, `sensitive`, `redacted`；传 `--dismiss <1,5,10-12>` 按稳定 `cue.id` 放行，传 `--reset-dismiss` 清空本会话放行
- **`kikusub qa triage [--auto-adopt] [--top-gaps 15] --json`**：QA v2 统一分诊（`--auto-adopt` 一步采纳干净补漏并压入撤销栈）；返回 `version: 2`, `ready_for_translate`, `blockers`（`garble_errors` / `glossary_missing_target_count`）, `advisories`（`ensemble_clean` / `ensemble_pending`（仅 `clean`/`weak`）/ `garble_warnings` / `acoustic_gaps` Top-K 高优前置 / `high_priority_gaps_count`）, `next_action`（含 `resolve_pending_qa`）, `auto_adopt`（传 `--auto-adopt` 时）, `sensitive`, `redacted`
- **`kikusub qa final --json`**：`version: 2`, `passed`（全绿为 `true`）, `source_only`, `scope`, `checks`（`garble` / `glossary` / `timeline` / `translation_and_style` / `pending_qa`（高置信待核销项）五项或含声学汇总共六项硬门禁 + `acoustic_gaps` advisory）, `blockers[]`（含 `check`/`count`/`message`/`fix`）, `blocking_reasons[]`, `advisories`（`acoustic_gaps_total` / `high_priority_gaps_count` / `ensemble_pending_count` / `garble_warning_count` / `timeline_warning_count` / `ensemble_clean_count` / `handoff_count`）, `sensitive`, `redacted`
- **`kikusub propose translate` 硬门禁**：默认拦截词表空 `target`（可用 `--allow-missing-glossary` 显式放行）与提交条号区间内 `garble error`（可用 `--allow-unreviewed` 显式放行；声学空档 `missed` 已降级为 `advisory` 不再阻断翻译）；返回 JSON 含软提醒 `source_mismatch_warnings`、`prompt_freshness_warning` 及可选非阻断提醒 `glossary_empty_advisory`（词表为空且冷启动发现高频候选专名时触发，敏感模式脱敏只回计数 `candidate_count`）
- **`kikusub rescue --json`**：`job_id`, `reused_job`, `applied`, `engine`, `range`（含 `start_tc`/`end_tc`/`range_tc`）, `channels`, `channel_stats`（`channels`/`dominant`/`effective_dominant`/`L_dbfs`/`R_dbfs`/`pan_db`，归一化前电平，敏感模式保留）, **`next_action`**（`adopted`/`listen_exported`/`adopt`/`tier3_ear`/`skip_empty`/`review`）, **`recommended_track`**, **`decision_reason`**, **`export_hint`**（Standard 模式下 `next_action == "tier3_ear"`、双耳均 `clean` 但文本相似度 `< 0.45` 分歧较大、或长窗短残片降级 `review` 时返回；双声道统一推 `--export-track L,R`，单声道回退单轨；Sensitive 模式绝不返回）, `b_track`（`exists`/`engine`/`text`/`char_count`；敏感模式剥离 `text`）, `elapsed`, `candidate_count`, `candidates[]`（每项含 `id`/`label`/`recipe`/`cue_count`/`char_count`/`quality`（含纯整数 `effective_char_count`）；Standard 模式附 `audio_url` 与 `audio_token`；敏感模式剥离 `text`/`cues`/`audio_url`/`audio_token`）, `baseline`（敏感模式仅 `char_count`）, `adopted`/`inserted`/`removed`/`checkpoint_label`/`qa_synced`（传 `--adopt` 时，位于顶层）, `exports[]`（传 `--export-track` 时，每项含 `track`/`ok`/`exported_path`/`filename`/`exported_size`/`token`）与兼容单数 `export`（等于 `exports[0]`；纯 `--token` 导出时直接作为顶层返回）, `mode`/`redacted`（敏感模式）
- **`kikusub diff --low-sim --limit 300 --json`**：`stats`（`a_count`, `b_count`, `same`, `diff`, `only_a`, `only_b`）；`items[]` 含 `kind`（`diff`/`only_a`/`only_b`）、`a_index`、`b_index`、`start`、`end`、`ratio`、`a_char_count`、`b_char_count`
- **`kikusub cues --json`**：顶层字段为 `total` / `from` / `to` / **`items`**（注意列表键名是 **`items`** 而非 `cues`）。每项含 `i`、`start`、`end`、`start_tc`、`end_tc`、`raw_dbfs`、`vocals_dbfs`（敏感模式剥离 `text` 留 `char_count`）；**纯文本读取优先加 `--no-metrics`** 避免全片 WAV 电平计算耗时；**加 `--with-b` 时硬卡 50 条分片**，顶层另含 `with_b_limit`（50）、`truncated`、`has_more`、`next_from`、`remaining`、本窗未处理 **`gaps[]`**（`id`/`kind`/`start`/`end`/`start_tc`/`end_tc`/`duration`/`text` 及可选 `reason` 如 `"burst-cluster"` 与 `sub_spans` `[{start, end, start_tc, end_tc, dur, channel}]`；`sub_spans` 在常规与敏感模式下均保留，敏感模式剥离 `text` 留 `char_count`）与双引擎分歧簇 **`divergence_clusters[]`**（连续 ≥3 条低相似度/非对称分歧且窗口拼接相似度 `< 0.40`，每项含 `from_i`/`to_i`/`count`/`start`/`end`/`start_tc`/`end_tc`/`window_similarity`，常规与敏感模式均零正文），每项另含 `b_text`（敏感模式为 `b_char_count`/`b_ratio`）、`b_kind` 与可选 `b_flag`（`"asymmetric_diff"`，常规与敏感模式均保留）
- **`kikusub glossary list --json`**：`entities[]`、`entries[]`、`missing_target_count`（`standard` 与 `sensitive` 均返回）、`missing_target_canonicals[]`（仅非敏感模式）、`warning`（存在未译词条时提示）
- **`kikusub scan-gaps --json`**：`items[]`（含 `range_tc`/`vad_mean`/`raw_dbfs`/`score`）、**`large_gaps[]`**（≥15s 长空档含 `only_b_count`/`only_b_chars`）、**`only_b_clusters[]`**（第二轨独有台词簇）
- **`kikusub diag --json`**：`digest`（含 `wall_s`/`active_api_s`/`cue_trajectory`/`ops_breakdown`/`local_llm`/`anomalies`/`timeline`/`files`），零正文
- **`kikusub clean-punct --apply --json`**：`applied`, `dry_run`, `tracks`, `lang`, `range`, `total_in_scope`, `changed_source`, `changed_target`, `end_marks`, `mid_marks`, `skipped`, `rebased_count`, `stale_count`, `redacted`（敏感模式省略 `samples`，物理零正文）
- **`kikusub clean-fillers --json`**：`applied`, `dry_run`, `tier`, `range`, `total_in_scope`, `hit_count`, `changed[]`, `applied_indices[]`, `removed_count`, `requested_indices[]`（只在传了 `--indices` 时出现，1-based）, `label`, `can_undo`, `words`（`extra`/`muted` 条数）, `mode`, `redacted`；常规模式另含 `hits[]`（`index`/`index_1based`/`before`/`after`/`removed`）与 `samples[]`，敏感模式这两个字段整块省略
- **`kikusub fillers list --json`**：`extra[]`, `muted[]`, `extra_count`, `muted_count`, `builtin`（`safe_count`/`sensitive_count`）, `redacted`；敏感模式下两个数组恒为空、只留计数
- **`kikusub lexicon search --json`**：`query`, `items[]`（`term`/`reading`/`romaji`/`wrong_forms`/`meaning`/`preferred_zh`/`examples`/`kind`/`hits`…）, `total`, `out_file`（传了 `--out` 时）；敏感模式只含 `query_len`, `count`, `total`, `ids[]`, `redacted`
- **`kikusub lexicon add --json`**：`id`, `term`, `reading`（罗马音自动补出来的那个）, `romaji`, `wrong_forms[]`, `kind`, `count`；`--file` 导入时改回 `imported`/`skipped`/`count`/`source`
- **`kikusub lexicon match --json`**：`count`, `total`, `items[]`（`id`/`term`/`matched`/`kind`/`count`/`preferred_zh`）, `mode`, `redacted`；敏感模式下 `term` 与 `matched` 恒为空、`preferred_zh` 整块省略
- **`kikusub lexicon export --json`**：`path`, `format`, `count`, `bytes`, `mode`, `redacted`（**没有 `items`**：正文只在那份文件里）
- **`kikusub export srt --json`**：`path`, `name`, `format`, `count`, `track`, `lang`, `clip`, **`timeline`**（`clip_relative` / `absolute`）, **`first_cue_tc`**, **`last_cue_tc`**, `start_tc`, `end_tc`, `range_tc`
- **`kikusub handoff list --json`**：`items[]` 含 `id`、`status`、**`range_tc`**（如 `"09:48–09:52"` 或长片 `"02:21:48–02:22:00"`）、**`range_tc_precise`**（如 `"09:48.614–09:52.494"`）、**`between_cues.label`**（如 `"位于 #162 与 #163 之间"` 或 `"包含 #424（位于 #423 与 #425 之间）"`）、`reason`、`tried_attempts`

## 7. 批量队列、风格记忆库、台本对齐、云端 AI 与系统命令（2026-12-18 补全）

| 命令 | 常用子命令 / 参数 | 说明 / 敏感模式口径 |
| :--- | :--- | :--- |
| `kikusub batch` | `list \| probe \| enqueue [--steps ...] [--paused] \| pause \| resume \| retry \| retry-failed \| update \| config \| reorder \| remove \| clear --failed\|--finished \| wait` | 多片批量队列全控（`enqueue` 默认不传 `--steps` 走后端极简 `["transcribe"]`） |
| `kikusub system` | `memory \| release [--no-llm] [--no-tts] \| warmup \| unload-llm [--managed-only] \| storage \| prune [--key K] \| engines \| params [--engine E]` | 统一内存监控、一键释放、存储盘点清理与引擎参数查询；另附 `kikusub report [--job-id ID]` |
| `kikusub job` | `status [ID] \| wait [ID] \| cancel [ID] \| pause [ID] \| resume [ID]` | 新增导出编码暂停/恢复 |
| `kikusub style` | `status \| profiles create\|update [--banned-zh ...] [--forbid-mid-ellipsis\|--allow-mid-ellipsis]\|delete\|activate \| add --file F \| import --file F [--profile P] \| delete ID \| pin ID [--unpin] \| batch-move --ids ... --to P [--copy] \| batch-pin --ids ... [--unpin] \| term-pref add\|delete \| candidates \| preview \| mine \| distill \| distill-local \| dedupe \| export --out F [--profiles p1,p2] \| undo \| redo` | 翻译风格记忆库全控（`profiles update` 支持仅传 `--id` 局部更新；`export --profiles` 仅支持 json 且敏感模式置 `0o600`；`candidates` 透出 `skipped_source_changed`）；敏感模式仅返回计数/分组名，禁用明文 `term-pref add` / `--banned-zh` |
| `kikusub prompts` | `list \| render [--kind translate\|polish] [--lang L] [--mode single\|dual] [--template-id ID] [--from N --to M] [--indices ...] [--style-profile auto\|off\|P] [--out F] \| create --name N --category C --file F [--dry-run] [--allow-missing-placeholder] \| update ID [--dry-run] [--allow-missing-placeholder] \| select ID [--category C] \| delete ID \| reset ID` | 提示词模板库 CRUD、切换与渲染；`translate` 未传 `--style-profile` 时默认 `auto` 自动注入活跃分组且风格块插在待译 SRT 之前；`create`/`update` 默认校验 `{{SRT}}` 或 `{{SRT_A}}`+`{{SRT_B}}` 占位符 |
| `kikusub glossary` | 在 `list/add/set` 基础上新增：`discover [--limit 40] [--repeat 2] \| scan [--threshold 0.72] \| apply [--indices ...] [--no-targets] \| extract \| extract-prompt [--out F] \| global list\|set\|promote\|match` | 专名词表 v2；敏感模式仅回计数或落文件 |
| `kikusub script` | `parse (--file F \| --text S) [--keep-brackets\|--keep-sfx\|--keep-speakers\|--keep-separators] [--out F] \| align (--file F \| --text S) [--preset standard\|dlsite] [--keep-*] [--reuse-cues] [--separate] [--max-chunk S]` | 台本清洗与强制对齐（默认同步等待并输出 `matched_lines`/`unmatched`/`extra_speech`/`qa_pending` 与下一步 `qa timeline`）；敏感模式禁用 `--text` |
| `kikusub translate` | `list [--from N --to M] [--indices ...] [--include-initial] \| edit INDEX --lang L --text S \| import --lang L --file F \| replace --lang L (--find A --replace B [--apply] \| --file F) \| undo --lang L \| delete --lang L` | 译文轨切片列表、精简单句编辑（`?compact=1`，同文本提交亦清 `stale`）与整轨替换；敏感模式禁用明文 `--text`/`--find`/`--replace` |
| `kikusub alt` | `status \| import PATH \| promote [--mode auto\|range\|all] [--keep-alt] \| clear` | B 轨导入与转正；敏感模式不回显正文 |
| `kikusub uncertain` | `list [--status open\|reviewed\|needs_human\|all] [--with-context N] [--include-rules] [--chapter C] [--from N --to M] \| mark INDEX [--on\|--off] [--note S] [--status S] \| note TARGET --text S \| export-clips --out DIR [--status open] [--pad 0.5] [--merge-gap 2.0] \| apply --file F [--lang L] [--label L] \| clear [--only-reviewed]` | 疑难句 v2 协同工作流（人工备注、富列表，推荐 `--with-context 10`（上限 10）、聚窗切 `L,R` 归一化 WAV、全校验原子批改、`--only-reviewed` 一键验收）；`apply --file` 字段契约：`i\|cue_id, ja_after?, zh_after?, start?, end?, status, agent_note`（严禁 `text`/`translation`，`extra="forbid"` 拦截 422；走 `?compact=1` 零正文精简返回）；敏感模式严格脱敏（含剥离词表与规则正文），`export-clips` 403 硬拒 |
| `kikusub cues-import / replace-all / draft / bookmark` | `cues-import PATH`、`replace-all --find A --replace B [--apply]`、`draft status\|save\|restore`、`bookmark get\|set\|clear` | 核对台高频编辑原语；敏感模式禁用明文替换与正文回显 |
| `kikusub ai` | `config \| test \| models \| arbitrate INDEX [--hint H] \| translate-cue INDEX --lang L \| run --kind polish\|translate [--lang L] [--dst-lang L] [--src-lang ja] [--mode single\|dual] [--from N --to M] [--chunk-cues K] [--indices ...]` | 云端 AI 通道（Key 通过环境变量 `KIKUSUB_AI_KEY` 传入；自动脱敏 `api_key`，敏感模式禁明文 `--hint` 与正文回显） |
| `kikusub export` | 新增：`options \| presets list\|save\|delete \| estimate \| audio-clip --from T1 --to T2 [--pad 0.5] [--split-lr] [--normalize] [--plan-only] [--out F]` | 导出预设、体积预估与 WAV 音频切片（支持 `--split-lr` 拆声道与 `--normalize`；敏感模式经 `X-Kikusub-Actor: cli` 403 硬拒） |
| `kikusub lexicon` | 新增：`update --file F [--dry-run] \| add --file F --dry-run \| delete ID \| batch-delete --ids ... \| autofill TERM \| merge KEEP DROP... \| batch-tag --ids ... --tags ... --mode add\|remove \| tags rename\|delete\|migrate-brackets \| family tree\|suggest\|link\|ignore\|ignore-all \| near-forms [--limit N] \| backfill-romaji \| capture-clip (--card-id ID (--cue N \| --start S --end E) \| --file F) [--example-index I] [--no-bind] \| review-queue \| review-grade ID GRADE \| undo \| redo` | 个人词库深度整理、词族/标签重构与原声切条回写；敏感模式禁明文 `--from`/`--to`/`--tag`/`--tags` 且仅回 id/计数摘要 |
| `kikusub backup` | `list [--domain D] [--limit N] \| create [--domain D] [--label L] \| restore D ID --yes \| delete D ID --yes` | 全局资产持久化快照与可逆回滚（域：`all\|lexicon\|style\|prompts\|glossary_global`；仅返回元数据与计数摘要，恢复前自动打 `pre_restore` 备份） |
