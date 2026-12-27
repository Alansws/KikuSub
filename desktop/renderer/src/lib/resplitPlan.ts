/**
 * 单句或连续多句选区按播放头重断为两句（1..N → 2）的纯逻辑模块（零 runes）。
 *
 * 供 `cueResplit.svelte.ts` 与 `node --test` 共用。
 */

import type { Cue } from './api';

export type ResplitPlan =
  | { ok: false; reason: string }
  | {
      ok: true;
      kind: 'gap';
      first: number;
      last: number;
      beforeIndices: number[];
      afterIndices: number[];
      at: number;
    }
  | {
      ok: true;
      kind: 'mid-cue';
      first: number;
      last: number;
      splitIndex: number;
      beforeIndices: number[];
      afterIndices: number[];
      ratio: number;
      at: number;
    };

/** 与后端 `core/subtitles.py::join_cue_texts` 严格同口径的文本拼接。 */
export function joinCueTexts(parts: readonly string[]): string {
  let out = '';
  for (const raw of parts) {
    const text = String(raw ?? '').trim();
    if (!text) continue;
    if (!out) {
      out = text;
      continue;
    }
    const prev = out[out.length - 1];
    const next = text[0];
    if (/[A-Za-z0-9]/.test(prev) && /[A-Za-z0-9]/.test(next)) {
      out += ` ${text}`;
    } else {
      out += text;
    }
  }
  return out;
}

/** 使用浏览器内置 `Intl.Segmenter('ja', { granularity: 'word' })` 切分日语词块。 */
export function segmentJaWords(text: string): string[] {
  if (!text) return [];
  if (typeof Intl !== 'undefined' && typeof Intl.Segmenter === 'function') {
    const seg = new Intl.Segmenter('ja', { granularity: 'word' });
    const chunks = Array.from(seg.segment(text), (s) => s.segment).filter((s) => s.length > 0);
    if (chunks.length === 1 && Array.from(text).length >= 2) {
      return Array.from(text);
    }
    return chunks;
  }
  return Array.from(text);
}

/** 面向中/英译文的轻量词块切分（按标点/空白分块，无标点短句回退到词切分）。 */
export function segmentTranslationTokens(text: string): string[] {
  if (!text) return [];
  if (/[\s，。、！？；：…—,.!?;:]/.test(text)) {
    const matches = text.match(
      /[^\s，。、！？；：…—,.!?;:]+[\s，。、！？；：…—,.!?;:]*|[\s，。、！？；：…—,.!?;:]+/g,
    );
    if (matches && matches.length >= 2) return matches;
  }
  if (typeof Intl !== 'undefined' && typeof Intl.Segmenter === 'function') {
    const seg = new Intl.Segmenter('zh', { granularity: 'word' });
    const chunks = Array.from(seg.segment(text), (s) => s.segment).filter((s) => s.length > 0);
    if (chunks.length === 1 && Array.from(text).length >= 2) {
      return Array.from(text);
    }
    return chunks;
  }
  return Array.from(text);
}

/** 按播放头在句中的时间比例，预定位到最接近的词块边界索引。 */
export function defaultChunkSplitIndex(chunks: readonly string[], ratio: number): number {
  if (chunks.length === 0) return 0;
  const r = Math.max(0, Math.min(1, ratio));
  if (chunks.length === 1) return r < 0.5 ? 0 : 1;
  const totalChars = chunks.reduce((sum, c) => sum + c.length, 0);
  if (totalChars <= 0) return 1;
  const target = Math.round(totalChars * r);
  let acc = 0;
  let bestIdx = 1;
  let bestDiff = Number.POSITIVE_INFINITY;
  for (let i = 1; i < chunks.length; i += 1) {
    acc += chunks[i - 1].length;
    const diff = Math.abs(acc - target);
    if (diff < bestDiff) {
      bestDiff = diff;
      bestIdx = i;
    }
  }
  return bestIdx;
}

