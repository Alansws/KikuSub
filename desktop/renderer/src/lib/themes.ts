/**
 * 外观注册表（Cue Script）。
 *
 * 两件事被拆开了（2026-11-25 用户拍板）：
 *
 * 1. **外观偏好** `auto | light | dark` —— `auto` 跟随系统，是默认。
 *    解析后的结果才是 `data-theme` 的取值，只有 `light` / `dark` 两个。
 * 2. **字幕字体** `sans | mincho` —— 与明暗正交的阅读偏好，只换 `--font-cue`。
 *
 * 「明朝墨」不再是第三套配色：它曾经是 `data-theme='mincho'`，既有自己的
 * 色板又有自己的字体，结果「想用明朝字幕」被迫连整套配色一起换。现在分开，
 * 一个偏好只回答一个问题。
 *
 * 组件一律不写主题分支：`data-theme` 由 store 解析后写到 `<html>`，
 * 色板在 app.css，这里只放「有哪些值、叫什么、缩略图长什么样」。
 */

/** 解析后的外观：只可能是这两个值，写进 `html[data-theme]`。 */
export type ThemeId = 'light' | 'dark';
/** 用户的偏好；`auto` 跟随系统。 */
export type AppearanceId = 'auto' | ThemeId;
/** 字幕字体偏好，写进 `html[data-cue-font]`。 */
export type CueFontId = 'sans' | 'mincho';

/**
 * 皮肤色板，写进 `html[data-palette]`。
 *
 * 与 `data-theme` 正交：色板只回答"用哪个色相"，明暗仍由 `data-theme` 回答。
 * 默认 `cobalt` 提供 H255，不加任何覆写块；其余色板只覆写 `--hue`。
 * 全量 OKLCH 色阶只有 app.css 一份真源，这里只记录缩略图的解析后 hex。
 */
export type PaletteId =
  | 'cobalt'
  | 'rose-pine'
  | 'everforest'
  | 'cinema-amber';

/** 系统外观（`prefers-color-scheme`）的取值。 */
export type SystemScheme = ThemeId;

export interface AppearanceOption {
  id: AppearanceId;
  name: string;
  note: string;
}

export const APPEARANCES: AppearanceOption[] = [
  {
    id: 'auto',
    name: '跟随系统',
    note: '白天日间校样，入夜自动切夜间配音间；一般不用动它',
  },
  { id: 'light', name: '日间校样', note: '浅灰/微调纸面 · 墨 · 强调色，适合白天与交付前通读' },
  { id: 'dark', name: '夜间配音', note: '纯中性深炭黑 · 下沉暗槽 · 画面是唯一亮面' },
];

export interface CueFontOption {
  id: CueFontId;
  name: string;
  note: string;
}

export const CUE_FONTS: CueFontOption[] = [
  { id: 'sans', name: '黑体', note: '系统黑体（Hiragino Sans）；长时间扫读更稳，是默认' },
  { id: 'mincho', name: '明朝', note: 'Hiragino Mincho；字幕的「书」感更强，适合通读' },
];

export function isThemeId(value: unknown): value is ThemeId {
  return value === 'light' || value === 'dark';
}

export function isAppearanceId(value: unknown): value is AppearanceId {
  return value === 'auto' || isThemeId(value);
}

export function isCueFontId(value: unknown): value is CueFontId {
  return value === 'sans' || value === 'mincho';
}

export function isPaletteId(value: unknown): value is PaletteId {
  return PALETTES.some((palette) => palette.id === value);
}

export const DEFAULT_PALETTE: PaletteId = 'cobalt';

/** 偏好 × 系统外观 → `data-theme`。 */
export function resolveTheme(appearance: AppearanceId, system: SystemScheme): ThemeId {
  return appearance === 'auto' ? system : appearance;
}

export const appearanceName = (id: AppearanceId): string =>
  APPEARANCES.find((item) => item.id === id)?.name ?? id;

export const cueFontName = (id: CueFontId): string =>
  CUE_FONTS.find((item) => item.id === id)?.name ?? id;

export const paletteName = (id: PaletteId): string =>
  PALETTES.find((item) => item.id === id)?.name ?? id;


/* ============================================================
   色板注册表
   ============================================================ */

/**
 * 一张色板缩略图要用的最小基色集合。
 *
 * 这里只放**缩略图确实要画的颜色**，不是全量令牌；全量令牌在 app.css。
 * `desktop/test/theme-preview.test.mjs` 会把六个色板 × 两个明暗的这组值与
 * app.css 对应块逐项对账，任何一边漂移都会红。
 *
 * `card` 读 `--surface`（台本纸 / 卡片层），`rule` 读 `--rule`（1px 发丝线）。
 * 特意不读 `--line`：它是 color-mix 派生值，缩略图只需要一条能画出来的实色边。
 */
export interface PaletteShot {
  canvas: string;
  paper: string;
  card: string;
  ink: string;
  accent: string;
  rule: string;
}

export interface PaletteOption {
  id: PaletteId;
  name: string;
  note: string;
  light: PaletteShot;
  dark: PaletteShot;
}

