---
name: KikuSub
version: "2.0"
updated: "2026-12-16"
description: macOS Native Pro Media Workstation Design System (Light Studio + Pro Dark Studio).
palette_hues:
  cobalt: 255
  rose-pine: 355
  everforest: 152
  cinema-amber: 58
---

# KikuSub 设计系统（v2 · macOS Native Pro Studio）

> **强制前置**：本文是 KikuSub 前端 UI/UX 的**唯一设计真理来源**（`AGENTS.md` 红线）。改布局、组件、样式、配色前必读；外部评审与本文或 `docs/contracts/` 冲突时，以本文与契约守卫为准。

## 1. 设计北极星与反模式

### 1.1 定位
macOS 原生专业媒体工作台（Native Pro Media Workstation），质感对齐 Final Cut Pro、Xcode Code Review 与 Apple System Settings。

> **Surface Elevation + Recessed Track + Dark Monitor Stage + Tabular Precision**

界面安静退后，让**影片画面、音频波形与日语/双语台本**成为视觉主角。

### 1.2 反模式红线
1. **禁止纯白画布 + 1px 细灰框平铺 + `<hr>` 切段**：`#FFFFFF` 仅作浮层/输入框底色，不用细框小矩形堆表单。
2. **禁止侧栏选中态带任何边框/内描边**：只用柔和半透明圆角底色，禁止 `inset 0 0 0 1px` 或 `border`。
3. **禁止用并排细框矩形代替 `SegmentedControl`**：互斥选项（产出、范围、分辨率、字重、Diff 过滤等）装进同一凹槽轨道。
4. **禁止长段灰色说明书与 `01 / 02 / 03` 问卷编号**：解释收进 `InfoTooltip`（`ⓘ`）或触发时展示。
5. **禁止 Diff 列表刷屏徽标与常驻厚边框按钮**：行内操作平时隐藏，仅 Hover / 焦点行浮现。
6. **禁止页面底部 sticky footer**：主动作由 `48px` `Toolbar` 或右侧 Inspector 承接，底栏只留 `24px` 只读 `StatusBar`。
7. **禁止滥用 `--well`**：只做 `SegmentedControl` 凹槽与小型底座；输入框用 `--input-bg` + 细边；高重复元数据用 `--ink-3` 纯文字，仅标签/胶囊用 `--fill` / `--accent-soft`。
8. **禁止多行工具栏与重复控件**：浏览页顶栏 ≤ 2 层；不重复全局撤销/重做；低频工具收进 `⋯` `PopoverControl`；快速录入默认折叠。
9. **禁止每屏多个实心主按钮**：每屏/每弹窗严格唯一 `primary`；破坏性批量动作（覆盖核对台、一键替换）禁用实心蓝；可编辑格不得用灰/蓝底伪装禁用态，默认透明或 `--input-bg`，仅 Hover / Focus 显描边或轻底纹。
10. **禁止 sticky 叠层穿帮**：固定页签、表头、底部操作区必须与滚动内容物理分离（Header + ScrollBody + Footer 三段 flex）；滚动边缘约 10px 渐隐，已滚离顶部时首行才淡出。
11. **禁止首层外露技术实现**：原始异常、CRF / CQ 数值、内部层级码（L1 / L2）、调试文件名只进 Tooltip / 任务报告 / 日志；首层只留自然语言与短标签（如「H.264 软编」）。
12. **禁止低于 11px 的字号与静默置灰**：全站最小字号 11px（`--fs-label`），不再出现 8–10.5px 字面量；不可用按钮附近必须给出一行原因。
13. **禁止整页白卡套空态**：无字幕 / 无提案 / 无工程等页面级空态直接居中于画布（`EmptyState` 页面档：40px 图标座 + 15px 标题 + 一句说明 + ≤2 动作），不再包一层白色大卡；空态承接本屏唯一 primary，顶栏同名动作相应降为 secondary。
14. **禁止把绝对量画成进度条**：能力指标只有真正同语种可比的连续量（如速度倍率）才用细条；时间轴误差、内存占用等绝对量用「标签 — 数值」文字行，避免被读成完成度。
15. **禁止同一导航/编辑出现两套入口**：Tab 下方不再平铺与 Tab 同名的操作按钮；模板类页面只保留显式「编辑」按钮，不再同时承诺双击正文进入编辑。
16. **禁止弹窗主按钮与内容动作争抢**：模态/悬空弹窗的 primary 归 Footer 的确认或「完成」；弹窗内卡片动作（首次配置、下载模型等）用 secondary，避免同屏多个实心蓝。

