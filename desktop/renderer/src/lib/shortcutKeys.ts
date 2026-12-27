/**
 * 快捷键**表与匹配规则**（纯数据 + 纯函数，零 runes）。
 *
 * 2026-11-27 从 `shortcuts.svelte.ts` 拆出：那边有 `$state`，`node --test`
 * 直接 import 会抛 `ReferenceError: $state is not defined`，于是「⌘B 在文本框里
 * 命中哪个动作」这类判定只能靠真界面验证。表和规则搬进本文件后，
 * `desktop/test/shortcutKeys.test.mjs` 可以无窗口断言。
 *
 * `conflictingShortcut` / `savedConflict` / `comboOf` 依赖用户的绑定状态，
 * 仍留在 `shortcuts.svelte.ts`。
 *
 * 2026-12-11（Wave 3）三处结构性升级：
 *
 * 1. **物理键位解析覆盖全键盘**：`CODE_KEYS` 从 9 个键扩到 A–Z / 0–9 / 常用标点。
 *    原因：macOS 上 `⌥` + 字母会产出特殊字符（`⌥Q` → `œ`、`⌥S` → `ß`），
 *    只认 `e.key` 的旧实现让「用户自定义任意 ⌥+字母」全部失效。
 * 2. **区分 `mod`（⌘）与 `ctrl`（⌃）**：`⌃⌘S`（切换侧栏）这类组合必须能进注册表，
 *    不再靠 `App.svelte` 里一行零散特判。
 * 3. **分组从 4 组改成 6 组**（页面与导航 / 播放与走带 / 字幕与时间轴编辑 /
 *    核对、标记与收集 / 查找与批量清理 / 导出页专用），面板才有可导航的结构。
 */

/**
 * 可自定义键盘快捷键。
 *
 * 菜单里的固定 accelerator 不能跟着用户改，所以核对台的播放 / 上下句 / 删除、
 * 视图切换与「查找」都收在渲染层这一张表里。主进程菜单只保留点击动作，不再
 * 抢占这些按键（否则 ⌘1 在润色页里永远先切到「导入」）。
 *
 * 视图快捷键按工作流顺序固定为 ⌘1..⌘9 + ⌘0：
 * 导入 / 转写 / 核对台 / 双引擎复核 / AI 润色（⌘5 锁轴、⌘6 重排）/ 双语翻译 / 导出 /
 * 个人词库 / 风格校准。提示词库不占键；设置另有 macOS 惯例的 ⌘,（见 FIXED_SHORTCUTS）。
 */

export type ShortcutScope = 'global' | 'review' | 'view' | 'find';

/**
 * 视图名。
 *
 * `import type` 在**运行时被完全擦除**（Node 的类型擦除不做模块解析），所以这里
 * 引用 `store.svelte.ts` 的 `View` 不会把 `$state` 拖进 `node --test`；而直接复用
 * 那个联合类型能保证「新增一个页面」时两处不会漂开（2026-11-27 svelte-check 就
 * 抓到过本地写死的副本与 `View` 不兼容）。
 */
export type ShortcutView = import('./store.svelte').View;

export interface ShortcutDef {
  id: string;
  label: string;
  group: string;
  scope: ShortcutScope;
  /** 默认组合；格式见 `comboFromEvent`（mod / ctrl / alt / shift + 键名）。 */
  def: string;
  /** 输入框聚焦时是否仍然生效（视图切换、打开面板等）。 */
  allowInTyping?: boolean;
  /**
   * 按钮 / 链接获得焦点时是否仍然生效。
   *
   * 只对非输入控件放行：`textarea` / `input`（含 range 滑杆）/ `select` /
   * `contenteditable` 永远让位。播放 / 步进这类传输键需要它——用户点过播放按钮后
   * 焦点留在按钮上，方向键不能失效。
   */
  allowOnControls?: boolean;
  /** 同一组合在某个上下文里优先于另一组（保留给将来的多上下文动作）。 */
  note?: string;
}

/**
 * 匹配上下文。`findOpen` 给「查找：上一处 / 下一处」用：这两个动作只在查找栏
 * 打开时存在，避免用户把键设成方向键后，平时在表格/正文里按方向键也被劫走。
 */
