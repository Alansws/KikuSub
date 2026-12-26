---
name: KikuSub
version: "2.2"
updated: 2026-12-26 13:30
description: macOS Native Pro Media Workstation Design System (Light Studio + Pro Dark Studio).
palette_hues:
  cobalt: 255
  rose-pine: 355
  everforest: 152
  cinema-amber: 58
created: 2026-12-15 23:43
---

# KikuSub 设计系统（v2.2 · macOS Native Pro Studio）

> **强制前置**：本文是 KikuSub 前端 UI/UX 的**唯一设计真理来源**（`AGENTS.md` 红线）。改布局、组件、样式、配色前必读；外部评审与本文或契约冲突时，以本文与契约守卫为准。

## 1. 设计北极星与反模式

### 1.1 定位
macOS 原生专业媒体工作台（Native Pro Media Workstation），质感对齐 Final Cut Pro、Xcode Code Review 与 Apple System Settings。

> **Surface Elevation + Recessed Track + Dark Monitor Stage + Tabular Precision**

界面安静退后，让**影片画面、波形与台本**成为视觉主角。

### 1.2 反模式红线
1. **禁止纯白画布 + 1px 细灰框平铺 + `<hr>` 切段**：`#FFFFFF` 仅作浮层/输入框底色，不用细框堆表单。
2. **禁止侧栏选中态带任何边框/内描边**：只用柔和半透明圆角底色，禁止 `inset 0 0 0 1px` 或 `border`。
3. **禁止用并排细框矩形代替 `SegmentedControl`**：互斥选项（范围、分辨率、字重、Diff 过滤等）装进同一凹槽轨道。
4. **禁止长段灰色说明书与 `01 / 02 / 03` 编号**：解释收进 `InfoTooltip`（`ⓘ`）或触发时展示。
5. **禁止 Diff 列表刷屏徽标与常驻厚边框按钮**：行内操作平时隐藏，仅 Hover / 焦点行浮现。
6. **禁止页面底部 sticky footer**：主动作由 `Toolbar` 或右侧 Inspector 承接，底栏只留 `24px` 只读 `StatusBar`。
7. **禁止滥用 `--well`**：只做 `SegmentedControl` 凹槽与小型底座；输入框用 `--input-bg` + 细边；高重复元数据用 `--ink-3` 纯文字，标签/胶囊用 `--fill` / `--accent-soft`。工具条内的可交互下拉选择器在浅/深双色下均采用抬升控件材质（`--raise` + `--btn-line` + `--shadow-btn`），**禁止使用 `--fill` 灰底叠在 `--canvas` 上**；所有可编辑输入槽统一使用 `--input-bg` + `--well-line` + `--input-shadow`，严禁使用 `--well`。
8. **禁止多行工具栏、表单式字段标签与纯灰字整行**：标题栏以下到内容区以上严格 ≤ 3 层（TabBar → 对象/动作行 → 工具条），禁止仅含灰字说明/摘要的独立整行；工具条控件 ≤ 4 组，低频筛选收进带激活计数的 `PopoverControl`、低频动作收进 `⋯`；「字段标签 + 下拉」写法只允许出现在 `InsetRow` 表单，工具条靠前置图标或 `前缀：值` 自解释；不重复全局撤销/重做，快速录入默认折叠。
9. **禁止每屏多个实心主按钮**：每屏/每弹窗严格唯一 `primary`；破坏性批量动作禁用实心蓝；可编辑格不得伪装禁用态，默认透明或 `--input-bg`，仅 Hover/Focus 显描边或轻底纹。
10. **禁止 sticky 叠层穿帮**：固定页签、表头、底部操作区必须与滚动内容物理分离（Header + ScrollBody + Footer 三段 flex）；检查器内二级 `TabBar`（如导出页 `常规 ｜ 样式 ｜ 编码`）必须固定于滚动区之外的吸顶带（`.inspector-subtabs`），严禁放入 `.inspector-body` 随表单滚出视野；滚动边缘约 10px 渐隐。
11. **禁止首层外露技术实现**：原始异常、CRF / CQ 数值、内部层级码（L1 / L2）、调试文件名只进 Tooltip / 任务报告 / 日志；首层只留自然语言与短标签。
12. **禁止低于 11px 的字号与静默置灰**：最小字号 11px（`--fs-label`）；不可用按钮附近必须给出一行原因。
13. **禁止整页白卡套空态**：页面级空态直接居中于画布（`EmptyState` 页面档：40px 图标座 + 15px 标题 + 一句说明 + ≤2 动作）；空态承接本屏唯一 primary，顶栏同名动作降为 secondary。
14. **禁止把绝对量画成进度条**：只有同语种可比的连续量（如速度倍率）才用细条；时间轴误差、内存占用等绝对量用「标签 — 数值」文字行。
15. **禁止同一导航出现两套入口**：Tab 下方不再平铺与 Tab 同名的操作按钮；提示词库允许在保留显式「编辑」按钮的同时支持双击预览正文就地编辑（配 dirty 保护与 `⌘S`/`Esc`）。
16. **禁止弹窗主按钮与内容动作争抢**：模态/悬空弹窗的 primary 归 Footer 的确认或「完成」；弹窗内卡片动作（首次配置、下载模型）用 secondary。
17. **禁止页面级操作进标题栏**：标题栏只留全局元素（侧栏开关 + 文件名 / 页名 + 状态 / 撤销重做历史 ｜ 外观、设置、检查器开关）；页面操作与上下文徽标回页面头部（核对台 `ReviewHeader`），后台进度只由底栏胶囊呈现。
18. **侧栏计数与快捷键分轨**：计数常驻自己的槽位，快捷键固定占最右槽（导航与资源库均悬停/聚焦浮现）。
19. **禁止用下拉箭头 `chevron-down` 伪装弹窗/面板触发器**：向下箭头仅限原地展开下拉菜单或锚定列表（`SelectControl` / `PopoverControl` 菜单）；点击打开独立面板或模态弹窗的按钮严禁带 `chevron-down`。
20. **禁止语义不明的裸图标与低于 24px 的命中区，且主按钮固定居右**：只有全局高共识通用动作（关闭、更多 `⋯`、搜索、撤销/重做、播放、删除、设置齿轮）允许纯 `IconButton`；业务特定或对象不自明的入口（如「导出目录」「复制上下文给外部 AI」「示范」）必须带 2–4 字短标签或收进 `⋯`；任何可交互图标禁止压到 24px 以下。页面页头与弹窗操作组中，唯一 `primary` 按钮必须固定位于最右侧。
21. **禁止把长段说明书搬运进 `InfoTooltip` 或原生 `title`**：微文案实行硬预算——控件悬停 `title` **≤ 18 字**（动词短语 + 可选快捷键，不解释原理、不拼接绝对路径）；`InfoTooltip`（`ⓘ`）气泡 **≤ 35 字**（1–2 个短句说明后果或选项差异，禁止复述整段功能手册）。
22. **禁止在窄列（`< 280px`）中塞入 ≥ 3 档横向 `SegmentedControl`**：表单双栏内若某列出现三档及以上分段控件，该字段必须独占整行（单列堆叠）或改用 `SelectControl`，且分段选项严格遵守 2–4 字短标。
23. **禁止 `ModalSheet` 内容根节点重复叠加外层水平 padding**：弹窗主体内边距由 `ModalSheet.svelte` 的 `.ui-sheet-body` 统一提供，子内容容器一律 `padding: 0`。
24. **禁止在 `overflow: auto/scroll` 滚动容器自身使用 CSS `mask-image`**：Electron macOS `vibrancy` 窗口下滚动容器挂 `mask-image` 会触发 Metal 合成层重建闪白；边缘渐隐必须改用外层非滚动容器的静态渐变伪元素（`pointer-events: none`），模态遮罩禁止叠 `backdrop-filter: blur()`。
25. **一级入口预算 ≤ 9**：侧栏一级入口上限 9 项；新增功能默认进上下文入口或既有页签，欲新增一级入口必须先删减一项并写明理由。
26. **同类资产一页多签，严禁双侧栏与双凹槽**：同属一条生产链路的资产页合为一个侧栏入口，顶层切换必须用 `44px TabBar`（下划线页签）替代重复 `<h1>`，不与页内 `SegmentedControl` 叠成两道凹槽，且页签内严禁再嵌二级左侧栏。
27. **一个词只指一件事**：用户界面文案禁用「术语」；作品内专有名词称「本片专名」（类别用「设定」），跨片译文偏好称「译法偏好」，外语学习词卡称「个人词库」。
28. **禁止单列过度堆叠切换器与窄栏微按钮墙**：同一视觉列（主列或 `368px` 检查器）首屏内，横向凹槽 `SegmentedControl` 严格 ≤ 2 条（含顶层模式切换）；禁止在两层导航之间夹入独立卡片形成「导航 → 卡片 → 导航」三明治；宽度 ≤ `368px` 的检查器中，≥ 5 档互斥选项禁止平铺为单行微按钮墙，必须改用 `SelectControl` 或带主控滑杆的组合控件。
29. **禁止卡片双重左缩进、实线外框回流与裸字符/Emoji 充当图标**：`InsetGroup` 内嵌自定义控件块时，内容光学左缘必须严格对齐 `16px`（`var(--sp-4)`），禁止外容器与子项叠加 `32px` 双缩进；独立内容卡统一使用 `--surface` + `--shadow-card`（禁止补写 `1px solid var(--line)`）；按钮、折叠与排序入口必须使用 `<Icon>` 原语，严禁在界面中手打裸字符（`+`、`→`、`✓`、`×`、`▸`、`⋯`、`↑`、`↓`、`⚠`）或 Emoji 充当图标。
30. **双向可识别律（可点不装只读，只读不装可点）**：`--ink-3` 配 `11px`（`--fs-label`）专供时间码、计数、快捷键等只读元数据，任何可交互按钮、链接或折叠触发器禁用此组合；弱化按钮统一走 `MacButton variant="ghost"`，只读 `Badge` 严禁悬停变色或阴影。
31. **数字唯一出处律（Single Source of Count）**：同一概念的计数在同屏只挂在它管辖的控件上出现一次，禁止另起灰字摘要句复述 Tab、胶囊或分段已有的数字；同一概念跨处口径必须同源唯一（如含去重），拆分明细（自有 / 继承）收进悬停提示。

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

