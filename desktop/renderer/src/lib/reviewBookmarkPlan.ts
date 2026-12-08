/**
 * 校对断点「铅笔」到底该标哪一句 —— **纯计算**（2026-12-08 重做，2026-12-09 修 bug）。
 *
 * ## 旧实现错在哪
 *
 * 旧逻辑只有一条判断：`断点是否就在当前选中句上` → 是就 +1，否则标当前句。
 * 它没有看**光标相对断点的前后关系**，于是出现两个用户实际踩到的 bug：
 *
 * 1. **空隙里点一下 = 无脑 +1**。播放头停在两句之间的空隙（不在任何字幕区间内），
 *    当前选中行仍停在断点那一句上，判据成立 → 直接推到下一句。用户只想
 *    「把断点挪到我刚回看的这句 / 这个位置」，结果它自己往前跑了一句。
 * 2. **连续点会来回跳**。推进一次后「当前句」还是旧的那一句，所以下一次判据
 *    又不成立、标回旧句，第三次再 +1…… 断点在两句之间反复横跳。
 *
 * ## 现在的规则（只看光标位置，不再猜「点了第几次」）
 *
 * 播放头落在某句范围内 → 就把断点标到**那一句**；落在间隙 → 标到**起点在播放头
 * 之前、离它最近的那一句**（用户刚刚看完 / 正在看的那句）。断点本来就在那里时
 * 什么都不改，`onCurrent = true`，调用方据此提示「已经在这里」而不是硬推进。
 *
 * **需要推进时用 Shift 点铅笔**：严格「断点 +1」，**不看光标**。一次加一句，
 * 跨过空隙也稳定；如果推进也参考光标，推进一次后光标没动、断点已前移一位，
 * 再点就会判成「回到光标那句」而跳回去 —— 那是旧实现来回横跳的另一种形态。
 *
 * 于是两种意图各自独立：「我回看到哪 = 断点在哪」（默认），「往后推一句」
 * （Shift）。谁都不会把另一个盖掉。
 *
 * 零运行时相对导入：`node --test` 直接加载 `.ts` 时 ESM 不给无扩展名路径补 `.ts`。
 */
import type { Cue, ReviewBookmark } from './api';

export interface MarkBookmarkPlan {
  /** 目标下标；-1 = 没有字幕，标在播放头。 */
  cue_index: number;
  /** 目标句的入点（`cue_index = -1` 时是播放头）。 */
  time: number;
  /** 断点本来就在目标句上（这次点击不会移动水位线）。 */
  onCurrent: boolean;
  /** 目标句是否来自播放头命中（false = 用了选中行兜底）。 */
  fromSelection: boolean;
  /** 这次是显式「推进」（Shift 点铅笔）：调用方可以据此给出不同提示。 */
  advanced: boolean;
}

/**
 * 断点落在第几句 —— 与 `lib/reviewBookmark.ts` 的 `resolveBookmarkIndex` 同口径。
 *
 * 这里内联一份而不是 import：本模块要能被 `node --test` 直接加载（ESM 不给
 * 无扩展名路径补 `.ts`，见 `lib/reviewBookmark.ts` 顶部同一约定）。两处逻辑
 * 都很短且被同一组用例守着，不构成"两套实现"的风险。
 */
function resolveIndex(
  cues: readonly Cue[],
  bookmark: ReviewBookmark,
): number {
  if (!cues.length) return -1;
  const norm = (text: unknown) => String(text ?? '').replace(/\s+/g, ' ').trim();
  const anchorStart = Number.isFinite(bookmark.cue_start)
    ? Number(bookmark.cue_start)
    : Number(bookmark.time);
  const anchorText = norm(bookmark.text);
  const index = Number(bookmark.cue_index);
  if (Number.isInteger(index) && index >= 0 && index < cues.length) {
    const cue = cues[index];
    const sameStart = Math.abs(cue.start - bookmark.cue_start) <= 0.6;
    const sameText = anchorText && norm(cue.text) === anchorText;
    if (sameStart || sameText) return index;
  }
  const time = Number(bookmark.time);
  if (Number.isFinite(time)) {
    for (let i = 0; i < cues.length; i += 1) {
      if (cues[i].start <= time && time <= cues[i].end) return i;
    }
  }
  let best = -1;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (let i = 0; i < cues.length; i += 1) {
    const delta = Math.abs(cues[i].start - anchorStart);
    if (delta < bestDelta) {
      best = i;
      bestDelta = delta;
    }
  }
  return best;
}