export interface ShortcutContext {
  findOpen?: boolean;
}

/** 同一组合被别的动作占用时的描述（`shortcuts.svelte.ts` 里做冲突检查）。 */
export interface ShortcutConflict {
  id: string;
  label: string;
  /** true = 由菜单 / 系统固定占用，不能改。 */
  fixed?: boolean;
  reason?: string;
}

/**
 * 面板里的分组顺序（也是 `SHORTCUT_DEFS` 的阅读顺序）。
 *
 * 第 6 组「导出页专用」与「系统固定」不在 `SHORTCUT_DEFS` 里——它们不可改，
 * 由 `EXPORT_SHORTCUTS` / `FIXED_SHORTCUTS` 只读展示。
 */
export const GROUP_ORDER = [
  '页面与导航',
  '播放与走带',
  '字幕与时间轴编辑',
  '核对、标记与收集',
  '查找与批量清理',
] as const;

export const SHORTCUT_DEFS: ShortcutDef[] = [
  // ---------------------------------------------------------------- 页面与导航
  {
    id: 'view.toggleLast',
    label: '在最近两页之间往返',
    group: '页面与导航',
    scope: 'global',
    def: 'alt+q',
    // 典型用法就是「刚在风格校准页输入完，直接按 ⌥Q 回核对台」，焦点还在文本框里。
    allowInTyping: true,
    note: '⌥Q；只在最近两页之间互换，不会一路后退',
  },
  {
    id: 'shortcuts.open',
    label: '打开键盘快捷键面板',
    group: '页面与导航',
    scope: 'global',
    def: 'mod+k',
    allowInTyping: true,
  },
  {
    id: 'commandPalette.open',
    label: '打开命令面板',
    group: '页面与导航',
    scope: 'global',
    def: 'mod+shift+p',
    allowInTyping: true,
  },
  {
    id: 'global.toggleSidebar',
    label: '折叠 / 展开侧栏',
    group: '页面与导航',
    scope: 'global',
    def: 'ctrl+mod+s',
    // 菜单「显示 → 侧栏」也绑了同一条；这里兜住「输入框聚焦时菜单快捷键被吃掉」。
    allowInTyping: true,
    note: '⌃⌘S；菜单里也有同一条',
  },
  {
    id: 'view.import',
    label: '导入',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+1',
    allowInTyping: true,
  },
  {
    id: 'view.transcribe',
    label: '转写',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+2',
    allowInTyping: true,
  },
  {
    id: 'view.review',
    label: '核对台',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+3',
    allowInTyping: true,
  },
  {
    id: 'view.dual',
    label: '双引擎复核',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+4',
    allowInTyping: true,
  },
  {
    id: 'view.polish',
    label: 'AI 润色 · 锁轴润色',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+5',
    allowInTyping: true,
  },
  {
    id: 'view.reshape',
    label: 'AI 润色 · 重排润色',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+6',
    allowInTyping: true,
  },
  {
    id: 'view.translate',
    label: '双语翻译',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+7',
    allowInTyping: true,
  },
  {
    id: 'view.export',
    label: '导出',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+8',
    allowInTyping: true,
  },
  {
    id: 'view.lexicon',
    label: '个人词库',
    group: '页面与导航',
    scope: 'view',
    def: 'mod+9',
    allowInTyping: true,
  },
  {
    id: 'view.style',
    label: '译制规范',
    group: '页面与导航',
    scope: 'view',
    // ⌘0 让 ⌘1..⌘9 + ⌘0 连续；本应用**没有缩放菜单**（lifecycle §3.7.1），
    // 所以 ⌘0 不会和「实际大小」抢键。保留 view.style ID 以 100% 继承旧自定义绑定。
    def: 'mod+0',
    allowInTyping: true,
    note: '回到上次停的子页签（本片专名 / 译文风格 / 提示词模板）',
  },
  {
    id: 'view.glossary',
    label: '译制规范 · 本片专名',
    group: '页面与导航',
    scope: 'view',
    def: '',
    allowInTyping: true,
  },
  {
    id: 'view.styleDirect',
    label: '译制规范 · 译文风格',
    group: '页面与导航',
    scope: 'view',
    def: '',
    allowInTyping: true,
  },
  {
    id: 'view.prompts',
    label: '译制规范 · 提示词模板',
    group: '页面与导航',
    scope: 'view',
    def: '',
    allowInTyping: true,
  },

  // ---------------------------------------------------------------- 播放与走带
  {
    id: 'review.togglePlay',
    label: '播放 / 暂停',
    group: '播放与走带',
    scope: 'review',
    def: 'space',
  },
  {
    id: 'review.auditionCue',
    label: '试听选中的字幕',
    group: '播放与走带',
    scope: 'review',
    def: 'shift+space',
    allowOnControls: true,
    note: '播到该句终点自动停住',
  },
  {
    id: 'review.stepBack',
    label: '后退 1 帧',
    group: '播放与走带',
    scope: 'review',
    def: 'arrowleft',
    // 方向键不能落到 WebView 的 history 上；App.onKey 还会兜一层 preventDefault。
    allowOnControls: true,
    note: '自动暂停；纯音频 / 未知帧率按 30fps 步进',
  },
  {
    id: 'review.stepForward',
    label: '前进 1 帧',
    group: '播放与走带',
    scope: 'review',
    def: 'arrowright',
    allowOnControls: true,
    note: '自动暂停；纯音频 / 未知帧率按 30fps 步进',
  },
  {
    id: 'review.stepBackSecond',
    label: '后退 1 秒',
    group: '播放与走带',
    scope: 'review',
    def: 'mod+arrowleft',
    allowOnControls: true,
  },
  {
    id: 'review.stepForwardSecond',
    label: '前进 1 秒',
    group: '播放与走带',
    scope: 'review',
    def: 'mod+arrowright',
    allowOnControls: true,
  },
  {
    id: 'review.speedDown',
    label: '降一点倍速并播放',
    group: '播放与走带',
    scope: 'review',
    def: '1',
    note: '0.25×–4×，单步 0.1；⇧ 为 0.5',
  },
  {
    id: 'review.speedDownCoarse',
    label: '粗调降倍速并播放',
    group: '播放与走带',
    scope: 'review',
    def: 'shift+1',
    note: '单次 −0.5',
  },
  {
    id: 'review.speedPause',
    label: '暂停（保留倍速）',
    group: '播放与走带',
    scope: 'review',
    def: '2',
    note: '⇧2 归 1×',
  },
  {
    id: 'review.speedUp',
    label: '升一点倍速并播放',
    group: '播放与走带',
    scope: 'review',
    def: '3',
    note: '0.25×–4×，单步 0.1；⇧ 为 0.5',
  },
  {
    id: 'review.speedUpCoarse',
    label: '粗调升倍速并播放',
    group: '播放与走带',
    scope: 'review',
    def: 'shift+3',
    note: '单次 +0.5',
  },
  {
    id: 'review.speedReset',
    label: '倍速归 1×',
    group: '播放与走带',
    scope: 'review',
    def: 'shift+2',
  },
  {
    id: 'review.toggleFit',
    label: '全片适应 / 回到上次缩放',
    group: '播放与走带',
    scope: 'review',
    def: 'shift+z',
  },
  {
    id: 'review.toggleCondensed',
    label: '浓缩播放开关',
    group: '播放与走带',
    scope: 'review',
    def: 'c',
    allowOnControls: true,
    note: '跳过长静音段；可在快捷键面板自由改键',
  },
  {
    id: 'review.toggleAutoPause',
    label: '单句末停顿开关',
    group: '播放与走带',
    scope: 'review',
    def: '',
    allowOnControls: true,
    note: '播完当前句自动暂停；默认未绑定，可按需自定义',
  },

  // ---------------------------------------------------------------- 字幕与时间轴编辑
  {
    id: 'review.prevCue',
    label: '上一句',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'arrowup',
    allowOnControls: true,
  },
  {
    id: 'review.nextCue',
    label: '下一句',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'arrowdown',
    allowOnControls: true,
  },
  {
    id: 'review.inPoint',
    label: '入点对齐播放头',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'q',
    note: '当前字幕；服务端一步历史，⌘Z 可撤回',
  },
  {
    id: 'review.outPoint',
    label: '出点对齐播放头',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'e',
    note: '当前字幕；服务端一步历史，⌘Z 可撤回',
  },
  {
    id: 'review.rollSeamToPlayhead',
    label: '相邻接缝对齐播放头',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'r',
    note: '相邻两句已连上时，同时把前句出点与后句入点挪到播放头；⌘Z 可撤回',
  },
  {
    id: 'review.splitAtPlayhead',
    label: '在播放头切割当前字幕',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'w',
    note: '复用右键切割；⌘Z 可撤回',
  },
  {
    id: 'review.resplitAtPlayhead',
    label: '在播放头重断为两句',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'shift+w',
    note: '单句（播放头在句内）或 ≥2 条连续字幕（播放头在选区内）可用；⌘Z 可撤回',
  },
  {
    id: 'review.chapterStart',
    label: '章节：把播放头设为起点',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'i',
    note: '先把时刻点设为章末（章节面板「补起点」），再缩放到起点位置',
  },
  {
    id: 'review.chapterEnd',
    label: '章节：把播放头设为终点',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'o',
    note: '先把时刻点设为章首（章节面板「补终点」），再缩放到终点位置',
  },
  {
    id: 'review.addChapterPoint',
    label: '章节：在播放头插时刻点',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'm',
    note: '随时可用（含 I/O 标起止草稿进行中）；不中断当前草稿',
  },
  {
    id: 'review.toggleSnap',
    label: '磁吸吸附开关',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'n',
    note: '拖字幕块时吸附播放头与邻句边缘；偏好持久化',
  },
  {
    id: 'review.deleteCue',
    label: '删除选中的字幕（多选时一起删）',
    group: '字幕与时间轴编辑',
    scope: 'review',
    // 默认仍是 ↩：历史用户与既有回归都按这条肌肉记忆走，Wave 3 **不改默认值**
    // （改了就要写版本迁移去猜每个人的意图，收益远小于风险）。Delete / Backspace
    // 同样能删，见 App.svelte 的物理键兜底。
    def: 'enter',
    note: 'Delete / Backspace 也可删除',
  },
  {
    id: 'review.addCue',
    label: '在播放头添加空字幕',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'mod+enter',
  },
  {
    id: 'review.copyCue',
    label: '复制选中的字幕',
    group: '字幕与时间轴编辑',
    scope: 'review',
    // 不用 ⌘C：主进程编辑菜单的 role:'copy' 会先接走这个键；⌘⇧C 不与任何菜单
    // / 固定快捷键冲突，文本框内仍由原生 ⌘C 处理。
    def: 'mod+shift+c',
    note: '文本 + 时长 + 译文；文本框内仍是系统复制',
  },
  {
    id: 'review.pasteCue',
    label: '粘贴字幕到播放头',
    group: '字幕与时间轴编辑',
    scope: 'review',
    def: 'mod+shift+v',
    note: '新建一条；起点=播放头，不改邻句时间轴',
  },

  // ---------------------------------------------------------------- 核对、标记与收集
  {
    id: 'review.markBookmark',
    label: '标记 / 推进校对断点',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+b',
    // ⌘B 在**纯文本** textarea 里没有原生绑定（本应用没有富文本「加粗」），
    // 所以不跟系统编辑键冲突：允许在 Cue 编辑框里直接标断点，用户改到一半想起
    // 「这句是水位线」时不用先点出去。标记前会先 flush 草稿（见 reviewBookmark）。
    allowInTyping: true,
    note: '记在当前句入点；已在这一句时推进到下一句，⌘Z 可撤回',
  },
  {
    id: 'review.advanceBookmark',
    label: '推进校对断点到下一句',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+alt+b',
    // ⇧⌘B 已经占作「跳回」，所以推进单独给 ⌥⌘B：一次严格 +1，与光标位置无关。
    allowInTyping: true,
    note: '断点往后挪一句，跨空隙也稳定；⌘Z 可撤回',
  },
  {
    id: 'review.gotoBookmark',
    label: '跳回校对断点',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+shift+b',
    // ⇧⌘B 在纯文本 textarea 里同样没有原生绑定（不存在「反向加粗」这种动作）。
    allowInTyping: true,
    note: '不管播放头被拖到哪里，一键回到上次精校的位置',
  },
  {
    id: 'review.toggleFlag',
    label: '标记 / 取消疑难句',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+alt+u',
    // 疑难标记是人工回顾状态，与「打勾已核」无关。⌥ 前缀避免和 ⌘U（下划线）冲突；
    // 在文本框里也放行：改到一半顺手标一句是主要用法（不会打断文字输入）。
    allowInTyping: true,
    note: '把当前句标为「待回听 / 低把握」，再按取消；⌘Z 可撤回',
  },
  {
    id: 'review.nextFlag',
    label: '下一条疑难句',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+alt+arrowdown',
    allowOnControls: true,
    note: '在标记过的句子之间环形跳转',
  },
  {
    id: 'review.prevFlag',
    label: '上一条疑难句',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+alt+arrowup',
    allowOnControls: true,
    note: '在标记过的句子之间环形跳转',
  },
  {
    id: 'review.toggleQa',
    label: '打开 / 收起质检面板',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+shift+k',
  },
  {
    id: 'review.lexicon',
    label: '个人词库速查',
    group: '核对、标记与收集',
    scope: 'global',
    // ⌘⇧Y 在 macOS 上没有系统级语义，且与 ⌘⇧J（清理句首语气词）同一排。
    // 从任意页面都能弹出：用户是「隐约记得那个音」，不该先逼他切到核对台。
    // 它**不切页、不动当前句**——那正是它与收录面板的分工。
    def: 'mod+shift+y',
    allowInTyping: true,
  },
  {
    id: 'review.captureStyle',
    label: '把当前句记入风格样本',
    group: '核对、标记与收集',
    scope: 'review',
    // 与「记入风格校准」按钮同一个入口（lib/styleMemory.svelte.ts::openStyleCapture）。
    // ⌘⇧E 不撞菜单的 ⌘E（导出…），⌥ 系列留给用户自定义。
    def: 'mod+shift+e',
    allowInTyping: true,
    note: 'AI 初译 vs 你的终稿；没有初译时把当前译文当反例',
  },
  {
    id: 'review.captureLexicon',
    label: '把当前句 / 选词收入个人词库',
    group: '核对、标记与收集',
    scope: 'review',
    def: 'mod+shift+d',
    allowInTyping: true,
    note: '预填当前句与最近一次选区',
  },

  // ---------------------------------------------------------------- 查找与批量清理
  {
    id: 'review.find',
    label: '查找与替换',
    group: '查找与批量清理',
    // 从任意页面按 ⌘F 都应切到核对台并打开查找栏
    scope: 'global',
    def: 'mod+f',
    allowInTyping: true,
  },
  {
    id: 'review.findPrev',
    label: '查找：上一处',
    group: '查找与批量清理',
    scope: 'find',
    def: 'mod+shift+g',
    note: '查找栏打开时生效',
  },
  {
    id: 'review.findNext',
    label: '查找：下一处',
    group: '查找与批量清理',
    scope: 'find',
    def: 'mod+g',
    note: '查找栏打开时生效',
  },
  {
    id: 'review.cleanPunct',
    label: '清理标点',
    group: '查找与批量清理',
    // 从任意页面按 ⌘⇧L 都应切到核对台并展开清理浮层（⌘K 是快捷键面板，不能占）
    scope: 'global',
    def: 'mod+shift+l',
    allowInTyping: true,
  },
  {
    id: 'review.cleanFillers',
    label: '清理句首语气词',
    group: '查找与批量清理',
    // 与 ⌘⇧L（清理标点）相邻好记；同样从任意页面直接切到核对台并展开面板。
    // ⌘⇧J 在 macOS 上没有系统级语义（不像 ⌘⇧P 会被打印面板抢走）。
    scope: 'global',
    def: 'mod+shift+j',
    allowInTyping: true,
  },
];

