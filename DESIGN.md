---
name: KikuSub
version: "3.0"
updated: 2026-12-26 15:05
description: macOS Native Pro Media Workstation Design System (Light Studio + Pro Dark Studio).
palette_hues:
  cobalt: 255
  rose-pine: 355
  everforest: 152
  cinema-amber: 58
created: 2026-12-15 23:43
---

# KikuSub 设计系统（v3.0 · macOS Native Pro Studio）

> **强制前置**：本文是 KikuSub 前端 UI/UX 的**唯一设计真理来源**（`AGENTS.md` 红线）。改布局、组件、样式、配色前必读；外部评审与本文或契约冲突时，以本文与契约守卫为准。

## 1. 设计北极星、第一性原理与精简反模式

### 1.1 设计定位
macOS 原生专业媒体工作台（Native Pro Media Workstation），质感对齐 Final Cut Pro、Xcode Code Review 与 Apple System Settings。

> **Surface Elevation + Recessed Track + Dark Monitor Stage + Tabular Precision**

界面安静退后，让**影片画面、波形与台本**成为视觉主角。

### 1.2 五条第一性原理与冲突裁决顺序
1. **容器决定材质（Surface → Material）**：无框 `ghost` 按钮仅限放在有明确物理边界的紧凑条带内（`48px Toolbar`、`40px ReviewHeader`、卡片头部密集工具行如 `CuePane`、以及列表行 Hover 浮现区），且同组按钮必须**整组同材质**。凡放在开放画布（`PageHeader`、独立页头）或独立卡片常驻操作区的按钮，一律采用实体材质（`secondary` / `primary` / `destructive`）；同一操作组严禁混排「裸字 + 实框 + 裸点」。
2. **单一主线与动作预算（Action Hierarchy）**：每屏/每弹窗严格唯一 `primary`；每页页头只保留本页高频的 1–2 条核心行动线，低频设置退回悬空设置窗或右键菜单。弹窗 Footer 与 `EmptyState` 固定 `[次/取消] [主]`；页面页头/工具条固定 `[次级动作…] [Primary] [可选尾部 OverflowMenu]`。溢出菜单 `⋯` **永不前置**，少于 3 项不硬拆 `⋯`；开放画布或实体按钮群尾部的 `⋯` 必须用 `OverflowMenu surface="canvas"`（实框锚定）。
3. **静音默认态与渐进披露（Quiet Chrome）**：列表行与重复卡片的管理入口默认由右键上下文菜单承接，行尾操作图标平时隐藏（`opacity: 0`），仅 Hover / `:focus-within` 浮现。禁止纯灰字摘要整行、禁止复述 Tab/胶囊已有计数（数字唯一出处）、长说明收进 `InfoTooltip`（≤ 35 字）与 `title`（≤ 18 字）。
4. **同排同档与空间秩序（Rhythm & Alignment）**：同排原语统一 `size` 档（`sm 24 / md 28 / lg 32`），禁父组件 `:global(...)` 魔改原语尺寸与颜色；Header / ScrollBody / Footer 物理分离；双栏重心平衡；光学左缘统一 `16px`。
5. **语义诚实律（Semantic Honesty）**：可点不装只读（禁 `--ink-3` + `11px` 充当按钮），只读不装可点（`Badge` 禁 hover/shadow）；下拉箭头 `chevron-down` 仅限原地展开下拉，不伪装弹窗；按钮图标统一走 `<Icon>`，禁手打裸字符（`+ → ✓ × ▸ ⋯ ↑ ↓ ⚠`）或 Emoji。

**冲突裁决顺序**：当两条规范在具体页面发生张力时，按以下顺序裁决——
> **视觉平衡与桌面直觉 > 容器材质一致性 > 动作主次与槽位习惯**
（例如：既有 `Primary` 又有合法 ≥3 项 `⋯` 时，优先把 `⋯` 放尾部收尾，不为了机械「`Primary` 最右」把 `⋯` 塞到最左。）

