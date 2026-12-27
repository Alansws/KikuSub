/**
 * 应用级快捷键分发与模态层按键守卫（Package 2C，从 `App.svelte` 抽离）。
 */

import { tick } from 'svelte';
import { openAiPolish, rememberAiTab } from './aiTab.svelte';
import { arbitration, closeArbitrationDialog } from './arbitration.svelte';
import { handleRescueKey } from './audioRescue.svelte';
import {
  addPointAtPlayhead,
  cancelChapterDraft,
  chapters,
  saveChapterDraft,
  setChapterDraftEdge,
} from './chapters.svelte';
import { commandPalette } from './commandPalette.svelte';
import { condensed, toggleAutoPause, toggleSkipSilence } from './condensedState.svelte';
import { insertCueAt } from './cueInsert.svelte';
import { copySelectedCue, pasteCueAtPlayhead } from './cueClipboard.svelte';
import {
  alignSelectedCueEnd,
  alignSelectedCueStart,
  auditionSelectedCue,
  rollSeamToPlayhead,
  splitSelectedAtPlayhead,
} from './cueEditActions';
import { handleResplitKey } from './cueResplit.svelte';
import { openFillerPanel } from './fillerClean.svelte';
import { openLexiconCapture, openLexiconLookup } from './lexicon.svelte';
import { hasBlockingModalOpen } from './modalGuard.svelte';
import { modulePrefs, setLexiconEnabled } from './modulePrefs.svelte';
import { openPunctPanel } from './punctuationPanel.svelte';
import { gotoBookmark, markBookmark } from './reviewBookmark.svelte';
import { closeNotePopover, getNotePopover, stepFlag, toggleCurrentFlag } from './reviewFlags.svelte';
import { openRulesHub, rememberRulesTab } from './rulesTab.svelte';
import { closeSettings, openSettings, settingsNav } from './settings/nav.svelte';
import { comboMatches, comboOf, resolveShortcut, shortcuts } from './shortcuts.svelte';
import { toggleSidebar } from './sidebarPrefs.svelte';
import { toggleSnap } from './snapPrefs.svelte';
import { exitStageFullscreen, stageFullscreen } from './stageFullscreen.svelte';
import {
  pauseSpeed,
  resetRate,
  speedDown,
  speedDownCoarse,
  speedUp,
  speedUpCoarse,
  stepFrames,
  stepSeconds,
} from './transport.svelte';
import {
  app,
  cancelJob,
  closeFind,
  findState,
  openFind,
  play,
  qa,
  setView,
  toast,
  toggleQaPanel,
} from './store.svelte';
import { openStyleCapture } from './styleMemory.svelte';
import { toggleLastView } from './viewHistory.svelte';

export interface AppShortcutsDeps {
  getReview: () => {
    api_play: () => void;
    api_step: (delta: number) => void;
    api_resplitAtPlayhead: () => void;
    api_toggleFit: () => void;
    api_deleteSelected: () => void;
    api_findStep: (delta: number) => void;
    api_clearSelection: () => boolean;
  } | null;
  historyStep: (kind: 'undo' | 'redo') => void;
  isInsideInspector: (target: EventTarget | null) => boolean;
  isCompact: () => boolean;
  hasQuitFiles: () => boolean;
  cancelQuit: () => Promise<void> | void;
}

const NO_REPEAT_ACTIONS = new Set([
  'review.inPoint',
  'review.outPoint',
  'review.rollSeamToPlayhead',
  'review.chapterStart',
  'review.chapterEnd',
  'review.addChapterPoint',
  'review.splitAtPlayhead',
  'review.resplitAtPlayhead',
  'review.markBookmark',
  'review.gotoBookmark',
  'review.auditionCue',
  'review.toggleSnap',
  'review.toggleFit',
  'review.toggleCondensed',
  'review.toggleAutoPause',
  'review.speedDown',
  'review.speedDownCoarse',
  'review.speedPause',
  'review.speedUp',
  'review.speedUpCoarse',
  'review.speedReset',
  'view.toggleLast',
]);

