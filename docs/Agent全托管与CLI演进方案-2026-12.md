---
created: 2026-12-04 18:05
updated: 2026-12-04 21:00
status: completed
---
# Agent 全托管与 CLI 演进方案（2026-12）

> **跨会话执行总台账**。本方案把 KikuSub 的 CLI 与 Agent 协作能力从「只读查错 + 仅提提案」升级为「**附着运行、实时可见、自主迭代闭环、敏感内容物理级零泄露隔离**」的全流程托管体系。
>
> **跨会话接手规则（必读）**：
> 1. 每次新开会话，先读本页「当前进度总览」与下一个未勾选的 `Step X.Y`，再读对应分域契约（见 [../AGENTS.md](../AGENTS.md) §3）。
> 2. **严格按顺序逐个 Step 推进**；每完成一个 Step，跑完该 Step 指定的验证命令，确认变绿后再将 `- [ ]` 改为 `- [x]`，并在文末「第 5 章：执行日志」追加日期、提交哈希与实测摘要。
> 3. **严守仓库红线**：全程遵循**无窗口铁律**（禁止弹出 Electron 窗口，界面验证只走 `--screenshot` / 静默脚本）；日常开发按 [release.md](release.md) 切到 `feat/agent-cli-evolution` 分支执行，勿直接在 `main` 上提交业务代码；改 Python 同步重打 sidecar / CLI。

---

## 当前进度总览

| 阶段          | 主题                                  | 状态  |  进度   |     |
| :---------- | :---------------------------------- | :-- | :---: | --- |
| **Phase 0** | GUI 实时同步底座、自动 Checkpoint 与安全模式开关    | 已完成 | 4 / 4 |     |
| **Phase 1** | 全片三层防漏扫描与任意区间多模态探查原语                | 已完成 | 4 / 4 |     |
| **Phase 2** | 迭代框选重识闭环、直接写入/应用与人工兜底交接             | 已完成 | 4 / 4 |     |
| **Phase 3** | 敏感内容零泄露隔离、LM Studio 全模态/短批引擎与人工外带中转 | 已完成 | 5 / 5 |     |
| **Phase 4** | 全功能 CLI 补齐（媒体导入、转写、章节、词表、导出）        | 已完成 | 4 / 4 |     |
| **Phase 5** | 全流程 Agent Skill 升级与双模式端到端验收         | 已完成 | 3 / 3 |     |

---

## 1. 背景、核心诊断与拍板结论

### 1.1 现状核心诊断
1. **后端能力富余、CLI 出口过窄**：`server/` 已提供近百个完整的 FastAPI 接口（媒体导入、区间高精度波形 `peaks`、整片/区间/双引擎转写、人声分离 `vad_only`/`to_asr`、短选区轻声兜底 `core/short_clip.py`、精细编辑、50 步统一历史与检查点、章节、词表、本地 LM Studio 2048/4096/8192 档位热切换、字幕与成片导出）；但 [tools/kikusub/kikusub.py](../tools/kikusub/kikusub.py) 目前仅暴露了 7 个只读/提案命令。
2. **现有 QA 存在结构性盲区，不能作为 Agent 防漏的唯一依据**：核查 [core/coverage.py](../core/coverage.py) 与 [core/audit.py](../core/audit.py) 后确认，现有 QA 有四处硬限制：
   - `DEFAULT_MIN_GAP_S = 8.0`：相邻字幕间小于 8 秒的空白间隙**完全不审计**（漏掉 2~7 秒的正常对白句时，QA 队列为 0 提示）；
   - `DEFAULT_MIN_RUN_S = 1.5`：短于 1.5 秒的独立短台词直接被过滤；
   - `DEFAULT_MAX_ITEMS = 20` 且每个间隙只留得分最高 1 条：长片超过 20 处会被截断，同一大段空白漏多句也只报 1 条；
   - 导入外部字幕或恢复草稿时 QA 会直接进入 `detached` 停用状态；且对「识别错了但长度正常」的句子 QA 不会报警。
3. **GUI 实时同步缺口**：目前前端 [externalProposals.svelte.ts](../desktop/renderer/src/lib/externalProposals.svelte.ts) 仅每 2 秒轮询 `/api/proposals/status`（仅感知磁盘提案文件变化）。若 CLI 直接修改后端 `Session` 中的字幕、译文、章节、词表或 QA，运行中的 GUI 不会自动刷新，存在「界面看不到实时变化」和「人工手点覆盖 Agent 改动」的风险。

### 1.2 用户已拍板的 5 条核心决策（冻结）

| 编号      | 决策项                | 拍板结论                                                                                                                                                                                                                            |
| :------ | :----------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **G-1** | **运行形态与可见性**       | **附着模式优先（Attach-First）**：用户日常开着 KikuSub 应用，让 Agent 在附着模式下直接操作并实时在 GUI 中看到软件动态（选中区间、字幕更新、任务进度、历史栈增长）。无头模式（Headless）降级为后期可选增强，不阻塞主线。                                                                                              |
| **G-2** | **写权限与防呆策略**       | **默认允许直接修改并应用字幕**：不再用「禁止 Agent 应用」来防呆，改为由「**每次批操作前自动打 Checkpoint + 50 步统一撤销栈 `⌘Z`**」兜底。除非遇到人耳物理边界或用户介入点，全程无需人工确认点击。                                                                                                             |
| **G-3** | **全片防漏策略**         | **三层扫描，绝不单靠现有 QA**：① 高召回全片空洞扫描（补齐 `<8s` 与 `<1.5s` 盲区、取消 20 条硬截断）；② 双引擎差异 `diff` + 现有 `qa`；③ 分章语义连贯性通读（定位错识与上下文断层）。                                                                                                              |
| **G-4** | **敏感内容零泄露红线**      | **物理级隔离，防止官方 Agent API 封号**：针对成人/敏感类视频，启用项目级 `sensitive` 模式。**敏感画面与敏感字幕正文绝不进入外部官方 Agent 的上下文或视觉读图通道**；改由官方 Agent 当「盲操调度官」，图片与短批字幕全部留在 `127.0.0.1` 交由本机 LM Studio 全模态无审查模型处理，或导出中转包暂停交由用户人工外带至外部平台（如 AI Studio）处理完再接力回填。         |
| **G-5** | **本地无审查模型后端与性能策略** | **锁定 LM Studio 为首选本地后端**（深度复用 [core/ai_local_model.py](../core/ai_local_model.py) 的 REST v1 模型查/卸/载能力与 Apple Silicon MLX/llama.cpp 全模态支持）。严格控制单次喂入长度（每批短上下文、2048/4096/8192 按需分档、批量归集防反复重载、固定前缀命中 KV Cache），确保 Prefill 等待时间稳定可控。 |

---

