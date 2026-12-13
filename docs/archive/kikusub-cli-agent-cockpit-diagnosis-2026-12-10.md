> **已归档（2026-12-13）· 禁止照它改代码**：本次排查问题已完成修复，仅作历史溯源留存。

# KikuSub CLI / Agent 托管动态两处问题排查报告（2026-12-10）

> 范围：只排查、只落文档，**未修改任何代码**。全程未打开任何窗口；验证用的是仓库内测试客户端、进程日志和只读 API 查询。
> 截图：`Agent 托管动态` 抽屉中「最近操作（80）」连续出现同一条 `修改第 426 条时间`，以及底部「打开本地模型回放页」按钮。

## 结论速览

| 问题 | 结论 | 根因落点 | 置信度 |
| --- | --- | --- | --- |
| 时间线反复显示同一个步骤名 | 是 bug。不是前端重复渲染，而是**服务端中间件把上一步的撤销标签当成本次操作标签**，并且每次 CLI 写请求都新增一条时间线 | `server/app.py:312-326`（兜底 `note_activity`） | 高（已用测试客户端复现，输出与截图一致） |
| 「打开本地模型回放页」跳不到最新 | 是 bug（设计缺陷叠加前端状态未清）。`status.trace_html` 优先返回会话里缓存的旧路径；其他接口产生的新留痕不会更新缓存；换片时前端也不清旧路径；打开失败还没有反馈 | `server/routes_session.py:83-103`、`server/routes_ai.py:1308-1310`、`desktop/renderer/src/lib/workspaceSync.svelte.ts:218-222` | 高（旧路径压过新路径已复现；现场实例当前恰好指向最新，见 §2.2） |

---

## 1. 问题一：为什么每一步名字都一样

### 1.1 现场证据

- 截图里每条记录时间戳相差约 1–2 秒，标签全是 `修改第 426 条时间`，图标是波形（对应 `category=transcribe`），说明这些条目来自 `/api/jobs` 一类转写请求，而不是字幕编辑请求本身。
- 服务端日志 `~/Library/Application Support/KikuSub/outputs/logs/kikusub.log`：
  - `23:25:33` 有一次 `PATCH /api/cues/425 -> 200`，即第 426 条字幕的时间被改了一次；
  - `23:31:46`–`23:31:56` 区间**没有任何** `/api/cues` 写请求，只有每隔约 1.3 秒一次的 `POST /api/jobs`（dry-run 探针）。
- Agent 诊断记录 `outputs/agent_runs/2026-12-10_231258-f649_GVH-710_restored/events.jsonl`：本轮共 341 次 `job.submit`，其中 `params.apply=dry_run`，与截图每秒一条的节奏吻合。
- 时间线容量正好是 80：`server/sessions.py:65` 的 `AGENT_TIMELINE_LIMIT = 80`，所以连续探针很快把整个环形队列刷成同一条标签。

### 1.2 根因链路

1. CLI 每个请求都带 `X-Kikusub-Actor: cli`（`tools/kikusub/kikusub.py:132-137`），但**从不设置** `X-Kikusub-Actor-Label`（全仓库无 `actor_label=` 调用点）。
2. 路由若自己调用了 `note_actor_activity()`，会打上 `request.state.activity_noted = True`（`server/deps.py:61-92`），中间件就不再兜底。
3. 但 `POST /api/jobs` 等写路由**没有显式记活动**，于是请求完成后命中中间件兜底（`server/app.py:312-326`）：

   ```python
   fallback_label = (
       (request.headers.get("x-kikusub-actor-label") or "").strip()
       or bound_session.undo_label()          # ← 这里取的是「上一步撤销标签」
       or f"{request.method} {path}"
   )
   bound_session.note_activity(source=actor, label=fallback_label, path=path)
   ```

   `undo_label()`（`server/sessions.py:832`）返回的是**历史时间线最近一步**的标签，即 23:25:33 那次改时间留下的 `修改第 426 条时间`。它不会随新操作变化，所以每个 dry-run 探针都复用同一个字符串。
4. `note_activity()`（`server/sessions.py:486-540`）在没有 `replace_key` 时每次 `append`。兜底调用没有传 `replace_key`，所以 80 条独立记录堆满时间线。
5. `infer_activity_category()` 按路径推断：`/api/jobs` → `transcribe`（`server/sessions.py:110-111`），因此每条前面都是波形图标，进一步坐实来源。

