# docs 目录说明

这里只留两类东西：**跟着代码走的现行文档**，以及**改引擎默认值时还要回看的实测记录**。
已经做完、结论进了契约的施工清单不放在这里——那些文件会把「待执行」写成现行标准。

## 现行文档

| 文档 | 什么时候看 |
| --- | --- |
| [../DESIGN.md](../DESIGN.md) | **设计系统（v2 · macOS Native Pro Studio）**：双主题语义 Token、组件原语、排版密度与视图骨架。改 UI 前必读，也是界面的唯一视觉标准。 |
| [../PRODUCT.md](../PRODUCT.md) | **产品事实**：用户、定位、运行上下文、能力与约束、产品原则。 |
| [../AGENTS.md](../AGENTS.md) | **索引**：项目定位、仓库结构、红线与改动纪律、契约索引。细节在 `contracts/`，不要把规则写回这一页。 |
| [contracts/](contracts/) | **分域契约正文**。改哪块先读哪份，见下表。 |
| [contracts/review-console.md](contracts/review-console.md) | 核对台契约**索引 + §0 不可退让事实表**（12 条，带守卫）。改前先读 §0，再按路由表打开 `contracts/review/` 的子契约：`playback-timeline.md` / `editing-history.md` / `qa-and-assist.md` / `shell-and-theme.md` / `lexicon-and-style.md`。 |
| [contracts/desktop-lifecycle.md](contracts/desktop-lifecycle.md) | 启动、退出清理、日志、模型目录、无窗口模式。 |
| [contracts/shortcuts-and-mru.md](contracts/shortcuts-and-mru.md) | **键盘快捷键与 `⌥Q` 往返**：注册表、物理键位、MRU、模态守卫、快捷键面板。改 `onKey` / 改键前读。 |
| [contracts/ai-proposal.md](contracts/ai-proposal.md) | AI 提案 / 润色 / 翻译 / 结构建议 / 断句重排 / 技能 / **翻译风格记忆库**。冻结决定 D-1～D-6、验收断言 A1–A14 在开头。 |
| [contracts/export-and-prompt.md](contracts/export-and-prompt.md) | 提示词模板、成片导出（范围、分章、码控两态、舞台）、手动代理。 |
| [contracts/params-and-presets.md](contracts/params-and-presets.md) | 参数默认值、预设必须绑定引擎、跨引擎载入 409。 |
| [contracts/engineering-practice.md](contracts/engineering-practice.md) | 长期项目的护栏、规则如何变成测试、多模型协作。新接手先读这份。 |
| [contracts/verification-tiers.md](contracts/verification-tiers.md) | **改完跑什么**：L0–L3 四层的命令、实测耗时、改动→测试映射（`tools/check/tier.sh`）与 CI 对齐缺口。 |
| [contracts/in-progress.md](contracts/in-progress.md) | 引擎标定与日语优化路线**做到哪一步**、止损线在哪里。已收官专项只留「结论 + 入口」。 |
| [export-benchmark-2026-12.md](export-benchmark-2026-12.md) | 导出性能实测与**未采纳**方案的理由。改编码参数前先读。 |
| [P1-VAD后端AB实验方案-2026-11-20.md](P1-VAD后端AB实验方案-2026-11-20.md) | VAD 后端 A/B 的候选、同区间指标与结论。改 VAD 默认前先读。 |
| [P2-双引擎顺序协同设计-2026-11-20.md](P2-双引擎顺序协同设计-2026-11-20.md) | 单槽两 pass、内存闸门、副稿补漏的冻结设计与收官数字。 |
| [P3-人声分离仅VAD-2026-11-20.md](P3-人声分离仅VAD-2026-11-20.md) | 人声分离默认只喂 VAD 的对照实验。改这个默认前先读。 |
| [日语引擎优化路线-2026-11.md](日语引擎优化路线-2026-11.md) | 句首补回、置信度质检、第二引擎复核的排序、验收与止损线。 |
| [双引擎复核与工作流-需求-2026-11.md](双引擎复核与工作流-需求-2026-11.md) | Q1–Q12 拍板与 S1–S4 落地记录。行为以契约为准，这里留「为什么这么定」。 |
| [sprints/2026-12-job-slots/plan.md](sprints/2026-12-job-slots/plan.md) | **未实施**：把全局单槽拆成 compute / io。两处开放决策还没拍板，不要按这份方案改代码。 |
| [sprints/2026-12-ai-batch-and-header-redesign/plan.md](sprints/2026-12-ai-batch-and-header-redesign/plan.md) | **已实施**：AI 外发分批工作流（`aiChunkPlan` 唯一引擎，根治改条数死锁与三套分批系统冲突）与润色/翻译顶栏信息架构重构（压成单条 44px 工作条）。§5 四项取舍按方案 A 落地，结论见 §7。 |
| [sprints/2026-12-review-console-fixes/plan.md](sprints/2026-12-review-console-fixes/plan.md) | **已实施**：无极倍速（0.25×–4× 连续 + 常驻胶囊 + 对数滑杆）、添加空字幕 / 急救采纳不再踢回原文模式、AI 补译直接落轨。含行号索引、验收命令与 §9 落地结论（含三处偏差与一处待办）。 |
| [backlog.md](backlog.md) | **待办唯一入口**。发现的问题写这里；完成时移到「已完成」并留 commit。 |
| [review.md](review.md) | 合入 `main` 前的自审清单。 |
| [release.md](release.md) | 发版四步、版本号、分支模型、回滚。 |
| [templates/feature-plan.md](templates/feature-plan.md) | 方案模板：界面怎么变、改动范围、取舍、怎么验收。 |
| [2026-12-15-时刻点解耦-词库词族标签与前端视觉重构-待执行清单.md](2026-12-15-时刻点解耦-词库词族标签与前端视觉重构-待执行清单.md) | **待执行（T1–T4）**：时刻点与章节彻底解耦、个人词库词族/未归组抽屉 Bug/衍生子卡直达流程、Tag 系统完善、词库前端视觉瘦身去灰砖与 `DESIGN.md` 规范更新。 |
| [../README.md](../README.md) · [../README_EN.md](../README_EN.md) | 用户安装与使用说明。截图不随文字改动自动更新。 |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | 开发环境、测试与提交流程。 |

