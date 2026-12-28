/**
 * 章节覆盖率合并（纯函数）：把服务端**现算**的 `coverage` 合进本地 `marks`，不整表替换。
 *
 * 为什么需要它：覆盖率是 `session.review_cues` 的派生量，后端每次 `GET /api/chapters`
 * 都重算（`server/routes_chapters.py::_coverage_for_window`，没有任何缓存）。但前端只在
 * **章节修订号**推进时才重拉章节表，而 Agent 分章转录落库时只 `bump("cues")`——
 * 于是字幕区跟着更新了、章节徽标却永远停在「0 句」，直到用户顺手改一下章节才顺带刷新。
 *
 * 修法不能是「在 cues 分支里再 `loadChapters(true)` 一次」：那会用服务端整表覆盖
 * `chapters.marks`，把正在拖端点 / 正在改标题的界面弹回去。所以这里只按 id 换
 * `coverage` 对象——标题、起止时间、草稿指向的 id 全部原样保留。
 *
 * 零运行时导入：`node --test` 直接加载 `.ts`。
 */

import type { ChapterCoverage, ChapterMark } from './api';

/** 服务端回来的最小形状（`GET /api/chapters` 的 `marks[]` 就够用）。 */
export interface CoverageRow {
  id: string;
  coverage?: ChapterCoverage;
}

/** `syncCuesIfChanged()` 的结论：真的拉齐了 / 因编辑态推迟 / 内容没变（多半是用户自己的改动）/ 跨工程已过期。 */
export type CueSyncOutcome = 'applied' | 'deferred' | 'unchanged' | 'stale';

/** 覆盖率该做什么：什么都不做 / 只合并 coverage / 跟着字幕一起推迟。 */
export type CoveragePlan = 'skip' | 'refresh' | 'defer';

export interface CoveragePlanInput {
  cuesAdvanced: boolean;
  translationsAdvanced: boolean;
  qaAdvanced: boolean;
  chaptersAdvanced: boolean;
  /** 当前焦点是否在文本输入框内。 */
  editing: boolean;
  /** `syncCuesIfChanged()` 的结论（`cuesAdvanced` 为 false 时忽略）。 */
  cuesOutcome: CueSyncOutcome;
  /** `syncTranslationsIfChanged()` 的结论（未传时兼容旧调用，退回 `editing` 判断）。 */
  translationsOutcome?: CueSyncOutcome;
}

/**
 * 判断字幕 / 译文 / 质检推进后覆盖率该怎么处理（纯函数，`node --test` 直接驱动）。
 *
 * 这里必须看 `cuesOutcome` 而不是「编辑态 + cues 推进」：用户在文本框里改一句字幕、
 * 跳到下一句时，服务端修订号同样会涨，但 `syncCuesIfChanged()` 的 `sameContent` 比对
 * 会认定「和本地一致」——那是**用户自己**的改动，绝不能弹出「外部已更新 · 刷新」。
 * 只有内容真的来自外部（`deferred`）才该把 chapters 一起推迟。
 */
export function coverageSyncPlan(input: CoveragePlanInput): CoveragePlan {
  const {
    cuesAdvanced,
    translationsAdvanced,
    qaAdvanced,
    chaptersAdvanced,
    editing,
    cuesOutcome,
    translationsOutcome,
  } = input;
  // 章节修订号推进时走的是整表 `loadChapters(true)`，覆盖率已经一并刷新，不重复请求。
  if (chaptersAdvanced) return 'skip';
  if (!cuesAdvanced && !translationsAdvanced && !qaAdvanced) return 'skip';
  if (cuesOutcome === 'stale' || translationsOutcome === 'stale') return 'skip';
  // 字幕确实因外部变化被推迟（用户正在打字）：覆盖率也一起推迟，避免
  // 「章节 3 句、表格只有 1 句」这种自相矛盾的画面。
  if (cuesAdvanced && cuesOutcome === 'deferred') return 'defer';
  // 译文在编辑态确实被推迟：同理（译文决定「待译 / 已译」计数）。
  const trDeferred =
    translationsOutcome !== undefined ? translationsOutcome === 'deferred' : editing;
  if (translationsAdvanced && trDeferred) return 'defer';
  return 'refresh';
}

