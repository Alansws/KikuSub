/**
 * Layer 3 · 工程生命周期编排（boot / 切工程 / 退出冲刷 / 删工程清理 / 播放头同步）。
 *
 * 直接静态依赖 L0–L3，已彻底删除 `registerProjectLifecycleBridge`；
 * 与 `historyStore` 零耦合（通过 L0 `runProjectResetHooks()` 统一清空历史状态）。
 */

import { api, logEvent, setEndpoint } from './api';
import { aiBridge } from './aiBridge';
import { resetBackgroundJobs, removeBackgroundJob } from './backgroundJobs.svelte';
import { flushCueDraft } from './cueDraftCommit';
import { applyCueSnapshot, refreshCues } from './cuesStore.svelte';
import {
  applyExportOutDirSilent,
  applyServerExportUi,
  exporter,
  loadExportOptions,
  loadExportStyles,
  markExportDisconnected,
  resetExportPanel,
  resetExportProgress,
  syncClientState,
} from './exportStore.svelte';
import { cancelExportStream } from './jobWatcher.svelte';
import { isSubtitlePath, pickSubtitleStartDir, pickVideoExportDir } from './mediaPath';
import {
  readLastMedia,
  readMediaTrackPref,
  rememberLastMedia,
  rememberLastSubtitle,
  resolveRestoredTrack,
  savedLastSubtitle,
  writeMediaTrackPref,
} from './mediaTrackPrefs';
import { openProject, setActiveProjectId } from './projectApi';
import { refreshQa } from './qaStore.svelte';
import { describeRestoreReport, makeOfflineRecord } from './sessionResume';
import {
  app,
  clearDraftTimer,
  findState,
  hasPendingDraft,
  markPlayheadSynced,
  play,
  qa,
  refreshConfig,
  refreshDraftInfo,
  registerProjectHydrateHook,
  registerProjectResetHook,
  resetPlayheadSync,
  reviewDraft,
  runProjectHydrateHooks,
  runProjectResetHooks,
  saveDraft,
  scheduleDraftSave,
  schedulePlayheadSync,
  settings,
  setView,
  toast,
} from './state/kernel.svelte';
import { loadTuning } from './transcribeStore.svelte';
import { loadTranslations, setTrackLang, setTrackMode } from './translations.svelte';
import { stopTts } from './ttsStore.svelte';

export {
  registerProjectResetHook,
  registerProjectHydrateHook,
  runProjectResetHooks,
  runProjectHydrateHooks,
  schedulePlayheadSync,
};

let pendingMediaPath = '';
let deviceTimer: number | undefined;
let deviceTries = 0;

function scheduleDeviceRefresh() {
  clearTimeout(deviceTimer);
  deviceTries = 0;
  const tick = async () => {
    deviceTries += 1;
    if (!app.connected) return;
    if (app.config?.device === 'unknown' && deviceTries <= 6) {
      await refreshConfig().catch(() => {});
      deviceTimer = window.setTimeout(tick, 1500);
    }
  };
  deviceTimer = window.setTimeout(tick, 1500);
}

export async function boot(port: number, token: string) {
  setEndpoint(port, token);
  app.connecting = true;
  try {
    app.config = await api.config();
    app.settings = app.config.settings ?? null;
    app.connected = true;
    logEvent('info', 'app-boot', `version=${app.config.version} device=${app.config.device}`, {
      engines: app.config.engines.map((e) => `${e.key}:${e.enabled ? 'on' : 'off'}:${e.installed ? 'ready' : 'missing'}`),
      settings: app.config.settings,
    });
    await loadTuning();
    void loadExportOptions();
    void loadExportStyles();
    scheduleDeviceRefresh();
    const pending = pendingMediaPath;
    pendingMediaPath = '';
    if (pending) await openMedia(pending);
  } catch (err) {
    app.connected = false;
    toast(`连接内核失败：${(err as Error).message}`, 'error');
  } finally {
    app.connecting = false;
  }
}

export function markQuitting() {
  app.quitting = true;
}

