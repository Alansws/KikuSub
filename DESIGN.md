---
name: KikuSub
version: "2.0"
updated: "2026-12-15"
description: macOS Native Pro Media Workstation Design System (Light Studio + Pro Dark Studio).
palette_hues:
  cobalt: 255
  rose-pine: 355
  everforest: 152
  cinema-amber: 58
---

# KikuSub 设计系统（v2 · macOS Native Pro Studio）

> **强制前置**：本文档是 KikuSub 前端 UI/UX 的**唯一设计真理来源**（`AGENTS.md` 硬红线）。任何涉及页面布局、组件、样式、配色或交互视觉的重构，动手前必须先通读本文；外部评审/优化清单（如本地 `docs/` 评审稿）与本文及 `docs/contracts/` 冲突时，以本文与契约守卫为准。

---

## 1. 设计北极星与反模式红线

### 1.1 视觉定位
KikuSub 是一款 **macOS 原生专业媒体工作台（Native Pro Media Workstation）**，视觉质感与交互克制对齐 **Final Cut Pro、Oil Studio、Xcode Code Review、Kaleidoscope 与 Apple System Settings**。

**核心质感公式**：
> **Surface Elevation（表面景深） + Recessed Track（物理凹槽） + Dark Monitor Stage（暗色视频监看舞台） + Tabular Precision（等宽精密排版）**

界面本身保持安静退后，让**影片画面、音频波形与日语/双语台本**成为视觉唯一主角。

### 1.2 八条绝对禁止的反模式（Anti-Patterns）
1. **禁止「纯白 `#FFFFFF` 画布 + 1px 细灰框平铺 + `<hr>` 切段」**：严禁用水平线和细边框小矩形堆砌表单（`#FFFFFF` 仅作浮层/输入框底色）。
2. **禁止侧边栏选中态带任何外边框或内描边**：侧栏选中项用柔和半透明圆角底色，严禁 `inset 0 0 0 1px` 或 `border`。
3. **禁止用多个并排细灰框小矩形代替 `SegmentedControl`**：互斥选项（产出、范围、分辨率、字重、位置、Diff 过滤等）必须装进同一凹槽轨道。
4. **禁止长段灰色说明书与 SaaS 问卷编号**：禁止 `01 / 02 / 03` 填表步骤和控件上方大段灰色小字；解释收进 `ⓘ` Tooltip 或触发时展示。
5. **禁止 Diff 列表刷屏重复徽标与常驻厚边框按钮**：行内操作平时隐藏，仅 Hover / 焦点行优雅浮现。
6. **禁止页面底部叠加网页风 sticky footer bar**：主动作由 `48px` Unified Toolbar 或右侧 Inspector 承接，底栏仅保留 `24px` 只读 `StatusBar`。
7. **禁止滥用 `--well`**：`--well` 只做 `SegmentedControl` 凹槽与小型底座；输入框用 `--input-bg` + `--line-2` 细边；高重复元数据去底色用 `--ink-3` 纯文字，仅标签/词族胶囊留 `--fill` / `--accent-soft`。
8. **禁止多行工具栏与重复控件**：浏览型页面顶栏 ≤ 2 层；不重复全局 `Toolbar` 撤销/重做；低频工具收进 `⋯` `PopoverControl`；快速录入默认折叠。

---

## 2. 表面层级与双主题语义 Token

### 2.1 Light Mode（默认 `cobalt` 晴海钴蓝 · Apple 浅灰底盘体系）

亮色是「浅灰微染底盘托起圆角浮层」的经典 macOS 景深，同时**强制视频监看舞台保持深色**，
彻底消除「白纸上贴黑膏药」的割裂感。

**色值不在本文件**：由 `desktop/renderer/src/app.css` 的 OKLCH 色阶生成，由 `design-tokens.test.mjs` 与 `theme-preview.test.mjs` 对账；改色只改 `app.css`，不要在这里抄 hex。

