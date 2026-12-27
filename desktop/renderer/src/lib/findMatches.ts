/**
 * 查找与替换的命中计算（纯函数，从 ReviewView 抽出）。
 *
 * 屏幕上需要的东西只有四样：所有命中、被跳过的命中、当前这一处的序号、以及
 * 删除线要用的起点集合。它们全是 `{query, caseSensitive, cues, translations,
 * skipped}` 的函数，没有任何 DOM 或响应式依赖——放在 lib 里才能单测，
 * 也才能让核对台组件继续只做「渲染 + 事件」。
 */

export type FindTrack = 'source' | 'target';

export interface FindHit {
  cue: number;
  track: FindTrack;
  /** 命中在文本里的起点（字符偏移）。 */
  start: number;
  end: number;
}

/**
 * 本轮查找里被「跳过」的命中点。
 *
 * 只认 (条 / 轨 / 起点)，不写字幕、不进历史。替换掉同一句里更靠前的命中时，
 * `shiftFindAnchors` 会把后面这些锚点一起平移，跳过标记不会因为字符前移而失效。
 */
export interface FindSkipAnchor {
  cue: number;
  track: FindTrack;
  start: number;
}

/** 转义成 RegExp 字面量：查找词里的 `.` `*` 都不能当通配符。 */
export function escapeRe(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function findHitKey(hit: FindSkipAnchor): string {
  return `${hit.cue}:${hit.track}:${hit.start}`;
}

/**
 * 收集所有命中（含被跳过的）。
 *
 * `translationAt(index)` 由调用方提供：译文轨存在 `app.translations[lang]`，
 * 不是 cue 的字段；传空串表示这条没有译文。
 */
export function collectFindHits(
  cues: { text: string }[],
  tracks: FindTrack[],
  query: string,
  caseSensitive: boolean,
  translationAt: (index: number) => string,
): FindHit[] {
  const hits: FindHit[] = [];
  if (!query) return hits;
  const flags = caseSensitive ? 'g' : 'gi';
  const source = escapeRe(query);
  cues.forEach((cue, index) => {
    for (const track of tracks) {
      const text = track === 'source' ? cue.text : translationAt(index);
      if (!text) continue;
      const re = new RegExp(source, flags);
      let found: RegExpExecArray | null;
      while ((found = re.exec(text)) !== null) {
        hits.push({
          cue: index,
          track,
          start: found.index,
          end: found.index + found[0].length,
        });
        // 空匹配（例如查找词被删成空）会把 lastIndex 卡住：手动前进一格
        if (found[0].length === 0) re.lastIndex += 1;
      }
    }
  });
  return hits;
}

/** 待处理命中：跳过的不再参与上一处/下一处/替换。 */
export function filterSkippedHits(hits: FindHit[], skippedKeys: Set<string>): FindHit[] {
  if (!skippedKeys.size) return hits;
  return hits.filter((hit) => !skippedKeys.has(findHitKey(hit)));
}

/** 被跳过的命中数（查找栏的「已跳过 N 处」）。 */
export function countSkippedHits(hits: FindHit[], skippedKeys: Set<string>): number {
  let count = 0;
  for (const hit of hits) {
    if (skippedKeys.has(findHitKey(hit))) count += 1;
  }
  return count;
}

/** 某一轨里被跳过的起点，渲染删除线用；单行字幕与原文下标一致。 */
export function skippedStartsByCueTrack(
  skipped: FindSkipAnchor[],
): Map<string, Set<number>> {
  const map = new Map<string, Set<number>>();
  for (const anchor of skipped) {
    const key = `${anchor.cue}:${anchor.track}`;
    let starts = map.get(key);
    if (!starts) {
      starts = new Set();
      map.set(key, starts);
    }
    starts.add(anchor.start);
  }
  return map;
}

/**
 * 当前命中在**原始命中列表**里的序号：同一句里可能有「已跳过」的同词，
 * 只点亮当前这一处就不能用过滤后的下标。
 */
export function ordinalOfHit(rawHits: FindHit[], hit: FindHit): number {
  let ordinal = 0;
  for (const raw of rawHits) {
    if (raw.cue !== hit.cue || raw.track !== hit.track) continue;
    if (raw.start === hit.start) break;
    ordinal += 1;
  }
  return ordinal;
}

/**
 * 一条字幕文本被切成「命中 / 未命中」片段（表格每行渲染 <span> 用）。
 *
 * `track` 决定这条文本是否在当前搜索范围内：原文模式下不点亮译文行，
 * 译文模式下不点亮原文行，双语两条都点亮。`currentOrdinal` 是当前命中在这条轨里
 * 的第几个（按显示文本数），只点亮那一处；`skipped` 是本轮跳过的起点集合，
 * 用于给它们加删除线。
 */
export interface FindSegment {
  text: string;
  hit: boolean;
  /** 当前正在处理的这一处（仅一处为 true）。 */
  cur: boolean;
  /** 本轮已跳过。 */
  skipped: boolean;
}

export interface HighlightContext {
  /** 查找栏是否开着：关着就别给整表套正则。 */
  open: boolean;
  query: string;
  caseSensitive: boolean;
  /** 本次查找覆盖的轨；不在其中的轨一律不点亮。 */
  tracks: FindTrack[];
}

function plainSegment(text: string): FindSegment {
  return { text, hit: false, cur: false, skipped: false };
}

export function highlightSegments(
  text: string,
  track: FindTrack,
  currentOrdinal: number,
  skipped: Set<number> | undefined,
  ctx: HighlightContext,
): FindSegment[] {
  const query = ctx.query;
  if (!ctx.open || !query || !ctx.tracks.includes(track)) {
    return [plainSegment(text)];
  }
  const re = new RegExp(escapeRe(query), ctx.caseSensitive ? 'g' : 'gi');
  const parts: FindSegment[] = [];
  let last = 0;
  let ordinal = 0;
  let found: RegExpExecArray | null;
  while ((found = re.exec(text)) !== null) {
    if (found.index > last) parts.push(plainSegment(text.slice(last, found.index)));
    parts.push({
      text: found[0],
      hit: true,
      cur: ordinal === currentOrdinal,
      skipped: skipped?.has(found.index) ?? false,
    });
    ordinal += 1;
    last = found.index + found[0].length;
    if (found[0].length === 0) re.lastIndex += 1;
  }
  if (last < text.length) parts.push(plainSegment(text.slice(last)));
  return parts.length ? parts : [plainSegment(text)];
}

const TRACK_ORDER: Record<FindTrack, number> = { source: 0, target: 1 };

/**
 * 单处替换后定位下一处「待处理」命中：严格跳到被替换区间 [start, start + inserted)
 * 之后，再按 cue → track → start 顺序找；找不到就回绕到列表头。
 *
 * 调用方传入的 nextHits 必须已经排除 skipped 与 consumed（本轮因替换新产生的命中），
 * 否则回绕会落回刚写入的替换文本，造成「棒 → 肉棒」越替越长。
 */
export function nextHitIndexAfterReplace(
  nextHits: readonly FindHit[],
  replaced: Pick<FindHit, 'cue' | 'track' | 'start'>,
  insertedLength: number,
): { pos: number; wrapped: boolean } {
  if (!nextHits.length) return { pos: 0, wrapped: false };
  const afterOffset = replaced.start + Math.max(0, insertedLength);
  const repTrackOrder = TRACK_ORDER[replaced.track];
  const idx = nextHits.findIndex((m) => {
    if (m.cue !== replaced.cue) return m.cue > replaced.cue;
    const mTrackOrder = TRACK_ORDER[m.track];
    if (mTrackOrder !== repTrackOrder) return mTrackOrder > repTrackOrder;
    return m.start >= afterOffset;
  });
  if (idx >= 0) return { pos: idx, wrapped: false };
  return { pos: 0, wrapped: true };
}

/** 单处替换造成文本位移后，平移同一 cue/track 里位于替换点之后的锚点。 */
export function shiftAnchorsAfterReplace(
  anchors: FindSkipAnchor[],
  cue: number,
  track: FindTrack,
  at: number,
  removed: number,
  inserted: number,
): FindSkipAnchor[] {
  if (!anchors.length) return anchors;
  const delta = inserted - removed;
  if (!delta) return anchors;
  let changed = false;
  const next = anchors.map((anchor) => {
    if (anchor.cue !== cue || anchor.track !== track) return anchor;
    if (anchor.start <= at) return anchor;
    changed = true;
    return { ...anchor, start: Math.max(at, anchor.start + delta) };
  });
  return changed ? next : anchors;
}

/** 整批替换后按替换前命中的累计位移重定位锚点（skipped 与 consumed 共用）。 */
export function reseatAnchorsAfterReplaceAll(
  anchors: FindSkipAnchor[],
  hits: readonly FindHit[],
  inserted: number,
): FindSkipAnchor[] {
  if (!anchors.length || !hits.length) return anchors;
  const byTrack = new Map<string, FindHit[]>();
  for (const hit of hits) {
    const key = `${hit.cue}:${hit.track}`;
    const list = byTrack.get(key);
    if (list) list.push(hit);
    else byTrack.set(key, [hit]);
  }
  let changed = false;
  const next = anchors.map((anchor) => {
    let shift = 0;
    for (const hit of byTrack.get(`${anchor.cue}:${anchor.track}`) ?? []) {
      if (hit.start < anchor.start) shift += inserted - (hit.end - hit.start);
    }
    if (!shift) return anchor;
    changed = true;
    return { ...anchor, start: Math.max(0, anchor.start + shift) };
  });
  return changed ? next : anchors;
}

/**
 * 刚写入的替换区间 [replaced.start, replaced.start + insertedLength) 重叠的新命中。
 * 用半开区间相交（hit.start < end && hit.end > replaced.start）而非仅判起点，
 * 这样左跨界新拼出的命中（如 aab 里 ab → bb 得 abb，新 ab 在 [0,2) 与写入区间 [1,3) 重叠）
 * 也会被标记为 consumed，而紧邻未受影响的旧命中（hit.end === replaced.start 或 hit.start === end）不会误伤。
 */
export function replacementHitAnchors(
  rawHits: readonly FindHit[],
  replaced: Pick<FindHit, 'cue' | 'track' | 'start'>,
  insertedLength: number,
): FindSkipAnchor[] {
  if (insertedLength <= 0) return [];
  const end = replaced.start + insertedLength;
  const out: FindSkipAnchor[] = [];
  for (const hit of rawHits) {
    if (hit.cue !== replaced.cue || hit.track !== replaced.track) continue;
    if (hit.start < end && hit.end > replaced.start) {
      out.push({ cue: hit.cue, track: hit.track, start: hit.start });
    }
  }
  return out;
}

/**
 * 整批替换后，所有与新写入替换区间有重叠的新命中（同上，采用半开区间相交）。
 * prevHits 是替换前实际替换掉的命中，必须按 (cue, track, start) 升序（matches 天然满足）。
 */
export function replacementHitAnchorsAfterReplaceAll(
  prevHits: readonly FindHit[],
  nextHits: readonly FindHit[],
  insertedLength: number,
): FindSkipAnchor[] {
  if (insertedLength <= 0 || !prevHits.length) return [];
  const deltaByTrack = new Map<string, number>();
  const ranges: Array<{ cue: number; track: FindTrack; start: number; end: number }> = [];
  for (const hit of prevHits) {
    const key = `${hit.cue}:${hit.track}`;
    const delta = deltaByTrack.get(key) ?? 0;
    const start = hit.start + delta;
    ranges.push({ cue: hit.cue, track: hit.track, start, end: start + insertedLength });
    deltaByTrack.set(key, delta + insertedLength - (hit.end - hit.start));
  }
  const out: FindSkipAnchor[] = [];
  for (const hit of nextHits) {
    if (
      ranges.some(
        (r) =>
          r.cue === hit.cue &&
          r.track === hit.track &&
          hit.start < r.end &&
          hit.end > r.start,
      )
    ) {
      out.push({ cue: hit.cue, track: hit.track, start: hit.start });
    }
  }
  return out;
}

/** 合并锚点列表并按 findHitKey 去重（保持 a 的顺序在前）。 */
export function mergeAnchors(
  a: readonly FindSkipAnchor[],
  b: readonly FindSkipAnchor[],
): FindSkipAnchor[] {
  if (!b.length) return a as FindSkipAnchor[];
  if (!a.length) return [...b];
  const seen = new Set(a.map(findHitKey));
  const out = [...a];
  for (const anchor of b) {
    const key = findHitKey(anchor);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(anchor);
  }
  return out;
}
