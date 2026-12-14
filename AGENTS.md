---
created: 2026-11-12 21:26
updated: 2026-12-11 20:00
---
# AGENTS.md — 日语影片字幕转录工作台开发指南

本文件面向在此仓库中继续开发的智能体与开发者。**注意：它是索引，不是全文。**

2026-11-13 起领域契约拆到 `docs/contracts/`（错误的文档比没有文档更可怕）。本页只留**定位、结构、红线、索引**，细节看第 3 节。

## 0. 读法（30 秒）

1. 先读本页「红线」与「改动纪律」；
2. 按要改的域打开 `docs/contracts/` 里对应的那一份，**别凭记忆改**；
3. 动手前先让基线变绿：`bash tools/check/tier.sh l0`（约 6s）；首次接手再跑一次
   `tier.sh l2`（约 1 分钟）。用 `python`（3.12），不要用 `python3`——本机 `python3`
   是 3.14，连 pytest 都没装。
4. 全程**不许在本机弹出窗口**（§0.5）。验证一律走无窗口路径，截图落盘后用 `read_image` 看。
5. 改之前先看对应契约的「不可退让」段；改完按 §5 跑对应层门禁。

## 0.5 无窗口铁律（2026-11-16 用户红线）

**改这个仓库的任何功能，都不许在用户桌面上弹出任何窗口。** 窗口 / Dock 图标 / 抢焦点都会打断
用户在这台电脑上正在做的别的事，而验证不需要看见界面。

- **禁止**（只许用户自己做）：`npx electron .`、`npm start`、`desktop/run.sh`、
  `open build/pack/KikuSub.app`、`rebuild.sh --open`；裸跑 `rebuild.sh` 只构建装配、不打开。
- **允许**（全程无窗口）：`pytest`、`npm run check` / `check:svelte` / `build` / `test:main`、
  `npx electron . --screenshot=…`、`tools/shots/` 下的静默脚本；截图落盘后用 `read_image` 看。
- **代码兜底**：未打包启动默认拒绝建窗口（退出码 2）；截图用透明窗口取帧。三个开关的语义是
  `--screenshot`（取证）/ `KIKUSUB_NO_WINDOW=1`（强制无窗口）/ `KIKUSUB_ALLOW_WINDOW=1`（人类显式开窗），
  判定与细节见 [desktop-lifecycle §3.7](docs/contracts/desktop-lifecycle.md)，
  守卫是 `tests/test_no_window_policy.py`。

## 1. 项目定位与运行方式

这是一个 **macOS 桌面应用**形态的日语影视字幕工作台：Electron 主进程 + Svelte 5 渲染层，Python 以内置 sidecar（FastAPI）提供内核。面向动漫、电影、Galgame、广播剧等音频场景。

主要能力（**产品事实以 [PRODUCT.md](PRODUCT.md) 为准**，这里只点会碰到的几条）：

- 四套转写引擎：Anime Whisper、Qwen3-ASR + CTC（逐字时间 + 日语断句）、可选装的
  FireRedASR2-AED / Parakeet-TDT v3（ONNX CPU，权重按需下载）；VAD 分段、人声分离、
  双引擎顺序协同（≥12GB 内存）、时间范围转录、取消后保存已完成字幕。
- 核对台：视频 + 波形、质检待核队列、疑难句标记与单句音频导出、50 步统一历史、
  SRT/VTT/TXT 导出、参数预设与任务报告、章节与校对断点。
- AI：润色 / 翻译平行轨、结构建议、断句重排、随包 Agent 技能；跨片复利是个人词库
  与翻译风格记忆库。

**主入口是 `desktop/`**；旧 Gradio 界面归档在标签 `v0.9-gradio`，不再演进。

开发模式（安装 `requirements.txt`、`desktop/npm install` 与系统 `ffmpeg` 后）：

```bash
cd desktop && npm run build && npm start   # 人类手动看界面；智能体一律别用（§0.5）
```

> 开发模式默认**不弹窗**：`npm start` / `desktop/run.sh` 是显式人入口（内部设
> `KIKUSUB_ALLOW_WINDOW=1`）；直接 `npx electron .` 会被拒绝。智能体用 `--screenshot`（§0.5）。