/**
 * 覆盖率刷新的闸门：`loading` / `saving` 期间收到的请求**不能丢**，只能排队。
 *
 * 老实现是「忙就 `return`」——这一丢就是永久的：`workspaceSync` 已经把这个版本号记进
 * `seenRevs`，下一轮轮询不会再触发；而 `refreshChapterCoverage()` 自己也不会重试。
 * 于是「刚建好章节 → 立刻写入字幕」这条最常见的路径上，徽标永远停在「0 句」。
 *
 * 用法（见 `chapters.svelte.ts`）：
 * - 每次想刷新就 `request(busy)`：`'run'` 立刻发，`'queued'` 已记下；
 * - `loadChapters` / `persist` / `renumberChapters` / `splitChapterAtPlayhead` 的
 *   `finally` 里 `release()`：`'run'` 表示这期间攒过请求、现在补一次。
 *
 * 用类而不是两个布尔，是为了让「排队 → 补发」这条状态机成为可 `node --test` 的纯逻辑
 * （`chapters.svelte.ts` 里有 runes，测不了）。
 */
export class CoverageGate {
  private pending = false;

  /** 是否有攒着没发的请求。 */
  get dirty(): boolean {
    return this.pending;
  }

  /** 收到一次刷新请求：忙则排队，不忙就放行。 */
  request(busy: boolean): 'run' | 'queued' {
    if (!busy) return 'run';
    this.pending = true;
    return 'queued';
  }

  /**
   * 忙完了：有待补的请求就清标记并返回 `'run'`。
   *
   * 清标记是**必须**的：`release()` 之后调用方会再走一次 `refreshChapterCoverage()`，
   * 那次若又撞上忙（例如整表加载失败后重试），`request()` 会重新排队，
   * 而不是沿用旧标记——否则两个方向都成了死循环。
   */
  release(): 'run' | 'idle' {
    if (!this.pending) return 'idle';
    this.pending = false;
    return 'run';
  }

  /** 换片 / 断开连接时清空：上一部片攒下的请求不该刷到新片上。 */
  reset(): void {
    this.pending = false;
  }
}

/**
 * 覆盖率是否等价。
 *
 * 每次轮询拿到的都是新解析出来的 JSON 对象，引用永远不同；不做深比较的话
 * 「字幕没变、覆盖率没变」也会把整列 `mark` 换成新对象，面板每秒重渲染一次。
 */
export function coverageEqual(
  a: ChapterCoverage | undefined,
  b: ChapterCoverage | undefined,
): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  if (
    a.cue_from !== b.cue_from ||
    a.cue_to !== b.cue_to ||
    a.cue_count !== b.cue_count ||
    a.translated_count !== b.translated_count ||
    a.missing_count !== b.missing_count ||
    a.stale_count !== b.stale_count ||
    a.handoff_pending !== b.handoff_pending ||
    a.qa_pending !== b.qa_pending
  ) {
    return false;
  }
  const left = a.translations ?? {};
  const right = b.translations ?? {};
  const keys = Object.keys(left);
  if (keys.length !== Object.keys(right).length) return false;
  for (const key of keys) {
    const x = left[key];
    const y = right[key];
    if (!y) return false;
    if (
      x?.translated !== y.translated ||
      x?.missing !== y.missing ||
      x?.stale !== y.stale
    ) {
      return false;
    }
  }
  return true;
}

/**
 * 按 id 把 `incoming` 的 `coverage` 合进 `marks`。
 *
 * - 只在**内容真的变了**时才产出新数组（没变就原样返回入参，调用方可据此跳过赋值）；
 * - `incoming` 里没有的 id、缺 `coverage` 的行、空输入一律保持原样；
 * - 除 `coverage` 之外不碰任何字段：标题 / 起止时间 / 顺序都由本地说了算。
 */
export function mergeCoverage(
  marks: readonly ChapterMark[],
  incoming: readonly CoverageRow[] | null | undefined,
): ChapterMark[] {
  if (!marks.length || !incoming?.length) return marks as ChapterMark[];
  const byId = new Map<string, ChapterCoverage>();
  for (const row of incoming) {
    if (row?.id && row.coverage) byId.set(row.id, row.coverage);
  }
  if (!byId.size) return marks as ChapterMark[];
  let changed = false;
  const next = marks.map((mark) => {
    const cov = byId.get(mark.id);
    if (!cov || coverageEqual(mark.coverage, cov)) return mark;
    changed = true;
    return { ...mark, coverage: cov };
  });
  return changed ? next : (marks as ChapterMark[]);
}
