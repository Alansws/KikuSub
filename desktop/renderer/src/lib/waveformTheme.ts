/**
 * 波形画布主题令牌缓存 + 单帧绘制合并（2026-12-13 Q3-S2）。
 *
 * 为什么单独一个模块：
 * 1. 播放期间画布以 60fps 重绘；原先每帧解析 13 个 CSS 令牌，全部命中 `oklch(...)` /
 *    `color-mix(...)`，导致每秒 ~780 次 DOM 样式写入与同步 `getComputedStyle`（Forced
 *    Style Recalc），制造主线程毛刺。按 `(theme, palette)` 缓存后，同主题下每帧 0 次
 *    `getComputedStyle` / 0 次 DOM 写入；
 * 2. 零运行时相对导入：`desktop/test/waveformTheme.test.mjs` 可直接用 `node --test`
 *    断言连续 60 帧零重复 `getComputedStyle` 与切换主题即时失效。
 */

export interface WaveformColors {
  sep: string;
  sepStrong: string;
  waveColor: string;
  accent: string;
  accentUi: string;
  wavePlayed: string;
  text3: string;
  cueLane: string;
  cueWash: string;
  cueBlock: string;
  cueBlockHover: string;
  cueBlockActive: string;
  cueEdge: string;
}

export interface StyleReader {
  getPropertyValue(name: string): string;
  color?: string;
}

export interface ThemeProbeElement {
  style: { display: string; color: string };
  setAttribute(name: string, value: string): void;
}

export interface ThemeDocumentLike {
  documentElement: { dataset?: { theme?: string; palette?: string } };
  body?: { appendChild(node: unknown): unknown } | null;
  createElement(tag: string): ThemeProbeElement;
}

export interface WaveformThemeCacheDeps {
  doc?: ThemeDocumentLike;
  getStyle?: (el: unknown) => StyleReader;
}

export interface WaveformThemeCache {
  get(): WaveformColors;
  invalidate(): void;
}

/**
 * 将 `color(srgb r g b / a)` 归一化成 `rgba(...)`，避免旧 Canvas 解析器不认。
 */
export function normalizeResolvedColor(resolved: string): string {
  const srgb = resolved.match(
    /^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/,
  );
  if (!srgb) return resolved;
  const [r, g, b] = [srgb[1], srgb[2], srgb[3]].map((n) => Math.round(Number(n) * 255));
  return `rgba(${r}, ${g}, ${b}, ${srgb[4] ?? 1})`;
}

/**
 * 创建按 `(theme, palette)` 缓存的波形色板读取器。
 *
 * 主题或色板变化时自动重新读取并解析 13 个 CSS 令牌；同主题下后续每一帧 O(1) 返回缓存，
 * 不碰 DOM、不调 `getComputedStyle`。
 */
export function createWaveformThemeCache(deps: WaveformThemeCacheDeps = {}): WaveformThemeCache {
  let colorProbe: ThemeProbeElement | null = null;
  let cachedKey: string | null = null;
  let cachedColors: WaveformColors | null = null;

  function resolveDoc(): ThemeDocumentLike {
    return (deps.doc ?? document) as unknown as ThemeDocumentLike;
  }

  function resolveGetStyle(): (el: unknown) => StyleReader {
    return (deps.getStyle ?? ((el: unknown) => getComputedStyle(el as Element))) as (
      el: unknown,
    ) => StyleReader;
  }

  function resolveCssColor(raw: string, doc: ThemeDocumentLike, getStyle: (el: unknown) => StyleReader): string {
    if (!raw) return raw;
    if (!/color-mix|var\(|oklch\(/i.test(raw)) return raw;
    if (!colorProbe) {
      colorProbe = doc.createElement('span');
      colorProbe.style.display = 'none';
      colorProbe.setAttribute('aria-hidden', 'true');
      doc.body?.appendChild(colorProbe);
    }
    colorProbe.style.color = raw;
    const resolved = getStyle(colorProbe).color || '';
    return normalizeResolvedColor(resolved);
  }

  function readColors(): WaveformColors {
    const doc = resolveDoc();
    const getStyle = resolveGetStyle();
    const css = getStyle(doc.documentElement);
    const token = (name: string, fallback: string) =>
      resolveCssColor(css.getPropertyValue(name).trim(), doc, getStyle) || fallback;
    const accent = token('--accent', '#376aaa');
    return {
      sep: token('--ruler-tick', '') || token('--separator-soft', 'rgba(0,0,0,.06)'),
      sepStrong: token('--ruler-tick-major', '') || token('--separator', 'rgba(0,0,0,.1)'),
      waveColor: token('--wave', '#7b8a99'),
      accent,
      accentUi: token('--accent-ui', accent),
      wavePlayed: token('--wave-played', accent),
      text3: token('--ink-3', '#98989d'),
      cueLane: token('--cue-lane', 'rgba(0,0,0,.055)'),
      cueWash: token('--cue-wash', 'rgba(37,106,170,.035)'),
      cueBlock: token('--cue-block', 'rgba(37,106,170,.28)'),
      cueBlockHover: token('--cue-block-hover', 'rgba(0,122,255,.46)'),
      cueBlockActive: token('--cue-block-active', 'rgba(0,122,255,.82)'),
      cueEdge: token('--cue-edge', 'rgba(0,122,255,.9)'),
    };
  }

  return {
    get(): WaveformColors {
      const doc = resolveDoc();
      const ds = doc.documentElement.dataset;
      const key = `${ds?.theme ?? ''}|${ds?.palette ?? ''}`;
      if (cachedColors && cachedKey === key) return cachedColors;
      cachedKey = key;
      cachedColors = readColors();
      return cachedColors;
    },
    invalidate(): void {
      cachedKey = null;
      cachedColors = null;
    },
  };
}

const defaultCache = createWaveformThemeCache();

export function getWaveformColors(): WaveformColors {
  return defaultCache.get();
}

export interface FrameScheduler {
  /** 同帧多次请求合并成一次 rAF。 */
  schedule(): void;
  /** 卸载或停用时取消挂起的 rAF。 */
  cancel(): void;
  readonly pending: boolean;
}

/** 把同一帧内多次触发的重绘合并成单次 `requestAnimationFrame`。 */
export function createFrameScheduler(
  fn: () => void,
  hooks: {
    request?: (cb: FrameRequestCallback) => number;
    cancel?: (id: number) => void;
  } = {},
): FrameScheduler {
  const request = hooks.request ?? ((cb: FrameRequestCallback) => requestAnimationFrame(cb));
  const cancelRaf = hooks.cancel ?? ((id: number) => cancelAnimationFrame(id));
  let rafId = 0;
  return {
    schedule() {
      if (rafId) return;
      rafId = request(() => {
        rafId = 0;
        fn();
      });
    },
    cancel() {
      if (!rafId) return;
      cancelRaf(rafId);
      rafId = 0;
    },
    get pending() {
      return rafId !== 0;
    },
  };
}
