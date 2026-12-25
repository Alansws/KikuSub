# 通道 C · 50 条分片聚焦与局部急救 SOP（纯文本 / 抽检兜底）

适用场景：
- 无原生音频读取能力的纯文本 Agent（跳过全片听音通道 A，遇需听音片段走 `handoff add --skip-ear`）；
- 超长片且双引擎底稿已经非常干净、用户只需按差异/空档做快速抽检急救时。

## 执行流程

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
  | `tier3_ear` 或拟入 `handoff` | 按 `export_hint` 跑 `kikusub rescue --from-job <id> --export-track L,R --out <ws>/<唯一文件名>.mp3 --json`（双轨取 **`exports[].exported_path`**，单轨取 **`export.exported_path`**），用 `client:view_file` 听清后直接 `edit`/`insert` 落盘；纯文本 Agent 或听完仍不清再 `handoff add --tried "multimodal-ear(<ID>)"`（纯文本传 `--skip-ear`） |
  | `review` | 结合上下文与 B 轨择优采纳或 `edit`；有 `export_hint` 且存疑时按上条试听确认 |

- 每读完 50 条清零本段疑点并顺手提交 1–2 段 `propose polish`，禁拉完全片再集中润色；改条数后必须重新 `kikusub cues --json` 刷新条号。