/**
 * 由 macOS 菜单 / 系统占用的固定组合，不允许在快捷键面板里改成它们。
 *
 * 之前这些组合不在检查范围内：用户把「播放」改成 ⌘Q 也能保存，按下去却
 * 直接退出应用。现在录制时就会提示「与『退出 KikuSub』快捷键重复」。
 */
export interface FixedShortcut {
  id: string;
  label: string;
  combo: string;
  /** 为什么不能改（菜单 / 系统 / 文本编辑）。 */
  reason: string;
}

export const FIXED_SHORTCUTS: FixedShortcut[] = [
  { id: 'system.settings', label: '设置', combo: 'mod+,', reason: 'macOS 菜单' },
  { id: 'system.open', label: '打开…', combo: 'mod+o', reason: '文件菜单' },
  { id: 'system.export', label: '导出…', combo: 'mod+e', reason: '文件菜单' },
  { id: 'system.saveDraft', label: '暂存工作草稿', combo: 'mod+s', reason: '文件菜单' },
  { id: 'system.undo', label: '撤回', combo: 'mod+z', reason: '编辑菜单' },
  { id: 'system.redo', label: '重做', combo: 'mod+shift+z', reason: '编辑菜单' },
  { id: 'system.inspector', label: '切换检查器', combo: 'mod+alt+i', reason: '显示菜单' },
  { id: 'system.theme', label: '切换外观', combo: 'mod+shift+a', reason: '显示菜单' },
  { id: 'system.quit', label: '退出 KikuSub', combo: 'mod+q', reason: '系统' },
  { id: 'system.close', label: '关闭窗口', combo: 'mod+w', reason: '系统' },
  { id: 'system.minimize', label: '最小化', combo: 'mod+m', reason: '系统' },
  { id: 'system.hide', label: '隐藏 KikuSub', combo: 'mod+h', reason: '系统' },
  { id: 'system.cut', label: '剪切', combo: 'mod+x', reason: '文本编辑' },
  { id: 'system.copy', label: '拷贝', combo: 'mod+c', reason: '文本编辑' },
  { id: 'system.paste', label: '粘贴', combo: 'mod+v', reason: '文本编辑' },
  { id: 'system.selectAll', label: '全选', combo: 'mod+a', reason: '文本编辑' },
];

