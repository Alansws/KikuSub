---
created: 2026-11-29 23:18
updated: 2026-11-30 18:10
branch: refactor/macos-native-ui
status: Phase 5 与四套双模高质感色板重构已完成（已通过全部自动化与无窗口视觉核验）
---

# KikuSub macOS 原生质感全站重构施工计划（UI_REFACTOR_PLAN）

> 本计划是 [DESIGN.md](../DESIGN.md)（v2 · macOS Native Pro Studio）的唯一工程落地路线。全站重构拆解为 **Phase 1 ~ Phase 5** 五个独立阶段，每个 Phase 均可在全新独立会话中干净执行、独立验证与断点续做。

---

## 0. 严格工程防线（不可违反）

1. **零业务回归**：
   - 严禁修改 `core/`、`server/` 任何 Python 内核与 FastAPI 接口。
   - 严禁修改状态管理数据模型与业务流程（`desktop/renderer/src/lib/store.svelte.ts`、`aiWorkspace.svelte.ts`、`dualReview.svelte.ts`、`transcribeTask.svelte.ts`、`secondOpinion.svelte.ts` 等），严禁破坏 50 步统一历史与 `setExport*` / `updateExportStyle` 历史记录契约。
   - 严禁修改任何键盘快捷键绑定（`⌘1..⌘8`、`⌘,`、`⌘K`、`⌘F`、`⌘Z`、`⇧⌘Z`、`⌘V`、`⌘B`、`⇧⌘A`、`⌥⌘I`、`⌃⌘S`、`Space`/`Q`/`E`/`W`/`I`/`O`/`N` 等）与 `desktop/main/` 业务逻辑（唯一允许的 `main.cjs` 改动为 Phase 1 将 `trafficLightPosition.y` 从 `16` 调至 `18` 以匹配 `48px` 顶栏）。
2. **组件强制复用**：
   - Phase 2 ~ Phase 5 严禁在业务页面内私写散装 `1px` 边框按钮、矩形单选框或自定义分段开关；所有按钮、分段、分组容器、气泡、弹窗、悬浮 HUD 必须统一调用 Phase 1 沉淀的 `desktop/renderer/src/components/ui/` 原语。
3. **仓库自动化护栏对齐**：
   - **无窗口铁律**（`AGENTS.md §0.5`）：全程禁止 `npm start`、`npx electron .`、`open *.app`；所有验证走无窗口 `--screenshot` / `tools/shots/*.mjs` + `read_file` 看图。
   - **大文件预算**（`tests/test_big_file_budget.py`）：`lib/store.svelte.ts` ≤ 3192 行、`views/ReviewView.svelte` ≤ 1763 行，只许变短不许变长。
   - **样式漂移守卫**（`desktop/test/style-drift.test.cjs`）：`app.css` 保留完整 `--sp-1..16` 刻度，`.svelte` 间距属性一律使用 `var(--sp-N)`，共享类名 `.sec` / `.sec-head` / `.actions` / `.empty` 文件数不超过基线。
   - **主题对账守卫**（`desktop/test/theme-preview.test.mjs`）：更新 `app.css` 六套色板基色时必须同步更新 `lib/themes.ts` 的 `PALETTES`。
   - **类型防线**：`cd desktop && npm run check && npm run check:svelte` 必须保持零新增错误。
4. **Git 隔离与人工验收闸门**：
   - 全程在独立分支 `refactor/macos-native-ui` 上推进。
   - 每个 Phase 完成后提交独立 commit 并输出 Light + Dark 无窗口截图，**必须暂停等待人工视觉验收**后再启动下一 Phase。

### 跨会话断点续做协议
每开启一个新 Phase 会话，按顺序先读：
1. 根目录 `DESIGN.md`（v2 设计规范）；
2. 本文档 `docs/UI_REFACTOR_PLAN.md` 的第 0 节、对应 Phase 章节及第 6 节对照表；
3. 本 Phase「涉及文件清单」中的现有文件。