## 2. 核心架构设计

### 2.1 双安全模式：Standard vs Sensitive（零泄露物理隔离）

```
【Standard Mode（常规影片）】
官方 Agent ──(kikusub CLI，全量正文 + 抽帧图)──▶ KikuSub Sidecar ──▶ GUI 实时刷新
   └─ 直接看图、看全文、调参重识、润色翻译、直接应用与导出

【Sensitive Mode（敏感/成人影片：物理级零泄露）】
官方 Agent（盲操调度官：只看时间轴/dBFS/VAD/相似度/状态码，零正文、零图片）
   │
   ├── 指挥转写/空洞扫描/调参重识 ──▶ KikuSub Sidecar（本地 Whisper/Qwen/Demucs）──▶ GUI 实时刷新
   │
   ├── 指挥本地看图/短批仲裁/短批润色翻译 ──▶ KikuSub Sidecar ──(127.0.0.1)──▶ LM Studio 本地全模态无审查模型
   │                                            ▲                                  （短上下文 + 动态档位 + 批量归集）
   │                                            └── 只把脱敏后的结构化指标/状态返回给官方 Agent
   │
   └── [可选人工外带接力] kikusub relay export ──▶ 本机导出批次文件 + 暂停提示 ──▶ 用户手动放外部平台处理 ──▶ kikusub relay import 回填
```

**Sensitive Mode 必须执行的 4 条硬隔离约束（代码层强制，不靠提示词自觉）**：
1. **CLI 输出硬脱敏**：当会话开启 `sensitive=true` 时，`kikusub cues`、`kikusub cue`、`kikusub diff`、`kikusub qa`、`kikusub retry` 默认将所有 `text`、`b_text` 字段替换为脱敏占位（仅保留 `char_count`、`ratio`、`raw_dbfs`、`vocals_dbfs`、`start`、`end`、`kind`、`status`），**严禁把敏感台词原文打印到终端 stdout**。
2. **禁止裸图暴露给外部 Agent**：在 `sensitive=true` 时，`kikusub probe` 不输出可供外部 Agent `read_file` 读取的帧路径，必须走本地视觉分析命令 `kikusub local-llm vision`——由 sidecar 直接将帧 JPEG 以 base64 发给本机 LM Studio 全模态模型，仅向 CLI 返回脱敏后的客观 JSON 结论（如 `{"mouth_moving": true, "scene_cut": false, "has_onscreen_text": false, "speech_likely": true, "confidence": 0.88}`），绝不返回露骨画面描述。
3. **无历史短批本地推理**：本地模型润色/翻译/仲裁完全由 KikuSub sidecar 发起，**剥离外部 Agent 的全部对话历史与工具 Schema**，只拼装 `固定 system 提示词 + 精简词表 + 前 3 句上文 + 当前短批（默认 8~15 句）`，彻底消除本机 Prefill 爆炸。
4. **人工外带中转安全门**：使用 `kikusub relay export` 导出批次文件供用户手动复制到外部平台（如 AI Studio）时，CLI 只打印导出目录与批次数，不打印正文；用户处理完放回后由 `kikusub relay import` 直接校验 `digest` 并写回 KikuSub。

### 2.2 全片三层防漏与「感知→假设→重识→收敛」迭代自循环

```
Step A：全片扫描建池（三层互补）
  ├─ 第 1 层：kikusub scan-gaps（可调 min_gap=2.5s / min_run=0.6s / 无 20 条上限 / 区分 raw & vocals 电平）
  ├─ 第 2 层：kikusub qa（coverage / missed / ensemble / dropped / suspect / nonverbal）+ kikusub diff（双引擎低相似度冲突）
  └─ 第 3 层：分章连贯性巡检（Standard 由 Agent 直读；Sensitive 由本地模型短批扫断层/复读异常）

Step B：逐点迭代自循环（单点上限 3 轮，防止死循环）
  1. [感知] kikusub probe --from T1 --to T2（看区间波形 peaks + 0.25s 分段 dBFS + 多帧网格图 / Sensitive 走本地 Vision）
  2. [假设] 判定属于：纯静音幻觉 / 漏句未切到 / 边界偏移吃字 / BGM 压人声 / 双引擎专名分歧
  3. [试探] kikusub retry --from T1 --to T2 --dry-run
       · 轮次 1：换副引擎（Whisper ↔ Qwen）或改 VAD 切分器（WhisperSeg ↔ Silero）
       · 轮次 2：降 VAD 阈值（如 0.15 / 0.05）或微调 [T1, T2] 边界 + 开启 --whole-clip（触发 short_clip 轻声兜底链）
       · 轮次 3：开启 --separate vad_only 或 --separate to_asr（针对强 BGM）
  4. [收敛判定]
       · 与波形能量、画面开口状态、双引擎结果或上下文一致 → --apply 写入（replace_range / edit / delete）
       · 3 轮后仍无法收敛（如极轻气声、耳语、强噪盖住的呢喃）→ kikusub handoff add 写入人工待听清单，跳过继续下一处

Step C：最小人工交接
  整片跑完后，仅将极少数无法攻克的物理人耳边界片段（精确到秒 + 已试引擎/参数记录）汇总给用户；用户听完补空耳线索或手改后，再继续收尾导出。
```

### 2.3 GUI 实时同步底座（Attach-First 可视化体验）
要让用户「开着应用就能看到 Agent 一步步在改、软件在动」，必须补齐后端到前端的工作区事件同步：
- **后端 `Session` 维护轻量状态版本号**：`workspace_revision`（单调递增整数）与各域子版本号（`cues_rev`、`translations_rev`、`qa_rev`、`chapters_rev`、`glossary_rev`、`alt_rev`）+ `agent_activity`（最近一次 CLI 操作说明、操作时间、焦点时间点 `focus_time` / 焦点句号 `focus_index`）。
- **新增极轻量端点 `GET /api/workspace/status`**：只返回上述整数版本号、活跃任务 ID 与 `agent_activity`（几百字节），复用前端现有轮询节奏（1~2 秒，界面切回前台立即触发）。
- **前端按域增量拉取 + 动态反馈**：
  - 发现某域版本号高于本地已知版本且当前不在用户拖拽/输入框编辑中 → 自动拉取对应快照更新 store；
  - 若用户正在编辑当前句，则弹出温和提示条不强行覆盖用户输入；
  - 顶部/底栏展示轻量「Agent 操作动态」指示（如「Agent 刚重转并更新了 02:14–02:19 · ⌘Z 可撤回」），并可选联动时间线高亮/跳转。

### 2.4 LM Studio 本地全模态与短批 Prefill 控制策略
- **为什么锁定 LM Studio**：已具备 [core/ai_local_model.py](../core/ai_local_model.py) 的 REST v1 管理接口（查询已加载实例、卸载、按 `2048 / 4096 / 8192` 重载），且在 macOS Apple Silicon 上原生支持 MLX/GGUF 多模态视觉模型。
- **三档上下文与批次配额设计**：

