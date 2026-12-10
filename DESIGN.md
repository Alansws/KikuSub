---
name: KikuSub
version: "2.0"
updated: "2026-12-11"
description: macOS Native Pro Media Workstation Design System (Light Studio + Pro Dark Studio).
palette_hues:
  cobalt: 255
  rose-pine: 355
  everforest: 152
  cinema-amber: 58
tokens:
  light:
    canvas: "#F5F7F9"
    paper: "#EDEFF1"
    surface: "#FFFFFF"
    raise: "#FFFFFF"
    well: "#DBDEE2"
    well-hover: "#D2D4D8"
    input-bg: "#FBFCFD"
    inspector: "#F5F7F9"
    stage-bg: "#141416"
    ink: "#1E1F21"
    ink-2: "#4E5053"
    ink-3: "#67696C"
    accent: "#376AAA"
    accent-hover: "#2B5C97"
    accent-ui: "#2B568B"
    accent-text: "#2B568B"
    wave: "#8D939A"
    wave-played: "#507CB5"
    danger: "#9C433F"
    warn: "#875814"
    success: "#296A3B"
    line: "rgba(0, 0, 0, 0.12)"
    line-2: "rgba(0, 0, 0, 0.07)"
    rule: "#D8DBDF"
  dark:
    stage-bg: "#0C0C0E"
    well: "#0A0C0F"
    well-hover: "#131518"
    input-bg: "#121416"
    canvas: "#141619"
    paper: "#1C1E21"
    surface: "#222427"
    raise: "#303235"
    raise-hover: "#3B3E42"
    inspector: "#1A1C1F"
    ink: "#F0F2F4"
    ink-2: "#AEB1B5"
    ink-3: "#8D8F93"
    accent: "#39659B"
    accent-hover: "#4773AB"
    accent-ui: "#7BA4D9"
    accent-text: "#A5C4EB"
    wave: "#43484F"
    wave-played: "#668CBC"
    danger: "#D6857F"
    warn: "#D7A365"
    success: "#75B683"
    line: "rgba(255, 255, 255, 0.12)"
    line-2: "rgba(255, 255, 255, 0.07)"
    rule: "#303235"
  shell:
    topbar-h: "48px"
    statusbar-h: "24px"
    sidebar-w: "220px"
    sidebar-collapsed-w: "52px"
    inspector-w: "348px"
    tl-safe-x: "87px"
    cue-margin-w: "44px"
    row-h: "30px"
  radius:
    xs: "4px"
    control: "6px"
    seg: "7px"
    card: "10px"
    sheet: "12px"
    pill: "999px"
  spacing:
    sp-1: "4px"
    sp-2: "8px"
    sp-3: "12px"
    sp-4: "16px"
    sp-5: "20px"
    sp-6: "24px"
    sp-8: "32px"
    sp-10: "40px"
    sp-12: "48px"
    sp-16: "64px"
---

# KikuSub 设计系统（v2 · macOS Native Pro Studio）

> 本文档是 KikuSub 前端 UI/UX 的**唯一设计真理来源**。旧版 v1（Cue Script：纯白画布 + 1px 细灰框平铺）已从仓库删除，禁止再按那套思路设计或修改界面。

---

## 1. 设计北极星与反模式红线

### 1.1 视觉定位
KikuSub 是一款 **macOS 原生专业媒体工作台（Native Pro Media Workstation）**，视觉质感与交互克制对齐 **Final Cut Pro、Oil Studio、Xcode Code Review、Kaleidoscope 与 Apple System Settings**。

**核心质感公式**：
> **Surface Elevation（表面景深） + Recessed Track（物理凹槽） + Dark Monitor Stage（暗色视频监看舞台） + Tabular Precision（等宽精密排版）**

界面本身保持安静退后，让**影片画面、音频波形与日语/双语台本**成为视觉唯一主角。

