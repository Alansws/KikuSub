/**
 * Layer 1 · 质检队列纯读与面板控制（Package 2A）。
 *
 * 注意：会改写字幕与历史的 `qaAction()` 归入 Layer 2 `cuesStore.svelte.ts`，
 * 以防止 L1 `qaStore` ↔ L2 `cuesStore` 成环。
 */

import { api } from './api';
import { getActiveProjectId } from './projectState';
import { app, qa, setView } from './state/kernel.svelte';

export async function refreshQa() {
  const pid = getActiveProjectId();
  qa.loading = true;
  try {
    const payload = await api.getQa();
    if (pid !== getActiveProjectId()) return;
    qa.payload = payload;
  } catch {
    if (pid !== getActiveProjectId()) return;
    qa.payload = null;
  } finally {
    if (pid === getActiveProjectId()) qa.loading = false;
  }
}

export function setInspectorTab(tab: 'cue' | 'qa' | 'chapters') {
  if (tab === 'qa' && qa.floating) {
    qa.floating = false;
    try {
      localStorage.setItem('kikusub.qaFloating', '0');
    } catch {
      /* 忽略 */
    }
  }
  app.inspectorTab = tab;
  if (tab === 'qa') {
    qa.open = true;
    app.inspectorOpen = true;
    if (app.view !== 'review') setView('review');
    void refreshQa();
  } else {
    qa.open = false;
  }
}

export function setQaFloating(floating: boolean) {
  qa.floating = floating;
  try {
    localStorage.setItem('kikusub.qaFloating', floating ? '1' : '0');
  } catch {
    /* 忽略 */
  }
  qa.open = true;
  if (app.view !== 'review') setView('review');
  if (floating) {
    if (app.inspectorTab === 'qa') app.inspectorTab = 'cue';
    app.inspectorOpen = true;
  } else {
    app.inspectorTab = 'qa';
    app.inspectorOpen = true;
  }
  void refreshQa();
}

export async function toggleQaPanel(open?: boolean) {
  if (qa.floating) {
    qa.open = open ?? !qa.open;
    if (qa.open) await refreshQa();
    return;
  }
  const dockedOpen = qa.open && app.inspectorTab === 'qa' && app.inspectorOpen;
  const next = open ?? !dockedOpen;
  if (next) {
    app.inspectorTab = 'qa';
    qa.open = true;
    if (app.view !== 'review') setView('review');
    app.inspectorOpen = true;
    await refreshQa();
  } else {
    qa.open = false;
    if (app.inspectorTab === 'qa') app.inspectorTab = 'cue';
  }
}