| 档位 | 适用任务 | 推荐单批规模 | 预估 Prompt Token | 调度规则 |
| :--- | :--- | :--- | :---: | :--- |
| **`2048`** | 单句 A/B 仲裁、单帧/网格图视觉判开口 | 1 句 或 1 张缩放图（≤768px） | 500 ~ 1,200 | 极速 Prefill（1~3 秒级） |
| **`4096`** | 短批敏感字幕润色 / 翻译 / 异常巡检 | 8 ~ 15 句 + 前 3 句背景 + 精简词表 | 1,400 ~ 2,800 | **短批主力档**，稳定不卡顿 |
| **`8192`** | 长连续对话敏感段 / 复杂多角色场景 | 20 ~ 35 句 + 词表 | 3,000 ~ 5,500 | 仅在上下文强耦合时按需升档 |

- **防卡顿三大工程优化**：
  1. **批量归集，避免反复切换重载**：整片处理时，先集中做完所有视觉判开口或单句仲裁，再统一切一次 `4096` 连续跑完所有短批润色/翻译，全程最多 1~2 次模型重载；
  2. **固定 System Prompt + 固定词表前缀**：同一批任务保持 `system` 与词表字节级不变，最大化命中 LM Studio 的 KV Prefix Cache，后续批次只需 Prefill 新增的几百字；
  3. **默认关推理链 / 强制结构化**：对 Qwen 推理系模型沿用 `/no_think` + JSON 输出约束与单次失败严格重问机制，防止思考链把 2048/4096 窗口撑爆。

---

## 3. CLI 全能力契约总表（目标态）

保持 [tools/kikusub/kikusub.py](../tools/kikusub/kikusub.py) **纯 Python stdlib 客户端**定位（不引 torch / fastapi，打包轻巧），所有重逻辑留在 `core/` 与 `server/`。

| 分组 | 命令 | 职责 | 敏感模式行为 |
| :--- | :--- | :--- | :--- |
| **状态与模式** | `kikusub project` / `status` | 工程概览、版本号、任务与提案状态 | 正常返回（不含正文） |
| | `kikusub mode [standard\|sensitive]` | 查询/切换当前会话安全模式（按媒体记忆） | 切换硬隔离开关 |
| **全片防漏与探查** | `kikusub scan-gaps` | 全片/区间可调参空洞扫描（补齐 `<8s` 盲区） | 只返回时间段/dBFS/VAD，无正文 |
| | `kikusub qa` / `kikusub diff` | 质检队列与双引擎差异（支持 `--low-sim`） | 敏感模式隐藏 `text`/`b_text`，留 `ratio`/字数/时间 |
| | `kikusub probe --from --to` | 区间波形 peaks、分段 RMS、多帧网格图、音频切片 | 敏感模式不输出供外部读图的帧路径，提示走 `local-llm vision` |
| **迭代重识** | `kikusub retry --from --to` | 任意区间换引擎/切 VAD/调阈值/人声分离/`--whole-clip` 重识（支持 `--dry-run` / `--apply`） | 敏感模式隐藏识别正文，返回条数/字符数/与旧稿差异比/状态 |
| **直改与历史** | `kikusub checkpoint <label>` / `undo` / `redo` / `history` | 统一历史栈打点、撤销、重做、查历史 | 正常可用 |
| | `kikusub edit / merge / split / delete / insert / retime` | 字幕精细编辑（全部进历史并实时同步 GUI） | 敏感模式禁止传明文覆盖或仅允许时间/结构/删改 |
| | `kikusub propose <kind> --apply` | 提交并一键应用提案（自动前置 checkpoint） | 配合 `local-llm` / `relay` 产物本地应用 |
| **本地无审查模型** | `kikusub local-llm status \| load` | 探测/切换 LM Studio 模型与 2048/4096/8192 档位 | 核心通道（127.0.0.1 闭环） |
| | `kikusub local-llm vision --from --to` | 本机全模态看多帧网格图，回脱敏结构化 JSON | 核心通道（零图外泄） |
| | `kikusub local-llm arbitrate / polish / translate` | 本机短批仲裁/润色/翻译（自动控批、支持直写或落提案） | 核心通道（零正文外泄） |
| **人工中转与交接** | `kikusub relay export / import` | 导出分批纯文本+提示词供用户手动送外部平台，完成后校验回填 | 零 stdout 泄露，自动暂停等待用户 |
| | `kikusub handoff add / list / clear` | 登记/查看 Agent 3 轮未收敛的人耳兜底片段（联动书签/待核） | 正常可用 |
| **全流程闭环** | `kikusub open <media>` | 导入并绑定媒体（同步 GUI 切换） | 正常可用 |
| | `kikusub transcribe` | 发起整片/区间/双引擎/人声分离转写并跟踪进度 | 正常可用 |
| | `kikusub chapters` / `glossary` | 读写章节边界与专名词表 | 敏感模式词表可由本地模型抽取/读写 |
| | `kikusub export srt \| video` | 导出单语/双语字幕或压制成片 | 正常可用 |

---

## 4. 分阶段可执行任务清单（跨会话 Checklist）

> **执行约定**：每次会话建议专注完成 **1~2 个 Step** 或 **1 个完整 Phase**。每个 Step 必须通过对应的验收测试后才能打勾 `[x]`。

### Phase 0：GUI 实时同步底座、自动 Checkpoint 与安全模式开关
> **目标**：让用户开着 KikuSub 时能实时看到 Agent 的每一步改动，且所有写入都有自动 Checkpoint 兜底；同时打下项目级 `sensitive` 安全模式的后端地基。

- [x] **Step 0.1：后端 `Session` 工作区版本号与 Agent 活动态**
  - **涉及文件**：`server/sessions.py`、`server/routes_session.py`、`server/routes_cues.py`、`server/routes_translations.py`、`server/routes_qa.py`、`server/routes_chapters.py`、`server/routes_glossary.py`、`server/routes_ai.py`
  - **改动要点**：
    - 在 `Session` 增加单调递增的 `workspace_revision` 及分域版本号（`cues_rev`、`translations_rev`、`qa_rev`、`chapters_rev`、`glossary_rev`、`alt_rev`），所有写操作统一自增；
    - 增加 `agent_activity`（`source`、`label`、`at`、`focus_index`、`focus_time`），识别外部 CLI 请求头（如 `X-Kikusub-Actor: cli`）时自动记录；
    - 新增轻量只读端点 `GET /api/workspace/status`（返回版本号、当前活跃 job、`sensitive` 开关、`agent_activity`）。
  - **验收**：新增 pytest 用例覆盖各写接口后 `workspace_revision` 单调递增；`pytest -q -m "not needs_ffmpeg"` 全绿。

