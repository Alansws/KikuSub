/**
 * 快捷键**表与匹配规则**（纯数据 + 纯函数，零 runes）。
 *
 * 2026-11-27 从 `shortcuts.svelte.ts` 拆出：那边有 `$state`，`node --test`
 * 直接 import 会抛 `ReferenceError: $state is not defined`，于是「⌘B 在文本框里
 * 命中哪个动作」这类判定只能靠真界面验证。表和规则搬进本文件后，
 * `desktop/test/shortcuts.test.mjs` 可以无窗口断言。
 *
 * `conflictingShortcut` / `savedConflict` / `comboOf` 依赖用户的绑定状态，
 * 仍留在 `shortcuts.svelte.ts`。
 */

/**
 * 可自定义键盘快捷键。
 *
 * 菜单里的固定 accelerator 不能跟着用户改，所以核对台的播放 / 上下句 / 删除、
 * 视图切换与「查找」都收在渲染层这一张表里。主进程菜单只保留点击动作，不再
 * 抢占这些按键（否则 ⌘1 在润色页里永远先切到「导入」）。
 *
 * 视图快捷键按工作流顺序固定为 ⌘1..⌘8，个人词库另占 ⌘9：
 * 导入 / 转写 / 核对台 / 双引擎复核 / AI 润色（⌘5 锁轴、⌘6 重排）/ 双语翻译 / 导出 / 个人词库。
 * 提示词库不占键；风格校准与设置由侧栏进入（设置另有 macOS 惯例的 ⌘,，见下方 FIXED_SHORTCUTS）。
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
  /** 默认组合；格式见 `comboFromEvent`（mod / alt / shift + 键名）。 */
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

