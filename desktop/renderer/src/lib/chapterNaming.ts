/**
 * 章节自动命名（纯函数）：中文序号、模板替换、模板识别、乱序检测、按时间重排。
 *
 * 场景：14:06 只有个时刻点，回头补了起点变成区间章节——这时名字不该再是
 * 「时刻点 14:06」，应当按它在片中的位置叫「章节一 / 章节二」。
 * 而在片头补建新章时，也能识别已有「章节一 / 章节二」是模板自动名，支持
 * 检测编号倒挂并按时间顺序一键重排（用户手起的自定义名永不改动）。
 *
 * 规则（与后端 `core/chapters.py`、`core/settings.py` 完全同口径）：
 * - 模板里 `{num}` = 中文数字，`{n}` = 阿拉伯数字；没有占位符就补 ` {num}`；
 * - 序号只数**区间章节**（时刻点不算），按 `start` 升序；
 * - 只给「自动标题」（空 / 时刻点 / 场景 / 命中当前模板的序号名）改名，用户自己起的名字不动。
 *
 * 零导入：`node --test` 直接加载 `.ts`。
 */

export const DEFAULT_CHAPTER_TEMPLATE = '章节{num}';
export const MAX_TEMPLATE_LENGTH = 40;
export const MIN_CHAPTER_GAP_S = 30;

const DIGITS = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九'];
/** 自动生成的时刻点标题，例如「时刻点 14:06」。 */
const AUTO_POINT = /^时刻点 \d{1,2}:\d{2}(?::\d{2})?$/;
/** 自动生成的区间标题，例如「场景 00:10–14:06」。 */
const AUTO_SCENE = /^场景 \d{1,2}:\d{2}(?::\d{2})?[–-]\d{1,2}:\d{2}(?::\d{2})?$/;

/** 1 → 一、10 → 十、11 → 十一、20 → 二十、105 → 一百零五；超出 999 用阿拉伯数字。 */
export function chineseNumber(n: number): string {
  const v = Math.floor(Math.abs(n));
  if (!Number.isFinite(v) || v < 0) return String(n);
  if (v < 10) return DIGITS[v];
  if (v < 20) return v === 10 ? '十' : `十${DIGITS[v - 10]}`;
  if (v < 100) {
    const tens = Math.floor(v / 10);
    const ones = v % 10;
    return `${DIGITS[tens]}十${ones ? DIGITS[ones] : ''}`;
  }
  if (v < 1000) {
    const hundreds = Math.floor(v / 100);
    const rest = v % 100;
    if (!rest) return `${DIGITS[hundreds]}百`;
    if (rest < 10) return `${DIGITS[hundreds]}百零${DIGITS[rest]}`;
    // 一百一十 / 一百一十五：十位是 1 时要补「一」
    const middle = Math.floor(rest / 10) === 1 ? '一' : '';
    return `${DIGITS[hundreds]}百${middle}${chineseNumber(rest)}`;
  }
  return String(v);
}

/** 与后端同一套收敛：空 → 默认；没有占位符 → 补 ` {num}`；超长截前缀、占位符留末尾。 */
export function normalizeTemplate(raw: string | null | undefined): string {
  const text = (raw ?? '').trim();
  if (!text) return DEFAULT_CHAPTER_TEMPLATE;
  const placeholder = text.includes('{num}') ? '{num}' : text.includes('{n}') ? '{n}' : '{num}';
  const full = placeholder === '{num}' && !text.includes('{num}') ? `${text} {num}` : text;
  if (full.length <= MAX_TEMPLATE_LENGTH) return full;
  const room = Math.max(1, MAX_TEMPLATE_LENGTH - placeholder.length - 1);
  const prefix = full.replace(placeholder, '').trim().slice(0, room).trim();
  return prefix ? `${prefix} ${placeholder}` : DEFAULT_CHAPTER_TEMPLATE;
}

/** 把模板里的占位符换成这一章的序号。 */
export function formatChapterName(template: string | null | undefined, ordinal: number): string {
  const safe = normalizeTemplate(template);
  return safe
    .replaceAll('{num}', chineseNumber(ordinal))
    .replaceAll('{n}', String(Math.max(1, Math.floor(ordinal))));
}

