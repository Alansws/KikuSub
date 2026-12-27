---
created: 2026-11-12 21:26
updated: 2026-12-27
---
# AGENTS.md — 日语影片字幕转录工作台开发指南

本文件面向在此仓库中继续开发的智能体与开发者。**注意：它是索引，不是全文。**

领域契约拆在本地 `docs/contracts/`（仅本地留存，`.gitignore` 已排除，不推远端）。本页只留**定位、结构、红线、索引**，细节看第 3 节。

## 0. 读法（30 秒）

1. 先读本页「红线」与「改动纪律」；
2. **改任何前端界面 / 样式 / 布局 / 视觉优化前，必须先读 [`DESIGN.md`](DESIGN.md)**（唯一设计规范，不读不改）；
3. 按要改的域打开 `docs/contracts/` 里对应的那一份，**别凭记忆改**；
4. 门禁统一走 `bash tools/check/tier.sh`（自动定位 `.venv`）：动手前跑 `l0`（9 项并行，约 6s），合并前跑 `l2`（含并行全量 pytest，约 1 分钟）。单跑 Python / pytest 必须用 `../.venv/bin/python`（或 `.venv/bin/python`），**不要裸用系统 `python` / `python3`**（本机 PATH 可能指向缺依赖的 anaconda 或系统版本）；
5. 全程**不许在本机弹出窗口**（§0.5）。视觉验证一律走无窗口截图，落盘后看图审阅。

## 0.5 无窗口铁律（2026-11-16 用户红线）

**改这个仓库的任何功能，都不许在用户桌面上弹出任何窗口。** 窗口 / Dock 图标 / 抢焦点都会打断用户正在做的事，而验证不需要看见界面。

- **禁止**（只许用户自己做）：`npx electron .`、`npm start`、`desktop/run.sh`、`open build/pack/KikuSub.app`、`rebuild.sh --open`；裸跑 `rebuild.sh` 只构建装配、不打开。
- **允许**（全程无窗口）：`tier.sh`、`pytest`、`npm run check` / `check:svelte` / `build` / `test:main`、`npx electron . --screenshot=…`、`tools/dev/shot.sh`、`tools/shots/` 下的静默脚本。
- **代码兜底**：未打包启动默认拒绝建窗口（退出码 2）；截图用透明窗口取帧。三个开关：`--screenshot`（取证）/ `KIKUSUB_NO_WINDOW=1`（强制无窗口）/ `KIKUSUB_ALLOW_WINDOW=1`（人类显式开窗）。详见 [desktop-lifecycle §3.7](docs/contracts/desktop-lifecycle.md)，守卫 `tests/test_no_window_policy.py`。

## 1. 项目定位与运行方式

**KikuSub** 是 macOS 桌面端日语影视字幕工作台：Electron 主进程 + Svelte 5 渲染层，Python 以内置 FastAPI sidecar 提供内核。主入口是 `desktop/`（旧 Gradio 界面已归档在标签 `v0.9-gradio`，不再演进）。

核心能力域：四套转写引擎（Anime Whisper、Qwen3-ASR + CTC、可选装 FireRedASR2-AED / Parakeet-TDT v3）+ VAD/人声分离/双引擎协同；核对台（视频 + 波形、质检待核、疑难句与单句 WAV 导出、500 步统一历史与里程碑、区间章节、Apple Vision 视觉扫描、HandBrake 式成片导出）；AI 三车道（锁轴润色 / 断句重排 / 双语翻译）+ 随包 Agent 技能与 `kikusub` CLI + 跨片个人词库（词卡/词族/SRS/原声切片）与译法偏好库。

- sidecar 单独启动：`../.venv/bin/python -m server --port 0`（stdout 首行返回 `{"event":"ready","port":…,"token":…}`）。
- 首次真正转录才按需加载/下载模型；界面 / 波形 / 提案链路验证一律用 `KIKUSUB_DEV_SEED`（见 `desktop/README.md`），不要为了验界面去触发权重下载或完整转录。

## 2. 仓库结构（按域，细节读代码）

