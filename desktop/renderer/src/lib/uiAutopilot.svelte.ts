/**
 * 前端 UI 语义遥控执行器（Agent Autopilot）。
 *
 * 接收来自 `/ws/workspace` 的 `ui_command` 事件，直接驱动真实的 Svelte Store / 视图 / 动作，
 * 并在需要时调用 Electron 原生 `capturePage()` 截屏，通过 `POST /api/ui/reply` 回传结构化结果。
 */

import { tick } from 'svelte';

import { req } from './api';
import { closeBatchModal, openBatchModal } from './batchStore.svelte';
import { commandPalette } from './commandPalette.svelte';
import { dual } from './dualReview.svelte';
import {
  closeGlossary,
  generateExtractPrompt,
  glossary,
  openGlossary,
  saveGlossaryEntries,
  scanFilm,
  toggleGlossary,
  type GlossaryTab,
} from './glossary.svelte';
import { lexicon } from './lexicon.svelte';
import {
  prompts,
  setActivePromptCategory,
  writeProjectBackground,
  type PromptCategory,
} from './promptStore.svelte';
import { closeSettings, openSettings, settingsNav } from './settings/nav.svelte';
import type { SettingsTabId } from './settings/tabs';
import { shortcuts } from './shortcuts.svelte';
import { sidebarPrefs, toggleSidebar } from './sidebarPrefs.svelte';
import { toggleStageFullscreen } from './stageFullscreen.svelte';
import { app, play, setView, type View } from './store.svelte';
import { closeStyleDrawer, openStyleDrawer, styleMemory } from './styleMemory.svelte';
import type { WorkspaceEvent } from './workspaceSocket.svelte';

const VALID_VIEWS: readonly View[] = [
  'import',
  'transcribe',
  'review',
  'dual',
  'polish',
  'reshape',
  'translate',
  'export',
  'lexicon',
  'style',
  'glossary',
  'prompts',
  'settings',
];

const VALID_ACTIONS = [
  'sidebar.toggle',
  'review.select_cue',
  'review.toggle_inspector',
  'review.toggle_glossary',
  'review.toggle_fullscreen',
  'review.seek',
  'batch.open',
  'batch.close',
  'style.open_drawer',
  'style.close_drawer',
  'glossary.open_drawer',
  'glossary.close_drawer',
  'glossary.switch_scope',
  'glossary.scan',
  'glossary.extract_prompt',
  'prompts.select_category',
  'prompts.set_background',
  'lexicon.search',
  'lexicon.clear_search',
  'modal.open_shortcuts',
  'modal.open_palette',
  'modal.close',
] as const;

function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    if (typeof requestAnimationFrame === 'undefined') {
      setTimeout(resolve, 16);
      return;
    }
    requestAnimationFrame(() => resolve());
  });
}

function currentModal(): string {
  if (settingsNav.open) return 'settings';
  if (commandPalette.open) return 'commandPalette';
  if (shortcuts.open) return 'shortcuts';
  return '';
}

function availableActionsForView(view: View): string[] {
  const base = ['sidebar.toggle', 'batch.open', 'batch.close', 'modal.open_shortcuts', 'modal.open_palette', 'modal.close'];
  if (view === 'review') {
    return [
      ...base,
      'review.select_cue',
      'review.toggle_inspector',
      'review.toggle_glossary',
      'review.toggle_fullscreen',
      'review.seek',
      'glossary.open_drawer',
      'glossary.close_drawer',
    ];
  }
  if (view === 'style') {
    return [...base, 'style.open_drawer', 'style.close_drawer'];
  }
  if (view === 'glossary') {
    return [...base, 'glossary.switch_scope', 'glossary.scan', 'glossary.extract_prompt'];
  }
  if (view === 'prompts') {
    return [...base, 'prompts.select_category', 'prompts.set_background'];
  }
  if (view === 'lexicon') {
    return [...base, 'lexicon.search', 'lexicon.clear_search'];
  }
  return [...base, 'glossary.open_drawer', 'glossary.close_drawer'];
}

export function collectUiState(): Record<string, unknown> {
  return {
    view: app.view,
    inspectorOpen: app.inspectorOpen,
    inspectorTab: app.inspectorTab,
    glossaryOpen: glossary.open,
    glossaryTab: glossary.tab,
    glossaryScope: glossary.scope,
    sidebarCollapsed: sidebarPrefs.collapsed,
    settingsOpen: settingsNav.open,
    settingsTab: settingsNav.tab,
    activeModal: currentModal(),
    mediaPath: app.media?.path ?? '',
    cueCount: app.cues.length,
    selectedCueIndex: play.selected,
    playheadTime: play.time,
    hasAltReview: dual.exists,
    translations: Object.keys(app.translations),
    promptCategory: prompts.activeCategory,
    lexiconQuery: lexicon.query,
    availableActions: availableActionsForView(app.view),
  };
}

async function runGoto(params: Record<string, unknown>): Promise<Record<string, unknown>> {
  const view = String(params.view ?? '').trim() as View;
  if (!VALID_VIEWS.includes(view)) {
    throw new Error(`未知视图：${view}（可选：${VALID_VIEWS.join(', ')}）`);
  }
  const tab = String(params.tab ?? '').trim();
  if (view === 'settings') {
    openSettings((tab || undefined) as SettingsTabId | undefined);
  } else {
    if (settingsNav.open) closeSettings();
    setView(view);
  }
  if (view === 'review' && (tab === 'cue' || tab === 'qa' || tab === 'chapters')) {
    app.inspectorTab = tab;
  }
  if (view === 'prompts' && tab) {
    setActivePromptCategory(tab as PromptCategory);
  }
  const cueIdx = params.cue_index ?? params.cueIndex;
  if (typeof cueIdx === 'number' && Number.isFinite(cueIdx) && app.cues.length > 0) {
    play.selected = Math.max(0, Math.min(app.cues.length - 1, Math.trunc(cueIdx)));
  }
  await tick();
  await nextFrame();
  return collectUiState();
}

