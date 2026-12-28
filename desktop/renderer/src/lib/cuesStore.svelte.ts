/**
 * Layer 2 · 核心字幕编辑、查找替换、QA 写入与译文写动作（Package 2A）。
 *
 * 依赖 L0 (`state/kernel.svelte`) + L1 (`translations`, `qaStore`) + L2 (`exportStore`)，
 * 严格单向（`cuesStore -> exportStore`）。
 */

import {
  api,
  logEvent,
  type Cue,
  type CueExportOptions,
  type CueSnapshot,
  type TranslationTrack,
} from './api';
import { aiBridge } from './aiBridge';
import { applyServerExportUi, exporter, resetExportCoalesce } from './exportStore.svelte';
import { escapeRe } from './findMatches';
import { getActiveProjectId } from './projectState';
import { refreshQa } from './qaStore.svelte';
import { cuesWithIds, type ReplaceAllCue } from './replaceAllCues';
import { clampSelectedIndex } from './selection';
import * as styleBridge from './styleBridge.svelte';
import {
  app,
  findState,
  notifyHistoryDirty,
  play,
  refreshHistoryChapters,
  scheduleDraftSave,
  setView,
  toast,
} from './state/kernel.svelte';
import { applyRebasedBases } from './translationBase';
import { loadTranslations } from './translations.svelte';

export function applyCueSnapshot(data: CueSnapshot, opts: { applyClientState?: boolean } = {}) {
  app.cues = data.cues;
  app.cuesRevision += 1;
  applyRebasedBases(app.translations, app.cues, data.rebased);
  app.canUndo = data.can_undo;
  app.canRedo = data.can_redo;
  if (data.review_source !== undefined) app.reviewSource = data.review_source;
  if (data.bookmark !== undefined) app.bookmark = data.bookmark ?? null;
  if (data.uncertain !== undefined) app.uncertain = data.uncertain ?? [];
  if (data.undo_label !== undefined) app.undoLabel = data.undo_label;
  if (data.redo_label !== undefined) app.redoLabel = data.redo_label;
  if (data.undo_at !== undefined) app.undoAt = data.undo_at;
  if (data.redo_at !== undefined) app.redoAt = data.redo_at;
  if (opts.applyClientState) {
    if (data.export_ui) applyServerExportUi(data.export_ui);
    if (data.ai_draft) aiBridge.applyDraft(data.ai_draft);
  }
  notifyHistoryDirty(false);
}

export async function refreshCues() {
  try {
    applyCueSnapshot(await api.getCues());
  } catch {
    /* 会话未绑定媒体时忽略 */
  }
}

export function openFind() {
  if (app.view !== 'review') setView('review');
  findState.open = true;
  findState.focusNonce += 1;
}

export function closeFind() {
  findState.open = false;
  findState.pos = 0;
}

export type ReplaceOneResult = 'replaced' | 'noop' | 'failed';

export async function replaceInCue(
  index: number,
  query: string,
  replacement: string,
  caseSensitive: boolean,
  at = -1,
): Promise<ReplaceOneResult> {
  const cue = app.cues[index];
  if (!cue || !query) return 'failed';
  let text: string;
  if (at >= 0 && at + query.length <= cue.text.length) {
    const hitText = cue.text.slice(at, at + query.length);
    if (caseSensitive ? hitText !== query : hitText.toLowerCase() !== query.toLowerCase()) {
      return 'failed';
    }
    text = cue.text.slice(0, at) + replacement + cue.text.slice(at + query.length);
  } else {
    const pattern = new RegExp(escapeRe(query), caseSensitive ? '' : 'i');
    if (!pattern.test(cue.text)) return 'failed';
    text = cue.text.replace(pattern, () => replacement);
  }
  if (text === cue.text) return 'noop';
  try {
    const data = await api.patchCue(index, { text });
    applyCueSnapshot(data);
    scheduleDraftSave();
    return 'replaced';
  } catch (err) {
    toast((err as Error).message, 'error');
    return 'failed';
  }
}

function applyTranslationTrack(track: TranslationTrack) {
  app.translations = { ...app.translations, [track.lang]: track };
  app.translationsRevision += 1;
  // patchTranslation 不返回 CueSnapshot（不含 can_undo/undo_label），强制通知历史刷新工具栏 ⌘Z 状态
  notifyHistoryDirty(true);
}

export function translationTextAt(index: number): string {
  return app.translations[app.trackLang]?.texts[index] ?? '';
}