| 路径 | 职责 |
| --- | --- |
| `core/` | **算法内核包**（无 UI 依赖）。`paths.py` 是运行期路径中枢；`engines.py` 是引擎注册表；`params.py` 是参数规格表。`python -m core.smoke` 与 `tests/test_core_boundary.py` 看守边界：**禁止 import gradio / fastapi**。 |
| `server/` | **服务层（FastAPI）**。`/api/*` 走 Bearer token，`/media/*` 走 `?token=`。路由间共享实现放 `server/payloads.py`，禁止跨路由私有 import（`tests/test_import_graph.py` P4）。**禁止 import UI**。 |
| `desktop/main/` | Electron 主进程：窗口 / 菜单 / 单实例、sidecar 生命周期、退出清理、AI 密钥、技能安装。窗口可见性判定在纯函数 `windowmode.cjs`（§0.5）。 |
| `desktop/renderer/src/` | Svelte 5 渲染层：`views/` 各页面、`components/ui/` 基础原语、`lib/` 纯逻辑与分域状态。`lib/store.svelte.ts` 已重构为**向后兼容再导出门面**，状态内核在 `lib/state/kernel.svelte.ts` 与各域 `*Store.svelte.ts`（如 `cuesStore`、`lexicon.svelte.ts`）；传输层在 `lib/api.ts` + 各域 `*Api.ts` + `lib/api.gen.ts`。纯逻辑一律进 `lib/`，`views/` 只接线。 |
| `desktop/test/` | Node 原生单测（`npm run test:main` 统一运行 `*.test.cjs` 主进程测试与 `*.test.mjs` 渲染层纯逻辑/架构/样式守卫）。 |
| `desktop/resources/skill/` | **随包 Agent 技能**（装到 `~/.agents/skills/`），是给外部 Agent 操作用户字幕的产品功能，**不是**研发规范；改动走 `SKILL.md` 自己的 SOP + `desktop/test/skill.test.cjs`。 |
| `tools/` | `check/`（四层门禁）、`pack/`（构建装配）、`shots/`（静默截图回归）、`dev/`（开发态取证）、`eval/`（评测台）、`kikusub/`（外部 CLI）、`gen/`（OpenAPI → TS 类型）、`release/`（发版闸门）。 |
| `tests/` | pytest 回归（3400+ 例）；`pytest.ini` 的 marker 决定 CI 跳过哪些重依赖用例。 |
| `assets/` | 应用图标源 `assets/app-icon.png`、社交预览与 README 公开截图 `assets/images/`。 |
| `docs/` | **仅本地保留**（`.gitignore` 已排除，不推远端）：领域契约、视觉评审与发版规范，入口是 `docs/README.md`。 |
| `presets.json` / `settings.json` / `models/` / `outputs/` | 运行数据与缓存；改 schema 必须向后兼容旧内容。 |

> 模块清单随重构演进，找功能用 `grep` / `ls`，上表仅列中枢位置。

## 3. 设计与契约索引：改哪块先读哪份

| 你要改的东西 | 先读 | 关键契约 |
| --- | --- | --- |
| **前端 UI / 布局 / 样式 / 视觉重构** | **[DESIGN.md](DESIGN.md)** | **必读唯一设计真源**：双主题 OKLCH 令牌、21 个基础原语、5 条第一性原理与 16 条精简反模式 |
| 核对台交互、词库与风格库 | [docs/contracts/review-console.md](docs/contracts/review-console.md) | §0 不可退让事实表、500 步历史与里程碑、`duration/69`；子契约在 `docs/contracts/review/`（含 `lexicon-and-style.md`） |
| 快捷键与 `⌥Q` 往返 | [docs/contracts/shortcuts-and-mru.md](docs/contracts/shortcuts-and-mru.md) | 注册表、物理键位、MRU、模态守卫、快捷键面板 |
| 启动/退出清理、日志与诊断、**无窗口模式** | [docs/contracts/desktop-lifecycle.md](docs/contracts/desktop-lifecycle.md) | 退出前清理顺序、日志留存、`--screenshot` 取证开关、窗口可见性判定（§3.7） |
| AI 提案 / 双源 / 结构建议 / 断句重排 / 翻译轨 / 技能 | [docs/contracts/ai-proposal.md](docs/contracts/ai-proposal.md) | 源指纹 digest / digest_b、结构校验、`apply_polish()`、D-1～D-6、A1–A14、风格校准 |
| 提示词模板、成片导出、手动代理、媒体 Range | [docs/contracts/export-and-prompt.md](docs/contracts/export-and-prompt.md) | 导出设置必须走 `setExport*`、码控与字体内核、代理写 `*.part.mp4` 再 rename |
| 参数规格、预设、引擎绑定 | [docs/contracts/params-and-presets.md](docs/contracts/params-and-presets.md) | 保存/载入都必须带引擎、跨引擎 409、种子预设 = 当前默认值 |
| 工程护栏与验收分层 | [docs/contracts/engineering-practice.md](docs/contracts/engineering-practice.md) · [verification-tiers.md](docs/contracts/verification-tiers.md) | 规则→测试三级升级、L0–L3 分层、改动→测试映射、无窗口验收 |