> **硬约束**：`11px` 为全站最小字号（`--fs-label`），8–10.5px 已清零；页面标题维持 `20/28`，不拔高到 `24/32`。日志代码块用 11px 等宽 + `white-space: pre` 横向滚动，禁止字符级折行。

### 3.3 间距与圆角
- 间距 4px 基准，保留全部 `--sp-*`（4/8/12/16/20/24/32/40/48/64）；`.svelte` 间距用 `var(--sp-N)`。
- 圆角：4px 微标记 / 6px 按钮与输入框 / 7px 分段凹槽 / 10px 卡片与 Diff 画布 / 12px Popover 与 ModalSheet / 999px HUD 胶囊。

### 3.4 信息密度铁律
1. **极短标签（2–4 字）+ 控件右对齐**：删大段灰字，只留关键数字；解释进 `InfoTooltip`。
2. **强制 `tabular-nums`**：时间码、条号、百分比、文件大小、码率、内存、耗时等宽对齐。
3. **首屏控件预算**：核心控件组 ≤ 3–4 组；低频参数收进 `PopoverControl` 或折叠。
4. **静音列表交互**：行内操作平时隐藏或极弱化，仅 Hover / 选中行浮现。
5. **卡片排版**：操作图标绝对定位（右上 `var(--sp-2)`）Hover 浮现；词条 17px `--ink` → 罗马音 12px `--ink-3` → 释义 13px `--ink-2`（两行截断）；状态收进底栏右侧。
6. **图标与点击区**：默认 `16px` / `1.5px` 描边；密集工具行可用 `12–14px`，可点击图标走 `IconButton` / `MacButton icon`（`label`/`title` 必填，命中区 ≥24px）。
7. **提示条与浮层**：行内提示统一 `InlineNotice`（info/warn/danger/success + 图标 + 语义色）；Toast 固定**右下角**（底栏上方 12px、宽 ≤360px、可关闭、可内联动作），不压表格行或操作条；ModalSheet 内容与 Footer 分离；全屏速查可加轻遮罩并点击关闭，普通锚定菜单不加遮罩。
8. **空态有三档**：页面级（`EmptyState size="page"`，居中于画布、不套白卡、≤2 动作）、面板级（`size="panel"`，紧凑无边框、≤1 动作）与启动台级（`size="hero"`，仅限导入页零工程启动台）；弹窗空态高度随内容自适应，不用固定 `min-height`。
9. **指标与进度**：进度条只表示「已完成比例」；相对速度可用归一化细条，误差 / 内存 / 体积等绝对值用等宽数字文本行（`tabular-nums`）。
10. **设置悬空窗**：MacWhisper 双栏架构（默认 `920×640`、最小 `720×480`），左 `220px` 分类侧栏（4 组 × 8 页签 + 实时搜索），右内容区与标题栏物理分离，四套色板同屏。
11. **顶栏与页头分工**：标题栏只留全局元素；核对台 `ReviewHeader`（40px，画布色 + 底线）左放引擎胶囊 + 监看来源按钮，右放专名 / 清理 / 字幕 / 导出。侧栏三段：准备（导入/转写）、核对（核对台/双引擎/AI 润色）、交付（双语翻译/导出）。
12. **转写页双工作流分流与左右平衡**：顶部 `RunDock` 下方以 `TabBar` 分流「语音转写 ｜ 台本对齐」两条工作流；语音转写左栏首屏控制在 5 块核心区（双引擎配对内联进引擎卡、低频自动保存格式下沉至参数抽屉），波形头右上只留「整片/区间」，右栏 `308px` sticky 合并「当前稿件 + 转写辅助 + 运行就绪」三卡。
13. **导出页联动左舞台**：切「导出字幕」时左舞台换字幕预览（ASS 附深底样张），视频/波形退场；右栏 `常规 ｜ 样式 ｜ 编码` `TabBar` 固定吸顶（`.inspector-subtabs`）、预设条收敛为 `40px` 紧凑首行、`形式` 3 行紧凑 Radio 左缘齐平 `16px`、`码控` 与 5 档 `画质档位` 均走 `SelectControl` + 平滑滑杆；底部 Dock 两行（弱化目录 + 文件名）。
14. **AI 工作台与双引擎**：`AiPolishPage` 顶层用 `44px` 下划线 `TabBar` 分流「锁轴润色 ｜ 重排润色」（消灭工具栏左端双凹槽）；工具栏右侧用紧凑 `AiChannelPill`（仅已配 API 且支持直调时出现，区分本机/云端/外部手动，未配 API 零黄字刷屏）+ `⋯` `AiMoreMenu`；空态由居中 `EmptyState` 独家承接唯一 `primary`，生成中切换为 `AiGeneratingStage` 进度舞台；四页统一 `StatusStrip variant="inline"`；`DualView` 显性化 A 列原地轻编辑、`仅 B` 一键插入及送去 AI 双源润色入口；外部 Agent `structure` 提案由按需 `StructureOpsSheet` 承接。
15. **个人词库与译制规范**：个人词库工具条单行（搜索/快速收录/筛选/多选/视图/遮罩），卡片 Hover 操作浮现，详情抽屉采用悬浮毛玻璃叠层，沉浸复习配置收进弹层 + 4 档语义评分按钮；译制规范（`RulesHubView`）以 `44px` 下划线 `TabBar` 统一承载「本片专名 / 译文风格 / 提示词模板」，提示词模板采用顶部横向分类条（无二级侧栏），译文风格沿用同款悬浮详情抽屉与对照表。
16. **核对台工作台**：检查器 `368px`、右栏 ≤ 2 层；当前句顶行 `聚焦 / 疑难 / ⋯`（复制/粘贴/导出 WAV/截取音色/删除入菜单），底坞纯听觉对照；`复核与判定` 自适应密度（去重与去常驻黄字），唯一 `primary` 按「保存 > AI > B」裁决；剪贴板条下沉底部；舞台默认 `36vh / 560px` 带把手。
17. **双栏配置页重心平衡律**：左右双栏配置页（如 `1fr + 308px`）在 `1360×838` 基线窗下，左/右两栏首屏默认内容高度比应控制在 `1 : 1` ~ `1.6 : 1`；若独立低频工作流导致左栏高度超过右栏 `2` 倍以上，必须用顶部 `TabBar` 分流或合理向右侧 sticky 栏转移辅助模块。
18. **媒体库启动台统一度量**：启动台当前活跃工程应具备明确媒体预览重心（`16:9` 暗室封面）；同页内视频/工程缩略图保持统一横画幅比例家族；全局搜索与视图工具条必须置于所有被过滤区块之上，禁止倒置在下方区块内过滤上方区块。

