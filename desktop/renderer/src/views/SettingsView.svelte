<script lang="ts">
  /**
   * 设置：MacWhisper 双栏架构（左侧分组导航 + 顶部实时检索 / 右侧卡片详情流）。
   */
  import SettingsSidebar from '../components/settings/SettingsSidebar.svelte';
  import GeneralTab from './settings/GeneralTab.svelte';
  import AppearanceTab from './settings/AppearanceTab.svelte';
  import EngineTab from './settings/EngineTab.svelte';
  import VoiceTab from './settings/VoiceTab.svelte';
  import AiTab from './settings/AiTab.svelte';
  import AgentTab from './settings/AgentTab.svelte';
  import StorageTab from './settings/StorageTab.svelte';
  import EnvironmentTab from './settings/EnvironmentTab.svelte';
  import { app, loadSettings, loadTtsVoices, settings, tts } from '../lib/store.svelte';
  import { type SettingsTabId } from '../lib/settings/tabs';
  import {
    clearPendingAnchor,
    selectSettingsTab,
    settingsNav,
  } from '../lib/settings/nav.svelte';
  import { loadAiConfig } from '../lib/settings/aiConfig.svelte';
  import { loadDiagnostics } from '../lib/settings/diagnostics.svelte';
  import { loadSkill } from '../lib/settings/skill.svelte';
  import { loadCli } from '../lib/settings/cli.svelte';
  import { loadHardware } from '../lib/settings/hardware.svelte';
  import { clearTtsTimer, syncTtsDownloadState } from '../lib/settings/ttsPrefs.svelte';
  import { type SettingsSearchItem } from '../lib/settings/searchIndex';
  import { onDestroy, tick } from 'svelte';

  const tab = $derived(settingsNav.tab);
  const engines = $derived(settings.data?.engines ?? []);

  let wasConnected = false;
  let contentEl = $state<HTMLElement | null>(null);
  let sidebarRef = $state<{ focusSearch: () => void } | null>(null);
  let jumpToken = 0;
  let highlightTimer: ReturnType<typeof setTimeout> | null = null;
  let highlightedEl: HTMLElement | null = null;

  function openAncestorDetails(el: HTMLElement) {
    let cur: HTMLElement | null = el.parentElement;
    while (cur && cur !== contentEl) {
      if (cur instanceof HTMLDetailsElement && !cur.open) {
        cur.open = true;
      }
      cur = cur.parentElement;
    }
  }

  function applyJumpHighlight(el: HTMLElement) {
    if (highlightTimer) clearTimeout(highlightTimer);
    if (highlightedEl && highlightedEl !== el) {
      highlightedEl.classList.remove('set-jump-highlight');
    }
    highlightedEl = el;
    el.classList.add('set-jump-highlight');
    highlightTimer = setTimeout(() => {
      el.classList.remove('set-jump-highlight');
      if (highlightedEl === el) highlightedEl = null;
      highlightTimer = null;
    }, 1500);
  }

  async function scrollToAnchor(anchorId: string) {
    if (!anchorId) return;
    const token = ++jumpToken;
    await tick();

    let target: HTMLElement | null = null;
    for (let attempt = 0; attempt < 10; attempt += 1) {
      if (token !== jumpToken) return;
      const found = contentEl?.querySelector(`[data-setting-id="${anchorId}"]`);
      if (found instanceof HTMLElement) {
        target = found;
        break;
      }
      await new Promise((r) => setTimeout(r, 80));
    }

    if (token !== jumpToken) return;
    clearPendingAnchor();
    if (!target) return;

    openAncestorDetails(target);
    await tick();
    if (token !== jumpToken) return;

    target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    applyJumpHighlight(target);

    // 异步撑高二次校准：若用户 500ms 内无手动滚动/点击且上方异步数据撑开高度，静默校准一次。
    const scroller = contentEl;
    if (!scroller) return;
    let userInteracted = false;
    const markInteracted = () => {
      userInteracted = true;
    };
    scroller.addEventListener('wheel', markInteracted, { passive: true, once: true });
    scroller.addEventListener('pointerdown', markInteracted, { passive: true, once: true });
    setTimeout(() => {
      scroller.removeEventListener('wheel', markInteracted);
      scroller.removeEventListener('pointerdown', markInteracted);
      if (userInteracted || token !== jumpToken || !target?.isConnected) return;
      const sRect = scroller.getBoundingClientRect();
      const tRect = target.getBoundingClientRect();
      const tCenter = tRect.top + tRect.height / 2;
      const sCenter = sRect.top + sRect.height / 2;
      if (Math.abs(tCenter - sCenter) > 48) {
        target.scrollIntoView({ block: 'center', behavior: 'instant' });
      }
    }, 280);
  }

  function select(id: SettingsTabId) {
    selectSettingsTab(id);
    if (contentEl) contentEl.scrollTop = 0;
  }

  function jumpToResult(item: SettingsSearchItem) {
    selectSettingsTab(item.tab, item.anchorId);
  }

  $effect(() => {
    const anchor = settingsNav.pendingAnchor;
    const currentTab = settingsNav.tab;
    void currentTab;
    if (anchor) {
      void scrollToAnchor(anchor);
    }
  });

  $effect(() => {
    if (!app.connected) {
      wasConnected = false;
      return;
    }
    if (wasConnected) return;
    wasConnected = true;
    void loadSettings(true);
    void loadDiagnostics(120);
    void loadAiConfig();
    void loadSkill();
    void loadCli();
    void loadTtsVoices();
    void loadHardware(true);
  });

  $effect(() => {
    const status = tts.download?.status ?? 'idle';
    void status;
    syncTtsDownloadState();
  });

  function onWindowKeydown(e: KeyboardEvent) {
    if (!settingsNav.open) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      e.stopPropagation();
      sidebarRef?.focusSearch();
    }
  }

  onDestroy(() => {
    clearTtsTimer();
    if (highlightTimer) clearTimeout(highlightTimer);
  });
