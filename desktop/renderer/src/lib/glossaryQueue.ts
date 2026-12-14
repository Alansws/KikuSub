/**
 * 专名巡检队列的**纯逻辑**（`lib/glossaryQueue.ts`）。
 *
 * 2026-12-13（Q1-S3）：绘制 / 状态都在 `.svelte.ts` 与组件里，只有「同一句的多个
 * 命中怎么折叠」「勾选键怎么算」「哪些命中会被提交」这三件事是纯函数——
 * 它们在旧版里散在组件模板里，改一次要人肉读 `{#each}`，所以单独抽出来由
 * `node --test` 直接加载（与 `lib/audioRescue.ts` 同一套路）。
 */

/** 一条巡检命中（与后端 `/api/glossary/scan` 的字段同名同义）。 */
export interface QueueHit {
  entity_id: string;
  canonical: string;
  target: string;
  cue_index: number;
  start: number;
  text: string;
  span: string;
  tier: 'exact' | 'phonetic' | 'dual';
  reason: string;
  similarity: number;
  alt_text: string;
}

export interface QueueRow {
  index: number;
  start: number;
  text: string;
  hits: QueueHit[];
}

/**
 * 命中在待审队列里的稳定键。
 *
 * **必须带 `entity_id`**：同一句可能同时命中两个角色（`甘夏` 与 `エリー` 挤在一句里），
 * 只按句号勾选会让用户「勾了这一句」却把两个角色一起改掉。
 */
export function hitKey(hit: { entity_id: string; cue_index: number }): string {
  return `${hit.entity_id}|${hit.cue_index}`;
}

/**
 * 把命中按句折叠成展示行（同一句命中多个实体时只占一行，命中清单放在行内）。
 *
 * 排序按句号升序——巡检结果的阅读顺序必须与字幕表一致，否则用户听一条、
 * 找一条，队列就白压了。
 */
export function groupHitsByCue(hits: readonly QueueHit[]): QueueRow[] {
  const map = new Map<number, QueueRow>();
  for (const hit of hits) {
    const row = map.get(hit.cue_index);
    if (row) row.hits.push(hit);
    else map.set(hit.cue_index, {
      index: hit.cue_index,
      start: hit.start,
      text: hit.text,
      hits: [hit],
    });
  }
  return [...map.values()].sort((a, b) => a.index - b.index);
}

/**
 * 一次「批量替换」该提交哪些句 / 哪些实体。
 *
 * - `mode="exact"`：全部确定命中（Tier 1，可放心全自动）；
 * - `mode="picked"`：只提交用户在待审队列里勾过的（Tier 2，必须人听过）。
 *
 * 返回**去重后的句号与实体号**：同句多命中只提交一次，否则服务端会把同一句
 * 替换两遍（第二遍是空操作，但历史标签里的计数会虚高）。
 */
export function applyTargets(
  hits: readonly QueueHit[],
  picked: Readonly<Record<string, true>>,
  mode: 'exact' | 'picked',
): { cueIndices: number[]; entityIds: string[] } {
  const chosen = mode === 'picked'
    ? hits.filter((hit) => picked[hitKey(hit)])
    : [...hits];
  const cueIndices = [...new Set(chosen.map((hit) => hit.cue_index))].sort((a, b) => a - b);
  const entityIds = [...new Set(chosen.map((hit) => hit.entity_id))].filter(Boolean);
  return { cueIndices, entityIds };
}

/**
 * 「片内命中」徽标：每个实体各有多少处精确命中 / 疑似命中。
 *
 * 这张图直接驱动实体卡尾行（`片内命中：精确 3 处 · 疑似 7 处`），
 * 所以它必须按实体的**稳定 id** 归集，不能按 canonical（改名后会丢）。
 */
export function hitCountsByEntity(
  scan: { exact?: QueueHit[]; phonetic?: QueueHit[] } | null | undefined,
): Map<string, { exact: number; suspect: number }> {
  const map = new Map<string, { exact: number; suspect: number }>();
  for (const hit of scan?.exact ?? []) {
    const row = map.get(hit.entity_id) ?? { exact: 0, suspect: 0 };
    row.exact += 1;
    map.set(hit.entity_id, row);
  }
  for (const hit of scan?.phonetic ?? []) {
    const row = map.get(hit.entity_id) ?? { exact: 0, suspect: 0 };
    row.suspect += 1;
    map.set(hit.entity_id, row);
  }
  return map;
}

/**
 * 一句话概括巡检结果（toast / 状态条用）。
 *
 * 口径固定为「还剩多少活」：**候选条数**而不是命中条数——同一句命中三个别名
 * 对用户来说仍然只是「听一句」。
 */
export function scanSummaryText(
  summary: { cues: number; exact: number; phonetic: number; candidates: number; ratio: number } | null | undefined,
): string {
  if (!summary || !summary.cues) return '还没有巡检结果';
  if (!summary.candidates) return '全片没有可疑命中';
  const pct = Math.round(summary.ratio * 1000) / 10;
  return `${summary.candidates} / ${summary.cues} 条可疑（${pct}%）· 确定 ${summary.exact} · 疑似 ${summary.phonetic}`;
}