### 3.5 无障碍与交互底线
- 控件视觉尺寸 `sm 24 / md 28 / lg 32px`；命中区最小 `24×24px`，非密集优先 `md`；密集工具行 24px + 间距防误触，禁重叠伪元素扩热区；正文 ≥13px，仅计数/时间码/标签用 11–12px。
- 全键盘可达，`:focus-visible` 统一 `2px` `--accent-ring`；鼠标点击不留焦点框；颜色不作唯一状态载体。

## 4. 基础组件规范
基础原语统一沉淀于 `components/ui/`（从 `index.ts` 导入），页面与弹窗禁止私写散装按钮/单选框。

> **同排同档与禁止魔改铁律**：同一行或操作坞里的 `MacButton` / `IconButton` / `SelectControl` / `SegmentedControl` 必须使用同一 `size` 档，同组间距统一 `var(--sp-1)`、组间 `var(--sp-2)` 或分隔线（禁止 `1–3px` 魔数）。**禁止在父组件用 `:global(...)` 覆写原语的 `font-size`、`height`、`padding`、`width`、`color`**；尺寸与外观差异只能通过原语 props 表达。

| 尺寸档 | `MacButton` / `IconButton` | `SelectControl` | `SegmentedControl` 项高 | 典型场景 |
| :--- | :--- | :--- | :--- | :--- |
| `sm` | `24px`（`--fs-sm` 12px） | `24px`（`--fs-sm` 12px） | `24px`（轨 29px） | 密集工具条、检查器操作坞、表格头、弹窗底部 |
| `md` | `28px`（`--fs-control` 13px） | `28px`（`--fs-control` 13px） | `26px`（轨 31px） | 页头执行坞、`InsetRow` 表单、常规操作区 |
| `lg` | `32px`（`--fs-control` 13px） | `32px`（`--fs-control` 13px） | — | 空态/启动台主动作 |