export async function replaceInTranslation(
  index: number,
  query: string,
  replacement: string,
  caseSensitive: boolean,
  at = -1,
): Promise<ReplaceOneResult> {
  const lang = app.trackLang;
  const track = app.translations[lang];
  const text = track?.texts[index] ?? '';
  if (!track || !query) return 'failed';
  let nextText: string;
  if (at >= 0 && at + query.length <= text.length) {
    const hitText = text.slice(at, at + query.length);
    if (caseSensitive ? hitText !== query : hitText.toLowerCase() !== query.toLowerCase()) {
      return 'failed';
    }
    nextText = text.slice(0, at) + replacement + text.slice(at + query.length);
  } else {
    const pattern = new RegExp(escapeRe(query), caseSensitive ? '' : 'i');
    if (!pattern.test(text)) return 'failed';
    nextText = text.replace(pattern, () => replacement);
  }
  if (nextText === text) return 'noop';
  try {
    applyTranslationTrack(await api.patchTranslation(lang, index, nextText));
    scheduleDraftSave();
    return 'replaced';
  } catch (err) {
    toast((err as Error).message, 'error');
    return 'failed';
  }
}

export async function replaceAllInTracks(
  query: string,
  replacement: string,
  caseSensitive: boolean,
  tracks: ('source' | 'target')[],
  skip?: Set<string>,
): Promise<{ source: number; target: number; failed?: boolean }> {
  const empty = { source: 0, target: 0 };
  if (!query) return empty;
  const pattern = () => new RegExp(escapeRe(query), caseSensitive ? 'g' : 'gi');
  const matchStart = (args: unknown[]) => Number(args[args.length - 2]);
  let sourceCount = 0;
  let nextCues: ReplaceAllCue[] | undefined;
  if (tracks.includes('source')) {
    const texts = app.cues.map((cue, index) =>
      cue.text.replace(pattern(), (match, ...args) => {
        if (skip?.has(`${index}:source:${matchStart(args)}`)) return match;
        if (match === replacement) return match;
        sourceCount += 1;
        return replacement;
      }),
    );
    nextCues = sourceCount ? cuesWithIds(app.cues, texts) : undefined;
  }
  let targetCount = 0;
  let nextTexts: string[] | undefined;
  const lang = app.trackLang;
  const track = app.translations[lang];
  if (track && tracks.includes('target')) {
    nextTexts = track.texts.map((text, index) =>
      text.replace(pattern(), (match, ...args) => {
        if (skip?.has(`${index}:target:${matchStart(args)}`)) return match;
        if (match === replacement) return match;
        targetCount += 1;
        return replacement;
      }),
    );
    if (!targetCount) nextTexts = undefined;
  }
  if (!sourceCount && !targetCount) return empty;
  const total = sourceCount + targetCount;
  try {
    const data = await api.replaceAll({
      label: `查找替换（${total} 处）`,
      cues: nextCues,
      lang: nextTexts ? lang : '',
      texts: nextTexts,
    });
    applyCueSnapshot(data);
    await loadTranslations();
    notifyHistoryDirty(true);
    scheduleDraftSave();
    return { source: sourceCount, target: targetCount };
  } catch (err) {
    toast((err as Error).message, 'error');
    return { source: 0, target: 0, failed: true };
  }
}

