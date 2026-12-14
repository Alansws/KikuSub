/**
 * 自适应 SRS 的前端镜像（与 `core/lexicon_srs.py` 同算法，node --test 交叉锁死）。
 * 只做间隔预览 / 队列排序；真正落盘由后端 `/api/lexicon/review/grade` 完成。
 */

export type Grade = 1 | 2 | 3 | 4;
export const GRADES: Grade[] = [1, 2, 3, 4];
export const STABILITY_BY_MASTERY = [0, 1, 3, 7] as const;

export interface SrsCard {
  id: string;
  mastery?: number;
  stability_days?: number;
  difficulty?: number;
  lapses?: number;
  review_count?: number;
  next_review_at?: number;
  last_review_at?: number;
}

const num = (value: unknown, fallback = 0): number => {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
};

export function ensureSrs(card: SrsCard): {
  mastery: number;
  stability_days: number;
  difficulty: number;
  lapses: number;
  review_count: number;
  next_review_at: number;
  last_review_at: number;
} {
  const mastery = Math.max(0, Math.min(3, Math.trunc(num(card.mastery))));
  let stability = num(card.stability_days, -1);
  if (!(stability >= 0)) stability = STABILITY_BY_MASTERY[mastery];
  const rawDifficulty = card.difficulty;
  const difficulty =
    typeof rawDifficulty === 'number' && Number.isFinite(rawDifficulty)
      ? Math.max(0, Math.min(1, rawDifficulty))
      : 0.3;
  return {
    mastery,
    stability_days: Math.max(0, stability),
    difficulty,
    lapses: Math.max(0, Math.trunc(num(card.lapses))),
    review_count: Math.max(0, Math.trunc(num(card.review_count))),
    next_review_at: num(card.next_review_at),
    last_review_at: num(card.last_review_at),
  };
}

const round4 = (value: number) => Math.round(value * 10000) / 10000;

export function gradeCard(
  card: SrsCard,
  grade: Grade,
  now: number,
): {
  mastery: number;
  stability_days: number;
  difficulty: number;
  lapses: number;
  review_count: number;
  next_review_at: number;
  last_review_at: number;
} {
  const state = ensureSrs(card);
  let mastery = state.mastery;
  let stability = state.stability_days;
  const difficulty = state.difficulty;
  let lapses = state.lapses;
  let nextAt: number;
  if (grade === 1) {
    mastery = 0;
    stability = 0;
    lapses += 1;
    nextAt = now;
  } else if (grade === 2) {
    mastery = Math.max(1, mastery);
    stability = Math.max(1, stability * 0.8);
    nextAt = now + stability * 86400;
  } else if (grade === 3) {
    mastery = Math.min(3, mastery + 1);
    const ladder = [1, 3, 7, 15, 30, 60];
    const step = Math.min(ladder.length - 1, Math.max(0, mastery - 1));
    const target = ladder[step];
    const adjust = 1 - 0.25 * difficulty;
    stability = stability > 0 ? Math.max(stability * 1.6, target * adjust) : target * adjust;
    stability = Math.max(1, Math.min(365, stability));
    nextAt = now + stability * 86400;
  } else {
    mastery = Math.min(3, mastery + 1);
    const ladder = [4, 10, 24, 60];
    const step = Math.min(ladder.length - 1, Math.max(0, mastery - 1));
    const target = ladder[step];
    const adjust = 1 - 0.2 * difficulty;
    stability = Math.max(stability, target * adjust);
    stability = Math.max(1, Math.min(365, stability));
    nextAt = now + stability * 86400;
  }
  return {
    mastery: Math.trunc(mastery),
    stability_days: round4(stability),
    difficulty: round4(difficulty),
    lapses: Math.trunc(lapses),
    review_count: state.review_count + 1,
    next_review_at: round4(nextAt),
    last_review_at: round4(now),
  };
}

/** 4 颗评分按钮的精确间隔文案（与后端 `preview_intervals` 同口径）。 */
export function previewIntervals(card: SrsCard, now: number): Record<Grade, string> {
  const out = {} as Record<Grade, string>;
  for (const grade of GRADES) {
    if (grade === 1) {
      out[grade] = '本轮重测';
      continue;
    }
    const state = gradeCard(card, grade, now);
    const days = (state.next_review_at - now) / 86400;
    const rounded = Math.max(1, Math.floor(days + 0.5));
    out[grade] = `${rounded} 天`;
  }
  return out;
}

export function isDue(card: SrsCard, now: number): boolean {
  const due = num(card.next_review_at);
  return due <= 0 || due <= now;
}

export function isNewCard(card: SrsCard): boolean {
  return num(card.last_review_at) <= 0 && Math.trunc(num(card.review_count)) === 0;
}

/** 到期队列排序：遗忘过的 → 到期早的 → 高频 → 新卡 → id。 */
export function dueOrder<T extends SrsCard & { encounters?: number; created_at?: number }>(
  cards: T[],
  now: number,
): T[] {
  return cards
    .filter((card) => isDue(card, now))
    .slice()
    .sort((a, b) => {
      const lapseA = Math.trunc(num(a.lapses)) > 0 ? 0 : 1;
      const lapseB = Math.trunc(num(b.lapses)) > 0 ? 0 : 1;
      if (lapseA !== lapseB) return lapseA - lapseB;
      const dueA = isNewCard(a) ? now : num(a.next_review_at);
      const dueB = isNewCard(b) ? now : num(b.next_review_at);
      if (dueA !== dueB) return dueA - dueB;
      const encA = -Math.max(1, Math.trunc(num(a.encounters, 1)));
      const encB = -Math.max(1, Math.trunc(num(b.encounters, 1)));
      if (encA !== encB) return encA - encB;
      const newA = isNewCard(a) ? 0 : 1;
      const newB = isNewCard(b) ? 0 : 1;
      if (newA !== newB) return newA - newB;
      return a.id.localeCompare(b.id);
    });
}

/** 队列回流：grade=1 的卡插回当前指针后 3–5 张（队列不足时放末尾）。 */
export function requeueAfter(
  queue: string[],
  index: number,
  cardId: string,
  gap = 4,
): string[] {
  const next = queue.slice();
  if (next[index] === cardId) next.splice(index, 1);
  const at = Math.min(next.length, index + Math.max(1, gap - 1));
  next.splice(at, 0, cardId);
  return next;
}