export function markSidecarDown() {
  if (app.quitting) {
    app.connected = false;
    app.connecting = false;
    return;
  }
  const wasConnected = app.connected;
  app.connected = false;
  app.connecting = wasConnected;
  setActiveProjectId('');
  resetBackgroundJobs();
  const hadSession = Boolean(app.media || app.cues.length);
  app.media = null;
  app.cues = [];
  app.reviewSource = null;
  app.canUndo = false;
  app.canRedo = false;
  app.undoLabel = '';
  app.redoLabel = '';
  runProjectResetHooks();
  findState.open = false;
  findState.query = '';
  findState.replacement = '';
  stopTts();
  app.report = null;
  app.lastSavedPath = '';
  app.lastExportPath = '';
  app.job = null;
  app.jobMeta = null;
  app.jobKind = '';
  app.qaFillId = '';
  markExportDisconnected();
  cancelExportStream();
  resetExportProgress();
  play.time = 0;
  play.playing = false;
  play.selected = 0;
  play.stopAt = 0;
  play.focus = null;
  qa.payload = null;
  qa.open = false;
  reviewDraft.exists = false;
  reviewDraft.path = '';
  reviewDraft.count = 0;
  reviewDraft.saved_at = 0;
  reviewDraft.saving = false;
  reviewDraft.restoring = false;
  clearDraftTimer();
  if (hadSession) setView('import');
  settings.data = null;
  settings.loading = true;
  toast(
    hadSession
      ? '内核已断开，当前会话已重置；重启后请重新导入媒体'
      : '内核已断开，正在自动重启…',
    'warn',
  );
}

/** 切工程或退出前：冲刷未失焦字幕框、同步轨偏好与播放头到后端，并落地待保存草稿。 */
export async function prepareBeforeProjectSwitch(nextPath = ''): Promise<void> {
  await flushCueDraft();
  const prevPath = app.media?.path || '';
  if (prevPath) {
    const trackPref = { track: app.track, lang: app.trackLang };
    if (prevPath !== nextPath) {
      writeMediaTrackPref(prevPath, trackPref);
    }
    const curTime = Number.isFinite(play.time) ? Math.max(0, Number(play.time)) : 0;
    try {
      await api.setTrackPref({ track_pref: trackPref, playhead: curTime });
      markPlayheadSynced(curTime);
    } catch {
      // 忽略网络错误，不阻塞工程切换或退出
    }
    if (app.cues.length > 0 && hasPendingDraft()) {
      await saveDraft({ silent: true });
    }
  }
  clearDraftTimer();
}

export const flushDraftBeforeSwitch = prepareBeforeProjectSwitch;

/** 绑定新工程后：先清空上一部片的子 Store 残留，再恢复新工程的 AI 草稿/模式/播放头基线。 */
export function hydrateAfterProjectBind(bindRes: Record<string, any> | null | undefined): void {
  runProjectResetHooks();
  aiBridge.reset();
  const aiDraft = bindRes?.ai_draft ?? bindRes?.restored_ai_draft;
  if (aiDraft && typeof aiDraft === 'object' && Object.keys(aiDraft).length > 0) {
    aiBridge.applyDraft(aiDraft);
  }
  const mode = bindRes?.restored_mode ?? bindRes?.mode;
  if (mode === 'standard' || mode === 'sensitive') {
    app.mode = mode;
  }
  markPlayheadSynced(Number.isFinite(play.time) ? Math.max(0, Number(play.time)) : 0);
  runProjectHydrateHooks();
}

export async function restoreLastSession() {
  if (!app.connected || app.media) return;
  const path = readLastMedia();
  if (!path) return;
  await openMedia(path, { restoreDraft: true, recordHistory: false });
  if (!app.media) app.lastSessionOffline = makeOfflineRecord(path);
}

export async function relinkOfflineSession(newPath: string) {
  const offline = app.lastSessionOffline;
  if (!offline || !newPath) return;
  try {
    await api.relinkMedia(offline.path, newPath);
  } catch {
    // 迁移失败不挡住导入
  }
  app.lastSessionOffline = null;
  rememberLastMedia(newPath);
  await openMedia(newPath, { restoreDraft: true });
}

