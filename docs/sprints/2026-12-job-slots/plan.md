# 任务槽拆分设计（计算/显存槽 vs 网络/轻 I/O 槽）· 方案稿（待用户拍板，未改代码）

> 2026-12-10 · 状态：**独立立项提案，本轮不实施**。
> 对应 [`总领性改进待优化执行清单-2026-12.md`](../../总领性改进待优化执行清单-2026-12.md) §4 第 5 条与 §5 P4 行
> （「4-5 任务槽拆分按设计留待单独立项，本轮不做」）。
> **这是并发语义变更**，按清单 §4.5 与 [`contracts/engineering-practice.md`](../../contracts/engineering-practice.md)
> ②方案护栏，必须先给方案、由用户拍板再动手；任何实现都另起 commit/分支。

## 0. 一句话结论

把目前 `core.jobs.JobRegistry` 的**全局单槽**改成**按资源维度的双槽**：
`compute`（ASR / 代理 / 成片导出 / 人声分离 / 本地 LLM，**单槽独占**）与
`io`（云端 API 提案 / 模型与资产下载，**单槽或可并发，见 §3 待拍板项**）。
两个槽各自发 409；跨槽不再互相 409；取消仍按 `actor/session` 归属，不得误伤。
对外 API（`POST /api/jobs`、`GET /api/jobs`、`DELETE /api/jobs/{id}`、`/ws/jobs/{id}`）**保持兼容**，
用可选的 `slot` 字段暴露槽位，老客户端零改动。

---

## 1. 现状核对（动手前先确认读对了代码）

| 事实 | 位置（行号是 2026-12-10 读码时的位置，落地前复核） |
| --- | --- |
| `JobRegistry` 只有一个 `_active` 槽：`start()` 被占用就抛 `JobBusy`；`finish()` 只允许当前持有者释放；`cancel_for_session()` 只允许同会话取消；`busy_reason()` 文案写死「转写任务」 | `core/jobs.py:76-135`（`JobBusy` 抛出点 `:79-80`，取消归属判定 `:109-113`，文案 `:121-128`） |
| `CancelToken` 只是 `resolve` 语义：有 `session_hash`、`cancel()`、`wait()` | `core/jobs.py:32-60`（`JobBusy` 在 `:23-28`，`JobRegistry` 在 `:63-135`） |
| `JobManager` 持有**唯一** `self._registry = JobRegistry()`；所有 `start_*` 经 `_launch()` 占同一个槽，所有 worker 的 `finally` 经 `self._registry.finish(job.token)` 释放 | `server/jobs.py:386-418`（构造）、`:446/_launch` 与各 `start_*`（`:424-603`、`:692-762`、`:979-989`），`finish` 见 `:687-688, 977, 1153, 1274, 1372, 1611` 等多处 |
| 全部任务类型都进同一槽：`transcribe`、`dual`、`compare`、`proxy`、`download`、`export`、`ai-polish`、`ai-translate`；注释明确写「与转写共用单槽」 | `server/jobs.py:424,468,499,535,548,565,692,731,979`（例：`:543`「压制 480p 监看代理。与转写共用单槽」、`:557` 下载、`:581` 导出、`:709` AI） |
| `_on_heavy_job` 回调在重任务开跑前让路（TTS 克隆模型与 ASR 抢统一内存），由 `create_app` 注入 | `server/jobs.py:406-408`；契约 `docs/contracts/review-console.md:385` |
| `EngineIdleReleaser` 管 ASR 引擎空闲卸载；重任务用 `_idle.hold()` 租约防止巡检把正在解码的引擎卸掉（2026-11-26 真机事故） | `server/jobs.py:409-416, 1430-1443, 1660-1697`；契约 `docs/contracts/review-console.md:385` |
| 云端润色/翻译：`start_ai_polish` / `start_ai_translate` → `_run_ai_generation`，主体是 `ai_client` 网络等待；取消用作废已跑分块，已完成块写**部分提案** | `server/jobs.py:692-762, 808-977`（部分提案 `:764-806, 959-969`） |
| 本地 LM Studio 短批**不走 JobManager**，另有一套 `app.state._local_batch_lock + state` 与 `cancel_active_local_batch()` | `server/routes_ai.py:543-625, 1106-...`；在「本地 LLM 吃显存」维度上属于计算类，但语义独立（见 §3 待拍板项） |
| TTS 合成/音色管理、单句 AI 判定、结构建议、翻译轨应用等是同步短路由，不进 JobManager | `server/routes_tts.py`、`server/routes_ai.py` 各路由 |
| 409 只由 `JobConflict` 转换：`routes_jobs.py:523-524`；`/api/ai/jobs`、`/api/export` 各自 try/except 同样转 409（`routes_ai.py:2713-...`、`routes_export.py:492-...`）。409 文案来自 `JobBusy.__str__`（含 label，不含槽名） | 逐文件行号见左列 |
| 前端「是否有任务在跑」唯一判据是 `app.job` 的状态字段；`app.jobKind` 只有 `''|'transcribe'|'proxy'|'export'` | `desktop/renderer/src/lib/jobState.ts:12-22`；`store.svelte.ts:196, 2478-2489` |
| 退出清理向**所有**在跑任务发取消（`cancel_all`），真终止由 `procutil.terminate_all_processes()` 完成 | `server/jobs.py:2323-2340`；调用方 `server/app.py:104`、`server/__main__.py:84,113` |
| 契约明确「单槽并发语义」「只能一个重任务；令牌归属发起会话；只有同会话可取消；结束必须 finish」；`core/jobs.py` 是纯标准库、轻量 CI 直接测 | `AGENTS.md` 红线 #3、`docs/contracts/engineering-practice.md` §1/§2、`core/jobs.py:1-13`；测试 `tests/test_jobs.py` 全量覆盖上述语义 |