async function runAct(params: Record<string, unknown>): Promise<Record<string, unknown>> {
  const name = String(params.name ?? params.action ?? '').trim();
  const args = (params.args && typeof params.args === 'object' ? params.args : {}) as Record<string, unknown>;

  switch (name) {
    case 'sidebar.toggle':
      toggleSidebar();
      break;
    case 'review.select_cue': {
      const idx = Number(args.index ?? args.cue_index ?? 0);
      if (Number.isFinite(idx) && app.cues.length > 0) {
        play.selected = Math.max(0, Math.min(app.cues.length - 1, Math.trunc(idx)));
      }
      break;
    }
    case 'review.toggle_inspector':
      app.inspectorOpen = !app.inspectorOpen;
      break;
    case 'review.toggle_glossary':
      toggleGlossary();
      break;
    case 'review.toggle_fullscreen': {
      const frame = typeof document !== 'undefined' ? document.querySelector<HTMLElement>('.stage .player .frame') : null;
      if (app.view !== 'review' || !frame) {
        throw new Error('当前不在核对台或找不到监看容器 .stage .player .frame');
      }
      await toggleStageFullscreen(frame);
      break;
    }
    case 'batch.open':
      openBatchModal();
      break;
    case 'batch.close':
      closeBatchModal();
      break;
    case 'style.open_drawer': {
      const id = String(args.id ?? '').trim();
      const row = styleMemory.examples.find((item) => item.id === id);
      if (!row) {
        throw new Error(`找不到风格样本：${id || '(空 id)'}`);
      }
      openStyleDrawer(row);
      break;
    }
    case 'style.close_drawer':
      closeStyleDrawer();
      break;
    case 'review.seek': {
      const time = Number(args.time ?? 0);
      if (Number.isFinite(time) && time >= 0) {
        play.time = time;
        play.seekNonce += 1;
      }
      break;
    }
    case 'glossary.open_drawer': {
      const tab = (String(args.tab ?? 'entities') as GlossaryTab) || 'entities';
      openGlossary(tab);
      break;
    }
    case 'glossary.close_drawer':
      closeGlossary();
      break;
    case 'glossary.switch_scope': {
      const scope = args.scope === 'media' ? 'media' : 'series';
      if (scope !== glossary.scope) {
        await saveGlossaryEntries(
          glossary.entries.map((item) => ({ ...item })),
          scope,
        );
      }
      break;
    }
    case 'glossary.scan':
      await scanFilm();
      break;
    case 'glossary.extract_prompt':
      await generateExtractPrompt();
      break;
    case 'prompts.select_category': {
      const cat = String(args.category ?? 'translate') as PromptCategory;
      setActivePromptCategory(cat);
      break;
    }
    case 'prompts.set_background': {
      const text = String(args.text ?? args.background ?? '');
      writeProjectBackground(text, app.media?.path ?? '');
      break;
    }
    case 'lexicon.search':
      lexicon.query = String(args.query ?? '');
      break;
    case 'lexicon.clear_search':
      lexicon.query = '';
      break;
    case 'modal.open_shortcuts':
      shortcuts.open = true;
      break;
    case 'modal.open_palette':
      commandPalette.open = true;
      break;
    case 'modal.close':
      closeSettings();
      closeBatchModal();
      shortcuts.open = false;
      commandPalette.open = false;
      break;
    default:
      throw new Error(`未知 UI 动作：${name}（合法动作：${VALID_ACTIONS.join(', ')}）`);
  }

  await tick();
  await nextFrame();
  return collectUiState();
}

async function runScreenshot(): Promise<Record<string, unknown>> {
  const capture = window.kikusub?.capturePage;
  if (!capture) {
    throw new Error('当前环境不支持 capturePage()');
  }
  const res = await capture();
  if (!res?.ok || !res.pngBase64) {
    throw new Error(res?.error || 'capturePage() 截屏失败');
  }
  return {
    pngBase64: res.pngBase64,
    size: res.size ?? null,
  };
}

export async function handleUiCommand(ev: WorkspaceEvent): Promise<void> {
  const cmdId = String(ev.id ?? '');
  const action = String(ev.action ?? '');
  const params = (ev.params && typeof ev.params === 'object' ? ev.params : {}) as Record<string, unknown>;
  if (!cmdId || !action) return;

  let ok = true;
  let data: Record<string, unknown> = {};
  let error = '';

  try {
    if (action === 'ui.state') {
      data = collectUiState();
    } else if (action === 'ui.goto') {
      data = await runGoto(params);
    } else if (action === 'ui.act') {
      data = await runAct(params);
    } else if (action === 'ui.screenshot') {
      data = await runScreenshot();
    } else {
      ok = false;
      error = `未知指令：${action}`;
    }
  } catch (err) {
    ok = false;
    error = err instanceof Error ? err.message : String(err);
  }

  try {
    await req('/api/ui/reply', {
      method: 'POST',
      body: JSON.stringify({ id: cmdId, ok, data, error }),
    });
  } catch {
    /* 避免未捕获异常 */
  }
}
