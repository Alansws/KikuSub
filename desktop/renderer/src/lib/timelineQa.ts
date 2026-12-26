/**
 * 时间轴物理可读性 QA（纯函数）。
 *
 * 质检待核原来只抓「模型听写不确定」（气声、漏句、幻觉），但专业字幕组交片前
 * 还要排查「观众能不能看清、播放器会不会闪」：
 *
 * 1. **阅读速度超 CPS**：单位时间字数过多。中文 / 日文用「视觉字权」计数——
 *    汉字 / 假名各 1，拉丁词 2.5，数字 0.5，标点与空白不计；英文用全字符数。
 * 2. **闪轴 / 死轴**：显示时间太短来不及读，或单条空挂太久没有切分。
 * 3. **碰撞 / 极短间隙**：相邻字幕时间重叠，或间隙只有几十毫秒（播放器容易闪）。
 *
 * ## 口径与阈值（2026-11-29 调整为原声转写与观影舒适度口径）
 *
 * **计数口径**沿用 `lineMetrics` 视觉字权：
 * - 视觉字权：拉丁词 `LATIN_WORD_WEIGHT = 2.5`、数字 `DIGIT_WEIGHT = 0.5`、
 *   非 ASCII 字母数字（含汉字 / 假名）各 `1`、标点与空白 `0`；
 * - 撇号 `'` 与 `’`（U+0027 / U+2019）算词内字符，不切断拉丁词；
 * - `{...}` ASS 覆盖标签先剥掉，`\N` 当换行；
 * - 分母下限 `Math.max(durationMs / 1000, 0.001)`（`MIN_CPS_DURATION`），
 *   判定是「严格大于」（`overCps = cps > profile.cps`，不是 ≥）；
 * - 英文字符数按**码点**数（`codePointLength`），不是 UTF-16 长度；
 * - 加权和为 0（整句只有标点）时退回纯字符数。
 *
 * **阈值**（按原声转写与正常观影舒适度设定）：
 *
 * | 语种 | 上限（warn） | 明显超速（error） | 说明 |
 * | --- | --- | --- | --- |
 * | 中文 | 12 | 16 | 中文字幕正常阅读舒适上限 12，超 16 明显过快 |
 * | 日文 | 10 | 13 | 日语原声转写含大量假名，日常语速 5–9 字/秒；4 CPS 会误报 80%+ |
 * | 英文 | 22 | 28 | 英文对话正常上限 22 字符/秒，超 28 明显过快 |
 *
 * **间隙**沿用「≥2 帧」（`minGapMs`）；最短时长中文 / 英文 0.7s、日文 0.5s、最长 7s。
 *
 * ## DLsite 音声规范预设（`opts.preset === 'dlsite'`，默认 `standard` 与现网逐字节一致）
 *
 * - 三语种统一 `minDur = 1.0s`（warn）、`minDurHard = 0.25s`（error）、`maxDur = 12s`（warn），
 *   见 `DLSITE_LANG_PROFILES`；CPS 沿用现有温和阈值；
 * - 多人对白换行豁免 `isMultiSpeakerNewline()`：每行都以 `-` / `－` / `—` / `ー ` 开头时不报 newline；
 * - 字符合规 `detectCharsetIssues()`：乱码 / 非法控制符 / 残留 ASS·HTML 标签 / 译者署名 /
 *   纯英文行的全角标点与弯引号（`sanitizeCueText()` 一键净化，署名仅提示人工删改）；
 * - 省略占位词 `detectOmissionPlaceholder()`：「以下略 / 同上 / 略 / ditto」等（`omit`）。
 *
 * 零运行时依赖（只 import 类型），`node --test` 可直接加载。
 */
import type { Cue } from './api';

export type TimelineQaKind =
  | 'cps'
  | 'flash'
  | 'ghost'
  | 'overlap'
  | 'gap'
  | 'newline'
  | 'charset'
  | 'omit'
  | 'glossary'
  | 'untranslated'
  | 'cpl';
export type TimelineQaSeverity = 'warn' | 'error';
/** 体检规范：统一采用 DLsite 官方规范（保留 `standard` 联合类型向后兼容）。 */
export type TimelineQaPreset = 'standard' | 'dlsite';

export interface TimelineQaIssue {
  id: string;
  kind: TimelineQaKind;
  severity: TimelineQaSeverity;
  /** 问题涉及的时间区间（碰撞 / 间隙 = 前一条结束 → 后一条开始）。 */
  start: number;
  end: number;
  /** 点「定位」时选中的那一条（碰撞/间隙取后一条，阅读问题取本句）。 */
  cue_index: number;
  /** 涉及的字幕下标（双语同区间的多行会一起包含）。 */
  indices: number[];
  /** 碰撞 / 间隙：前一条与后一条各自的下标（其余类别为空）。 */
  prev_indices: number[];
  next_indices: number[];
  /** 展示文案：本句原文（或碰撞时的两条摘要）。 */
  text: string;
  /** 数值说明，例如 `11.4 字/秒 · 上限 10`。 */
  detail: string;
  /** 问题所属轨（双语平行轨 CPS / 句内换行时标识来自原文、译文或双轨）。 */
  track?: 'source' | 'target' | 'both';
  /** 修复动作的键：`overlap` / `gap` 为 align，`newline` 为 flatten，`charset` 为 sanitize，其余为 null。 */
  fix: 'align' | 'flatten' | 'sanitize' | null;
  /** 是否允许「忽略此条（持久化）」：时间轴硬碰撞不可忽略，其余均可忽略。 */
  dismissible: boolean;
}

export interface GlossaryQaEntity {
  canonical: string;
  target?: string;
  aliases?: readonly string[];
}

export interface TimelineQaOptions {
  /** 帧率：间隙阈值按「2 帧」换算（24fps → 83ms，25 → 80，30 → 67）。 */
  fps?: number;
  /** 平行译文轨文本数组（与 cues 逐条对齐）：补齐中文/英文译文 CPS 与句内硬换行检测。 */
  translations?: readonly string[];
  /** 平行译文轨语种提示（如 `zh-Hans` / `en`）。 */
  targetLang?: string;
  /** 是否检查口语字幕中的句内硬换行（默认 true）。 */
  checkNewlines?: boolean;
  /** 检查句内硬换行时是否跳过 `>maxDur` 的静态长驻多行画面提示卡（默认 true）。 */
  skipLongCardsForNewline?: boolean;
  /** 体检规范（默认即 `dlsite` 唯一规范，保留可选参数兼容旧调用）。 */
  preset?: TimelineQaPreset;
  /** 专名词表实体列表（可选；为空时不触发 glossary 检查）。 */
  glossaryEntities?: readonly GlossaryQaEntity[];
}

