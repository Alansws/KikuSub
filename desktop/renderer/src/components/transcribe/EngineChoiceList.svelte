<script lang="ts">
  import Icon from '../Icon.svelte';
  import { InfoTooltip, MacButton } from '../ui';
  import type { EngineInfo } from '../../lib/api';

  let {
    engine = $bindable('whisper'),
    engines = [],
    onmanage,
  }: {
    engine?: string;
    engines?: EngineInfo[];
    onmanage?: () => void;
  } = $props();

  const primary = $derived(
    engines.filter((item) => item.family === 'whisper' || item.family === 'qwen'),
  );
  const others = $derived(
    engines.filter((item) => item.family !== 'whisper' && item.family !== 'qwen'),
  );

  function tagline(item: EngineInfo): string {
    if (item.family === 'whisper') return '日语自然对话';
    if (item.family === 'qwen') return '逐字精确时间轴';
    return item.purpose;
  }
</script>

<div class="engines">
  {#if primary.length}
    <div class="engine-list" role="group" aria-label="日语主力引擎">
      {#each primary as item (item.key)}
        {@const selected = engine === item.key}
        <button
          type="button"
          class="engine-row"
          class:on={selected}
          aria-pressed={selected}
          onclick={() => (engine = item.key)}
        >
          <span class="check-col" aria-hidden="true">
            {#if selected}
              <Icon name="check" size={13} />
            {/if}
          </span>
          <span class="engine-body">
            <span class="engine-name">
              <span>{item.label}</span>
              {#if item.family === 'whisper'}<span class="tag rec">推荐</span>{/if}
              {#if item.description}
                <InfoTooltip text={item.description} placement="top" />
              {/if}
            </span>
            <span class="engine-sub">
              <span>{tagline(item)}</span>
              <span aria-hidden="true">·</span>
              <span>{item.languages.join(' / ')}</span>
              {#if item.reviewable}
                <span aria-hidden="true">·</span>
                <span>可做复核</span>
              {/if}
            </span>
          </span>
          <span class="engine-pills">
            <span class="pill" class:ok={item.installed}>
              {item.installed ? '就绪' : `未下载 · ${item.approx_label}`}
            </span>
            {#if item.min_ram_gb}
              <span class="pill ram">≥ {item.min_ram_gb} GB</span>
            {/if}
          </span>
        </button>
      {/each}
    </div>
  {:else}
    <div class="pick-empty">
      <span>还没有启用日语主力引擎，请前往「设置 → 引擎与模型」启用。</span>
      {#if onmanage}
        <MacButton variant="secondary" size="sm" onclick={onmanage}>前往设置</MacButton>
      {/if}
    </div>
  {/if}

  {#if others.length}
    <div class="others">
      <div class="others-title">其他已启用引擎</div>
      <div class="engine-list" role="group" aria-label="其他已启用引擎">
        {#each others as item (item.key)}
          {@const selected = engine === item.key}
          <button
            type="button"
            class="engine-row"
            class:on={selected}
            aria-pressed={selected}
            onclick={() => (engine = item.key)}
          >
            <span class="check-col" aria-hidden="true">
              {#if selected}
                <Icon name="check" size={13} />
              {/if}
            </span>
            <span class="engine-body">
              <span class="engine-name">
                <span>{item.label}</span>
                {#if item.description}
                  <InfoTooltip text={item.description} placement="top" />
                {/if}
              </span>
              <span class="engine-sub">
                <span>{item.purpose}</span>
                <span aria-hidden="true">·</span>
                <span>{item.languages.join(' / ')}</span>
              </span>
            </span>
            <span class="engine-pills">
              <span class="pill" class:ok={item.installed}>
                {item.installed ? '就绪' : item.approx_label}
              </span>
            </span>
          </button>
        {/each}
      </div>
    </div>
  {/if}
</div>

<style>
  .engines {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .engine-list {
    display: flex;
    flex-direction: column;
  }

  .engine-row {
    position: relative;
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    display: grid;
    grid-template-columns: 18px minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--sp-3);
    padding: 10px var(--sp-4);
    text-align: left;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .engine-row + .engine-row::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  .engine-row:hover {
    background: var(--row-hover);
  }
  .engine-row.on {
    background: var(--accent-soft);
  }
  .engine-row:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }

  .check-col {
    width: 16px;
    height: 16px;
    display: grid;
    place-items: center;
    color: var(--accent);
  }

  .engine-body {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .engine-name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-ui);
    font-weight: 550;
    color: var(--ink);
  }
  .tag {
    height: 17px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    font-size: var(--fs-label);
    line-height: 17px;
    font-weight: 500;
  }
  .tag.rec {
    color: var(--accent-text);
    background: var(--accent-soft);
  }

  .engine-sub {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 5px;
    font-size: 11.5px;
    color: var(--ink-3);
  }

  .engine-pills {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    height: 20px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-2);
    font-family: var(--font-mono);
    font-size: 11px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .pill.ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .pill.ram {
    color: var(--ink-3);
  }

  .others {
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-2);
  }
  .others-title {
    padding: 0 var(--sp-4) var(--sp-1);
    font-size: 11px;
    font-weight: 600;
    color: var(--ink-3);
  }

  .pick-empty {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    font-size: 12px;
    color: var(--ink-3);
  }
</style>