/**
 * 导出页专属键（2026-12-11 · Wave 3）。
 *
 * 这些键由 `ExportView.svelte` 自己的 keydown 处理（只在导出页生效、不抢别的页），
 * 所以不进可自定义表——但用户**必须能在面板里查到**，否则「导出页按 I/O 打点」
 * 只能靠口口相传。面板里只读展示。
 */
export const EXPORT_SHORTCUTS: FixedShortcut[] = [
  { id: 'export.play', label: '播放 / 暂停', combo: 'space', reason: '导出页走带' },
  { id: 'export.markIn', label: '把入点设在播放头', combo: 'i', reason: '导出页裁切' },
  { id: 'export.markOut', label: '把出点设在播放头', combo: 'o', reason: '导出页裁切' },
  { id: 'export.clearScope', label: '清除裁切范围（导全片）', combo: 'x', reason: '导出页裁切' },
  { id: 'export.seekIn', label: '跳到入点', combo: '[', reason: '导出页裁切' },
  { id: 'export.seekOut', label: '跳到出点', combo: ']', reason: '导出页裁切' },
  { id: 'export.prevFrame', label: '后退 1 帧', combo: ',', reason: '导出页走带' },
  { id: 'export.nextFrame', label: '前进 1 帧', combo: '.', reason: '导出页走带' },
];

