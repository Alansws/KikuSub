/**
 * 沉浸式 SRS 复习会话状态机（2026-12-15，P3）。
 *
 * 队列由后端 `/api/lexicon/review/queue` 按 next_review_at 真到期构建；
 * 评分走 `/api/lexicon/review/grade` 单卡落盘，前端只 `patchLexiconCard` 乐观同步，
 * 不再每评一张全量 `loadLexicon(true)`。`Z` 撤回用上一张的 previous_state 写回。
 */

import { api } from './api';
import type { LexiconCard } from './lexiconApi';
import { lexicon, patchLexiconCard } from './lexicon.svelte';
import { isDue, previewIntervals, requeueAfter, type Grade } from './lexiconSrs';
import { toast } from './store.svelte';

export type ReviewQuestionType = 'recognize' | 'recall' | 'listening' | 'cloze';
export type ReviewScope = 'due' | 'repeated' | 'all' | 'unmastered';

interface ReviewUndoEntry {
  cardId: string;
  order: string[];
  index: number;
  previous: Record<string, unknown>;
}

export const reviewStage = $state({
  open: false,
  loading: false,
  busy: false,
  scope: 'due' as ReviewScope,
  limit: 20,
  questionType: 'recognize' as ReviewQuestionType,
  showRomaji: true,
  autoSpeak: true,
  order: [] as string[],
  index: 0,
  flipped: false,
  finished: false,
  answered: 0,
  firstPass: 0,
  distribution: { 1: 0, 2: 0, 3: 0, 4: 0 } as Record<Grade, number>,
  wrongIds: [] as string[],
  previews: {} as Record<string, Record<Grade, string>>,
  undoStack: [] as ReviewUndoEntry[],
  editOpen: false,
  editMeaning: '',
  editNote: '',
  lastGrade: 0 as Grade | 0,
});

function currentCard(): LexiconCard | null {
  const id = reviewStage.order[reviewStage.index];
  if (!id) return null;
  return lexicon.cards.find((card) => card.id === id) ?? null;
}

export function reviewCurrentCard(): LexiconCard | null {
  return currentCard();
}

/** 打开复习台并构建队列。 */
export async function openReviewStage(scope: ReviewScope = 'due', limit = 20): Promise<void> {
  reviewStage.scope = scope;
  reviewStage.limit = limit;
  reviewStage.open = true;
  reviewStage.finished = false;
  reviewStage.flipped = false;
  reviewStage.index = 0;
  reviewStage.answered = 0;
  reviewStage.firstPass = 0;
  reviewStage.distribution = { 1: 0, 2: 0, 3: 0, 4: 0 };
  reviewStage.wrongIds = [];
  reviewStage.undoStack = [];
  reviewStage.editOpen = false;
  await loadReviewQueue();
}

export function closeReviewStage(): void {
  reviewStage.open = false;
  reviewStage.editOpen = false;
}

/** 按当前范围 / 配额重新取队列。 */
export async function loadReviewQueue(): Promise<void> {
  reviewStage.loading = true;
  try {
    const data = await api.lexiconReviewQueue({
      scope: reviewStage.scope,
      limit: reviewStage.limit,
      tag: lexicon.tag,
      source: lexicon.source,
    });
    const items = data.items ?? [];
    reviewStage.order = items.map((item) => item.id);
    const previews: Record<string, Record<Grade, string>> = {};
    for (const item of items) {
      if (item.preview) previews[item.id] = item.preview as Record<Grade, string>;
    }
    reviewStage.previews = previews;
    reviewStage.index = 0;
    reviewStage.flipped = false;
    reviewStage.finished = items.length === 0;
    reviewStage.answered = 0;
    reviewStage.firstPass = 0;
    reviewStage.distribution = { 1: 0, 2: 0, 3: 0, 4: 0 };
    reviewStage.wrongIds = [];
    reviewStage.undoStack = [];
  } catch (err) {
    toast((err as Error).message, 'error');
    reviewStage.order = [];
    reviewStage.finished = true;
  } finally {
    reviewStage.loading = false;
  }
}

export function flipReview(): void {
  if (!currentCard()) return;
  reviewStage.flipped = !reviewStage.flipped;
}