## 4. 红线（改之前先确认没踩）

1. **内核边界**：`core/` 不得 import gradio / fastapi / uvicorn / starlette；`server/` 不得 import UI。守卫：`core.smoke` + `tests/test_core_boundary.py` + `tests/test_import_graph.py`。路由间共享实现放 `server/payloads.py`。
2. **提案只有一个实现**：源指纹 digest、结构校验、`apply_polish()` 都在 `core/ai_proposal.py`；前端不得自己算 digest 或另写校验。
3. **并发与取消**：转写必须通过 `jobs.JobRegistry` 单槽占用，取消令牌归属发起会话；**禁止**再引入模块级 `CANCEL_EVENT`。所有外部命令走 `procutil.run_command`（超时/取消/terminate）；ffmpeg/ffprobe 用 `core.paths.ffmpeg_bin()` / `ffprobe_bin()`，**不许写裸命令名**。守卫：`tests/test_no_bare_binaries.py`（B1/B2，AST 判据）。
4. **断句改动必须有数字**：改 `_break_costs` / `partition_cues` / VAD 参数前后，用 `tools/eval/score_srt.py` 对同一区间跑 CER、劈词数、最长条；禁止凭个别样例"看起来更好"。
5. **影片工作区历史只有一条线**：`Session.history` 是 ≤500 步的 `WorkspaceState` 时间线（配合持久化命名里程碑），所有编辑必须带 `label`（词库与风格库为跨片全局资产，各自独立维护 50 步撤销栈）。
6. **用户报障过的交互不许改回**：单击跳转 vs 4px 框选阈值、进度条复用 click-to-seek、`duration/69` 缩放步进、`lib/reviewConstants.ts` + `reviewConstants.test.mjs` 守卫。
7. **前端必读 [`DESIGN.md`](DESIGN.md)（样式/组件红线）**：统一用 `components/ui/` 原语与 `app.css` OKLCH/间距令牌，禁写死 hex 与裸 px，禁跨原语私造控件。守卫：`style-drift.test.cjs` + `design-tokens.test.mjs` + `ui-primitives.test.mjs` + `ui-hygiene.test.mjs` + `layout-rhythm.test.cjs`。
8. **导出设置必须进历史**：一律走 `setExport*` 与 `*ExportStyle*`，禁止视图或 `lib/` 绕过直接写 `exporter.*`（`layering.test.mjs` 守卫）。
9. **打包与跑测分离**：纯 Python 改动跑测试**不用**重打 sidecar（只在装配 `.app` / 发版时跑 `build_sidecar.sh` / `rebuild.sh`）；改 `tools/kikusub/` 后重打 `build_cli.sh`。
10. **改前端必须无窗口真验证**：`tier.sh l1` 跑 `check` + `check:svelte`，再用 `--screenshot` + `KIKUSUB_DEV_EVAL` 或 `tools/dev/shot.sh` / `tools/shots/*.mjs` 静默取证看图；严禁弹可见窗口（§0.5）。
11. **21 个大文件只许变短**（`tests/test_big_file_budget.py`，含 `core/lexicon.py`、`lib/lexicon.svelte.ts`、`lib/api.ts` 等）：动手前先查余量；超限时新功能单开模块或整块抽离完整职责（单独 commit，行为不变），**禁删注释/压单行/拆零碎凑行数**；纯少量接线无可抽时直接上调 `BUDGET` 并写明理由。
12. **新增引擎只改两处**：元信息进 `core/engines.py`（含 `family` / `file_tag` / `reviewable`），推理与分派进 `core/pipeline.py`；禁止在别处写引擎 key 白名单（守卫 `test_no_bare_binaries.py` B3）。
13. **架构/内存/类型硬守卫**：渲染层保持单向无环依赖（`layering.test.mjs`）；改后端 FastAPI/Pydantic 模型后必须跑 `../.venv/bin/python tools/gen/ts_types.py` 同步 `api.gen.ts`（守卫 `test_api_types_fresh.py`）；清理路径禁拉起 torch（`test_memory_lifecycle.py`）；`$effect` 禁读+写同批状态。
14. **不管 200% 页面缩放**：无缩放菜单，布局必塌属正常，禁止加断点或 `zoom200` / `KIKUSUB_ZOOM=2` 用例。见 lifecycle §3.7.1，守卫 `test_no_zoom200_policy`。