export function normalizeKey(key: string): string {
  if (key === ' ' || key === 'Spacebar') return 'space';
  if (key === 'Esc') return 'escape';
  if (key === 'Up') return 'arrowup';
  if (key === 'Down') return 'arrowdown';
  if (key === 'Left') return 'arrowleft';
  if (key === 'Right') return 'arrowright';
  if (key === 'Del') return 'delete';
  if (key.length === 1) return key.toLowerCase();
  return key.toLowerCase();
}

const LETTERS = 'abcdefghijklmnopqrstuvwxyz'.split('');
const DIGITS = '0123456789'.split('');

/**
 * 物理键 → 组合里的键名。
 *
 * 为什么不能只用 `e.key`：macOS 的 `⌥Q` 会变成 `œ`、`⌥S` 会变成 `ß`，JIS / AZERTY
 * 布局下字母与括号也不在 US 键位上的字符位置。这里按 `e.code` 兜底，保证
 * 「同一个物理键」在录制与匹配时一致。文本框内仍然让位，所以不影响正常输入。
 *
 * 2026-12-11：从 9 个键扩到 **全字母 + 全数字 + 常用标点**。旧表只写了
 * Q/E/W/1/2/3/括号，用户把动作改到 `⌥S` / `⌥D` / `⌥R` 时录制能过、按下却永远
 * 不匹配（`e.key` 是 `ß` / `∂` / `®`）——这是 Wave 3 要根治的系统性缺陷之一。
 */
