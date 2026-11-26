/**
 * 时间轴物理可读性 QA（纯函数）。
 *
 * 质检待核原来只抓「模型听写不确定」（气声、漏句、幻觉），但专业字幕组交片前
 * 还要排查「观众能不能看清、播放器会不会闪」：
 *
 * 1. **阅读速度超 CPS**：单位时间字数过多。中文 / 日文用「视觉字权」计数——
 *    汉字 / 假名各 1，拉丁词 2.5，数字 0.5，标点与空白不计（与
 *    `MontageSubs/subtitle-translator` 的 `weighted` 口径一致）；英文用全字符数。
 * 2. **闪轴 / 死轴**：显示时间太短来不及读，或单条空挂太久没有切分。
 * 3. **碰撞 / 极短间隙**：相邻字幕时间重叠，或间隙只有几十毫秒（播放器容易闪）。
 *
 * 阈值来自 Netflix 各语种时间轴规范（中文 9 cps / 日文 4 cps / 英文 20 cps、
 * 最短 5/6s（日文 500ms）、最长 7s、间隙 ≥2 帧）与字幕组通行口径，取「超过
 * 推荐上限才报」的一档，避免每句都报、把队列淹掉。
 *
 * 零运行时依赖（只 import 类型），`node --test` 可直接加载。
 */
import type { Cue } from './api';

export type TimelineQaKind = 'cps' | 'flash' | 'ghost' | 'overlap' | 'gap';
export type TimelineQaSeverity = 'warn' | 'error';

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
  /** 数值说明，例如 `11.4 字/秒 · 上限 9`。 */
  detail: string;
  /** 修复动作的键：`overlap` / `gap` 可一键对齐，其余为 null。 */
  fix: 'align' | null;
}

export interface TimelineQaOptions {
  /** 帧率：间隙阈值按「2 帧」换算（24fps → 83ms，25 → 80，30 → 67）。 */
  fps?: number;
}

interface LangProfile {
  /** 超过它算「超速」（warn）。 */
  cps: number;
  /** 超过它算「明显超速」（error）。 */
  cpsHard: number;
  /** 最短显示时间（秒）。 */
  minDur: number;
  /** 最长显示时间（秒）；超过 = 死轴 / 该切了。 */
  maxDur: number;
  /** 展示用的语言标签。 */
  label: string;
}

/**
 * 三档语种阈值。中文 / 日文来自 Netflix 简体中文与日文时间轴规范（其中日文
 * 最短 500ms 是官方值，比中文 / 英文的 833ms 更短：日语信息密度高），英文沿用
 * 20 cps。`cps` 是「推荐上限」，超过才报；`cpsHard` 是「明显读不完」。
 */
export const LANG_PROFILES: Record<'zh' | 'ja' | 'en', LangProfile> = {
  zh: { cps: 11, cpsHard: 13, minDur: 0.7, maxDur: 7, label: '中文' },
  ja: { cps: 6, cpsHard: 8, minDur: 0.5, maxDur: 7, label: '日文' },
  en: { cps: 20, cpsHard: 25, minDur: 0.7, maxDur: 7, label: '英文' },
};

/** 对照展示用：规范推荐（不是报警线）。 */
export const LANG_TARGETS: Record<'zh' | 'ja' | 'en', number> = {
  zh: 9,
  ja: 4,
  en: 17,
};

export const KIND_META: Record<
  TimelineQaKind,
  { label: string; short: string; icon: string }
> = {
  cps: { label: '阅读速度超标', short: '阅读速度', icon: '跑' },
  flash: { label: '闪轴（太短）', short: '闪轴', icon: '闪' },
  ghost: { label: '死轴（太长）', short: '死轴', icon: '长' },
  overlap: { label: '时间轴碰撞', short: '碰撞', icon: '叠' },
  gap: { label: '间隙过短', short: '间隙', icon: '隙' },
};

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

const PUNCT_OR_SPACE = /[\s\p{P}\p{S}]/u;
const LATIN_LETTER = /[A-Za-z]/;
const ASCII_DIGIT = /[0-9]/;

