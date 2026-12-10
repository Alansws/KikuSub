<script lang="ts">
  import Icon from './Icon.svelte';
  import { MacButton } from './ui';
  import { resetParams, setParam, tuning } from '../lib/store.svelte';
  import type { ParamSpec } from '../lib/api';

  let { engine }: { engine: string } = $props();

  let advOpen = $state(false);

  const entry = $derived(tuning.schema?.find((e) => e.key === engine) ?? null);
  const values = $derived(tuning.values[engine] ?? {});

  const allParams = $derived(
    (entry?.groups ?? []).flatMap((group) => group.params ?? []),
  );

  const basicParams = $derived(
    allParams.filter((spec) => spec.tier === 'basic'),
  );

  const advancedGroups = $derived.by(() => {
    const hasBasic = basicParams.length > 0;
    return (entry?.groups ?? [])
      .map((group) => ({
        group: group.group,
        params: hasBasic
          ? group.params.filter((spec) => spec.tier !== 'basic')
          : group.params,
      }))
      .filter((group) => group.params.length > 0);
  });

  const advancedCount = $derived(
    advancedGroups.reduce((sum, group) => sum + group.params.length, 0),
  );

  const advancedChanged = $derived.by(() => {
    const defaults = entry?.defaults ?? {};
    return advancedGroups
      .flatMap((g) => g.params)
      .filter((spec) => {
        const cur = values[spec.key];
        return cur !== undefined && cur !== defaults[spec.key];
      }).length;
  });

  const backendValue = $derived.by(() => {
    const spec = allParams.find((item) => item.key === `${engine}.vad_backend`);
    if (!spec) return '';
    return String(values[spec.key] ?? spec.default ?? '');
  });

  function isScopedOut(spec: ParamSpec): boolean {
    return Boolean(spec.backend_only) && backendValue !== spec.backend_only;
  }

  function scopeLabel(spec: ParamSpec): string {
    const raw = String(spec.backend_only ?? '');
    return raw === 'silero' ? 'Silero' : raw;
  }

  function noteFor(spec: ParamSpec): string {
    return String(spec.backend_notes?.[backendValue] ?? '');
  }

  function recommendedFor(spec: ParamSpec): number | null {
    const value = spec.backend_recommended?.[backendValue];
    return typeof value === 'number' ? value : null;
  }

  function display(spec: ParamSpec, value: number | boolean | string): string {
    if (spec.kind === 'bool') return value ? '开' : '关';
    if (spec.kind === 'enum') {
      const key = String(value);
      return spec.choice_labels?.[key] ?? key;
    }
    const num = Number(value);
    if (spec.step && spec.step < 1) return num.toFixed(2);
    return String(Math.round(num));
  }
</script>

