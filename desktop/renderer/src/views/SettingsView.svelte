<script lang="ts">
  /**
   * 设置：居中 640px 的 macOS System Settings 分组流。
   * 顶部凹槽页签（引擎 / 外观 / Agent 与 AI / 环境与诊断 / 个人词库），
   * 消除与顶栏重复的页内标题与左侧二级导航栏。
   *
   * `label` 是 2–4 字的短标签，完整说法在 `SETTINGS_TABS` 的 `hint` 里（读屏与
   * InfoTooltip 仍在）。第 5 页「个人词库」是 2026-12-09 加的，加它的同时把前两项
   * 缩短并给 `.set-nav` 加了横向滚动兜底，详见执行方案 §2.4 的宽度实测表。
   */
  import SettingsNav from '../components/settings/SettingsNav.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../components/ui';
  import EngineTab from './settings/EngineTab.svelte';
  import AppearanceTab from './settings/AppearanceTab.svelte';
  import AiTab from './settings/AiTab.svelte';
  import EnvironmentTab from './settings/EnvironmentTab.svelte';
  import { app, loadSettings, loadTtsVoices, settings, tts } from '../lib/store.svelte';
  import { type SettingsTabId } from '../lib/settings/tabs';
  import { selectSettingsTab, settingsNav } from '../lib/settings/nav.svelte';
  import { loadAiConfig } from '../lib/settings/aiConfig.svelte';
  import { loadDiagnostics } from '../lib/settings/diagnostics.svelte';
  import { loadSkill } from '../lib/settings/skill.svelte';
  import { loadCli } from '../lib/settings/cli.svelte';
  import { loadHardware } from '../lib/settings/hardware.svelte';
  import { clearTtsTimer, syncTtsDownloadState } from '../lib/settings/ttsPrefs.svelte';
  import { filterSettingsSearch, type SettingsSearchItem } from '../lib/settings/searchIndex';
  import { onDestroy, tick } from 'svelte';

  const tab = $derived(settingsNav.tab);
  let wasConnected = false;
  let searchQuery = $state('');
  let contentEl = $state<HTMLElement | null>(null);
  const searchResults = $derived(filterSettingsSearch(searchQuery));

  async function jumpToResult(item: SettingsSearchItem) {
    selectSettingsTab(item.tab);
    searchQuery = '';
    await tick();
    if (!contentEl) return;
    let target: Element | null = item.anchorId
      ? contentEl.querySelector(`[data-setting-id="${item.anchorId}"]`)
      : null;
    if (!target) {
      const rows = contentEl.querySelectorAll('.set-row-title, h3, h2');
      for (const el of rows) {
        if (el.textContent && el.textContent.includes(item.title.slice(0, 4))) {
          target = el;
          break;
        }
      }
    }
    if (target instanceof HTMLElement) {
      target.scrollIntoView({ block: 'center', behavior: 'smooth' });
      target.classList.add('set-jump-highlight');
      setTimeout(() => target?.classList.remove('set-jump-highlight'), 1200);
    }
  }

  const engines = $derived(settings.data?.engines ?? []);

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

  onDestroy(clearTtsTimer);

  function select(id: SettingsTabId) {
    selectSettingsTab(id);
  }
</script>

<div class="settings-shell">
  <div class="set-nav-wrap">
    <div class="set-nav-bar">
      <SettingsNav {tab} engineCount={engines.length} onchange={select} />
      <div class="set-search-wrap">
        <input
          type="search"
          class="set-search"
          bind:value={searchQuery}
          placeholder="搜索设置项"
          aria-label="搜索设置项"
        />
      </div>
    </div>
  </div>

  <div class="settings" bind:this={contentEl}>
    <div class="set-content">
    {#if searchQuery.trim()}
      <InsetGroup title="搜索匹配项">
        {#if !searchResults.length}
          <InsetRow label="没有匹配的设置项">
            <MacButton variant="ghost" size="sm" onclick={() => (searchQuery = '')}>清除</MacButton>
          </InsetRow>
        {:else}
          {#each searchResults as item (item.title)}
            <InsetRow label={item.title} sublabel={`${item.tabLabel} · ${item.desc}`}>
              <MacButton variant="secondary" size="sm" onclick={() => void jumpToResult(item)}>
                前往
              </MacButton>
            </InsetRow>
          {/each}
        {/if}
      </InsetGroup>
    {/if}
    {#if tab === 'engines'}
      <div id="set-pane-engines" class="pane" role="tabpanel" aria-labelledby="set-tab-engines">
        <EngineTab />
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
    {:else if tab === 'ai'}
      <div id="set-pane-ai" class="pane" role="tabpanel" aria-labelledby="set-tab-ai">
        <AiTab />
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
  .settings-shell {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--canvas);
  }
  /* 页签固定在滚动容器之外：内容再长也不会从页签上方的缝隙露出半截文字。 */
  .set-nav-wrap {
    flex: 0 0 auto;
    padding: var(--sp-2) var(--sp-6);
    border-bottom: 1px solid var(--line);
    background: var(--canvas);
    display: flex;
    justify-content: center;
  }
  .set-nav-bar {
    width: 100%;
    max-width: 720px;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
  }
  .set-nav-bar > :global(.set-nav) {
    flex: 1;
    min-width: 0;
  }
  .set-search-wrap {
    flex: 0 0 180px;
  }
  .set-search {
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font-size: var(--fs-sm);
  }
  .set-search:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .settings {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    background: var(--canvas);
    padding: var(--sp-4) var(--sp-6) var(--sp-8);
    display: block;
    overscroll-behavior-y: contain;
    contain: layout paint;
    transform: translateZ(0);
  }
  .set-content {
    width: 100%;
    max-width: 720px;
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