sidecar 也可单独启动：`python -m server --port 0`，stdout 首行是 `{"event":"ready","port":…,"token":…}`。

首次真正转录时才加载（必要时下载）模型。界面 / 波形 / 提案链路的验证用 `KIKUSUB_DEV_SEED`
（见 `desktop/README.md`），不要为了跑一次界面去触发权重下载或完整转录。

## 2. 仓库结构（按域，细节读代码）

| 路径 | 职责 |
| --- | --- |
| `core/` | **算法内核包**（无 UI 依赖）。`paths.py` 是运行期路径中枢；`engines.py` 是引擎注册表（新增引擎只改它 + `pipeline.py`）；`params.py` 是参数规格表。`python -m core.smoke` 与 `tests/test_core_boundary.py` 看守边界：**禁止 import gradio / fastapi**。 |
| `server/` | **服务层（FastAPI）**。`/api/*` 走 Bearer token，`/media/*` 走 `?token=`。路由间共享实现放 `server/payloads.py`，禁止跨路由私有 import（`tests/test_import_graph.py` P4）。**禁止 import UI**。 |
| `desktop/main/` | Electron 主进程：窗口 / 菜单 / 单实例、sidecar 生命周期、退出清理、AI 密钥、技能安装。窗口可见性判定是纯函数 `windowmode.cjs`（§0.5）。 |
| `desktop/renderer/src/` | Svelte 5 渲染层：`views/` 各页面、`lib/store.svelte.ts`（工作区状态与 50 步历史）、`lib/api.ts`（传输层）、`lib/reviewConstants.ts`（核对台交互常量）。纯逻辑一律进 `lib/`，`views/` 只接线。 |
| `desktop/resources/skill/` | **随包 Agent 技能**（装到 `~/.agents/skills/`）。是给外部 Agent 操作用户字幕的产品功能，**不是**研发规范，改动走 `SKILL.md` 自己的 SOP + `desktop/test/skill.test.cjs`。 |
| `tools/` | `check/`（四层门禁）、`pack/`（构建装配）、`shots/`（静默截图与界面回归）、`dev/`（2.3s 开发态取证）、`eval/`（转写评测台）、`kikusub/`（外部 CLI）、`gen/`（OpenAPI → TS 类型）、`release/`（发版闸门）。 |
| `tests/` | pytest 回归（约 2200 例）；`pytest.ini` 的 marker 决定 CI 跳过哪些重依赖用例。 |
| `docs/` | 契约与索引，入口是 [docs/README.md](docs/README.md)。 |
| `presets.json` / `settings.json` / `models/` / `outputs/` | 运行数据与缓存；改 schema 必须兼容旧内容。 |

> 完整的模块清单会随重构天天变，所以**不在这里维护**——要找某个功能，用 `grep` / `ls`，
> 比读一份三个月前的清单可靠。例外是那几个「改之前必须知道它在哪」的中枢模块，
> 已在上表点名。

## 3. 契约索引：改哪块先读哪份

| 你要改的东西 | 先读 | 关键契约 |
| --- | --- | --- |
| 核对台交互（索引 + 子契约） | [docs/contracts/review-console.md](docs/contracts/review-console.md) | 单击/框选阈值、50 步历史、`duration/69`、主题覆盖块、选区 clamp；§1–§5 在 `docs/contracts/review/` |
| 启动/退出清理、日志与诊断、模型目录、快捷键、单实例、截图开关、**无窗口模式** | [docs/contracts/desktop-lifecycle.md](docs/contracts/desktop-lifecycle.md) | 退出前清理顺序、日志留存、`--screenshot` 取证开关、窗口可见性判定（§3.7） |
| AI 提案 / 双源 / 结构建议 / 断句重排 / 翻译轨 / 技能 | [docs/contracts/ai-proposal.md](docs/contracts/ai-proposal.md) | 源指纹 digest / digest_b、结构校验、`apply_polish()`、D-1～D-6、A1–A10、结构建议 3.7.5 |
| 提示词模板、成片导出、手动代理、媒体 Range | [docs/contracts/export-and-prompt.md](docs/contracts/export-and-prompt.md) | 导出设置必须走 `setExport*`、代理写 `*.part.mp4` 再 rename |
| 参数规格、预设、引擎绑定 | [docs/contracts/params-and-presets.md](docs/contracts/params-and-presets.md) | 保存/载入都必须带引擎、跨引擎 409、种子预设 = 当前默认值 |
| 想理解「为什么这么定规矩」/接手这套流程 | [docs/contracts/engineering-practice.md](docs/contracts/engineering-practice.md) | 五类失控的对照、五道护栏落点、规则→测试的三级升级、多模型协作 |
| 改完该跑什么 / CI 漏了什么 | [docs/contracts/verification-tiers.md](docs/contracts/verification-tiers.md) | L0–L3 分层、改动→测试映射、无窗口验收 |