| 阶段 | 状态 | 对应提交 |
| :--- | :--- | :--- |
| Phase 0 · 盘点、重写 `DESIGN.md` 与施工计划 | ✅ 已产出（待人工审核） | — |
| Phase 1 · 语义 Token + macOS 基础组件库 + App Shell | ✅ 已完成（待人工视觉验收） | — |
| Phase 2 · 样板间验收（`设置` + `导出`） | ✅ 已完成（待人工视觉验收） | — |
| Phase 3 · 核心舞台（`核对台`） | ✅ 已完成（待人工视觉验收） | — |
| Phase 4 · 全宽双栏比对家族（4 页） | ✅ 已完成（待人工视觉验收） | — |
| Phase 5 · 入口（`导入`、`转写`）、辅助页与全站巡检 | ✅ 已完成（待人工视觉验收） | — |

---

## 1. Phase 1：全局语义 Token + macOS 基础组件库 + App Shell

### 1.1 目标与设计落点
落实 `DESIGN.md` §2、§3、§4：建立 Light（`#F5F5F7` 底盘 + `#FFFFFF` 浮层 + `#141416` 暗室舞台）与 Pro Dark（`#161618` 底盘 + `#222226` 面板 + `#0C0C0E` 暗室）双主题 Token；沉淀全部 macOS 基础组件原语；重构 App Shell 为 `48px` 分区 Unified Toolbar + 无边框柔和填充 Sidebar + `24px` 只读 StatusBar。

### 1.2 涉及文件清单
- **修改**：
  - `desktop/renderer/src/app.css`（重写 Light/Dark 基色与阴影 Token、更新 `--topbar-h: 48px`、`--sidebar-w: 220px`，同步 4 套双模色板基色块与 `--accent-ui`/`--wave-played`/`--input-bg` 语义令牌，保留全部 `--sp-1..16`）
  - `desktop/renderer/src/lib/themes.ts`（同步 `PALETTES` 4 套双模色板「晴海钴蓝 / 玫瑰松木 / 暮森护眼 / 暗房琥珀」基色与 `theme-preview.test.mjs` 对账）
  - `desktop/main/main.cjs`（仅调整 `trafficLightPosition: { x: 19, y: 18 }` 以垂直居中于 `48px` 顶栏）
  - `desktop/renderer/src/App.svelte`（挂载全局 `WindowDropOverlay`，统一外壳布局与转场）
  - `desktop/renderer/src/components/Toolbar.svelte`（`48px` Unified Toolbar，左侧文档信息、中间简洁上下文、右侧分区动作）
  - `desktop/renderer/src/components/Sidebar.svelte`（移除 `inset 0 0 0 1px var(--accent-line)` 硬边框，改为柔和无边框半透明填充）
  - `desktop/renderer/src/components/StatusBar.svelte`（对齐新 Token 与 `tabular-nums`）
  - `tools/shots/verify_phase2_shell.mjs`（同步 `--topbar-h === 48` 及新亮色 `canvas > paper > well` / 暗色 `raise > surface > canvas` 校验）
- **新建**（`desktop/renderer/src/components/ui/`）：
  - `SegmentedControl.svelte`、`InsetGroup.svelte`、`InsetRow.svelte`、`MacButton.svelte`、`PopoverControl.svelte`、`ModalSheet.svelte`、`FloatingPill.svelte`、`InfoTooltip.svelte`、`WindowDropOverlay.svelte`

### 1.3 验收 Checklist
- [x] `cd desktop && npm run check && npm run check:svelte && npm run test:main && npm run build` 全部通过（含 `theme-preview.test.mjs`、`style-drift.test.cjs`）。
- [x] `node tools/shots/verify_phase2_shell.mjs` 与 `node tools/shots/capture_palettes.mjs` 通过，Light/Dark 4 套色板（8 组实算）对比度与亮度方向全部达标。
- [x] 无窗口截图检查：`48px` 顶栏红绿灯居中对齐、侧栏选中态零外框、拖拽文件全窗口高亮遮罩正常、Light 底盘为 `#F5F5F7` 非纯白。

---

## 2. Phase 2（样板间验收）：重构 `设置` + `导出`