**一句话**：`修改第 426 条时间` 是「上一次真实编辑的撤销标签」，被中间件错误地当成了「之后每一次 CLI 写操作的标签」；CLI 的批量 dry-run 探针把这条标签每秒复制一次。

### 1.3 已做的复现（临时脚本，未写入仓库）

用仓库 venv + FastAPI `TestClient` + 临时目录：

1. 写入一条字幕；
2. `PATCH /api/cues/0`，显式 `label="修改第 426 条时间"`；
3. 连续 3 次 `POST /api/session/track-pref`，带 `X-Kikusub-Actor: cli`、**不带** actor-label；
4. 读 `/api/workspace/status`。

实际输出：

```
undo_label after patch: 修改第 426 条时间
track-pref write 0 200
track-pref write 1 200
track-pref write 2 200
timeline:
  1 cli edit 替换全部字幕（1 条）
  2 cli edit 修改第 426 条时间
  3 cli edit 修改第 426 条时间
  4 cli edit 修改第 426 条时间
  5 cli edit 修改第 426 条时间
```

与截图中的重复模式完全一致（真实场景因路径是 `/api/jobs`，category 显示成波形）。

### 1.4 修复方案（按推荐顺序）

1. **改兜底标签来源**（必做）：`server/app.py:321-325` 删除 `bound_session.undo_label()` 这一支。优先级改为：`X-Kikusub-Actor-Label` → `X-Kikusub-Command` → `f"{method} {path}"`。CLI 侧在 `Client.request()` 已有 `actor_label` 参数，各命令传入自己的短标签（如「提交转写探针」「更新轨道偏好」），绝不复用历史标签。
2. **只记录真正改变工作区的写操作**：在中间件里比较 `request.state.session.workspace_revision` 的请求前后值；未 bump 的写操作（dry-run 任务、plan/preview、track-pref、log 等）不写时间线。或在对应路由里设置 `request.state.skip_activity = True`，中间件检查后跳过。这一条能同时解决「时间线被探针刷屏」。
3. **合并同类活动**：给兜底调用传 `replace_key=f"{actor}:{path}"`（`Session.note_activity` 已支持，`server/sessions.py:527-535`），连续同类操作替换最后一条而不是新增；或按 `label + path` 在 N 秒窗口内去重。
4. **补回归测试**：扩展 `tests/test_phase4_cockpit_telemetry.py`：先做带 label 的编辑，再发无 actor-label 的 CLI 写请求，断言时间线标签不是旧 `undo_label`；再发若干 dry-run 任务，断言不新增/只保留一条时间线。

> 不建议只在前端做去重/折叠：根因在服务端写入了错误标签，前端遮住只会让「⌘Z 历史」和「活动记录」更不一致。

---

## 2. 问题二：「打开本地模型回放页」跳不到最新

### 2.1 代码链路

1. 按钮 `AgentMonitorDrawer.svelte:355-364` → `openLatestTraceHtml()`（`workspaceSync.svelte.ts:425-432`）→ `window.kikusub.openPath(target)` → 主进程 `shell:open` → `shell.openPath(target)`（`desktop/main/main.cjs:1769-1772`）。
2. `target` 来自 `workspaceSync.latestTraceHtml`，由 `/api/workspace/status` 的 `trace_html` 字段写入（`workspaceSync.svelte.ts:218-222`）。
3. `trace_html` 由 `server/routes_session.py:83-103` 的 `_latest_trace_html()` 计算：
   - 先取 `session.last_trace_html`，只要文件**存在**就立刻返回；
   - 否则才调用 `ai_trace.list_trace_sessions(out_dir, limit=1)`，返回 mtime 最新场次的 `index.html`；
   - 再否则返回全局 `local_llm_traces/index.html` 总览页。

### 2.2 具体缺陷

**缺陷 A：旧路径拥有绝对优先权（主因）。**
`session.last_trace_html` 全仓库只有一处赋值：`server/routes_ai.py:1309`，即「启动本地短批」时写入。而其它会产生留痕的接口——视觉探测 `routes_ai.py:771`、视觉 OCR `routes_ai.py:914`、Job 里的 AI hook `routes_ai.py:2446`——都只写 `traces.jsonl` / `index.html`，**不更新** `session.last_trace_html`。只要那份旧 `index.html` 还在，按钮就永远打开它，哪怕磁盘上已有更新的场次。