/** 给当前卡评分；1（没记住）自动插回 3–5 张后重测。 */
export async function gradeReview(grade: Grade): Promise<void> {
  const card = currentCard();
  if (!card || reviewStage.busy) return;
  const orderBefore = reviewStage.order.slice();
  const indexBefore = reviewStage.index;
  const previous = {
    card: { ...card },
    mastery: card.mastery ?? 0,
    stability_days: card.stability_days ?? 0,
    difficulty: card.difficulty ?? 0.3,
    lapses: card.lapses ?? 0,
    review_count: card.review_count ?? 0,
    next_review_at: card.next_review_at ?? 0,
    last_review_at: card.last_review_at ?? 0,
  };
  reviewStage.busy = true;
  try {
    const data = await api.lexiconReviewGrade({
      card_id: card.id,
      grade,
      previous_state: previous,
    });
    patchLexiconCard(data.card);
    const updated = lexicon.cards.find((item) => item.id === card.id) ?? data.card;
    reviewStage.previews[card.id] =
      (updated.preview as Record<Grade, string> | undefined) ?? previewIntervals(updated, Date.now() / 1000);

    const wasSeen = reviewStage.distribution[grade] >= 0 && reviewStage.undoStack.some(
      (entry) => entry.cardId === card.id,
    );
    reviewStage.answered += 1;
    reviewStage.distribution[grade] += 1;
    if (grade === 1) {
      if (!reviewStage.wrongIds.includes(card.id)) reviewStage.wrongIds = [...reviewStage.wrongIds, card.id];
      reviewStage.order = requeueAfter(reviewStage.order, reviewStage.index, card.id, 4);
    } else if (!wasSeen && !reviewStage.wrongIds.includes(card.id)) {
      reviewStage.firstPass += 1;
    }
    reviewStage.undoStack = [
      ...reviewStage.undoStack,
      { cardId: card.id, order: orderBefore, index: indexBefore, previous },
    ].slice(-50);
    reviewStage.lastGrade = grade;
    const nextIndex = reviewStage.index + 1;
    if (nextIndex >= reviewStage.order.length) {
      reviewStage.index = reviewStage.order.length;
      reviewStage.finished = true;
      reviewStage.flipped = false;
    } else {
      reviewStage.index = nextIndex;
      reviewStage.flipped = false;
      reviewStage.editOpen = false;
    }
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    reviewStage.busy = false;
  }
}

/** Z 撤回上一张误按的评分：回退队列指针并还原本轮统计。 */
export async function undoReviewGrade(): Promise<void> {
  const entry = reviewStage.undoStack[reviewStage.undoStack.length - 1];
  if (!entry || reviewStage.busy) return;
  reviewStage.busy = true;
  try {
    const data = await api.lexiconReviewRestore({
      card_id: entry.cardId,
      previous_state: entry.previous,
    });
    patchLexiconCard(data.card);
    reviewStage.order = entry.order;
    reviewStage.index = entry.index;
    reviewStage.finished = false;
    reviewStage.flipped = true;
    reviewStage.editOpen = false;
    reviewStage.undoStack = reviewStage.undoStack.slice(0, -1);
    const lastGrade = reviewStage.lastGrade as Grade;
    if (lastGrade >= 1 && lastGrade <= 4) {
      reviewStage.distribution[lastGrade] = Math.max(0, reviewStage.distribution[lastGrade] - 1);
      reviewStage.answered = Math.max(0, reviewStage.answered - 1);
    }
    reviewStage.lastGrade = 0;
    toast('已撤回上一张评分');
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    reviewStage.busy = false;
  }
}

/** E 原地修词：保存释义 / 笔记后继续当前卡（不重载全量）。 */
export async function openReviewInlineEdit(): Promise<void> {
  const card = currentCard();
  if (!card) return;
  reviewStage.editOpen = true;
  reviewStage.editMeaning = card.meaning ?? '';
  reviewStage.editNote = card.note ?? '';
}

export function closeReviewInlineEdit(): void {
  reviewStage.editOpen = false;
}

export async function saveReviewInlineEdit(): Promise<void> {
  const card = currentCard();
  if (!card) return;
  reviewStage.busy = true;
  try {
    const data = await api.saveLexiconCard({
      id: card.id,
      term: card.term,
      meaning: reviewStage.editMeaning.trim(),
      note: reviewStage.editNote.trim(),
    });
    patchLexiconCard(data.card);
    reviewStage.editOpen = false;
    toast('已更新本张词卡');
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    reviewStage.busy = false;
  }
}

/** 只重刷本轮错词。 */
export async function retryWrongCards(): Promise<void> {
  const ids = reviewStage.wrongIds.slice();
  if (!ids.length) return;
  reviewStage.order = ids;
  reviewStage.index = 0;
  reviewStage.finished = false;
  reviewStage.flipped = false;
  reviewStage.answered = 0;
  reviewStage.firstPass = 0;
  reviewStage.distribution = { 1: 0, 2: 0, 3: 0, 4: 0 };
  reviewStage.wrongIds = [];
  reviewStage.undoStack = [];
}

/** 明日到期预报（数量 + 最早几张）。 */
export function dueForecast(cards: LexiconCard[] = lexicon.cards): { count: number; tomorrow: number } {
  const now = Date.now() / 1000;
  const tomorrow = now + 86400;
  return {
    count: cards.filter((card) => isDue(card, tomorrow)).length,
    tomorrow: cards.filter((card) => {
      const at = Number(card.next_review_at ?? 0);
      return at > now && at <= tomorrow;
    }).length,
  };
}

export function reviewProgressLabel(): string {
  if (reviewStage.finished) return '本轮完成';
  return `${Math.min(reviewStage.index + 1, reviewStage.order.length)} / ${reviewStage.order.length}`;
}