| 语义角色 | CSS Token | 用途与物理隐喻 |
| :--- | :--- | :--- |
| 底盘画布 | `--canvas` | 所有页面主工作区背景（**严禁纯白**） |
| 窗口铬件 | `--paper` | 侧栏 / 顶栏 / 底栏 vibrancy 混合基底 |
| 浮层分组卡 | `--surface` | `10px` 圆角 `InsetGroup` 卡片、全宽双栏 Diff 画布容器 |
| 抬升控件 | `--raise` | 按钮、`SegmentedControl` 滑块、`PopoverControl`、`ModalSheet` |
| 物理凹槽 | `--well` / `--well-hover` | `SegmentedControl` 轨道、设置缩略卡底座（**严格暗于** `--canvas` 与 `--paper`） |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input`（近白微调底色 + 细描边，杜绝禁用态错觉） |
| 检查器底盘 | `--bg-inspector` | 右侧检查器列背景，内部用 `--surface` 分组卡区隔 |
| 视频监看舞台 | `--stage-bg` | **强制暗室舞台**：核对台视频与导出页成片预览区底座 |
| 主文字 / 次文字 / 辅助标签 | `--ink` / `--ink-2` / `--ink-3` | 三级文字，对比度分别 ≥ 13:1 / ≥ 7.2:1 / ≥ 4.7:1（AA） |
| 结构线 / 组内发丝线 / 表格实色线 | `--line` / `--line-2` / `--rule` | 结构边界 / `InsetGroup` 行间 `0.5px` 缩进分割线 / 表格单元格线 |
| 实心强调 / 交互强调 / 强调文字 | `--accent` / `--accent-ui` / `--accent-text` | Primary 按钮与开关实心底 / 播放头、选区边线、聚焦环 / 链接与高亮文字 |
| 波形色 | `--wave` / `--wave-played` | 未播中性微冷灰 / 已播低饱和钴蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 错误删除 / 警告待核 / 成功通过（一律降饱和） |

**Light Mode 物理阴影**（同样是令牌，值见 `app.css`）：`--shadow-card` / `--shadow-seg` /
`--shadow-btn` / `--shadow-pop`，四档分别用于分组卡、分段滑块、按钮、浮层。

### 2.2 Pro Dark Mode（默认 `cobalt` 晴海钴蓝 · 微染炭黑 Studio 体系）

深色遵循 **中性炭黑彩度上限 `C ≤ 0.008`**：只允许同色相微染，不再要求 `R = G`，
避免 cobalt 与其余三套板「一套冷、一套暖」的跳变；视频画面作为全屏最亮平面自然跳出，
强调色与波形独立降噪护眼。

| 语义角色 | CSS Token | 用途与亮度阶梯 |
| :--- | :--- | :--- |
| 视频暗室 | `--stage-bg` | 最深层，视频监看与预览舞台底座 |
| 物理凹槽 | `--well` / `--well-hover` | 凹槽轨道、设置缩略卡底座（**严格暗于** `--canvas`） |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input` |
| 底盘画布 / 窗口铬件 | `--canvas` / `--paper` | 主工作区底盘 / 侧栏顶栏底栏的 vibrancy 基底 |
| 检查器底盘 / 浮层分组卡 | `--bg-inspector` / `--surface` | 右侧检查器列 / 圆角分组面板与双栏 Diff 容器（含内高光） |
| 抬升控件 | `--raise` / `--raise-hover` | 按钮、分段滑块、Popover、ModalSheet（含顶高光与外缝） |
| 主文字 / 次文字 / 辅助标签 | `--ink` / `--ink-2` / `--ink-3` | 三级文字（辅助标签 ≥ 4.6:1） |
| 结构线 / 发丝线 / 表格线 | `--line` / `--line-2` / `--rule` | 边界与分割线 |
| 实心强调 / 交互强调 / 强调文字 | `--accent` / `--accent-ui` / `--accent-text` | 压低一档亮度保白字清晰且无眩光（≥ 5.2:1）/ 柔雾钢蓝交互线 / 高可读文字（AA） |
| 波形色 | `--wave` / `--wave-played` | 未播中性冷灰 / 已播柔和钢蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 错误、警告、通过（同步降饱和） |