export interface LangProfile {
  /** 超过它算「超速」（warn）。 */
  cps: number;
  /** 超过它算「明显超速」（error）。 */
  cpsHard: number;
  /** 最短显示时间（秒，warn）。 */
  minDur: number;
  /** 极短显示时间（秒，error）。 */
  minDurHard: number;
  /** 最长显示时间（秒）；超过 = 单条超时 / 该切了。 */
  maxDur: number;
  /** 展示用的语言标签。 */
  label: string;
}

/**
 * 三档语种阈值（2026-12 修订：日语闪轴放宽至 0.35s / 严重 0.2s，减少短回应误报）：
 *
 * - 中文 12 / 16：常规 12 字/秒、超 16 明显过快
 * - 日文 10 / 13：日语原声转写含大量假名，日常语速 5–9 字/秒
 * - 英文 22 / 28：常规 22 字符/秒、超 28 明显过快
 * - 最短 / 最长：中文/英文 0.7s（严重 0.35s）、日文 0.35s（严重 0.2s）、最长 7s
 */
export const LANG_PROFILES: Record<'zh' | 'ja' | 'en', LangProfile> = {
  zh: { cps: 12, cpsHard: 16, minDur: 0.7, minDurHard: 0.35, maxDur: 7, label: '中文' },
  ja: { cps: 10, cpsHard: 13, minDur: 0.35, minDurHard: 0.2, maxDur: 7, label: '日文' },
  en: { cps: 22, cpsHard: 28, minDur: 0.7, minDurHard: 0.35, maxDur: 7, label: '英文' },
};

/**
 * DLsite 音声规范（仅 `preset === 'dlsite'` 生效）：
 * - 三语种统一 `minDur = 1.0s`（warn）、`minDurHard = 0.25s`（error）、`maxDur = 12s`（warn）；
 * - CPS 不新增单行硬字数上限，沿用现有温和阈值（中 12/16、日 10/13、英 22/28）。
 */
export const DLSITE_LANG_PROFILES: Record<'zh' | 'ja' | 'en', LangProfile> = {
  zh: { ...LANG_PROFILES.zh, minDur: 1.0, minDurHard: 0.25, maxDur: 12 },
  ja: { ...LANG_PROFILES.ja, minDur: 1.0, minDurHard: 0.25, maxDur: 12 },
  en: { ...LANG_PROFILES.en, minDur: 1.0, minDurHard: 0.25, maxDur: 12 },
};

/**
 * 官方对中文给的是一个**区间**（12–15），所以 `cps`（推荐上限）与 `cpsHard`
 * （明显超速）在中文档上是两个不同的官方数字；日文 / 英文官方只给一条 `cps`，
 * error 档按中文那一档的 ×1.25 比例换算。三档口径见 `LANG_PROFILES` 上方注释。
 *
 * 展示层只认 `LANG_PROFILES`：这里不再单独维护一份「推荐值」，避免两处数字分叉
 * （2026-11-27 之前它们是 9 / 4 / 17，与报警线对不上，用户看到「推荐 9、上限 11」
 * 会以为是两套标准）。
 */

export const KIND_META: Record<
  TimelineQaKind,
  { label: string; short: string; icon: string }
> = {
  cps: { label: '阅读速度超标', short: '速度', icon: '跑' },
  flash: { label: '闪轴（太短）', short: '闪轴', icon: '闪' },
  ghost: { label: '单条超时（>12s）', short: '超时', icon: '长' },
  overlap: { label: '时间轴碰撞', short: '碰撞', icon: '叠' },
  gap: { label: '间隙过短', short: '间隙', icon: '隙' },
  newline: { label: '句内硬换行', short: '换行', icon: '折' },
  charset: { label: '乱码 / 禁带文本', short: '规范', icon: '净' },
  omit: { label: '省略占位词', short: '省略', icon: '略' },
  glossary: { label: '专名不一致', short: '专名', icon: '名' },
  untranslated: { label: '漏翻 / 残留原文', short: '漏翻', icon: '译' },
  cpl: { label: '单行过长', short: '过长', icon: '宽' },
};

/** 展示用类别标题：唯一默认 DLsite 规范（保留 `_preset` 可选参数兼容旧调用）。 */
export function timelineKindLabel(
  kind: TimelineQaKind,
  _preset: TimelineQaPreset = 'dlsite',
): string {
  return KIND_META[kind].label;
}

const KANA = /[\u3040-\u30ff]/u;
const HAN = /[\u3400-\u9fff]/u;
const CJK_OR_KANA = /[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]/u;

/** 一段字幕按哪种语言的阈值评估。 */
export function detectLang(text: string): 'zh' | 'ja' | 'en' {
  const value = String(text || '');
  if (KANA.test(value)) return 'ja';
  if (HAN.test(value)) return 'zh';
  if (CJK_OR_KANA.test(value)) return 'ja';
  return 'en';
}

/**
 * 官方权重常量，**照抄** `subtitle-translator` 的
 * `app/src/lib/subtitle/common/lineMetrics.ts`，不许在本文件里改数。
 */
const LATIN_WORD_WEIGHT = 2.5;
const DIGIT_WEIGHT = 0.5;

/** 词内撇号：U+0027 与 U+2019（官方 `APOSTROPHES`）。 */
const APOSTROPHES = new Set(['\u0027', '\u2019']);
const LATIN_LETTER = /[A-Za-z]/;
const ASCII_DIGIT = /[0-9]/;

/** 非 ASCII 字母数字（含汉字 / 假名 / 全角字母数字）= 字权 1；其余非 ASCII = 标点 0。 */
const NON_ASCII_ALNUM = /[\p{L}\p{N}]/u;
/** 会被当成「字」的一个码点：非 ASCII 且不是控制 / 空白。 */
const NON_ASCII_CHAR = /[^\x00-\x7f]/u;
const SPACE_OR_CTRL = /[\s\u0000-\u001f\u007f]/u;

/**
 * 「视觉字数」：一个汉字 / 假名 = 1，一个拉丁词 = 2.5，一个数字 = 0.5，
 * 标点与空白 = 0。
 *
 * 为什么不直接数 `text.length`：`1,000` 是 5 个字符、`Thank you` 是 9 个字符，
 * 但观众一眼扫过去的「阅读量」和 5 个汉字完全不是一个量级；不折算的话英文
 * 字幕会永远被判超速。
 *
 * 与官方 `scanWeights` 逐条对齐的三处细节（2026-11-27）：
 * 1. **撇号**：`'` 与 `’` 只有在**紧跟另一个字母**时才算词内字符
 *    （`don't` 是一个词，句尾的 `'` 不是）；
 * 2. **标点**：非 ASCII 只有「字母数字」才计 1，`、` `…` `「` 这类标点计 0，
 *    与官方的 `isNonAsciiAlnum` 同口径（不是「非 ASCII 一律算 1」）；
 * 3. **码点**：按 `for...of` 走码点，表情 / 增补面字符不会算成半个。
 */