{#snippet paramItem(spec: ParamSpec)}
  {@const value = values[spec.key] ?? spec.default}
  {@const scopedOut = isScopedOut(spec)}
  {#if spec.kind === 'enum'}
    <label
      class="select-row"
      class:scoped-out={scopedOut}
      title={scopedOut ? `${spec.help}（当前切分器下不生效）` : spec.help}
    >
      <span class="label">{spec.label}</span>
      <select
        class="choice"
        value={String(value)}
        onchange={(e) => setParam(engine, spec.key, e.currentTarget.value)}
      >
        {#each spec.choices ?? [] as choice (choice)}
          <option value={choice}>{spec.choice_labels?.[choice] ?? choice}</option>
        {/each}
      </select>
    </label>
  {:else if spec.kind === 'bool'}
    <label class="switch-row" class:scoped-out={scopedOut} title={spec.help}>
      <span class="label">
        {spec.label}
        {#if scopedOut}<em class="scope-tag">仅 {scopeLabel(spec)} 生效</em>{/if}
      </span>
      <button
        type="button"
        class="switch"
        class:on={Boolean(value)}
        role="switch"
        aria-checked={Boolean(value)}
        aria-label={spec.label}
        disabled={scopedOut}
        onclick={() => setParam(engine, spec.key, !value)}
      >
        <span class="knob"></span>
      </button>
    </label>
  {:else}
    {@const recommended = recommendedFor(spec)}
    {@const note = noteFor(spec)}
    <div
      class="slider-row"
      class:scoped-out={scopedOut}
      title={scopedOut ? `${spec.help}（当前切分器下不生效）` : spec.help}
    >
      <div class="slider-head">
        <span class="label">
          {spec.label}
          {#if scopedOut}<em class="scope-tag">仅 {scopeLabel(spec)} 生效</em>{/if}
        </span>
        <span class="value">{display(spec, value)}</span>
      </div>
      <input
        type="range"
        min={spec.min ?? 0}
        max={spec.max ?? 1}
        step={spec.step ?? 0.01}
        value={Number(value)}
        disabled={scopedOut}
        oninput={(e) => setParam(engine, spec.key, Number(e.currentTarget.value))}
      />
      {#if note}
        <div class="calib">
          <span>{note}</span>
          {#if recommended !== null && Math.abs(Number(value) - recommended) >= 0.001}
            <MacButton
              variant="ghost"
              size="sm"
              title={`把 ${spec.label} 设为 ${recommended}（当前切分器的标定推荐值）`}
              onclick={() => setParam(engine, spec.key, recommended)}
            >
              采用
            </MacButton>
          {:else}
            <span class="calib-ok">已是推荐值</span>
          {/if}
        </div>
      {/if}
    </div>
  {/if}
{/snippet}

<div class="panel">
  <div class="head">
    <span>常用选项</span>
    <MacButton variant="ghost" size="sm" onclick={() => resetParams(engine)}>
      <Icon name="undo" size={11} />恢复默认
    </MacButton>
  </div>

  {#if !entry}
    <div class="param-empty">参数加载中…</div>
  {:else}
    {#if basicParams.length}
      <div class="grid">
        {#each basicParams as spec (spec.key)}
          {@render paramItem(spec)}
        {/each}
      </div>
    {/if}

    {#if advancedGroups.length}
      <details class="adv-fold" bind:open={advOpen}>
        <summary>
          <span class="adv-chev" class:open={advOpen}><Icon name="chevron-right" size={10} /></span>
          <span class="adv-label">底层微调</span>
          <span class="adv-meta">
            {advancedCount} 项{#if advancedChanged} · 已改 {advancedChanged} 项{/if}
          </span>
        </summary>
        <div class="adv-groups">
          {#each advancedGroups as group (group.group)}
            <div class="group">
              <div class="group-title">{group.group}</div>
              <div class="grid">
                {#each group.params as spec (spec.key)}
                  {@render paramItem(spec)}
                {/each}
              </div>
            </div>
          {/each}
        </div>
      </details>
    {/if}
  {/if}
</div>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    min-height: 0;
    overflow-y: auto;
    padding-right: var(--sp-1);
    container-type: inline-size;
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
  }

  .adv-fold {
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-2);
  }
  .adv-fold > summary {
    list-style: none;
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 26px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-control);
    font-size: 12px;
    color: var(--ink-2);
  }
  .adv-fold > summary::-webkit-details-marker {
    display: none;
  }
  .adv-fold > summary:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .adv-chev {
    display: grid;
    place-items: center;
    color: var(--ink-3);
    transition: transform var(--dur-fast) var(--ease);
  }
  .adv-chev.open {
    transform: rotate(90deg);
  }
  .adv-label {
    font-weight: 500;
  }
  .adv-meta {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .adv-groups {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    margin-top: var(--sp-2);
  }

  .group-title {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink-3);
    margin-bottom: 6px;
    letter-spacing: 0.02em;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-2) 18px;
  }

  @container (max-width: 900px) {
    .grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  @container (max-width: 620px) {
    .grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  .select-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    height: 26px;
    padding: 0 2px;
    min-width: 0;
  }
  .select-row select {
    appearance: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
    background-color: var(--well);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-control);
    padding: 0 22px 0 var(--sp-2);
    height: 24px;
    flex: 0 1 auto;
    min-width: 128px;
    max-width: 200px;
    width: 200px;
    background-image: linear-gradient(45deg, transparent 50%, var(--ink-3) 50%),
      linear-gradient(135deg, var(--ink-3) 50%, transparent 50%);
    background-position: calc(100% - 12px) 10px, calc(100% - 8px) 10px;
    background-size: 4px 4px, 4px 4px;
    background-repeat: no-repeat;
  }

  .switch-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    height: 26px;
    padding: 0 2px;
  }

  .label {
    font-size: 12.5px;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .scope-tag {
    font-style: normal;
    font-size: 10.5px;
    color: var(--ink-3);
    margin-left: var(--sp-1);
  }
  .scoped-out .label,
  .scoped-out .value {
    color: var(--ink-3);
  }
  .scoped-out select,
  .scoped-out input,
  .scoped-out .switch {
    opacity: 0.45;
  }
  .scoped-out input {
    pointer-events: none;
  }

  .calib {
    display: flex;
    align-items: baseline;
    gap: 6px;
    flex-wrap: wrap;
    font-size: 11px;
    line-height: 1.45;
    color: var(--ink-3);
    margin-top: 1px;
    text-wrap: pretty;
  }
  .calib-ok {
    color: var(--success);
  }

  .switch {
    appearance: none;
    border: 0;
    width: 32px;
    height: 19px;
    border-radius: var(--rad-pill);
    background: var(--well-hover);
    padding: 2px;
    flex: 0 0 32px;
    transition: background var(--dur-fast) var(--ease);
  }
  .switch.on {
    background: var(--accent);
  }
  .switch .knob {
    display: block;
    width: 15px;
    height: 15px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
    transition: transform var(--dur-fast) var(--ease);
  }
  .switch.on .knob {
    transform: translateX(13px);
  }

  .slider-row {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 2px 2px 0;
    min-width: 0;
  }
  .slider-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .value {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }

  input[type='range'] {
    appearance: none;
    width: 100%;
    height: 16px;
    background: transparent;
    outline: none;
    margin: 2px 0 0;
  }
  input[type='range']::-webkit-slider-runnable-track {
    height: 3px;
    border-radius: 2px;
    background: var(--well);
  }
  input[type='range']::-webkit-slider-thumb {
    appearance: none;
    width: 12px;
    height: 12px;
    margin-top: -4.5px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3), 0 0 0 0.5px rgba(0, 0, 0, 0.14);
    cursor: default;
  }
  input[type='range']:hover::-webkit-slider-runnable-track {
    background: var(--well-hover);
  }
  input[type='range']:active::-webkit-slider-thumb {
    background: var(--accent);
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
  }
  input[type='range']:disabled::-webkit-slider-thumb {
    background: var(--ink-3);
  }

  .param-empty {
    color: var(--ink-3);
    font-size: 12px;
  }
</style>