> **亮度方向是硬约束**（`verify_phase2_shell.mjs` 直接断言）：亮色 `--well` 暗于台面/铬件、抬升层不暗于台面；暗色 `--well` 沉在画布与铬件以下，`--raise`/`--surface` 亮于 `--canvas`。**凹槽不许提亮**。

### 2.3 专用语义 Token（Diff 与毛玻璃 HUD）
- **Diff 通透差异色**：
  - `--diff-del-bg`: Light `color-mix(in srgb, var(--danger) 11%, transparent)` / Dark `color-mix(in srgb, var(--danger) 16%, transparent)`；`--diff-del-ink`: `--danger`
  - `--diff-ins-bg`: Light `color-mix(in srgb, var(--success) 12%, transparent)` / Dark `color-mix(in srgb, var(--success) 16%, transparent)`；`--diff-ins-ink`: `--success`
  - `--diff-mod-gutter`: `var(--warn)`（`2px` 极简左侧行标，代替脏粉/脏青整行背景）
- **毛玻璃 HUD（`FloatingPill` / 迷你试听条）**：`--hud-bg` / `--hud-border` / `--hud-ink` /
  `--hud-ink-2` / `--hud-blur` / `--hud-shadow` 六个令牌，值见 `app.css`。HUD 是**唯一**允许
  自带底色的一层（它浮在视频画面上，必须自己保证可读性），其余浮层一律用 `--raise` + 阴影。

### 2.4 三轴正交与四套双模色板约束
应用保持三轴正交：`html[data-theme='light' | 'dark']` × `html[data-palette='cobalt' | 'rose-pine' | 'everforest' | 'cinema-amber']` × `html[data-cue-font='sans' | 'mincho']`。
- **唯一全量真源是 `desktop/renderer/src/app.css`**：`:root` / `html[data-theme='dark']` 声明共享 OKLCH 色阶，四套色板只写 `--hue`；`lib/themes.ts` 的 `PALETTES` 只存缩略图需要的解析后 hex，`theme-preview.test.mjs` 独立重算对账。
- 组件内**严禁**写死 `data-theme` / `data-palette` 分支；派生令牌统一 `color-mix(in srgb, var(...), ...)`。文字只有 `--ink / --ink-2 / --ink-3`，旧文字别名已删除，`style-drift.test.cjs` 阻止回流。
- 同一角色跨色板锁定 L/C，只换 H；实心 `C ≤ 0.115`、交互线/文字 `C ≤ 0.10`、波形 `C ≤ 0.09`。深色 `accent-ui` L≈0.71、`accent-text` L≈0.81 且 C≈0.065，AA 即可，不再追求旧版发光感。语义色 `danger/warn/success` 统一 C 0.10–0.12。
- 中性底同色相微染：浅色 canvas C=0.004、深色 canvas C=0.006；**深色底 C ≤ 0.008**。亮度仍保持 Light `well < paper <= canvas < surface <= raise`、Dark `stage < well < canvas < paper < surface < raise`。
- **共享派生公式**：所有角色都写成 `oklch(L C var(--hue))`，`L`/`C` 的真源是 `app.css`；四套色板只覆盖 `--hue`（cobalt 255 / rose-pine 355 / everforest 152 / cinema-amber 58）。

| 色板 ID | 名称 | `--hue` | 氛围底盘（日 / 夜） |
| :--- | :--- | ---: | :--- |
| `cobalt` | 晴海钴蓝（默认） | 255 | 微染浅灰 / 微染炭黑 |
| `rose-pine` | 玫瑰松木 | 355 | 灰调藕粉 / 同色相微染 |
| `everforest` | 暮森护眼 | 152 | 鼠尾草雾绿 / 同色相微染 |
| `cinema-amber` | 暗房琥珀 | 58 | 焦糖象牙暖纸 / 同色相暖炭 |


---

## 3. 排版、间距与信息密度铁律