export function weightedLength(text: string): number {
  const value = String(text || '');
  let total = 0;
  let wordStart = -1;
  let index = 0;
  const closeWord = () => {
    if (wordStart < 0) return;
    total += LATIN_WORD_WEIGHT;
    wordStart = -1;
  };
  for (const ch of value) {
    const at = index;
    index += ch.length;
    if (LATIN_LETTER.test(ch)) {
      if (wordStart < 0) wordStart = at;
      continue;
    }
    if (wordStart >= 0 && APOSTROPHES.has(ch) && LATIN_LETTER.test(value[index] ?? '')) {
      // 词内撇号：不结束当前词，也不单独占权重
      continue;
    }
    closeWord();
    if (ASCII_DIGIT.test(ch)) {
      total += DIGIT_WEIGHT;
      continue;
    }
    if (!NON_ASCII_CHAR.test(ch)) continue; // ASCII 标点 / 空白 = 0
    if (SPACE_OR_CTRL.test(ch)) continue;
    if (NON_ASCII_ALNUM.test(ch)) total += 1;
  }
  closeWord();
  return total;
}

/**
 * 英文口径的「字数」：**按码点**数的可见字符数（官方 `codePointLength`）。
 *
 * 与 `weightedLength` 是两套口径，不能混：官方英文 profile 的 `metric` 是
 * `plain`，`evaluateReadingSpeed` 用 `codePointLength` 而不是权值。
 */
export function plainLength(text: string): number {
  let total = 0;
  for (const _ of String(text || '')) total += 1;
  return total;
}

/** ASS 覆盖标签 `{\...}` 与 SRT 的 `<i>` 之类：官方先剥再计数（`stripMarkup`）。 */
const ASS_OVERRIDE = /\{[^}]*\}/gu;
const STYLE_TAG = /<\/?[ibu]>/giu;

/**
 * 计数前的规范化：`\N` → 换行、去 ASS 覆盖标签、去 `<i>/<b>/<u>`。
 * 官方 `visibleLines()` 逐行 trim 后按行累加；单行字幕上等价于整体处理。
 */
function visibleText(text: string): string {
  return String(text || '')
    .replace(/\\N/gu, '\n')
    .replace(ASS_OVERRIDE, '')
    .replace(STYLE_TAG, '');
}

/** CPS 的分母下限：0 时长不能除出 Infinity（与参考实现的 1ms 保护同口径）。 */
const MIN_CPS_DURATION = 0.001;

/** 2 帧对应的毫秒数（24fps → 83，25 → 80，30 → 67）；帧率未知按 24fps。 */
export function minGapMs(fps?: number | null): number {
  const rate = Number(fps);
  const use = Number.isFinite(rate) && rate >= 1 && rate <= 240 ? rate : 24;
  return Math.max(1, Math.round((2 * 1000) / use));
}

const round3 = (value: number) => Math.round(value * 1000) / 1000;

interface TimeBlock {
  start: number;
  end: number;
  indices: number[];
}

/** 同区间的多行（双语 / 三语 SRT）聚成一块：时长类问题按块算，不能报两遍。 */
function timeBlocks(cues: readonly Cue[]): TimeBlock[] {
  const blocks: TimeBlock[] = [];
  const map = new Map<string, TimeBlock>();
  cues.forEach((cue, index) => {
    const start = round3(cue.start);
    const end = round3(cue.end);
    const key = `${start}:${end}`;
    const found = map.get(key);
    if (found) {
      found.indices.push(index);
      return;
    }
    const block: TimeBlock = { start, end, indices: [index] };
    map.set(key, block);
    blocks.push(block);
  });
  return blocks.sort((a, b) => a.start - b.start || a.end - b.end);
}

function textOf(cues: readonly Cue[], indices: readonly number[]): string {
  for (const index of indices) {
    const text = String(cues[index]?.text ?? '').trim();
    if (text) return text;
  }
  return '';
}

function detectTrackLang(text: string, hint?: string): 'zh' | 'ja' | 'en' {
  const h = String(hint || '').toLowerCase();
  if (h.startsWith('zh') && HAN.test(text) && !KANA.test(text)) return 'zh';
  if (h.startsWith('ja') && CJK_OR_KANA.test(text)) return 'ja';
  if (h.startsWith('en') && !CJK_OR_KANA.test(text)) return 'en';
  return detectLang(text);
}

function hasInlineNewline(text: string): boolean {
  const trimmed = String(text ?? '').trim();
  if (!trimmed) return false;
  return /\r?\n/.test(trimmed);
}

/**
 * DLsite 多人对白换行豁免：按 `\r?\n` 拆出非空行，行数 ≥ 2 且**每一行**都以
 * `-` / `－` / `—` / `ー ` 开头（如 `-私の名前は太郎\n-私は花子`、`- 你好\n- 你好`）。
 */
export function isMultiSpeakerNewline(text: string): boolean {
  const lines = String(text ?? '')
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .filter((line) => line.trim().length > 0);
  if (lines.length < 2) return false;
  return lines.every((line) => /^\s*(?:[-－—]|ー\s)/u.test(line));
}

/** 替换乱码符 U+FFFD 与非法控制字符（保留 \t \n \r）。 */
const CTRL_CHARS_TEST = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/u;
const CTRL_CHARS_GLOBAL = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/gu;
const ASS_OVERRIDE_TEST = /\{\\[^}]+\}/u;
const ASS_OVERRIDE_GLOBAL = /\{\\[^}]+\}/gu;
const HTML_TAG_TEST = /<\/?(?:i|b|u|font|span|br)\b[^>]*>/iu;
const HTML_TAG_GLOBAL = /<\/?(?:i|b|u|font|span|br)\b[^>]*>/giu;
const SIGNATURE_RE = /\btranslated\s+by\b|译者\s*[:：]|翻译\s*[:：]\s*\S+|訳\s*[:：]/iu;
/** 仅当该行判定为纯英文时，混入的全角标点 / 易乱码弯引号。 */
const EN_BAD_PUNCT_RE = /[“”‘’＂＇，。！？；：（）【】]/u;
const EN_BAD_PUNCT_GLOBAL = /[“”‘’＂＇，。！？；：（）【】]/gu;
const EN_PUNCT_MAP: Record<string, string> = {
  '“': '"',
  '”': '"',
  '‘': "'",
  '’': "'",
  '＂': '"',
  '＇': "'",
  '，': ',',
  '。': '.',
  '！': '!',
  '？': '?',
  '；': ';',
  '：': ':',
  '（': '(',
  '）': ')',
  '【': '[',
  '】': ']',
};

export type CharsetIssueCode = 'replacement' | 'control' | 'tag' | 'signature' | 'en-punct';