## 2. 表面层级与双主题语义 Token

### 2.1 Light Mode（默认 `cobalt` · Apple 浅灰底盘）
浅灰微染底盘托起圆角浮层；视频监看舞台强制保持深色，消除「白纸贴黑膏药」。

**色值不在本文件**：由 `desktop/renderer/src/app.css` 的 OKLCH 色阶生成，`design-tokens.test.mjs` / `theme-preview.test.mjs` 对账；改色只改 `app.css`。

| 语义角色 | CSS Token | 用途 |
| :--- | :--- | :--- |
| 底盘画布 | `--canvas` | 页面主工作区背景（严禁纯白） |
| 窗口铬件 | `--paper` | 侧栏/顶栏/底栏 vibrancy 基底 |
| 浮层分组卡 | `--surface` | 10px 圆角 `InsetGroup`、双栏 Diff 容器 |
| 抬升控件 | `--raise` | 按钮、分段滑块、Popover、ModalSheet |
| 物理凹槽 | `--well` / `--well-hover` | 分段轨道、缩略卡底座（严格暗于 `--canvas` / `--paper`） |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input`（杜绝禁用态错觉） |
| 检查器底盘 | `--bg-inspector` | 右侧检查器列底，内部用 `--surface` 分组卡 |
| 视频监看舞台 | `--stage-bg` | 强制暗室：核对台视频与导出预览底座 |
| 三级文字 | `--ink` / `--ink-2` / `--ink-3` | 主/次/辅助，对比度 ≥13:1 / ≥7.2:1 / ≥4.7:1 |
| 结构线 | `--line` / `--line-2` / `--rule` | 边界 / 行间 0.5px 缩进线 / 表格单元格线 |
| 强调色 | `--accent` / `--accent-ui` / `--accent-text` | Primary 实心底 / 播放头与聚焦环 / 链接高亮文字 |
| 波形色 | `--wave` / `--wave-played` | 未播中性微冷灰 / 已播低饱和钴蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 错误删除 / 警告待核 / 成功通过（一律降饱和） |

物理阴影令牌：`--shadow-card` / `--shadow-seg` / `--shadow-btn` / `--shadow-pop`，值见 `app.css`。

### 2.2 Pro Dark Mode（默认 `cobalt` · 微染炭黑 Studio）
深色遵循**中性炭黑彩度上限 `C ≤ 0.008`**：只允许同色相微染，避免四套色板冷暖跳变；强调色与波形独立降噪。

| 语义角色 | CSS Token | 亮度阶梯 |
| :--- | :--- | :--- |
| 视频暗室 | `--stage-bg` | 最深层 |
| 物理凹槽 | `--well` / `--well-hover` | 严格暗于 `--canvas` |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input` |
| 画布/铬件 | `--canvas` / `--paper` | 主区底盘 / 侧栏顶栏底栏基底 |
| 检查器/分组卡 | `--bg-inspector` / `--surface` | 检查器列 / 圆角分组面板 |
| 抬升控件 | `--raise` / `--raise-hover` | 按钮、分段滑块、Popover、ModalSheet |
| 三级文字 | `--ink` / `--ink-2` / `--ink-3` | 辅助标签对比度 ≥4.6:1，弱提示与时间轴刻度已提亮 |
| 结构线 | `--line` / `--line-2` / `--rule` | 边界与分割线 |
| 强调色 | `--accent` / `--accent-ui` / `--accent-text` | 实心 ≥5.2:1 / 柔雾钢蓝交互线 / 高可读文字 |
| 波形色 | `--wave` / `--wave-played` | 未播中性冷灰 / 已播柔和钢蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 同步降饱和 |

