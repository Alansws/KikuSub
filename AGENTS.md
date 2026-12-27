---
created: 2026-11-12 21:26
updated: 2026-12-21
---
# AGENTS.md — 日语影片字幕转录工作台开发指南

本文件面向在此仓库中继续开发的智能体与开发者。**注意：它是索引，不是全文。**

领域契约拆在本地 `docs/contracts/`（仅本地留存，`.gitignore` 已排除，不推远端）。本页只留**定位、结构、红线、索引**，细节看第 3 节。

## 0. 读法（30 秒）

1. 先读本页「红线」与「改动纪律」；
2. **改任何前端界面 / 样式 / 布局 / 视觉优化前，必须先读 [`DESIGN.md`](DESIGN.md)**（唯一设计规范，不读不改）；
3. 按要改的域打开 `docs/contracts/` 里对应的那一份，**别凭记忆改**；
4. 动手前先让基线变绿：`bash tools/check/tier.sh l0`（约 6–7s）；合并前跑 `bash tools/check/tier.sh l2`（约 1 分钟）。用 `python`（3.12），不要用 `python3`——本机 `python3` 可能是无 pytest 的系统版本；
5. 全程**不许在本机弹出窗口**（§0.5）。验证一律走无窗口路径，截图落盘后用 `read_image` 看。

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

主要能力：

- 四套转写引擎：Anime Whisper、Qwen3-ASR + CTC（逐字时间 + 日语断句）、可选装的
  FireRedASR2-AED / Parakeet-TDT v3（ONNX CPU，权重按需下载）；VAD 分段、人声分离、
  双引擎顺序协同（≥12GB 内存）、时间范围转录、取消后保存已完成字幕。
- 核对台：视频 + 波形、质检待核、疑难句三态协同与单句 WAV 导出、500 步统一历史与持久化里程碑、区间章节与
  独立时刻点解耦、SRT/VTT/ASS/TXT 导出、HandBrake 式画质/码率导出与 Dock 进度、视觉扫描。
- AI 与复利：锁轴润色 / 重排断句 / 双语翻译三条车道、随包 Agent 技能 + `kikusub` CLI；
  跨片复利是个人词库（词库/词族/SRS 复习 + 原声切片 + 交互 HTML/Anki 导出）与风格校准库。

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
| `desktop/renderer/src/` | Svelte 5 渲染层：`views/` 各页面、`lib/store.svelte.ts`（工作区状态与 500 步历史/里程碑）、`lib/api.ts`（传输层）、`lib/reviewConstants.ts`（核对台交互常量）。纯逻辑一律进 `lib/`，`views/` 只接线。 |
| `desktop/resources/skill/` | **随包 Agent 技能**（装到 `~/.agents/skills/`）。是给外部 Agent 操作用户字幕的产品功能，**不是**研发规范，改动走 `SKILL.md` 自己的 SOP + `desktop/test/skill.test.cjs`。 |
| `tools/` | `check/`（四层门禁）、`pack/`（构建装配）、`shots/`（静默截图与界面回归）、`dev/`（开发态取证）、`eval/`（评测台）、`kikusub/`（外部 CLI）、`gen/`（OpenAPI → TS 类型）、`release/`（发版闸门）。 |
| `tests/` | pytest 回归（约 2700 例）；`pytest.ini` 的 marker 决定 CI 跳过哪些重依赖用例。 |
| `assets/` | 应用图标源 `assets/app-icon.png`、社交预览与 README 公开截图 `assets/images/`。 |
| `docs/` | **仅本地保留**（`.gitignore` 已排除，不推远端）：领域契约、视觉评审与发版规范，入口是 `docs/README.md`。 |
| `presets.json` / `settings.json` / `models/` / `outputs/` | 运行数据与缓存；改 schema 必须兼容旧内容。 |

> 模块清单随重构演进，找功能用 `grep` / `ls`，上表仅列出中枢模块。

## 3. 设计与契约索引：改哪块先读哪份