export const CODE_KEYS: Record<string, string> = {
  Space: 'space',
  Backquote: '`',
  Minus: '-',
  Equal: '=',
  BracketLeft: '[',
  BracketRight: ']',
  Backslash: '\\',
  Semicolon: ';',
  Quote: "'",
  Comma: ',',
  Period: '.',
  Slash: '/',
  ...Object.fromEntries(LETTERS.map((ch) => [`Key${ch.toUpperCase()}`, ch])),
  ...Object.fromEntries(DIGITS.map((ch) => [`Digit${ch}`, ch])),
};

export function eventKey(e: KeyboardEvent): string {
  return CODE_KEYS[e.code] ?? normalizeKey(e.key);
}

/**
 * 是否 macOS 键位（⌘ 才是 `mod`）。
 *
 * 在 `node --test` 里没有 `navigator`（Node 20 只有 userAgent），此时按
 * 「`ctrl` 或 `meta` 都算 mod」的旧口径走——测试里两条路径的断言一致，
 * 不会因为平台判断漂移。Electron 渲染层里恒为真。
 */
export const IS_MAC: boolean =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad/i.test(String(navigator.platform ?? ''));

interface ParsedCombo {
  mod: boolean;
  ctrl: boolean;
  alt: boolean;
  shift: boolean;
  key: string;
}