**判定**：现状不是「网络任务不该占槽」这么简单——下载会写 `models/` 且当前 `on_heavy_job` 只对
transcribe/proxy/export/compare/dual 生效（`server/jobs.py:1166-1172`），AI 与 download 不释放 TTS；
双槽拆分必须同时定义「是否触发 `_on_heavy_job`」「是否持有 `_idle` 租约」，否则会出现网络任务
挤掉显存、或计算任务被空闲巡检卸引擎的新事故。

---

## 2. 两类槽的资源边界（建议口径）

| 维度 | `compute` 计算/显存槽（**单槽独占**） | `io` 网络/轻 I/O 槽（**单槽或并发，见 §3**） |
| --- | --- | --- |
| 任务 kind | `transcribe`、`dual`、`compare`、`proxy`、`export` | `ai-polish`、`ai-translate`、`download`（引擎权重 + vad/对齐资产） |
| 真实占用 | GPU/MPS + 统一内存 + ffmpeg/ASR 子进程；必须互斥 | 出站 HTTP 长连接 + 磁盘写入；不加载模型、不起 ffmpeg |
| 是否触发 `_on_heavy_job`（卸 TTS） | **是**（沿用现有 kind 集合） | **否**（现状亦否，保持） |
| 是否 `_idle.hold()` 租约 | 是（现状 transcribe/compare 已用；export 不需要引擎但仍属计算） | 否；AI 本地模型分支若在 `io` 跑需先 `release_idle_asr`（现状 `routes_ai.py:576-590` 已有 helper，见 §3 风险 R3） |
| 取消方式 | `CancelToken` 传给引擎/`procutil`，`cancel()` 置位 | 同左；AI 已有「部分提案」，download 取消后磁盘可能残留半成品（现状即如此，需在方案里写明） |
| 409 触发条件 | 同类已有活跃任务 | 同类已有活跃任务；跨类**不**触发 |
| 任务结果是否写会话 | transcribe/dual/export 写；compare 只读 | AI 只产提案文件（不直接写轨）；download 只落 `models/` |