/**
 * 四套双模色板。注册表存**解析后的 hex**，供同时展示多套色的缩略图使用；
 * app.css 以 OKLCH 的 `--hue` 为全量真源，逐角色锁定 L/C。
 * `cobalt` 对应 `:root` / `html[data-theme='dark']`，其余对应
 * `html[data-palette='…'][data-theme='…']`。
 *
 * 排序就是设置页卡片的顺序：默认「晴海钴蓝」在最前，其余按氛围气质排开。
 */
export const PALETTES: PaletteOption[] = [
  {
    id: 'cobalt',
    name: '晴海钴蓝',
    note: '安静钢蓝 · 低饱和波形；标准工作台色板',
    light: {
      canvas: '#f5f7f9',
      paper: '#edeff1',
      card: '#ffffff',
      ink: '#1e1f21',
      accent: '#376aaa',
      rule: '#d8dbdf',
    },
    dark: {
      canvas: '#141619',
      paper: '#1c1e21',
      card: '#222427',
      ink: '#f0f2f4',
      accent: '#39659b',
      rule: '#303235',
    },
  },
  {
    id: 'rose-pine',
    name: '玫瑰松木',
    note: '灰调藕粉 · 低饱和莓紫；同色相微染底盘',
    light: {
      canvas: '#f9f6f7',
      paper: '#f1edee',
      card: '#ffffff',
      ink: '#211e1f',
      accent: '#9b4a6c',
      rule: '#ded9db',
    },
    dark: {
      canvas: '#181516',
      paper: '#211d1e',
      card: '#272324',
      ink: '#f3f1f2',
      accent: '#8f4966',
      rule: '#343032',
    },
  },
  {
    id: 'everforest',
    name: '暮森护眼',
    note: '安静鼠尾草 · 柔和松绿；长时间校对更放松',
    light: {
      canvas: '#f5f7f5',
      paper: '#ecefed',
      card: '#ffffff',
      ink: '#1e201e',
      accent: '#287b46',
      rule: '#d8dcd9',
    },
    dark: {
      canvas: '#141715',
      paper: '#1c1f1d',
      card: '#222523',
      ink: '#f0f2f1',
      accent: '#2f7346',
      rule: '#2f3230',
    },
  },
  {
    id: 'cinema-amber',
    name: '暗房琥珀',
    note: '焦糖琥珀 · 同色相暖纸；复古暗房温润质感',
    light: {
      canvas: '#f9f6f4',
      paper: '#f1eeec',
      card: '#ffffff',
      ink: '#211f1d',
      accent: '#995515',
      rule: '#dedad7',
    },
    dark: {
      canvas: '#181513',
      paper: '#201d1b',
      card: '#262321',
      ink: '#f3f1f0',
      accent: '#8d5321',
      rule: '#34312f',
    },
  },
];

export const paletteShot = (id: PaletteId, theme: ThemeId): PaletteShot => {
  const palette = PALETTES.find((item) => item.id === id) ?? PALETTES[0];
  return theme === 'dark' ? palette.dark : palette.light;
};

/**
 * 标题栏按钮 / ⇧⌘A：**直接两态翻转**。
 *
 * 2026-11-26 用户反馈：之前这里在 `auto → light → dark → auto` 之间循环，
 * 于是「跟随系统且系统是浅色」时，想切到夜间要先点一下（先变成显式 light，
 * 视觉上没变化）再点第二下。工具栏按钮不该考这个脑筋。
 *
 * 现在只回答一个问题：**从眼前的画面翻到另一面**。所以取的是解析后的
 * `current`（`auto` 已经解析成光/暗），返回它的反面并写成显式偏好。
 * 「跟随系统」只留在设置 → 外观里，不再进这条循环。
 */
export function flipAppearance(current: ThemeId): ThemeId {
  return current === 'dark' ? 'light' : 'dark';
}

/**
 * 设置页外观缩略图的配色（日间 / 夜间两张，`auto` 卡用左右拼合）。
 *
 * 颜色从 `PALETTES` 的 cobalt 取，避免同一组色值维护两份；缩略图组件只消费
 * `--shot-*` 变量。`theme-preview.test.mjs` 会把这三处（注册表 / app.css /
 * 组件）钉在一起。`rule` 读 `--rule`：缩略图只需要一条画得出来的实色边，
 * `--line` 是 color-mix 派生值，不参与缩略图。
 */
export interface AppearanceShot {
  id: ThemeId;
  name: string;
  note: string;
  canvas: string;
  paper: string;
  /** 台本纸 / 内容卡（= app.css 的 --surface）。 */
  card: string;
  ink: string;
  accent: string;
  rule: string;
}

const cobalt = PALETTES[0];

export const APPEARANCE_SHOTS: AppearanceShot[] = [
  {
    id: 'light',
    name: '日间校样',
    note: '明亮纸台面 · 墨 · 强调色；白天与交付前通读',
    ...cobalt.light,
  },
  {
    id: 'dark',
    name: '夜间配音',
    note: '深色台面 · 下沉暗槽 · 画面是唯一亮面',
    ...cobalt.dark,
  },
];

/** 缩略图里那句日文字幕：三张卡用同一句，方便横向比较字体与色。 */
export const THEME_PREVIEW_CUE = 'ここで待っていたんだよ、ずっと。';