## 4. 红线（改之前先确认没踩）

1. **内核边界**：`core/` 不得 import gradio / fastapi / uvicorn / starlette；`server/` 不得 import UI。
   守卫：`core.smoke` + `tests/test_core_boundary.py`（含 `test_import_graph.py`）。路由间共享实现放 `server/payloads.py`。
2. **提案只有一个实现**：源指纹 digest、结构校验、`apply_polish()` 都在 `core/ai_proposal.py`；
   前端不得自己算 digest 或另写校验。
3. **并发与取消**：转写必须通过 `jobs.JobRegistry` 单槽占用，取消令牌归属发起会话；
   **禁止**再引入模块级 `CANCEL_EVENT`。所有外部命令走 `procutil.run_command`（超时/取消/terminate）；
   ffmpeg/ffprobe 用 `core.paths.ffmpeg_bin()` / `ffprobe_bin()`，**不许写裸命令名**。
   守卫：`tests/test_no_bare_binaries.py`（B1/B2，AST 判据）。
4. **断句改动必须有数字**：改 `_break_costs` / `partition_cues` / VAD 参数前后，用
   `tools/eval/score_srt.py` 对同一区间跑 CER、劈词数、最长条；禁止凭个别样例"看起来更好"。
5. **历史只有一条线**：`Session.history` 是 ≤50 步的 `WorkspaceState` 时间线，所有编辑必须带 `label`；
   禁止按域拆历史、禁止双栈。
6. **用户报障过的交互不许改回**：单击跳转 vs 框选阈值、进度条复用 click-to-seek、
   缩放步进 `duration/69`——改回去等于复活旧 bug。
7. **主题只走令牌**：色板 = `app.css` 两块 `html[data-palette][data-theme]` + 注册表一条；
   组件不写主题分支，分隔线不许退回 5% 灰。守卫：`style-drift.test.cjs` + `design-tokens.test.mjs`。
8. **导出设置必须进历史**：一律走 `setExport*`（Mode/Track/Resolution/Quality/Aspect/FitMode/Codec/
   ColorSpace/Performance/Chapters/Clip/Srt/OutDir）与 `*ExportStyle*`，禁止直接写 `exporter.*`。
9. **改 Python 后要装配 `.app` 就必须先重打 sidecar**（`build_sidecar.sh` / `rebuild.sh`）；
   `build_app.sh` 会因为 sidecar 比源码旧直接退出，这是有意的。**只是跑测试不需要**——
   `.venv` 直跑 pytest 即可，别把 125s 的打包塞进每次改动。改 `tools/kikusub/` 后重打 `build_cli.sh`。
10. **改前端必须真验证，但不许开窗**：`tier.sh l1` 会跑 `check` + `check:svelte`，再用
    `--screenshot` + `KIKUSUB_DEV_EVAL` 静默断言实际页面（单击跳转、抖动单击不建选区、缩放、保存），
    或跑 `verify_reshape_flow.mjs` / `verify_review_transport.mjs`；只看编译通过不算验证。
    **「手点一遍」不许成为打开窗口的理由**（§0.5）。