export async function restoreDraft(opts: { auto?: boolean } = {}) {
  if (!reviewDraft.exists || reviewDraft.count <= 0 || reviewDraft.restoring) return;
  reviewDraft.restoring = true;
  try {
    const res = await api.restoreDraft();
    applyCueSnapshot(res);
    await loadTranslations({ keepPref: true });
    const langs = Object.keys(app.translations).sort();
    const resolved = resolveRestoredTrack(readMediaTrackPref(app.media?.path || ''), langs, app.trackLang);
    app.trackLang = resolved.lang;
    app.track = resolved.track;
    if (app.media?.path) writeMediaTrackPref(app.media.path, resolved);
    setView('review');
    if (play.selected >= app.cues.length) play.selected = Math.max(0, app.cues.length - 1);
    play.focus = null;
    await refreshDraftInfo();
    await refreshQa();
    const trTag = langs.length ? '（含译文）' : '';
    const note = describeRestoreReport(res.workspace);
    const head = opts.auto
      ? `已恢复上次进度：${res.count} 条${trTag}`
      : `已恢复暂存草稿：${res.count} 条${trTag}（⌘Z 可撤回）`;
    toast(`${head}${note}`, note ? 'warn' : 'info');
  } catch (err) {
    const msg = (err as Error).message || '';
    if (opts.auto || msg.includes('还没有可恢复的暂存草稿')) {
      reviewDraft.exists = false;
      reviewDraft.count = 0;
      return;
    }
    toast(`恢复暂存失败：${msg}`, 'error');
  } finally {
    reviewDraft.restoring = false;
  }
}