1. **`Toolbar.svelte`**：高 `48px`（`--topbar-h`），横跨整窗；只放全局元素——左：侧栏开关 + 文档标题；中：单行页名 + 状态；右：撤销/重做/历史 ｜ 外观、设置、检查器开关。
2. **`Sidebar.svelte`**：展开 `220px` / 收起 `52px`；3 段任务组（见 §3.4，绑定 `lib/viewMeta.ts` 与 `⌘1..⌘8`）；底部「资源库」2 项（`个人词库 ⌘9`，支持在「设置 › 通用」一键静音整个学习模块；`译制规范 ⌘0`，记忆上次子页签；设置入口收敛至顶栏，菜单与 `⌘,` 保留）。每枚 `.sb-item` 带 `data-sb-view` 语义钩子。右侧计数常驻 + 快捷键独立最右槽（统一悬停/聚焦浮现）。选中态无边框 `--sb-active-bg` + `--accent-text` 600；仅 `:focus-visible` 显焦点。
3. **`SegmentedControl.svelte`**：`--seg-track` 轨道（亮色轻透无内描边，暗色回落 `--well`）+ `--seg-track-shadow`、内边距 2.5px、圆角 8px/6px；选项高 24/26px；选中态 `--seg-active-bg` + `--shadow-seg` + `--seg-ink-on` 550。
4. **`InsetGroup.svelte` & `InsetRow.svelte`**：圆角 10px，`--surface` + `--shadow-card`；行高 ≥40px（紧凑 36px），水平内边距 16px，左短标 + 右控件；行间 0.5px `--line-2` 左缩进 16px。
5. **`MacButton.svelte`**：6 变体 `primary` / `secondary` / `ghost` / `toolbar` / `link` / `destructive`；尺寸 `sm 24` / `md 28` / `lg 32`。
6. **`IconButton.svelte`**：`label` 必填并输出 `aria-label` + `title`；`active` → `aria-pressed`；`sm 24` / `md 28` / `lg 32`（密集工具栏用 sm，非密集优先 md）。
7. **`ToggleSwitch.svelte`**：`role="switch"` + `aria-checked`，38×22px 圆角 11px，开启 `--control-on`；禁与勾选混用。
8. **`CheckBox.svelte`**：`role="checkbox"`，含 `indeterminate`（`mixed`），16px 圆角 5px；禁作二态开关。
9. **`SelectControl.svelte`**：原生 `<select>` 外壳（`--raise` + `--btn-line` + `--shadow-btn` + 自绘 chevron），尺寸与按钮对齐（`sm 24 / md 28 / lg 32`），支持可选前置 `icon`（用于工具条自解释排序/风格语义）；禁自造下拉。
10. **`Badge.svelte`**：只读徽标，`tone="ok | warn | bad | info | neutral"` + 可选 `count`；禁 `cursor: pointer` 与 `:hover`。
11. **`TabBar.svelte`**：下划线页签（`role="tablist"` / `role="tab"` / `aria-selected` / 左右键），不与子区 `SegmentedControl` 叠成两道凹槽。
12. **`PopoverControl.svelte`**：`portal` 挂 `body` 并视口碰撞夹紧（`--raise`、12px 圆角、`--shadow-pop`、点外/Esc 关闭）。
13. **`ModalSheet.svelte`**：居中模态（`--scrim`、`--raise`、12px 圆角、标题 + 内容 + 右对齐 Footer、`Esc` 关闭）。
14. **`FloatingPill.svelte`**：暗色毛玻璃 HUD 胶囊（`--hud-bg` + `--hud-blur` + `--hud-border` + `--hud-shadow` + 999px 圆角）。
15. **`InfoTooltip.svelte`**：14px `ⓘ` 触发，`portal` 防溢出与自动翻转。
16. **`FloatingPreferencesWindow.svelte`**：悬空可拖动可缩放设置窗（默认 `920×640`、最小 `720×480`），MacWhisper 双栏 4 组 × 8 页签（通用/外观/转写引擎/朗读与音色/软件内 AI/本机与 Agent/路径与存储/环境与诊断）+ 实时搜索，支持点外与 `Esc` 收起。
17. **`WindowDropOverlay.svelte`**：全窗口原生拖拽高亮遮罩。
18. **`InlineNotice.svelte`**：统一行内提示条（`tone: info | warn | danger | success` + 图标）。
19. **`EmptyState.svelte`**：空态唯一原语，`size="page | panel"` 两档；页面级不套白卡并承接唯一 primary，面板级紧凑无边框。
20. **`TagChip` / `PathDisplay` / `VirtualList`**：标签胶囊、省略路径展示与虚拟滚动列表（共 20 个原语统一由 `components/ui/index.ts` 导出）。