11. **15 个大文件只许变短**（`tests/test_big_file_budget.py`，BUDGET 是唯一数字来源）：
    改它们前先把**这次要用到的**纯逻辑抽到 `lib/`（单独 commit，行为不变）再接线。
12. **新增引擎只改两处**：元信息进 `core/engines.py`（含 `family` / `file_tag` / `reviewable`），推理对象与分派进 `core/pipeline.py`；
    `server/routes_jobs.py` 按 `family` 选配置，报告/质检按 `family` 选口径。**禁止**在别处再维护引擎 key 白名单
    （踩过：`if engine == "qwen": ... else: whisper` 会把未知引擎静默当 Whisper）。
    守卫：`tests/test_no_bare_binaries.py` B3。
13. **不许弹窗**：任何验证都走无窗口路径（§0.5）。`npx electron .`、`npm start`、`open *.app`、
    `rebuild.sh --open` 只允许用户自己做，不许代劳；截完图用 `read_image` 看，不要摆到桌面上。
14. **不管 200% 页面缩放**（2026-11-24）：无缩放菜单，布局必塌属正常，禁止加断点或
    `zoom200`/`KIKUSUB_ZOOM=2` 用例。见 lifecycle §3.7.1，守卫 test_no_zoom200_policy。

## 5. 改动纪律（提交流程）

- **分支模型**：`main` 是主线（只接收已测试的改动、只在这打发版 tag）；日常开发新开一个分支。
  测试绿了才合入 `main`。**不要直接在 `main` 上改代码**——那会让下次合并变成冲突。
  完整四步与回滚口径见 [docs/release.md](docs/release.md)。
- 提交按层拆开：`core,server` / `desktop` / `docs` 各自成 commit，不要把渲染层和内核混成一个包。
- 改动前 `git status` 必须是干净的（或明确知道自己在改哪几个文件）；不要在混杂工作区上叠加新改动。
- 验证按**改动范围**跑（见「验证时机」表）；环境依赖的用例用 marker 排除
  （`-m "not needs_macos"` 等，见 `pytest.ini`）。基线命令：`python -m core.smoke`。
- **改 `.svelte` 后多跑一步** `npm run check:svelte`：错误数冻结在
  `desktop/test/svelte-check-baseline.json`（当前 **0**，只许保持不许升；`warnings` 单独计数）。
  `tsc` 看不到 `.svelte`，这一步是目前唯一的类型防线。
- 合入 `main` 前过一遍 [docs/review.md](docs/review.md) 的自审清单。
- 规则沉淀：同一位置反复出错就把结论写进「红线」或对应契约；能变成测试的优先变成测试
  （`desktop/test/svelte-imports.test.cjs` 是范例）。

### 验证时机（改什么 → 必跑什么）

唯一入口 `tools/check/tier.sh`：**L0** 静态（≈6s）→ **L1** 按改动域 → **L2** 合并前全量 →
**L3** 发版前真实环境。**严禁**对 `tier.sh` 接 `| grep ... | head`；查错用
`pytest --lf -x --tb=short` 或读 `build/tmp/tier-last-fail.log`。L1 选中 ≥8 文件自动并行；分层、映射与 CI 对齐见
[contracts/verification-tiers.md](docs/contracts/verification-tiers.md)，这里只留三条：

1. **「看一眼界面」≠「出一个包」**：看界面用 `bash tools/dev/shot.sh`；`rebuild.sh` 是出包。
   两者差两个数量级。
2. 纯 Python 改动跑测试**不用**重打 sidecar（只在装 `.app` / 发版时重打）。
3. `capture_matrix.sh` 自己不构建，不先 `npm run build` 会截到旧 dist。

## 6. 发版

**唯一依据是 [docs/release.md](docs/release.md)**。闸门是 `bash tools/release/preflight.sh --with-tests`
与 CI 的 `release-tag` job（拦「tag ≠ 版本」和「tag 不在 main」）。

## 7. 进行中的专项（跨会话必须能接上）

引擎标定、日语优化路线 P0–P3 等长期专项的「做到哪、下一步」已拆到
[in-progress.md](docs/contracts/in-progress.md)；接手时先读那一页，别在这里重复。