> **亮度方向硬约束**（`verify_phase2_shell.mjs` 断言）：亮色 `well < paper <= canvas < surface <= raise`；暗色 `stage < well < canvas < paper < surface < raise`。**凹槽不许提亮**。

### 2.3 专用语义 Token
- **Diff**：`--diff-del-bg` / `--diff-del-ink`、`--diff-ins-bg` / `--diff-ins-ink`（由 `--danger` / `--success` 按明暗 `color-mix` 派生）、`--diff-mod-gutter`（2px 左行标）。
- **毛玻璃 HUD**：`--hud-bg` / `--hud-border` / `--hud-ink` / `--hud-ink-2` / `--hud-blur` / `--hud-shadow`。HUD 是唯一允许自带底色的一层，其余浮层用 `--raise` + 阴影。
- **分段与时间轴**：`--seg-active-bg`（选中滑块底，深色独立提亮一档）、`--seg-ink` / `--seg-ink-on`、`--ruler-tick` / `--ruler-tick-major`（深色下不复用 12% 发丝线）。

### 2.4 三轴正交与四套双模色板
`html[data-theme='light' | 'dark']` × `html[data-palette='cobalt' | 'rose-pine' | 'everforest' | 'cinema-amber']` × `html[data-cue-font='sans' | 'mincho']`。

- 唯一全量真源是 `desktop/renderer/src/app.css`：`:root` / `html[data-theme='dark']` 声明 OKLCH 色阶，四套色板只写 `--hue`；`lib/themes.ts` 只存缩略图 hex，`theme-preview.test.mjs` 对账。
- 组件严禁写死 `data-theme` / `data-palette` 分支；派生统一 `color-mix(in srgb, var(...), ...)`；文字只用 `--ink / --ink-2 / --ink-3`。
- 同一角色跨色板锁定 L/C 只换 H：实心 `C ≤ 0.115`、交互线/文字 `C ≤ 0.10`、波形 `C ≤ 0.09`；深色 `accent-ui` L≈0.71、`accent-text` L≈0.81、C≈0.065；语义色 C 0.10–0.12。
- 中性底同色相微染：浅色 canvas C=0.004、深色 canvas C=0.006；**深色底 C ≤ 0.008**。
- 所有角色写成 `oklch(L C var(--hue))`，`L`/`C` 真源在 `app.css`；四套色板只覆盖 `--hue`。

| 色板 ID | 名称 | `--hue` | 氛围底盘（日 / 夜） |
| :--- | :--- | ---: | :--- |
| `cobalt` | 晴海钴蓝（默认） | 255 | 微染浅灰 / 微染炭黑 |
| `rose-pine` | 玫瑰松木 | 355 | 灰调藕粉 / 同色相微染 |
| `everforest` | 暮森护眼 | 152 | 鼠尾草雾绿 / 同色相微染 |
| `cinema-amber` | 暗房琥珀 | 58 | 焦糖象牙暖纸 / 同色相暖炭 |

## 3. 排版、间距与信息密度

### 3.1 字体栈
- `--font-sans`: `-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', sans-serif`
- `--font-cue-sans`: `'Hiragino Sans', 'Hiragino Kaku Gothic ProN', 'SF Pro Text', 'PingFang SC', sans-serif`
- `--font-cue-mincho`: `'Hiragino Mincho ProN', 'Yu Mincho', 'Noto Serif JP', 'Songti SC', serif`
- `--font-mono`: `'SF Mono', ui-monospace, SFMono-Regular, Menlo, monospace`