| 你要改的东西 | 先读 | 关键契约 |
| --- | --- | --- |
| **前端 UI / 布局 / 样式 / 视觉重构** | **[DESIGN.md](DESIGN.md)** | **必读唯一设计真源**：双主题 OKLCH 令牌、21 个基础原语、5 条第一性原理与精简反模式 |
| 核对台交互、词库与风格库 | [docs/contracts/review-console.md](docs/contracts/review-console.md) | §0 不可退让事实表、500 步历史与里程碑、`duration/69`；子契约在 `docs/contracts/review/`（含 `lexicon-and-style.md`） |
| 快捷键与 `⌥Q` 往返 | [docs/contracts/shortcuts-and-mru.md](docs/contracts/shortcuts-and-mru.md) | 注册表、物理键位、MRU、模态守卫、快捷键面板 |
| 启动/退出清理、日志与诊断、**无窗口模式** | [docs/contracts/desktop-lifecycle.md](docs/contracts/desktop-lifecycle.md) | 退出前清理顺序、日志留存、`--screenshot` 取证开关、窗口可见性判定（§3.7） |
| AI 提案 / 双源 / 结构建议 / 断句重排 / 翻译轨 / 技能 | [docs/contracts/ai-proposal.md](docs/contracts/ai-proposal.md) | 源指纹 digest / digest_b、结构校验、`apply_polish()`、D-1～D-6、A1–A14、风格校准 |
| 提示词模板、成片导出、手动代理、媒体 Range | [docs/contracts/export-and-prompt.md](docs/contracts/export-and-prompt.md) | 导出设置必须走 `setExport*`、码控与字体内核、代理写 `*.part.mp4` 再 rename |
| 参数规格、预设、引擎绑定 | [docs/contracts/params-and-presets.md](docs/contracts/params-and-presets.md) | 保存/载入都必须带引擎、跨引擎 409、种子预设 = 当前默认值 |
| 工程护栏与验收分层 | [docs/contracts/engineering-practice.md](docs/contracts/engineering-practice.md) · [verification-tiers.md](docs/contracts/verification-tiers.md) | 规则→测试三级升级、L0–L3 分层、改动→测试映射、无窗口验收 |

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
5. **影片工作区历史只有一条线**：`Session.history` 是 ≤500 步的 `WorkspaceState` 时间线（配合持久化命名里程碑），所有编辑必须带 `label`（词库与风格库为跨片全局资产，各自独立维护 50 步撤销栈）。
6. **用户报障过的交互不许改回**：单击跳转 vs 4px 框选阈值、进度条复用 click-to-seek、`duration/69` 缩放步进、`lib/reviewConstants.ts` + `reviewConstants.test.mjs` 守卫。
7. **前端必读 [`DESIGN.md`](DESIGN.md)（样式/组件红线）**：改任何 UI/样式/布局前必须先读 `DESIGN.md`；统一用 `components/ui/` 原语与 `app.css` OKLCH/间距令牌，禁写死 hex 与裸 px，禁止跨过原语私造控件。守卫：`style-drift.test.cjs` + `design-tokens.test.mjs` + `ui-primitives.test.mjs`。
8. **导出设置必须进历史**：一律走 `setExport*` 与 `*ExportStyle*`，禁止视图或 `lib/` 绕过直接写 `exporter.*`（`layering.test.mjs` 守卫）。
9. **改 Python 后要装配 `.app` 才需重打 sidecar**（`build_sidecar.sh` / `rebuild.sh`），跑测试直接用 `.venv` 的 `pytest`；改 `tools/kikusub/` 后重打 `build_cli.sh`。
10. **改前端必须无窗口真验证**：`tier.sh l1` 跑 `check` + `check:svelte`，再用 `--screenshot` + `KIKUSUB_DEV_EVAL` 或 `tools/shots/*.mjs` 静默取证并用 `read_image` 审阅；`npx electron .` / `npm start` / `open *.app` / `rebuild.sh --open` 严禁代劳（§0.5）。
11. **15 个大文件只许变短**（`tests/test_big_file_budget.py`）：改它们前先把这次要用到的纯逻辑抽到 `lib/` 或同层纯函数模块（单独 commit，行为不变）再接线。
12. **新增引擎只改两处**：元信息进 `core/engines.py`（含 `family` / `file_tag` / `reviewable`），推理与分派进 `core/pipeline.py`；禁止在别处写引擎 key 白名单（守卫 `test_no_bare_binaries.py` B3）。
13. **架构/内存/类型硬守卫**：渲染层保持单向依赖（`layering.test.mjs`）、`api.gen.ts` 随 OpenAPI 同步（`test_api_types_fresh.py`）、清理路径禁拉起 torch（`test_memory_lifecycle.py`）、`$effect` 禁读+写同批状态。
14. **不管 200% 页面缩放**：无缩放菜单，布局必塌属正常，禁止加断点或 `zoom200` / `KIKUSUB_ZOOM=2` 用例。见 lifecycle §3.7.1，守卫 `test_no_zoom200_policy`。

## 5. 改动纪律（提交流程）

- **分支模型**：`main` 是主线（只接收已测试改动并打发版 tag）；日常新开分支，测试绿了才合入 `main`（**不要直接在 `main` 上改代码**），流程见 [docs/release.md](docs/release.md)。
- 提交按层拆开：`core,server` / `desktop` / `tests,tools` 各自成 commit（`docs/` 已进 `.gitignore`，仅本地留存）。
- 改动前保持 `git status` 干净；按改动范围跑验证，环境依赖用例按 `pytest.ini` marker 排除；基线 `python -m core.smoke`。
- **改 `.svelte` 后必跑** `npm run check:svelte`（`desktop/test/svelte-check-baseline.json` 错误数冻结为 **0**，只许保持不许升）。
- 合入 `main` 前过一遍 [docs/review.md](docs/review.md)；重复踩坑沉淀进红线、契约或测试（如 `desktop/test/svelte-imports.test.cjs`）。
- **测试编写准则**：
  - **只 Mock 边界，不新增私有函数（`_*`）Mock**；
  - **禁止在功能迭代中顺手删除/弱化旧测试**（清理必须先跑 `pytest --durations=25` 出只读体检清单，再单独提交，且不得触碰 `@pytest.mark.regression` 语义）。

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