export async function openMedia(
  path: string,
  opts: { restoreDraft?: boolean; recordHistory?: boolean } = {},
) {
  if (!app.connected) {
    pendingMediaPath = path;
    toast('正在启动内核，完成后会自动导入这个文件…');
    return;
  }
  if (isSubtitlePath(path)) {
    await openSubtitle(path);
    return;
  }
  const shouldRestore = opts.restoreDraft ?? true;
  await prepareBeforeProjectSwitch(path);
  app.busy = true;
  try {
    const bindRes = await openProject(path, { focus_gui: true });
    setActiveProjectId(bindRes.project_id);
    removeBackgroundJob(bindRes.project_id);
    const info = bindRes.media;
    app.media = info;
    const restored = bindRes.workspace;
    const restoreNote = describeRestoreReport(restored);
    if (restoreNote) toast(`已恢复上次工程${restoreNote}`, 'warn');
    const savedExportUi = bindRes.export_ui ?? restored?.export_ui;
    applyExportOutDirSilent('');
    if (savedExportUi && Object.keys(savedExportUi).length) applyServerExportUi(savedExportUi);
    else resetExportPanel({ record: false });
    if (!exporter.outDir) applyExportOutDirSilent(pickVideoExportDir(app.config));
    void syncClientState(false);
    setView('review', { recordHistory: opts.recordHistory });
    app.inspectorTab = 'cue';
    app.report = null;
    app.lastSavedPath = '';
    app.lastExportPath = '';
    app.job = null;
    app.jobMeta = null;
    app.qaFillId = '';
    app.reviewSource = null;
    const savedPlayhead = Number(bindRes.playhead ?? restored?.playhead ?? 0);
    play.time = Number.isFinite(savedPlayhead) && savedPlayhead > 0 && (!info.duration || savedPlayhead < info.duration) ? savedPlayhead : 0;
    play.selected = 0;
    play.focus = null;
    hydrateAfterProjectBind(bindRes);
    await refreshCues();
    await loadTranslations({ keepPref: true });
    await refreshQa();
    await refreshDraftInfo();
    rememberLastMedia(info.path);

    const restoredCues = Boolean(restored?.restored && app.cues.length);
    if (!app.cues.length) setView('transcribe', { recordHistory: opts.recordHistory });
    if (shouldRestore && !app.cues.length && !restoredCues) {
      if (reviewDraft.exists && reviewDraft.count > 0) await restoreDraft({ auto: true });
      if (!app.cues.length) {
        const saved = savedLastSubtitle();
        if (saved?.mediaPath === info.path) {
          await openSubtitle(saved.path, { remember: false, silent: true });
          if (!app.cues.length) {
            try { localStorage.removeItem('kikusub.lastSubtitle'); } catch { /* 忽略 */ }
          }
        }
      }
      if (app.cues.length) setView('review');
    } else if (app.cues.length) {
      const resolved = resolveRestoredTrack(readMediaTrackPref(info.path), Object.keys(app.translations).sort(), app.trackLang);
      app.trackLang = resolved.lang;
      app.track = resolved.track;
    }

    logEvent('info', 'media-import', `${info.name} | ${info.duration.toFixed(2)}s | ${info.video_codec}/${info.audio_codec}`, {
      path: info.path, id: info.id, needs_proxy: info.needs_proxy, proxy_ready: info.proxy_ready, size: info.size,
    });
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

export async function openSubtitle(
  path: string,
  opts: { remember?: boolean; silent?: boolean } = {},
) {
  clearDraftTimer();
  app.busy = true;
  try {
    logEvent('info', 'subtitle-import', path);
    const res = await api.importCues(path);
    applyCueSnapshot(res);
    await loadTranslations();
    setView('review');
    play.selected = 0;
    play.time = 0;
    play.focus = null;
    if (res.translations?.length || res.bilingual_imported) {
      const lang = res.translation_lang || res.translations?.[0] || app.trackLang;
      setTrackLang(lang);
      setTrackMode('both');
      scheduleDraftSave();
    }
    await refreshDraftInfo();
    await refreshQa();
    if (opts.remember !== false) {
      rememberLastSubtitle(path, app.media?.path || '');
    }
    if (!opts.silent) {
      toast(
        res.bilingual_imported
          ? `已导入双语字幕 ${res.count} 条（已切至双语模式，⌘Z 可撤回）`
          : res.translations?.length
            ? `已导入字幕 ${res.count} 条（含译文，⌘Z 可撤回）`
            : `已导入字幕 ${res.count} 条（可按 ⌘Z 撤回）`,
      );
    }
  } catch (err) {
    toast(`导入字幕失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

export async function importSubtitleFromExport() {
  const dir = pickSubtitleStartDir(app.config, app.media?.path);
  const file = await window.kikusub.pickSubtitle(dir);
  if (file) await openSubtitle(file);
}

export async function importTranslationFromExport(lang = app.trackLang) {
  if (!app.cues.length) {
    toast('请先导入或转写原文字幕，再挂译文', 'warn');
    return;
  }
  const dir = app.config?.export_dir || app.config?.output_dir || '';
  const file = await window.kikusub.pickSubtitle(dir);
  if (!file) return;
  app.busy = true;
  try {
    logEvent('info', 'translation-import', `${lang} | ${file}`);
    const res = await api.importTranslation(file, lang);
    await loadTranslations();
    setTrackLang(res.lang || lang);
    setTrackMode('both');
    await refreshCues();
    scheduleDraftSave();
    toast(`已导入 ${res.count} 条译文（${res.lang || lang}）`);
  } catch (err) {
    toast(`导入译文失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 工程重置或删除后同步清理当前渲染层会话状态。 */
export async function syncAfterProjectPurge(
  path: string,
  mode: 'reset' | 'delete',
): Promise<void> {
  if (app.lastSessionOffline?.path === path) {
    app.lastSessionOffline = null;
  }
  if (!app.media || app.media.path !== path) return;
  clearDraftTimer();
  runProjectResetHooks();
  aiBridge.reset();
  resetExportPanel({ record: false });
  app.bookmark = null;
  app.uncertain = [];
  app.cues = [];
  app.translations = {};
  app.reviewSource = null;
  app.canUndo = false;
  app.canRedo = false;
  app.undoLabel = '';
  app.redoLabel = '';
  qa.payload = null;
  qa.open = false;
  reviewDraft.exists = false;
  reviewDraft.path = '';
  reviewDraft.count = 0;
  reviewDraft.saved_at = 0;
  play.time = 0;
  play.playing = false;
  play.selected = 0;
  play.stopAt = 0;
  play.focus = null;
  resetPlayheadSync();
  if (mode === 'delete') {
    setActiveProjectId('');
    stopTts();
    app.media = null;
    app.report = null;
    app.lastSavedPath = '';
    app.lastExportPath = '';
    setView('import');
  } else {
    await Promise.all([
      refreshCues(),
      loadTranslations(),
      refreshQa(),
      refreshDraftInfo(),
    ]);
  }
}
