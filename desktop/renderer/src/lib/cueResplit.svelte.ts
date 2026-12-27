/**
 * 单句或连续多句选区按播放头重断为两句（1..N → 2）的状态与动作层。
 *
 * 形态与 `audioRescue.svelte.ts` / `cueInsert.svelte.ts` 一致：
 * 直接对接 `app` / `play` / `applyCueSnapshot` / `loadTranslations` / `scheduleDraftSave`，
 * 避免 props 透传膨胀 `ReviewView.svelte` / `store.svelte.ts`。
 */

import { api } from './api';
import type { ResplitCuesBody } from './cuesApi';
import { closeRescueBar } from './audioRescue.svelte';
import {
  buildResplitTexts,
  defaultChunkSplitIndex,
  planResplit,
  segmentJaWords,
  segmentTranslationTokens,
  type ResplitPlan,
} from './resplitPlan';
import {
  cueIndexAtTime,
  indicesForLaneKeys,
  isContiguous,
  keysInRangeTolerant,
} from './selection';
import {
  app,
  applyCueSnapshot,
  loadTranslations,
  play,
  scheduleDraftSave,
  toast,
} from './store.svelte';
import { isTypingTarget } from './typing';

export type MidCueResplitPlan = Extract<ResplitPlan, { ok: true; kind: 'mid-cue' }>;

export const resplitUi = $state({
  open: false,
  plan: null as MidCueResplitPlan | null,
  srcChunks: [] as string[],
  srcPos: 0,
  trLang: '',
  trChunks: [] as string[],
  trPos: 0,
  busy: false,
  openedRevision: 0,
  openedMediaPath: '',
  onCommitted: null as (() => void) | null,
});

export function resplitPlanFor(
  laneSelection: readonly string[],
  selection: { start: number; end: number } | null,
  fallbackIndex?: number,
): ResplitPlan {
  const laneIndices = indicesForLaneKeys(app.cues, laneSelection);
  if (laneIndices.length >= 2) {
    if (!isContiguous(laneIndices)) {
      return { ok: false, reason: '选中的字幕不连续，无法重断为两句' };
    }
    return planResplit(app.cues, laneIndices, play.time);
  }
  const rangeIndices = selection
    ? indicesForLaneKeys(app.cues, keysInRangeTolerant(app.cues, selection.start, selection.end))
    : [];
  if (rangeIndices.length >= 2) {
    if (!isContiguous(rangeIndices)) {
      return { ok: false, reason: '选中的字幕不连续，无法重断为两句' };
    }
    return planResplit(app.cues, rangeIndices, play.time);
  }
  if (fallbackIndex !== undefined && fallbackIndex >= 0 && fallbackIndex < app.cues.length) {
    return planResplit(app.cues, [fallbackIndex], play.time);
  }
  if (play.selected >= 0 && play.selected < app.cues.length) {
    const selCue = app.cues[play.selected];
    if (selCue.start < play.time && play.time < selCue.end) {
      return planResplit(app.cues, [play.selected], play.time);
    }
  }
  const strictHit = app.cues.findIndex((c) => c.start < play.time && play.time < c.end);
  if (strictHit >= 0) {
    return planResplit(app.cues, [strictHit], play.time);
  }
  const timeHit = cueIndexAtTime(app.cues, play.time);
  const candidate =
    play.selected >= 0 && play.selected < app.cues.length
      ? play.selected
      : timeHit >= 0
        ? timeHit
        : rangeIndices.length === 1
          ? rangeIndices[0]
          : laneIndices.length === 1
            ? laneIndices[0]
            : -1;
  if (candidate < 0) {
    return { ok: false, reason: '请先选中一条字幕' };
  }
  return planResplit(app.cues, [candidate], play.time);
}

export function resplitPlanForSelection(
  laneSelection: readonly string[],
  selection: { start: number; end: number } | null,
): ResplitPlan {
  const laneIndices = indicesForLaneKeys(app.cues, laneSelection);
  const rangeIndices = selection
    ? indicesForLaneKeys(app.cues, keysInRangeTolerant(app.cues, selection.start, selection.end))
    : [];
  const single =
    rangeIndices.length === 1
      ? rangeIndices[0]
      : laneIndices.length === 1
        ? laneIndices[0]
        : undefined;
  return resplitPlanFor(laneSelection, selection, single);
}

export async function resplitCuesAt(body: ResplitCuesBody): Promise<number> {
  try {
    const res = await api.resplitCues(body);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    play.selected = res.index;
    play.selectNonce += 1;
    return res.index;
  } catch (err) {
    toast((err as Error).message, 'error');
    return -1;
  }
}

function activeTrackInfo(splitIndex: number): { lang: string; texts: string[]; splitText: string } {
  if (app.track === 'source' || !app.trackLang) return { lang: '', texts: [], splitText: '' };
  const track = app.translations[app.trackLang];
  if (!track || !track.texts.length) return { lang: '', texts: [], splitText: '' };
  const splitText = (track.texts[splitIndex] ?? '').trim();
  if (!splitText) return { lang: '', texts: [], splitText: '' };
  return { lang: app.trackLang, texts: track.texts, splitText };
}