### 1.3 精简反模式清单（16 条）
1. **禁纯白画布、细框平铺与实线外框回流**：`#FFFFFF` 仅作浮层/输入框底色；独立内容卡统一 `--surface` + `--shadow-card`（禁补 `1px solid var(--line)`）；侧栏选中态禁任何边框/内描边。
2. **禁双凹槽、双侧栏与堆叠切换器**：互斥选项装进 `SegmentedControl`（禁并排细框矩形代替）；同属一条链路的资产页合为一个侧栏入口 + `44px TabBar`（禁嵌二级左侧栏）；同一视觉列首屏横向凹槽 ≤ 2 条，窄列（`< 280px`）禁塞 ≥3 档分段，检查器（`≤ 368px`）≥5 档选项改用 `SelectControl`。
3. **禁滥用 `--well` 与脏灰背景**：`--well` 只做凹槽与底座；工具条下拉用 `--raise` + `--btn-line` + `--shadow-btn`（禁 `--fill` 叠 `--canvas`）；可编辑输入槽统一 `--input-bg` + `--well-line` + `--input-shadow`。
4. **禁多行工具栏、表单式标签与纯灰字整行**：标题栏以下到内容区以上严格 ≤ 3 层；工具条控件 ≤ 4 组；「字段标签 + 下拉」仅限 `InsetRow` 表单；禁复述已有计数的灰字摘要整行（数字唯一出处律）。
5. **禁多蓝抢戏与弹窗争主**：每屏/每弹窗严格唯一 `primary`；破坏性批量动作禁用实心蓝；模态弹窗 `primary` 归 Footer，内部卡片动作降为 `secondary`。
6. **禁 sticky 叠层穿帮与滚动容器 `mask-image`**：Header / ScrollBody / Footer 三段 flex 物理分离，检查器二级 `TabBar` 固定于滚动区外；`overflow: auto/scroll` 自身禁挂 `mask-image`（Electron vibrancy 下闪白），模态遮罩禁叠 `backdrop-filter: blur()`。
7. **禁 `ModalSheet` 内容重复叠加水平 padding**：内边距由 `.ui-sheet-body` 统一提供，子内容根节点一律 `padding: 0`。
8. **禁卡片双重左缩进**：`InsetGroup` 内嵌自定义块时，光学左缘严格对齐 `16px`（`var(--sp-4)`），禁叠成 `32px`。
9. **禁首层外露技术实现与静默置灰**：原始异常、CRF/CQ、内部层级码、调试文件名只进 Tooltip / 日志；不可用按钮附近须给出原因。
10. **禁低于 11px 字号与低于 24px 命中区**：最小字号 `11px`（`--fs-label`）；任何可交互图标按钮命中区 ≥ `24×24px`；非密集场景优先 `md`（`28px`）。
11. **禁整页白卡套空态**：页面级空态直接居中于画布（`EmptyState size="page"`），承接本屏唯一 `primary`，顶栏同名动作降为 `secondary`；弹窗空态随内容自适应。
12. **禁把绝对量画成进度条**：只有同语种可比的连续量/完成比例用细条；误差、内存、体积等绝对量用等宽数字文本行。
13. **禁页面级操作进标题栏与重复导航入口**：标题栏只留全局元素，页面操作回页面头部；Tab 下方不再平铺与 Tab 同名按钮；一级入口预算 ≤ 9。
14. **禁微文案超预算**：`title` **≤ 18 字**（动词短语 + 快捷键）；`InfoTooltip`（`ⓘ`）**≤ 35 字**（1–2 短句）；长段说明书禁搬运进气泡。
15. **禁语义不明裸图标、裸字符与伪下拉**：仅高共识通用动作允许纯 `IconButton`（业务入口带 2–4 字短标或收进 `⋯`）；禁手打裸字符/Emoji 充当图标；`chevron-down` 仅限原地展开下拉。
16. **禁术语混用**：用户界面禁用「术语」；作品内专名用「本片专名」（类别用「设定」），跨片偏好用「译法偏好」，外语学习词卡用「个人词库」。

## 2. 表面层级与双主题语义 Token

### 2.1 Light Mode（默认 `cobalt` · Apple 浅灰底盘）
浅灰微染底盘托起圆角浮层；监看舞台保持深色，消除「白纸贴黑膏药」。

**色值不在本文件**：由 `desktop/renderer/src/app.css` 的 OKLCH 色阶生成，`design-tokens.test.mjs` / `theme-preview.test.mjs` 对账；改色只改 `app.css`。

