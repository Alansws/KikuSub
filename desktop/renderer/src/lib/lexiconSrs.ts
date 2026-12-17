/**
 * 自适应 SRS 的前端镜像（基于 ts-fsrs FSRS-6，与 `core/lexicon_srs.py` 同权重同参数，node --test 交叉锁死）。
 * 只做间隔预览 / 队列排序；真正落盘由后端 `/api/lexicon/review/grade` 完成。
 */
import { createEmptyCard, fsrs, generatorParameters, Rating, State, type Card } from 'ts-fsrs';

export type Grade = 1 | 2 | 3 | 4;
export const GRADES: Grade[] = [1, 2, 3, 4];
export const STABILITY_BY_MASTERY = [0, 1, 3, 7] as const;
export const SRS_VERSION = 2;

const scheduler = fsrs(
  generatorParameters({
    enable_fuzz: false,
    enable_short_term: false,
  }),
);

export interface SrsCard {
  id: string;
  mastery?: number;
  stability_days?: number;
  difficulty?: number;
  lapses?: number;
  review_count?: number;
  next_review_at?: number;
  last_review_at?: number;
  srs_version?: number;
}

const num = (value: unknown, fallback = 0): number => {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
};

const round4 = (value: number) => Math.round(value * 10000) / 10000;

export function masteryForStability(stability: number): number {
  if (stability < 1) return 0;
  if (stability < 3) return 1;
  if (stability < 7) return 2;
  return 3;
}

export function migrateLegacyCard(card: SrsCard): {
  mastery: number;
  stability_days: number;
  difficulty: number;
  lapses: number;
  review_count: number;
  next_review_at: number;
  last_review_at: number;
  srs_version: number;
} {
  const mastery = Math.max(0, Math.min(3, Math.trunc(num(card.mastery))));
  let stability = num(card.stability_days, -1);
  if (!(stability >= 0)) stability = STABILITY_BY_MASTERY[mastery];
  const version = Math.trunc(num(card.srs_version, 1));
  const rawD = card.difficulty;
  let difficulty: number;
  if (version >= SRS_VERSION) {
    const val = typeof rawD === 'number' && Number.isFinite(rawD) ? rawD : 5.0;
    difficulty = Math.max(1, Math.min(10, val));
  } else {
    const val = typeof rawD === 'number' && Number.isFinite(rawD) ? Math.max(0, Math.min(1, rawD)) : 0.3;
    difficulty = round4(1 + val * 9);
  }
  return {
    mastery,
    stability_days: Math.max(0, stability),
    difficulty,
    lapses: Math.max(0, Math.trunc(num(card.lapses))),
    review_count: Math.max(0, Math.trunc(num(card.review_count))),
    next_review_at: num(card.next_review_at),
    last_review_at: num(card.last_review_at),
    srs_version: SRS_VERSION,
  };
}

export function ensureSrs(card: SrsCard) {
  return migrateLegacyCard(card);
}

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
  srs_version: number;
} {
  const state = ensureSrs(card);
  const nowDate = new Date(now * 1000);
  const isFresh =
    state.review_count === 0 && state.last_review_at <= 0 && state.stability_days <= 0;
  let fsrsCard: Card;
  if (isFresh) {
    fsrsCard = createEmptyCard(nowDate);
  } else {
    const lastTs = state.last_review_at > 0 ? state.last_review_at : now;
    const dueTs = state.next_review_at > 0 ? state.next_review_at : now;
    const elapsedDays = Math.max(0, (now - lastTs) / 86400);
    fsrsCard = {
      due: new Date(dueTs * 1000),
      stability: Math.max(0.1, state.stability_days),
      difficulty: state.difficulty,
      elapsed_days: elapsedDays,
      scheduled_days: Math.max(0, Math.round(state.stability_days)),
      learning_steps: 0,
      reps: state.review_count,
      lapses: state.lapses,
      state: State.Review,
      last_review: new Date(lastTs * 1000),
    };
  }
  const ratingMap = {
    1: Rating.Again,
    2: Rating.Hard,
    3: Rating.Good,
    4: Rating.Easy,
  } as const;
  const nextCard = scheduler.next(fsrsCard, nowDate, ratingMap[grade]).card;
  const nextStability = round4(nextCard.stability);
  const nextDifficulty = round4(nextCard.difficulty);
  let lapses = state.lapses;
  let mastery: number;
  let nextAt: number;
  if (grade === 1) {
    mastery = 0;
    lapses += 1;
    nextAt = now;
  } else {
    const intervalDays = Math.max(1, Math.floor(nextStability + 0.5));
    nextAt = now + intervalDays * 86400;
    const mapped = masteryForStability(nextStability);
    mastery = grade === 2 ? Math.max(1, mapped) : Math.min(3, Math.max(1, mapped));
  }
  return {
    mastery: Math.trunc(mastery),
    stability_days: nextStability,
    difficulty: nextDifficulty,
    lapses: Math.trunc(lapses),
    review_count: state.review_count + 1,
    next_review_at: round4(nextAt),
    last_review_at: round4(now),
    srs_version: SRS_VERSION,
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