## 历史记录（实测存档，不再更新）

这些文件留下的是**数字和当时的测法**，参数表可能已经和现行预设不一致。
**禁止照它改代码**；默认值以 `contracts/params-and-presets.md` 与源码为准。

| 文档 | 主题 |
| --- | --- |
| [2026-12-15-个人词库深度重构与交互式HTML导出-待执行清单.md](archive/2026-12-15-个人词库深度重构与交互式HTML导出-待执行清单.md) | **已实施（Phase 0–5）**：多例句防丢与 50 步独立撤销栈、三视角+右侧详情抽屉、词族工作区与零联网聚族、沉浸式 SRS 复习台、原片 Opus 原声切片（0600 + 7 天孤儿宽限期）、单文件交互式 HTML 复习包（三主题/4 题型/词族/速查/Base64 原声）与 `kikusub_review_sync` 幂等进度回流、Anki TSV 导出。 |
| [archive/2026-12-14-核对台右侧消失修复-L1提速与省Token治理-待执行清单.md](archive/2026-12-14-核对台右侧消失修复-L1提速与省Token治理-待执行清单.md) | **已实施（T1–T6）**：核对台删句/编辑后右侧检查器整栏消失、⌘Z 撤销不恢复、检查器内误删防护与译文双 PATCH 去重；`tier.sh l1` 提速与零重跑查错；省 Token 文档/契约拆分/`.ignore`/分支收口；T6 五个超大高频文件瘦身（`kikusub.py` 5741→146、`routes_ai.py` 3227→1211、`store.svelte.ts` 2985→2141、`api.ts` 2864→1131、`video_export.py` 3145→1379）。 |
| [archive/转录标定-AnimeWhisper-2026-11.md](archive/转录标定-AnimeWhisper-2026-11.md) | Anime Whisper 默认参数与 VAD 策略的标定（素材、测法、数字）。 |
| [archive/转录标定-Qwen-2026-11.md](archive/转录标定-Qwen-2026-11.md) | Qwen3-ASR + CTC：分窗 VAD、内存实测、通用对齐层精度。 |
| [archive/转录标定-中文-2026-11.md](archive/转录标定-中文-2026-11.md) | 中文引擎标定：时间戳、词边界、345s 素材上的 CER / 边界 F1。 |
| [archive/kikusub-cli-agent-cockpit-diagnosis-2026-12-10.md](archive/kikusub-cli-agent-cockpit-diagnosis-2026-12-10.md) | Agent 托管动态时间线重复标签与回放页跳转排查报告（已完成归档）。 |
| [archive/前端设计规范与整改-2026-12.md](archive/前端设计规范与整改-2026-12.md) | 2026-12 前端交互语义分级与组件收口整改清单（P0/P1/P2 已完成归档）。 |
| [archive/2026-12-12-四项现场问题-调研与执行清单.md](archive/2026-12-12-四项现场问题-调研与执行清单.md) | 2026-12-12 第一批四项现场问题（C1–C6 已完成归档）。 |
| [archive/2026-12-12-试听与播放状态-四项现场问题-调研与执行清单.md](archive/2026-12-12-试听与播放状态-四项现场问题-调研与执行清单.md) | 2026-12-12 第二批试听与播放状态四项现场问题（A1–A6 已完成归档）。 |
| [archive/2026-12-14-核对台删句步进与风格库分组隔离-收割批量撤销-待执行清单.md](archive/2026-12-14-核对台删句步进与风格库分组隔离-收割批量撤销-待执行清单.md) | **已实施（T1–T5）**：核对台删句后按 `↓` 跳过下一句 Bug 根因与修复；风格校准库新建分组从零彻底隔离、全片收割新建分组与全选批量入库、一键复制外带 AI 精选与粘贴回库闭环、表头全选/Shift 连选/批量删移置顶复制、风格库 50 步撤销重做与 `⌘Z` 路由。 |
| [2026-12-14-画面文字动态多段识别与雨声环境降噪-调研与待执行清单.md](archive/2026-12-14-画面文字动态多段识别与雨声环境降噪-调研与待执行清单.md) | **已实施（T1–T4；T5 待实测）**：动态实拍镜头里连续 5 张解说卡只出 1 条且时间全错（全帧帧差恒大于阈值 → 6 帧网格压成 30s 一整段）、空占位字幕块把整段算作「已有字幕」导致 `inserted=0`。改为 macOS 原生 Apple Vision 逐帧扫描（`tools/vision_ocr_mac/`，无 AppKit、零 Dock 图标）+ 水印过滤 + 时序聚类 + VLM 优选代表帧精校；空占位块原地替换为多条并保持一步 ⌘Z。雨声/街噪降噪（DPDFNet）只做了方案调研与 AB 计划，未接入。 |
| [2026-12-14-导出交互-预设栏-Dock进度-封面压字与音频缩略图-调研与待执行清单.md](archive/2026-12-14-导出交互-预设栏-Dock进度-封面压字与音频缩略图-调研与待执行清单.md) | **已实施（P1–P7）**：封面 10 帧模式字幕 2:1 压扁（`plan_block` 漏除 `sprite_scale`）、导出进度停在 98.1% 与 Dock 图标不恢复（浮点进度 + 三级底图兜底 + holdingSource）、波形框选留白与左右把手写反、重置全片按钮改「清除选区」、预设卡独立成卡并补全 5 字段、Dock 徽标字号对齐 HandBrake、导入页音频缩略图与同专辑封面关联。 |
| [2026-12-14-AI工作台瘦身-专名闪烁-词库TTS与来源修复-待执行清单.md](archive/2026-12-14-AI工作台瘦身-专名闪烁-词库TTS与来源修复-待执行清单.md) | **已实施（T1–T8）**：专名词表无限闪烁死循环根治（`GET /api/glossary` 从每秒数十次降到 1 次）、词库「来源 48 部片」与风格库来源下拉归一（实测 3 部片 / 2 部片）、个人词库 TTS 对齐核对台（含 OmniVoice）、AI 润色改名「锁轴润色 / 重排润色」与通道对齐、翻译页/核对台顶栏瘦身与红底失效条移除。 |
| [2026-12-14-章节覆盖率-草稿插时刻点-风格库分组与蒸馏闭环-待执行清单.md](archive/2026-12-14-章节覆盖率-草稿插时刻点-风格库分组与蒸馏闭环-待执行清单.md) | **已实施（T1–T4）**：章节徽标停在「0 句 / 待译」的三处漏刷点（闸门排队补刷 + GUI 写入兜底 + 页签即时拉齐 + 首轮补刷）、`I`/`O` 草稿中途插时刻点（`M` 快捷键 + 草稿条 + 面板三入口）、风格库「新建分组」回车 + 失焦各建一个同名分组（防重入 + 后端按名幂等）、移除「挖出规律」并把「提炼风格规则」做成「复制外带 → 粘回校验占位符 → 另存/覆盖模板并启用」闭环。 |
| [2026-12-13-跨会话问题调研与待执行清单.md](archive/2026-12-13-跨会话问题调研与待执行清单.md) | **执行中（跨会话持续汇总）**：Q1 专名词表 v2（**S1–S3 已落地**，含执行记录与实测数字；S4/S5 待执行）、Q2 个人词库修复/衍生词块与风格校准库全链路激活、Q3 播放卡顿断音与 ⌘Tab 切窗复读根治、Q4 CLI Skill 瘦身与 4 候选分声道。 |
| [2026-12-13-导出体验对标HandBrake-调研与待执行建议.md](archive/2026-12-13-导出体验对标HandBrake-调研与待执行建议.md) | **已实施（S1–S4 / E1–E9）**：导出实时遥测（对标 HandBrake 左下角）、macOS Dock 动态双胶囊进度图标、防休眠/通知、自定义导出预设、另存为文件名、暂停/恢复、FPS/MKV/多音轨。 |
| [2026-12-13-导入右键-纯音频封面与静态导出-双语字幕导入-调研与待执行清单.md](archive/2026-12-13-导入右键-纯音频封面与静态导出-双语字幕导入-调研与待执行清单.md) | **已实施（D1–D6）**：导入页当前工程右键菜单、纯音频封面工程绑定与导入页小框同步、封面按原图比例铺满、静态封面低码率高清视频导出（1080p 实测 159 kbps）、核对台顶栏补回导入入口、双语字幕导入 8 项缺陷修复。 |

## 图片

- `images/`：README 用的界面截图（`workbench` 核对台主图、`transcribe`、`dual-view`、`polish-view`、
  `reshape-view`、`translate-view`、`export`、`lexicon`、`style`、`settings`、`settings-ai`）。换图走
  `desktop` 的自截图机制，见 [desktop/README.md](../desktop/README.md) 与
  [../tools/shots/README.md](../tools/shots/README.md) 的「README 成品图」。日常改文案不要动这些图。
- 词库 / 风格校准两张图用 `tools/shots/lexicon-seed-readme.json` 与 `style-seed-readme.json`
  的中性样本（回归仍用不带 `-readme` 的两份），避免仓库首页出现成人向示例。
- `app-icon.png`：**唯一应用图标源**（1024×1024、RGBA）。README 头部与 `tools/pack/make_icon.swift` 都读它。
- `social-preview.*`：仓库社交预览卡（1280×640）。`social-preview.svg` 是源，`social-preview.png` 要手工上传到 GitHub 仓库 Settings，改仓库文件不会自动更新。