## 5. 改动纪律与验证入口

- **分支模型**：`main` 只接收已测改动并打发版 tag；日常新开分支，测试绿了才合入 `main`（**不要直接在 `main` 上改代码**），流程见 [docs/release.md](docs/release.md)。
- **提交粒度**：按层拆分 `core,server` / `desktop` / `tests,tools`（`docs/` 已进 `.gitignore`，仅本地留存）；合入 `main` 前过一遍 [docs/review.md](docs/review.md)。
- **Svelte 零错误基线**：改 `.svelte` 后必跑 `cd desktop && npm run check:svelte`（`desktop/test/svelte-check-baseline.json` 错误数冻结为 **0**，只许保持不许升）。
- **测试编写准则**：只 Mock 边界，不新增私有函数（`_*`）Mock；**禁止在功能迭代中顺手删除/弱化旧测试**（清理须先跑 `pytest --durations=25` 出体检清单再单独提交，且不得触碰 `@pytest.mark.regression` 语义）。

### 四层门禁（`tools/check/tier.sh`）

唯一入口 `tools/check/tier.sh`：**L0** 静态 9 项并行（≈6s）→ **L1** 按改动域定向 → **L2** 合并前全量（含并行 pytest + `vite build` + `test:main`，≈1 分钟）→ **L3** 发版前真实环境。分层映射见 [contracts/verification-tiers.md](docs/contracts/verification-tiers.md)，实操只记四条：

1. **严禁串行裸跑全量 `pytest`**（耗时 ≈4 分钟）与对 `tier.sh` 接 `| grep | head`；全量走 `bash tools/check/tier.sh l2`（自动 `-n auto --dist loadfile`），查错用 `../.venv/bin/python -m pytest --lf -x --tb=short` 或读 `build/tmp/tier-last-fail.log`。
2. **前端定向单测**：`cd desktop && node --test test/<file>.test.mjs` 秒级验证单模块；`npm run test:main` 跑全量 `.cjs` + `.mjs`。
3. **「看一眼界面」≠「出一个包」**：开发态看界面用 `bash tools/dev/shot.sh`，别跑 `rebuild.sh`（耗时差两个数量级）。
4. `capture_matrix.sh` 自己不构建，运行前必须先 `cd desktop && npm run build`，否则会截到旧 dist。

## 6. 发版

**唯一依据是 [docs/release.md](docs/release.md)**。闸门是 `bash tools/release/preflight.sh --with-tests` 与 CI 的 `release-tag` job（拦「tag ≠ 版本」和「tag 不在 main」）。

## 7. 已收官专项结论与内存护栏

VAD / 人声分离 / 四引擎标定等已收官专项的最终结论，以及必须持续遵守的**内存生命周期 6 条硬约束**（清理禁 import torch、共享缓存收口、冷启动不预热、`$effect` 防死循环等），均沉淀在 [in-progress.md](docs/contracts/in-progress.md)；涉及音频/引擎/内存/长片性能改动前先读那一页。