### 1.2 六条绝对禁止的反模式（Anti-Patterns）
1. **禁止「纯白 `#FFFFFF` 画布 + 1px 细灰框平铺 + `<hr>` 切段」**：严禁在纯白背景上用水平线和细边框小矩形堆砌表单。
2. **禁止侧边栏选中态带任何外边框或内描边**：侧栏选中项必须是柔和的半透明圆角底色，严禁出现 `inset 0 0 0 1px` 或 `border`（告别网页 Tab focus 框）。
3. **禁止用多个并排细灰框小矩形代替 `SegmentedControl`**：所有二选一/多选一互斥选项（产出、范围、分辨率、字重、位置、Diff 过滤等）必须装进同一个凹槽轨道。
4. **禁止在界面里写长段灰色说明书与 SaaS 问卷编号**：禁止 `01 / 02 / 03` 填表步骤和控件上方大段灰色小字；必要解释一律进 `ⓘ` Tooltip 或触发时展示。
5. **禁止在 Diff 列表刷屏重复徽标与常驻厚边框按钮**：禁止出现 220 次相同的红框药丸（如 `[整句不同 · 看彩色片段]`）及每行常驻 `[▶ 试听] [✓ 采纳 B]` 方框阵列；行内操作平时隐藏，仅 Hover / 焦点行优雅浮现。
6. **禁止页面底部叠加网页风 sticky footer bar**：上下文主动作由 `48px` Unified Toolbar 或右侧 Inspector 承接，窗口底部仅保留 `24px` 只读 `StatusBar`。

---

## 2. 表面层级与双主题语义 Token

### 2.1 Light Mode（默认 `cobalt` 晴海钴蓝 · Apple 浅灰底盘体系）
亮色模式采用 **#F5F7F9 浅灰微染底盘托起 #FFFFFF 圆角浮层** 的经典 macOS 景深，同时强制视频监看舞台保持深色，彻底消除“白纸上贴黑膏药”的割裂感。下列 hex 是默认 `cobalt` 的 OKLCH 解析值；公式见 §2.4。

| 语义角色 | CSS Token | 色值 | 用途与物理隐喻 |
| :--- | :--- | :--- | :--- |
| 底盘画布 | `--canvas` | `#F5F7F9` | 所有页面主工作区背景（严禁纯白 `#FFFFFF`） |
| 窗口铬件 | `--paper` | `#EDEFF1` | 侧栏（74%）、顶栏（90%）、底栏（94%）vibrancy 混合基底 |
| 浮层分组卡 | `--surface` | `#FFFFFF` | `10px` 圆角 `InsetGroup` 卡片、全宽双栏 Diff 画布容器 |
| 抬升控件 | `--raise` | `#FFFFFF` | 按钮、`SegmentedControl` 滑块、`PopoverControl`、`ModalSheet` |
| 物理凹槽 | `--well` / `--well-hover` | `#DBDEE2` / `#D2D4D8` | `SegmentedControl` 轨道、设置缩略卡底座（严格暗于 `--canvas` 与 `--paper`） |
| 可编辑输入槽 | `--input-bg` | `#FBFCFD` | 字幕正文框、`.field`、`.ai-input`（近白微调底色 + 细腻描边，杜绝禁用态错觉） |
| 检查器底盘 | `--bg-inspector` | `#F5F7F9` | 右侧检查器列背景，内部用 `--surface` 分组卡区隔 |
| 视频监看舞台 | `--stage-bg` | `#141416` | **强制暗室舞台**：核对台视频与导出页成片预览区底座 |
| 主文字 | `--ink` | `#1E1F21` | 页面标题、正文、台本正文、激活态文字（≥ 13:1） |
| 次文字 | `--ink-2` | `#4E5053` | 副标题、次级标签、描述文案（≥ 7.2:1） |
| 辅助标签 | `--ink-3` | `#67696C` | 11px 计数、时间码、占位提示（≥ 4.7:1 AA） |
| 结构分隔线 | `--line` | `rgba(0, 0, 0, 0.12)` | 顶栏/底栏/检查器结构边界 |
| 组内发丝线 | `--line-2` | `rgba(0, 0, 0, 0.07)` | `InsetGroup` 行间 `0.5px` 缩进分割线 |
| 表格实色线 | `--rule` | `#D8DBDF` | 字幕表与双栏 Diff 表单元格分割线 |
| 实心强调色 | `--accent` / `--accent-hover` | `#376AAA` / `#2B5C97` | Primary 按钮、时间胶囊、开关实心底（白字对比度 ≥ 5.1:1） |
| 交互强调色 | `--accent-ui` | `#2B568B` | 播放头竖线、选区边线、聚焦环、进度条、选中洗色基底 |
| 强调文字色 | `--accent-text` | `#2B568B` | 侧栏激活文字、链接与高亮文本（对 canvas ≥ 6.4:1） |
| 波形色 | `--wave` / `--wave-played` | `#8D939A` / `#507CB5` | 未播中性微冷灰 / 已播低饱和钴蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | `#9C433F` / `#875814` / `#296A3B` | 错误/删除、警告/待核、成功/通过（同步降饱和） |