export const SHORTCUT_DEFS: ShortcutDef[] = [
  {
    id: 'shortcuts.open',
    label: '打开键盘快捷键面板',
    group: '全局',
    scope: 'global',
    def: 'mod+k',
    allowInTyping: true,
  },
  {
    id: 'review.togglePlay',
    label: '播放 / 暂停',
    group: '核对台',
    scope: 'review',
    def: 'space',
  },
  {
    id: 'review.prevCue',
    label: '上一句',
    group: '核对台',
    scope: 'review',
    def: 'arrowup',
    allowOnControls: true,
  },
  {
    id: 'review.nextCue',
    label: '下一句',
    group: '核对台',
    scope: 'review',
    def: 'arrowdown',
    allowOnControls: true,
  },
  {
    id: 'review.stepBack',
    label: '后退 1 帧',
    group: '核对台',
    scope: 'review',
    def: 'arrowleft',
    // 方向键不能落到 WebView 的 history 上；App.onKey 还会兜一层 preventDefault。
    allowOnControls: true,
    note: '自动暂停；纯音频 / 未知帧率按 30fps 步进',
  },
  {
    id: 'review.stepForward',
    label: '前进 1 帧',
    group: '核对台',
    scope: 'review',
    def: 'arrowright',
    allowOnControls: true,
    note: '自动暂停；纯音频 / 未知帧率按 30fps 步进',
  },
  {
    id: 'review.stepBackSecond',
    label: '后退 1 秒',
    group: '核对台',
    scope: 'review',
    def: 'mod+arrowleft',
    allowOnControls: true,
  },
  {
    id: 'review.stepForwardSecond',
    label: '前进 1 秒',
    group: '核对台',
    scope: 'review',
    def: 'mod+arrowright',
    allowOnControls: true,
  },
  {
    id: 'review.inPoint',
    label: '入点对齐播放头',
    group: '核对台',
    scope: 'review',
    def: 'q',
    note: '当前字幕；服务端一步历史，⌘Z 可撤回',
  },
  {
    id: 'review.outPoint',
    label: '出点对齐播放头',
    group: '核对台',
    scope: 'review',
    def: 'e',
    note: '当前字幕；服务端一步历史，⌘Z 可撤回',
  },
  {
    id: 'review.chapterStart',
    label: '章节：把播放头设为起点',
    group: '核对台',
    scope: 'review',
    def: 'i',
    note: '先把时刻点设为章末（章节面板「补起点」），再缩放到起点位置',
  },
  {
    id: 'review.chapterEnd',
    label: '章节：把播放头设为终点',
    group: '核对台',
    scope: 'review',
    def: 'o',
    note: '先把时刻点设为章首（章节面板「补终点」），再缩放到终点位置',
  },
  {
    id: 'review.splitAtPlayhead',
    label: '在播放头切割当前字幕',
    group: '核对台',
    scope: 'review',
    def: 'w',
    note: '复用右键切割；⌘Z 可撤回',
  },
  {
    id: 'review.auditionCue',
    label: '试听选中的字幕',
    group: '核对台',
    scope: 'review',
    def: 'shift+space',
    allowOnControls: true,
    note: '播到该句终点自动停住',
  },
  {
    id: 'review.toggleSnap',
    label: '磁吸吸附开关',
    group: '核对台',
    scope: 'review',
    def: 'n',
    note: '拖字幕块时吸附播放头与邻句边缘；偏好持久化',
  },
  {
    id: 'review.toggleFit',
    label: '全片适应 / 回到上次缩放',
    group: '核对台',
    scope: 'review',
    def: 'shift+z',
  },
  {
    id: 'review.speedDown',
    label: '降一点倍速并播放',
    group: '核对台',
    scope: 'review',
    def: '1',
    note: '0.25×–4×，单步 0.1；⇧ 为 0.5',
  },
  {
    id: 'review.speedDownCoarse',
    label: '粗调降倍速并播放',
    group: '核对台',
    scope: 'review',
    def: 'shift+1',
    note: '单次 −0.5',
  },
  {
    id: 'review.speedPause',
    label: '暂停（保留倍速）',
    group: '核对台',
    scope: 'review',
    def: '2',
    note: '⇧2 归 1×',
  },
  {
    id: 'review.speedUp',
    label: '升一点倍速并播放',
    group: '核对台',
    scope: 'review',
    def: '3',
    note: '0.25×–4×，单步 0.1；⇧ 为 0.5',
  },
  {
    id: 'review.speedUpCoarse',
    label: '粗调升倍速并播放',
    group: '核对台',
    scope: 'review',
    def: 'shift+3',
    note: '单次 +0.5',
  },
  {
    id: 'review.speedReset',
    label: '倍速归 1×',
    group: '核对台',
    scope: 'review',
    def: 'shift+2',
  },
  {
    id: 'review.deleteCue',
    label: '删除选中的字幕（多选时一起删）',
    group: '核对台',
    scope: 'review',
    def: 'enter',
    note: 'Delete / Backspace 也可删除',
  },
  {
    id: 'review.addCue',
    label: '在播放头添加空字幕',
    group: '核对台',
    scope: 'review',
    def: 'mod+enter',
  },
  {
    id: 'review.copyCue',
    label: '复制选中的字幕',
    group: '核对台',
    scope: 'review',
    // 不用 ⌘C：主进程编辑菜单的 role:'copy' 会先接走这个键；⌘⇧C 不与任何菜单
    // / 固定快捷键冲突，文本框内仍由原生 ⌘C 处理。
    def: 'mod+shift+c',
    note: '文本 + 时长 + 译文；文本框内仍是系统复制',
  },
  {
    id: 'review.pasteCue',
    label: '粘贴字幕到播放头',
    group: '核对台',
    scope: 'review',
    def: 'mod+shift+v',
    note: '新建一条；起点=播放头，不改邻句时间轴',
  },
  {
    id: 'review.toggleFlag',
    label: '标记 / 取消疑难句',
    group: '核对台',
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
    group: '核对台',
    scope: 'review',
    def: 'mod+alt+arrowdown',
    allowOnControls: true,
    note: '在标记过的句子之间环形跳转',
  },
  {
    id: 'review.prevFlag',
    label: '上一条疑难句',
    group: '核对台',
    scope: 'review',
    def: 'mod+alt+arrowup',
    allowOnControls: true,
    note: '在标记过的句子之间环形跳转',
  },
  {
    id: 'review.find',
    label: '查找与替换',
    group: '核对台',
    // 从任意页面按 ⌘F 都应切到核对台并打开查找栏
    scope: 'global',
    def: 'mod+f',
    allowInTyping: true,
  },
  {
    id: 'review.cleanPunct',
    label: '清理标点',
    group: '核对台',
    // 从任意页面按 ⌘⇧L 都应切到核对台并展开清理浮层（⌘K 是快捷键面板，不能占）
    scope: 'global',
    def: 'mod+shift+l',
    allowInTyping: true,
  },
  {
    id: 'review.cleanFillers',
    label: '清理句首语气词',
    group: '核对台',
    // 与 ⌘⇧L（清理标点）相邻好记；同样从任意页面直接切到核对台并展开面板。
    // ⌘⇧J 在 macOS 上没有系统级语义（不像 ⌘⇧P 会被打印面板抢走）。
    scope: 'global',
    def: 'mod+shift+j',
    allowInTyping: true,
  },
  {
    id: 'review.lexicon',
    label: '个人词库速查',
    group: '核对台',
    // ⌘⇧Y 在 macOS 上没有系统级语义，且与 ⌘⇧J（清理句首语气词）同一排。
    // 从任意页面都能弹出：用户是「隐约记得那个音」，不该先逼他切到核对台。
    // 它**不切页、不动当前句**——那正是它与收录面板的分工。
    scope: 'global',
    def: 'mod+shift+y',
    allowInTyping: true,
  },
  {
    id: 'review.findPrev',
    label: '查找：上一处',
    group: '查找',
    scope: 'find',
    def: 'mod+shift+g',
    note: '查找栏打开时生效',
  },
  {
    id: 'review.findNext',
    label: '查找：下一处',
    group: '查找',
    scope: 'find',
    def: 'mod+g',
    note: '查找栏打开时生效',
  },
  {
    id: 'review.markBookmark',
    label: '标记 / 推进校对断点',
    group: '核对台',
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
    group: '核对台',
    scope: 'review',
    def: 'mod+alt+b',
    // ⇧⌘B 已经占作「跳回」，所以推进单独给 ⌥⌘B：一次严格 +1，与光标位置无关。
    allowInTyping: true,
    note: '断点往后挪一句，跨空隙也稳定；⌘Z 可撤回',
  },
  {
    id: 'review.gotoBookmark',
    label: '跳回校对断点',
    group: '核对台',
    scope: 'review',
    def: 'mod+shift+b',
    // ⇧⌘B 在纯文本 textarea 里同样没有原生绑定（不存在「反向加粗」这种动作）。
    allowInTyping: true,
    note: '不管播放头被拖到哪里，一键回到上次精校的位置',
  },
  {
    id: 'review.toggleQa',
    label: '打开 / 收起质检面板',
    group: '核对台',
    scope: 'review',
    def: 'mod+shift+k',
  },
  {
    id: 'view.import',
    label: '导入',
    group: '视图',
    scope: 'view',
    def: 'mod+1',
    allowInTyping: true,
  },
  {
    id: 'view.transcribe',
    label: '转写',
    group: '视图',
    scope: 'view',
    def: 'mod+2',
    allowInTyping: true,
  },
  {
    id: 'view.review',
    label: '核对台',
    group: '视图',
    scope: 'view',
    def: 'mod+3',
    allowInTyping: true,
  },
  {
    id: 'view.dual',
    label: '双引擎复核',
    group: '视图',
    scope: 'view',
    def: 'mod+4',
    allowInTyping: true,
  },
  {
    id: 'view.polish',
    label: 'AI 润色 · 仅改文字',
    group: '视图',
    scope: 'view',
    def: 'mod+5',
    allowInTyping: true,
  },
  {
    id: 'view.reshape',
    label: 'AI 润色 · 重排断句',
    group: '视图',
    scope: 'view',
    def: 'mod+6',
    allowInTyping: true,
  },
  {
    id: 'view.translate',
    label: '双语翻译',
    group: '视图',
    scope: 'view',
    def: 'mod+7',
    allowInTyping: true,
  },
  {
    id: 'view.lexicon',
    label: '个人词库',
    group: '视图',
    scope: 'view',
    def: 'mod+9',
    allowInTyping: true,
  },
  {
    id: 'view.export',
    label: '导出',
    group: '视图',
    scope: 'view',
    def: 'mod+8',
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

/**
 * 物理键 → 组合里的键名。
 *
 * 为什么不能只用 `e.key`：macOS 的 `⌥[` 会变成 `“`，JIS / AZERTY 布局下 Q/E/W 与
 * 括号也不是 US 键位上的字符。这里按 `e.code` 兜底，保证「同一个物理键」在录制与
 * 匹配时一致。文本框内仍然让位，所以不会影响正常输入。
 */
export const CODE_KEYS: Record<string, string> = {
  BracketLeft: '[',
  BracketRight: ']',
  Backslash: '\\',
  KeyQ: 'q',
  KeyE: 'e',
  KeyW: 'w',
  Digit1: '1',
  Digit2: '2',
  Digit3: '3',
};

export function eventKey(e: KeyboardEvent): string {
  return CODE_KEYS[e.code] ?? normalizeKey(e.key);
}

interface ParsedCombo {
  mod: boolean;
  alt: boolean;
  shift: boolean;
  key: string;
}

export function parseCombo(combo: string): ParsedCombo {
  const parts = String(combo || '').toLowerCase().split('+');
  const key = parts.pop() || '';
  return {
    mod: parts.includes('mod'),
    alt: parts.includes('alt'),
    shift: parts.includes('shift'),
    key: normalizeKey(key),
  };
}

/** 把组合写成固定顺序（mod → alt → shift → key），用于比较是否重复。 */
export function canonicalCombo(combo: string): string {
  const parsed = parseCombo(combo);
  if (!parsed.key) return '';
  const parts: string[] = [];
  if (parsed.mod) parts.push('mod');
  if (parsed.alt) parts.push('alt');
  if (parsed.shift) parts.push('shift');
  parts.push(parsed.key);
  return parts.join('+');
}

export function comboFromEvent(e: KeyboardEvent): string | null {
  const key = eventKey(e);
  if (['meta', 'control', 'alt', 'shift'].includes(key)) return null;
  // Escape 保留给「取消 / 关闭」，不作为可绑定键
  if (key === 'escape') return null;
  const parts: string[] = [];
  if (e.metaKey || e.ctrlKey) parts.push('mod');
  if (e.altKey) parts.push('alt');
  if (e.shiftKey) parts.push('shift');
  parts.push(key);
  return parts.join('+');
}

export function comboMatches(e: KeyboardEvent, combo: string): boolean {
  const parsed = parseCombo(combo);
  if (!parsed.key) return false;
  if (parsed.mod !== Boolean(e.metaKey || e.ctrlKey)) return false;
  if (parsed.alt !== Boolean(e.altKey)) return false;
  if (parsed.shift !== Boolean(e.shiftKey)) return false;
  return eventKey(e) === parsed.key;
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

export function formatCombo(combo: string): string {
  const parsed = parseCombo(combo);
  if (!parsed.key) return '—';
  let out = '';
  if (parsed.mod) out += '⌘';
  if (parsed.alt) out += '⌥';
  if (parsed.shift) out += '⇧';
  const label = KEY_LABEL[parsed.key] ?? parsed.key.toUpperCase();
  return out + label;
}