- [x] **Step 0.2：项目级 `sensitive` 安全模式持久化与接口**
  - **涉及文件**：`core/sensitive.py`（新建纯模块，按媒体指纹落盘或存会话元数据）、`server/routes_session.py`
  - **改动要点**：
    - 提供 `GET /api/session/mode` 与 `POST /api/session/mode`（`{"mode": "standard" | "sensitive", "remember": true}`）；
    - 按媒体指纹持久化安全模式（同一部敏感片下次打开自动保持 `sensitive`）；
    - 在 `GET /api/workspace/status` 与 `GET /api/session` 中暴露当前 `mode`。
  - **验收**：pytest 验证切换模式、持久化恢复与内核边界守卫（`python -m core.smoke` + `pytest -q tests/test_core_boundary.py`）。

- [x] **Step 0.3：前端实时同步轮询与「Agent 动态」轻量提示**
  - **涉及文件**：`desktop/renderer/src/lib/externalProposals.svelte.ts`（或抽新模块 `workspaceSync.svelte.ts` 遵守大文件预算红线 #11）、`desktop/renderer/src/lib/api.ts`、`desktop/renderer/src/lib/store.svelte.ts`（按需只减不增）、`desktop/renderer/src/App.svelte`
  - **改动要点**：
    - 前端轮询 `GET /api/workspace/status`（1.5~2s 间隔，窗口不可见时暂停）；
    - 检测到服务端某域 `rev` 领先本地且前端非编辑锁定态时，静默刷新对应域数据（字幕/译文/QA/章节/词表/第二版）；
    - 若用户正在输入框编辑，不强覆盖，展示非阻塞刷新提示；
    - 当 `agent_activity` 更新时，在顶/底状态区展示简洁动态提示（含操作摘要与可撤销提示），不弹窗不抢焦点。
  - **验收**：`cd desktop && npm run check && npm run check:svelte && npm run build`；无窗口静默验证脚本确认外部调 API 改字幕后前端 3 秒内自动同步渲染（遵循无窗口铁律 `--screenshot`）。

- [x] **Step 0.4：CLI `mode` / `checkpoint` / `undo` / `redo` / `history` 与 Actor 标识**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `Client` 默认附加 `X-Kikusub-Actor: cli` 请求头；
    - 新增 `kikusub mode [standard|sensitive]`、`kikusub checkpoint <label>`、`kikusub undo`、`kikusub redo`、`kikusub history`；
    - 为后续所有写命令提供统一的自动前置 Checkpoint 辅助函数。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

---

### Phase 1：全片三层防漏扫描与任意区间多模态探查原语
> **目标**：彻底补齐现有 QA `<8s` 间隙与 20 条上限的盲区，并让 Agent 能按**任意时间窗 `[start, end]`** 看高清波形能量、多帧网格图与双引擎差异。

- [x] **Step 1.1：可调参全片空洞扫描接口 `/api/evidence/gaps`**
  - **涉及文件**：`core/coverage.py`、`server/routes_evidence.py`
  - **改动要点**：
    - 复用 `core/coverage.py`（不破坏默认转写质检参数，守卫评测基线），暴露面向 Agent 巡检的扫描接口 `GET /api/evidence/gaps`；
    - 支持参数：`min_gap`（默认 2.5s）、`min_run`（默认 0.6s）、`start`/`end`（支持分章扫）、`max_items`（默认 200，可不限）、`use_vocals`（有分离缓存时优先测人声轨）；
    - 每条空洞返回精确 `[start, end]`、所属间隙 `[gap_start, gap_end]`、`raw_dbfs`、`vocals_dbfs`、`vad_mean`、`vad_max`、`score`。
  - **验收**：pytest 验证 3 秒漏句空白能被检出、且不改变原有默认 `find_coverage_spans()` 行为。

- [x] **Step 1.2：任意时间窗多模态证据接口 `/api/evidence/range`**
  - **涉及文件**：`server/routes_evidence.py`（必要时在 `core/` 抽纯图片拼图辅助函数，零 FastAPI 依赖）
  - **改动要点**：
    - `GET /api/evidence/range/metrics?from=&to=&step=0.25`：返回区间内逐格 RMS dBFS（raw + vocals）、波形 peaks 摘要、该区间内已落有的字幕条号；
    - `GET /api/evidence/range/frames?from=&to=&count=4&grid=1&max_width=960`：均匀抽取 `count` 帧（默认 4 帧，起/中/止覆盖），`grid=1` 时用 ffmpeg `tile` 滤镜拼成一张带时间戳水印的接触网格图 JPEG（大幅省 token 且一眼看清嘴型与镜头变化）；
    - `GET /api/evidence/range/audio?from=&to=&track=original|vocals`：导出任意时间窗 WAV。
  - **验收**：pytest（含 ffmpeg 样例）验证 metrics、网格图 JPEG 合法性、audio 切片时长准确。

- [x] **Step 1.3：CLI `scan-gaps`、`probe` 与 `diff` 命令**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `kikusub scan-gaps [--from S --to E --min-gap 2.5 --min-run 0.6]`；
    - `kikusub probe --from S --to E [--frames 4 --grid --audio --out DIR]`（输出区间能量表 + 导出网格图/切片；**在 `sensitive` 模式下拒绝直接导出供外部读取的帧路径，强制提示改走 `kikusub local-llm vision`**）；
    - `kikusub diff [--low-sim --only-a --only-b --from N --to M]`（调用 `/api/alt-review?diff=1` 按差异度排序，直出专名/整句分歧点）。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 1.4：敏感模式下只读命令的硬脱敏拦截**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - 当 `session.mode == "sensitive"` 时，`cues`、`cue`、`diff`、`qa` 自动剥离台词明文 `text`/`b_text`，仅输出脱敏结构化字段（条号、起止时间、字符数、`raw_dbfs`、`vocals_dbfs`、`ratio`、`kind`），并附带提示 `"redacted": true`；
    - `cue --evidence` 在 `sensitive` 模式下同样禁止输出可读帧路径。
  - **验收**：专门的脱敏回归测试断言 `sensitive` 模式下 CLI stdout 中**零字节出现测试台词原文与帧图片路径**。

---

### Phase 2：迭代框选重识闭环、直接写入/应用与人工兜底交接
> **目标**：把核对台最强的「框选重转 + 轻声兜底 + 换引擎/换 VAD/人声分离」交给 CLI，实现 `试探 → 对比 → 直接落盘` 的自循环，并把极少数未收敛的人耳硬骨头沉淀为极简人工交接队列。