export function openResplitBar(plan: MidCueResplitPlan, onDone?: () => void) {
  const cue = app.cues[plan.splitIndex];
  const srcChunks = segmentJaWords(cue?.text ?? '');
  const srcPos = defaultChunkSplitIndex(srcChunks, plan.ratio);
  const tr = activeTrackInfo(plan.splitIndex);
  const trChunks = tr.lang ? segmentTranslationTokens(tr.splitText) : [];
  const trPos = trChunks.length ? defaultChunkSplitIndex(trChunks, plan.ratio) : 0;

  resplitUi.open = true;
  resplitUi.plan = plan;
  resplitUi.srcChunks = srcChunks;
  resplitUi.srcPos = srcPos;
  resplitUi.trLang = tr.lang;
  resplitUi.trChunks = trChunks;
  resplitUi.trPos = trPos;
  resplitUi.busy = false;
  resplitUi.openedRevision = app.cuesRevision;
  resplitUi.openedMediaPath = app.media?.path ?? '';
  resplitUi.onCommitted = onDone ?? null;
}

export function closeResplitBar() {
  resplitUi.open = false;
  resplitUi.plan = null;
  resplitUi.srcChunks = [];
  resplitUi.srcPos = 0;
  resplitUi.trLang = '';
  resplitUi.trChunks = [];
  resplitUi.trPos = 0;
  resplitUi.onCommitted = null;
}

export function resplitPreviewTexts(): {
  leftText: string;
  rightText: string;
  leftTr?: string;
  rightTr?: string;
} | null {
  const plan = resplitUi.plan;
  if (!plan) return null;
  const trTexts = resplitUi.trLang ? app.translations[resplitUi.trLang]?.texts : undefined;
  return buildResplitTexts(
    app.cues,
    plan,
    resplitUi.srcChunks,
    resplitUi.srcPos,
    trTexts,
    resplitUi.trChunks,
    resplitUi.trPos,
  );
}

export async function commitResplitBar(): Promise<boolean> {
  const plan = resplitUi.plan;
  if (!plan || resplitUi.busy) return false;
  const preview = resplitPreviewTexts();
  if (!preview) return false;
  if (!preview.leftText.trim() && !preview.rightText.trim()) {
    toast('两侧字幕不能同时为空', 'warn');
    return false;
  }
  const indices: number[] = [];
  for (let i = plan.first; i <= plan.last; i += 1) indices.push(i);

  resplitUi.busy = true;
  try {
    const body: ResplitCuesBody = {
      indices,
      at: plan.at,
      left_text: preview.leftText,
      right_text: preview.rightText,
    };
    if (resplitUi.trLang && preview.leftTr !== undefined && preview.rightTr !== undefined) {
      body.translations = { [resplitUi.trLang]: [preview.leftTr, preview.rightTr] };
    }
    const cb = resplitUi.onCommitted;
    const idx = await resplitCuesAt(body);
    if (idx < 0) return false;
    closeResplitBar();
    cb?.();
    toast('已按播放头重断为 2 句（⌘Z 可撤销）');
    return true;
  } finally {
    resplitUi.busy = false;
  }
}

export async function triggerResplitAtPlayhead(
  laneSelection: readonly string[],
  selection: { start: number; end: number } | null,
  onDone?: () => void,
  fallbackIndex?: number,
): Promise<void> {
  if (resplitUi.open || resplitUi.busy) return;
  const plan = resplitPlanFor(laneSelection, selection, fallbackIndex);
  if (!plan.ok) {
    toast(plan.reason, 'warn');
    return;
  }
  if (plan.kind === 'gap') {
    const indices: number[] = [];
    for (let i = plan.first; i <= plan.last; i += 1) indices.push(i);
    const { leftText, rightText } = buildResplitTexts(app.cues, plan, [], 0);
    if (!leftText.trim() && !rightText.trim()) {
      toast('两侧字幕不能同时为空', 'warn');
      return;
    }
    resplitUi.busy = true;
    try {
      const idx = await resplitCuesAt({
        indices,
        at: plan.at,
        left_text: leftText,
        right_text: rightText,
      });
      if (idx >= 0) {
        onDone?.();
        toast('已按播放头重断为 2 句（⌘Z 可撤销）');
      }
    } finally {
      resplitUi.busy = false;
    }
    return;
  }
  closeRescueBar();
  openResplitBar(plan, onDone);
}

export function handleResplitKey(e: KeyboardEvent, onTogglePlay?: () => void): boolean {
  if (!resplitUi.open || app.view !== 'review') return false;
  if (isTypingTarget()) {
    if (e.key === 'Escape') {
      e.preventDefault();
      closeResplitBar();
      return true;
    }
    return false;
  }
  if (
    (e.code === 'Space' || e.key === ' ') &&
    !e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    !e.shiftKey
  ) {
    e.preventDefault();
    onTogglePlay?.();
    return true;
  }
  if (e.key === 'Escape') {
    e.preventDefault();
    closeResplitBar();
    return true;
  }
  if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey) {
    e.preventDefault();
    void commitResplitBar();
    return true;
  }
  if ((e.key === 'Backspace' || e.key === 'Delete') && !e.metaKey && !e.ctrlKey && !e.altKey) {
    e.preventDefault();
    return true;
  }
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
    if (e.metaKey || e.ctrlKey || e.altKey) return false;
    e.preventDefault();
    const delta = e.key === 'ArrowLeft' ? -1 : 1;
    if (e.shiftKey && resplitUi.trLang && resplitUi.trChunks.length > 0) {
      resplitUi.trPos = Math.max(0, Math.min(resplitUi.trChunks.length, resplitUi.trPos + delta));
    } else if (!e.shiftKey) {
      resplitUi.srcPos = Math.max(0, Math.min(resplitUi.srcChunks.length, resplitUi.srcPos + delta));
    }
    return true;
  }
  return false;
}
