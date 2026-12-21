/**
 * 从核对台高亮词条跳转到「个人词库」页面并展开对应卡片详情抽屉。
 */

import {
  lexicon,
  loadLexicon,
  searchLexiconCards,
  visibleLexiconCards,
} from './lexicon.svelte';
import { clearLexiconHover } from './lexiconHover.svelte';
import { closeReviewStage, reviewStage } from './lexiconReviewStore.svelte';
import { exitStageFullscreen, stageFullscreen } from './stageFullscreen.svelte';
import { setView, toast } from './store.svelte';

export async function jumpToLexiconCard(cardId: string): Promise<void> {
  clearLexiconHover();
  if (!cardId) return;

  if (!lexicon.loaded) {
    await loadLexicon();
  }
  if (!lexicon.cards.some((c) => c.id === cardId)) {
    toast('该词条已不在个人词库中', 'warn');
    return;
  }

  if (stageFullscreen.active) {
    await exitStageFullscreen();
  }
  if (reviewStage.open) {
    closeReviewStage();
  }

  lexicon.lookupOpen = false;
  lexicon.healthOpen = false;
  lexicon.importOpen = false;
  lexicon.captureOpen = false;
  lexicon.tagManagerOpen = false;
  lexicon.selecting = false;
  lexicon.selectedIds = [];

  if (!visibleLexiconCards().some((c) => c.id === cardId)) {
    lexicon.filter = 'all';
    lexicon.source = '';
    lexicon.tag = '';
    void searchLexiconCards('');
  }

  lexicon.drawerId = cardId;
  setView('lexicon');
}