**边界争议留给用户拍板**（不自行决定）：
- **本地 LM Studio 短批**（`_local_batch_lock`）：按资源应归 `compute`，但它现状独立且不占
  JobRegistry。方案 A：纳入 `compute` 槽（要改 `routes_ai.py` 本地批与 `/api/workspace/status`）；
  方案 B：保持独立，仅在文档标注「第二个隐性计算槽」。**建议 A**，但属额外工作量。
- **`ai-polish` 的 dual 模式**：仍只是网络等待（B 稿文本随请求体走），归 `io`。
- **`download` 与 `ai-*` 是否同槽**：`io` 若设成可并发，两者可同跑（唯一争用是磁盘/网络带宽，
  可接受）；若设成单槽，则保持「同类互斥」的简单语义。**建议单槽**（与现有「一次一个」
  心智一致，改动最小），把「可并发」作为后续可选开关。

---

## 3. JobManager API / 路由迁移设计

### 3.1 内核层（`core/jobs.py`）

- 把 `JobRegistry` 从单 `_active` 改为 `dict[str, CancelToken | None]`，槽名常量
  `SLOT_COMPUTE = "compute"` / `SLOT_IO = "io"`；保留 `jobs.py` 只用标准库、可被轻量 CI 直接测。
- `start(session_hash, label="", *, slot=SLOT_COMPUTE) -> CancelToken`：占用**指定槽**；
  被占用抛 `JobBusy(active, slot=slot)`（`JobBusy` 增加 `.slot` 字段，文案带槽名）。
- 其余方法补 `slot` 参数：`finish(token, slot=None)`（**token 自带槽名最稳**——建议在
  `CancelToken` 上加 `slot` 字段，`finish` 从 token 读，旧调用点零改动）、
  `active(slot=None)`（无参返回「任一活跃」，供旧前端 `/api/jobs` 兼容）、
  `busy_reason(slot)`、`cancel_for_session(session_hash, slot=None)`、`reset()` 清全部槽。
- **取舍**：`CancelToken.slot` 落在 dataclass 上时，老测试 `tests/test_jobs.py` 用位置参数
  构造 token 的地方要复核；`start()` 默认 `compute` 保证老测试逐字通过（§6 测试矩阵）。

### 3.2 服务层（`server/jobs.py`）

- `JobRecord` 增加 `slot: str = "compute"`，`snapshot()` 输出 `"slot"` 字段（**新增字段不破坏老客户端**）。
- `_launch(kind, ..., *, slot: str | None = None)`：从 kind 推导槽（集中在一张
  `KIND_SLOT: dict[str,str]` 表，禁止散落 if：引擎 key 白名单的教训见 `AGENTS.md` 红线 #12），
  `start_ai_*` / `start_download` / `start_asset_download` 传 `io`，其余传 `compute`。
- 每个 `start_*` 的 docstring 里「与转写共用单槽」改为「与转写共用 compute 槽」或
  「占 io 槽，可与 compute 并行」（`:543,557,581,709` 等）。
- 所有 `self._registry.finish(job.token)` 保持原样（token 自带槽名）；`active()` 语义改为
  「任一槽的活跃 token」，新增 `active_slot(slot)` 供 `/api/jobs` 可选查询。
- `cancel(job_id)` / `cancel_all()` 不变：按 job id 找 token，跨槽也能取消；`cancel_all` 必须遍历
  两个槽（若实现上 JobManager 仍持一个 Registry 对象，则天然覆盖）。
- `GET /api/jobs` 兼容：无参数时返回 `{"active": <任一活跃快照或 null>}`（旧前端只读这一个），
  可选 `?slot=io|compute` 返回该槽活跃；建议**同时**返回 `{"slots": {...}}` 便于新前端一次拿全，
  老客户端忽略未知字段。

### 3.3 路由层

