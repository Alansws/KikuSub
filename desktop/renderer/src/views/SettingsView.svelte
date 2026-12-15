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
  import { onDestroy } from 'svelte';

  const tab = $derived(settingsNav.tab);
  let wasConnected = false;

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
    <SettingsNav {tab} engineCount={engines.length} onchange={select} />
  </div>

  <div class="settings">
    <div class="set-content">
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

    <div class="about">
      KikuSub · 本地优先的日语字幕工作台。所有音视频与模型都在本机处理，不上传。
    </div>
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
  .set-nav-wrap > :global(.set-nav) {
    width: 100%;
    max-width: 640px;
  }
  .settings {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    background: var(--canvas);
    padding: var(--sp-4) var(--sp-6) var(--sp-8);
    display: grid;
    grid-template-columns: minmax(0, 640px);
    justify-content: center;
    align-content: start;
  }
  .set-content {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
  }
  .pane {
    min-width: 0;
  }
  .about {
    margin-top: var(--sp-4);
    padding-top: var(--sp-3);
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    text-align: center;
    font-variant-numeric: tabular-nums;
  }
</style>
