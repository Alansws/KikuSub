# 键盘快捷键、`⌥Q` 往返与模态守卫

> 从 [desktop-lifecycle.md](desktop-lifecycle.md) 拆出（2026-12-11 · Wave 3）。
> 这份管「按下一个键之后发生什么」：注册表、物理键位、MRU 往返、模态层拦截、
> 面板交互。启动 / 日志 / 退出清理仍在那份里。总索引见 [AGENTS.md](../../AGENTS.md)。

**读这份的时机**：改 `lib/shortcutKeys.ts` / `lib/shortcuts.svelte.ts` /
`lib/viewHistory.ts` / `lib/modalGuard.svelte.ts` / `components/ShortcutsDialog.svelte` /
`Sidebar.svelte`，或在 `App.svelte` 的 `onKey` 里加分支之前。

---

- **⌘,（Ctrl+,）** 打开设置。菜单 `设置…` 已绑 accelerator，渲染层 `onKey` 还要再兜一层：
  输入框聚焦时菜单快捷键可能被吃掉，且设置快捷键要在 `typing` early-return **之前**处理。
- **⌘K** 打开「键盘快捷键」面板（`ShortcutsDialog.svelte`，2026-12-11 Wave 3 重做为
  720px 双栏：左侧分组导航 + 实时搜索 + 物理键帽 + 逐条「恢复默认 / 解绑」）；菜单里也有
  「键盘快捷键…」入口。用户自定义优先，不要再把播放 / 删除 / 视图切换写死回菜单 accelerator。
- **绑定存 `localStorage['kikusub.shortcuts.v2']`**（Wave 3 升版）：旧实现 `loadMap()`
  会丢掉空串，于是「解绑」一刷新就复活。v2 允许 `""` = 故意解绑；启动时若没有 v2 才读
  `kikusub.shortcuts.v1` 原样搬过来（**不覆盖用户改过的值**），搬完立刻写回 v2。
- **冲突必须当场说清楚**：录制新组合时如果与另一个动作或固定快捷键重复，消息要显示在
  正在录制的那一行下面（不能只放在面板底部，用户看不到），并保留原键不保存；已保存映射
  里的重复也要在该行标红。旧版 `view.ai=mod+4 / view.export=mod+5` 只在仍是旧默认值
  时迁移到 `⌘4..⌘7`（双引擎复核 / 润色 / 翻译 / 导出）；2026-11 加「断句重排」后再次顺延到
  `⌘4..⌘8`（… / 润色 / 断句重排 / 翻译 / 导出）。两次迁移都只在「仍是旧默认值」时改，用户自定义过的键不覆盖。
- **`⌘5` = 「打开 AI 润色」，落回上次停的子页签**（2026-12-12）。侧栏那一个「AI 润色」入口
  与 `⌘5` 走同一个 `openAiPolish()`：记忆在 `lib/aiTab.ts`（`localStorage['kikusub.aiTab']`，
  纯逻辑可单测），状态在 `lib/aiTab.svelte.ts`。**`⌘6` 仍是显式「重排断句」**（直进并把它记成
  上次那页），主进程菜单里两个 AI 子页也照旧显式。旧的「一律 `setView('polish')`」会把在重排
  断句里改到一半的人扔回初始态（2026-12-12 用户报障）。
- **按钮焦点与输入控件**：`allowOnControls` 只让传输键（←/→、↑/↓、⇧Space）在按钮 / 链接
  焦点上生效；`textarea` / `input`（含 `type=range` 滑杆）/ `select` / `contenteditable`
  永远让位。`onKey` 顶部先 `isComposing || keyCode===229` 早退，日语输入法组合中不抢键。
- **守卫之前先处理的两类键**：`Esc`（逐层关闭浮层）与 `⌘,`（设置）。设置是无遮罩的
  工具窗，弹窗开着时也允许打开；其余按键在浮层期间一律不向下传。
- **方向键不触发网页 history**：核对台的 ←/→、⌘←/⌘→ 显式 `preventDefault()`；主进程菜单
  没有 back/forward accelerator，但仍保留导航守卫。输入控件内的方向键保持原生行为。
- **物理键位是唯一判据**（Wave 3）：`CODE_KEYS` 覆盖 A–Z / 0–9 / 常用标点，`eventKey()`
  先按 `e.code` 再退回 `e.key`。macOS 上 `⌥Q` 的 `e.key` 是 `œ`、`⌥S` 是 `ß`、`⌥D` 是 `∂`，
  只认 `e.key` 会让「用户自定义任意 ⌥+字母」全部失效。`mod`（⌘）与 `ctrl`（⌃）分开，
  `⌃⌘S`（`global.toggleSidebar`）因此能进注册表，`App.svelte` 里不再有这条特判。