/** 规划 1..N → 2 重断方案（空隙直切 `gap` 或句中切分 `mid-cue`）。 */
export function planResplit(
  cues: readonly Cue[],
  indices: readonly number[],
  playTime: number,
  minGap = 0.05,
): ResplitPlan {
  const ordered = [...new Set(indices.map((i) => Math.trunc(i)))].sort((a, b) => a - b);
  if (ordered.length < 1) {
    return { ok: false, reason: '请先选中至少 1 条连续字幕' };
  }
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  if (first < 0 || last >= cues.length) {
    return { ok: false, reason: '选区下标越界' };
  }
  for (let i = 1; i < ordered.length; i += 1) {
    if (ordered[i] !== ordered[i - 1] + 1) {
      return { ok: false, reason: '选中的字幕不连续，无法重断为两句' };
    }
  }

  let spanStart = Number.POSITIVE_INFINITY;
  let spanEnd = Number.NEGATIVE_INFINITY;
  for (const i of ordered) {
    spanStart = Math.min(spanStart, cues[i].start);
    spanEnd = Math.max(spanEnd, cues[i].end);
  }
  const at = Math.round(playTime * 1000) / 1000;
  if (at - spanStart < minGap || spanEnd - at < minGap) {
    return {
      ok: false,
      reason:
        ordered.length === 1
          ? `播放头需落在当前字幕内部（距两端至少 ${minGap}s）`
          : `播放头需落在选区内部（距两端至少 ${minGap}s）`,
    };
  }

  const selectedRanges = new Set(ordered.map((i) => `${cues[i].start}:${cues[i].end}`));
  if (selectedRanges.size !== ordered.length) {
    return { ok: false, reason: '同一时间区间有多条字幕，无法重断为两句' };
  }
  for (let j = 0; j < cues.length; j += 1) {
    if (j >= first && j <= last) continue;
    const c = cues[j];
    if (c.start >= spanStart && c.end <= spanEnd && selectedRanges.has(`${c.start}:${c.end}`)) {
      return { ok: false, reason: '同一时间区间有多条字幕，无法重断为两句' };
    }
  }

  const inside = ordered.filter((i) => cues[i].start < at && at < cues[i].end);
  if (inside.length === 0) {
    const beforeIndices = ordered.filter((i) => cues[i].end <= at + 1e-6);
    const beforeSet = new Set(beforeIndices);
    const afterIndices = ordered.filter((i) => !beforeSet.has(i));
    return { ok: true, kind: 'gap', first, last, beforeIndices, afterIndices, at };
  }

  let splitIndex = inside[0];
  let bestDist = Number.POSITIVE_INFINITY;
  for (const i of inside) {
    const mid = (cues[i].start + cues[i].end) / 2;
    const dist = Math.abs(mid - at);
    if (dist < bestDist) {
      bestDist = dist;
      splitIndex = i;
    }
  }

  const beforeIndices: number[] = [];
  const afterIndices: number[] = [];
  for (const i of ordered) {
    if (i === splitIndex) continue;
    if (cues[i].end <= at + 1e-6) {
      beforeIndices.push(i);
    } else if (cues[i].start >= at - 1e-6) {
      afterIndices.push(i);
    } else {
      const mid = (cues[i].start + cues[i].end) / 2;
      if (mid <= at) beforeIndices.push(i);
      else afterIndices.push(i);
    }
  }

  const targetCue = cues[splitIndex];
  const ratio = (at - targetCue.start) / Math.max(targetCue.end - targetCue.start, 0.001);
  return {
    ok: true,
    kind: 'mid-cue',
    first,
    last,
    splitIndex,
    beforeIndices,
    afterIndices,
    ratio: Math.max(0, Math.min(1, ratio)),
    at,
  };
}

/** 根据切分方案与当前词块边界拼出前后两句的原文（及可选的当前语种译文）。 */
export function buildResplitTexts(
  cues: readonly Cue[],
  plan: Extract<ResplitPlan, { ok: true }>,
  splitChunks: readonly string[],
  splitPos: number,
  trTexts?: readonly string[],
  trChunks?: readonly string[],
  trSplitPos?: number,
): { leftText: string; rightText: string; leftTr?: string; rightTr?: string } {
  if (plan.kind === 'gap') {
    const leftText = joinCueTexts(plan.beforeIndices.map((i) => cues[i].text));
    const rightText = joinCueTexts(plan.afterIndices.map((i) => cues[i].text));
    if (!trTexts) return { leftText, rightText };
    const leftTr = joinCueTexts(plan.beforeIndices.map((i) => trTexts[i] ?? ''));
    const rightTr = joinCueTexts(plan.afterIndices.map((i) => trTexts[i] ?? ''));
    return { leftText, rightText, leftTr, rightTr };
  }

  const pos = Math.max(0, Math.min(splitChunks.length, splitPos));
  const leftMid = splitChunks.slice(0, pos).join('');
  const rightMid = splitChunks.slice(pos).join('');
  const leftText = joinCueTexts([...plan.beforeIndices.map((i) => cues[i].text), leftMid]);
  const rightText = joinCueTexts([rightMid, ...plan.afterIndices.map((i) => cues[i].text)]);
  if (!trTexts) return { leftText, rightText };

  if (trChunks && trSplitPos !== undefined) {
    const tPos = Math.max(0, Math.min(trChunks.length, trSplitPos));
    const leftMidTr = trChunks.slice(0, tPos).join('');
    const rightMidTr = trChunks.slice(tPos).join('');
    const leftTr = joinCueTexts([...plan.beforeIndices.map((i) => trTexts[i] ?? ''), leftMidTr]);
    const rightTr = joinCueTexts([rightMidTr, ...plan.afterIndices.map((i) => trTexts[i] ?? '')]);
    return { leftText, rightText, leftTr, rightTr };
  }

  const leftTr = joinCueTexts([
    ...plan.beforeIndices.map((i) => trTexts[i] ?? ''),
    trTexts[plan.splitIndex] ?? '',
  ]);
  const rightTr = joinCueTexts(plan.afterIndices.map((i) => trTexts[i] ?? ''));
  return { leftText, rightText, leftTr, rightTr };
}