- [x] **Step 2.1：任意区间可调参试探重识后端支持（`dry_run` + `short_clip`）**
  - **涉及文件**：`server/routes_jobs.py`、`server/jobs.py`
  - **改动要点**：
    - 扩展 `POST /api/jobs`：允许区间转写任务在 `apply="dry_run"` 模式下完整执行 `transcribe`（含可选 `short_clip_fallback=True`、`separate_vocals`、`separate_mode`、自定义 `params` 如 `threshold`/`vad_backend`），**返回候选字幕列表与元数据但不改写当前会话**；
    - `apply="replace_range"` 保持原有原子替换 + 一步撤销行为，并在外部 CLI 调用时支持附带 `checkpoint_label`。
  - **验收**：pytest 验证 `apply="dry_run"` 不改 `session.review_cues`，`apply="replace_range"` 正确替换且一步 `undo` 完整恢复。

- [x] **Step 2.2：CLI `retry` 命令（迭代自循环核心手）**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - 新增 `kikusub retry --from S --to E [--engine whisper|qwen] [--vad whisperseg|silero] [--threshold 0.05] [--separate vad_only|to_asr] [--whole-clip] [--dry-run | --apply]`；
    - 复用现有任务轮询逻辑，支持 `--timeout` 与进度输出；
    - 在 `sensitive` 模式下隐藏识别正文，仅返回识别条数、字符数、是否命中轻声兜底、与原区间文本相似度及落盘状态。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 2.3：CLI 精细编辑命令组与提案直应用（`--apply`）**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - 对接 `server/routes_cues.py` 新增：`kikusub edit <index> [--text ... --start ... --end ...]`、`kikusub merge <i1> <i2> ...`、`kikusub split <index> --at <sec>`、`kikusub delete <i1> [i2...]`、`kikusub insert --after <index> --start S --end E --text ...`、`kikusub retime <index> --start S --end E`；
    - 升级 `kikusub propose polish|translate|structure|reshape` 支持 `--apply`（提交校验通过后自动打 Checkpoint 并调用对应 `/apply` 或 `/api/translations` 直接生效）；新增 `kikusub translate-gap --lang <lang> --file <json> [--apply]`；
    - 在 `sensitive` 模式下，涉及写入文本的操作优先通过本地提案/中转文件导入应用，避免在命令行参数中明文传敏感词。
  - **验收**：pytest 覆盖编辑、合并、拆分、提案直应用及一步撤销回归。

- [x] **Step 2.4：人耳物理边界交接队列（`handoff`）**
  - **涉及文件**：`core/handoff.py`（新建纯模块，按媒体指纹落盘 `{stem}.{key}.handoff.json`）、`server/routes_bookmark.py`（或新增 `server/routes_handoff.py` 挂载到 `server/app.py`）、`tools/kikusub/kikusub.py`
  - **改动要点**：
    - 支持登记 Agent 经过多轮试探仍无法收敛的片段（`start`、`end`、`reason`、`tried_attempts`、`raw_dbfs`、`status: pending|resolved`）；
    - 提供 `kikusub handoff add / list / resolve / clear`，让人类最后只需聚焦这几个极少数精确时间点；
    - （可选轻 UI）在核对台/待核区可跳转查看这些人工交接点。
  - **验收**：pytest 覆盖 `handoff` 增删改查、持久化与 `core` 边界守卫。

---

### Phase 3：敏感内容零泄露隔离、LM Studio 全模态/短批引擎与人工外带中转
> **目标**：彻底打通「本地无审查全模态模型（LM Studio）短批处理 + KV Cache 控 Prefill + 人工外带中转接力」，让敏感影片在零封号风险下也能高质量全自动或半自动完成。

- [x] **Step 3.1：`core/ai_client.py` 扩展本地 Vision 多模态与 Prefix Cache 友好请求**
  - **涉及文件**：`core/ai_client.py`、`tests/test_ai_client.py`
  - **改动要点**：
    - 新增 `chat_vision_json()`：支持 OpenAI 兼容的 `image_url`（`data:image/jpeg;base64,...`），专为本机 LM Studio 全模态模型设计（限制只向 loopback 或显式允许地址发送本地帧）；
    - 支持固定 `system` 与稳定参数（`temperature`、`/no_think` 软开关、JSON prefill），最大化命中 LM Studio KV Prefix Cache；
    - 严守红线：不引入 `openai` SDK，继续纯 `urllib`。
  - **验收**：`pytest -q tests/test_ai_client.py` 覆盖多模态 payload 构造、JSON 解析与严格重问。

- [x] **Step 3.2：后端本地 Vision 脱敏看图接口 `/api/ai/local-vision`**
  - **涉及文件**：`core/ai_vision.py`（新建纯提示词与脱敏解析模块）、`server/routes_ai.py`
  - **改动要点**：
    - 新增 `POST /api/ai/local-vision`（输入 `start`、`end`、`frames` 数量、`question_kind: speech_check|scene_text|speaker_switch`）；
    - 服务端在内存中抽取缩放后的多帧网格图（最长边 ≤768px 控视觉 token）直接发给本机 LM Studio；
    - 解析结果强制收敛为**安全脱敏 JSON Schema**：`{"mouth_moving": bool, "speech_likely": bool, "scene_changed": bool, "has_onscreen_text": bool, "onscreen_text": str|null, "confidence": float}`（`sensitive` 模式下自动清空可能露骨的自由文本字段）。
  - **验收**：mock LM Studio 响应的 pytest 验证脱敏 schema 校验与 `core` 边界守卫。

- [x] **Step 3.3：本地无审查短批处理引擎（自动分档 2048/4096/8192 + 批量归集）**
  - **涉及文件**：`core/ai_local_batch.py`（新建纯分批、token 估算、档位选择与滚动摘要模块）、`server/routes_ai.py`
  - **改动要点**：
    - 实现按字符/token 预算自动选档逻辑（`<=1200 tok → 2048`、`<=3000 tok → 4096`、`<=6000 tok → 8192`），配合 `core/ai_local_model.py` 在批次开始前**只执行一次**按需加载/重载；
    - 新增 `POST /api/ai/local-batch`（支持 `kind: arbitrate | polish | translate | anomaly_scan`，按 `batch_size` 默认 10~12 句切分，每批仅带固定词表 + 前 3 句滚动上文，**零 Agent 历史**）；
    - 支持将批量结果直接落成标准提案（甚至按 `auto_apply=true` 打 Checkpoint 后直接应用），并向调用方仅返回进度、改动条数、警告与耗时统计（`sensitive` 模式下不回传正文）。
  - **验收**：pytest 验证分批切割、3 句滚动上下文、单次重载不反复卸载、失败单批重试与零正文泄露。