**Light Mode 物理阴影**：
- `--shadow-card`: `0 1px 2px rgba(0, 0, 0, 0.04), 0 0 0 0.5px rgba(0, 0, 0, 0.06)`
- `--shadow-seg`: `0 1px 2px rgba(0, 0, 0, 0.12), 0 0 0 0.5px rgba(0, 0, 0, 0.04)`
- `--shadow-btn`: `0 0.5px 1px rgba(0, 0, 0, 0.08), inset 0 0.5px 0 rgba(255, 255, 255, 0.8)`
- `--shadow-pop`: `0 12px 32px rgba(0, 0, 0, 0.16), 0 0 0 0.5px rgba(0, 0, 0, 0.08)`

### 2.2 Pro Dark Mode（默认 `cobalt` 晴海钴蓝 · 微染炭黑 Studio 体系）
深色模式遵循 **中性炭黑彩度上限：`C ≤ 0.008`**，只允许同色相微染，不再要求 `R = G`，避免 cobalt 与其余三套板“一套冷、一套暖”的跳变；视频画面作为全屏最亮平面自然跳出，强调色与波形独立降噪护眼。

| 语义角色 | CSS Token | 色值 | 用途与亮度阶梯 |
| :--- | :--- | :--- | :--- |
| 视频暗室 | `--stage-bg` | `#0C0C0E` | 最深层，视频监看与预览舞台底座 |
| 物理凹槽 | `--well` / `--well-hover` | `#0A0C0F` / `#131518` | 凹槽轨道、设置缩略卡底座（严格暗于 `--canvas`） |
| 可编辑输入槽 | `--input-bg` | `#121416` | 字幕正文框、`.field`、`.ai-input` |
| 底盘画布 | `--canvas` | `#141619` | 主工作区底盘 |
| 窗口铬件 | `--paper` | `#1C1E21` | 侧栏（90%）、顶栏（92%）、底栏（96%）vibrancy 基底 |
| 检查器底盘 | `--bg-inspector` | `#1A1C1F` | 右侧检查器列背景 |
| 浮层分组卡 | `--surface` | `#222427` | 圆角分组面板、双栏 Diff 容器（含内高光 `inset 0 0.5px 0 rgba(255,255,255,0.06)`） |
| 抬升控件 | `--raise` / `--raise-hover` | `#303235` / `#3B3E42` | 按钮、分段滑块、Popover、ModalSheet（含 `1px` 顶高光与 `#0E0E10` 外缝） |
| 主文字 | `--ink` | `#F0F2F4` | 高对比主文本 |
| 次文字 | `--ink-2` | `#AEB1B5` | 次级标签与说明 |
| 辅助标签 | `--ink-3` | `#8D8F93` | 11px 标签与时间码（≥ 4.6:1） |
| 结构/组内线 | `--line` / `--line-2` / `--rule` | `rgba(255,255,255,0.12)` / `0.07` / `#303235` | 边界与分割线 |
| 实心强调色 | `--accent` / `--accent-hover` | `#39659B` / `#4773AB` | 压低一档亮度保白字清晰且无眩光（≥ 5.2:1） |
| 交互强调色 | `--accent-ui` / `--accent-text` | `#7BA4D9` / `#A5C4EB` | 柔雾钢蓝交互线与高可读文字（AA，不追旧版 8:1） |
| 波形色 | `--wave` / `--wave-played` | `#43484F` / `#668CBC` | 未播中性冷灰 / 已播柔和钢蓝 |
| 语义状态 | `--danger` / `--warn` / `--success` | `#D6857F` / `#D7A365` / `#75B683` | 错误、警告、通过（同步降饱和） |