// ---------------------------------------------------------------- 译文写动作（自 translations.svelte.ts 迁入）
export async function deleteTranslation(lang = app.trackLang) {
  try {
    await api.deleteTranslation(lang);
    await loadTranslations();
    await refreshCues();
    scheduleDraftSave();
    toast(`已删除 ${lang} 译文`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function updateTranslation(index: number, text: string) {
  const lang = app.trackLang;
  if (!lang) return;
  try {
    await api.patchTranslation(lang, index, text);
    await loadTranslations();
    notifyHistoryDirty(true);
    scheduleDraftSave();
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

// ---------------------------------------------------------------- 撤销/重做与字幕 CRUD
let lastUndoInvoke = 0;
let lastRedoInvoke = 0;
const UNDO_DEDUPE_SECONDS = 0.06;
/** 撤回/重做按调用顺序串行执行：连按不并发乱序，也不丢步。 */
let historyChain: Promise<void> = Promise.resolve();

export function enqueueHistory(task: () => Promise<void>): Promise<void> {
  const run = historyChain.then(task, task);
  historyChain = run.catch(() => {});
  return run;
}

export function undo(): Promise<void> {
  const now = Date.now() / 1000;
  if (now - lastUndoInvoke < UNDO_DEDUPE_SECONDS) return Promise.resolve();
  lastUndoInvoke = now;
  return enqueueHistory(async () => {
    const pid = getActiveProjectId();
    try {
      resetExportCoalesce();
      const data = await api.undo();
      if (pid !== getActiveProjectId()) return;
      applyCueSnapshot(data, { applyClientState: true });
      await Promise.all([loadTranslations(), refreshQa(), refreshHistoryChapters()]);
      if (pid !== getActiveProjectId()) return;
      play.selected = clampSelectedIndex(play.selected, app.cues.length);
      play.selectNonce += 1;
      scheduleDraftSave();
      toast(data.undone ? `已撤回：${data.undone}` : '已撤回');
    } catch (err) {
      if (pid !== getActiveProjectId()) return;
      toast((err as Error).message, 'warn');
    }
  });
}

export function redo(): Promise<void> {
  const now = Date.now() / 1000;
  if (now - lastRedoInvoke < UNDO_DEDUPE_SECONDS) return Promise.resolve();
  lastRedoInvoke = now;
  return enqueueHistory(async () => {
    const pid = getActiveProjectId();
    try {
      resetExportCoalesce();
      const data = await api.redo();
      if (pid !== getActiveProjectId()) return;
      applyCueSnapshot(data, { applyClientState: true });
      await Promise.all([loadTranslations(), refreshQa(), refreshHistoryChapters()]);
      if (pid !== getActiveProjectId()) return;
      play.selected = clampSelectedIndex(play.selected, app.cues.length);
      play.selectNonce += 1;
      scheduleDraftSave();
      toast(data.redone ? `已重做：${data.redone}` : '已重做');
    } catch (err) {
      if (pid !== getActiveProjectId()) return;
      toast((err as Error).message, 'warn');
    }
  });
}

export async function updateCue(index: number, patch: Partial<Cue>, label = '') {
  const previousText = typeof patch.text === 'string' ? app.cues[index]?.text ?? '' : '';
  try {
    applyCueSnapshot(await api.patchCue(index, patch, label));
    scheduleDraftSave();
    if (typeof patch.text === 'string' && previousText && patch.text !== previousText) {
      void styleBridge.notifyStyleSourceChanged(previousText, patch.text);
    }
  } catch (err) {
    toast((err as Error).message, 'error');
    await refreshCues();
  }
}

export async function deleteCue(index: number): Promise<boolean> {
  try {
    applyCueSnapshot(await api.deleteCue(index));
    await loadTranslations();
    scheduleDraftSave();
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function deleteCues(indices: number[]) {
  const unique = [...new Set(indices)].filter((i) => i >= 0 && i < app.cues.length);
  if (!unique.length) return 0;
  try {
    const res = await api.deleteCues(unique);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    toast(`已删除 ${res.removed} 条字幕（⌘Z 可撤销）`);
    return res.removed;
  } catch (err) {
    toast((err as Error).message, 'error');
    return 0;
  }
}

export async function splitCueAt(index: number, at: number) {
  try {
    const res = await api.splitCue(index, at);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    play.selected = res.index;
    play.selectNonce += 1;
    toast('已切成两句，两段都保留了原句；分别改掉多余部分即可（⌘Z 可撤销）');
    return res.index;
  } catch (err) {
    toast((err as Error).message, 'error');
    return -1;
  }
}

export async function mergeCuesAt(indices: number[]) {
  try {
    const res = await api.mergeCues(indices);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    play.selected = res.index;
    play.selectNonce += 1;
    toast(`已合并 ${indices.length} 句字幕（⌘Z 可撤销）`);
    return res.index;
  } catch (err) {
    toast((err as Error).message, 'error');
    return -1;
  }
}

export async function applyCueTimes(
  changes: { index: number; start: number; end: number }[],
  label = '',
) {
  if (!changes.length) return;
  try {
    const next = app.cues.map((c) => ({ id: c.id, start: c.start, end: c.end, text: c.text }));
    for (const ch of changes) {
      const target = next[ch.index];
      if (target) {
        target.start = ch.start;
        target.end = ch.end;
      }
    }
    const data = await api.replaceCues(
      next,
      label || `调整 ${changes.length} 条字幕时间`,
    );
    applyCueSnapshot(data);
    scheduleDraftSave();
  } catch (err) {
    toast((err as Error).message, 'error');
    await refreshCues();
  }
}

export async function exportCues(
  format: 'SRT' | 'ASS' | 'VTT' | 'TXT' = 'SRT',
  opts: CueExportOptions = {},
) {
  if (!app.cues.length) {
    toast('当前没有可导出的字幕', 'warn');
    return null;
  }
  try {
    const res = await api.exportCues(format, format === 'ASS' ? { ...opts, style: exporter.style } : opts);
    app.lastExportPath = res.path;
    logEvent('info', 'export', `${format} | ${res.count} 条`, { path: res.path });
    const label = res.track === 'both' ? '双语' : res.track === 'target' ? '译文' : '原文';
    const skipped = res.skipped ? `，跳过 ${res.skipped} 条空译文` : '';
    toast(`已导出${label} ${format}：${res.path.split('/').pop()}（${res.count} 条${skipped}）`);
    void styleBridge.recordPassRateQuietly();
    return res;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  }
}

export async function qaAction(cmd: {
  id: string;
  action: string;
  status?: string;
  resolution?: string;
}) {
  try {
    logEvent('info', 'qa-action', `${cmd.action} | ${cmd.status ?? ''} | ${cmd.resolution ?? ''}`, { id: cmd.id });
    const res = await api.qaAction(cmd);
    if (res.warning) toast(res.warning, 'warn');
    else if (res.message) toast(res.message);
    applyCueSnapshot({ ...res, count: res.cues.length });
    if (res.cues_changed) scheduleDraftSave();
    if (res.focus) {
      play.selected = Math.max(0, res.focus.index - 1);
      setView('review');
      toast(`已定位到第 ${res.focus.index} 条`);
    }
    await refreshQa();
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}