### 3.2 量化字阶
| 角色 | 字号 / 行高 | 字重 | 字距 | 场景 |
| :--- | :--- | :--- | :--- | :--- |
| Display / Page Title | `20px / 28px` | `650` | `-0.02em` | 页面主标题 |
| Section Title | `13px / 18px` | `600` | `-0.005em` | 分组标题 |
| Body / Control | `13px / 19px` | `400–500` | `0` | 标签、按钮、列表正文 |
| Small / Badge | `12px / 17px` | `400–500` | `0` | 副文案、徽标、紧凑按钮（`--fs-sm`） |
| Cue Table | `13.5px / 20px` | `450` | `0.01em` | 核对台与 Diff 表日语正文 |
| Cue Inspector | `19px / 28px` | `550` | `0.01em` | 检查器当前精修句 |
| Meta / Timecode | `11px / 16px` | `400–500` | `0.01em` | 时间码、条号、计数、快捷键（强制 `tabular-nums`） |

> **硬约束**：`11px` 为全站最小字号（`--fs-label`），8–10.5px 字面量已清零；页面标题维持 `20/28`，不拔高到 `24/32`（首屏密度与全站页头一致优先）。日志等代码块用 11px 等宽 + `white-space: pre` 横向滚动，禁止字符级断词折行。

### 3.3 间距与圆角
- 间距 4px 基准，必须保留全部 `--sp-*`（4/8/12/16/20/24/32/40/48/64）；`.svelte` 间距属性用 `var(--sp-N)`。
- 圆角：4px 微标记 / 6px 按钮与输入框 / 7px 分段凹槽 / 10px 卡片与 Diff 画布 / 12px Popover 与 ModalSheet / 999px HUD 胶囊。

### 3.4 信息密度铁律
1. **极短标签（2–4 字）+ 控件右对齐**：删大段灰字说明，只留关键数字；解释进 `InfoTooltip`。
2. **强制 `tabular-nums`**：时间码、条号、百分比、文件大小、码率、内存、耗时等宽对齐。
3. **首屏控件预算**：核心控件组 ≤ 3–4 组；低频参数收进 `PopoverControl` 或折叠分组。
4. **静音列表交互**：行内操作平时隐藏或极弱化，仅 Hover / 选中行浮现。
5. **卡片排版**：操作图标绝对定位（右上 `var(--sp-2)`）并在 Hover 浮现；词条 17px `--ink` → 罗马音 12px `--ink-3` → 释义 13px `--ink-2`（两行截断）；状态收进底栏右侧。
6. **图标与点击区**：默认 `16px` / `1.5px` 描边；密集工具行可用 `12–14px`，可点击图标必须走 `IconButton` / `MacButton icon`（`label`/`title` 必填，命中区 ≥24px），禁止重叠伪元素扩热区。
7. **提示条与浮层**：行内提示统一 `InlineNotice`（info/warn/danger/success 四态，图标 + 语义色）；Toast 固定**右下角**（底栏上方 12px、宽 ≤360px、可关闭、可内联动作），不压表格行或底部操作条；ModalSheet 内容区与 Footer 分离并带底部渐隐；全屏搜索类速查（如词库 `⌘⇧Y`）可在浮层下加轻遮罩并点击关闭，普通锚定菜单不加遮罩。
8. **空态只有两档**：页面级（`EmptyState size="page"`，居中于画布、不套白卡、≤2 动作）与面板级（`size="panel"`，紧凑无边框、≤1 动作）；弹窗空态高度随内容自适应收缩，不再用固定 `min-height` 撑出大白框。
9. **指标与进度**：进度条只表示「已完成比例」；相对速度可用归一化细条，误差 / 内存 / 体积等绝对值用等宽数字文本行（`tabular-nums`）。
10. **设置悬空窗**：默认 `860×600`、最小 `600×440`，内容列上限 `720px`；标题栏、页签栏、Footer 与滚动内容物理分离，品牌说明只在 Footer 出现一次，外观页四套色板同排一屏可见。