已复现（`_latest_trace_html()` 直调，临时目录）：

```
list_trace_sessions(limit=1) newest: .../local_llm_traces/2026-12-10_new-ep/index.html
_latest_trace_html returned:       .../local_llm_traces/2026-12-09_old-ep/index.html
```

**缺陷 B：候选集不按当前会话/媒体过滤。**
`list_trace_sessions()`（`core/ai_trace.py:610-645`）遍历 `output_dir` 下所有场次，按 `traces.jsonl` 的 mtime 倒序取 1 条，不关心当前绑定的是哪部片。换片后可能返回上一部片的留痕。此外若最新场次的 `index.html` 不存在（留痕被禁用或写失败），代码直接退回全局总览页，而不是继续找次新的场次页。

**缺陷 C：换片时前后端都不清旧路径。**
- `Session.reset_for_media()`（`server/sessions.py:1367-1395`）清了 timeline / activity / scope 等，但**没有清 `last_trace_html`**。
- `syncMediaSwitch()`（`workspaceSync.svelte.ts:186-205`）清了 timeline / activity，也**没有清 `latestTraceHtml`**。
- `applyStatus()`（`workspaceSync.svelte.ts:218-222`）只在 `status.trace_html` 非空时赋值，服务端短暂返回空串时前端继续保留上一个值。

**缺陷 D：打开失败没有任何反馈。**
`openLatestTraceHtml()` 用 `void window.kikusub?.openPath(target)`，既不检查返回值也不 toast；`shell.openPath()` 失败时返回错误字符串（`main.cjs:1769-1772`），界面上表现为「点了没反应」。另外 `openPath` 是用系统默认应用打开 `.html`，不保证是浏览器。

**现场说明（避免过度归因）**：排查时实时查询 `GET /api/workspace/status` 得到的 `trace_html` 是
`/Users/sws/Library/Application Support/KikuSub/outputs/local_llm_traces/2026-12-10_GVH-710_restored/index.html`，
其 `traces.jsonl` 最后写入时间 `23:32:35`，目录下也确属最新场次。也就是说**此刻**服务端选中的路径是对的；用户看到的「跳不到最新」更符合缺陷 A/C/D 的触发条件：先跑过本地短批（写入缓存路径），随后又走了视觉/OCR 留痕或换过片，或者点击时目标已被清理/默认应用打不开。缺陷 A 的复现证明这条链路确实会返回旧路径。

### 2.3 修复方案（按推荐顺序）

1. **把“最新”改成无状态计算**（服务端 `server/routes_session.py:83-103`）：
   - 不再让 `session.last_trace_html` 一票否决；改为取 `list_trace_sessions(out_dir, limit=8)`，按 `updated_at` 倒序挑第一个 `index.html` 存在、且 `media_stem` 与当前媒体一致的场次；
   - 若无同媒体场次，再退回全局总览页；`last_trace_html` 只作为缓存/兜底，且需校验它仍属于当前媒体；
   - 让 `list_trace_sessions` 支持 `media_stem` 过滤参数，返回 `count`/`updated_at` 供判定。
2. **让所有留痕写入点同步缓存**（过渡期兼容）：在 `routes_ai.py:771 / :914 / :2446 / :1308` 记录成功后统一写 `session.last_trace_html = str(recorder.html_path)`；更彻底的做法是删掉这个字段，完全以磁盘场次为准。
3. **换片时清状态**：`Session.reset_for_media()` 增加 `self.last_trace_html = ""`；`syncMediaSwitch()` 增加 `workspaceSync.latestTraceHtml = ''`；`applyStatus()` 改为 `workspaceSync.latestTraceHtml = status.trace_html || ''`（允许清空）。
4. **打开行为显式化**：主进程改用 `shell.openExternal(pathToFileURL(target).toString())` 强制浏览器（或保留 `openPath` 但校验返回值）；`openLatestTraceHtml()` 捕获返回错误并 `toast('打不开回放页：…', 'error')`，避免静默失败。
5. **补测试**：
   - 给 `Session.last_trace_html` 塞旧路径，磁盘放更新的场次，断言 `/api/workspace/status` 的 `trace_html` 指新场次；
   - 换片后断言 `trace_html` 不返回上一部片的路径；
   - 主进程 `shell:open` 对无效路径返回可判读错误，渲染层有 toast。

---

## 3. 建议的修复批次与验证