| 路由 | 现状 | 迁移 |
| --- | --- | --- |
| `POST /api/jobs`（transcribe/dual/compare/proxy） | `manager.start_*` → `JobConflict → 409` | 不改动（自动占 compute 槽）；409 detail 文案带槽名 |
| `POST /api/export` | `start_export` → 409 | 不改动（compute） |
| `POST /api/ai/jobs`（polish/translate） | `start_ai_*` → 409 | 不改动（映射 io）；409 只在 io 槽忙时出现，compute 期间可发起 |
| `POST /api/engines/{key}/download`、`POST /api/vad/assets/{key}/download` | `routes_settings.py:276,309` `start_download/start_asset_download` | 不改动（映射 io） |
| `GET /api/jobs`、`GET /api/jobs/{id}` | 单 active；snapshot 无 slot | 增 `slot` 字段；可选 `?slot=` 过滤 |
| `DELETE /api/jobs/{id}` | 按 job id 取消 | 不变 |
| `/api/ai/local-batch`、`/api/ai/local-batch/cancel` | 独立 `_local_batch_lock` | 按 §3 拍板结果决定纳入 compute 或标注独立 |

**核心原则**：路由实现尽量零改动——槽由 `JobManager._launch()` 按 kind 统一映射，避免在每个
路由重复判断；409 的语义变化是「从全局互斥变成同槽互斥」，前端无需为新行为改写请求。

### 3.4 前端（本方案只标落点，不实施）

- `desktop/renderer/src/lib/jobState.ts:12-22` 的 `jobBusy()` 需要明确语义：只反映 `app.job`
  单快照，双槽后「compute 在跑但 io 空」或反之会让状态栏/按钮判断失真。建议：服务端
  `/api/jobs` 返回 `slots` 后，store 增 `app.slots`（或直接扩展 `app.job` 为多槽快照），
  `jobBusy()` 收可选槽参数；`proxyJobBusy()` 不变（按 `jobKind` 判断）。
- 乐观任务快照 `optimisticTranscribeJob()`（`lib/transcribeJob.ts:13-28`）只用于 compute；
  AI 页当前只用 `ai.confirm` 与 `ai.generating`，需要核对 `views/PolishView.svelte` /
  `views/TranslateView.svelte` 是否误用 `jobBusy()` 禁用按钮（若误用，双槽后应改为按槽判断）。
- 409 提示文案：目前直接 toast detail（`store.svelte.ts` 的 submit 路径）；新 detail 会带槽名，
  文案审查一遍即可，不需要改结构。

---

## 4. 取消归属（不可退让的语义）

- 沿用 `core.jobs` 现状：**只有令牌所属 session 能取消**；`cancel_for_session()` 的拒绝文案
  （「另一个会话正在转写……为避免误伤」）要按槽改为「另一个会话正在〈compute/io〉任务」。
- `JobManager.cancel(job_id)` 是**按 id 取消**（`server/jobs.py:2314-2321`），不按 session——现状
  如此，前端同一会话持有 id 才能取消；双槽后每个槽各有 id，按 id 天然隔离，不需要新增 session
  判定，但要在测试中钉死「取消 io 任务不影响 compute 任务」。
- `cancel_all()` 退出清理必须覆盖两个槽的所有活跃 job（§1）；`CommandCancelled` / AI 的
  `AiPolishCancelled|AiCancelled` / download 的线程 `stop` 都要各自走完 finally 释放对应槽。
- **归属边界**：CLI / Agent 以 `actor=cli` 提交时 session 仍是 `session.id`，取消归属不变；
  `request_actor()` 只用于诊断记录，不参与取消判定。

---

## 5. 409 行为（对外契约）

| 场景 | 现状 | 双槽后（建议） |
| --- | --- | --- |
| compute 忙时再提交 compute | 409，detail 含占用任务 label | 409，detail 增加「计算槽」字样 |
| io 忙时再提交 io | 409 | 409，detail 增加「网络/轻 I/O 槽」字样 |
| compute 忙时提交 io（云 API/下载） | **409（要消除）** | 201，两个任务并行推进 |
| io 忙时提交 compute（转写/导出） | **409（要消除）** | 201 |
| `GET /api/jobs` | 只返回全局 active | 兼容返回任一 active；新增 `slots` 字段；`?slot=` 查询该槽 |