### 3.1 字体栈
- **UI Sans**：`--font-sans: -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', sans-serif`
- **日语台本（默认黑体）**：`--font-cue-sans: 'Hiragino Sans', 'Hiragino Kaku Gothic ProN', 'SF Pro Text', 'PingFang SC', sans-serif`（日文字体优先于苹方，保证假名与汉字骨架纯正）
- **日语台本（明朝）**：`--font-cue-mincho: 'Hiragino Mincho ProN', 'Yu Mincho', 'Noto Serif JP', 'Songti SC', serif`
- **等宽数据**：`--font-mono: 'SF Mono', ui-monospace, SFMono-Regular, Menlo, monospace`

### 3.2 量化字阶
| 角色 | 字号 / 行高 | 字重 | 字距 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| Display / Page Title | `20px / 28px` | `650` | `-0.02em` | 页面主标题 |
| Section Title | `13px / 18px` | `600` | `-0.005em` | 分组标题（或分组卡外 `11.5px` `--ink-2`） |
| Body / Control | `13px / 19px` | `400–500` | `0` | 控件标签、按钮、列表正文 |
| Small / Badge | `12px / 17px` | `400–500` | `0` | 卡片副文案、徽标、紧凑按钮（`--fs-sm`） |
| Cue Table | `13.5px / 20px` | `450` | `0.01em` | 核对台与 Diff 表日语正文 |
| Cue Inspector | `19px / 28px` | `550` | `0.01em` | 检查器当前精修句 |
| Meta / Timecode | `11px / 16px` | `400–500` | `0.01em` | 时间码、条号、计数、快捷键（**强制 `tabular-nums`**） |

### 3.3 间距与圆角刻度
- **间距刻度（4px 基准，必须保留全部 `--sp-*` 变量）**：`--sp-1: 4px` … `--sp-16: 64px`（4/8/12/16/20/24/32/40/48/64）；`.svelte` 样式的间距属性必须使用 `var(--sp-N)`。
- **圆角刻度**：`4px` 微标记 / `6px` 按钮与输入框 / `7px` 分段凹槽 / `10px` InsetGroup 卡片与 Diff 画布 / `12px` Popover 与 ModalSheet / `999px` HUD 胶囊。

### 3.4 信息密度五条铁律
1. **极短标签（2–4 字）+ 控件右对齐**：删除大段灰色说明书，仅保留关键状态数字；深度解释一律收入 `InfoTooltip`（`ⓘ`）。
2. **强制 `tabular-nums`**：时间码、条号、进度百分比、文件大小、码率、内存、耗时一律等宽对齐，禁止数字跳动。
3. **首屏控件预算**：单屏核心控件组不超过 3–4 组；低频参数（如批次数、高级引擎参数）一律收进 `PopoverControl` 或折叠分组。
4. **静音列表交互**：比对表行内操作按钮平时隐藏或极弱化，仅在 Hover 或键盘选中行浮现，让双栏文字保持阅读通透感。
5. **卡片排版与 Hover 铁律**：卡内操作图标一律绝对定位（右上 `var(--sp-2)`）并在 Hover/焦点以 `--raise` 轻底浮现，不常驻占位挤占主标题；词条 17px `--ink` → 罗马音 12px `--ink-3`（间距 2–4px）→ 释义 13px `--ink-2`（间距 8–12px，两行截断保网格齐整）；掌握度等状态收进底栏右侧。

### 3.5 无障碍与交互底线
- 桌面交互控件命中区 `≥ 28×28px`（可通过 `::after` 扩展）；正文 `≥ 13px`，仅计数/时间码/标签用 `11px–12px`。
- 全键盘可达，`:focus-visible` 统一 `2px` `--accent-ring`；鼠标点击不留残留焦点框；颜色不得是唯一状态载体。

---

## 4. macOS 物理质感基础组件规范

所有基础原语统一沉淀于 `desktop/renderer/src/components/ui/`（从 `index.ts` 导入），所有页面与弹窗禁止私写散装按钮与矩形单选框。