### 2.3 专用语义 Token（Diff 与毛玻璃 HUD）
- **Diff 通透差异色**：
  - `--diff-del-bg`: Light `color-mix(in srgb, var(--danger) 11%, transparent)` / Dark `color-mix(in srgb, var(--danger) 16%, transparent)`；`--diff-del-ink`: `--danger`
  - `--diff-ins-bg`: Light `color-mix(in srgb, var(--success) 12%, transparent)` / Dark `color-mix(in srgb, var(--success) 16%, transparent)`；`--diff-ins-ink`: `--success`
  - `--diff-mod-gutter`: `var(--warn)`（`2px` 极简左侧行标，代替脏粉/脏青整行背景）
- **毛玻璃 HUD（`FloatingPill` / 迷你试听条）**：
  - `--hud-bg`: `rgba(28, 28, 32, 0.84)`
  - `--hud-border`: `rgba(255, 255, 255, 0.14)`
  - `--hud-ink`: `#F5F5F7`；`--hud-ink-2`: `rgba(245, 245, 247, 0.72)`
  - `--hud-blur`: `saturate(180%) blur(20px)`
  - `--hud-shadow`: `0 8px 28px rgba(0, 0, 0, 0.32)`

### 2.4 三轴正交与四套双模色板约束
应用保持三轴正交：`html[data-theme='light' | 'dark']` × `html[data-palette='cobalt' | 'rose-pine' | 'everforest' | 'cinema-amber']` × `html[data-cue-font='sans' | 'mincho']`。
- **唯一全量真源是 `desktop/renderer/src/app.css`**：`:root` / `html[data-theme='dark']` 声明共享 OKLCH 色阶，四套色板只写 `--hue`；`lib/themes.ts` 的 `PALETTES` 只存缩略图需要的解析后 hex，`theme-preview.test.mjs` 独立重算对账。
- 组件内**严禁**写死 `data-theme` / `data-palette` 分支；派生令牌统一 `color-mix(in srgb, var(...), ...)`。文字只有 `--ink / --ink-2 / --ink-3`，旧文字别名已删除，`style-drift.test.cjs` 阻止回流。
- 同一角色跨色板锁定 L/C，只换 H；实心 `C ≤ 0.115`、交互线/文字 `C ≤ 0.10`、波形 `C ≤ 0.09`。深色 `accent-ui` L≈0.71、`accent-text` L≈0.81 且 C≈0.065，AA 即可，不再追求旧版 8:1 发光感。语义色 `danger/warn/success` 统一 C 0.10–0.12。
- 中性底同色相微染：浅色 canvas C=0.004、深色 canvas C=0.006；**深色底 C ≤ 0.008**。亮度仍保持 Light `well < paper <= canvas < surface <= raise`、Dark `stage < well < canvas < paper < surface < raise`。

**共享派生公式（H = `--hue`，L/C 为 app.css 真源）：**