export function parseCombo(combo: string): ParsedCombo {
  const parts = String(combo || '').toLowerCase().split('+');
  const key = parts.pop() || '';
  return {
    mod: parts.includes('mod'),
    ctrl: parts.includes('ctrl'),
    alt: parts.includes('alt'),
    shift: parts.includes('shift'),
    key: normalizeKey(key),
  };
}

/**
 * 把组合写成固定顺序（mod → ctrl → alt → shift → key），用于比较是否重复。
 *
 * 顺序固定是冲突检测的前提：`⌃⌘S` 与 `⌘⌃S` 必须判成同一个组合。
 */
export function canonicalCombo(combo: string): string {
  const parsed = parseCombo(combo);
  if (!parsed.key) return '';
  const parts: string[] = [];
  if (parsed.mod) parts.push('mod');
  if (parsed.ctrl) parts.push('ctrl');
  if (parsed.alt) parts.push('alt');
  if (parsed.shift) parts.push('shift');
  parts.push(parsed.key);
  return parts.join('+');
}

export function comboFromEvent(e: KeyboardEvent, isMac: boolean = IS_MAC): string | null {
  const key = eventKey(e);
  if (['meta', 'control', 'alt', 'shift'].includes(key)) return null;
  // Escape 保留给「取消 / 关闭」，不作为可绑定键
  if (key === 'escape') return null;
  const mod = isMac ? e.metaKey : e.metaKey || e.ctrlKey;
  const ctrl = isMac ? e.ctrlKey : false;
  const parts: string[] = [];
  if (mod) parts.push('mod');
  if (ctrl) parts.push('ctrl');
  if (e.altKey) parts.push('alt');
  if (e.shiftKey) parts.push('shift');
  parts.push(key);
  return parts.join('+');
}

export function comboMatches(e: KeyboardEvent, combo: string, isMac: boolean = IS_MAC): boolean {
  const parsed = parseCombo(combo);
  if (!parsed.key) return false;
  const hasMod = isMac ? e.metaKey : e.metaKey || e.ctrlKey;
  const hasCtrl = isMac ? e.ctrlKey : false;
  if (parsed.mod !== hasMod) return false;
  if (parsed.ctrl !== hasCtrl) return false;
  if (parsed.alt !== Boolean(e.altKey)) return false;
  if (parsed.shift !== Boolean(e.shiftKey)) return false;
  return eventKey(e) === parsed.key;
}