1. **Unified Toolbar（`Toolbar.svelte`）**：高度 `48px`（`--topbar-h: 48px`），横跨整窗；`trafficLightPosition: { x: 19, y: 18 }`。左区放侧栏开关与当前文档标题/关键规格；中区放极简上下文标题或视图分段（严禁与页内导航重复）；右区放页面主动作按钮、溢出菜单 `⋯`、撤销/重做/历史、明暗切换、检查器开关。
2. **Borderless Sidebar（`Sidebar.svelte`）**：展开 `220px` / 收起 `52px`。4 段任务组（`01 准备` / `02 核对` / `03 原文` / `04 交付`，顺序与 `lib/viewMeta.ts` 及 `⌘1..⌘8` 绑定）；底部工具区：个人词库（`⌘9`，实时条目数）、风格校准（`⌘0`）、设置（`⌘,`）。选中态为无边框 `--sb-active-bg` 圆角填充、`--accent-text` 字重 `600`；禁止点击残留 `:focus` 边框，仅 `:focus-visible` 显示焦点提示。
3. **`SegmentedControl.svelte`**：凹槽背景 `--well`，内边距 `2px`，圆角 `7px`。选项高度 `24px`（`sm`）/ `26px`（`md`），未选中透明无边框，选中态为 `--raise` 浮起滑块 + `--shadow-seg` + `--ink` 字重 `550`。
4. **`InsetGroup.svelte` & `InsetRow.svelte`**：圆角 `10px`，`--surface` 底色 + `--shadow-card`。行最小高度 `40px`（紧凑 `36px`），水平内边距 `16px`，左短标（可选 `InfoTooltip`）+ 右侧对齐控件；行间 `0.5px` `var(--line-2)` 分割线左缩进 `16px`。
5. **`MacButton.svelte`**：统一按钮原语，6 变体 `primary`（`--accent` 实心 + 白字）/ `secondary`（`--raise` + `1px` `--btn-line` + `--shadow-btn`）/ `ghost`（透明，Hover `--fill`）/ `toolbar` / `link`（`--accent-text` 无底无框，Hover 下划线；只给跳转/查看/打开）/ `destructive`；3 尺寸 `sm 24px` / `md 28px` / `lg 32px`。
6. **`IconButton.svelte`**：纯图标按钮，`label: string` **必填**，自动输出 `aria-label` 与 `title`（`hint` 拼进 title）；`active` → `aria-pressed`；`sm 24` / `md 28` / `lg 32`。
7. **`ToggleSwitch.svelte`**：开关语义（`role="switch"` + `aria-checked`，`38×22px` 圆角 `11px`，开启 `--control-on`），严禁与多选勾选混用。
8. **`CheckBox.svelte`**：多选语义（`role="checkbox"`，含 `indeterminate` 半选 `mixed`，`16px` 圆角 `5px`），严禁用于二态开关。
9. **`SelectControl.svelte`**：外壳包裹原生 `<select>`（`--raise` + `--btn-line` + `--shadow-btn` + 自绘 chevron），禁止用 `portal` 自造下拉。
10. **`Badge.svelte`**：只读徽标，`tone="ok | warn | bad | info | neutral"` + 可选 `count`（`tabular-nums`）。**禁 `cursor: pointer` 与 `:hover`**——不能点的东西不许有按钮外形。
11. **`TabBar.svelte`**：下划线页签（`role="tablist"` / `role="tab"` / `aria-selected` / 左右键），用于多面板容器分层，避免与子区 `SegmentedControl` 叠成两道凹槽。
12. **`PopoverControl.svelte`**：`portal` 挂 `document.body` 并实时视口碰撞夹紧（`--raise`、`12px` 圆角、`--shadow-pop`、点外/Esc 关闭）。
13. **`ModalSheet.svelte`**：居中模态浮窗（`--scrim` 遮罩、`--raise`、`12px` 圆角、标题 + 内容 + 右对齐按钮、`Esc` 关闭）。
14. **`FloatingPill.svelte`**：暗色毛玻璃 HUD 胶囊（`--hud-bg` + `--hud-blur` + `--hud-border` + `--hud-shadow` + `999px` 圆角），悬浮不引发布局跳动。
15. **`InfoTooltip.svelte`**：`14px` `ⓘ` 触发，`portal` 挂 `document.body` 防溢出与自动翻转，悬停/聚焦浮现深色气泡。
16. **`FloatingPreferencesWindow.svelte`**：悬空可拖动可缩放设置窗（默认 `720×620`，最小 `600×440`），4 页签（`引擎`/`外观`/`Agent 与 AI`/`环境与诊断`），`Esc` 收起。
17. **`WindowDropOverlay.svelte`**：全窗口原生拖拽高亮遮罩（居中半透明卡片 + 强调色内描边）。