### 2.1 目标与设计落点
落实 `DESIGN.md` §5 骨架 C（`settings`）与骨架 A 视觉反转（`export`），作为全站视觉质感与组件复用的“样板间”先行验收。
- **设置页**：改为 macOS System Settings 居中 `640px` 分组流；删除页内左侧二级导航栏与顶栏重复副标题，顶部改为凹槽 `SegmentedControl`（2026-12-09 起五项：引擎 / 外观 / Agent 与 AI / 环境与诊断 / 个人词库）；全面使用 `InsetGroup` / `InsetRow`；长段灰色说明移入 `InfoTooltip`；修复 `HardwareMetrics.svelte` 中 ffmpeg 路径溢出并增加点击复制。
- **导出页**：左侧 `55%–60%` 暗色成片预览主舞台（整帧/字体特写实时预览 + 顶部导出范围 `ClipScopePicker` 胶囊 + 底部极简预览文字与体积/耗时估算）；右侧 `340px–360px` Inspector，顶部 `SegmentedControl` 分 `[ 字幕文件 | 导出成片 | 字幕样式 ]` 三栏；**彻底移除底部网页风 `.export-dock` sticky bar**，导出主按钮收敛进右侧 Inspector 底部操作区。

### 2.2 涉及文件清单
- **修改**：
  - `desktop/renderer/src/views/SettingsView.svelte`
  - `desktop/renderer/src/views/settings/{EngineTab,AppearanceTab,AiTab,EnvironmentTab}.svelte`
  - `desktop/renderer/src/components/settings/{SettingsNav,SettingsSection}.svelte`
  - `desktop/renderer/src/components/settings/env/{HardwareMetrics,PathManager,LogPanel}.svelte`
  - `desktop/renderer/src/components/settings/ai/{AiPanel,AiAdvancedFold,AdvancedParams,SkillPanel,CliPanel}.svelte`
  - `desktop/renderer/src/components/settings/appearance/{AppearancePicker,PalettePicker,CueFontPicker,ChapterNaming,TtsPrefList}.svelte`
  - `desktop/renderer/src/components/settings/engines/{EngineOverviewBoard,EngineCard,EngineDetails,VadAssetCard,VoiceClonePanel,StorageMeter,CapabilityMeter}.svelte`
  - `desktop/renderer/src/views/ExportView.svelte`
  - `desktop/renderer/src/components/ClipScopePicker.svelte`（支持紧凑胶囊态）
- **关键防线**：导出设置所有写入必须继续走 `setExport*` / `updateExportStyle` / `applyExportStylePreset` / `resetExportStyle`，严禁直接写 `exporter.*`。

### 2.3 验收 Checklist
- [x] `cd desktop && npm run check && npm run check:svelte && npm run test:main && npm run build` 全部通过（含 `settings-tabs.test.mjs`、`settings-paths.test.mjs`、`settings-ai-fold.test.mjs`、`settings-engine-metrics.test.mjs`）。
- [x] `node tools/shots/verify_settings_layout.mjs`、`node tools/shots/verify_settings_ai_fold.mjs`、`bash tools/shots/capture_settings_matrix.sh` 通过。
- [x] 无窗口截图检查 Light + Dark：`设置` 4 个页签（`640px` 居中 `InsetGroup`、ffmpeg 路径无溢出）、`导出` 3 个 Inspector 分栏（字幕文件/导出成片/字幕样式）+ 左侧暗色实时预览，**暂停等待人工样板间验收**。

---

## 3. Phase 3（核心舞台）：重构 `核对台`

### 3.1 目标与设计落点
落实 `DESIGN.md` §5 骨架 A（`review`）：
- **暗色视频监看底座**：`ReviewStage` 四周在 Light/Dark 模式下统一使用 `--stage-bg` 暗室底座，视频关闭 `×` 改为 Hover 浮现的半透明圆钮，彻底消除“白底贴黑框”。
- **顶栏与选区 HUD**：精简 `Toolbar` 核对台动作分组；`SelectionBar` 升级为 `FloatingPill` 暗色毛玻璃悬浮胶囊，仅在框选波形或轨道多选时绝对定位浮于波形上方，不引发布局跳动。
- **字幕表与右侧 Inspector**：`ReviewTable` 升级为底盘托起的圆角 `--surface` 台本视口容器；`CuePane` / `TtsControls` / `TrackBar` / `InspectorMeta` 统一使用 `MacButton`、`SegmentedControl`、`InsetGroup`，消除 4 种混杂按钮皮肤；`SecondOpinionCard` 未启用双引擎时折叠为单行安静提示 + 设置直达链接。