const CHINESE_TO_INT = new Map<string, number>();
for (let i = 1; i < 1000; i += 1) {
  CHINESE_TO_INT.set(chineseNumber(i), i);
}

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function parseChineseOrdinal(token: string): number | null {
  const hit = CHINESE_TO_INT.get(token);
  if (hit !== undefined) return hit;
  if (/^\d+$/.test(token)) {
    const val = Number(token);
    return Number.isSafeInteger(val) && val >= 1000 ? val : null;
  }
  return null;
}

/** 若标题严格命中给定模板，返回其 1-based 序号；否则返回 null。 */
export function parseTemplateOrdinal(
  title: string | null | undefined,
  template?: string | null,
): number | null {
  const text = (title ?? '').trim();
  if (!text) return null;
  const safe = normalizeTemplate(template);
  const tokens: Array<'num' | 'n'> = [];
  const parts: string[] = [];
  let i = 0;
  while (i < safe.length) {
    if (safe.startsWith('{num}', i)) {
      tokens.push('num');
      parts.push('([一二三四五六七八九十百零]+|\\d+)');
      i += 5;
    } else if (safe.startsWith('{n}', i)) {
      tokens.push('n');
      parts.push('(\\d+)');
      i += 3;
    } else {
      parts.push(escapeRegex(safe[i]));
      i += 1;
    }
  }
  if (!tokens.length) return null;
  const match = new RegExp(`^${parts.join('')}$`).exec(text);
  if (!match) return null;
  let resolved: number | null = null;
  for (let idx = 0; idx < tokens.length; idx += 1) {
    const kind = tokens[idx];
    const raw = match[idx + 1];
    const val =
      kind === 'num'
        ? parseChineseOrdinal(raw)
        : /^\d+$/.test(raw)
          ? Number(raw)
          : null;
    if (val === null || !Number.isSafeInteger(val) || val < 1) return null;
    if (resolved === null) resolved = val;
    else if (resolved !== val) return null;
  }
  if (resolved === null || formatChapterName(safe, resolved) !== text) return null;
  return resolved;
}

/** 标题是否属于按模板生成的序号名（如 `章节四`、`Scene 3`）。 */
export function matchesTemplate(
  title: string | null | undefined,
  template?: string | null,
): boolean {
  return parseTemplateOrdinal(title, template) !== null;
}

/** 是不是系统自动起的名字（空 / 时刻点 / 场景 / 命中当前模板序号名）。 */
export function isAutoTitle(
  title: string | null | undefined,
  template?: string | null,
): boolean {
  const text = (title ?? '').trim();
  return !text || AUTO_POINT.test(text) || AUTO_SCENE.test(text) || matchesTemplate(text, template);
}

export interface NameableMark {
  id?: string;
  start: number;
  end: number | null;
  title?: string;
}

/**
 * 这一章按时间排在所有区间章节里的第几个（1-based）。
 *
 * 时刻点不算章节；同 `start` 的重复标记把候选排在被比较者之后。
 */
export function chapterOrdinal(marks: readonly NameableMark[], candidate: NameableMark): number {
  const before = marks.filter(
    (mark) =>
      mark.id !== candidate.id && mark.end !== null && mark.start <= candidate.start,
  ).length;
  return before + 1;
}

/**
 * 一步到位：候选章节按当前模板该叫什么。
 *
 * 位置决定序号，但**不与已有标题重名**：在中间插一章时，位置算出来的号可能已经
 * 被占用（例如先有「章节二」再补一个更早的），这时沿序号往后找第一个空号。
 * 既不做「按位置重新编号」（会静默改掉用户看到的名字），也不留重复项。
 */
export function autoChapterName(
  template: string | null | undefined,
  marks: readonly NameableMark[],
  candidate: NameableMark,
): string {
  const safe = normalizeTemplate(template);
  const taken = new Set(
    marks.filter((mark) => mark.id !== candidate.id).map((mark) => (mark.title ?? '').trim()),
  );
  let ordinal = chapterOrdinal(marks, candidate);
  let name = formatChapterName(safe, ordinal);
  while (taken.has(name) && ordinal < 999) {
    ordinal += 1;
    name = formatChapterName(safe, ordinal);
  }
  return name;
}

/**
 * 检测按时间排序的区间章节中，命中当前模板的编号是否出现倒挂（如「章节四」排在「章节一」前）。
 */