export interface CharsetFinding {
  code: CharsetIssueCode;
  /** 中文说明，如「含替换乱码符」。 */
  label: string;
  /** 是否可由 `sanitizeCueText` 一键净化（译者署名只能人工删改）。 */
  fixable: boolean;
}

/**
 * DLsite 字符合规检查（原文与译文轨均查，零误伤简体 / 繁体中文与日文全角标点）：
 * 只拦截 ① 替换乱码符 / 非法控制字符；② 残留 ASS / HTML 样式标签；③ 译者署名泄露；
 * ④ 纯英文行混入全角标点或弯引号。
 */
export function detectCharsetIssues(text: string, langHint?: string): CharsetFinding[] {
  const raw = String(text ?? '');
  if (!raw) return [];
  const findings: CharsetFinding[] = [];
  if (raw.includes('\uFFFD')) {
    findings.push({ code: 'replacement', label: '含替换乱码符', fixable: true });
  }
  if (CTRL_CHARS_TEST.test(raw)) {
    findings.push({ code: 'control', label: '含非法控制字符', fixable: true });
  }
  if (ASS_OVERRIDE_TEST.test(raw) || HTML_TAG_TEST.test(raw)) {
    findings.push({ code: 'tag', label: '残留样式标签', fixable: true });
  }
  if (SIGNATURE_RE.test(raw)) {
    findings.push({ code: 'signature', label: '疑似译者署名泄露（需人工删改）', fixable: false });
  }
  if (detectTrackLang(raw, langHint) === 'en' && EN_BAD_PUNCT_RE.test(raw)) {
    findings.push({ code: 'en-punct', label: '英文行混入全角标点 / 弯引号', fixable: true });
  }
  return findings;
}

/**
 * 一键净化：去掉控制符、`\uFFFD`、残留 ASS / HTML 标签；纯英文行把全角标点与弯引号
 * 换成半角 ASCII。译者署名不静默删正文（留给人工处理），中文 / 日文全角标点一律不动。
 */
export function sanitizeCueText(text: string, langHint?: string): string {
  const raw = String(text ?? '');
  if (!raw) return raw;
  let next = raw
    .replace(CTRL_CHARS_GLOBAL, '')
    .replace(/\uFFFD/gu, '')
    .replace(ASS_OVERRIDE_GLOBAL, '')
    .replace(HTML_TAG_GLOBAL, '');
  if (detectTrackLang(next, langHint) === 'en') {
    next = next.replace(EN_BAD_PUNCT_GLOBAL, (ch) => EN_PUNCT_MAP[ch] ?? ch);
  }
  return next;
}

const OMIT_WHOLE_RE =
  /^(?:[\s（(【\[「『]*(?:以下略|同上|略|省略|同前|略同|ditto|same as above)[\s）)】\]」』。\.…]*)+$/iu;
const OMIT_INLINE_RE = /(?:（|\(|【|\[)\s*(?:以下略|同上|省略)\s*(?:）|\)|】|\])/u;

/** 偷懒省略占位词（「以下略 / 同上 / 略 / ditto」或括号包裹形式）。 */
export function detectOmissionPlaceholder(text: string): boolean {
  const raw = String(text ?? '').trim();
  if (!raw) return false;
  return OMIT_WHOLE_RE.test(raw) || OMIT_INLINE_RE.test(raw);
}

const ASCII_ALNUM_ONLY_RE = /^[A-Za-z0-9]+$/;
/** 仅匹配平假名 / 片假名字母，严格排除 `・` (U+30FB)、`ー` (U+30FC) 等符号。 */
const KANA_LETTER_RUN_RE = /[\u3041-\u3096\u30a1-\u30fa]{2,}/u;
export const CPL_LIMITS: Record<'zh' | 'ja' | 'en', number> = {
  zh: 26,
  ja: 28,
  en: 52,
};

export interface GlossaryQaFinding {
  track: 'source' | 'target';
  detail: string;
  sample: string;
}

/**
 * 专名一致性检查（原文错写别名 + 译文固定译名）。
 * 先剥离 ASS/HTML 标签，再按长度降序将所有规范名替换为 `\u0000` 占位分隔符，
 * 防止多实体长短词子串互相切碎或误报。
 */
export function detectGlossaryIssues(
  srcText: string,
  trText: string | undefined,
  entities?: readonly GlossaryQaEntity[],
): GlossaryQaFinding[] {
  if (!entities?.length) return [];
  const srcVisible = visibleText(srcText);
  const trVisible = visibleText(trText ?? '');
  const srcTrim = srcVisible.trim();
  const trTrim = trVisible.trim();
  if (!srcTrim && !trTrim) return [];

  const canonicals = Array.from(
    new Set(
      entities
        .map((ent) => String(ent?.canonical ?? '').trim())
        .filter((val) => val.length > 0),
    ),
  ).sort((a, b) => b.length - a.length);

  let maskedSrc = srcVisible;
  for (const canonical of canonicals) {
    maskedSrc = maskedSrc.split(canonical).join('\u0000');
  }

  const findings: GlossaryQaFinding[] = [];
  const seen = new Set<string>();
  const push = (track: 'source' | 'target', detail: string, sample: string) => {
    const key = `${track}|${detail}`;
    if (seen.has(key)) return;
    seen.add(key);
    findings.push({ track, detail, sample });
  };

  for (const ent of entities) {
    const canonical = String(ent?.canonical ?? '').trim();
    if (!canonical) continue;

    if (srcTrim && ent.aliases?.length) {
      for (const rawAlias of ent.aliases) {
        const alias = String(rawAlias ?? '').trim();
        if (!alias || alias === canonical || plainLength(alias) < 2) continue;
        const matched = ASCII_ALNUM_ONLY_RE.test(alias)
          ? new RegExp(`(?<![A-Za-z0-9])${alias}(?![A-Za-z0-9])`).test(maskedSrc)
          : maskedSrc.includes(alias);
        if (matched) {
          push('source', `原文残留专名错写「${alias}」（规范：${canonical}）`, srcTrim);
        }
      }
    }

    const target = String(ent?.target ?? '').trim();
    if (trTrim && target && srcVisible.includes(canonical) && !trVisible.includes(target)) {
      push('target', `译文未命中固定译名「${target}」（对应原文：${canonical}）`, trTrim);
    }
  }

  return findings;
}

export interface UntranslatedFinding {
  detail: string;
  sample: string;
}

/** 漏翻（有效原文对应空译文）或中文译文残留连续 ≥ 2 个假名字母。 */
export function detectUntranslatedIssues(
  srcText: string,
  trText: string | undefined,
  targetLang?: string,
): UntranslatedFinding | null {
  const srcVisible = visibleText(srcText);
  const trVisible = visibleText(trText ?? '');
  const trTrim = trVisible.trim();
  if (weightedLength(srcVisible) > 0 && trTrim.length === 0) {
    return { detail: '译文为空（疑似漏翻）', sample: srcVisible.trim() };
  }
  if (
    trTrim.length > 0 &&
    String(targetLang || '').toLowerCase().startsWith('zh') &&
    KANA_LETTER_RUN_RE.test(trVisible)
  ) {
    return { detail: '中文译文残留假名（疑似未翻译）', sample: trTrim };
  }
  return null;
}

