<script lang="ts">
  import Icon from '../Icon.svelte';
  import ParamPanel from '../ParamPanel.svelte';
  import { MacButton } from '../ui';
  import {
    applyPreset,
    deletePreset,
    savePresetAs,
    tuning,
  } from '../../lib/store.svelte';

  let { engine }: { engine: string } = $props();

  let open = $state(false);
  let picked = $state('');
  let presetName = $state('');

  const presetsForEngine = $derived(tuning.presets.filter((p) => p.engine === engine));
  const deletablePreset = $derived(
    picked || (tuning.activePresetEngine === engine ? tuning.activePreset : ''),
  );
  const paramCount = $derived.by(() => {
    const entry = tuning.schema?.find((item) => item.key === engine);
    return (entry?.groups ?? []).reduce((sum, group) => sum + (group.params?.length ?? 0), 0);
  });
  const changedCount = $derived.by(() => {
    const entry = tuning.schema?.find((item) => item.key === engine);
    const current = tuning.values[engine] ?? {};
    if (!entry?.defaults) return 0;
    return Object.entries(current).filter(([key, value]) => entry.defaults[key] !== value).length;
  });

  let lastPresetEngine = '';
  $effect(() => {
    const current = engine;
    if (!lastPresetEngine) {
      lastPresetEngine = current;
      return;
    }
    if (lastPresetEngine === current) return;
    lastPresetEngine = current;
    picked = '';
    if (tuning.activePresetEngine && tuning.activePresetEngine !== current) {
      tuning.activePreset = '';
      tuning.activePresetEngine = '';
    }
  });

  async function onPick(name: string) {
    picked = name;
    if (!name) return;
    const ok = await applyPreset(name, engine);
    if (!ok) picked = '';
  }

  async function onSave() {
    await savePresetAs(presetName || picked, engine);
    presetName = '';
  }

  async function onDelete() {
    const target = deletablePreset;
    if (!target) return;
    await deletePreset(target);
    picked = '';
  }
</script>

<section class="expert-card" class:open>
  <button
    type="button"
    class="expert-head"
    aria-expanded={open}
    aria-controls="expert-params-body"
    onclick={() => (open = !open)}
  >
    <span class="chev" class:open aria-hidden="true">
      <Icon name="chevron-right" size={11} />
    </span>
    <span class="expert-title">专家参数与预设 · VAD / 分句阈值</span>
    <span class="expert-meta">
      {#if deletablePreset}
        当前预设：{deletablePreset}{#if changedCount} · 已改 {changedCount} 项{/if}
      {:else if open}
        收合
      {:else}
        {paramCount ? `${paramCount} 项` : '按需调整'}{#if changedCount} · 已改 {changedCount} 项{/if}
      {/if}
    </span>
  </button>

  {#if open}
    <div class="expert-body" id="expert-params-body">
      <div class="preset-bar">
        <span class="pb-label">预设</span>
        <select
          value={picked}
          title="只显示与当前识别引擎绑定的预设"
          aria-label="按当前引擎载入预设"
          onchange={(e) => onPick(e.currentTarget.value)}
        >
          <option value="">（未选择）</option>
          {#each presetsForEngine as p (p.name)}
            <option value={p.name}>{p.name}</option>
          {/each}
        </select>
        <input
          class="preset-input"
          bind:value={presetName}
          placeholder="存为新预设"
          aria-label="新预设名称"
          onkeydown={(e) => {
            if (e.key === 'Enter') onSave();
          }}
        />
        <MacButton
          variant="secondary"
          size="sm"
          onclick={onSave}
          disabled={!presetName.trim() && !picked}
        >
          <Icon name="check" size={11} />保存
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          icon
          onclick={onDelete}
          disabled={!deletablePreset}
          title="删除当前引擎的已选预设"
          ariaLabel="删除预设"
        >
          <Icon name="trash" size={11} />
        </MacButton>
      </div>

      <ParamPanel {engine} />
    </div>
  {/if}
</section>

<style>
  .expert-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
    min-width: 0;
  }

  .expert-head {
    appearance: none;
    width: 100%;
    min-height: 40px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-4);
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: 12.5px;
    font-weight: 500;
    text-align: left;
    cursor: default;
    min-width: 0;
    transition: background var(--dur-fast) var(--ease);
  }
  .expert-head:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .expert-head:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }

  .chev {
    display: grid;
    place-items: center;
    color: var(--ink-3);
    flex: 0 0 auto;
    transition: transform 160ms var(--ease);
  }
  .chev.open {
    transform: rotate(90deg);
    color: var(--accent);
  }

  .expert-title {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .expert-meta {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .expert-body {
    border-top: 0.5px solid var(--line-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
    min-width: 0;
  }

  .preset-bar {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    min-width: 0;
  }
  .pb-label {
    font-size: 12px;
    font-weight: 550;
    color: var(--ink-2);
  }
  .preset-bar select {
    appearance: none;
    height: 26px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background-color: var(--well);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    padding: 0 22px 0 var(--sp-2);
    max-width: 220px;
    min-width: 140px;
    background-image: linear-gradient(45deg, transparent 50%, var(--ink-3) 50%),
      linear-gradient(135deg, var(--ink-3) 50%, transparent 50%);
    background-position: calc(100% - 12px) 11px, calc(100% - 8px) 11px;
    background-size: 4px 4px, 4px 4px;
    background-repeat: no-repeat;
  }
  .preset-input {
    width: 150px;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
  }
  .preset-input:focus {
    outline: none;
    border-color: var(--accent);
    background: var(--raise);
  }
</style>
