/**
 * Layer 4 · 向后兼容门面（Package 2A）。
 *
 * `store.svelte.ts` 已退化为纯再导出门面：零业务逻辑、零 `register*Bridge`。
 * 现存 156 处 `from '../lib/store.svelte'` 导入保持 100% 零改动。
 */

export type { ExportUiState } from './exportHelpers';
export {
  app,
  applyHistoryMeta,
  findState,
  focusRange,
  jumpToCue,
  play,
  previewRange,
  qa,
  refreshConfig,
  refreshDraftInfo,
  reviewDraft,
  runToastAction,
  saveDraft,
  scheduleDraftSave,
  seekTo,
  setView,
  settings,
  toast,
  tuning,
  type AppConfig,
  type View,
} from './state/kernel.svelte';

export { cancelJob } from './jobWatcher.svelte';

export {
  refreshQa,
  setInspectorTab,
  setQaFloating,
  toggleQaPanel,
} from './qaStore.svelte';

export {
  isTranslationStale,
  loadTranslations,
  setTrackLang,
  setTrackMode,
  translationAt,
  translationPendingCounts,
} from './translations.svelte';

export {
  cloneEngineReady,
  deleteTtsVoice,
  downloadTtsModel,
  extractTtsVoiceFromCue,
  loadTtsVoices,
  previewTtsVoice,
  renameTtsVoice,
  setTtsDefaultKind,
  setTtsDefaultVoiceId,
  setTtsSpeed,
  setTtsVoiceId,
  speakCue,
  speakTextTagged,
  stopTts,
  tts,
  ttsVoice,
  updateTtsRefText,
  uploadTtsVoice,
  uploadTtsVoices,
} from './ttsStore.svelte';

export {
  applyExportStylePreset,
  cancelExport,
  currentExportUiState,
  editExportUi,
  exporter,
  loadExportOptions,
  loadExportStyles,
  refreshExportPlan,
  resetExportPanel,
  resetExportStyle,
  saveExportStyle,
  scheduleExportPlan,
  setExportAspect,
  setExportChapters,
  setExportClip,
  setExportColorSpace,
  setExportFitMode,
  setExportLang,
  setExportMode,
  setExportOutDir,
  setExportResolution,
  setExportSplitByChapter,
  setExportSrt,
  setExportTrack,
  startExport,
  syncClientState,
  syncExportClipSilent,
  updateExportStyle,
} from './exportStore.svelte';

export {
  applyCueSnapshot,
  applyCueTimes,
  closeFind,
  deleteCue,
  deleteCues,
  deleteTranslation,
  exportCues,
  mergeCuesAt,
  openFind,
  qaAction,
  redo,
  refreshCues,
  replaceAllInTracks,
  replaceInCue,
  replaceInTranslation,
  splitCueAt,
  translationTextAt,
  undo,
  undoTranslation,
  updateCue,
  updateTranslation,
} from './cuesStore.svelte';

export {
  cueHistory,
  jumpCueHistory,
  loadCueHistory,
  toggleCueHistory,
} from './historyStore.svelte';

export {
  applyPreset,
  deletePreset,
  loadReport,
  loadTuning,
  refreshMedia,
  refreshPresets,
  resetParams,
  savePresetAs,
  setParam,
  startProxyJob,
  startTranscribe,
  transcribeRange,
} from './transcribeStore.svelte';

export {
  downloadEngine,
  downloadVadAsset,
  loadSettings,
  toggleEngine,
  updateSettings,
} from './settingsStore.svelte';

export {
  boot,
  importSubtitleFromExport,
  importTranslationFromExport,
  markQuitting,
  markSidecarDown,
  openMedia,
  openSubtitle,
  relinkOfflineSession,
  restoreDraft,
  restoreLastSession,
  syncAfterProjectPurge,
} from './projectLifecycle.svelte';
