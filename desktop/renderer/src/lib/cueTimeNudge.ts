/**
 * 右侧「当前条目」卡片的纯计算工具（零运行时依赖，`node --test` 可直接加载）。
 *
 * 1. `trackLangLabel`：把技术代号（`zh-Hans` / `zh-Hant` / `en` 等）转为人类可读中文名；
 * 2. `cueInlineMetrics`：实时字数、CPS 与句内硬换行检测（阈值与 `timelineQa.ts` 同口径）。
 *
 * **起止时间不在卡片里微调（2026-12-09）**：原来的 ±0.1s / 对齐播放头 / 贴齐邻句
 * 四个灰色小按钮整块删掉了——用户直接在波形上拖字幕块两端改，比点按钮准。对应的
 * `nudgeCueStart` / `nudgeCueEnd` / `snapCueStartToPrev` / `snapCueEndToNext` 与
 * `MIN_CUE_DURATION` 一并删除，不留没有使用者的半套实现（`docs/contracts/engineering-practice.md`）。
 */
import type { Cue } from './api';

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

/** 顶部极简轨控条的待处理摘要胶囊（全同步时返回空串，安静不占位）。 */
export function compactTrackBadge(gap: number, stale: number): string {
  const g = Math.max(0, Math.floor(gap));
  const s = Math.max(0, Math.floor(stale));
  if (g > 0 && s > 0) return `${g} 待译 · ${s} 已改`;
  if (g > 0) return `${g} 待译`;
  if (s > 0) return `${s} 已改`;
  return '';
}

/** 窄栏时间码紧凑区间（0.1s 精度，基于取整后的值判定是否带小时位）。 */
export function formatCompactCueRange(startSec: number, endSec: number): string {
  const toDeci = (sec: number) => (Number.isFinite(sec) ? Math.max(0, Math.round(sec * 10)) : 0);
  const startD = toDeci(startSec);
  const endD = toDeci(endSec);
  const useHours = Math.max(startD, endD) >= 36000;
  const pad2 = (n: number) => String(n).padStart(2, '0');
  const fmt = (deci: number) => {
    const wholeSec = Math.floor(deci / 10);
    const d = deci % 10;
    const s = wholeSec % 60;
    const totalMin = Math.floor(wholeSec / 60);
    const m = totalMin % 60;
    const h = Math.floor(totalMin / 60);
    return useHours ? `${h}:${pad2(m)}:${pad2(s)}.${d}` : `${pad2(m)}:${pad2(s)}.${d}`;
  };
  return `${fmt(startD)} → ${fmt(endD)}`;
}
