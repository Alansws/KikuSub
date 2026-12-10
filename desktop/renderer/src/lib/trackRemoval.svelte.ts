/**
 * 字幕轨删除动作（2026-12-10 从 store 抽出）。
 * store 只留再导出，满足大文件预算；异步确认统一走全局 ModalSheet。
 */
import { api, logEvent } from './api';
import {
  app,
  applyCueSnapshot,
  deleteTranslation,
  loadTranslations,
  play,
  refreshQa,
  scheduleDraftSave,
  seekTo,
  setTrackMode,
  toast,
} from './store.svelte';
import { confirmSheet } from './confirmSheet.svelte';

/** 删除全部原文字幕与时间轴（所有译文轨一起清空，一步历史）。 */
export async function clearOriginalTrack() {
  if (!app.cues.length) {
    toast('当前没有原文字幕', 'warn');
    return;
  }
  if (
    !(await confirmSheet({
      title: '删除全部原文字幕？',
      message: `将删除全部 ${app.cues.length} 条原文字幕，所有译文轨会一起清空。\n\n⌘Z 可撤回。`,
      confirmLabel: '删除',
      destructive: true,
    }))
  ) {
    return;
  }
  const count = app.cues.length;
  app.busy = true;
  try {
    logEvent('info', 'subtitle-clear', `cues=${count}`);
    applyCueSnapshot(await api.clearCues());
    await loadTranslations();
    setTrackMode('source');
    play.selected = 0;
    play.focus = null;
    seekTo(0);
    await refreshQa();
    scheduleDraftSave();
    toast(`已删除 ${count} 条原文字幕（可按 ⌘Z 撤回）`);
  } catch (err) {
    toast(`删除原文字幕失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 删除当前语种的译文轨（原文与时间轴不动，一步历史）。 */
export async function removeTranslationTrack(lang = app.trackLang) {
  if (!app.translations[lang]) {
    toast('当前没有译文轨可删除', 'warn');
    return;
  }
  if (
    !(await confirmSheet({
      title: '删除译文字幕？',
      message: `将删除 ${lang} 译文字幕，原文与时间轴不受影响。\n\n⌘Z 可撤回。`,
      confirmLabel: '删除',
      destructive: true,
    }))
  ) {
    return;
  }
  await deleteTranslation(lang);
  if (app.track !== 'source' && !app.translations[lang]) setTrackMode('source');
}