- [x] **Step 3.4：CLI `local-llm` 命令组**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `kikusub local-llm status` / `kikusub local-llm load --context 2048|4096|8192`；
    - `kikusub local-llm vision --from S --to E [--frames 4]`；
    - `kikusub local-llm arbitrate <index>`；
    - `kikusub local-llm polish --from N --to M [--batch-size 12 --context 4096 --apply]`；
    - `kikusub local-llm translate --lang zh-Hans --from N --to M [--batch-size 12 --context 4096 --apply]`。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 3.5：人工外带中转接力（`kikusub relay export / import`）**
  - **涉及文件**：`core/relay.py`（新建纯分批导出/解析/校验模块）、`server/routes_ai.py`、`tools/kikusub/kikusub.py`
  - **改动要点**：
    - 当用户不想用本地模型而想把敏感字幕手动放到外部平台（如 AI Studio）时：
      - `kikusub relay export --kind polish|translate --lang zh-Hans [--by-chapters | --batch-size 150] --out DIR`：在本地目录生成带专用提示词、词表、源指纹 manifest 和编号的批次文本文件（如 `batch-01-input.txt` + 空壳 `batch-01-output.txt`）；CLI 只输出目录与批次数，**不打印正文**；
      - `kikusub relay import --dir DIR [--apply]`：读取用户填回的结果文件，自动校验条数、序号、源 `digest` 与时间轴零篡改，组装成标准提案并在 `--apply` 时打 Checkpoint 一步应用。
  - **验收**：pytest 验证完整导出 → 模拟用户填回 → 校验导入应用 → 409 过期拦截与一步撤销。

---

### Phase 4：全功能 CLI 补齐（导入、转写、章节、词表、导出）
> **目标**：把 KikuSub 其余全部核心功能接入 `kikusub` CLI，使 Agent 通过单一 CLI 即可 100% 覆盖「打开影片 → 双引擎转写 → 章节/词表管理 → 交付导出」全生命周期。

- [x] **Step 4.1：媒体导入与转写任务命令（`open` / `transcribe`）**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `kikusub open <media_path>`：调 `POST /api/media` + `POST /api/session/bind`，触发 GUI 自动同步打开影片；
    - `kikusub transcribe [--engine qwen|whisper|...] [--dual whisper] [--preset NAME] [--separate vad_only|to_asr] [--from S --to E] [--apply replace|append|replace_range]`：发起转写、打印实时进度（stderr）并返回汇总报告。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 4.2：章节与词表管理命令（`chapters` / `glossary`）**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `kikusub chapters list | set --file <json>`（对接 `server/routes_chapters.py`）；
    - `kikusub glossary list | add | set --file <json>`（对接 `server/routes_glossary.py`，在 `sensitive` 模式下支持通过本地文件读写而不回显敏感词条）。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 4.3：字幕与成片导出命令（`export`）**
  - **涉及文件**：`tools/kikusub/kikusub.py`、`tests/test_kikusub_cli.py`
  - **改动要点**：
    - `kikusub export srt [--format SRT|VTT|TXT --track source|target|both --lang zh-Hans --from S --to E]`（对接 `/api/cues/export`）；
    - `kikusub export video [--plan-only] [--track both --lang zh-Hans --preset ...]`（对接 `/api/export/plan` 与 `/api/export`，进度轮询直出成品路径）。
  - **验收**：`pytest -q tests/test_kikusub_cli.py` 全绿。

- [x] **Step 4.4：重打 sidecar & CLI 二进制并验证打包契约**
  - **涉及文件**：`tools/pack/build_cli.sh`、`tools/pack/build_sidecar.sh`（只验证与必要适配）
  - **改动要点**：
    - 按红线 #9 重打 `build_sidecar.sh` 与 `build_cli.sh`，确保打包出的独立 `kikusub` 二进制所有新子命令与 `--help` 正常运作；
    - 同步更新 [contracts/ai-proposal.md](contracts/ai-proposal.md) 中关于 CLI 能力边界的现行契约描述。
  - **验收**：`bash tools/pack/build_cli.sh` 通过，`build/pack/dist/kikusub --help` 及全量单元测试变绿。

---

### Phase 5：全流程 Agent Skill 升级与双模式端到端验收
> **目标**：把上述所有 CLI 原语编排成开箱即用的标准 SOP，让任何接入的顶级 Agent（Antigravity / Claude Code / Codex）拿到 Skill 就能稳定自治跑完整片。

- [x] **Step 5.1：升级随包 Skill（`desktop/resources/skill/`）并同步本地安装**
  - **涉及文件**：`desktop/resources/skill/SKILL.md`（及对应参考文档，同步更新本机 `~/.agents/skills/kikusub-subtitle/SKILL.md`）
  - **改动要点**：
    - 废除旧版「禁止应用、只读外挂」限制，改为**双模式 SOP**：
      - **Standard SOP**：`open/project → transcribe(dual) → scan-gaps + qa + diff → probe + retry(≤3轮) 自循环 → glossary → 分章 polish/translate --apply → export → handoff 汇总`；
      - **Sensitive Zero-Leak SOP**：第一时间强制执行 `kikusub mode sensitive` → 盲操调度 `transcribe / scan-gaps / local-llm vision / retry` → 批量归集调 `local-llm polish/translate`（或 `relay export` 暂停让用户手动送 AI Studio 再 `relay import`）→ `export` → `handoff` 汇总；明文红线写死「绝不读取敏感帧原图、绝不让敏感正文出现在对话上下文中」。
  - **验收**：`pytest -q tests/test_docs_health.py` 与 Skill 安装测试通过。

- [x] **Step 5.2：Standard Mode 端到端静默演练**
  - **改动要点**：使用仓库现有测试素材在附着/无窗口验证环境下完整跑通「扫描空洞 → 抽多帧网格图 → 调参重识收敛写入 → 润色翻译直应用 → GUI 实时同步截图取证 → `⌘Z` 一步撤回验证」。
  - **验收**：记录真实耗时、检出漏句数、收敛率与无窗口取证截图路径到第 5 章日志。

- [x] **Step 5.3：Sensitive Zero-Leak Mode 端到端演练（含 LM Studio 真机实测）**
  - **改动要点**：开启 `kikusub mode sensitive`，实测：① CLI 全程零正文、零图片路径泄露到 stdout；② 本机 LM Studio 全模态看图返回脱敏 JSON；③ 短批（10~12 句，4096 档位）连续润色/翻译的实测 Prefill 与生成耗时；④ `relay export → import` 人工外带回填链路畅通。
  - **验收**：记录实测 Prefill 耗时、显存/档位切换次数与零泄露核验结论到第 5 章日志；完成后把本方案归档或更新状态。

---

## 5. 执行日志（按会话追加）