export interface CplFinding {
  length: number;
  limit: number;
  ratio: number;
  lang: 'zh' | 'ja' | 'en';
  sample: string;
}

/** 单行过长检测（剥离 ASS/HTML 标签，按可见码点数与语种温和阈值判定）。 */
export function detectCplIssues(rawText: string, langHint?: string): CplFinding | null {
  const lines = visibleText(rawText)
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  let best: CplFinding | null = null;
  for (const line of lines) {
    const length = plainLength(line);
    const lang = detectTrackLang(line, langHint);
    const limit = CPL_LIMITS[lang];
    if (length <= limit) continue;
    const ratio = length / limit;
    if (!best || ratio > best.ratio || (ratio === best.ratio && length > best.length)) {
      best = { length, limit, ratio, lang, sample: line };
    }
  }
  return best;
}

/**
 * 计算原地「切分」的落刀时间点：
 * - 若当前播放头落在 `(start + 0.1, end - 0.1)` 区间内，直接在播放头处切分；
 * - 否则取本句中点 `(start + end) / 2`；
 * - 字幕总长不足 0.12s 时不可切分，返回 null。
 */
export function chooseSplitTime(
  start: number,
  end: number,
  playhead: number,
): number | null {
  const s = Number(start);
  const e = Number(end);
  if (!Number.isFinite(s) || !Number.isFinite(e) || e - s < 0.12) return null;
  const margin = Math.min(0.1, (e - s) * 0.25);
  const p = Number(playhead);
  if (Number.isFinite(p) && p >= s + margin && p <= e - margin) {
    return round3(p);
  }
  return round3((s + e) / 2);
}

/**
 * 一次算出全部物理时间轴问题，按时间排序。
 *
 * 只报「超过推荐上限」的项：阈值见 `LANG_PROFILES` / `minGapMs`。空字幕不报
 * 闪轴（用户刚插入的空字幕本来就还没写内容）。
 * 支持传入平行译文轨 `opts.translations` 同步排查译文 CPS 超速与句内硬换行。
 */
const IN_PROGRESS_TAIL_MIN = 10;