- 409 仍由 `JobConflict` → `HTTPException(status_code=409)`，状态码不变（老测试
  `tests/test_server_jobs.py:149` 与 CLI 错误处理不破）。
- detail 文案要求：说清**哪个槽被谁占用**、怎么解除；不要在 409 里泄漏 api_key/路径以外的敏感信息
  （现状 detail 只带 label，已合规）。

---

## 6. 兼容与回滚

- **兼容**：`core.jobs.JobRegistry.start()` 默认 `compute`、单参数调用全部照旧；
  `JobRecord.snapshot()` 只**新增** `slot` 字段；`GET /api/jobs` 原字段不变；
  `/api/jobs/{id}` 与 WS 事件帧格式不变；CLI（`tools/kikusub/`）与 Agent 不改请求即可工作。
- **配置开关（强烈建议）**：`KIKUSUB_JOB_SLOTS=0` 时把 `io` 也指向 `compute`（退化成现状单槽），
  作为一键回滚与 A/B 验证手段；默认 1。开关只影响 `KIND_SLOT` 映射，不改调用点。
- **回滚路径**：纯 `server/` + `core/` 改动，前端零改动即可回滚；git revert 对应 commit 后
  无需迁移数据（槽位只在内存）。若已改前端 `app.slots`，先 revert 前端再 revert 后端。
- **数据风险**：无持久化 schema 变化；双任务并行时两个 job 可能同时写 `outputs/` 下不同文件
  （AI 提案路径 `proposals.proposal_path` 按 kind/lang 命名），需在测试中确认同名文件不会被
 两个 io 任务互相覆盖（若 io 槽设成单槽则天然规避）。

---

## 7. 测试矩阵（落地时必须全绿）

| 层 | 用例 | 位置建议 |
| --- | --- | --- |
| 纯内核 | 旧 `tests/test_jobs.py` 全部逐字通过（默认 compute 槽）；新增：两槽各自 start/finish 独立、同槽第二次抛 `JobBusy` 且 `.slot` 正确、跨槽不抛、按 token 释放不会误放另一槽、`active(slot)` 与 `active()` 语义、`reset()` 清两槽 | `tests/test_jobs.py` 扩充 |
| 内核取消 | 新增：`cancel_for_session` 只取消指定槽、异会话/异槽拒绝、文案含槽名、取消后另一槽 token 未置位 | 同上 |
| 服务层 | 旧 `tests/test_server_jobs.py:149` 的 409 断言保持；新增 JobManager 替身测试：compute(proxy) 与 io(ai-polish) 可同时 `_launch`，同槽冲突抛 `JobConflict`，`cancel(job_id)` 跨槽互不干扰，`cancel_all()` 覆盖两槽 | `tests/test_server_jobs.py` / `tests/test_server_jobs_range.py` |
| 路由 | 新增 FastAPI 测试：compute 在跑 → `POST /api/ai/jobs` 返回 201 而非 409；io 在跑 → `POST /api/jobs`/`/api/export` 201；io 第二次提交 409；`GET /api/jobs?slot=` 与 `slot` 字段断言；WS 两槽 job 各发完 snapshot→progress→done | `tests/test_server_jobs.py` 或新 `tests/test_job_slots.py` |
| AI 特定 | 云 API 提案与权重下载并行时不互相 409；取消云 API 提案仍产部分提案（回归既有行为）；`KIKUSUB_JOB_SLOTS=0` 时回到 409 | `tests/test_ai_*.py` 相关测试 + 新开关测试 |
| 前端 | `npm run check` + `check:svelte`（基线只许降）；`desktop/test/transcribeJob.test.mjs` 与 `jobState` 相关断言；`verify_transcribe_flow.mjs` / `verify_reshape_flow.mjs` 静默跑通（**不开窗**，无窗口铁律） | `desktop/test/`、`tools/shots/` |
| 回归基线 | `pytest -q`（含 `test_e2e_flow.py` 主链）、`python -m core.smoke`、`npm run test:main`（退出清理覆盖 cancel_all）| 全量 |

---