const FULLSCREEN_ALLOWED_ACTIONS = new Set([
  'review.togglePlay',
  'review.prevCue',
  'review.nextCue',
  'review.stepBack',
  'review.stepForward',
  'review.stepBackSecond',
  'review.stepForwardSecond',
  'review.speedDown',
  'review.speedDownCoarse',
  'review.speedPause',
  'review.speedUp',
  'review.speedUpCoarse',
  'review.speedReset',
  'review.toggleCondensed',
  'review.toggleAutoPause',
]);

export function createAppShortcuts(deps: AppShortcutsDeps) {
  function runShortcut(id: string, keyTarget: EventTarget | null = null) {
    const review = deps.getReview();
    switch (id) {
      case 'shortcuts.open':
        shortcuts.open = !shortcuts.open;
        return;
      case 'commandPalette.open':
        commandPalette.open = !commandPalette.open;
        return;
      case 'review.togglePlay':
        if (app.view === 'review') review?.api_play();
        return;
      case 'review.prevCue':
        if (app.view === 'review') review?.api_step(-1);
        return;
      case 'review.nextCue':
        if (app.view === 'review') review?.api_step(1);
        return;
      case 'review.stepBack':
        stepFrames(-1);
        return;
      case 'review.stepForward':
        stepFrames(1);
        return;
      case 'review.stepBackSecond':
        stepSeconds(-1);
        return;
      case 'review.stepForwardSecond':
        stepSeconds(1);
        return;
      case 'review.inPoint':
        void alignSelectedCueStart();
        return;
      case 'review.outPoint':
        void alignSelectedCueEnd();
        return;
      case 'review.rollSeamToPlayhead':
        void rollSeamToPlayhead();
        return;
      case 'review.chapterStart':
        if (app.view === 'review' && app.media) setChapterDraftEdge('start', play.time);
        return;
      case 'review.chapterEnd':
        if (app.view === 'review' && app.media) setChapterDraftEdge('end', play.time);
        return;
      case 'review.addChapterPoint':
        if (app.view === 'review' && app.media) void addPointAtPlayhead();
        return;
      case 'review.splitAtPlayhead':
        void splitSelectedAtPlayhead();
        return;
      case 'review.resplitAtPlayhead':
        if (app.view === 'review') review?.api_resplitAtPlayhead();
        return;
      case 'review.auditionCue':
        auditionSelectedCue();
        return;
      case 'review.toggleSnap':
        toggleSnap();
        return;
      case 'review.toggleFit':
        if (app.view === 'review') review?.api_toggleFit();
        return;
      case 'review.toggleCondensed':
        toggleSkipSilence();
        toast(condensed.skipSilence ? '已开启浓缩播放' : '已关闭浓缩播放', 'info');
        return;
      case 'review.toggleAutoPause':
        toggleAutoPause();
        toast(condensed.autoPauseAfterCue ? '已开启单句末停顿' : '已关闭单句末停顿', 'info');
        return;
      case 'review.speedDown':
        speedDown();
        return;
      case 'review.speedDownCoarse':
        speedDownCoarse();
        return;
      case 'review.speedPause':
        pauseSpeed();
        return;
      case 'review.speedUp':
        speedUp();
        return;
      case 'review.speedUpCoarse':
        speedUpCoarse();
        return;
      case 'review.speedReset':
        resetRate();
        return;
      case 'review.deleteCue':
        if (app.view === 'review' && !deps.isInsideInspector(keyTarget)) {
          review?.api_deleteSelected();
        }
        return;
      case 'review.addCue': {
        if (app.view !== 'review') setView('review');
        void tick().then(() => insertCueAt(play.time));
        return;
      }
      case 'review.copyCue':
        void copySelectedCue();
        return;
      case 'review.pasteCue':
        void pasteCueAtPlayhead();
        return;
      case 'review.find':
        openFind();
        return;
      case 'review.cleanPunct':
        openPunctPanel();
        return;
      case 'review.cleanFillers':
        openFillerPanel();
        return;
      case 'review.lexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', {
            label: '立即开启',
            run: () => {
              setLexiconEnabled(true);
              openLexiconLookup();
            },
          });
          return;
        }
        openLexiconLookup();
        return;
      case 'review.findPrev':
        if (app.view === 'review') review?.api_findStep(-1);
        return;
      case 'review.findNext':
        if (app.view === 'review') review?.api_findStep(1);
        return;
      case 'review.markBookmark':
        if (app.view === 'review') void markBookmark();
        return;
      case 'review.gotoBookmark':
        if (app.view === 'review') gotoBookmark();
        return;
      case 'review.advanceBookmark':
        if (app.view === 'review') void markBookmark(true);
        return;
      case 'review.toggleFlag':
        if (app.view === 'review') void toggleCurrentFlag();
        return;
      case 'review.nextFlag':
        if (app.view === 'review') stepFlag(1);
        return;
      case 'review.prevFlag':
        if (app.view === 'review') stepFlag(-1);
        return;
      case 'review.toggleQa':
        void toggleQaPanel();
        return;
      case 'view.import':
        setView('import');
        return;
      case 'view.transcribe':
        setView('transcribe');
        return;
      case 'view.review':
        setView('review');
        return;
      case 'view.dual':
        setView('dual');
        return;
      case 'view.polish':
        openAiPolish();
        return;
      case 'view.reshape':
        rememberAiTab('reshape');
        setView('reshape');
        return;
      case 'view.translate':
        setView('translate');
        return;
      case 'view.export':
        setView('export');
        return;
      case 'view.lexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', {
            label: '立即开启',
            run: () => {
              setLexiconEnabled(true);
              setView('lexicon');
            },
          });
          return;
        }
        setView('lexicon');
        return;
      case 'view.style':
        openRulesHub();
        return;
      case 'view.glossary':
        rememberRulesTab('glossary');
        setView('glossary');
        return;
      case 'view.styleDirect':
        rememberRulesTab('style');
        setView('style');
        return;
      case 'view.prompts':
        rememberRulesTab('prompts');
        setView('prompts');
        return;
      case 'view.toggleLast': {
        const target = toggleLastView();
        if (target) setView(target);
        return;
      }
      case 'global.toggleSidebar':
        toggleSidebar();
        return;
      case 'review.captureStyle':
        openStyleCapture();
        return;
      case 'review.captureLexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', {
            label: '立即开启',
            run: () => {
              setLexiconEnabled(true);
              openLexiconCapture();
            },
          });
          return;
        }
        openLexiconCapture();
        return;
    }
  }

  function onKey(e: KeyboardEvent) {
    if (e.isComposing || e.keyCode === 229) return;
    if (handleRescueKey(e)) return;
    if (e.key === 'Escape' && getNotePopover()) {
      e.preventDefault();
      closeNotePopover();
      return;
    }
    if (stageFullscreen.active && e.key === 'Escape') {
      e.preventDefault();
      void exitStageFullscreen();
      return;
    }
    if (stageFullscreen.active) {
      if (e.metaKey && !e.ctrlKey && !e.altKey && ['q', 'h', 'm'].includes(e.key.toLowerCase())) {
        return;
      }
      const fsAction = resolveShortcut(e, 'review', { findOpen: false });
      if (fsAction && FULLSCREEN_ALLOWED_ACTIONS.has(fsAction.id)) {
        e.preventDefault();
        if (e.repeat && NO_REPEAT_ACTIONS.has(fsAction.id)) return;
        runShortcut(fsAction.id, e.target);
        return;
      }
      e.preventDefault();
      return;
    }

    const mod = e.metaKey || e.ctrlKey;
    if (mod && (e.key === ',' || e.code === 'Comma')) {
      e.preventDefault();
      openSettings();
      return;
    }
    if (commandPalette.open && e.key === 'Escape') {
      e.preventDefault();
      commandPalette.open = false;
      return;
    }
    if (shortcuts.open && e.key === 'Escape') {
      e.preventDefault();
      shortcuts.open = false;
      return;
    }
    if (e.key === 'Escape' && deps.hasQuitFiles()) {
      e.preventDefault();
      void deps.cancelQuit();
      return;
    }
    if (e.key === 'Escape' && arbitration.dialogOpen) {
      e.preventDefault();
      closeArbitrationDialog();
      return;
    }
    if (e.key === 'Escape' && settingsNav.open) {
      e.preventDefault();
      closeSettings();
      return;
    }
    if (e.key === 'Escape' && qa.open) {
      e.preventDefault();
      void toggleQaPanel(false);
      return;
    }
    if (e.key === 'Escape' && app.view === 'review' && findState.open) {
      e.preventDefault();
      closeFind();
      return;
    }
    if (e.key === 'Escape' && deps.isCompact() && app.inspectorOpen) {
      e.preventDefault();
      app.inspectorOpen = false;
      return;
    }
    if (hasBlockingModalOpen(deps.hasQuitFiles())) {
      if (commandPalette.open && comboMatches(e, comboOf('commandPalette.open'))) {
        e.preventDefault();
        commandPalette.open = false;
        return;
      }
      if (shortcuts.open && comboMatches(e, comboOf('shortcuts.open'))) {
        e.preventDefault();
        shortcuts.open = false;
      }
      return;
    }

    const target = e.target as HTMLElement | null;
    const typing =
      target &&
      (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);
    const textEntry =
      target &&
      (target.tagName === 'TEXTAREA' ||
        target.isContentEditable ||
        (target.tagName === 'INPUT' &&
          ['text', 'search', 'email', 'number', 'password', 'url'].includes(
            (target as HTMLInputElement).type,
          )));
    if (mod && (e.key === 'z' || e.key === 'Z')) {
      if (!textEntry) {
        e.preventDefault();
        deps.historyStep(e.shiftKey ? 'redo' : 'undo');
      }
      return;
    }

    const arrowNav = e.key === 'ArrowLeft' || e.key === 'ArrowRight';
    const nativeArrowConsumer =
      target &&
      (target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable);
    if (app.view === 'review' && arrowNav && !nativeArrowConsumer) {
      e.preventDefault();
    }

    const review = deps.getReview();
    if (handleResplitKey(e, () => review?.api_play())) return;

    if (
      app.view === 'review' &&
      !typing &&
      !shortcuts.open &&
      !mod &&
      !e.altKey &&
      !e.shiftKey &&
      e.key === 'Enter' &&
      chapters.draft
    ) {
      e.preventDefault();
      void saveChapterDraft();
      return;
    }

    const action = resolveShortcut(e, app.view, { findOpen: findState.open });
    if (action) {
      e.preventDefault();
      if (e.repeat && NO_REPEAT_ACTIONS.has(action.id)) return;
      runShortcut(action.id, e.target);
      return;
    }

    if (typing) return;

    if (
      app.view === 'review' &&
      (e.key === 'Backspace' || e.key === 'Delete') &&
      !deps.isInsideInspector(target) &&
      target?.tagName !== 'BUTTON'
    ) {
      e.preventDefault();
      review?.api_deleteSelected();
      return;
    }
    if (e.key === 'Escape' && app.job?.status === 'running') {
      cancelJob();
      return;
    }
    if (e.key === 'Escape' && app.view === 'review' && cancelChapterDraft()) {
      e.preventDefault();
      return;
    }
    if (e.key === 'Escape' && app.view === 'review' && review?.api_clearSelection()) {
      e.preventDefault();
    }
  }

  return { runShortcut, onKey };
}