export function timelineQaIssues(
  cues: readonly Cue[],
  opts: TimelineQaOptions = {},
): TimelineQaIssue[] {
  if (!cues.length) return [];
  const issues: TimelineQaIssue[] = [];
  const minGap = minGapMs(opts.fps);
  const translations = opts.translations;
  const checkNewlines = opts.checkNewlines !== false;
  const skipLongCardsForNewline = opts.skipLongCardsForNewline !== false;
  // 唯一默认 DLsite 官方规范：保留 opts.preset 签名兼容，内部统一按 DLsite 口径评估。
  const isDlsite = true;
  const profiles = DLSITE_LANG_PROFILES;
  const blocks = timeBlocks(cues);

  let lastTranslatedIdx = -1;
  const trailingBlankIndices: number[] = [];
  if (translations) {
    const limit = Math.min(cues.length, translations.length);
    for (let i = 0; i < limit; i += 1) {
      if (visibleText(String(translations[i] ?? '')).trim()) {
        lastTranslatedIdx = i;
      }
    }
    if (lastTranslatedIdx >= 0) {
      for (let i = lastTranslatedIdx + 1; i < limit; i += 1) {
        const srcRaw = String(cues[i]?.text ?? '');
        if (weightedLength(visibleText(srcRaw)) <= 0) continue;
        if (!visibleText(String(translations[i] ?? '')).trim()) {
          trailingBlankIndices.push(i);
        }
      }
    }
  }
  const collapseTrailingBlanks =
    lastTranslatedIdx >= 0 && trailingBlankIndices.length >= IN_PROGRESS_TAIL_MIN;

  for (const block of blocks) {
    const duration = Math.max(0, block.end - block.start);
    const text = textOf(cues, block.indices);
    const profile = profiles[detectLang(text)];

    // 原文同区间多行 + 平行译文轨分别按各自语言算阅读量，取「相对各自上限最紧」的那一行：
    // 这样中文译文超速（即使日文未超速）或英文译文超速都能准确抓出。
    const best: {
      cps: number;
      ratio: number;
      text: string;
      lang: keyof typeof LANG_PROFILES;
      track: 'source' | 'target';
    } = {
      cps: 0,
      ratio: 0,
      text: '',
      lang: 'zh',
      track: 'source',
    };

    const evalRow = (raw: string, track: 'source' | 'target', langHint?: string) => {
      const rowText = visibleText(raw).trim();
      if (!rowText) return;
      const rowLang = detectTrackLang(rowText, langHint);
      const rowProfile = profiles[rowLang];
      const reading = rowLang === 'en' ? plainLength(rowText) : weightedLength(rowText);
      const value = reading / Math.max(duration, MIN_CPS_DURATION);
      const ratio = value / rowProfile.cps;
      if (ratio > best.ratio || (ratio === best.ratio && value > best.cps)) {
        best.cps = value;
        best.ratio = ratio;
        best.text = rowText;
        best.lang = rowLang;
        best.track = track;
      }
    };

    for (const index of block.indices) {
      evalRow(cues[index]?.text ?? '', 'source');
      if (translations && index < translations.length) {
        const tr = translations[index];
        if (tr) evalRow(tr, 'target', opts.targetLang);
      }
    }
    const cpsProfile = profiles[best.lang];

    if (best.text && best.cps > cpsProfile.cps) {
      // 「明显读不完」= 超过 cpsHard（中文 16 / 日文 13 / 英文 28）。
      const severity: TimelineQaSeverity = best.cps > cpsProfile.cpsHard ? 'error' : 'warn';
      const prefix = best.track === 'target' ? '译文 · ' : '';
      issues.push({
        id: `cps:${block.start}:${block.end}`,
        kind: 'cps',
        severity,
        start: block.start,
        end: block.end,
        cue_index: block.indices[0],
        indices: [...block.indices],
        prev_indices: [],
        next_indices: [],
        text: best.text,
        detail: `${prefix}${best.cps.toFixed(1)} 字/秒 · ${cpsProfile.label}上限 ${cpsProfile.cps}（明显超速 ${cpsProfile.cpsHard}）`,
        track: best.track,
        fix: null,
        dismissible: true,
      });
    }

    if (text && duration > 0 && duration < profile.minDur) {
      issues.push({
        id: `flash:${block.start}:${block.end}`,
        kind: 'flash',
        severity: duration < profile.minDurHard ? 'error' : 'warn',
        start: block.start,
        end: block.end,
        cue_index: block.indices[0],
        indices: [...block.indices],
        prev_indices: [],
        next_indices: [],
        text,
        detail: isDlsite
          ? `只有 ${(duration * 1000).toFixed(0)}ms · DLsite 规范建议 ≥ ${(profile.minDur * 1000).toFixed(0)}ms`
          : `只有 ${(duration * 1000).toFixed(0)}ms · ${profile.label}建议 ≥ ${(profile.minDur * 1000).toFixed(0)}ms`,
        fix: null,
        dismissible: true,
      });
    }

    if (text && duration > profile.maxDur) {
      const staticHint = hasInlineNewline(text) || best.cps <= 6;
      issues.push({
        id: `ghost:${block.start}:${block.end}`,
        kind: 'ghost',
        severity: 'warn',
        start: block.start,
        end: block.end,
        cue_index: block.indices[0],
        indices: [...block.indices],
        prev_indices: [],
        next_indices: [],
        text,
        detail: isDlsite
          ? `${duration.toFixed(2)}s · 超过 ${profile.maxDur}s（DLsite 规范上限）`
          : staticHint
            ? `${duration.toFixed(2)}s · 超过 ${profile.maxDur}s（若是静态画面提示卡可直接忽略，否则建议切分）`
            : `${duration.toFixed(2)}s · 超过 ${profile.maxDur}s（建议在播放头切分成两条）`,
        fix: null,
        dismissible: true,
      });
    }

    if (checkNewlines && !(skipLongCardsForNewline && duration > profile.maxDur)) {
      let srcHasNl = false;
      let trHasNl = false;
      let trSample = '';
      for (const index of block.indices) {
        const srcText = String(cues[index]?.text ?? '');
        if (
          hasInlineNewline(srcText) &&
          !(isDlsite && isMultiSpeakerNewline(srcText))
        ) {
          srcHasNl = true;
        }
        if (translations && index < translations.length && hasInlineNewline(translations[index] ?? '')) {
          const trText = String(translations[index] ?? '');
          if (!(isDlsite && isMultiSpeakerNewline(trText))) {
            trHasNl = true;
            if (!trSample) trSample = trText.trim();
          }
        }
      }
      if (srcHasNl || trHasNl) {
        const nlTrack: 'source' | 'target' | 'both' =
          srcHasNl && trHasNl ? 'both' : srcHasNl ? 'source' : 'target';
        const nlDetail = isDlsite
          ? 'DLsite 规范原则禁止换行（仅多人同条对话以 "- " 开头时允许）'
          : nlTrack === 'both'
            ? '原文与译文含句内硬换行 · 建议合为单行（播放器与烧录器会自动折行）'
            : nlTrack === 'source'
              ? '原文含句内硬换行 · 建议合为单行（长句请拆条而非回车折行）'
              : '译文含句内硬换行 · 建议合为单行';
        issues.push({
          id: `newline:${block.start}:${block.end}`,
          kind: 'newline',
          severity: 'warn',
          start: block.start,
          end: block.end,
          cue_index: block.indices[0],
          indices: [...block.indices],
          prev_indices: [],
          next_indices: [],
          text: srcHasNl ? text : trSample,
          detail: nlDetail,
          track: nlTrack,
          fix: 'flatten',
          dismissible: true,
        });
      }
    }

    // DLsite 规范专属：字符合规（乱码 / 控制符 / 残留标签 / 译者署名 / 英文行全角标点）与省略占位词。
    if (isDlsite) {
      const charsetRows: { track: 'source' | 'target'; labels: string[]; sample: string }[] = [];
      let charsetFixable = false;
      const omitTracks: ('source' | 'target')[] = [];
      let omitSample = '';
      for (const index of block.indices) {
        const rows: { track: 'source' | 'target'; raw: string; langHint?: string }[] = [
          { track: 'source', raw: String(cues[index]?.text ?? '') },
        ];
        if (translations && index < translations.length && translations[index]) {
          rows.push({
            track: 'target',
            raw: String(translations[index] ?? ''),
            langHint: opts.targetLang,
          });
        }
        for (const row of rows) {
          const raw = row.raw;
          if (!raw.trim()) continue;
          const findings = detectCharsetIssues(raw, row.langHint);
          if (findings.length) {
            const labels: string[] = [];
            for (const finding of findings) {
              if (finding.fixable) charsetFixable = true;
              if (!labels.includes(finding.label)) labels.push(finding.label);
            }
            const existing = charsetRows.find((item) => item.track === row.track);
            if (existing) {
              for (const label of labels) {
                if (!existing.labels.includes(label)) existing.labels.push(label);
              }
            } else {
              charsetRows.push({ track: row.track, labels, sample: raw.trim() });
            }
          }
          if (detectOmissionPlaceholder(raw)) {
            if (!omitTracks.includes(row.track)) omitTracks.push(row.track);
            if (!omitSample) omitSample = raw.trim();
          }
        }
      }
      if (charsetRows.length) {
        const hasSrc = charsetRows.some((row) => row.track === 'source');
        const hasTr = charsetRows.some((row) => row.track === 'target');
        const charsetTrack: 'source' | 'target' | 'both' =
          hasSrc && hasTr ? 'both' : hasSrc ? 'source' : 'target';
        const detailParts = charsetRows.map((row) => {
          const prefix = row.track === 'target' ? '译文' : '原文';
          return `${prefix}：${row.labels.join('、')}`;
        });
        if (!charsetFixable) detailParts.push('需人工删改');
        issues.push({
          id: `charset:${block.start}:${block.end}`,
          kind: 'charset',
          severity: 'warn',
          start: block.start,
          end: block.end,
          cue_index: block.indices[0],
          indices: [...block.indices],
          prev_indices: [],
          next_indices: [],
          text: charsetRows[0].sample,
          detail: detailParts.join('；'),
          track: charsetTrack,
          fix: charsetFixable ? 'sanitize' : null,
          dismissible: true,
        });
      }
      if (omitTracks.length) {
        const omitTrack: 'source' | 'target' | 'both' =
          omitTracks.length > 1 ? 'both' : omitTracks[0];
        issues.push({
          id: `omit:${block.start}:${block.end}`,
          kind: 'omit',
          severity: 'warn',
          start: block.start,
          end: block.end,
          cue_index: block.indices[0],
          indices: [...block.indices],
          prev_indices: [],
          next_indices: [],
          text: omitSample || text,
          detail: '疑似省略占位词（DLsite 规范要求重复台词也需完整翻译，不可写「以下略/同上」）',
          track: omitTrack,
          fix: null,
          dismissible: true,
        });
      }
    }

    // 专名一致性、漏翻/残留假名、单行过长（standard 与 dlsite 预设均启用，均为可忽略 warn）。
    if (opts.glossaryEntities?.length) {
      let hasSrc = false;
      let hasTr = false;
      const details: string[] = [];
      let sample = '';
      for (const index of block.indices) {
        const srcRaw = String(cues[index]?.text ?? '');
        const trRaw =
          translations && index < translations.length ? String(translations[index] ?? '') : undefined;
        for (const finding of detectGlossaryIssues(srcRaw, trRaw, opts.glossaryEntities)) {
          if (finding.track === 'source') hasSrc = true;
          else hasTr = true;
          if (!details.includes(finding.detail)) details.push(finding.detail);
          if (!sample && finding.sample) sample = finding.sample;
        }
      }
      if (details.length) {
        const glossaryTrack: 'source' | 'target' | 'both' =
          hasSrc && hasTr ? 'both' : hasSrc ? 'source' : 'target';
        issues.push({
          id: `glossary:${block.start}:${block.end}`,
          kind: 'glossary',
          severity: 'warn',
          start: block.start,
          end: block.end,
          cue_index: block.indices[0],
          indices: [...block.indices],
          prev_indices: [],
          next_indices: [],
          text: sample || text,
          detail: details.join('；'),
          track: glossaryTrack,
          fix: null,
          dismissible: true,
        });
      }
    }

    if (translations) {
      const details: string[] = [];
      let sample = '';
      for (const index of block.indices) {
        if (index >= translations.length) continue;
        const srcRaw = String(cues[index]?.text ?? '');
        const trRaw = String(translations[index] ?? '');
        if (
          collapseTrailingBlanks &&
          index > lastTranslatedIdx &&
          !visibleText(trRaw).trim()
        ) {
          continue;
        }
        const finding = detectUntranslatedIssues(srcRaw, trRaw, opts.targetLang);
        if (finding) {
          if (!details.includes(finding.detail)) details.push(finding.detail);
          if (!sample && finding.sample) sample = finding.sample;
        }
      }
      if (details.length) {
        issues.push({
          id: `untranslated:${block.start}:${block.end}`,
          kind: 'untranslated',
          severity: 'warn',
          start: block.start,
          end: block.end,
          cue_index: block.indices[0],
          indices: [...block.indices],
          prev_indices: [],
          next_indices: [],
          text: sample || text,
          detail: details.join('；'),
          track: 'target',
          fix: null,
          dismissible: true,
        });
      }
    }

    let bestCpl: (CplFinding & { track: 'source' | 'target' }) | null = null;
    const considerCpl = (raw: string, track: 'source' | 'target', langHint?: string) => {
      const finding = detectCplIssues(raw, langHint);
      if (!finding) return;
      if (
        !bestCpl ||
        finding.ratio > bestCpl.ratio ||
        (finding.ratio === bestCpl.ratio && finding.length > bestCpl.length)
      ) {
        bestCpl = { ...finding, track };
      }
    };
    for (const index of block.indices) {
      considerCpl(String(cues[index]?.text ?? ''), 'source');
      if (translations && index < translations.length && translations[index]) {
        considerCpl(String(translations[index] ?? ''), 'target', opts.targetLang);
      }
    }
    if (bestCpl) {
      const hit = bestCpl as CplFinding & { track: 'source' | 'target' };
      const prefix = hit.track === 'target' ? '译文 · ' : '';
      issues.push({
        id: `cpl:${block.start}:${block.end}`,
        kind: 'cpl',
        severity: 'warn',
        start: block.start,
        end: block.end,
        cue_index: block.indices[0],
        indices: [...block.indices],
        prev_indices: [],
        next_indices: [],
        text: hit.sample,
        detail: `${prefix}单行过长（${hit.length} 字 · 上限 ${hit.limit}，建议切分以防多行遮挡）`,
        track: hit.track,
        fix: null,
        dismissible: true,
      });
    }
  }

  for (let i = 1; i < blocks.length; i += 1) {
    const prev = blocks[i - 1];
    const next = blocks[i];
    const deltaMs = Math.round((next.start - prev.end) * 1000);
    if (deltaMs < 0) {
      issues.push({
        id: `overlap:${prev.start}:${next.start}`,
        kind: 'overlap',
        severity: 'error',
        // 展示区间取「后一条开始 → 前一条结束」的正向区间（13.0→12.8 读起来是反的）
        start: next.start,
        end: prev.end,
        cue_index: next.indices[0],
        indices: [...prev.indices, ...next.indices],
        prev_indices: [...prev.indices],
        next_indices: [...next.indices],
        text: `${textOf(cues, prev.indices).slice(0, 24)} ／ ${textOf(cues, next.indices).slice(0, 24)}`,
        detail: `重叠 ${Math.abs(deltaMs)}ms · 后一条比前一条早开始`,
        fix: 'align',
        dismissible: false,
      });
    } else if (deltaMs > 0 && deltaMs < minGap) {
      issues.push({
        id: `gap:${prev.end}:${next.start}`,
        kind: 'gap',
        severity: 'warn',
        start: prev.end,
        end: next.start,
        cue_index: next.indices[0],
        indices: [...prev.indices, ...next.indices],
        prev_indices: [...prev.indices],
        next_indices: [...next.indices],
        text: `${textOf(cues, prev.indices).slice(0, 24)} ／ ${textOf(cues, next.indices).slice(0, 24)}`,
        detail: isDlsite
          ? `间隙仅 ${deltaMs}ms · 建议贴齐为 0ms 无缝衔接`
          : `间隙只有 ${deltaMs}ms · 短于 2 帧（${minGap}ms），播放器容易闪`,
        fix: 'align',
        dismissible: true,
      });
    }
  }

  if (collapseTrailingBlanks) {
    const firstIdx = trailingBlankIndices[0];
    const lastIdx = trailingBlankIndices[trailingBlankIndices.length - 1];
    const firstCue = cues[firstIdx];
    issues.push({
      id: `untranslated:tail:${firstIdx}:${lastIdx}`,
      kind: 'untranslated',
      severity: 'warn',
      start: firstCue.start,
      end: firstCue.end,
      cue_index: firstIdx,
      indices: [...trailingBlankIndices],
      prev_indices: [],
      next_indices: [],
      text: visibleText(String(firstCue.text ?? '')).trim(),
      detail: `尾部连续 ${trailingBlankIndices.length} 条尚未翻译（#${firstIdx + 1}–#${lastIdx + 1}）`,
      track: 'target',
      fix: null,
      dismissible: true,
    });
  }

  issues.sort((a, b) => a.start - b.start || a.kind.localeCompare(b.kind));
  return issues;
}