### 3.5 无障碍与交互底线
- 控件视觉尺寸 `sm 24 / md 28 / lg 32px`；命中区最小 `24×24px`，非密集区域优先 `md 28px`；密集工具行以 24px + 间距防误触，禁止重叠伪元素扩热区；正文 ≥13px，仅计数/时间码/标签用 11–12px。
- 全键盘可达，`:focus-visible` 统一 `2px` `--accent-ring`；鼠标点击不留焦点框；颜色不得是唯一状态载体。

## 4. 基础组件规范
基础原语统一沉淀于 `desktop/renderer/src/components/ui/`（从 `index.ts` 导入），页面与弹窗禁止私写散装按钮/单选框。

1. **`Toolbar.svelte`**：高 `48px`（`--topbar-h`），横跨整窗；左区侧栏开关 + 文档标题/规格；中区极简上下文；右区页面主动作、`⋯`、撤销/重做/历史、明暗、检查器开关。
2. **`Sidebar.svelte`**：展开 `220px` / 收起 `52px`；4 段任务组（`01 准备` / `02 核对` / `03 原文` / `04 交付`，绑定 `lib/viewMeta.ts` 与 `⌘1..⌘8`）；底部：个人词库 `⌘9`、风格校准库 `⌘0`、设置 `⌘,`。选中态无边框 `--sb-active-bg` + `--accent-text` 600；仅 `:focus-visible` 显焦点。
3. **`SegmentedControl.svelte`**：`--well` 凹槽、内边距 2px、圆角 7px；选项高 24/26px；选中态 `--seg-active-bg` 浮起滑块 + `--shadow-seg` + `--seg-ink-on` 550。
4. **`InsetGroup.svelte` & `InsetRow.svelte`**：圆角 10px，`--surface` + `--shadow-card`；行高 ≥40px（紧凑 36px），水平内边距 16px，左短标（可选 `InfoTooltip`）+ 右侧控件；行间 0.5px `--line-2` 左缩进 16px。
5. **`MacButton.svelte`**：6 变体 `primary` / `secondary` / `ghost` / `toolbar` / `link`（仅跳转/查看/打开）/ `destructive`；尺寸 `sm 24` / `md 28` / `lg 32`。
6. **`IconButton.svelte`**：`label` 必填并输出 `aria-label` + `title`（`hint` 拼接）；`active` → `aria-pressed`；`sm 24` / `md 28` / `lg 32`（密集工具栏可用 sm，命中区 ≥24px；非密集优先 md）。
7. **`ToggleSwitch.svelte`**：`role="switch"` + `aria-checked`，38×22px 圆角 11px，开启 `--control-on`；禁与勾选混用。
8. **`CheckBox.svelte`**：`role="checkbox"`，含 `indeterminate`（`mixed`），16px 圆角 5px；禁作二态开关。
9. **`SelectControl.svelte`**：原生 `<select>` 外壳（`--raise` + `--btn-line` + `--shadow-btn` + 自绘 chevron）；禁止 portal 自造下拉。
10. **`Badge.svelte`**：只读徽标，`tone="ok | warn | bad | info | neutral"` + 可选 `count`（`tabular-nums`）；禁 `cursor: pointer` 与 `:hover`。
11. **`TabBar.svelte`**：下划线页签（`role="tablist"` / `role="tab"` / `aria-selected` / 左右键），避免与子区 `SegmentedControl` 叠成两道凹槽。
12. **`PopoverControl.svelte`**：`portal` 挂 `body` 并实时视口碰撞夹紧（`--raise`、12px 圆角、`--shadow-pop`、点外/Esc 关闭）。
13. **`ModalSheet.svelte`**：居中模态（`--scrim`、`--raise`、12px 圆角、标题 + 内容 + 右对齐 Footer、`Esc` 关闭）。
14. **`FloatingPill.svelte`**：暗色毛玻璃 HUD 胶囊（`--hud-bg` + `--hud-blur` + `--hud-border` + `--hud-shadow` + 999px 圆角）。
15. **`InfoTooltip.svelte`**：14px `ⓘ` 触发，`portal` 防溢出与自动翻转。
16. **`FloatingPreferencesWindow.svelte`**：悬空可拖动可缩放设置窗（默认 860×600，最小 600×440），4 页签（引擎 / 外观 / Agent 与 AI / 环境与诊断），`Esc` 收起；Footer 常驻品牌说明与唯一 primary「完成」，设置页签固定在滚动区外。
17. **`WindowDropOverlay.svelte`**：全窗口原生拖拽高亮遮罩。
18. **`InlineNotice.svelte`**：统一行内提示条（`tone: info | warn | danger | success` + 图标 + 可选 `icon`），复用 `.note-box` 语义色。
19. **`EmptyState.svelte`**：空态唯一原语，`size="page | panel"` 两档 + `icon` / `title` / `text` / `hint` / `actions`；页面级不套白卡并承接唯一 primary，面板级紧凑无边框。

