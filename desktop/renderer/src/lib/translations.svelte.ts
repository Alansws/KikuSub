/**
 * 译文平行轨的状态动作（2026-12-14 从 store.svelte.ts 抽出，红线 11）。
 *
 * `app` 与 store 的刷新/提示动作通过 bridge 注入，模块本身不 import
 * `store.svelte.ts`（避免 store ↔ 本模块的静态环）；store 仍再导出全部函数，
 * 组件与 lib 的既有 import 路径不变。
 */

import { api, type TranslationTrack, type TrackMode } from './api';
import { countPending, cueIsStale } from './translationStatus';
import { writeMediaTrackPref } from './mediaTrackPrefs';
import { markTranslationDefaultClaimed } from './reviewStart';


export interface TranslationsBridge {
  app: any;
  play: any;
  toast: (...args: any[]) => void;
  refreshCues: () => Promise<void>;
  loadCueHistory: () => Promise<void> | void;
  scheduleDraftSave: (delay?: number) => void;
}

let bridge: TranslationsBridge | null = null;

/** store 在模块初始化时注册一次；未注册时（裸单测 import）调用会显式报错。 */
export function registerTranslationsBridge(next: TranslationsBridge): void {
  bridge = next;
}

function deps(): TranslationsBridge {
  if (!bridge) throw new Error('translations bridge 尚未注册（应由 store.svelte.ts 初始化）');
  return bridge;
}

// 译文平行轨
// ---------------------------------------------------------------------------

export async function loadTranslations(opts: { keepPref?: boolean } = {}) {
  try {
    const data = await api.getTranslations();
    const map: Record<string, TranslationTrack> = {};
    for (const item of data.items) map[item.lang] = item;
    deps().app.translations = map;
    deps().app.translationsRevision += 1;
    // 当前语种没有轨时退回原文，避免界面停在"译文"却没有内容（换片恢复前先保留偏好）
    if (!opts.keepPref && deps().app.track !== 'source' && !map[deps().app.trackLang]) deps().app.track = 'source';
    return data;
  } catch {
    deps().app.translations = {};
    deps().app.translationsRevision += 1;
    return null;
  }
}

export function setTrackMode(mode: TrackMode) {
  markTranslationDefaultClaimed();
  deps().app.track = mode;
  if (deps().app.media?.path) {
    writeMediaTrackPref(deps().app.media.path, { track: mode, lang: deps().app.trackLang });
  }
  try {
    localStorage.setItem('kikusub.track', mode);
  } catch {
    /* 隐私模式下写不进去，忽略 */
  }
}

export function setTrackLang(lang: string) {
  deps().app.trackLang = lang;
  if (deps().app.media?.path) {
    writeMediaTrackPref(deps().app.media.path, { track: deps().app.track, lang });
  }
  try {
    localStorage.setItem('kikusub.trackLang', lang);
  } catch {
    /* 同上 */
  }
  if (!deps().app.translations[lang]) setTrackMode('source');
}

/** 当前显示语种下、第 i 条的译文（原文模式下返回空串）。 */
export function translationAt(index: number): string {
  if (deps().app.track === 'source') return '';
  return deps().app.translations[deps().app.trackLang]?.texts[index] ?? '';
}

/**
 * 这一条的译文是否已经过期（有译文、但原文改过）。
 *
 * 本地按 `base`（生成译文时的原文快照）实时比较，而不是读服务端返回的 `stale`：
 * 用户改一句原文后界面要立刻变黄，不该等下一次请求。服务端那份仍保留给 API 消费者。
 * 空译文是「待译」，由 `translationPendingCounts()` 单独计数（见 lib/translationStatus.ts）。
 */
export function isTranslationStale(index: number): boolean {
  return cueIsStale(deps().app.translations[deps().app.trackLang], index, deps().app.cues);
}

/** 当前语种下「待译 / 原文已改」的条数；原文模式不计。 */
export function translationPendingCounts() {
  if (deps().app.track === 'source') return { gap: 0, stale: 0 };
  return countPending(deps().app.translations[deps().app.trackLang], deps().app.cues);
}

export async function undoTranslation(lang = deps().app.trackLang) {
  try {
    const res = await api.undoTranslation(lang);
    await loadTranslations();
    // 「撤回上一版译文」本身也是统一历史的一步；刷新 can_undo / undo_label。
    if (res.undone) {
      await deps().refreshCues();
      deps().scheduleDraftSave();
    }
    deps().toast(res.undone ? '已退回上一版译文' : '这个语种没有更早的译文了', res.undone ? 'info' : 'warn');
  } catch (err) {
    deps().toast((err as Error).message, 'error');
  }
}

export async function deleteTranslation(lang = deps().app.trackLang) {
  try {
    await api.deleteTranslation(lang);
    await loadTranslations();
    await deps().refreshCues();
    deps().scheduleDraftSave();
    deps().toast(`已删除 ${lang} 译文`);
  } catch (err) {
    deps().toast((err as Error).message, 'error');
  }
}


/** 改某一条译文（三种显示模式下右侧检查器都用它）。 */
export async function updateTranslation(index: number, text: string) {
  const lang = deps().app.trackLang;
  if (!lang) return;
  try {
    await api.patchTranslation(lang, index, text);
    await loadTranslations();
    void deps().loadCueHistory();
    deps().scheduleDraftSave();
  } catch (err) {
    deps().toast((err as Error).message, 'error');
  }
}

// ---------------------------------------------------------------------------
