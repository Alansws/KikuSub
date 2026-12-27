/**
 * Electron 原生菜单事件分发（Package 2C，从 `App.svelte` 抽离）。
 */

import { rememberAiTab } from './aiTab.svelte';
import { toggleAppearance } from './appearanceState.svelte';
import { openMonitorPanel } from './monitorPanel.svelte';
import { openPunctPanel } from './punctuationPanel.svelte';
import { isTextEntryElement } from './reviewFocus';
import { openRulesHub, rememberRulesTab } from './rulesTab.svelte';
import { openSettings } from './settings/nav.svelte';
import { shortcuts } from './shortcuts.svelte';
import { toggleSidebar } from './sidebarPrefs.svelte';
import {
  app,
  importSubtitleFromExport,
  importTranslationFromExport,
  openFind,
  restoreDraft,
  setView,
  startProxyJob,
  toggleCueHistory,
  type View,
} from './store.svelte';
import { clearOriginalTrack, removeTranslationTrack } from './trackRemoval.svelte';

export interface AppMenuDeps {
  historyStep: (kind: 'undo' | 'redo') => void;
  getReview: () => {
    api_play: () => void;
    api_step: (delta: number) => void;
  } | null;
  saveDraft: () => Promise<void>;
}

export function attachAppMenuHandler(deps: AppMenuDeps): () => void {
  function stepHistory(kind: 'undo' | 'redo') {
    // 焦点在可编辑文本框里：⌘Z 应撤输入框自己的文本，而不是字幕历史。
    if (isTextEntryElement(document.activeElement as HTMLElement | null)) {
      document.execCommand(kind);
      return;
    }
    deps.historyStep(kind);
  }

  return window.kikusub.onMenu((ev) => {
    switch (ev.type) {
      case 'undo':
        stepHistory('undo');
        break;
      case 'redo':
        stepHistory('redo');
        break;
      case 'play':
        deps.getReview()?.api_play();
        break;
      case 'prev-cue':
        deps.getReview()?.api_step(-1);
        break;
      case 'next-cue':
        deps.getReview()?.api_step(1);
        break;
      case 'view':
        if (ev.view === 'polish' || ev.view === 'reshape') rememberAiTab(ev.view);
        if (ev.view === 'rules') {
          openRulesHub();
          break;
        }
        if (ev.view === 'glossary' || ev.view === 'style' || ev.view === 'prompts') {
          rememberRulesTab(ev.view);
        }
        setView(ev.view as View);
        break;
      case 'inspector':
        app.inspectorOpen = !app.inspectorOpen;
        break;
      case 'sidebar':
        toggleSidebar();
        break;
      case 'appearance':
        toggleAppearance();
        break;
      case 'history':
        toggleCueHistory();
        break;
      case 'save-draft':
        void deps.saveDraft();
        break;
      case 'restore-draft':
        void restoreDraft();
        break;
      case 'import-subtitle':
        void importSubtitleFromExport();
        break;
      case 'import-translation':
        void importTranslationFromExport();
        break;
      case 'proxy':
        void startProxyJob();
        break;
      case 'import-proxy':
        openMonitorPanel();
        break;
      case 'clear-original':
        void clearOriginalTrack();
        break;
      case 'clear-translation':
        void removeTranslationTrack();
        break;
      case 'settings':
        openSettings();
        break;
      case 'export':
        setView('export');
        break;
      case 'find':
        openFind();
        break;
      case 'punct':
        openPunctPanel();
        break;
      case 'shortcuts':
        shortcuts.open = true;
        break;
    }
  });
}