### 3.2 涉及文件清单
- **修改**：
  - `desktop/renderer/src/views/ReviewView.svelte`（**严守 ≤ 1763 行预算**）
  - `desktop/renderer/src/components/review/{ReviewStage,ReviewTransport,ReviewWaveTrack,ReviewTable,ReviewBookmarkChip,ReviewContextMenu,ReviewVoiceDialog,TimelineQaList}.svelte`
  - `desktop/renderer/src/components/SelectionBar.svelte`
  - `desktop/renderer/src/components/Inspector.svelte`
  - `desktop/renderer/src/components/inspector/{CuePane,InspectorMeta,TrackBar,TtsControls,ReviewAssistant}.svelte`
  - `desktop/renderer/src/components/{SecondOpinionCard,ArbitrationCard,ArbitrationDialog,QaPanel,ChaptersPanel,ChapterTrack,PunctCleanPanel,DraftDock,ProxyGate,Toolbar}.svelte`
- **关键防线**：严守 `docs/contracts/review-console.md §3.4`（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、聚焦 `duration/69`、跟随开关独立、`bindVideo` attach 清理语义不变）。

### 3.3 验收 Checklist
- [x] `cd desktop && npm run check && npm run check:svelte && npm run test:main && npm run build` 全部通过。
- [x] `python -m pytest -q tests/test_big_file_budget.py` 通过（`ReviewView.svelte` 行数只降不涨）。
- [x] `verify_review_transport.mjs`、`verify_review_defaults.mjs`、`verify_review_overlays.mjs`、`verify_review_2026_11_27.mjs`、`verify_tts_panel_fit.mjs`、`verify_punct_clean.mjs`、`capture_review_inspector.mjs` 全部通过。
- [x] Light + Dark 无窗口截图检查：暗色监看舞台、毛玻璃选区 HUD、Inspector 按钮统一性与三版对照折叠态，**暂停等待人工验收**。

---

## 4. Phase 4（全宽双栏比对家族）：共享舞台 + 四页统一重构

### 4.1 目标与设计落点
落实 `DESIGN.md` §5 骨架 B（`dual` / `polish` / `translate` / `reshape`）：**严格保留全宽双栏/三栏大画布，绝不缩小进侧栏**，统一改造成 Xcode Code Review / Kaleidoscope 质感：
1. **抽取共享组件**：
   - `WorkbenchDiffLayout.svelte`：统一顶栏（最多 1 条工具栏 + 可选单行分段轨/告警条）+ `#F5F5F7`/`#161618` 底盘托起一整张圆角 `--surface` 全宽双栏对照画布 + 底部操作条插槽。
   - `BatchParamsPopover.svelte`：收敛处理范围 `ClipScopePicker`、批次起止 `1~301`、上一批/下一批、每批 `150` 条、重置整段、`严格要求条数一致` 等低频参数。
   - `SrtPasteSheet.svelte`：居中 `ModalSheet` 承载外部手动 SRT/JSON 粘贴与解析，**彻底消灭页内挖坑巨型 `textarea` 与 4 层盒套盒**；右栏为空时直接在右栏中央提供 `[复制提示词]`、`[⌘V 读取剪贴板导入]`、`[拖入 .srt 文件]`、`[手动粘贴…]`。
   - `AuditionMiniBar.svelte`：基于 `FloatingPill` 与 `lib/audition.svelte.ts`，为四页统一提供行内 Hover 原声试听与极简迷你播放条。
2. **四页精准改造**：
   - `DualView`：砍掉顶部 5 层叠罗汉（范围/统计/筛选收进顶栏 `[全部 | 差异 | 仅 A | 仅 B]` 凹槽分段 + 「筛选与范围 ▾」Popover）；**彻底删除 220 次重复红框 `[整句不同 · 看彩色片段]`**（相似度并入中间 `~` 标记 Tooltip + 柔和短语高亮）；行内 `[▶ 试听] [✓ 采纳 B]` 改为 Hover / 焦点行浮现无边框图标按钮；时间码列紧凑双行 `tabular-nums`。
   - `PolishView` / `TranslateView` / `ReshapeView`：迁移至 `WorkbenchDiffLayout` + `BatchParamsPopover` + `SrtPasteSheet` + `AuditionMiniBar`，保留 `ReshapeView`「整份重写 / 只改几处」模式、智能分段轨、越界高亮体检、分段失效恢复与外部提案载入。

