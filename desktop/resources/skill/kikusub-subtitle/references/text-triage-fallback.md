# 通道 C · 50 条分片聚焦与局部急救 SOP（纯文本 / 抽检兜底）

适用场景：
- 无原生音频读取能力的纯文本 Agent（跳过全片听音通道 A，遇需听音片段走 `handoff add --skip-ear`）；
- 超长片且双引擎底稿已经非常干净、用户只需按差异/空档做快速抽检急救时。

## 执行流程（单会话模式）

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

## 并行分章模式（通道 C Worker）

当 Antigravity / Gemini 额度耗尽或需由 DeepSeek Harness 等纯文本代理接管并行分章 Worker 时，跳过 `export-windows`，全程携带 `--chapter "<章名>" --lease <lease_id>`（去沙箱环境同时带 `--project <project_id>`）：

1. **只读拉取双引擎与缺口（每页上限 50 条）**：
   ```bash
   kikusub cues --chapter "<章名>" --lease <lease_id> --with-b --no-metrics --from 1 --to 50 --json
   ```
   - 按 `next_from` 递增 50 翻页至本章节末；
   - 跨章 `coverage` 缺口已按章节边界自动夹取（附 `clamped: true` 与 `raw_start`/`raw_end`）；若带 `qa_markable: false`（原缺口起点属于前一章），本章仅对夹取段做 `cues-patch`/`handoff add`，**不要**在本章 `qa mark` 该 `id`。

2. **只读音频观测与自主处理工具箱**（并行期已放行，遇单槽 `JOB_BUSY` 自动退避重试；**严禁**加 `--adopt` / `--apply`）：
   - **① 分声道 + 局部电平归一化（首选）**：
     ```bash
     kikusub rescue --project <pid> --lease <lease_id> --from <s0> --to <s1> --engine whisper --json
     ```
     后端自动全跑 `L`/`R`/`M_lvl`/`M` 固定配方并返回 `channel_stats`、`quality.flag` 与 `next_action`，无需猜声道。
   - **② 声学电平探针**：
     ```bash
     kikusub probe --project <pid> --from <s0> --to <s1> --json
     ```
     看 0.25s 分桶 `raw_dbfs` 与 `peaks` 定位真实有声小段（默认关闭 Demucs 时 `vocals_dbfs` 为 `null`，仅当 `vocals_cached: true` 时可与 `raw_dbfs` 对比）。
   - **③ 按需升级只读 `retry`（去 BGM / 轻声直识 / 降阈值）**：
     - `rescue` 返回 `empty`/`noisy_sfx`/`weak` 但 `probe` 显示 `raw_dbfs` 较响（BGM/音效压人声，或 `vocals_cached: true` 且 `raw_dbfs` 远高于 `vocals_dbfs`）→
       ```bash
       kikusub retry --project <pid> --lease <lease_id> --from <s0> --to <s1> --separate to_asr --json
       ```
     - `probe` 显示轻声起伏或常规重识出空 → 按 `probe` 分桶切出 **≤12s** 有声小段，执行：
       ```bash
       kikusub retry --project <pid> --lease <lease_id> --from <sub_s0> --to <sub_s1> --whole-clip --json
       ```
       （或调低 `--threshold`）。

3. **章内落盘修改（严禁单会话全局命令）**：
   - 文本修改/补漏/删噪声：`kikusub cues-patch --chapter "<章名>" --lease <lease_id> --file /tmp/kikusub_<章名>/patch.json --json`
   - 去句首气声：`kikusub clean-fillers --chapter "<章名>" --lease <lease_id> --apply --json`
   - 润色与翻译：`prompts render` → `propose polish/translate --chapter "<章名>" --lease <lease_id> --from <lo> --to <hi> --auto-digest --apply --json`
   - 仅修补 `style_warnings` 告警条：`kikusub translate-gap --chapter "<章名>" --lease <lease_id> --lang zh-Hans --file /tmp/kikusub_<章名>/gap.json --apply --json`

4. **无法收敛项登记人耳交接**：
   ```bash
   kikusub handoff add --chapter "<章名>" --lease <lease_id> --skip-ear --from <s0> --to <s1> --reason "无音频纯文本降级：..." --json
   # 批量：kikusub handoff add --file /tmp/kikusub_<章名>/handoff.json --chapter "<章名>" --lease <lease_id> --skip-ear --json
   ```

5. **并行期禁令与清理**：`qa triage --auto-adopt`、`rescue --adopt`、`retry --apply`、`edit`、`insert`、`delete`、`merge`、`split` 均会被拦截；临时 JSON 一律写 `/tmp/kikusub_<章名>/`，完工释放租约前执行 `rm -rf "/tmp/kikusub_<章名>"`。