/**
 * 播放头落在哪一句上。
 *
 * 与旧实现的关键差别：**间隙里不再返回 -1 让调用方去 +1**，而是回退到
 * 「起点在播放头之前、离它最近的那句」。用户把光标停在两句之间时，心里的
 * 「我现在看到哪」是**前一句**，不是后一句。
 *
 * @returns 下标；-1 = 播放头在所有字幕之前（片头空白），此时没有可落的句子。
 */
export function cueAtPlayhead(cues: readonly Cue[], playhead: number): number {
  if (!cues.length) return -1;
  const t = Number(playhead);
  if (!Number.isFinite(t)) return -1;
  // 先找区间命中（含端点）：和 `cueIndexAtTime` 同口径。
  for (let i = 0; i < cues.length; i += 1) {
    if (cues[i].start <= t && t <= cues[i].end) return i;
  }
  // 间隙：取起点在播放头之前、最近的那一句（即用户刚看完的那句）。
  let best = -1;
  for (let i = 0; i < cues.length; i += 1) {
    if (cues[i].start <= t) best = i;
    else break;
  }
  // 片头空白：没有任何句子在播放头之前 —— 落到第一句，绝不推 +1。
  return best;
}

/**
 * 铅笔点击的目标。
 *
 * @param cues     当前字幕表
 * @param bookmark 现有断点（null = 还没标）
 * @param selected 当前选中行（`play.selected`）
 * @param playhead 播放头时间
 * @param advance  true = Shift 点铅笔：在目标句上再往后推一句
 */
export function planMarkBookmark(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | null | undefined,
  selected: number,
  playhead: number,
  advance = false,
): MarkBookmarkPlan {
  if (!cues.length) {
    return {
      cue_index: -1,
      time: Math.max(0, Number(playhead) || 0),
      onCurrent: false,
      fromSelection: false,
      advanced: false,
    };
  }

  const currentBookmarkIndex = bookmark ? resolveIndex(cues, bookmark) : -1;

  // 1) 显式推进（Shift 点铅笔）：严格「断点 +1」，**与光标无关**。
  //    如果这里也去看光标，推进一次后光标没动、断点已经前移一位，再点就会
  //    判成「回到光标那句」而跳回去 —— 那正是旧实现来回横跳的另一种形态。
  if (advance && currentBookmarkIndex >= 0) {
    const target = Math.min(currentBookmarkIndex + 1, cues.length - 1);
    return {
      cue_index: target,
      time: cues[target].start,
      onCurrent: false,
      fromSelection: false,
      advanced: target !== currentBookmarkIndex,
    };
  }

  // 2) 默认：播放头说了算 —— 它落在哪句（或刚看完哪句），断点就放到那里。
  const hit = cueAtPlayhead(cues, playhead);
  const fromSelection = hit < 0;
  let target: number;
  if (hit >= 0) {
    target = hit;
  } else {
    // 播放头在所有字幕之前（片头空白）：用当前选中行，再不行落到第一句。
    // 这里绝不 +1 —— 用户还没「往回退」到任何一句上。
    target = selected >= 0 && selected < cues.length ? selected : 0;
  }

  return {
    cue_index: target,
    time: cues[target].start,
    // 断点已经就在这一句：onCurrent=true，调用方提示「已在此」而不是硬推进。
    onCurrent: currentBookmarkIndex === target,
    fromSelection,
    advanced: false,
  };
}

/** 铅笔按钮的文案：说清「这一次按下去会发生什么」，包括「不会动」。 */
export function markHintFor(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | null | undefined,
  selected: number,
  playhead: number,
): { title: string; ariaLabel: string } {
  const plan = planMarkBookmark(cues, bookmark, selected, playhead);
  if (plan.cue_index < 0) {
    return {
      title: '还没有字幕：把播放头位置记成校对进度水位线（⌘B）',
      ariaLabel: '标记校对断点',
    };
  }
  const n = plan.cue_index + 1;
  if (!bookmark) {
    return {
      title: `把第 ${n} 句记成校对进度水位线（⌘B）`,
      ariaLabel: '标记校对断点',
    };
  }
  if (plan.onCurrent) {
    return {
      title: `断点已经在这里（第 ${n} 句）。要往后推进一句：按住 Shift 再点这里`,
      ariaLabel: '校对断点已在此（Shift 点击可推进）',
    };
  }
  return {
    title: `把断点更新到第 ${n} 句（光标所在的位置，⌘B；⇧ 点击可推进到下一句）`,
    ariaLabel: `更新校对断点到第 ${n} 句`,
  };
}