### 4.2 涉及文件清单
- **新建**（`desktop/renderer/src/components/ai/`）：
  - `WorkbenchDiffLayout.svelte`、`BatchParamsPopover.svelte`、`SrtPasteSheet.svelte`、`AuditionMiniBar.svelte`
- **修改**：
  - `desktop/renderer/src/views/{DualView,PolishView,TranslateView,ReshapeView}.svelte`
  - `desktop/renderer/src/components/ai/{AiBatchToolbar,BatchRangeBar,AiApplyBar,GlossaryDrawer,ProposalMenu,SegmentRail,SourceSwitch,TemplatePicker}.svelte`
  - `desktop/renderer/src/components/ai/ai-workbench.css`

### 4.3 验收 Checklist
- [x] `cd desktop && npm run check && npm run check:svelte && npm run test:main && npm run build` 全部通过。
- [x] `verify_dual_lowdiff.mjs`、`verify_dual_scope.mjs`、`verify_ai_toolbar_controls.mjs`、`verify_batch_and_align.mjs`、`verify_translation_flow.mjs`、`verify_reshape_flow.mjs`、`verify_external_proposals.mjs`、`capture_ai_workbench.mjs` 全部通过。
- [x] Light + Dark 无窗口截图检查：四页全宽双栏大画布、外部手动右栏空态与 `SrtPasteSheet`、Hover 行内试听与采纳、零重复红框刷屏，**暂停等待人工验收**。

---

## 5. Phase 5（入口与收尾）：`导入`、`转写`、辅助页与全站巡检

### 5.1 目标与设计落点
落实 `DESIGN.md` §5 骨架 C（`import`、`transcribe`、`prompts`、`report`）及全站收敛：
- **`ImportView`**：移除中央 SaaS 网页虚线框与 480p 代理技术小作文（拖拽改由 Phase 1 全窗口 `WindowDropOverlay` 承接，代理提示留在核对台 `ProxyGate`）；顶部放紧凑的「打开视频或字幕 ⌘O」与次级「导入原文 / 打开导出文件夹」动作（不再夹在页面中间）；主体聚焦「继续当前工程」卡片 + 「最近打开」画廊/列表（保留断点进度、文件丢失重连、右键 5 项菜单）。
- **`TranscribeView`**：移除 `01/02/03` 问卷编号、80% 长段灰色说明与底部 sticky bar；顶部新增 `WaveformScopeStrip` 波形范围缩略条（高亮整片/区间选区）；参数收进 `InsetGroup`/`InsetRow`；引擎选择改为原生列表行（图标 + 右对齐内存胶囊 + 选中打勾）及双引擎配对行；主动作「开始转写」与进度胶囊上收顶栏。
- **辅助与弹窗对齐**：`PromptView`、`ReportView`、`PageHeader`、`ParamPanel`、`FirstRun`、`QuitPrompt`、`ShortcutsDialog` 对齐 `InsetGroup` / `MacButton` / `ModalSheet` 规范，按实际削减下调 `desktop/test/style-baseline.json`。

### 5.2 涉及文件清单
- **新建**：`desktop/renderer/src/components/transcribe/WaveformScopeStrip.svelte`
- **修改**：
  - `desktop/renderer/src/views/{ImportView,TranscribeView,PromptView,ReportView}.svelte`
  - `desktop/renderer/src/components/transcribe/{EngineChoiceList,ExpertParamsDrawer,RunDock,TranscriptState}.svelte`
  - `desktop/renderer/src/components/{ParamPanel,PageHeader,FirstRun,QuitPrompt,ShortcutsDialog}.svelte`
  - `desktop/test/style-baseline.json`