| 角色 | Light | Dark |
| :--- | :--- | :--- |
| `--accent` | `oklch(0.52 0.115 var(--hue))` | `oklch(0.50 0.10 var(--hue))` |
| `--accent-hover` | `oklch(0.47 0.11 var(--hue))` | `oklch(0.55 0.10 var(--hue))` |
| `--accent-ui` / `--accent-text` | `oklch(0.45 0.10 var(--hue))` | `oklch(0.71 0.09 var(--hue))` / `oklch(0.81 0.065 var(--hue))` |
| `--wave-played` | `oklch(0.58 0.10 var(--hue))` | `oklch(0.63 0.085 var(--hue))` |
| `--danger` | `oklch(0.50 0.12 25)` | `oklch(0.70 0.10 25)` |
| `--warn` | `oklch(0.50 0.10 70)` | `oklch(0.75 0.10 70)` |
| `--success` | `oklch(0.47 0.10 150)` | `oklch(0.72 0.10 150)` |

| 色板 ID | 名称 | H | 氛围底盘（日 / 夜） | `--accent`（日 / 夜，解析值） | `--accent-ui`（日 / 夜） | `--wave-played`（日 / 夜） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `cobalt` | 晴海钴蓝（默认） | 255 | 微染浅灰 / 微染炭黑 | `#376AAA` / `#39659B` | `#2B568B` / `#7BA4D9` | `#507CB5` / `#668CBC` |
| `rose-pine` | 玫瑰松木 | 355 | 灰调藕粉 / 同色相微染 | `#9B4A6C` / `#8F4966` | `#7F3B58` / `#CF8AA4` | `#A8607D` / `#B2738C` |
| `everforest` | 暮森护眼 | 152 | 鼠尾草雾绿 / 同色相微染 | `#287B46` / `#2F7346` | `#1F6538` / `#76B286` | `#488B5C` / `#609870` |
| `cinema-amber` | 暗房琥珀 | 58 | 焦糖象牙暖纸 / 同色相暖炭 | `#995515` / `#8D5321` | `#7D450F` / `#CC9368` | `#A66A3A` / `#B07C54` |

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
| Cue Table | `13.5px / 20px` | `450` | `0.01em` | 核对台与 Diff 表日语正文 |
| Cue Inspector | `19px / 28px` | `550` | `0.01em` | 检查器当前精修句 |
| Meta / Timecode | `11px / 16px` | `400–500` | `0.01em` | 时间码、条号、计数、快捷键（**强制 `tabular-nums`**） |

### 3.3 间距与圆角刻度
- **间距刻度（4px 基准，必须保留全部 `--sp-*` 变量）**：`--sp-1: 4px`、`--sp-2: 8px`、`--sp-3: 12px`、`--sp-4: 16px`、`--sp-5: 20px`、`--sp-6: 24px`、`--sp-8: 32px`、`--sp-10: 40px`、`--sp-12: 48px`、`--sp-16: 64px`。所有 `.svelte` 样式的间距属性必须使用 `var(--sp-N)`。
- **圆角刻度**：`4px` 微标记 / `6px` 按钮与输入框 / `7px` 分段凹槽 / `10px` InsetGroup 卡片与 Diff 画布 / `12px` Popover 与 ModalSheet / `999px` HUD 胶囊。

### 3.4 信息密度四条铁律
1. **极短标签（2–4 字）+ 控件右对齐**：删除所有大段灰色说明书（较旧版删减 ≥ 80%），仅保留关键状态数字；深度解释一律收入 `InfoTooltip`（`ⓘ`）。
2. **强制 `tabular-nums`**：时间码、条号、进度百分比、文件大小、码率、内存、耗时一律等宽对齐，禁止数字跳动。
3. **首屏控件预算**：单屏核心控件组不超过 3–4 组；低频参数（如批次数 `1~301 / 每批 150`、高级引擎参数）一律收进 `PopoverControl` 或折叠分组。
4. **静音列表交互**：比对表行内操作按钮平时隐藏或极弱化，仅在 Hover 或键盘选中行浮现，让双栏文字保持阅读通透感。