/**
 * 两个作用域的按键会不会互相抢。
 *
 * 旧实现只按「组合字符串相同」判冲突，于是「核对台按 ⌘G 下一处」和
 * 「查找栏按 ⌘G」会被判成重复，用户改键时看到一堆假警告。真正会互相抢的只有：
 *
 * - 同作用域（review ↔ review）；
 * - 任一方是 `global`（全局动作在任何页面都能按下）；
 * - `find` 与 `global`（查找栏里 global 也让位，见 `resolveShortcut`）；
 * - `view` 与 `global`。
 *
 * `review` 与 `view` **不冲突**：核对台专属键在别的页面根本不参与匹配。
 */
export function scopesOverlap(a: ShortcutScope, b: ShortcutScope): boolean {
  if (a === b) return true;
  if (a === 'global' || b === 'global') return true;
  return false;
}

const KEY_LABEL: Record<string, string> = {
  space: 'Space',
  enter: '↩',
  escape: 'Esc',
  arrowup: '↑',
  arrowdown: '↓',
  arrowleft: '←',
  arrowright: '→',
  backspace: '⌫',
  delete: '⌦',
  tab: 'Tab',
};

/**
 * 修饰键的显示顺序：**⌃⌥⇧⌘**（macOS HIG 的写法）。
 *
 * 与 `canonicalCombo` 的比较顺序（mod→ctrl→alt→shift）刻意不同：比较要稳定，
 * 显示要符合用户读键帽的习惯——`⌃⌘S` 写成 `⌘⌃S` 会让人以为按反了。
 */
const MOD_LABEL: Record<'mod' | 'ctrl' | 'alt' | 'shift', string> = {
  mod: '⌘',
  ctrl: '⌃',
  alt: '⌥',
  shift: '⇧',
};

const DISPLAY_ORDER: Array<'ctrl' | 'alt' | 'shift' | 'mod'> = ['ctrl', 'alt', 'shift', 'mod'];

/**
 * 组合 → 键帽数组，如 `alt+q` → `['⌥', 'Q']`。
 *
 * 面板按这个逐枚渲染 `<kbd>`：一个「⌥Q」灰块读不出是两个键，物理键帽才对得上
 * 手指的动作。
 */
export function comboToKeys(combo: string): string[] {
  const parsed = parseCombo(combo);
  if (!parsed.key) return [];
  const keys = DISPLAY_ORDER.filter((mod) => parsed[mod]).map((mod) => MOD_LABEL[mod]);
  keys.push(KEY_LABEL[parsed.key] ?? parsed.key.toUpperCase());
  return keys;
}

export function formatCombo(combo: string): string {
  const keys = comboToKeys(combo);
  return keys.length ? keys.join('') : '—';
}

/**
 * 搜索匹配（面板顶部的实时搜索框）。
 *
 * 支持三种输入：功能名 / 说明的中文子串、组合符号（`⌥Q`、`⌘B`）、以及
 * 英文键名（`alt+q`、`mod+b`）。符号匹配先把 `⌘⌃⌥⇧` 换成规范前缀再比，
 * 这样用户敲 `⌥q`（大小写、空格都随意）也能命中。
 */
export function shortcutMatchesQuery(
  query: string,
  fields: { label: string; note?: string; combo: string },
): boolean {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return true;
  const label = fields.label.toLowerCase();
  const note = String(fields.note ?? '').toLowerCase();
  if (label.includes(q) || note.includes(q)) return true;
  const canonical = canonicalCombo(fields.combo);
  const symbolic = formatCombo(fields.combo).toLowerCase();
  const normalizedQuery = q
    .replace(/command|cmd/g, '⌘')
    .replace(/option|opt/g, '⌥')
    .replace(/shift/g, '⇧')
    .replace(/control|ctrl/g, '⌃')
    .replace(/\s+/g, '');
  if (symbolic.includes(normalizedQuery)) return true;
  return canonical.includes(normalizedQuery);
}
