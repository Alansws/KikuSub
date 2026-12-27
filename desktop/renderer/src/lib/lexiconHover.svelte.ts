/**
 * 核对台词库高亮词条的轻量悬停态单源（互斥防抖状态机，防止幽灵浮卡与误关）。
 */

import type { LexiconCard } from './api';

export type LexiconHoverScope = 'stage' | 'table';

export interface LexiconHoverState {
  scope: LexiconHoverScope | null;
  card: LexiconCard | null;
  anchorEl: HTMLElement | null;
  cueIndex: number;
}

export const lexiconHover = $state<LexiconHoverState>({
  scope: null,
  card: null,
  anchorEl: null,
  cueIndex: -1,
});

let openTimer: ReturnType<typeof setTimeout> | null = null;
let closeTimer: ReturnType<typeof setTimeout> | null = null;

function clearTimers(): void {
  if (openTimer !== null) {
    clearTimeout(openTimer);
    openTimer = null;
  }
  if (closeTimer !== null) {
    clearTimeout(closeTimer);
    closeTimer = null;
  }
}

export function clearLexiconHover(): void {
  clearTimers();
  lexiconHover.scope = null;
  lexiconHover.card = null;
  lexiconHover.anchorEl = null;
  lexiconHover.cueIndex = -1;
}

export function cancelLexiconHoverClose(): void {
  if (closeTimer !== null) {
    clearTimeout(closeTimer);
    closeTimer = null;
  }
}

export function scheduleLexiconHover(
  scope: LexiconHoverScope,
  card: LexiconCard,
  anchorEl: HTMLElement,
  cueIndex = -1,
): void {
  clearTimers();
  if (lexiconHover.card !== null) {
    lexiconHover.scope = scope;
    lexiconHover.card = card;
    lexiconHover.anchorEl = anchorEl;
    lexiconHover.cueIndex = cueIndex;
    return;
  }
  openTimer = setTimeout(() => {
    openTimer = null;
    lexiconHover.scope = scope;
    lexiconHover.card = card;
    lexiconHover.anchorEl = anchorEl;
    lexiconHover.cueIndex = cueIndex;
  }, 140);
}

export function scheduleLexiconHoverClose(): void {
  if (openTimer !== null) {
    clearTimeout(openTimer);
    openTimer = null;
  }
  if (closeTimer !== null) {
    clearTimeout(closeTimer);
  }
  closeTimer = setTimeout(() => {
    closeTimer = null;
    clearLexiconHover();
  }, 120);
}
