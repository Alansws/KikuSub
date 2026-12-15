<script lang="ts">
  import Icon from './Icon.svelte';
  import { CheckBox, MacButton } from './ui';
  import { formatBytes } from '../lib/time';
  import { setupSummary } from '../lib/engineSetup';
  import {
    app,
    loadSettings,
    loadTtsVoices,
    refreshConfig,
  } from '../lib/store.svelte';
  import { api } from '../lib/api';

  let { ondone }: { ondone: () => void } = $props();

  interface SetupItem {
    key: string;
    kind: 'asr' | 'tts';
    label: string;
    description: string;
    notes: string;
    sizeLabel: string;
    approxBytes: number;
    installed: boolean;
    sizeBytes: number;
    packageMissing: boolean;
    recommended: boolean;
    optional: boolean;
  }

  let items = $state<SetupItem[]>([]);
  let selected = $state<Record<string, boolean>>({});
  let loading = $state(true);
  let loaded = false;
  let loadError = $state('');
  let running = $state(false);
  let activeKey = $state('');
  let percent = $state(0);
  let stage = $state('');
  let error = $state('');
  let optionalOpen = $state(false);

  const selectedItems = $derived(
    items.filter((item) => selected[item.key] && !item.installed && !item.packageMissing),
  );
  const selectedCount = $derived(selectedItems.length);
  const selectedBytes = $derived(selectedItems.reduce((sum, item) => sum + item.approxBytes, 0));
  const activeItem = $derived(items.find((item) => item.key === activeKey) ?? null);
  const primaryItems = $derived(items.filter((item) => !item.optional));
  const optionalItems = $derived(items.filter((item) => item.optional));
  const primaryInstalled = $derived(primaryItems.filter((item) => item.installed).length);
  const installedCount = $derived(items.filter((item) => item.installed).length);
  const optionalInstalled = $derived(optionalItems.filter((item) => item.installed).length);
  const summaryText = $derived(
    setupSummary(items, selectedCount, formatBytes(selectedBytes)),
  );

  $effect(() => {
    if (!app.connected || loaded) return;
    loaded = true;
    void load();
  });

  $effect(() => {
    if (app.connected) return;
    const timer = setTimeout(() => {
      if (!app.connected && loading) {
        loading = false;
        loadError = '转写内核还没有连接上。请检查日志，或稍后重试。';
      }
    }, 20_000);
    return () => clearTimeout(timer);
  });

  async function load() {
    loading = true;
    loadError = '';
    try {
      const [config, voices] = await Promise.all([api.getSettings(), api.ttsVoices()]);
      const next: SetupItem[] = config.engines.map((engine) => ({
        key: engine.key,
        kind: 'asr' as const,
        label: engine.label,
        description: engine.description,
        notes: engine.notes,
        sizeLabel: engine.approx_label,
        approxBytes: engine.approx_bytes,
        installed: engine.installed,
        sizeBytes: engine.size_bytes,
        packageMissing: false,
        recommended: engine.family === 'whisper' || engine.family === 'qwen',
        optional: engine.family === 'sherpa',
      }));
      const ttsEngine = voices.engine;
      next.push({
        key: 'omnivoice',
        kind: 'tts',
        label: 'OmniVoice 音色克隆',
        description:
          '从视频里的任意一句切出 3–10 秒参考音频，用本地零样本克隆按角色声线朗读日文。',
        notes: '可选功能；首次合成才加载权重，空闲 5 分钟自动卸载。不下载也能用系统语音。',
        sizeLabel: ttsEngine.approx_label || '约 3.3 GB',
        approxBytes: 3.3 * 1024 ** 3,
        installed: ttsEngine.installed,
        sizeBytes: 0,
        packageMissing: !ttsEngine.package_installed,
        recommended: false,
        optional: true,
      });
      items = next;
      const defaultPick =
        next.find(
          (item) => item.recommended && !item.installed && !item.packageMissing,
        ) ?? null;
      selected = Object.fromEntries(
        next.map((item) => [item.key, defaultPick ? item.key === defaultPick.key : false]),
      );
    } catch (err) {
      loadError = `读取模型配置失败：${(err as Error).message}`;
    } finally {
      loading = false;
    }
  }

  function toggle(key: string) {
    if (running) return;
    selected[key] = !selected[key];
  }

  function sizeText(item: SetupItem): string {
    if (item.installed) return item.sizeBytes > 0 ? formatBytes(item.sizeBytes) : '已安装';
    return item.sizeLabel;
  }

  async function waitAsrDownload(key: string) {
    const job = await api.downloadEngine(key);
    for (;;) {
      const snap = await api.getJob(job.id);
      percent = Math.max(percent, snap.percent ?? 0);
      if (snap.stage) stage = snap.stage;
      if (snap.status === 'done') {
        percent = 100;
        return;
      }
      if (snap.status === 'error') throw new Error(snap.error || '下载失败');
      if (snap.status === 'cancelled') throw new Error('下载已取消');
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
  }

  async function waitTtsDownload() {
    const first = await api.downloadTtsModel();
    percent = Math.max(percent, first.percent ?? 0);
    if (first.stage) stage = first.stage;
    for (;;) {
      const status = await api.ttsModelStatus();
      percent = Math.max(percent, status.percent ?? 0);
      if (status.stage) stage = status.stage;
      if (status.status === 'done' || status.installed) {
        percent = 100;
        return;
      }
      if (status.status === 'error') throw new Error(status.error || '下载失败');
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  }

  async function run() {
    if (running || loading) return;
    const todo = [...selectedItems];
    if (!todo.length) {
      ondone();
      return;
    }
    running = true;
    error = '';
    try {
      for (const item of todo) {
        activeKey = item.key;
        percent = 0;
        stage = item.kind === 'tts' ? '准备下载 OmniVoice…' : '准备下载模型…';
        if (item.kind === 'tts') await waitTtsDownload();
        else await waitAsrDownload(item.key);
        item.installed = true;
      }
      stage = '全部完成';
      await Promise.allSettled([refreshConfig(), loadSettings(true), loadTtsVoices()]);
      ondone();
    } catch (err) {
      error = `${activeItem?.label ?? '模型'} 下载失败：${(err as Error).message}`;
    } finally {
      running = false;
      activeKey = '';
    }
  }
</script>

<div class="setup-overlay">
  <div class="setup-card">
    <div class="logo">KikuSub</div>
    <h1>配置本地模型</h1>
    <p class="lead">
      先装日语主力：日常对话选 Anime Whisper，需要逐字精确时间轴选 Qwen3-ASR。不选任何一项也能启动。
    </p>

    {#snippet setupRow(item: SetupItem)}
      <label
        class="engine-row"
        class:disabled={item.installed || item.packageMissing}
        class:active={running && activeKey === item.key}
        class:featured={item.recommended && !item.installed}
      >
        <CheckBox
          checked={selected[item.key] ?? false}
          disabled={running || item.installed || item.packageMissing}
          ariaLabel={`选择 ${item.label}`}
          onclick={() => toggle(item.key)}
        />
        <div class="engine-main">
          <div class="engine-title">
            <b>{item.label}</b>
            {#if item.recommended}
              <span class="tag rec">推荐</span>
            {/if}
            {#if item.optional}
              <span class="tag opt">可选</span>
            {/if}
            {#if item.installed}
              <span class="tag ok">已安装</span>
            {/if}
            {#if item.packageMissing}
              <span class="tag bad">依赖缺失</span>
            {/if}
          </div>
          <div class="engine-desc">{item.description}</div>
          {#if item.notes}
            <div class="engine-note">{item.notes}</div>
          {/if}
        </div>
        <div class="engine-size">{sizeText(item)}</div>
      </label>
    {/snippet}

    {#if loading}
      <div class="loading">
        <span class="spinner"></span>
        正在读取模型状态…
      </div>
    {:else if loadError}
      <div class="error-box">
        <span>读取失败：{loadError}</span>
        <MacButton variant="secondary" size="sm" onclick={load}>重试</MacButton>
      </div>
    {:else}
      <div class="group-head">
        <div class="group-copy">
          <h2>日语主力引擎</h2>
          <p>日常对话走 Anime Whisper；逐字对齐走 Qwen3-ASR。</p>
        </div>
        <span class="group-meta">{primaryInstalled}/{primaryItems.length} 已安装</span>
      </div>

      <div class="engine-list">
        {#each primaryItems as item (item.key)}
          {@render setupRow(item)}
        {/each}
      </div>

      {#if optionalItems.length}
        <button
          type="button"
          class="more-toggle"
          aria-expanded={optionalOpen}
          aria-controls="optional-engines"
          onclick={() => (optionalOpen = !optionalOpen)}
        >
          <span class="more-main">
            <span class="more-title">更多可选扩展</span>
            <span class="more-sub">中文 / 欧美多语识别 / 音色克隆</span>
          </span>
          <span class="more-meta">{optionalInstalled}/{optionalItems.length} 已安装</span>
          <span class="more-chev" class:open aria-hidden="true">
            <Icon name="chevron-right" size={12} />
          </span>
        </button>
        {#if optionalOpen}
          <div class="engine-list optional-list" id="optional-engines">
            {#each optionalItems as item (item.key)}
              {@render setupRow(item)}
            {/each}
          </div>
        {/if}
      {/if}
    {/if}

    {#if running}
      <div class="download">
        <div class="download-top">
          <span>{activeItem?.label ?? '准备中'} · {stage}</span>
          <b>{percent}%</b>
        </div>
        <div class="bar"><div style="width:{percent}%"></div></div>
      </div>
    {/if}

    {#if error}
      <div class="error-box">{error}</div>
    {/if}

    <div class="summary" class:summary-ok={!selectedCount && installedCount === items.length}>
      {summaryText}
    </div>

    <div class="setup-actions">
      <MacButton variant="ghost" size="md" onclick={ondone} disabled={running}>稍后再说</MacButton>
      <MacButton
        variant="primary"
        size="md"
        onclick={run}
        disabled={running || loading || Boolean(loadError) || !app.connected}
      >
        {running ? '正在配置…' : selectedCount ? '一键配置所选' : '完成'}
      </MacButton>
    </div>

    <div class="fine">
      模型只在本机使用，不会上传。之后可在「设置 → 引擎与模型」里重新配置。
    </div>
  </div>
</div>

<style>
  .setup-overlay {
    position: fixed;
    inset: 0;
    z-index: 320;
    display: grid;
    place-items: center;
    padding: var(--sp-8);
    background: var(--canvas);
    -webkit-app-region: drag;
    overflow-y: auto;
  }
  .setup-card {
    width: min(660px, 100%);
    background: var(--raise);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-6) var(--sp-6) var(--sp-5);
    -webkit-app-region: no-drag;
  }
  .logo {
    font-size: 11.5px;
    font-weight: 600;
    letter-spacing: 0.08em;
    color: var(--accent-text);
    text-transform: uppercase;
  }
  h1 {
    margin: var(--sp-2) 0 7px;
    font-size: 20px;
    line-height: 28px;
    font-weight: 650;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .lead {
    margin: 0 0 var(--sp-4);
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--ink-2);
  }
  .loading {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 22px var(--sp-1);
    font-size: 12.5px;
    color: var(--ink-3);
  }
  .spinner {
    width: 13px;
    height: 13px;
    border-radius: 50%;
    border: 2px solid var(--line);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .engine-list {
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .group-head {
    display: flex;
    align-items: flex-end;
    gap: var(--sp-3);
    margin-bottom: var(--sp-2);
  }
  .group-copy {
    min-width: 0;
  }
  .group-copy h2 {
    margin: 0;
    font-size: 13px;
    font-weight: 600;
    line-height: 18px;
    color: var(--ink);
  }
  .group-copy p {
    margin: 2px 0 0;
    font-size: 11.5px;
    line-height: 1.5;
    color: var(--ink-3);
  }
  .group-meta {
    margin-left: auto;
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .more-toggle {
    appearance: none;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin-top: var(--sp-3);
    padding: 9px var(--sp-3);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    text-align: left;
    cursor: default;
  }
  .more-toggle:hover {
    background: var(--row-hover);
  }
  .more-main {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }
  .more-title {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .more-sub {
    font-size: 11px;
    color: var(--ink-3);
  }
  .more-meta {
    margin-left: auto;
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .more-chev {
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    color: var(--ink-3);
    transition: transform 160ms var(--ease);
  }
  .more-chev.open {
    transform: rotate(90deg);
    color: var(--accent);
  }
  .optional-list {
    margin-top: var(--sp-2);
  }
  .engine-row {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 11px var(--sp-3);
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .engine-row + .engine-row::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-3);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  .engine-row:hover:not(.disabled) {
    background: var(--row-hover);
  }
  .engine-row.active {
    background: var(--accent-soft);
  }
  .engine-row.disabled {
    opacity: 0.72;
  }
  .engine-row input {
    margin-top: 2px;
    width: 14px;
    height: 14px;
    accent-color: var(--accent);
    flex: 0 0 auto;
  }
  .engine-main {
    flex: 1;
    min-width: 0;
  }
  .engine-title {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .engine-title b {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
  }
  .tag {
    height: 17px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    font-size: var(--fs-label);
    line-height: 17px;
    color: var(--ink-3);
    background: var(--well);
  }
  .tag.rec {
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  .tag.ok {
    color: var(--success);
    background: var(--success-soft);
  }
  .tag.bad {
    color: var(--danger);
    background: var(--danger-soft);
  }
  .engine-desc {
    margin-top: 3px;
    font-size: 12px;
    line-height: 1.55;
    color: var(--ink-2);
  }
  .engine-note {
    margin-top: 3px;
    font-size: 11px;
    line-height: 1.5;
    color: var(--ink-3);
  }
  .engine-size {
    flex: 0 0 auto;
    padding-left: var(--sp-2);
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .download {
    margin-top: var(--sp-3);
  }
  .download-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    font-size: 11.5px;
    color: var(--ink-3);
    margin-bottom: 5px;
  }
  .download-top b {
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .bar {
    height: 4px;
    border-radius: 2px;
    background: var(--well);
    overflow: hidden;
  }
  .bar > div {
    height: 100%;
    background: var(--accent);
    transition: width 240ms ease;
  }
  .error-box {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-top: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    font-size: 12px;
    line-height: 1.5;
    color: var(--danger);
    background: var(--danger-soft);
  }
  .summary {
    margin-top: 14px;
    font-size: 12px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .summary.summary-ok {
    color: var(--success);
  }
  .setup-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    margin-top: var(--sp-3);
  }
  .fine {
    margin-top: var(--sp-3);
    font-size: 11px;
    line-height: 1.5;
    color: var(--ink-3);
    text-align: right;
  }
</style>