/** 各类问题的条数（面板徽章 / 筛选按钮用）。 */
export function timelineQaCounts(
  issues: readonly TimelineQaIssue[],
): Record<TimelineQaKind | 'total', number> {
  const counts: Record<TimelineQaKind | 'total', number> = {
    total: issues.length,
    cps: 0,
    flash: 0,
    ghost: 0,
    overlap: 0,
    gap: 0,
    newline: 0,
    charset: 0,
    omit: 0,
    glossary: 0,
    untranslated: 0,
    cpl: 0,
  };
  for (const issue of issues) counts[issue.kind] += 1;
  return counts;
}

export interface CueTimeChange {
  index: number;
  start: number;
  end: number;
}

/**
 * 「一键对齐」的落点：把碰撞 / 极短间隙改成**无缝衔接（0ms）**。
 *
 * - 间隙：把前一条的 out 点延到后一条的 in 点（后一条完全不动，节奏不被打断）；
 * - 碰撞：优先把前一条的 out 点收回到后一条的 in 点；收完会短于 200ms 时，
 *   改为把后一条的 in 点推到前一条的 out 点。两边都收不动（后一条被完全包住）
 *   时返回 null，让用户手动改。
 *
 * 只返回真正变化的下标，提交由调用方走一次整表替换（一步 ⌘Z）。
 */
