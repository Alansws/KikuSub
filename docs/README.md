# docs 目录说明

这里放两类东西：**现行文档**（跟着代码走，改动时要同步更新）和**历史记录**（某个时间点的
决策与执行日志，只做存档，不再维护）。

## 现行文档

| 文档 | 什么时候看 |
| --- | --- |
| [contracts/ai-proposal.md](contracts/ai-proposal.md) | 改 AI 提案 / 润色 / 翻译 / 结构建议 / 断句重排 / 技能之前必读：AI 这条线的**唯一现行契约**，含冻结决定 D-1～D-6 与验收断言 A1–A10。 |
| [Agent全托管与CLI演进方案-2026-12.md](Agent全托管与CLI演进方案-2026-12.md) | **Agent 全托管与 CLI 演进主台账（2026-12）**：附着模式实时可见、自动 Checkpoint 直改直用、全片三层防漏自循环、敏感内容物理级零泄露隔离（LM Studio 本地全模态/短批 + 人工外带中转）与 Phase 0–5 跨会话执行 Checklist。 |
| [CLI与日语引擎第三轮实测优化计划-2026-12.md](CLI与日语引擎第三轮实测优化计划-2026-12.md) | **第三轮实测深度复盘与 Phase 1–5 优化执行计划（2026-12，已完成）**：基于 `session-696be04e` 与 31 组日语双引擎消融实验，覆盖章节作用域锁与防误覆护栏、人耳交接隔离、QA `replace_range` 脱离修复、Qwen 接 WhisperSeg 与去冗余参数校准、GUI Agent 实时监视驾驶舱。 |
| [CLI与日语引擎第四轮实测优化计划-2026-12.md](CLI与日语引擎第四轮实测优化计划-2026-12.md) | **第四轮实测深度复盘与 Phase 1–5 优化执行计划（2026-12，已完成）**：基于 `session-16d5e1be`（章节三 `#292–#524`）全链路复盘，覆盖 Qwen CTC 断句 `_apply_pauses` 不等式与助词/遮罩防劈修复、补漏防邻句泄露/防纯喘息/防幽灵条加固、双引擎 Diff 假名归一化与仲裁防毁稿护栏、CLI 结构合并与标点清理内核化、长片 `HH:MM:SS` 时间码规范。 |
| [画面文字转录与章节系统重构方案-2026-12.md](画面文字转录与章节系统重构方案-2026-12.md) | **第五轮实测调研与 Phase 1–6 执行方案（2026-12，已完成）**：基于 `session-84205245`（章节四实测）整理，覆盖视觉画面文字（On-Screen Text）帧差边界定位+高清单帧 OCR 敏感零泄露入轨闭环，以及章节系统命名重排、剪辑级 `I`/`O` 随时直建、分章生产驾驶舱与 CLI 原子命令重构。 |
| [个人词库与句首语气词清理-执行方案-2026-12.md](个人词库与句首语气词清理-执行方案-2026-12.md) | **待执行（2026-12-09）**：跨影片个人词库（听写纠错 + 日语语块）与「句首语气词可审查清理」两条需求的施工文档。§1 是逐条核对过的代码事实（含 5 处与外部方案不符之处），§6 是 3 个 Phase / 9 个 commit 的执行顺序，§7 是用真实字幕跑出的验收数字。 |
| [劣质音频急救-技术规划-2026-12.md](劣质音频急救-技术规划-2026-12.md) | **P0 已落地（2026-12-09）**：被遮盖 / 重叠 / 弱远处人声的急救。§1 是代码事实（单声道、全局峰值锁、兜底只认空结果），§10.2–10.3 是 5 句实测，§4（第二层模型）**整体搁置**。**现行实现看 [`contracts/review-console.md`](contracts/review-console.md)「劣质音频急救」**，本文件是调研与选型依据。 |
| [右侧边栏重构与质检字幕优化方案-2026-12.md](右侧边栏重构与质检字幕优化方案-2026-12.md) | **第六轮实测复盘与落地记录（2026-12，已完成）**：Q1–Q7 已确认、Phase 1–5 已完成；保留质检修复、换行防线、纯拟声词过滤和侧栏改造的决策与实测过程。当前行为以契约为准。 |
| [../DESIGN.md](../DESIGN.md) | **设计系统（v2 · macOS Native Pro Studio）**：双主题语义 Token、物理质感组件原语、排版密度与 11 视图骨架规范；改 UI 前必读。 |
| [UI_REFACTOR_PLAN.md](UI_REFACTOR_PLAN.md) | **全站 macOS 原生质感重构计划（Phase 1–5）**：工程防线、分阶段文件清单、验收 Checklist 与《功能零丢失迁移对照表》。 |
| [../PRODUCT.md](../PRODUCT.md) | **产品事实**：用户、定位、运行上下文、能力与约束、产品原则。 |
| [../AGENTS.md](../AGENTS.md) | **索引**：项目定位、仓库结构、红线与改动纪律、契约索引（2026-11-13 起瘦身为索引，正文拆到 `contracts/`）。 |
| [contracts/engineering-practice.md](contracts/engineering-practice.md) | **方法论**：长期项目的五类失控与五道护栏在本仓库的落点、规则→测试的升级路径、多模型协作命令。新接手先读这份。 |
| [contracts/params-and-presets.md](contracts/params-and-presets.md) | **参数与预设**：默认值唯一来源、预设必须绑定引擎、跨引擎载入 409、四套种子预设的素材条件与旧预设处理。改参数面板或 `presets.json` 前必读。 |
| [contracts/](contracts/) | **分域契约正文**：`review-console.md`（核对台/内核边界/历史/主题）、`desktop-lifecycle.md`（启动/日志/退出清理）、`ai-proposal.md`（AI 提案 / 润色 / 翻译 / 结构建议 / 断句重排 / 技能，含冻结决定 D-1～D-6 与验收断言 A1–A10）、`export-and-prompt.md`（提示词/成片导出/代理）。改哪块先读哪份。 |
| [contracts/in-progress.md](contracts/in-progress.md) | **进行中的专项**：转录引擎标定、日语引擎优化路线（P0–P3）做到哪一步、下一步是什么、止损线在哪里。接手跨会话任务先读这份。 |
| [frontend-refactor-2026-11.md](frontend-refactor-2026-11.md) | **本轮前端重塑主台账（2026-11）**：Cue Script 视觉世界、四段导航与「锁轴润色 / 重排润色 / 双语翻译」命名、五步路线、HIG 审查与高保真原型。开始任何 UI 改动前先读这份；旧 plan 已由它取代。 |
| [review.md](review.md) | **合入前自审清单**：Review 四件事的可执行版本、本仓库的硬检查、单模型下的三个补偿动作（隔一轮再读 / 给置信度 / 换入口找问题）。配合 PR 模板用。 |
| [backlog.md](backlog.md) | **待办唯一入口**：P1/P2 与「明确不做」的清单。发现的问题写这里，别只写在会话里；完成时移到「已完成」并留 commit。 |
| [P1-VAD后端AB实验方案-2026-11-20.md](P1-VAD后端AB实验方案-2026-11-20.md) | **VAD 后端 A/B 的冻结方案与实测**：Silero 20s/10s、TEN-VAD、WhisperSeg 的候选组、同区间指标、判据与结论；含 13 条漏块逐条诊断、超长条上限标定与 WhisperSeg 默认切换。改 VAD 默认前先读这份。 |
| [P2-双引擎顺序协同设计-2026-11-20.md](P2-双引擎顺序协同设计-2026-11-20.md) | **P2 冻结设计**：角色配对、单槽两 pass、release + 内存闸门、第二列只读、ensemble 补漏进质检、验收口径；第一步 `core/ensemble.py` 已落地。 |
| [P3-人声分离仅VAD-2026-11-20.md](P3-人声分离仅VAD-2026-11-20.md) | **P3 设计与实测**：人声分离默认只喂 VAD、ASR 仍读原声（与未开分离逐字节一致）；歌曲段/对白段两组 `score_srt` 对照，以及 `to_asr` 高级档的适用边界。改人声分离默认行为前先读。 |
| [日语引擎优化路线-2026-11.md](日语引擎优化路线-2026-11.md) | **日语引擎的现行优化路线**：逐条核实外部建议，给出 P0/P1/P2 排序（句首补回、置信度质检、第二引擎复核、ForcedAligner）、验收口径与止损线。 |
| [双引擎复核与工作流-需求-2026-11.md](双引擎复核与工作流-需求-2026-11.md) | **拍板终稿与落地记录**：Q1–Q12 终稿、双引擎整片对照、第二版按媒体落盘、双源润色与长片智能分段、侧栏 `⌘1..⌘8`（断句重排后顺延）；S1–S4 已完成。 |
| [contracts/review-console.md](contracts/review-console.md) | **核对台现行契约**：交互、编辑历史、质检、校对断点、疑难句标记、单句音频导出与劣质音频急救。改核对台行为以它为准；已完成方案见归档记录。 |
| [templates/feature-plan.md](templates/feature-plan.md) | **方案模板**（人能看懂的四件事）：界面怎么变 / 思路与改动范围 / 特殊情况与取舍 / 怎么验收。大改入 `sprints/`，小改贴 PR。 |
| [release.md](release.md) | **发版规范**：四步流程（合入审查 → 本地实测 → 打包分发 → 发布日志）、版本号与分支模型、回滚口径、Release notes 模板。发版前必读。 |
| [../README.md](../README.md) · [../README_EN.md](../README_EN.md) | 用户安装与使用说明。 |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | 开发环境、测试与提交流程。 |