---

## 4. macOS 物理质感基础组件规范

所有基础原语统一沉淀于 `desktop/renderer/src/components/ui/`，Phase 2–5 页面内禁止私写散装按钮与矩形单选框。

1. **Unified Toolbar（`Toolbar.svelte`）**：高度 `48px`（`--topbar-h: 48px`），横跨整窗；`trafficLightPosition: { x: 19, y: 18 }`。左区放侧栏开关与当前文档标题/关键规格；中区放极简上下文标题或视图分段（严禁与页内导航重复）；右区放页面主动作按钮、溢出菜单 `⋯`、撤销/重做/历史、明暗切换、检查器开关。
2. **Borderless Sidebar（`Sidebar.svelte`）**：展开 `220px` / 收起 `52px`。保留 4 段任务组（`准备`、`核对`、`原文`、`交付`，无 `01–04` 编号前缀）与 `⌘1..⌘8` 绑定；底部**工具区**放三件不带段号的东西——个人词库（`⌘9`，条目右侧显示实时词条数）、风格校准（无全局键）、设置（`⌘,`）。选中态为无边框柔和主题色半透明圆角填充（`--sb-active-bg`：Light `11%` / Dark `18%` `--accent-ui`），文字与图标为高可读 `--accent-text`、字重 `600`。**绝对禁止鼠标点击后残留 `:focus` 边框或 `inset box-shadow`**，仅纯键盘导航 `:focus-visible` 显示焦点提示。
3. **`SegmentedControl.svelte`**：凹槽背景 `--well`，内边距 `2px`，圆角 `7px`。选项高度 `24px`（`sm`）/ `26px`（`md`），未选中透明无边框，选中态为 `--raise` 浮起滑块 + `--shadow-seg` + `--ink` 字重 `550`。
4. **`InsetGroup.svelte` & `InsetRow.svelte`**：圆角 `10px`，`--surface` 底色 + `--shadow-card`。行最小高度 `40px`（紧凑 `36px`），水平内边距 `16px`，左短标（可选 `InfoTooltip`）+ 右侧对齐控件；行间 `0.5px` `var(--line-2)` 分割线左缩进 `16px`。
5. **`MacButton.svelte`**：统一按钮原语，4 种变体：`primary`（`--accent` 实心 + 白字）、`secondary`（macOS Push Button：`--raise` + `1px` `--btn-line` + `--shadow-btn`）、`ghost`（透明，Hover 浮现 `--fill`）、`destructive`（`--danger` 文字或危险实心确认）；3 种尺寸：`sm (24px)` / `md (28px)` / `lg (32px)`。
6. **`PopoverControl.svelte`**：通过 `portal` 挂载至 `document.body` 并基于 `getBoundingClientRect()` 实时计算视口碰撞与边缘夹紧（`--raise`、`12px` 圆角、`--shadow-pop`、点击外部与 `Esc` 自动关闭，内部操作不意外关闭）。
7. **`ModalSheet.svelte`**：居中模态浮窗（`--scrim` 遮罩、`--raise`、`12px` 圆角、标题区 + 内容区 + 右对齐按钮区、`Esc` 关闭）。
8. **`FloatingPill.svelte`**：暗色毛玻璃 HUD 悬浮胶囊（`--hud-bg` + `--hud-blur` + `--hud-border` + `--hud-shadow` + `999px` 圆角），绝对定位悬浮，不引发布局高度跳动。
9. **`InfoTooltip.svelte`**：`14px` 轻量 `ⓘ` 图标触发，通过 `portal` 挂载至 `document.body` 并带视口边缘防溢出与自动翻转，悬停或聚焦浮现深色说明气泡。
10. **`FloatingPreferencesWindow.svelte`**：独立悬空、可按住标题栏自由拖动的 macOS 偏好设置浮动窗口（默认 `720px × 620px`），浮于当前工作区上方且无遮罩阻挡，支持 `Esc` / 关闭钮收起。
11. **`WindowDropOverlay.svelte`**：全窗口原生拖拽高亮遮罩（居中半透明提示卡片 + 强调色内描边），替代导入页的网页虚线框。