/**
 * 「视觉字数」：一个汉字 / 假名 = 1，一个拉丁词 = 2.5，一个数字 = 0.5，
 * 标点与空白 = 0。
 *
 * 为什么不直接数 `text.length`：`1,000` 是 5 个字符、`Thank you` 是 9 个字符，
 * 但观众一眼扫过去的「阅读量」和 5 个汉字完全不是一个量级；不折算的话英文
 * 字幕会永远被判超速。
 */
export function weightedLength(text: string): number {
  const value = String(text || '');
  let total = 0;
  let i = 0;
  while (i < value.length) {
    const ch = value[i];
    if (LATIN_LETTER.test(ch)) {
      // 连续 ASCII 字母算一个词，词长不影响阅读量（词是整体认读的）。
      let j = i + 1;
      while (j < value.length && (LATIN_LETTER.test(value[j]) || value[j] === "'")) j += 1;
      total += 2.5;
      i = j;
      continue;
    }
    if (ASCII_DIGIT.test(ch)) {
      total += 0.5;
      i += 1;
      continue;
    }
    if (PUNCT_OR_SPACE.test(ch)) {
      i += 1;
      continue;
    }
    total += 1;
    i += 1;
  }
  return total;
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

/**
 * 一次算出全部物理时间轴问题，按时间排序。
 *
 * 只报「超过推荐上限」的项：阈值见 `LANG_PROFILES` / `minGapMs`。空字幕不报
 * 闪轴（用户刚插入的空字幕本来就还没写内容）。
 */
export function timelineQaIssues(
  cues: readonly Cue[],
  opts: TimelineQaOptions = {},
): TimelineQaIssue[] {
  if (!cues.length) return [];
  const issues: TimelineQaIssue[] = [];
  const minGap = minGapMs(opts.fps);
  const blocks = timeBlocks(cues);

  for (const block of blocks) {
    const duration = Math.max(0, block.end - block.start);
    const text = textOf(cues, block.indices);
    const profile = LANG_PROFILES[detectLang(text)];

    // 双语同区间的两行要**各自**按自己的语言算阅读量，取最紧的那一行：
    // 只算第一行会让中文译文「超速」永远看不见。英文按全字符数（Netflix 拉丁
    // 口径），CJK 按视觉字权计——两套口径不能混。
    let cps = 0;
    let cpsText = '';
    let cpsLang: keyof typeof LANG_PROFILES = 'zh';
    for (const index of block.indices) {
      const rowText = String(cues[index]?.text ?? '').trim();
      if (!rowText) continue;
      const rowLang = detectLang(rowText);
      const reading =
        rowLang === 'en'
          ? rowText.replace(/\s+/gu, ' ').trim().length
          : weightedLength(rowText);
      const value = reading / Math.max(duration, MIN_CPS_DURATION);
      if (value > cps) {
        cps = value;
        cpsText = rowText;
        cpsLang = rowLang;
      }
    }
    const cpsProfile = LANG_PROFILES[cpsLang];

    if (cpsText && cps > cpsProfile.cps) {
      const severity: TimelineQaSeverity = cps > cpsProfile.cpsHard ? 'error' : 'warn';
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
        text: cpsText,
        detail: `${cps.toFixed(1)} 字/秒 · ${cpsProfile.label}上限 ${cpsProfile.cps}（推荐 ${LANG_TARGETS[cpsLang]}）`,
        fix: null,
      });
    }

    if (text && duration > 0 && duration < profile.minDur) {
      issues.push({
        id: `flash:${block.start}:${block.end}`,
        kind: 'flash',
        severity: duration < profile.minDur * 0.5 ? 'error' : 'warn',
        start: block.start,
        end: block.end,
        cue_index: block.indices[0],
        indices: [...block.indices],
        prev_indices: [],
        next_indices: [],
        text,
        detail: `只有 ${(duration * 1000).toFixed(0)}ms · ${profile.label}建议 ≥ ${(profile.minDur * 1000).toFixed(0)}ms`,
        fix: null,
      });
    }

    if (text && duration > profile.maxDur) {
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
        detail: `${duration.toFixed(2)}s · 建议 ≤ ${profile.maxDur}s（长句该切了）`,
        fix: null,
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
        detail: `间隙只有 ${deltaMs}ms · 短于 2 帧（${minGap}ms），播放器容易闪`,
        fix: 'align',
      });
    }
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
