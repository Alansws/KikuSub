/**
 * 右侧「当前条目」卡片的纯计算工具（零运行时依赖，`node --test` 可直接加载）。
 *
 * 1. `trackLangLabel`：把技术代号（`zh-Hans` / `zh-Hant` / `en` 等）转为人类可读中文名；
 * 2. `cueInlineMetrics`：实时字数、CPS 与句内硬换行检测（阈值与 `timelineQa.ts` 同口径）；
 * 3. `nudgeCueStart` / `nudgeCueEnd` / `snapCueStartToPrev` / `snapCueEndToNext`：
 *    起止时间 ±0.1s 微调与无缝贴齐邻句，全部保证 `end - start >= 0.05s` 并夹在媒体范围内。
 */
import type { Cue } from './api';

export const MIN_CUE_DURATION = 0.05;

const round3 = (value: number) => Math.round(value * 1000) / 1000;

const LANG_LABELS: Record<string, string> = {
  'zh-hans': '简体中文',
  'zh-cn': '简体中文',
  'zh-sg': '简体中文',
  zh: '中文',
  'zh-hant': '繁體中文',
  'zh-tw': '繁體中文',
  'zh-hk': '繁體中文',
  en: '英文',
  'en-us': '英文',
  'en-gb': '英文',
  ja: '日文',
  'ja-jp': '日文',
  ko: '韩文',
  'ko-kr': '韩文',
  fr: '法文',
  de: '德文',
  es: '西班牙文',
  ru: '俄文',
};

/** 译文轨技术代号 → 人类可读语种名（如 `zh-Hans` → `简体中文`）。 */
export function trackLangLabel(code: string): string {
  const raw = String(code || '').trim();
  if (!raw) return '译文';
  return LANG_LABELS[raw.toLowerCase()] ?? raw;
}

const KANA = /[\u3040-\u30ff]/u;
const HAN = /[\u3400-\u9fff]/u;
const CJK_OR_KANA = /[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]/u;
const APOSTROPHES = new Set(['\u0027', '\u2019']);
const LATIN_LETTER = /[A-Za-z]/;
const ASCII_DIGIT = /[0-9]/;
const NON_ASCII_ALNUM = /[\p{L}\p{N}]/u;
const NON_ASCII_CHAR = /[^\x00-\x7f]/u;
const SPACE_OR_CTRL = /[\s\u0000-\u001f\u007f]/u;
const ASS_OVERRIDE = /\{[^}]*\}/gu;
const STYLE_TAG = /<\/?[ibu]>/giu;

const CPS_LIMITS: Record<'zh' | 'ja' | 'en', { warn: number; error: number }> = {
  zh: { warn: 12, error: 16 },
  ja: { warn: 10, error: 13 },
  en: { warn: 22, error: 28 },
};

function detectInlineLang(text: string, hint?: string): 'zh' | 'ja' | 'en' {
  const h = String(hint || '').toLowerCase();
  if (h.startsWith('zh') && HAN.test(text) && !KANA.test(text)) return 'zh';
  if (h.startsWith('ja') && CJK_OR_KANA.test(text)) return 'ja';
  if (h.startsWith('en') && !CJK_OR_KANA.test(text)) return 'en';
  if (KANA.test(text)) return 'ja';
  if (HAN.test(text)) return 'zh';
  if (CJK_OR_KANA.test(text)) return 'ja';
  return 'en';
}

function weightedLen(text: string): number {
  let total = 0;
  let wordStart = -1;
  let idx = 0;
  const closeWord = () => {
    if (wordStart < 0) return;
    total += 2.5;
    wordStart = -1;
  };
  for (const ch of text) {
    const at = idx;
    idx += ch.length;
    if (LATIN_LETTER.test(ch)) {
      if (wordStart < 0) wordStart = at;
      continue;
    }
    if (wordStart >= 0 && APOSTROPHES.has(ch) && LATIN_LETTER.test(text[idx] ?? '')) {
      continue;
    }
    closeWord();
    if (ASCII_DIGIT.test(ch)) {
      total += 0.5;
      continue;
    }
    if (!NON_ASCII_CHAR.test(ch) || SPACE_OR_CTRL.test(ch)) continue;
    if (NON_ASCII_ALNUM.test(ch)) total += 1;
  }
  closeWord();
  return total;
}

function codePointLen(text: string): number {
  let n = 0;
  for (const _ of text) n += 1;
  return n;
}

export interface CueInlineMetrics {
  /** 可见字符数（不含首尾空白与换行符）。 */
  chars: number;
  /** 每秒阅读量（与 `timelineQa.ts` 同口径）。 */
  cps: number;
  /** `ok` 正常、`warn` 超推荐上限、`error` 明显超速。 */
  tone: 'ok' | 'warn' | 'error';
  /** 是否含句内硬换行（`\n` / `\r\n`）。 */
  hasNewline: boolean;
  /** 判定语种。 */
  lang: 'zh' | 'ja' | 'en';
  /** 对应语种的推荐/明显超速上限。 */
  warnLimit: number;
  errorLimit: number;
}