## 8. 风险与缓解

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| **R1 显存竞态**：io 槽里的云 API 任务若被误判为「重任务」，或本地 LM Studio 短批留在独立锁，可能与 compute 的 ASR/Demucs 抢统一内存 | 真机 OOM / 引擎被卸导致 `'NoneType' object is not callable`（2026-11-26 事故） | 严格按 §2 边界：`on_heavy_job` 只对 compute 触发；本地短批按 §3 拍板纳入 compute 或显式标注；保留 `_idle.hold()` 租约语义不动 |
| **R2 会话写竞态**：两个 job 同会话（一个 compute 转写、一个 io AI 提案）同时读写 `session.review_cues` / 历史 | 数据覆盖、历史错位 | AI 提案只读 `_current_texts(session)` 并写提案文件，不写轨；在测试中钉死「apply 仍走单线程路由」；必要时对 `session.lock` 加细粒度临界区（仅在证据表明有竞态时） |
| **R3 取消语义回退**：双槽后按 id 取消若实现成按 session 取消，会误伤同会话另一槽任务 | 用户丢工作 | 保持 `cancel(job_id)` 按 id；测试覆盖「同 session 两槽各一任务，取消其一另一不停」 |
| **R4 409 文案/行为变化波及 CLI 与 Agent**：`tools/kikusub/` 与 CI 可能把「任意 409」当作「忙，稍后重试」 | Auto-retry 逻辑错判 | 状态码不变；detail 带槽名而不是新码；在 CLI 测试中覆盖新文案 |
| **R5 前端单快照失真**：`app.job` 只存一个任务，双槽并行时状态栏只显示其一 | 按钮误灰、进度错乱 | §3.4 的 `slots` 扩展必须先于或同 commit 落地；`jobBusy()` 按槽判断；用静默截图验证状态栏 |
| **R6 `JOB_RETENTION=64` 与 EVENT_HISTORY 压力**：并行任务让 job 数/事件流翻倍 | 内存与 WS 扇出增加 | 保留 LRU 淘汰；测试并行两槽各 10 次提交后的 retention 与订阅隔离 |
| **R7 退出清理遗漏**：`cancel_all()` 若只遍历旧 `_active` 会漏掉 io 槽 | 半成品文件、悬挂线程 | 以 token 集合/双槽遍历实现；`test:main` 与 sidecar 退出测试覆盖两槽各一任务场景 |

---

## 9. 验收判据（拍板后按此实现）

1. 在同一会话先发起一个 compute 长任务（如转写），再发起 io 任务（云 API 润色或权重下载），二者均返回 201 且都跑到 done；反向顺序同样成立。
2. 同类第二个任务仍返回 409，detail 指明占用槽与任务 label。
3. 取消 io 任务不动 compute 任务；退出时两槽均收到取消，无 `.part.mp4` / 半成品提案残留在错误状态。
4. `tests/test_jobs.py`、`tests/test_server_jobs.py` 等既有测试逐字通过（默认单槽语义保留），新增双槽用例全绿。
5. `pytest -q`、`python -m core.smoke`、`npm run check`、`npm run check:svelte`、`npm run test:main` 全绿；`tools/shots/` 静默脚本在无窗口路径跑通。
6. `KIKUSUB_JOB_SLOTS=0` 时行为与现状逐字节一致（回滚开关可用）。

---

## 10. 拍板清单（请用户逐项确认后再动手）

1. **io 槽是单槽还是完全并发？** 建议单槽（同槽互斥、跨槽并行），最小改动。
2. **本地 LM Studio 短批纳入 compute 槽，还是保留独立锁？** 建议纳入，工作量多一块。
3. **是否需要 `KIKUSUB_JOB_SLOTS` 回滚开关？** 建议需要（一行映射，回滚成本最低）。
4. **409 detail 文案改带槽名是否可接受**（CLI 会读到新字符串）？建议可接受，状态码不变。

> 本文件只写方案；未改任何代码、契约或前端状态。**未拍板前不得实现**（清单 §5 边界 + 工程方法论护栏②）。
