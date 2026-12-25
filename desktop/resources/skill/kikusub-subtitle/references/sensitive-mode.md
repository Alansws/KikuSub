# Sensitive Zero-Leak Mode SOP

用于用户显式要求敏感隔离 / 防封号 / 本机模型的成人或隐私影片：物理防止敏感画面与正文进入外部 Agent 上下文，仅以时间轴、dBFS、VAD、字数、状态码调度，视觉与文本处理留本机 `127.0.0.1` LM Studio 或经 `relay` 外带。

> 触发前提：先执行 `kikusub mode sensitive --json` 开启物理隔离，再执行本手册。

## 1. 零泄露红线（绝对禁止）

- ❌ **绝不读取敏感帧原图**（视觉判断一律走 `kikusub local-llm vision`）；
- ❌ **绝不让敏感正文进入对话上下文**（禁读 `outputs/` 下 `*.srt`、`*.ai-*.json`、`relay`、参考字幕及 `local_llm_traces/`）；
- ❌ **绝不在命令行传敏感明文**（禁 `edit --text`/`insert --text`/`glossary add <明文>`/`lexicon add --term`/`fillers add <明文>`，词表/词库一律走 `--file` / `--out` 且禁读正文）；
- ❌ **绝不临时切回 `standard` 偷看正文**。

## 2. 盲操收敛红线

- **单向冻结**：先一次性 `kikusub qa triage --auto-adopt --json` 冻结条数再精修；后续增补只走 `--indices` 或 `--only-missing --only-stale`，禁重跑全量。
- **单槽与 `--apply`**：重型 `local-llm` 加 `--out /tmp/result.json` 与 `--apply`；长批用 `--async` + 单路 `kikusub local-llm wait <batch_id> --json`，禁轮询 `history` 或并发启动（409）；用户喊停立刻 `kikusub local-llm cancel --json`。
- **消融瘦身**：❌ **默认不再执行 `local-llm arbitrate`**；❌ **默认不再执行 `local-llm structure`**（仅 `structure-check` 检出大量碎片或用户明确要求时按需调用）；🟡 `local-llm polish --dual` 统一 `4096` 档位按需精修，禁在 `2048`/`4096` 间反复重载。

## 3. 盲操执行链路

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

> 交付摘要严禁出现任何原文/译文明文，须附 `trace_html` 路径供用户本地审阅。
