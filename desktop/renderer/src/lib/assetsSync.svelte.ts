/**
 * 全局资源库（词库 / 风格校准 / 提示词库 / 全局专名总库）实时同步协调器。
 *
 * 结合三条通道：
 * 1. WebSocket `assets_changed`（按域 150ms 防抖推送）；
 * 2. 轻量磁盘指纹对账 `GET /api/assets/versions`（focus / WS 重连 / 切入资产页）；
 * 3. 编辑态保护 + `pending` 自动冲刷 + 单域单飞防并发乱序。
 */

import { req } from './api';
import {
  diffAssetVersions,
  normalizeAssetDomain,
  assetDomainForView,
  shouldRunCooldown,
  type AssetDomain,
  type AssetVersionMap,
} from './assetsSyncHelpers';
import { loadGlobalGlossary, loadGlossary, matchGlobalForCurrentProject } from './glossary.svelte';
import { lexicon, loadLexicon, searchLexiconCards } from './lexicon.svelte';
import { reviewStage } from './lexiconReviewStore.svelte';
import { loadPrompts } from './promptStore.svelte';
import { app } from './store.svelte';
import { loadStyleMemory, styleMemory } from './styleMemory.svelte';
import { onWorkspaceEvent } from './workspaceSocket.svelte';

const DEBOUNCE_MS = 150;
const DEFAULT_COOLDOWN_MS = 2000;

export const assetsSync = $state({
  pending: [] as AssetDomain[],
});

let lastVersions: AssetVersionMap | null = null;
let lastVersionCheckAt = 0;
const inFlight = new Set<AssetDomain>();
const rerun = new Set<AssetDomain>();
const debounceTimers = new Map<AssetDomain, number>();

function addPending(domain: AssetDomain): void {
  if (!assetsSync.pending.includes(domain)) {
    assetsSync.pending = [...assetsSync.pending, domain];
  }
}

function removePending(domain: AssetDomain): void {
  if (assetsSync.pending.includes(domain)) {
    assetsSync.pending = assetsSync.pending.filter((d) => d !== domain);
  }
}

function isEditingTextControl(): boolean {
  if (typeof document === 'undefined') return false;
  const el = document.activeElement;
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable) return true;
  if (el instanceof HTMLTextAreaElement) return !el.disabled && !el.readOnly;
  if (el instanceof HTMLInputElement) {
    if (el.disabled || el.readOnly) return false;
    const t = (el.type || 'text').toLowerCase();
    return ['text', 'search', 'url', 'tel', 'email', 'password', 'number'].includes(t);
  }
  return false;
}

export function isDomainBusy(domain: AssetDomain): boolean {
  if (domain === 'lexicon') {
    return (
      lexicon.captureOpen ||
      lexicon.importOpen ||
      Boolean(lexicon.drawerId) ||
      reviewStage.open
    );
  }
  if (domain === 'style') {
    return (
      styleMemory.captureOpen ||
      styleMemory.editOpen ||
      Boolean(styleMemory.drawerId) ||
      styleMemory.importOpen ||
      styleMemory.harvestOpen ||
      styleMemory.distillOpen ||
      (app.view === 'style' && isEditingTextControl())
    );
  }
  if (domain === 'prompts') {
    return app.view === 'prompts' && isEditingTextControl();
  }
  return app.view === 'glossary' && isEditingTextControl();
}

async function fetchVersions(): Promise<AssetVersionMap | null> {
  try {
    const res = await req<{ versions?: AssetVersionMap }>('/api/assets/versions');
    return res?.versions ?? null;
  } catch {
    return null;
  }
}

async function syncLastVersionsSilently(): Promise<void> {
  const next = await fetchVersions();
  if (next) lastVersions = next;
}

async function executeDomainRefresh(domain: AssetDomain): Promise<void> {
  if (domain === 'lexicon') {
    await loadLexicon(true);
    if (lexicon.query.trim()) {
      void searchLexiconCards(lexicon.query);
    }
    return;
  }
  if (domain === 'style') {
    await loadStyleMemory(true);
    return;
  }
  if (domain === 'prompts') {
    await loadPrompts(true);
    return;
  }
  await loadGlobalGlossary();
  if (app.cues.length > 0) {
    void matchGlobalForCurrentProject();
  }
}

export async function refreshAssetDomain(
  domain: AssetDomain,
  opts?: { respectDraft?: boolean },
): Promise<void> {
  if (!app.connected) return;
  if (opts?.respectDraft !== false && isDomainBusy(domain)) {
    addPending(domain);
    return;
  }
  if (inFlight.has(domain)) {
    rerun.add(domain);
    return;
  }
  inFlight.add(domain);
  try {
    await executeDomainRefresh(domain);
    removePending(domain);
    void syncLastVersionsSilently();
  } finally {
    inFlight.delete(domain);
    if (rerun.has(domain)) {
      rerun.delete(domain);
      void refreshAssetDomain(domain, { respectDraft: true });
    }
  }
}

export async function checkAssetVersions(opts?: {
  force?: boolean;
  cooldownMs?: number;
}): Promise<void> {
  if (!app.connected) return;
  const now = Date.now();
  const cooldownMs = opts?.cooldownMs ?? DEFAULT_COOLDOWN_MS;
  if (!opts?.force && !shouldRunCooldown(lastVersionCheckAt, now, cooldownMs)) {
    return;
  }
  lastVersionCheckAt = now;
  const next = await fetchVersions();
  if (!next) return;
  const changed = diffAssetVersions(lastVersions, next);
  lastVersions = next;
  for (const domain of changed) {
    void refreshAssetDomain(domain, { respectDraft: true });
  }
}

export function flushPendingAssets(): void {
  if (!app.connected || !assetsSync.pending.length) return;
  for (const domain of [...assetsSync.pending]) {
    if (!isDomainBusy(domain)) {
      removePending(domain);
      void refreshAssetDomain(domain, { respectDraft: true });
    }
  }
}

export function refreshAssetsOnViewEnter(view: string): void {
  if (!app.connected) return;
  if (view === 'glossary') {
    void loadGlossary(true);
  }
  if (assetDomainForView(view)) {
    void checkAssetVersions({ force: true });
  }
}

function scheduleDebouncedRefresh(domain: AssetDomain): void {
  const existing = debounceTimers.get(domain);
  if (existing !== undefined) {
    window.clearTimeout(existing);
  }
  const id = window.setTimeout(() => {
    debounceTimers.delete(domain);
    void refreshAssetDomain(domain, { respectDraft: true });
  }, DEBOUNCE_MS);
  debounceTimers.set(domain, id);
}

export function startAssetsSync(): () => void {
  const unsub = onWorkspaceEvent((ev) => {
    if (ev.type === 'assets_changed') {
      const domain = normalizeAssetDomain(ev.domain);
      if (domain) {
        scheduleDebouncedRefresh(domain);
        void syncLastVersionsSilently();
      }
      return;
    }
    if (ev.type === 'connected') {
      void checkAssetVersions({ force: true });
    }
  });
  void checkAssetVersions({ force: true });
  return () => {
    unsub();
    for (const id of debounceTimers.values()) {
      window.clearTimeout(id);
    }
    debounceTimers.clear();
    lastVersions = null;
    lastVersionCheckAt = 0;
    assetsSync.pending = [];
  };
}
