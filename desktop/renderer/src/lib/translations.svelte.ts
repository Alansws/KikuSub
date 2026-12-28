/**
 * 译文平行轨的只读与轨切换状态动作（Layer 1，Package 2A）。
 *
 * 直接静态依赖 Layer 0 `state/kernel.svelte`，不再使用 `registerTranslationsBridge`。
 * 会写译文且需要刷历史撤销标签的 `deleteTranslation / updateTranslation`
 * 已迁入 Layer 2 `cuesStore.svelte.ts`（此处不保留环边）。
 */

import { api, type TranslationTrack, type TrackMode } from './api';
import { getActiveProjectId } from './projectState';
import { countPending, cueIsStale } from './translationStatus';
import { writeMediaTrackPref } from './mediaTrackPrefs';
import { markTranslationDefaultClaimed } from './reviewStart';
import { app, scheduleDraftSave } from './state/kernel.svelte';

// 译文平行轨
// ---------------------------------------------------------------------------

export async function loadTranslations(opts: { keepPref?: boolean; markDirty?: boolean } = {}) {
  const pid = getActiveProjectId();
  try {
    const data = await api.getTranslations();
    if (pid !== getActiveProjectId()) return data;
    const map: Record<string, TranslationTrack> = {};
    for (const item of data.items) map[item.lang] = item;
    app.translations = map;
    app.translationsRevision += 1;
    // 当前语种没有轨时退回原文，避免界面停在"译文"却没有内容（换片恢复前先保留偏好）
    if (!opts.keepPref && app.track !== 'source' && !map[app.trackLang]) app.track = 'source';
    if (opts.markDirty) scheduleDraftSave();
    return data;
  } catch {
    if (pid !== getActiveProjectId()) return null;
    app.translations = {};
    app.translationsRevision += 1;
    return null;
  }
}

export function setTrackMode(mode: TrackMode) {
  markTranslationDefaultClaimed();
  app.track = mode;
  if (app.media?.path) {
    writeMediaTrackPref(app.media.path, { track: mode, lang: app.trackLang });
  }
  try {
    localStorage.setItem('kikusub.track', mode);
  } catch {
    /* 隐私模式下写不进去，忽略 */
  }
}

export function setTrackLang(lang: string) {
  app.trackLang = lang;
  if (app.media?.path) {
    writeMediaTrackPref(app.media.path, { track: app.track, lang });
  }
  try {
    localStorage.setItem('kikusub.trackLang', lang);
  } catch {
    /* 同上 */
  }
  if (!app.translations[lang]) setTrackMode('source');
}

/** 当前显示语种下、第 i 条的译文（原文模式下返回空串）。 */
export function translationAt(index: number): string {
  if (app.track === 'source') return '';
  return app.translations[app.trackLang]?.texts[index] ?? '';
}

/**
 * 这一条的译文是否已经过期（有译文、但原文改过）。
 */
export function isTranslationStale(index: number): boolean {
  return cueIsStale(app.translations[app.trackLang], index, app.cues);
}

/** 当前语种下「待译 / 原文已改」的条数；原文模式不计。 */
export function translationPendingCounts() {
  if (app.track === 'source') return { gap: 0, stale: 0 };
  return countPending(app.translations[app.trackLang], app.cues);
}