/** 计算当前编辑框的实时字数、CPS、告警级别与句内换行标记。 */
export function cueInlineMetrics(
  rawText: string,
  durationSec: number,
  langHint?: string,
): CueInlineMetrics {
  const raw = String(rawText ?? '');
  const trimmed = raw.trim();
  const hasNewline = Boolean(trimmed && /\r?\n/.test(trimmed));
  const clean = raw
    .replace(/\\N/gu, '\n')
    .replace(ASS_OVERRIDE, '')
    .replace(STYLE_TAG, '')
    .trim();

  if (!clean) {
    return {
      chars: 0,
      cps: 0,
      tone: 'ok',
      hasNewline: false,
      lang: 'ja',
      warnLimit: CPS_LIMITS.ja.warn,
      errorLimit: CPS_LIMITS.ja.error,
    };
  }

  const lang = detectInlineLang(clean, langHint);
  const limits = CPS_LIMITS[lang];
  const flatNoNl = clean.replace(/\r?\n/g, '');
  const chars = codePointLen(flatNoNl);
  const reading = lang === 'en' ? codePointLen(clean) : weightedLen(clean);
  const dur = Math.max(Number(durationSec) || 0, 0.001);
  const cps = reading / dur;
  const tone: 'ok' | 'warn' | 'error' =
    cps > limits.error ? 'error' : cps > limits.warn ? 'warn' : 'ok';

  return {
    chars,
    cps,
    tone,
    hasNewline,
    lang,
    warnLimit: limits.warn,
    errorLimit: limits.error,
  };
}

export type TimeNudgeResult =
  | { ok: true; start: number; end: number }
  | { ok: false; reason: string };

function clampMedia(time: number, duration: number): number {
  const t = Math.max(0, time);
  return duration > 0 ? Math.min(t, duration) : t;
}

/** 起点微调 ±deltaSec 秒。 */
export function nudgeCueStart(
  cue: Pick<Cue, 'start' | 'end'>,
  deltaSec: number,
  mediaDuration = 0,
): TimeNudgeResult {
  const maxStart = round3(cue.end - MIN_CUE_DURATION);
  const target = round3(clampMedia(cue.start + deltaSec, mediaDuration));
  const next = Math.min(target, maxStart);
  if (Math.abs(next - round3(cue.start)) < 0.0005) {
    return { ok: false, reason: '起点已到达边界' };
  }
  return { ok: true, start: next, end: round3(cue.end) };
}

/** 终点微调 ±deltaSec 秒。 */
export function nudgeCueEnd(
  cue: Pick<Cue, 'start' | 'end'>,
  deltaSec: number,
  mediaDuration = 0,
): TimeNudgeResult {
  const minEnd = round3(cue.start + MIN_CUE_DURATION);
  const target = round3(clampMedia(cue.end + deltaSec, mediaDuration));
  const next = Math.max(target, minEnd);
  if (Math.abs(next - round3(cue.end)) < 0.0005) {
    return { ok: false, reason: '终点已到达边界' };
  }
  return { ok: true, start: round3(cue.start), end: next };
}

/** 起点无缝贴齐前一条字幕的终点（跳过同区间多语行）。 */
export function snapCueStartToPrev(
  cues: readonly Pick<Cue, 'start' | 'end'>[],
  index: number,
): TimeNudgeResult {
  const cur = cues[index];
  if (!cur) return { ok: false, reason: '没有选中的字幕' };
  const curStart = round3(cur.start);
  const curEnd = round3(cur.end);

  let prevEnd: number | null = null;
  for (let i = index - 1; i >= 0; i -= 1) {
    const c = cues[i];
    if (round3(c.start) === curStart && round3(c.end) === curEnd) continue;
    prevEnd = round3(c.end);
    break;
  }
  if (prevEnd === null) return { ok: false, reason: '前面没有上一条字幕' };
  if (prevEnd > curEnd - MIN_CUE_DURATION) {
    return { ok: false, reason: '前句终点太靠近本句终点，无法贴齐' };
  }
  if (Math.abs(prevEnd - curStart) < 0.0005) {
    return { ok: false, reason: '起点已经贴齐前句' };
  }
  return { ok: true, start: prevEnd, end: curEnd };
}

/** 终点无缝贴齐后一条字幕的起点（跳过同区间多语行）。 */
export function snapCueEndToNext(
  cues: readonly Pick<Cue, 'start' | 'end'>[],
  index: number,
): TimeNudgeResult {
  const cur = cues[index];
  if (!cur) return { ok: false, reason: '没有选中的字幕' };
  const curStart = round3(cur.start);
  const curEnd = round3(cur.end);

  let nextStart: number | null = null;
  for (let i = index + 1; i < cues.length; i += 1) {
    const c = cues[i];
    if (round3(c.start) === curStart && round3(c.end) === curEnd) continue;
    nextStart = round3(c.start);
    break;
  }
  if (nextStart === null) return { ok: false, reason: '后面没有下一条字幕' };
  if (nextStart < curStart + MIN_CUE_DURATION) {
    return { ok: false, reason: '后句起点太靠近本句起点，无法贴齐' };
  }
  if (Math.abs(nextStart - curEnd) < 0.0005) {
    return { ok: false, reason: '终点已经贴齐后句' };
  }
  return { ok: true, start: curStart, end: nextStart };
}

/** 顶部极简轨控条的待处理摘要胶囊（全同步时返回空串，安静不占位）。 */
export function compactTrackBadge(gap: number, stale: number): string {
  const g = Math.max(0, Math.floor(gap));
  const s = Math.max(0, Math.floor(stale));
  if (g > 0 && s > 0) return `${g} 待译 · ${s} 已改`;
  if (g > 0) return `${g} 待译`;
  if (s > 0) return `${s} 已改`;
  return '';
}