| 语义角色 | CSS Token | 用途 |
| :--- | :--- | :--- |
| 底盘画布 | `--canvas` | 页面主工作区背景（严禁纯白） |
| 窗口铬件 | `--paper` | 侧栏/顶栏/底栏 vibrancy 基底 |
| 浮层分组卡 | `--surface` | 10px 圆角 `InsetGroup`、双栏 Diff 容器 |
| 抬升控件 | `--raise` | 按钮、分段滑块、Popover、ModalSheet |
| 物理凹槽 | `--well` / `--well-hover` | 缩略卡底座、滑块/进度轨道（暗于 `--canvas` / `--paper`） |
| 分段轨道 | `--seg-track` / `--seg-track-shadow` | `SegmentedControl` 轨道（亮色为轻透半透明洗色无内描边，暗色回落 `--well`） |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input` |
| 检查器底盘 | `--bg-inspector` | 检查器列底，内用 `--surface` 分组卡 |
| 视频监看舞台 | `--stage-bg` | 强制暗室：监看与导出预览底座 |
| 三级文字 | `--ink` / `--ink-2` / `--ink-3` | 主/次/辅助，对比度 ≥13:1 / ≥7.2:1 / ≥4.7:1 |
| 结构线 | `--line` / `--line-2` / `--rule` | 边界 / 行间 0.5px 缩进线 / 表格单元格线 |
| 强调色 | `--accent` / `--accent-ui` / `--accent-text` | Primary 实心底 / 播放头与聚焦环 / 链接高亮文字 |
| 波形色 | `--wave` / `--wave-played` | 未播中性微冷灰 / 已播低饱和钴蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 错误 / 警告待核 / 成功（降饱和） |

物理阴影：`--shadow-card` / `--shadow-seg` / `--shadow-btn` / `--shadow-pop`（值见 `app.css`）。

### 2.2 Pro Dark Mode（默认 `cobalt` · 微染炭黑 Studio）
深色遵循**中性炭黑彩度上限 `C ≤ 0.008`**：只允许同色相微染；强调色与波形独立降噪。

| 语义角色 | CSS Token | 亮度阶梯 |
| :--- | :--- | :--- |
| 视频暗室 | `--stage-bg` | 最深层 |
| 物理凹槽 | `--well` / `--well-hover` | 严格暗于 `--canvas` |
| 可编辑输入槽 | `--input-bg` | 字幕正文框、`.field`、`.ai-input` |
| 画布/铬件 | `--canvas` / `--paper` | 主区底盘 / 侧栏顶栏底栏基底 |
| 检查器/分组卡 | `--bg-inspector` / `--surface` | 检查器列 / 分组面板 |
| 抬升控件 | `--raise` / `--raise-hover` | 按钮、分段滑块、Popover、ModalSheet |
| 三级文字 | `--ink` / `--ink-2` / `--ink-3` | 辅助标签 ≥4.6:1，弱提示与刻度已提亮 |
| 结构线 | `--line` / `--line-2` / `--rule` | 边界与分割线 |
| 强调色 | `--accent` / `--accent-ui` / `--accent-text` | 实心 ≥5.2:1 / 交互线 / 高可读文字 |
| 波形色 | `--wave` / `--wave-played` | 未播中性冷灰 / 已播柔和钢蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | 同步降饱和 |

> **亮度方向硬约束**（`verify_phase2_shell.mjs` 断言）：亮色 `well < paper <= canvas < surface <= raise`；暗色 `stage < well < canvas < paper < surface < raise`。**凹槽不许提亮**。

### 2.3 专用语义 Token
- **Diff**：`--diff-del-bg` / `--diff-del-ink`、`--diff-ins-bg` / `--diff-ins-ink`（由 `--danger` / `--success` 派生）、`--diff-mod-gutter`（2px 左行标）。
- **毛玻璃 HUD**：`--hud-bg` / `--hud-border` / `--hud-ink` / `--hud-ink-2` / `--hud-blur` / `--hud-shadow`；其余浮层一律 `--raise` + 阴影。
- **分段与时间轴**：`--seg-active-bg`（选中滑块底，深色独立提亮一档）、`--seg-ink` / `--seg-ink-on`、`--ruler-tick` / `--ruler-tick-major`（深色下不复用 12% 发丝线）。

### 2.4 三轴正交与四套双模色板
`html[data-theme='light' | 'dark']` × `html[data-palette='cobalt' | 'rose-pine' | 'everforest' | 'cinema-amber']` × `html[data-cue-font='sans' | 'mincho']`。

- 唯一真源是 `desktop/renderer/src/app.css`：`:root` / `html[data-theme='dark']` 声明 OKLCH 色阶，四套色板只写 `--hue`；`lib/themes.ts` 只存缩略图 hex。
- 组件严禁写死 `data-theme` / `data-palette` 分支；派生统一 `color-mix(in srgb, var(...), ...)`；文字只用 `--ink / --ink-2 / --ink-3`。
- 同一角色跨色板锁定 L/C 只换 H：实心 `C ≤ 0.115`、交互线/文字 `C ≤ 0.10`、波形 `C ≤ 0.09`；深色 `accent-ui` L≈0.71、`accent-text` L≈0.81、C≈0.065；语义色 C 0.10–0.12。
- 中性底同色相微染：浅色 canvas C=0.004、深色 canvas C=0.006；**深色底 C ≤ 0.008**。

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
- `--font-cue-zh-sans` / `--font-cue-zh-mincho`：译文轨专用（`PingFang SC` / `Songti SC` 优先）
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

> **硬约束**：`11px` 为全站最小字号（`--fs-label`）；页面标题维持 `20/28`。日志代码块用 11px 等宽 + `white-space: pre` 横向滚动，禁止字符级折行。

### 3.3 间距与圆角
- 间距 4px 基准，保留全部 `--sp-*`（4/8/12/16/20/24/32/40/48/64）；`.svelte` 间距用 `var(--sp-N)`。
- 圆角：4px 微标记 / 6px 按钮与输入框 / 7px 分段凹槽 / 10px 卡片与 Diff 画布 / 12px Popover 与 ModalSheet / 999px HUD 胶囊。

### 3.4 信息密度铁律
1. **极短标签（2–4 字）+ 控件右对齐**：删大段灰字，只留关键数字；解释进 `InfoTooltip`。
2. **强制 `tabular-nums`**：时间码、条号、百分比、文件大小、码率、内存、耗时等宽对齐。
3. **首屏控件预算**：核心控件组 ≤ 3–4 组；低频参数收进 `PopoverControl` 或折叠。
4. **静音列表交互**：行内操作平时隐藏（`opacity: 0`），仅 Hover / `:focus-within` / 选中行浮现。
5. **卡片排版**：操作图标绝对定位（右上 `var(--sp-2)`）Hover 浮现；词条 17px `--ink` → 罗马音 12px `--ink-3` → 释义 13px `--ink-2`（两行截断）；状态收进底栏右侧。
6. **图标与点击区**：默认 `16px` / `1.5px` 描边；密集工具行 `12–14px`，可点击图标走 `IconButton` / `OverflowMenu`（`label`/`title` 必填，命中区 ≥24px）。
7. **提示条与浮层**：行内提示统一 `InlineNotice`；Toast 固定右下角（底栏上方 12px、宽 ≤360px）；ModalSheet 内容与 Footer 分离；锚定菜单不加遮罩。
8. **空态三档**：`EmptyState` 支持 `size="page"`（画布居中不套白卡、≤2 动作）、`size="panel"`（紧凑无边框、≤1 动作）与 `size="hero"`（仅限导入页零工程启动台）。
9. **指标与进度**：进度条只表示「已完成比例」或归一化相对量；绝对值用等宽数字文本行。
10. **双栏配置页重心平衡律**：左右双栏配置页在 `1360×838` 基线窗下，首屏默认高度比控制在 `1 : 1` ~ `1.6 : 1`；独立低频工作流用 `TabBar` 分流或移至右侧 sticky 栏。
11. **媒体库启动台统一度量**：活跃工程具 `16:9` 暗室封面重心，同页缩略图保持统一横画幅比例；全局搜索与视图工具条必须置于所有被过滤区块之上。

*(具体单页实现细则归属各域契约：`docs/contracts/review-console.md`、`ai-proposal.md`、`export-and-prompt.md`、`lexicon-and-style.md`，不在全局宪法中堆砌流水账。)*

### 3.5 无障碍与交互底线
- 控件视觉尺寸 `sm 24 / md 28 / lg 32px`；命中区最小 `24×24px`，非密集优先 `md`；禁重叠伪元素扩热区；正文 ≥13px，仅计数/时间码/标签用 11–12px。
- 全键盘可达，`:focus-visible` 统一 `2px` `--accent-ring`；鼠标点击不留焦点框；颜色不作唯一状态载体。

## 4. 基础组件规范
基础原语统一沉淀于 `components/ui/`（共 **21 个**，从 `index.ts` 导出），页面与弹窗禁止私写散装按钮/单选框。

> **同排同档与禁止魔改铁律**：同一行或操作坞里的 `MacButton` / `IconButton` / `OverflowMenu` / `SelectControl` / `SegmentedControl` 必须使用同一 `size` 档，同组间距统一 `var(--sp-1)`、组间 `var(--sp-2)` 或分隔线。**禁止在父组件用 `:global(...)` 覆写原语的 `font-size`、`height`、`padding`、`width`、`color`**。

| 尺寸档 | `MacButton` / `IconButton` / `OverflowMenu` | `SelectControl` | `SegmentedControl` 项高 | 典型场景 |
| :--- | :--- | :--- | :--- | :--- |
| `sm` | `24px`（`--fs-sm` 12px） | `24px`（`--fs-sm` 12px） | `24px`（轨 29px） | 密集工具条、检查器操作坞、表格头、弹窗底部 |
| `md` | `28px`（`--fs-control` 13px） | `28px`（`--fs-control` 13px） | `26px`（轨 31px） | 页头执行坞、`InsetRow` 表单、常规操作区 |
| `lg` | `32px`（`--fs-control` 13px） | `32px`（`--fs-control` 13px） | — | 空态/启动台主动作 |

1. **`Toolbar.svelte`**：高 `48px`，只放全局元素（侧栏开关 + 文档标题 / 页名 + 状态 / 撤销重做历史 ｜ 外观、设置、检查器开关）。
2. **`Sidebar.svelte`**：展开 `220px` / 收起 `52px`；3 段任务组 + 底部资源库 2 项（`个人词库 ⌘9`、`译制规范 ⌘0`）；计数常驻与快捷键最右槽分轨；选中态无边框 `--sb-active-bg` + `--accent-text`。
3. **`SegmentedControl.svelte`**：`--seg-track` 轨道 + 选中滑块 `--seg-active-bg` + `--shadow-seg`。
4. **`InsetGroup.svelte` & `InsetRow.svelte`**：圆角 10px，`--surface` + `--shadow-card`；行高 ≥40px（紧凑 36px），左缩进 16px，行间 0.5px `--line-2`。
5. **`MacButton.svelte`**：6 变体 `primary` / `secondary` / `ghost` / `toolbar` / `link` / `destructive`；`sm 24 / md 28 / lg 32`；`.ui-btn-secondary.ui-btn-active` 与 `.ui-btn-toolbar.ui-btn-sm` 完整齐备。
6. **`IconButton.svelte`**：`label` 必填并输出 `aria-label` + `title`；非菜单切换按钮 `active` → `aria-pressed`，菜单触发器走 `ariaHaspopup="menu"` 不冲突输出 `aria-pressed`；`sm 24 / md 28 / lg 32`。
7. **`OverflowMenu.svelte`**：`⋯` 溢出菜单唯一原语，复用 `PopoverControl(variant="menu")` + `IconButton`；`surface="canvas"`（开放画布/实体操作群）默认渲染 `variant="secondary"` 实框按钮，`surface="bar"`（密集工具条/卡头/Hover 行）渲染 `variant="ghost"`；透传 `triggerAttrs` 保留自动化测试钩子。
8. **`ToggleSwitch.svelte`**：`role="switch"` + `aria-checked`，38×22px 圆角 11px；禁与勾选混用。
9. **`CheckBox.svelte`**：`role="checkbox"`，含 `indeterminate`（`mixed`），16px 圆角 5px。
10. **`SelectControl.svelte`**：原生 `<select>` 外壳（`--raise` + `--btn-line` + `--shadow-btn` + 自绘 chevron），支持前置 `icon`。
11. **`Badge.svelte`**：只读徽标，5 档 tone + 可选 `count`；禁 `cursor: pointer` 与 `:hover`。
12. **`TabBar.svelte`**：下划线页签（`tablist`/`tab`/`aria-selected`/左右键），不与凹槽叠双层。
13. **`PopoverControl.svelte`**：`portal` 挂 `body` + 视口夹紧，含 `sheet`/`menu` 两档。
14. **`ModalSheet.svelte`**：居中模态（`--scrim` / `--raise` / 标题 + 内容 + 右对齐 Footer / `Esc` 关闭）。
15. **`FloatingPill.svelte`**：暗色毛玻璃 HUD 胶囊（999px 圆角）。
16. **`InfoTooltip.svelte`**：14px `ⓘ` 触发，`portal` 防溢出。
17. **`FloatingPreferencesWindow.svelte`**：悬空可拖动可缩放设置窗（默认 `920×640`、最小 `720×480`），双栏 4 组 × 8 页签 + 实时搜索。
18. **`WindowDropOverlay.svelte`**：全窗口原生拖拽高亮遮罩。
19. **`InlineNotice.svelte`**：统一行内提示条（`info | warn | danger | success`）。
20. **`EmptyState.svelte`**：空态唯一原语（`page | panel | hero`）。
21. **`TagChip` / `PathDisplay` / `VirtualList`**：标签胶囊、省略路径与虚拟滚动列表（统一从 `components/ui/index.ts` 导出）。

## 5. 页面空间骨架分类（13 视图全映射）

| 骨架类型 | 适用页面 | 空间结构与核心准则 |
| :--- | :--- | :--- |
| **A · Preview-First + Inspector** | `review`（核对台）<br>`export`（导出） | 暗色舞台（`--stage-bg`）+ 右侧检查器（`368px`，词表抽屉 `420px`）。核对台 `ReviewHeader` 40px；导出右栏 `[导出成片｜导出字幕]` 固定于滚动区外，切字幕换预览。 |
| **B · Full-Width Diff Workbench** | `dual`（双引擎）<br>`polish`（锁轴润色）<br>`reshape`（重排润色）<br>`translate`（双语翻译）<br>`style`（译文风格） | 全宽双/三栏画布；顶部紧凑工具条；`--canvas` 托起 `--surface`；行内操作 Hover 浮现；`polish`/`reshape` 共用 `AiPolishPage`（44px `TabBar`）；`style` 挂载于 `RulesHubView`。 |
| **C · Centered Inset Grouped Flow** | `settings`（悬空设置窗）<br>`transcribe`（转写）<br>`import`（导入）<br>`prompts`（提示词）<br>`glossary`（本片专名）<br>`report`（任务详报）<br>`lexicon`（个人词库） | `settings` 920×640 双栏；`transcribe` 顶部 `RunDock` + `TabBar`（语音转写｜台本对齐）+ 左右平衡双栏；`import` 媒体库启动台；`glossary`/`prompts` 挂载于 `RulesHubView`；`report` 含 `← 返回`；`lexicon` 三视角 + 悬浮毛玻璃抽屉。 |

*(三大黄金样板：`DualView` Diff 工作台、精修后 `ImportView` 媒体库启动台、`CuePane` 密集工具条。)*

## 6. 交互微动效与无障碍基线
- 动效：`--ease: cubic-bezier(0.2, 0.7, 0.2, 1)`；Hover 120ms；Popover/Sheet 180ms；尊重 `prefers-reduced-motion`。
- 视觉重构不得改 `lib/shortcutKeys.ts` 映射与 `review-console.md` 契约（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、`duration/69`、历史上限），不劫持文本框原生编辑键。

## 7. 自动化守卫、演进规则与视觉自检

### 7.1 三级演化铁律（防文档再次膨胀）
未来遇到新的 UI 踩坑，必须按三级顺序归口：
1. **能收窄原语默认态/API 解决的** → 改 `components/ui/`（如 `OverflowMenu`、`IconButton`、`MacButton`），不加文档条文；
2. **能写成跨页结构不变量的** → 进 `desktop/test/ui-hygiene.test.mjs` 或 `ui-primitives.test.mjs`，不写单文件补丁条文；
3. **确属跨页通用审美原则的** → 合并/修订 5 条第一性原理或 ≤ 16 条精简反模式，**禁止无限追加编号，严禁突破 `DESIGN.md` 字节预算**。

### 7.2 单页视觉组合 5 点自检清单（`read_image` 验收必核）
1. **无悬空裸图标**：开放画布或实体按钮旁，无无边框漂浮的 `⋯` 或裸图标；
2. **无同组材质断裂**：同一操作组内无「裸字 — 实框 — 裸点」混排；
3. **无满屏常驻黑点**：列表行/重复卡片尾部静息干净、Hover 浮现；
4. **无多蓝抢戏**：整屏严格 ≤ 1 枚实心蓝 `primary`；
5. **对齐与呼吸感**：同排控件高度/基线齐平，暗色下边界与层级清晰无脏灰/闪白。

### 7.3 自动化门禁
- **无窗口铁律**：`cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` 及 `--screenshot` / `tools/shots/*.mjs` 静默执行，严禁弹出可见应用窗口。
- **守卫集合**：`theme-preview.test.mjs`、`style-drift.test.cjs`、`design-tokens.test.mjs`、`ui-primitives.test.mjs`、`ui-hygiene.test.mjs`、`layout-rhythm.test.cjs`、`test_big_file_budget.py`、`test_docs_health.py`。