export function hasOutOfOrderNumbers(
  marks: readonly NameableMark[],
  template?: string | null,
): boolean {
  const safe = normalizeTemplate(template);
  const ordered = marks
    .filter((mark) => mark.end !== null)
    .slice()
    .sort((a, b) => a.start - b.start);
  const ordinals: number[] = [];
  for (const mark of ordered) {
    const ord = parseTemplateOrdinal(mark.title, safe);
    if (ord !== null) ordinals.push(ord);
  }
  for (let i = 1; i < ordinals.length; i += 1) {
    if (ordinals[i] <= ordinals[i - 1]) return true;
  }
  return false;
}

/**
 * 按 `start` 升序为区间章节重新编号（返回新数组，保留各自 id / start / end 与额外字段）。
 *
 * - `onlyAuto = true`（默认）：只重排命中自动标题（空 / 时刻点 / 场景 / 模板名）的区间章节，
 *   用户手起的自定义名称原样保留；
 * - `onlyAuto = false`：对全部区间章节按时间顺序重排编号；
 * - 时刻点（`end === null`）始终原样保留。
 */
export function renumberMarksByTime<T extends NameableMark>(
  marks: readonly T[],
  template?: string | null,
  options?: { onlyAuto?: boolean },
): T[] {
  const safe = normalizeTemplate(template);
  const onlyAuto = options?.onlyAuto ?? true;
  const ordered = marks.slice().sort((a, b) => a.start - b.start);
  const shouldRenumber = (mark: T): boolean => {
    if (mark.end === null) return false;
    if (!onlyAuto) return true;
    return isAutoTitle(mark.title, safe);
  };
  const taken = new Set<string>();
  for (const mark of ordered) {
    if (!shouldRenumber(mark)) {
      const trimmed = (mark.title ?? '').trim();
      if (trimmed) taken.add(trimmed);
    }
  }
  let ordinal = 1;
  return ordered.map((mark) => {
    if (!shouldRenumber(mark)) return { ...mark };
    let name = formatChapterName(safe, ordinal);
    while (taken.has(name) && ordinal < 999) {
      ordinal += 1;
      name = formatChapterName(safe, ordinal);
    }
    taken.add(name);
    ordinal += 1;
    return { ...mark, title: name };
  });
}

export interface UncoveredGap {
  start: number;
  end: number;
  duration: number;
}

/** 找出影片时长内尚未被任何区间章节覆盖的空白段（长度 ≥ minGapS）。 */
export function findUncoveredGaps(
  marks: readonly NameableMark[],
  duration: number,
  minGapS: number = MIN_CHAPTER_GAP_S,
): UncoveredGap[] {
  const d = Number.isFinite(duration) ? Math.max(0, duration) : 0;
  const minG = Math.max(0.2, Number.isFinite(minGapS) ? minGapS : MIN_CHAPTER_GAP_S);
  if (d < minG) return [];
  const intervals: Array<[number, number]> = [];
  for (const mark of marks) {
    if (mark.end === null) continue;
    const s = Math.max(0, Math.min(d, mark.start));
    const e = Math.max(s, Math.min(d, mark.end));
    if (e - s >= 0.001) intervals.push([s, e]);
  }
  intervals.sort((a, b) => a[0] - b[0]);
  const merged: Array<[number, number]> = [];
  for (const [s, e] of intervals) {
    if (!merged.length || s > merged[merged.length - 1][1] + 0.05) {
      merged.push([s, e]);
    } else {
      merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], e);
    }
  }
  const gaps: UncoveredGap[] = [];
  let cursor = 0;
  for (const [s, e] of merged) {
    if (s - cursor >= minG) {
      const g0 = Math.round(cursor * 1000) / 1000;
      const g1 = Math.round(s * 1000) / 1000;
      gaps.push({ start: g0, end: g1, duration: Math.round((g1 - g0) * 1000) / 1000 });
    }
    cursor = Math.max(cursor, e);
  }
  if (d - cursor >= minG) {
    const g0 = Math.round(cursor * 1000) / 1000;
    const g1 = Math.round(d * 1000) / 1000;
    gaps.push({ start: g0, end: g1, duration: Math.round((g1 - g0) * 1000) / 1000 });
  }
  return gaps;
}