### 5.3 验收 Checklist
- [x] `cd desktop && npm run check && npm run check:svelte && npm run test:main && npm run build` 全部通过。
- [x] `verify_import_page.mjs`、`verify_transcribe_clean.mjs`、`verify_transcribe_flow.mjs`、`verify_media_switch_resume.mjs`、`capture_transcribe_states.mjs` 全部通过。
- [x] `bash tools/shots/capture_matrix.sh` 全站 11 页 Light + Dark 巡检通过。
- [x] `python -m pytest -q tests/test_docs_health.py tests/test_big_file_budget.py` 全部通过。

---

## 6. 功能零丢失迁移对照表（100% 功能点保底）

| 所属页面 | 原有功能点 | 旧位置（组件与形态） | 新位置（重构后承载方式） | 触发/快捷键与状态保持 |
| :--- | :--- | :--- | :--- | :--- |
| **App Shell** | 侧栏 4 段导航与未读/差异计数 | `Sidebar.svelte`（硬蓝框选中） | 无边框柔和填充侧栏（去 `01–04` 编号，鼠标点击零焦点环） | `⌘1..⌘8`、`⌃⌘S` 保持不变 |
| **App Shell** | 页面底部执行栏 | 导出/转写页底部 sticky bar | 上下文主按钮上收至 `48px` 顶栏或右侧 Inspector，底部只留 `24px` `StatusBar` + `DraftDock` | `⌘S` 暂存草稿、`⌘E` 导出保持 |
| **App Shell** | 全局文件拖放导入 | 隐式窗口监听 + 导入页虚线框 | `WindowDropOverlay` 全窗口原生高亮遮罩 | 拖入文件任意页面触发 |
| **设置页** | 四大设置分类切换 | 页内左侧 `SettingsNav` 栏 + 顶栏重复副标题 | 独立悬空可拖动浮窗（`720×620`）+ 顶部凹槽 `SegmentedControl` | `⌘,` / 顶栏齿轮 / 侧栏打开，`Esc` 关闭，不切走工作区 |
| **设置页** | 长段说明文案（引擎/外观/AI/路径） | 卡片内多行灰色正文 | `InsetRow` 短标签 + 右侧 `InfoTooltip`（`ⓘ`） | 悬停/聚焦显示说明 |
| **设置页** | ffmpeg 路径/URL 溢出显示 | `HardwareMetrics.svelte` 卡片底部易溢出文本 | 右对齐等宽截断 + 一键复制按钮 | 点击复制到剪贴板 |
| **设置页** | 3 明面 + 8 折叠内部路径、AI 高级折叠、日志折叠、6 色板/明朝/TTS/技能/CLI | 各 Tab 原有控件 | `InsetGroup` / `InsetRow` + 折叠披露区 | 全部接口与配置读写不变 |
| **导出页** | 35+ 同屏平铺参数（字幕导出、成片模式、轨/语种、章节、同时导 SRT、分辨率、甜点档位、输出路径、样式预设与滑块） | 纯白画布左栏大表单 + 右侧小预览 + 底部 sticky bar | **视觉反转**：左侧 `55%–60%` 暗色成片预览主舞台；右侧 Inspector 顶部分段 `[ 字幕文件 \| 导出成片 \| 字幕样式 ]` | 严格走 `setExport*` / `updateExportStyle` 进 50 步历史 |
| **导出页** | 导出范围（全片/章节/自定义区间） | 顶部单独一行 `ClipScopePicker` | 预览舞台顶栏紧凑胶囊 | 状态仍归 `exporter.clip` |
| **导出页** | 无译文黄色警告条 & 任务详报入口 | 页头全宽黄色条 & 页头按钮 | 译文分段内联禁用提示 + 直达按钮；详报入口保留在预览舞台顶栏 | 点击跳转 `translate` / `report` |
| **核对台** | 波形框选/多选操作条（块数、时间、删除、试听、人声分离、转写选区、同步到转写页、聚焦、关闭） | 波形上方白底细灰框条（`SelectionBar.svelte`） | 暗色毛玻璃 `FloatingPill` HUD 悬浮胶囊 | 仅框选/多选时浮现，`Esc` 清除 |
| **核对台** | 视频关闭按钮 & 监看代理提示 | 白底右上角孤立灰色 `×` | `--stage-bg` 暗室舞台内 Hover 浮现圆钮；`ProxyGate` 保持 | 换片自动恢复显示 |
| **核对台** | 检查器操作按钮与三版对照空态 | 4 种混杂按钮皮肤 + 大段未启用双引擎说明文 | 统一 `MacButton` / `SegmentedControl`；三版对照未启用时折叠为单行提示 + 设置直达链接 | `⌘Z` / 50 步历史 / TTS / 质检 / 章节全保留 |
| **双引擎复核** | 5 层叠罗汉头部（范围切换、只看差异、忽略标点、按差异排序、A/B 图例、刷新/导入 B/丢弃 B） | 顶部 ~200px 多行控件堆叠 | 顶栏 `[ 全部 \| 差异 \| 仅 A \| 仅 B ]` 凹槽分段 + 「筛选与范围 ▾」`PopoverControl` + `⋯` 菜单 | 滚动记忆、范围口径、覆盖二次确认全保留 |
| **双引擎复核** | 220 次红框 `[整句不同 · 看彩色片段]` & 常驻 `[▶ 试听] [✓ 采纳 B]` | 每行 B 列红框药丸 + 行尾 26 个硬边框方框 | 移除重复红框（相似度移入 `~` 标记 Tooltip + 柔和短语高亮）；行尾改为 Hover/焦点行浮现无边框图标按钮 | 点击 `▶` 触发 `AuditionMiniBar` |
| **锁轴润色 / 双语翻译 / 重排润色** | 单源/双源、模板、处理范围、批次参数（`1~301`、上/下一批、每批 `150`、整段）、严格条数一致 | 顶部两三行平铺 + 句子里夹杂数字框 | 模式与通道保留在顶栏；批次与低频参数统一收进 `BatchParamsPopover`；专名词表保留为带计数顶栏图标按钮 | `lib/cueBatch.ts` 与 `aiWorkspace` 状态不变 |
| **锁轴润色 / 双语翻译 / 重排润色** | 外部手动粘贴区 & 重排润色 4 层盒套盒 | 主对比区上方裂开巨型 `textarea` / 左侧 4 层嵌套卡片 | 主舞台永远保持双栏对照形态；右栏空态居中提供 `[复制提示词]` / `[⌘V 读剪贴板]` / `[粘贴结果…]` 弹出 `SrtPasteSheet` / 拖入 `.srt` | `⌘V` 与 `SrtPasteSheet` 解析逻辑完全复用 |
| **锁轴润色 / 双语翻译 / 重排润色** | 逐行原声试听 | 仅双引擎复核支持（其他 3 页缺失） | 四页统一支持行内 Hover 试听 + 底部右下角悬浮 `AuditionMiniBar` | 切行/离页自动停止 |
| **导入素材** | 拖入视频或字幕虚线框 & 480p 技术说明 | 页面正中央网页风 `border-dashed` 大框 + 技术小作文 | 移至全窗口 `WindowDropOverlay` + 顶部紧凑「打开视频或字幕 ⌘O」；480p 说明移回核对台 `ProxyGate` | `⌘O` 保持，拖拽全窗口生效 |
| **导入素材** | 导出文件夹 / 导入原文 | 夹在拖入区与最近打开之间的卡片 | 移至导入页顶部次级操作按钮/菜单 | 「最近打开」列表/画廊、断点、右键菜单全保留 |
| **转写页** | `01/02/03` 步骤、范围与绝对时间轴、大段灰色说明 | 填表问卷风 3 步 + 10 行灰字 + 底部 sticky bar | 顶部 `WaveformScopeStrip` 波形范围条 + `InsetGroup` 紧凑参数行 + 列表行引擎选择（含内存胶囊）+ 顶栏主按钮 | 删减 80% 说明入 `InfoTooltip`，双引擎配对/人声分离/专家参数/任务报告全保留 |
| **提示词库 & 任务详报** | 5 分类模板增删改/恢复/复制；报告指标/质检跳转/导出/复制 | 纯白底 + 细灰框卡片 | 并入居中 `InsetGroup` 分组流 | 全部交互与跳转保持不变 |
