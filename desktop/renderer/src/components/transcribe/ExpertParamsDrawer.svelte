<script lang="ts">
  import Icon from '../Icon.svelte';
  import ParamPanel from '../ParamPanel.svelte';
  import { MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import {
    applyPreset,
    deletePreset,
    savePresetAs,
    tuning,
  } from '../../lib/store.svelte';

  let {
    engine,
    outputFormat = $bindable('SRT'),
  }: {
    engine: string;
    outputFormat?: string;
  } = $props();

  const formatOptions: SegmentOption[] = [
    { value: 'SRT', label: 'SRT' },
    { value: 'VTT', label: 'VTT' },
    { value: 'TXT', label: 'TXT' },
  ];

  let open = $state(false);
  // 重挂载（切产出 / 切页回来）时把已激活的预设接回下拉，避免「当前预设：X」与「未选择」打架。
  let picked = $state(
    tuning.activePresetEngine === engine ? tuning.activePreset : '',
  );
  let presetName = $state('');
  /** 预设行默认只留「预设 ⌄ + 存为预设」，点「存为预设」才展开命名输入（Stage 4B）。 */
  let naming = $state(false);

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
    const name = presetName.trim();
    if (!name) return;
    await savePresetAs(name, engine);
    picked = name;
    presetName = '';
    naming = false;
  }

  function toggleNaming() {
    naming = !naming;
    if (!naming) presetName = '';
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
    <span class="expert-title">参数与预设</span>
    <span class="expert-meta">
      {#if deletablePreset}
        当前预设：{deletablePreset}{#if changedCount} · 已改 {changedCount} 项{/if}
      {:else if open}
        收合
      {:else}
        {paramCount ? `${paramCount} 项` : '按需调整'}{#if changedCount} · 已改 {changedCount} 项{/if}
      {/if}
      {#if outputFormat !== 'SRT'} · {outputFormat}{/if}
    </span>
  </button>

  {#if open}
    <div class="expert-body" id="expert-params-body">
      <!-- 预设行（Stage 4B）：默认只留「预设 ⌄ + 存为预设」；删除只在有已选预设时出现，
           不再常驻三个灰掉的禁用态控件。按钮文案不带尾省略号（全站动作标签口径）。 -->
      <div class="preset-bar">
        <span class="pb-label">预设</span>
        <!-- 2026-12：裸 `<select>` → `SelectControl`。 -->
        <SelectControl
          class="preset-select-wrap"
          selectClass="preset-select"
          value={picked}
          title="只显示与当前识别引擎绑定的预设"
          ariaLabel="按当前引擎载入预设"
          onchange={(e) => onPick(e.currentTarget.value)}
        >
          <option value="">（未选择）</option>
          {#each presetsForEngine as p (p.name)}
            <option value={p.name}>{p.name}</option>
          {/each}
        </SelectControl>
        <MacButton
          variant="secondary"
          size="sm"
          active={naming}
          onclick={toggleNaming}
          title="把当前参数存为新预设"
        >
          <Icon name="plus" size={11} />存为预设
        </MacButton>
        {#if deletablePreset}
          <MacButton
            variant="ghost"
            size="sm"
            icon
            onclick={onDelete}
            title={`删除当前引擎的已选预设「${deletablePreset}」`}
            ariaLabel="删除预设"
          >
            <Icon name="trash" size={11} />
          </MacButton>
        {/if}
      </div>

      {#if naming}
        <div class="preset-form">
          <input
            class="preset-input"
            bind:value={presetName}
            placeholder="新预设名称"
            aria-label="新预设名称"
            onkeydown={(e) => {
              if (e.key === 'Enter') void onSave();
              else if (e.key === 'Escape') toggleNaming();
            }}
          />
          <MacButton
            variant="secondary"
            size="sm"
            onclick={() => void onSave()}
            disabled={!presetName.trim()}
          >
            <Icon name="check" size={11} />保存
          </MacButton>
          <MacButton variant="ghost" size="sm" onclick={toggleNaming}>取消</MacButton>
        </div>
      {/if}

      <div class="format-bar">
        <span class="pb-label">自动保存格式</span>
        <SegmentedControl
          options={formatOptions}
          bind:value={outputFormat}
          size="sm"
          ariaLabel="输出格式"
        />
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
  .format-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
  }
  /* 皮肤由 SelectControl 提供，这里只保宽度区间（预设名长短差异大）。 */
  .preset-bar :global(.preset-select) {
    height: 26px;
    max-width: 220px;
    min-width: 140px;
  }
  .preset-form {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    min-width: 0;
  }
  .preset-input {
    width: 180px;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
  }
  .preset-input:focus {
    outline: none;
    border-color: var(--accent);
    background: var(--input-bg-focus);
  }
</style>