| 批次 | 内容 | 验证命令（无窗口） |
| --- | --- | --- |
| 1 | 中间件兜底标签 + 探针不记时间线（问题一） | `cd repo && python -m pytest -q tests/test_phase4_cockpit_telemetry.py tests/test_workspace_sync_and_mode.py` |
| 2 | `trace_html` 无状态选最新 + 换片清状态（问题二） | `python -m pytest -q tests/test_phase4_cockpit_telemetry.py tests/test_local_llm_hardening.py tests/test_agent_diag.py` |
| 3 | 前端路径清空与错误 toast | `cd desktop && npm run check && npm run check:svelte && npm run build`；静态断言用 `tools/shots/verify_agent_cockpit.mjs`，**不要开窗** |
| 4 | 重打包 | `bash tools/pack/build_sidecar.sh`；改 CLI 则 `bash tools/pack/build_cli.sh`；发版前 `bash tools/release/preflight.sh --with-tests` |

现场可重复性检查（只读）：

```bash
# 取当前 runtime 的 port/token 后：
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:$PORT/api/workspace/status?timelineLimit=40" | python3 -m json.tool
# 对比磁盘上真正的最新场次：
python3 -c 'from core.ai_trace import list_trace_sessions; print(list_trace_sessions("<output_dir>", limit=5)["sessions"])'
```

> 注意：项目红线要求「不许弹窗」。以上验证全部为 pytest / 构建 / 只读 HTTP 查询；需要看界面时用 `--screenshot` 落盘后再看 PNG。

---

## 4. 落地记录（2026-12-10 修复完成）

分支 `fix/agent-cockpit-timeline-trace`，按层提交（每层可单独回滚）：

| 层 | 内容 | 关键文件 |
| --- | --- | --- |
| 1 | 兜底标签去掉 `undo_label()`；只记录 bump 过 `workspace_revision` 的写请求；同类连续操作 `replace_key` 就地合并；`X-Kikusub-Actor-Label` 统一百分号编码 | `server/app.py`、`server/deps.py`、`tools/kikusub/kikusub.py` |
| 2 | 删掉 `Session.last_trace_html`，`trace_html` 完全按磁盘场次算；`list_trace_sessions(media_stem=…)` 精确过滤 | `server/routes_session.py`、`core/ai_trace.py`、`server/sessions.py`、`server/routes_ai.py` |
| 3 | 换片清 `latestTraceHtml`；`applyStatus` 允许清空；`shell:open` 对 html 强制浏览器并回错误；渲染层 toast | `desktop/renderer/src/lib/workspaceSync.svelte.ts`、`desktop/main/main.cjs` |
| 4 | 重打 App（`rebuild.sh` 不带 `--open`） | `tools/pack/rebuild.sh` |

与 §1.4 / §2.3 的两处取舍：

- **问题一采用 1+2+3 一起上**：只改标签来源，探针仍会把 80 条刷满；只跳过探针，真正改工作区的兜底写请求仍会复读旧标签。两条都得改，合并同类只是额外保险。
- **问题二走「更彻底的做法」**：直接删掉 `Session.last_trace_html`，而不是让所有留痕写入点去同步它——这个缓存字段本身就是缺陷 A 的来源，删掉后 `reset_for_media()` 也不需要补清。

额外发现（报告里没写到的）：`X-Kikusub-Actor-Label` 只能装 latin-1，CLI 直接塞中文会在 `urllib` 里抛 `UnicodeEncodeError`。所以 CLI 侧先 `quote()`、服务端 `deps.actor_label()` 统一 `unquote()`，纯 ASCII 标签行为不变。

验证（全部无窗口）：

```bash
cd repo && ../.venv/bin/python -m pytest -q \
  tests/test_phase4_cockpit_telemetry.py tests/test_local_llm_hardening.py \
  tests/test_ai_local_batch.py tests/test_kikusub_cli.py tests/test_workspace_sync_and_mode.py
cd desktop && npm run check && npm run check:svelte && npm run build && npm run test:main
```

`tools/shots/verify_agent_cockpit.mjs` 在本机跑不起来：Electron 的 Chromium 沙箱在当前的
命令执行环境里无法初始化（`sandbox initialization failed: Operation not permitted`，
GPU / network service 跟着崩），`--screenshot` 取帧路径同样起不来。界面层因此只由
`check` / `check:svelte` / `build` / `test:main` 覆盖，未做像素级复核。
