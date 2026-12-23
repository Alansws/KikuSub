/**
 * 风格校准库的列表口径（纯函数，零 runes / 零运行时依赖，`node --test` 直接加载）。
 *
 * 为什么单独一个模块（红线 11 的思路）：页面要同时支持三种排序、搜索过滤与
 * 「近重复」提示，这些判断如果写在 `.svelte` 里就只能靠人眼看。抽出来之后
 * `desktop/test/styleList.test.mjs` 可以逐条锁死「刚加的永远在最上面」。
 */

import type { StyleExample } from './api';
import { filmName } from './filmName.ts';

/** 排序口径：最近更新（默认）/ 黄金优先 / 命中最多。 */
export type StyleSortKey = 'updated' | 'pinned' | 'used';

export const STYLE_SORT_LABELS: Record<StyleSortKey, string> = {
  updated: '最近更新',
  pinned: '黄金优先',
  used: '使用最多',
};

/** 列表分段筛选：全部 / 只看黄金置顶 / 只看带反例。 */
export type StyleFilterKey = 'all' | 'pinned' | 'with_bad';

export const STYLE_FILTER_LABELS: Record<StyleFilterKey, string> = {
  all: '全部',
  pinned: '黄金置顶',
  with_bad: '带反例',
};

/**
 * 检索用的轻量归一化：NFKC + 空白折叠 + 小写。
 *
 * 与后端 `core.translation_style.fold()` 的**目的**一致（让「双空格 / Tab / 换行 /
 * 全角空格」都算同一条），但这里只服务 UI 的搜索与近重复提示，不参与落盘或
 * 去重判定——真源仍然是后端的 `fold()`。假名折叠（`キンキン` ≡ `きんきん`）
 * 刻意不做：前端要显示原始文本，折叠只用于比较。
 */