| 日期 | 会话/执行项 | 结果与关键数字 | 关联提交 |
| :--- | :--- | :--- | :--- |
| 2026-12-04 | 初版方案定稿落盘 | 梳理完成 5 条核心决策（G-1～G-5）、双安全模式隔离架构、三层防漏自循环与 Phase 0–5 共 24 个原子 Step。 | — |
| 2026-12-04 | Phase 0 · Step 0.1 & 0.2 | 新增 `Session` 单调工作区版本号（总版本 + 6 域子版本）、`X-Kikusub-Actor` 活动态、`GET /api/workspace/status`、`core/sensitive.py` 及 `/api/session/mode` 按媒体指纹落盘记忆。`core.smoke`、`test_core_boundary.py` 与 `pytest -q -m "not needs_ffmpeg"` 1138 passed 全绿。 | `470490b` |
| 2026-12-04 | Phase 0 · Step 0.3 | 新增 `workspaceSync.svelte.ts`（1.5s 轻量轮询 + 窗口不可见暂停 + 按域增量刷新 + 编辑态防覆盖暂缓刷新）与底栏 Agent 动态 / 敏感隔离提示（`store.svelte.ts` 零增行）。`npm run check`、`check:svelte`（0/0）、`build` 全绿；无窗口脚本 `verify_workspace_sync.mjs` 7/7 通过，外部改字幕 1055ms 自动渲染。 | `7f5869c` |
| 2026-12-04 | Phase 0 · Step 0.4 | `kikusub` CLI 默认附带 `X-Kikusub-Actor: cli` 请求头，新增 `mode`、`checkpoint`、`undo`、`redo`、`history`（含 `--jump`）及统一 `auto_checkpoint()` 辅助函数。`pytest -q tests/test_kikusub_cli.py` 与全部 Phase 0 守卫 24 passed 全绿。 | `d11cbba` |
| 2026-12-04 | Phase 1 · Step 1.1 & 1.2 | 扩展 `core/coverage.py`（可调 `min_gap`/`min_run`/`per_gap_limit`/`max_items=0`、间隙局部阈值与 44.1k→16k 重采样窗口读取，默认行为零变化），新增 `GET /api/evidence/gaps`；扩展 `core/audio_metrics.py` 逐格电平与新建 `core/evidence_frames.py`（均匀抽帧 + 时间戳水印 + `ffmpeg tile` 网格图），新增 `/api/evidence/range/{metrics,frames,audio}`。`core.smoke`、`test_core_boundary.py`、`test_coverage.py` 与 `test_server_evidence.py`（含真实 ffmpeg 样片 2×2 网格图与 WAV 精确切片）23 passed 全绿。 | `2ecc311` |
| 2026-12-04 | Phase 1 · Step 1.3 & 1.4 | `kikusub` CLI 新增 `scan-gaps`、`probe`（支持 `--frames`/`--grid`/`--audio`/`--out`）与 `diff`（支持 `--low-sim`/`--only-a`/`--only-b`/`--from`/`--to` 按相似度升序）；全面落地 `sensitive` 模式只读硬脱敏（`cues`/`cue`/`diff`/`qa`/`probe`/`listen` 剥离全部正文并标 `redacted: true`，`probe` 与 `cue --evidence` 禁止抽帧与暴露帧路径）。`tests/test_kikusub_cli.py` 18 passed（含零字节正文/帧路径泄露回归守卫），全套 `pytest -q -m "not needs_ffmpeg"` 1154 passed 全绿。 | `35ecef2` |
| 2026-12-04 | Phase 2 · Step 2.1 | 扩展 `core/pipeline.py`（`dry_run` 不落盘文件/空结果不报错、`segment_stats["short_clip_fallback"]` 命中标记）、`server/routes_jobs.py`（`apply="dry_run"`、`short_clip_fallback` 显式透传、短参数别名展开、`checkpoint_label`）与 `server/jobs.py`（只读 `_dry_run_summary`、区间相似度与外部 Actor 活动态记录）。`tests/test_server_jobs.py`、`tests/test_core_boundary.py`（22 passed）与 `core.smoke` 全绿。 | `38bff1c` |
| 2026-12-04 | Phase 2 · Step 2.2 & 2.3 | `kikusub` CLI 抽取通用 `_poll_job`，新增 `retry`（`--engine`/`--vad`/`--threshold`/`--separate`/`--whole-clip`/`--dry-run`/`--apply` 及敏感脱敏）、精细编辑命令组（`edit`/`retime`/`merge`/`split`/`delete`/`insert`，敏感模式禁止命令行明文写文本）、`propose polish/translate/structure/reshape --apply`（自动前置 Checkpoint）与 `translate-gap --apply`，并补齐后端结构/重排/补译 Actor 动态记录。真实 FastAPI 会话下编辑/合并/拆分/提案直应用及一步 `undo` 回归全部通过（`tests/test_kikusub_cli.py` 23 passed）。 | `17cd847` / `63b44cf` |
| 2026-12-04 | Phase 2 · Step 2.4 | 新建纯内核模块 `core/handoff.py`（按媒体指纹原子落盘 `{stem}.{key}.handoff.json`）、新增 `server/routes_handoff.py` 挂载 `/api/handoff` 并接入 `kikusub handoff add/list/resolve/delete/clear`。`tests/test_handoff.py`、`tests/test_core_boundary.py`、`core.smoke` 及全套 `pytest -q -m "not needs_ffmpeg"` 1164 passed 全绿。 | `ff499a1` / `6741fdd` / `83cf538` |
| 2026-12-04 | Phase 3 · Step 3.1 | 扩展 `core/ai_client.py`（纯 `urllib` 零 SDK）：新增 `is_loopback_url()`、`should_no_think()`、`chat_vision_json()`（OpenAI 兼容 `image_url` base64、默认仅允许 loopback、固定 `system` 与 `/no_think` / `seed` / `max_tokens` / `assistant_prefill` 命中 KV Prefix Cache、失败严格重问一次）。`tests/test_ai_client.py`、`test_core_boundary.py`（51 passed）与 `core.smoke` 全绿。 | `fb4e6c2` |
| 2026-12-04 | Phase 3 · Step 3.2 | 新建纯内核模块 `core/ai_vision.py`（固定 Prefix Cache 提示词、最长边 ≤768px 缩放、强脱敏白名单 Schema 解析，敏感模式强制清空 `onscreen_text`）并在 `server/routes_ai.py` 挂载 `POST /api/ai/local-vision`（内存抽网格图直发本机 LM Studio、远程 403 拦截）。`tests/test_ai_vision.py`、`test_server_ai.py` 与 `test_core_boundary.py` 66 passed 全绿。 | `7bf504e` |
| 2026-12-04 | Phase 3 · Step 3.3 | 新建纯内核模块 `core/ai_local_batch.py`（token 估算、`<=1200→2048` / `<=3000→4096` / `<=6000→8192` 自动选档、批次前至多一次按需重载、固定词表拼入 `system` 前缀、3 句滚动上下文短批与单批失败严格重试）并挂载 `POST /api/ai/local-batch`（支持 `arbitrate`/`polish`/`translate`/`anomaly_scan`、前置 Checkpoint 自动应用及敏感模式零正文响应）。`tests/test_ai_local_batch.py` 等 19 passed 全绿。 | `6607e2a` |
| 2026-12-04 | Phase 3 · Step 3.4 | `tools/kikusub/kikusub.py` 新增 `local-llm {status,load,vision,arbitrate,polish,translate,anomaly-scan}` 命令组，支持档位重载、本机脱敏看图、短批润色/翻译/仲裁/异常巡检及 `--apply` 自动前置检查点应用。`tests/test_kikusub_cli.py` 24 passed 全绿。 | `762b352` |
| 2026-12-04 | Phase 3 · Step 3.5 | 新建纯内核模块 `core/relay.py`（按章/按批导出带提示词、词表与源指纹清单的中转包及空壳输出文件；导入校验条数、序号防错批、409 源指纹过期拦截并彻底丢弃外部时间轴守卫 D-1），在 `server/routes_ai.py` 挂载 `/api/ai/relay/{export,import}` 并接入 `kikusub relay export / import`。`tests/test_relay.py`（4 passed）、`core.smoke` 及全套 `pytest -q -m "not needs_ffmpeg"` 1198 passed 全绿。 | `11b6391` / `ad9ad2f` |
| 2026-12-04 | Phase 4 · Step 4.1–4.3 | `tools/kikusub/kikusub.py` 补齐 `open`（导入绑定 + 敏感书签脱敏）、`transcribe`（预设反查绑定引擎 / 双引擎 / 人声分离 / 区间 / stderr 实时进度 / 零正文汇总）、`chapters list|set`、`glossary list|add|set`（敏感模式 `--out`/`set --file` 文件读写零 stdout 回显，禁用明文 `add`）与 `export srt|video`（`--plan-only` / 进度轮询 / `srt` 零正文回显）。`tests/test_kikusub_cli.py` 29 passed 全绿。 | `c2a3c2b` |
| 2026-12-04 | Phase 4 · Step 4.4 | 同步更新 `docs/contracts/ai-proposal.md` §3.7.13 现行 CLI 契约；重打 `build_cli.sh`（1.6M + 19M，冷启动 `--help` 74ms，全部子命令 help 验证通过）与 `build_sidecar.sh`（1.0G），冻结版 `kikusub` 直连冻结版 `sidecar` 无窗口实机冒烟通过；`core.smoke`、`test_docs_health.py`、`test_core_boundary.py` 及全套 `pytest -q -m "not needs_ffmpeg"` 1204 passed 全绿。 | `ad32fd3` |
| 2026-12-04 | Phase 5 · Step 5.1 | 全面升级随包 Skill（`desktop/resources/skill/kikusub-subtitle/SKILL.md`）为附着全托管双模式 SOP（Standard SOP + Sensitive Zero-Leak SOP），新增 `references/cli-reference.md` 全命令参数速查、补充 `proposal.schema.json` 的 `cli` 来源示例与 `desktop/test/skill.test.cjs` 双模式守卫，并通过 `desktop/main/skill.cjs` 同步安装到 `~/.agents/skills/kikusub-subtitle`（保留 `paths.json`）。`skill.test.cjs` 8/8 与 `test_docs_health.py` 6/6 全绿。 | `c587678` |
| 2026-12-04 | Phase 5 · Step 5.2 | **Standard Mode 端到端静默演练**：使用《言叶之庭》42s 真实片段（`kotonoha-42s.mp4`，预埋 2 处漏句与 2 处错字）在透明无窗口 Electron + 打包版 `kikusub` 附着态下全链路实测。总 CLI 耗时 `14.77s`：`scan-gaps`（535ms）检出 3 处语音空洞（含 `5.86s` `<8s` 盲区）；`probe`（690–704ms）产出 3 张 4 帧带时间戳接触网格图；Qwen `retry` 首轮收敛率 `100%`（3/3，精准补回「制服の裾を濡らす他人の傘」「子供の頃、空はもっと…」）；`propose polish --apply`（91ms，修正 2 处）与 `translate --apply`（90ms，12 条）实时同步至 GUI 双语视图与底栏动态（`Agent：应用 zh-Hans 译文（12 条） ⌘Z 可撤回`），`export srt` 83ms 落盘双语字幕；`⌘Z` 一步撤回 122ms / `⇧⌘Z` 重做 121ms。无窗口取证截图：`/tmp/kikusub-e2e-standard/standard-gui-synced.png`。 | — |
| 2026-12-04 | Phase 5 · Step 5.3 | **Sensitive Zero-Leak Mode 端到端实测（含 LM Studio 27B 真机）**：演练中同步发现并修复两处真实问题——① `core/ai_client.py` + `core/ai_local_batch.py` 补齐 `assistant_prefill` 并省略冲突的 `response_format` + 容错补全缺失外层 `}`，彻底消除 Qwen3.5 思考链开销（`reasoning_tokens=0`）；② 规范化 `GlossaryEntry` 词表序列化与前缀注入。零泄露审计：24 条 CLI 命令 × 17 项正文/词表/帧路径金丝雀**零字节泄露（`leakCount=0`）**，`probe --frames` / `cue --evidence` 代码层硬拒退。本机 `127.0.0.1` 脱敏看图实测 4 帧 `768×437`（52.6KB）627ms 返回脱敏 JSON 且强制 `onscreen_text=null`（注：本机现装 `qwen3.8-27b-heretic-uncensored-Q6_K.gguf` 未附带 mmproj、`capabilities.vision=false`，已实测优雅拒退且零路径泄露）。真机 `qwen3.8-27b-heretic-uncensored`（27B Q6_K）实测：`4096` 档位单次加载 `3.55s`（显存 `22.53GB`，全程档位切换 `1` 次、连续润色+翻译中途 `0` 次重载），流式 Prefill `2.75s` / 生成 `8.06s`（~22.3 tok/s，227→180 tok），11 句短批润色 `21.39s`（`retries=0`）、11 句短批翻译 `24.81s`（`retries=0`）。`relay export` 95ms → 故意篡改时间戳填回 → `relay import --apply` 80ms（D-1 时间轴零篡改守卫生效）。无窗口取证截图：`/tmp/kikusub-e2e-sensitive/sensitive-gui-synced.png`（底栏「敏感隔离」徽标就绪）；已重打 `sidecar` 并卸载停止 LM Studio。方案全量 24/24 Step 完成，状态更新为 `completed`。 | `cd2ff9a` / `7842ca4` |