---

## 5. 页面空间骨架分类（13 视图全映射）

| 骨架类型 | 适用页面 | 空间结构与核心准则 |
| :--- | :--- | :--- |
| **A · Preview-First + Inspector** | `review`（核对台）<br>`export`（导出） | 暗色监看/预览舞台（`--stage-bg`）占视觉主角 + 右侧 `348px–360px` 检查器。导出页**视觉反转**：左侧 55%–60% 实时预览舞台，右侧 Inspector 顶部分段 `[ 字幕文件 | 导出成片 | 字幕样式 ]`，消除 35+ 控件平铺与底部 sticky bar。 |
| **B · Full-Width Diff Workbench** | `dual`（双引擎复核）<br>`polish`（锁轴润色）<br>`translate`（双语翻译）<br>`reshape`（重排润色）<br>`style`（风格校准） | **严格保留全宽双栏/三栏大画布，绝不缩进侧栏**。顶部收敛为 1 条紧凑 Toolbar（主过滤分段/模式 + `BatchParamsPopover` + 主按钮），`--canvas`（日 `#F5F7F9` / 夜 `#141619`）底盘托起一整张圆角 `--surface` 对照画布；行内操作 Hover 浮现；外部手动走右栏空态引导 + `SrtPasteSheet`（零挖坑 `textarea`）；统一提供行内 Hover 试听 + `AuditionMiniBar` 悬浮胶囊。`style` 是同一骨架的「对照表」变体：一行一条 `原文 | ✕ 避免 | ✓ 理想 | 备注`，右侧固定置顶与删除。 |
| **C · Centered Inset Grouped Flow** | `settings`（独立悬空设置窗）<br>`transcribe`（转写）<br>`import`（导入）<br>`prompts`（提示词库）<br>`report`（任务详报）<br>`lexicon`（个人词库） | `settings` 采用独立悬空可拖动浮窗（`720×620`）承载居中 `640px` 流 + 顶部凹槽四页签 + `InsetGroup`；`transcribe` 去除 `01/02/03` 问卷与底部 sticky bar，改为顶部波形范围缩略条 + `InsetGroup` 参数 + 列表行引擎选择；`import` 去除中央网页虚线框与 480p 技术小作文，转型媒体库启动台；`prompts`/`report` 并入居中 `InsetGroup` 流；`lexicon` 用同一条流承载「页头统计 + 内联速记条 + 卡片网格」，卡片主视觉只有三行（日语 / 罗马音 / 释义），例句与备注折叠在底角。 |

---

## 6. 交互微动效与无障碍基线

- **动效曲线**：`--ease: cubic-bezier(0.2, 0.7, 0.2, 1)`；按钮/Hover `120ms`；Popover/Sheet/面板 `180ms`；严格尊重 `@media (prefers-reduced-motion: reduce)`。
- **快捷键与焦点边界**：任何视觉重构不得修改 `desktop/renderer/src/lib/shortcutKeys.ts` 快捷键映射、`docs/contracts/review-console.md` 的交互契约（`CLICK_SLOP=4px`、`RULER_H=17px`、`LANE_H=17px`、`duration/69` 聚焦缩放、50 步统一历史），且不劫持文本框内原生编辑键。

---

## 7. 自动化视觉守卫与验收口径

- **无窗口铁律**：验证一律通过 `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` 及 `--screenshot` / `tools/shots/*.mjs` 静默执行，严禁弹出可见应用窗口。
- **双主题实测**：每个重构阶段必须同时产出 Light Mode 与 Pro Dark Mode 截图，通过 `read_file`/`read_image` 人工视觉审阅，并同步通过 `theme-preview.test.mjs`、`style-drift.test.cjs`、`test_big_file_budget.py` 自动化守卫。