export function normalizeForMatch(text: unknown): string {
  return String(text ?? '')
    .normalize('NFKC')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

/**
 * 术语原词折叠键：与后端 `core.translation_style.fold()` 口径逐字符对齐
 * （NFKC + 空白折叠 + 小写 + 片假名 `\u30a1–\u30f6` 转平假名）。
 */
export function foldJpKey(text: unknown): string {
  const base = normalizeForMatch(text);
  if (!base) return '';
  let out = '';
  for (let i = 0; i < base.length; i++) {
    const code = base.charCodeAt(i);
    if (code >= 0x30a1 && code <= 0x30f6) {
      out += String.fromCharCode(code - 0x60);
    } else {
      out += base[i];
    }
  }
  return out;
}

/** 将继承自通用默认的术语规则按是否已被本组覆写拆分为 `active` 与 `overridden`。 */
export function partitionInheritedTermPrefs<T extends { jp: string }>(
  own: T[],
  inherited: T[],
): { active: T[]; overridden: T[] } {
  const ownKeys = new Set(own.map((r) => foldJpKey(r.jp)).filter(Boolean));
  const active: T[] = [];
  const overridden: T[] = [];
  for (const row of inherited) {
    const key = foldJpKey(row.jp);
    if (key && ownKeys.has(key)) {
      overridden.push(row);
    } else {
      active.push(row);
    }
  }
  return { active, overridden };
}

/** 一条样本的可搜索文本（原文 / 反例 / 理想 / 备注 / 词锚 / 出处）。 */
export function searchBlob(row: StyleExample): string {
  return normalizeForMatch(
    [row.jp, row.bad_zh, row.good_zh, row.reason, row.source, (row.terms || []).join(' ')].join(
      ' ',
    ),
  );
}

/**
 * 搜索过滤：空格分隔的多个词是 AND（每个词都要命中），与核对台的查找口径一致。
 * 空查询 = 不过滤。
 */
export function filterStyleExamples(rows: StyleExample[], query: string): StyleExample[] {
  const needles = normalizeForMatch(query).split(' ').filter(Boolean);
  if (!needles.length) return rows;
  return rows.filter((row) => {
    const blob = searchBlob(row);
    return needles.every((needle) => blob.includes(needle));
  });
}

/** 分段筛选。 */
export function segmentStyleExamples(
  rows: StyleExample[],
  filter: StyleFilterKey,
): StyleExample[] {
  if (filter === 'pinned') return rows.filter((row) => row.pinned);
  if (filter === 'with_bad') return rows.filter((row) => Boolean(String(row.bad_zh || '').trim()));
  return rows;
}

/**
 * 排序。
 *
 * 默认 `updated` 降序——刚加的永远在最上面，刷新页面不会跳到底部（旧实现按
 * 磁盘顺序渲染，新条目落在最后一行，用户以为「没加进去」）。
 * 置顶 / 命中两种口径都以「最近更新」做次级键，保证同分时顺序稳定。
 */
export function sortStyleExamples(rows: StyleExample[], sort: StyleSortKey): StyleExample[] {
  const byUpdated = (a: StyleExample, b: StyleExample) =>
    Number(b.updated_at || 0) - Number(a.updated_at || 0);
  const copy = [...rows];
  if (sort === 'pinned') {
    return copy.sort(
      (a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || byUpdated(a, b),
    );
  }
  if (sort === 'used') {
    return copy.sort(
      (a, b) => Number(b.used_count || 0) - Number(a.used_count || 0) || byUpdated(a, b),
    );
  }
  return copy.sort(byUpdated);
}

/** 列表管线：筛选 → 分段 → 搜索 → 排序（顺序固定，页面只调这一个）。 */
export function styleListRows(
  rows: StyleExample[],
  opts: { filter?: StyleFilterKey; query?: string; sort?: StyleSortKey } = {},
): StyleExample[] {
  const segmented = segmentStyleExamples(rows, opts.filter ?? 'all');
  const searched = filterStyleExamples(segmented, opts.query ?? '');
  return sortStyleExamples(searched, opts.sort ?? 'updated');
}

/**
 * 近重复：同一条原文、不同理想译文。
 *
 * 用户连点留下的 4 条变体就是这么来的（每次点都新建，因为反查失败）。现在写入
 * 侧已经不重复了，但历史数据里仍有脏条目——列表给一条轻量提示，让用户知道
 * 「这句你已经收过另一个译法」，点开就能对比着合并/删除。
 */
export function nearDuplicates(
  rows: StyleExample[],
  draft: { jp?: string; good_zh?: string; id?: string },
): StyleExample[] {
  const jp = normalizeForMatch(draft.jp);
  if (!jp) return [];
  const good = normalizeForMatch(draft.good_zh);
  return rows.filter(
    (row) =>
      row.id !== draft.id &&
      normalizeForMatch(row.jp) === jp &&
      normalizeForMatch(row.good_zh) !== good,
  );
}

/** 同一条原文下已收了几种译法（列表里给「另有 N 种译法」用）。 */
export function siblingCount(rows: StyleExample[], row: StyleExample): number {
  const jp = normalizeForMatch(row.jp);
  if (!jp) return 0;
  return rows.filter(
    (other) => other.id !== row.id && normalizeForMatch(other.jp) === jp,
  ).length;
}


/**
 * 库里出现过的来源影片（按条数降序）——「按来源影片筛选」的选项来源。
 *
 * 用户实测：52 条样本里 TRACK1 22 条、GVH-710 3 条，其余散在别处。旧界面只能
 * 一条条点开看 `source`，「10 秒把 default 拆清」根本做不到。空来源不参与
 * （它是「还没填出处」的样本，不该变成一枚叫「空白」的筛选项）。
 *
 * 2026-12-14 T2：按 `filmName()` 归一后聚合。旧实现直接用原始串，于是
 * `TRACK1 00:01:00` 与 `TRACK1 00:05:00` 变成两个筛选项、`x.mp4` 与 `x` 也各占一行。
 */
export function styleSources(rows: StyleExample[]): { source: string; count: number }[] {
  const counts: Record<string, number> = {};
  for (const row of rows) {
    const name = filmName(row.source);
    if (name) counts[name] = (counts[name] ?? 0) + 1;
  }
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([source, count]) => ({ source, count }));
}


/** 复制给外部 AI / 粘贴回库用的最小行形状（收割候选也满足它）。 */
export interface StyleCopyRow {
  jp: string;
  bad_zh?: string;
  good_zh: string;
}

/**
 * 把若干条样本格式化成「每行一条」的复制文本（2026-12-14 / T3）。
 *
 * 格式就是后端 `parse_triplet_text()` 能吃的那一种，**严格互逆**：
 *
 * - 有反例：`原文；AI 初译；我的理想译文`（三列）；
 * - 无反例：`原文；我的理想译文`（两列，后端按「两列 = 没有 AI 初译」解析）。
 *
 * 这样「复制出去 → 交给外部 AI 挑选 / 总结 → 粘回『粘贴导入』」是一个闭环：
 * 中间不需要用户手工删序号、补分号，也不需要在两边各写一份格式约定。
 * 分隔符固定全角分号：原文是日语、译文是中文，两边都不该出现 `；`，
 * 比 Tab / 竖线更不容易被聊天窗口吃掉。
 */
export function formatStyleExamplesForCopy(rows: StyleCopyRow[]): string {
  return rows
    .map((row) => ({
      jp: String(row.jp ?? '').trim(),
      bad: String(row.bad_zh ?? '').trim(),
      good: String(row.good_zh ?? '').trim(),
    }))
    .filter((row) => row.jp && row.good)
    .map((row) => (row.bad ? `${row.jp}；${row.bad}；${row.good}` : `${row.jp}；${row.good}`))
    .join('\n');
}


/**
 * ⇧ 连选：把 `fromId` 到 `toId` 之间的**可见项**整段勾上或取消（2026-12-14 / T4）。
 *
 * 语义照文件系统：`target` 决定这一段是「全部选中」还是「全部取消」——按 Shift 点
 * 一个未勾的行就是选中整段，点一个已勾的行就是取消整段。区间按**当前可见列表**算
 * （筛选 / 搜索之后看到的那一批），不会误选看不见的样本。
 *
 * 找不到任一锚点时退回「只勾这一条」，与单击行为一致。
 */
export function idsInRange(
  visibleIds: string[],
  fromId: string,
  toId: string,
  select: boolean,
  selected: string[],
): string[] {
  const from = visibleIds.indexOf(fromId);
  const to = visibleIds.indexOf(toId);
  const current = new Set(selected);
  if (from < 0 || to < 0) {
    if (select) current.add(toId);
    else current.delete(toId);
    return [...current];
  }
  const lo = Math.min(from, to);
  const hi = Math.max(from, to);
  for (let i = lo; i <= hi; i += 1) {
    if (select) current.add(visibleIds[i]);
    else current.delete(visibleIds[i]);
  }
  return [...current];
}

/** 表头全选的状态：`all` 全勾、`some` 半选、`none` 一个都没勾。 */
export function selectAllState(visibleIds: string[], selected: string[]): 'all' | 'some' | 'none' {
  if (!visibleIds.length) return 'none';
  const picked = visibleIds.filter((id) => selected.includes(id)).length;
  if (picked === 0) return 'none';
  return picked === visibleIds.length ? 'all' : 'some';
}

/* ---------------------------------------------------------------- Diff / 时间码 / 外部 AI 精选 */

export interface DiffSegment {
  text: string;
  changed: boolean;
}

function pushSeg(out: DiffSegment[], text: string, changed: boolean): void {
  if (!text) return;
  const last = out[out.length - 1];
  if (last && last.changed === changed) last.text += text;
  else out.push({ text, changed });
}

/**
 * 字词级 Diff 分段（用于列表行展示「AI 初译」与「理想译文」的局部改动）。
 *
 * - `bad` 为空或两者完全一致：返回单段 `changed: false`（不打高亮噪音）；
 * - 先剥公共前后缀再跑字符级 LCS；剩余部分超过 160 字时做 O(n) 安全退化。
 */
export function diffStylePair(
  bad: string,
  good: string,
): { bad: DiffSegment[]; good: DiffSegment[] } {
  const bStr = String(bad ?? '');
  const gStr = String(good ?? '');
  if (!bStr) {
    return {
      bad: [],
      good: gStr ? [{ text: gStr, changed: false }] : [],
    };
  }
  if (!gStr || bStr === gStr) {
    return {
      bad: [{ text: bStr, changed: false }],
      good: gStr ? [{ text: gStr, changed: false }] : [],
    };
  }

  const a = Array.from(bStr);
  const b = Array.from(gStr);
  let pre = 0;
  const minLen = Math.min(a.length, b.length);
  while (pre < minLen && a[pre] === b[pre]) pre += 1;

  let suf = 0;
  while (
    suf < minLen - pre &&
    a[a.length - 1 - suf] === b[b.length - 1 - suf]
  ) {
    suf += 1;
  }

  const prefix = a.slice(0, pre).join('');
  const suffix = suf > 0 ? a.slice(a.length - suf).join('') : '';
  const midA = a.slice(pre, a.length - suf);
  const midB = b.slice(pre, b.length - suf);

  const badOut: DiffSegment[] = [];
  const goodOut: DiffSegment[] = [];
  pushSeg(badOut, prefix, false);
  pushSeg(goodOut, prefix, false);

  if (midA.length > 160 || midB.length > 160) {
    pushSeg(badOut, midA.join(''), true);
    pushSeg(goodOut, midB.join(''), true);
  } else if (midA.length === 0 || midB.length === 0) {
    pushSeg(badOut, midA.join(''), true);
    pushSeg(goodOut, midB.join(''), true);
  } else {
    const m = midA.length;
    const n = midB.length;
    const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
    for (let i = m - 1; i >= 0; i -= 1) {
      for (let j = n - 1; j >= 0; j -= 1) {
        dp[i][j] =
          midA[i] === midB[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (midA[i] === midB[j]) {
        pushSeg(badOut, midA[i], false);
        pushSeg(goodOut, midB[j], false);
        i += 1;
        j += 1;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        pushSeg(badOut, midA[i], true);
        i += 1;
      } else {
        pushSeg(goodOut, midB[j], true);
        j += 1;
      }
    }
    while (i < m) {
      pushSeg(badOut, midA[i], true);
      i += 1;
    }
    while (j < n) {
      pushSeg(goodOut, midB[j], true);
      j += 1;
    }
  }

  pushSeg(badOut, suffix, false);
  pushSeg(goodOut, suffix, false);
  return { bad: badOut, good: goodOut };
}

/** 从出处文本末尾提取 `HH:MM:SS` 或 `MM:SS` 时间码；无时间码返回空串。 */
export function extractTimecode(source: unknown): string {
  const text = String(source ?? '').trim();
  if (!text) return '';
  const match = text.match(/(?:^|\s)(\d{1,2}:\d{2}(?::\d{2})?)$/);
  return match ? match[1] : '';
}

/**
 * 组装交给外部 AI（Gemini / Claude / GPT）的「收割精选精华」提示词。
 *
 * 自动附带当前分组最多 12 条已有样本作为风格参考示例，让外部 AI 剔除口水句和无意义微调，
 * 严格按 `原文；AI 初译；我的理想译文` 每行一条输出。
 */
export function buildHarvestCuratePrompt(
  candidates: StyleCopyRow[],
  anchors: StyleCopyRow[],
  opts: { profileName?: string; mediaName?: string } = {},
): string {
  const lines: string[] = [];
  const scope = [
    opts.profileName ? `分组「${opts.profileName}」` : '',
    opts.mediaName ? `影片《${opts.mediaName}》` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  lines.push(
    `请帮我从下面刚校对完的字幕修改记录中，精选出真正有风格校准价值的精华样本${scope ? `（${scope}）` : ''}。`,
  );
  lines.push('');
  lines.push('筛选原则：');
  lines.push('1. 保留体现用词偏好、语气口吻、句式节奏、称呼习惯或明显纠偏的句子；');
  lines.push('2. 剔除纯标点微调、同义重复、无信息量的口水句或仅因上下文临时改动的句子；');
  lines.push('3. 数量控制在最有代表性的精华即可，不要全部照抄，也不要改写我的译文。');

  const refRows = anchors
    .map((r) => ({
      jp: String(r.jp ?? '').trim(),
      bad_zh: String(r.bad_zh ?? '').trim(),
      good_zh: String(r.good_zh ?? '').trim(),
    }))
    .filter((r) => r.jp && r.good_zh)
    .slice(0, 12);

  if (refRows.length > 0) {
    lines.push('');
    lines.push(`以下是我已认可的风格参考示例（共 ${refRows.length} 条，供你理解我的译文偏好）：`);
    lines.push(formatStyleExamplesForCopy(refRows));
  }

  lines.push('');
  lines.push(`以下是本片全部待筛选候选（共 ${candidates.length} 条）：`);
  candidates.forEach((row, idx) => {
    const jp = String(row.jp ?? '').trim();
    const bad = String(row.bad_zh ?? '').trim();
    const good = String(row.good_zh ?? '').trim();
    if (!jp || !good) return;
    lines.push(`${idx + 1}. ${bad ? `${jp}；${bad}；${good}` : `${jp}；${good}`}`);
  });

  lines.push('');
  lines.push('输出要求（务必严格遵守）：');
  lines.push('- 只输出精选后的样本，每行一条，格式严格为：原文；AI 初译；我的理想译文');
  lines.push('- 若某条没有 AI 初译，格式为：原文；我的理想译文');
  lines.push('- 不要加序号、不要加解释文字、不要用 Markdown 表格或代码块包裹。');

  return lines.join('\n');
}

/**
 * 解析外部 AI 返回的精选文本（前端即时预览与一键入库共用）。
 *
 * 与后端 `parse_triplet_text` 同口径：剥离围栏、表头、表格分隔行、列表序号，
 * 按 `；` > `;` > `\t` > `|` 切分并按 `(jp, good_zh)` 去重，回填本片出处。
 */
export function parseCuratedReply(
  raw: string,
  mediaName = '',
): { jp: string; bad_zh: string; good_zh: string; source: string }[] {
  const out: { jp: string; bad_zh: string; good_zh: string; source: string }[] = [];
  const seen = new Set<string>();
  const lines = String(raw ?? '').split(/\r?\n/);

  for (const rawLine of lines) {
    let line = rawLine.trim();
    if (!line) continue;
    if (line.startsWith('#') || line.startsWith('```')) continue;
    // 跳过 Markdown 表格分隔行（如 | --- | --- | --- |）
    if (/^[\s|:-]+$/.test(line) && line.includes('-')) continue;

    if (line.startsWith('|') && line.endsWith('|')) {
      line = line.slice(1, -1).trim();
    }
    // 剥离常见编号 / 列表前缀：1. / 1、 / 1) / - / * / •
    line = line.replace(/^(?:\d+[.、)\]]\s*|[-*•]\s+)/, '').trim();
    if (!line) continue;

    const seps = ['；', ';', '\t', '|'] as const;
    let bestSep: string | null = null;
    let bestCount = 0;
    for (const sep of seps) {
      const cnt = line.split(sep).length - 1;
      if (cnt > bestCount) {
        bestCount = cnt;
        bestSep = sep;
      }
    }
    if (!bestSep) continue;

    const parts = line.split(bestSep).map((p) => p.trim());
    if (parts.length < 2) continue;

    let jp = '';
    let bad = '';
    let good = '';
    if (parts.length === 2) {
      [jp, good] = parts;
    } else {
      [jp, bad, good] = parts;
    }
    if (!jp || !good) continue;

    // 跳过常见表头行
    const jpLow = normalizeForMatch(jp);
    const goodLow = normalizeForMatch(good);
    if (
      (jpLow === '原文' || jpLow === '日语原文' || jpLow === 'jp') &&
      (goodLow.includes('理想') || goodLow === '译文' || goodLow === 'good_zh')
    ) {
      continue;
    }

    const key = `${jpLow}\0${goodLow}`;
    if (seen.has(key)) continue;
    seen.add(key);

    out.push({ jp, bad_zh: bad, good_zh: good, source: mediaName });
  }

  return out;
}
