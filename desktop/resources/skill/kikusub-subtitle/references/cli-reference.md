# KikuSub CLI 命令速查（`kikusub`）

所有命令均支持全局参数：

- `--json`：输出机器可读 JSON（Agent 默认携带）
- `--runtime <path>`：显式指定 `runtime.json` 路径（默认自动发现运行中的 App）

所有请求自动附带 `X-Kikusub-Actor: cli`，写操作触发 GUI 1.5–2 秒内增量实时刷新与底栏动态提示。

## 1. 状态、模式与媒体生命周期

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub project` | `--json` | 工程概览（媒体、条数、digest、模式、提案） | 正常返回（零正文） |
| `kikusub status` | `--json` | 工作区版本号、活跃任务、Agent 动态、提案状态 | 正常返回（零正文） |
| `kikusub mode` | `[standard\|sensitive] [--no-remember]` | 查询或切换安全模式（默认按媒体指纹记忆） | 物理隔离开关 |
| `kikusub open` | `<media_path>` | 导入并绑定媒体（同步 GUI 切过去） | 书签备注脱敏 |
| `kikusub transcribe` | `[--engine E] [--dual E2] [--preset P] [--param K=V]... [--separate [vad_only\|to_asr]] [--from S --to E] [--apply replace\|append\|replace_range] [--alt-review] [--label L]` | 发起整片/区间/双引擎/人声分离转写并跟踪进度（支持 `qwen`/`whisper`/`firered`/`parakeet`） | 仅回统计数字，零正文 |

## 2. 全片防漏、探查与重识

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub scan-gaps` | `[--from S --to E] [--min-gap 2.5] [--min-run 0.6] [--max-items 200] [--per-gap-limit N] [--no-vocals] [--sort score\|time]` | 高召回全片/区间空洞扫描（补齐 `<8s` 盲区） | 仅回时间/dBFS/VAD，零正文 |
| `kikusub qa` | `[--kind K] [--limit N]` | 质检待核队列（`missed`/`suspect`/`coverage` 等） | 脱敏剥离正文，`redacted: true` |
| `kikusub diff` | `[--low-sim\|--only-a\|--only-b] [--from N --to M] [--scope S] [--limit N]` | 双引擎 A/B 差异比对（按相似度升序） | 剥离 `text`/`b_text`，留 `ratio` 与字数 |
| `kikusub cues` | `[--from N --to M] [--with-b] [--no-metrics]` | 字幕表 + `raw_dbfs`/`vocals_dbfs` | 剥离正文，留条号/时间/字数/电平 |
| `kikusub cue` | `<index> [--with-b] [--evidence DIR]` | 单句详情与单帧/音频导出 | 剥离正文，禁止导出可读帧路径 |
| `kikusub probe` | `--from S --to E [--step 0.25] [--frames 4 --grid] [--max-width 960] [--audio] [--out DIR]` | 任意时间窗波形 RMS、多帧网格图与 WAV 切片 | 禁止导出帧路径，提示走 `local-llm vision` |
| `kikusub listen` | `<index> [--engine E] [--separate]` | 另一引擎只读重听单句 | 剥离重听正文，仅回状态与字数 |
| `kikusub retry` | `--from S --to E [--engine E] [--vad whisperseg\|silero] [--threshold T] [--separate [vad_only\|to_asr]] [--whole-clip] [--dry-run\|--apply] [--label L]` | 任意区间可调参试探或原子替换写回重识 | 隐藏候选正文，留条数/字数/轻声命中/相似度 |

## 3. 精细编辑、提案应用与历史安全网