- **`⌥Q` = 在最近两页之间往返**（`view.toggleLast`，`scope: 'global'`、`allowInTyping: true`、
  在 `NO_REPEAT_ACTIONS` 里）。口径见 `lib/viewHistory.ts`：栈顶 `mru[0]` 是当前页，
  `⌥Q` **只互换前两位**（不是「历史后退」）；同页自指（已在核对台又按 ⌘3）不改栈；
  冷启动自动跳转传 `recordHistory: false`，不把用户没去过的导入页塞进历史。
- **`setView()` 是切页的唯一入口**：全仓库不许再直写 `app.view = ...`（2026-12-11 已收口
  6 处）。它依次做三件事——同页直接返回 → `leaveView()`（离开 `review` 时 `flushCueDraft()`
  落盘草稿，并把焦点从即将 `display:none` 的输入框里 `blur()` 掉）→ 记录 MRU。
  **漏掉 blur 就是「⌥Q 回核对台后 Space / Q / E / W 全哑」**，这是本功能最容易回归的点。
- **模态层守卫**（`lib/modalGuard.svelte.ts`）：任何盖住整屏的浮层（快捷键面板、风格校准
  四个弹窗、词库收录 / 导入、AI 多轮对话、清理句首语气词、退出清理、任何
  `.ui-sheet-backdrop`）打开时，`App.onKey` 在分发 `resolveShortcut` **之前**整体拦截，
  只放行 Esc 与「再按一次 ⌘K」。旧实现只挡了 `shortcuts.open` 一个，于是弹窗期间按
  `Space / Delete / ⌘1..9` 会改到背景核对台（误删字幕、偷偷切页）。`ExportView` 自己
  挂在 window 上的走带键也要过同一道判定。
  **非模态浮层不算**：「清理标点」是锚定在顶栏的 popover，自己用捕获阶段只拦 Enter；
  词库速查浮层也不挡（用户还要在里面打字）。把它加进守卫等于让 ⌘Z / ⌘1 / Space 集体失效。
- **一键收录**（Wave 3）：`⌘⇧E` 记入风格校准（`openStyleCapture()`）、`⌘⇧D` 收入个人词库
  （`openLexiconCapture()`），都在核对台、都 `allowInTyping`。视图键 `⌘1..⌘9` + `⌘0`
  （风格校准）连续；侧栏与 tooltip 的提示由 `formatCombo(comboOf('view.'+view))` 现算，
  不在 `viewMeta.ts` 里写死字符串。
- **面板分组是 6 组**：页面与导航 / 播放与走带 / 字幕与时间轴编辑 / 核对、标记与收集 /
  查找与批量清理，加只读的「导出页专用」（`EXPORT_SHORTCUTS`）与「系统固定」
  （`FIXED_SHORTCUTS`）。导出页的 `Space / I / O / X / [ / ] / , / .` 只在导出页生效，
  不进可自定义表，但**必须能在面板里查到**。

### 一页速查（不可退让）

| 事实 | 守卫 / 位置 |
| --- | --- |
| 切页只走 `setView()`，全仓库不直写 `app.view` | `lib/store.svelte.ts`；6 处直写已于 2026-12-11 收口 |
| `⌥Q` 只互换最近两页，不后退历史 | `lib/viewHistory.ts`（`toggleLastView`）+ `desktop/test/viewHistory.test.mjs` |
| 同页自指不改 MRU；冷启动跳转 `recordHistory: false` | 同上（坑 4 / 坑 5） |
| `⌥Q` 在输入框里可用，且不留焦点在隐藏视图上 | `leaveView()`：先 `flushCueDraft()` 再 `blur()` |
| 物理键位优先（`⌥Q` 的 `e.key` 是 `œ`） | `CODE_KEYS` + `eventKey()`；`desktop/test/shortcutKeys.test.mjs` 逐键断言 |
| 浮层打开时按键不穿透背景 | `lib/modalGuard.svelte.ts` + `App.onKey` / `ExportView.onKeydown` |
| 绑定存 v2，空串 = 解绑，v1 迁移不覆盖用户自定义 | `lib/shortcuts.svelte.ts::loadMap()` |
| 面板 720px 双栏 + 搜索 + 键帽 + 逐条恢复/解绑 | `components/ShortcutsDialog.svelte` |
| 侧栏提示实时跟键走 | `Sidebar.svelte` 的 `formatCombo(comboOf('view.'+view))` |

验收（无窗口）：`node tools/shots/verify_shortcuts_and_mru.mjs`
（Light / Dark 两张面板截图落在临时目录，用 `read_image` 审阅）。