---

## 5. 页面空间骨架分类（13 视图全映射）

| 骨架类型 | 适用页面 | 空间结构与核心准则 |
| :--- | :--- | :--- |
| **A · Preview-First + Inspector** | `review`（核对台）<br>`export`（导出） | 暗色监看/预览舞台（`--stage-bg`）占视觉主角 + 右侧检查器（`--inspector-w` `348px`，专名词表抽屉 `--glossary-w` `420px`）。导出页左侧实时预览舞台，右侧 Inspector 顶部分段 `[ 导出成片 \| 导出字幕 ]`。 |
| **B · Full-Width Diff Workbench** | `dual`（双引擎复核）<br>`polish`（锁轴润色）<br>`reshape`（重排润色）<br>`translate`（双语翻译）<br>`style`（风格校准） | **全宽双栏/三栏大画布**（`polish` 与 `reshape` 共用 `AiPolishPage` 双模式）。顶部紧凑 Toolbar（模式/筛选 + `BatchParamsPopover` + 主按钮），`--canvas` 托起圆角 `--surface` 画布；行内操作 Hover 浮现；外部手动走右栏空态 + `SrtPasteSheet`；统一行内试听 + `AuditionMiniBar`。`style` 为对照表变体：`原文 \| ✕ 避免 \| ✓ 理想 \| 备注`。 |
| **C · Centered Inset Grouped Flow** | `settings`（悬空设置窗）<br>`transcribe`（转写）<br>`import`（导入）<br>`prompts`（提示词库）<br>`report`（任务详报）<br>`lexicon`（个人词库） | `settings` 为 `720×620` 悬空窗承载 `640px` 居中流 + 凹槽页签 + `InsetGroup`；`transcribe` 为波形范围条 + `InsetGroup` 参数 + 引擎列表；`import` 为媒体库启动台；`prompts`/`report` 走居中 `InsetGroup` 流；`lexicon` 为三视角（词库/词族/复习）+ 共用详情抽屉 + ≤2 层顶栏（全局 `Toolbar` 直连词库撤销栈，快速收录默认折叠，去灰砖卡片与词族树）。 |

---

## 6. 交互微动效与无障碍基线

- **动效曲线**：`--ease: cubic-bezier(0.2, 0.7, 0.2, 1)`；Hover `120ms`；Popover/Sheet `180ms`；尊重 `prefers-reduced-motion`。
- **快捷键与焦点边界**：任何视觉重构不得修改 `desktop/renderer/src/lib/shortcutKeys.ts` 快捷键映射、`docs/contracts/review-console.md` 的交互契约（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、`duration/69` 聚焦缩放、50 步统一历史），且不劫持文本框内原生编辑键。

---

## 7. 自动化视觉守卫与验收口径

- **无窗口铁律**：验证一律通过 `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` 及 `--screenshot` / `tools/shots/*.mjs` 静默执行，严禁弹出可见应用窗口。
- **双主题实测**：每个重构阶段产出 Light / Pro Dark 截图并审阅，通过 `theme-preview.test.mjs`、`style-drift.test.cjs`、`design-tokens.test.mjs`、`ui-primitives.test.mjs`、`test_big_file_budget.py`。