## 5. 页面空间骨架分类（13 视图全映射）

| 骨架类型 | 适用页面 | 空间结构与核心准则 |
| :--- | :--- | :--- |
| **A · Preview-First + Inspector** | `review`（核对台）<br>`export`（导出） | 暗色监看/预览舞台（`--stage-bg`）为视觉主角 + 右侧检查器（`--inspector-w` 348px，专名词表抽屉 `--glossary-w` 420px）。导出页右栏顶部分段 `[ 导出成片 \| 导出字幕 ]` 固定在滚动区外。 |
| **B · Full-Width Diff Workbench** | `dual`（双引擎复核）<br>`polish`（锁轴润色）<br>`reshape`（重排润色）<br>`translate`（双语翻译）<br>`style`（风格校准库） | 全宽双栏/三栏大画布（`polish` 与 `reshape` 共用 `AiPolishPage`）；顶部紧凑工具条（模式/筛选 + 批次参数 + 主按钮）；`--canvas` 托起圆角 `--surface` 画布；行内操作 Hover 浮现；外部手动走右栏空态 + `SrtPasteSheet`；统一行内试听。`style` 为 `原文 \| ✕ AI 不理想 \| ✓ 我的理想译文 \| 备注` 对照表变体。 |
| **C · Centered Inset Grouped Flow** | `settings`（悬空设置窗）<br>`transcribe`（转写）<br>`import`（导入）<br>`prompts`（提示词库）<br>`report`（任务详报）<br>`lexicon`（个人词库） | `settings` 为悬空窗承载 720px 居中流，页签固定在滚动区外 + `InsetGroup`，外观页四套色板同排一屏；`transcribe` 为波形范围条 + 参数 + 引擎列表；`import` 为媒体库启动台，空态居中于画布；`prompts`/`report` 走居中流；`lexicon` 为三视角（词库/词族/复习）+ 共用详情抽屉 + ≤2 层顶栏（全局 `Toolbar` 直连词库撤销栈，快速收录默认折叠）。 |

## 6. 交互微动效与无障碍基线
- 动效：`--ease: cubic-bezier(0.2, 0.7, 0.2, 1)`；Hover 120ms；Popover/Sheet 180ms；尊重 `prefers-reduced-motion`。
- 任何视觉重构不得修改 `desktop/renderer/src/lib/shortcutKeys.ts` 映射与 `docs/contracts/review-console.md` 交互契约（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、`duration/69` 聚焦缩放、50 步统一历史），且不劫持文本框原生编辑键。

## 7. 自动化视觉守卫与验收口径
- **无窗口铁律**：验证走 `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` 及 `--screenshot` / `tools/shots/*.mjs` 静默执行，严禁弹出可见应用窗口。
- **双主题实测**：每阶段产出 Light / Pro Dark 截图并审阅，通过 `theme-preview.test.mjs`、`style-drift.test.cjs`、`design-tokens.test.mjs`、`ui-primitives.test.mjs`、`test_big_file_budget.py`。