## 审计与排查（点时间的体检结论）

结论会过期，**过期的结论按"历史记录"对待**。每轮治理完成后回来更新它自己的状态，别让它变成下一篇死文档。

| 文档 | 是什么 |
| --- | --- |
| [audits/2026-11-13-长期开发规范排查.md](audits/2026-11-13-长期开发规范排查.md) | 对照《如何用 AI 长期开发一个复杂项目》第八章 17 条清单的逐条判定、P0/P1/P2 缺口与四批迭代路线（2026-11-13，HEAD `a457b7e`）。 |

## 历史记录（存档，不再更新）

这些文件记录了当时的判断、实验与踩坑，内容可能已经过时（例如仍在描述 Gradio 界面或
已经换掉的实现）。**不要按它们改代码**，需要确切现状以 `AGENTS.md` 与源码为准。

| 文档 | 主题 |
| --- | --- |
| [archive/macOS原生应用改造规划-2026-11.md](archive/macOS原生应用改造规划-2026-11.md) | 从 Gradio 迁到 Electron 的初始规划（已完成）。 |
| [archive/macOS改造执行记录-2026-11.md](archive/macOS改造执行记录-2026-11.md) | 迁移过程中的逐阶段执行记录。 |
| [archive/代码评审与优化路线图-2026-11.md](archive/代码评审与优化路线图-2026-11.md) | 代码评审结论与优化排序。 |
| [archive/优化清单-确认执行第一版.md](archive/优化清单-确认执行第一版.md) | 第一轮优化项与确认结果。 |
| [archive/P1-1-P1-3-P2-3-执行记录.md](archive/P1-1-P1-3-P2-3-执行记录.md) | 词边界、编码复用、异步选择、评测台的落地记录。 |
| [archive/第三轮优化方案-VAD召回与段内吃字.md](archive/第三轮优化方案-VAD召回与段内吃字.md) | VAD 召回与段内吃字的方案。 |
| [archive/第三轮执行记录.md](archive/第三轮执行记录.md) | 第三轮的实测与结论。 |
| [archive/转录标定-AnimeWhisper-2026-11.md](archive/转录标定-AnimeWhisper-2026-11.md) | Anime Whisper 默认参数与 VAD 策略的标定记录（素材、测法、数字、未解决项）。 |
| [archive/转录标定-Qwen-2026-11.md](archive/转录标定-Qwen-2026-11.md) | Qwen3-ASR + CTC 的标定记录：分窗 VAD、默认参数、内存实测（16GB 标错）、通用对齐层精度。 |
| [archive/转录标定-中文-2026-11.md](archive/转录标定-中文-2026-11.md) | 两个中文引擎（SenseVoice / FireRed）的标定记录：时间戳偏移、soft-max 窗口、词边界断句、能量对齐，以及 345s 素材上的 CER/边界 F1。 |
| [archive/优化效果实测报告-第一批与第二批.md](archive/优化效果实测报告-第一批与第二批.md) | 两批优化的实测数字。 |
| [archive/AI优化与翻译-开发文档-2026-11.md](archive/AI优化与翻译-开发文档-2026-11.md) | AI 优化与翻译的原始方案与 M1–M4 执行记录（2026-11-11 写于动工前，已完成归档）。现行契约见 `contracts/ai-proposal.md`，**禁止照它改代码**。 |
| [archive/核对台字幕编辑与疑难句管理-落地记录-2026-12.md](archive/核对台字幕编辑与疑难句管理-落地记录-2026-12.md) | 2026-12 核对台功能已落地；保留决策、状态迁移口径、验收结果与未纳入首版的范围。现行实现以 `contracts/review-console.md` 和源码为准。 |
| [archive/gradio-legacy.md](archive/gradio-legacy.md) | 已移除的 Gradio 面板契约（幻觉门控明细、质检队列单一数据源），**禁止照它改代码**。 |
| [archive/技术评审-转录效果与性能优化清单（第一版·备用）.md](archive/技术评审-转录效果与性能优化清单（第一版·备用）.md) | 第一版评审备份。 |
| [archive/并发-子进程-日志加固记录.md](archive/并发-子进程-日志加固记录.md) | 单槽任务、子进程取消与日志链路的加固过程。 |
| [sprints/2026-11-ui/](sprints/2026-11-ui/) | 2026-11 界面重做（P0/P1/细节打磨）的文本记录：设计决策、逐轮落地、交接说明。截图只在本机 `.oil-ui/`。 |
| [sprints/2026-11-settings-redesign/](sprints/2026-11-settings-redesign/) | 2026-11 设置页重构：方案（页签骨架、令牌、主题缩略图）、5 个提交的落地记录与三主题 × 四页签取证（`tools/shots/capture_settings_matrix.sh`）。 |
| [archive/最终完善记录-2026-11.md](archive/最终完善记录-2026-11.md) | 收尾阶段的问题清单与修复。 |
| [archive/ui-refactor-plan.md](archive/ui-refactor-plan.md) | 已被 `frontend-refactor-2026-11.md` 取代的界面重构分步计划（Step 1–8）。 |
| [archive/界面设计优化分析-2026-11.md](archive/界面设计优化分析-2026-11.md) | 已被 `frontend-refactor-2026-11.md` 取代的界面骨架与视觉规则存量审计。 |
| [archive/DESIGN.v1.md](archive/DESIGN.v1.md) | 旧版 Cue Script 设计系统归档（已被 2026-11-29 新版 `DESIGN.md` 取代，**禁止照它改代码**）。 |

## 图片

- `images/`：README 用的当前界面截图（由 `desktop` 的自截图机制生成，见
  [desktop/README.md](../desktop/README.md)）。
- `app-icon.png`：**唯一应用图标源**（1024×1024、RGBA，圆角与投影已烘进图里）。
  README / README_EN 头部与 `tools/pack/make_icon.swift`（生成 `icon.icns`）都读它；
  换图标只换这一张，然后重跑 `tools/pack/build_app.sh`。
- `social-preview.*`：仓库社交预览卡（1280×640）。`social-preview.svg` 是源文件，
  `social-preview.png` 是渲染结果——它需要手工在 GitHub 仓库 Settings → Social preview 上传，
  改仓库文件不会自动更新。
- `archive/`：旧 Gradio 界面截图与旧波形 logo（`logo-waveform.*`），仅作历史对照。