export function planTimelineFix(
  issue: TimelineQaIssue,
  cues: readonly Cue[],
): CueTimeChange[] | null {
  if (issue.fix !== 'align' || issue.indices.length < 2) return null;
  const changes: CueTimeChange[] = [];
  const MIN_KEEP = 0.2;
  const seen = new Set<number>();
  const push = (index: number, start: number, end: number) => {
    if (seen.has(index)) return;
    seen.add(index);
    const cue = cues[index];
    if (!cue) return;
    const nextStart = round3(start);
    const nextEnd = round3(end);
    if (Math.abs(cue.start - nextStart) < 1e-6 && Math.abs(cue.end - nextEnd) < 1e-6) return;
    changes.push({ index, start: nextStart, end: nextEnd });
  };

  // 双语块的下标数量不固定，不能用「对半分」推前/后（两组各可能 1~3 行）。
  const prevIndices = issue.prev_indices;
  const nextIndices = issue.next_indices;
  const prev = cues[prevIndices[0]];
  const next = cues[nextIndices[0]];
  if (!prev || !next) return null;

  if (issue.kind === 'gap') {
    if (!(next.start > prev.end)) return null;
    for (const index of prevIndices) {
      const cue = cues[index];
      if (!cue) continue;
      push(index, cue.start, next.start);
    }
    return changes.length ? changes : null;
  }

  if (issue.kind === 'overlap') {
    const canShrinkPrev = next.start - prev.start >= MIN_KEEP;
    const canShrinkNext = next.end - prev.end >= MIN_KEEP;
    if (canShrinkPrev) {
      for (const index of prevIndices) {
        const cue = cues[index];
        if (!cue) continue;
        push(index, cue.start, next.start);
      }
    } else if (canShrinkNext) {
      for (const index of nextIndices) {
        const cue = cues[index];
        if (!cue) continue;
        push(index, prev.end, cue.end);
      }
    } else {
      return null;
    }
    return changes.length ? changes : null;
  }
  return null;
}

export interface CueTextChange {
  index: number;
  track: 'source' | 'target';
  text: string;
}

/**
 * 「一键净化」的落点：只对 `charset` 卡片涉及的条目做 `sanitizeCueText`，
 * 原文与译文同步计算；只返回真正变化的行（提交由调用方走一次整表替换，一步 ⌘Z）。
 * 译者署名不在净化范围内（`sanitizeCueText` 不会删正文），需要人工删改。
 */
export function planCharsetFix(
  issue: TimelineQaIssue,
  cues: readonly Cue[],
  opts: { translations?: readonly string[]; targetLang?: string } = {},
): CueTextChange[] {
  if (issue.kind !== 'charset') return [];
  const changes: CueTextChange[] = [];
  for (const index of issue.indices) {
    const cue = cues[index];
    if (cue) {
      const next = sanitizeCueText(cue.text, undefined);
      if (next !== cue.text) changes.push({ index, track: 'source', text: next });
    }
    const tr =
      opts.translations && index < opts.translations.length
        ? opts.translations[index]
        : undefined;
    if (tr != null) {
      const next = sanitizeCueText(tr, opts.targetLang);
      if (next !== tr) changes.push({ index, track: 'target', text: next });
    }
  }
  return changes;
}

export interface BatchTimelineFixPlan {
  changes: CueTimeChange[];
  fixedOverlaps: number;
  fixedGaps: number;
  skipped: number;
}

/**
 * 「一键对齐全部」：顺序扫描相邻块，一次性消除所有可自动收拢的重叠与极短间隙（0ms 无缝衔接）。
 *
 * 顺序推进可妥善处理 A-B-C 链式重叠/间隙，避免同下标在一次提交中被相互覆盖。
 */
export function planAllTimelineFixes(
  cues: readonly Cue[],
  opts: TimelineQaOptions = {},
): BatchTimelineFixPlan {
  if (cues.length < 2) {
    return { changes: [], fixedOverlaps: 0, fixedGaps: 0, skipped: 0 };
  }
  const minGap = minGapMs(opts.fps);
  const MIN_KEEP = 0.2;
  const working = timeBlocks(cues).map((block) => ({
    start: block.start,
    end: block.end,
    indices: [...block.indices],
  }));

  let fixedOverlaps = 0;
  let fixedGaps = 0;
  let skipped = 0;

  for (let i = 1; i < working.length; i += 1) {
    const prev = working[i - 1];
    const next = working[i];
    const deltaMs = Math.round((next.start - prev.end) * 1000);
    if (deltaMs > 0 && deltaMs < minGap) {
      prev.end = next.start;
      fixedGaps += 1;
    } else if (deltaMs < 0) {
      const canShrinkPrev = next.start - prev.start >= MIN_KEEP;
      const canShrinkNext = next.end - prev.end >= MIN_KEEP;
      if (canShrinkPrev) {
        prev.end = next.start;
        fixedOverlaps += 1;
      } else if (canShrinkNext) {
        next.start = prev.end;
        fixedOverlaps += 1;
      } else {
        skipped += 1;
      }
    }
  }

  const byIndex = new Map<number, CueTimeChange>();
  for (const block of working) {
    const nextStart = round3(block.start);
    const nextEnd = round3(block.end);
    for (const index of block.indices) {
      const orig = cues[index];
      if (!orig) continue;
      if (Math.abs(orig.start - nextStart) < 1e-6 && Math.abs(orig.end - nextEnd) < 1e-6) {
        continue;
      }
      byIndex.set(index, { index, start: nextStart, end: nextEnd });
    }
  }
  const changes = [...byIndex.values()].sort((a, b) => a.index - b.index);
  return { changes, fixedOverlaps, fixedGaps, skipped };
}