| 命令 | 常用参数 | 说明 | `sensitive` 模式行为 |
| :--- | :--- | :--- | :--- |
| `kikusub edit` | `<index> [--text T] [--start S] [--end E] [--label L]` | 修改单条字幕文本或时间（1-based） | 禁止 `--text` 明文传参，允许改时间 |
| `kikusub retime` | `<index> [--start S] [--end E] [--label L]` | 调整单条字幕起止时间 | 正常可用 |
| `kikusub merge` | `<i1> <i2> [...]` | 合并连续多条字幕（一步可撤） | 正常可用 |
| `kikusub split` | `<index> --at <sec>` | 在指定秒数处拆分一条字幕 | 正常可用 |
| `kikusub delete` | `<i1> [i2 ...]` | 删除一条或多条字幕（一步可撤） | 正常可用 |
| `kikusub insert` | `[--after N] --start S --end E [--text T] [--label L]` | 插入新字幕 | 禁止 `--text` 明文传参 |
| `kikusub propose` | `{polish\|translate\|structure\|reshape} --file F [--lang L] [--from N --to M] [--apply]` | 提交提案；加 `--apply` 自动打检查点并直接生效 | 建议改走 `local-llm` 或 `relay` |
| `kikusub translate-gap` | `--lang L --file F [--apply]` | 补译回填（只写显式条号，不动已核对译文） | 建议改走 `local-llm` 或 `relay` |
| `kikusub checkpoint` | `<label>` | 在统一历史栈打命名检查点 | 正常可用 |
| `kikusub undo` / `redo` | — | 撤销 / 重做（与软件 `⌘Z` / `⇧⌘Z` 同步） | 正常可用 |
| `kikusub history` | `[--limit N] [--jump ID]` | 查看统一历史栈或跳回指定步骤 | 正常可用 |

## 4. 本地无审查模型（LM Studio `127.0.0.1` 零泄露闭环）

| 命令 | 常用参数 | 说明 |
| :--- | :--- | :--- |
| `kikusub local-llm status` | `[--base-url U] [--model M]` | 探测本机 LM Studio 已加载模型与上下文档位 |
| `kikusub local-llm load` | `--context {2048\|4096\|8192} [--base-url U] [--model M]` | 按需卸载并重载到目标上下文档位 |
| `kikusub local-llm vision` | `--from S --to E [--frames 4] [--kind speech_check\|scene_text\|speaker_switch] [--max-width 768] [--ensure-context]` | 服务端内存抽网格图直发本机 LM Studio，只回脱敏结构化 JSON |
| `kikusub local-llm arbitrate` | `<i1> [i2 ...] [--lang ja] [--hint H] [--context 2048] [--apply] [--label L]` | 归集单句/多句仲裁（推荐 `2048` 档位） |
| `kikusub local-llm polish` | `[--from N --to M] [--batch-size 12] [--context 4096] [--dual] [--apply] [--no-save] [--label L]` | 短批润色（固定词表前缀 + 3 句滚动上文，零正文回传） |
| `kikusub local-llm translate` | `--lang zh-Hans [--src-lang ja] [--from N --to M] [--batch-size 12] [--context 4096] [--apply] [--no-save] [--label L]` | 短批翻译并写入平行译文轨（零正文回传） |
| `kikusub local-llm anomaly-scan` | `[--from N --to M] [--batch-size 15] [--context 4096]` | 本地短批语义异常巡检，仅回异常条号与原因码 |

## 5. 人工外带中转、交接队列、工程管理与导出

| 命令 | 常用参数 | 说明 |
| :--- | :--- | :--- |
| `kikusub relay export` | `--kind {polish\|translate} [--lang zh-Hans] [--dual] [--by-chapters\|--batch-size 150] [--from N --to M] --out DIR` | 导出分批输入与空壳输出文件 + 源指纹清单（零 stdout 正文） |
| `kikusub relay import` | `--dir DIR [--apply] [--no-save] [--label L]` | 校验用户填回文件（条数/序号/409 指纹/零时间轴篡改）并导入应用 |
| `kikusub handoff` | `{add\|list\|resolve\|delete\|clear}`（`add --from S --to E --reason R [--tried T]...`） | 登记/查看/解决 Agent 3 轮未收敛的人耳兜底片段 |
| `kikusub chapters` | `{list\|set --file F [--label L]}` | 读写工程章节边界（一步可撤） |
| `kikusub glossary` | `{list [--out F] \| add SRC DST [--note N] \| set --file F}` | 读写专名词表（敏感模式用 `list --out` 与 `set --file`，禁用 `add`） |
| `kikusub export srt` | `[--format SRT\|VTT\|TXT\|ASS] [--track source\|target\|both] [--lang zh-Hans] [--from S --to E]` | 导出字幕文件（敏感模式零正文回显） |
| `kikusub export video` | `[--plan-only] [--mode burn\|soft\|copy] [--track source\|target\|both] [--lang zh-Hans] [--preset P] [--resolution R] [--codec h264\|hevc] [--from S --to E]` | 规划或压制带字幕成片 |