</script>

<svelte:window onkeydown={onWindowKeydown} />

<div class="settings-split">
  <SettingsSidebar
    bind:this={sidebarRef}
    {tab}
    engineCount={engines.length}
    bind:searchQuery={settingsNav.searchQuery}
    onselect={select}
    onjump={jumpToResult}
  />

  <div class="settings" bind:this={contentEl}>
    <div class="set-content">
      {#if tab === 'general'}
        <div id="set-pane-general" class="pane" role="tabpanel" aria-labelledby="set-tab-general">
          <GeneralTab />
        </div>
      {:else if tab === 'appearance'}
        <div
          id="set-pane-appearance"
          class="pane"
          role="tabpanel"
          aria-labelledby="set-tab-appearance"
        >
          <AppearanceTab />
        </div>
      {:else if tab === 'engines'}
        <div id="set-pane-engines" class="pane" role="tabpanel" aria-labelledby="set-tab-engines">
          <EngineTab />
        </div>
      {:else if tab === 'voice'}
        <div id="set-pane-voice" class="pane" role="tabpanel" aria-labelledby="set-tab-voice">
          <VoiceTab />
        </div>
      {:else if tab === 'ai'}
        <div id="set-pane-ai" class="pane" role="tabpanel" aria-labelledby="set-tab-ai">
          <AiTab />
        </div>
      {:else if tab === 'agent'}
        <div id="set-pane-agent" class="pane" role="tabpanel" aria-labelledby="set-tab-agent">
          <AgentTab />
        </div>
      {:else if tab === 'storage'}
        <div id="set-pane-storage" class="pane" role="tabpanel" aria-labelledby="set-tab-storage">
          <StorageTab />
        </div>
      {:else}
        <div id="set-pane-env" class="pane" role="tabpanel" aria-labelledby="set-tab-env">
          <EnvironmentTab />
        </div>
      {/if}
    </div>
  </div>
</div>

<style>
  .settings-split {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: row;
    background: var(--canvas);
  }
  .settings {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    background: var(--canvas);
    padding: var(--sp-5) var(--sp-6) var(--sp-8);
    display: block;
    overscroll-behavior-y: contain;
    contain: layout paint;
    transform: translateZ(0);
  }
  .set-content {
    width: 100%;
    max-width: 640px;
    margin: 0 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
  }
  .pane {
    min-width: 0;
  }
  :global(.set-jump-highlight) {
    outline: 2px solid var(--accent-ui);
    outline-offset: 4px;
    border-radius: var(--rad-card);
    transition: outline-color 0.4s var(--ease);
  }
</style>