## 5. 页面空间骨架分类（13 视图全映射）

| 骨架类型 | 适用页面 | 空间结构与核心准则 |
| :--- | :--- | :--- |
| **A · Preview-First + Inspector** | `review`（核对台）<br>`export`（导出） | 暗色舞台（`--stage-bg`）+ 右侧检查器（`--inspector-w` 368px，词表抽屉 420px）。核对台页头 `ReviewHeader`（引擎/监看来源/专名/清理/字幕/导出）。导出右栏分段 `[ 导出成片 \| 导出字幕 ]` 固定于滚动区外，切字幕换预览。 |
| **B · Full-Width Diff Workbench** | `dual`（双引擎复核）<br>`polish`（锁轴润色）<br>`reshape`（重排润色）<br>`translate`（双语翻译）<br>`style`（译文风格 · 译制规范外壳） | 全宽双栏/三栏画布（`polish`/`reshape` 共用 `AiPolishPage`）；顶部紧凑工具条；`--canvas` 托起 `--surface`；行内操作 Hover 浮现；外部手动走右栏空态 + `SrtPasteSheet`；`glossary`/`style`/`prompts` 共用 `RulesHubView` 44px `TabBar` 外框，`style` 为对照表 + 悬浮毛玻璃抽屉。 |
| **C · Centered Inset Grouped Flow** | `settings`（悬空设置窗）<br>`transcribe`（转写）<br>`import`（导入）<br>`prompts`（提示词模板 · 译制规范外壳）<br>`glossary`（本片专名 · 译制规范外壳）<br>`report`（任务详报）<br>`lexicon`（个人词库） | `settings` 920×640 双栏（4 组 × 8 页签 + `InsetGroup`）；`transcribe` 产出选卡 + 波形 + 引擎 + Sticky 摘要；`import` 媒体库启动台；`prompts` 顶部横向分类条（无二级侧栏）；`glossary` 顶部承载「本片设定」折叠卡；`report` 含 `← 返回`；`lexicon` 三视角 + 悬浮毛玻璃抽屉 + 独立撤销栈。 |

## 6. 交互微动效与无障碍基线
- 动效：`--ease: cubic-bezier(0.2, 0.7, 0.2, 1)`；Hover 120ms；Popover/Sheet 180ms；尊重 `prefers-reduced-motion`。
- 视觉重构不得改 `lib/shortcutKeys.ts` 映射与 `review-console.md` 契约（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、`duration/69`、50 步历史），不劫持文本框原生编辑键。

## 7. 自动化视觉守卫与验收口径
- **无窗口铁律**：验证走 `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` 及 `--screenshot` / `tools/shots/*.mjs` 静默执行，严禁弹出可见应用窗口。
- **双主题实测**：每阶段产出 Light / Pro Dark 截图审阅，通过 `theme-preview.test.mjs`、`style-drift.test.cjs`、`design-tokens.test.mjs`、`ui-primitives.test.mjs`、`test_big_file_budget.py`。
