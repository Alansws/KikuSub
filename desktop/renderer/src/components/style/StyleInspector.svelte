<script lang="ts">
  import Icon from '../Icon.svelte';
  import { InsetGroup, MacButton } from '../ui';
  import {
    activeTermPrefs,
    removeStyleTermPref,
    saveStyleTermPref,
  } from '../../lib/styleMemory.svelte';

  let termsOpen = $state(false);
  let termJp = $state('');
  let termPrefer = $state('');
  let termAvoid = $state('');

  const prefs = $derived(activeTermPrefs());

  async function submitTermPref() {
    const ok = await saveStyleTermPref({ jp: termJp, prefer: termPrefer, avoid: termAvoid });
    if (ok) {
      termJp = '';
      termPrefer = '';
      termAvoid = '';
    }
  }
</script>

<div class="prefs-wrap">
  <InsetGroup
    title="高频词译法偏好"
    description="按假名折叠后子串命中即注入提示词：`我慢汁 → 前列腺液（不用：先走汁）`，比整句示范更省篇幅。"
  >
    <button
      type="button"
      class="prefs-toggle"
      aria-expanded={termsOpen}
      aria-label={termsOpen ? '收起术语替换规则' : '展开术语替换规则'}
      data-sty-prefs-toggle
      onclick={() => (termsOpen = !termsOpen)}
    >
      <Icon name={termsOpen ? 'chevron-down' : 'chevron-right'} size={10} />
      {termsOpen ? '收起' : '展开'}
      <span class="prefs-count">{prefs.length}</span>
    </button>
    {#if termsOpen}
      <div class="prefs-body">
        {#each prefs as row (row.id)}
          <div class="pref-row">
            <span class="pref-jp">{row.jp}</span>
            <span class="pref-arrow">→</span>
            <span class="pref-prefer">{row.prefer}</span>
            {#if row.avoid?.length}
              <span class="pref-avoid">不用：{row.avoid.join(' / ')}</span>
            {/if}
            <button
              type="button"
              class="mini danger"
              title="删除这条词偏好"
              aria-label="删除这条词偏好"
              onclick={() => void removeStyleTermPref(row.id)}
            >
              <Icon name="close" size={10} />
            </button>
          </div>
        {/each}
        <div class="pref-add">
          <input
            bind:value={termJp}
            placeholder="日语词（我慢汁）"
            onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()}
          />
          <span class="pref-arrow">→</span>
          <input
            bind:value={termPrefer}
            placeholder="我要的译法（前列腺液）"
            onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()}
          />
          <input
            bind:value={termAvoid}
            placeholder="不要的译法（先走汁，逗号分隔）"
            onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()}
          />
          <MacButton size="sm" disabled={!termJp.trim() || !termPrefer.trim()} onclick={() => void submitTermPref()}>
            添加
          </MacButton>
        </div>
      </div>
    {/if}
  </InsetGroup>
</div>

<style>
  .prefs-wrap {
    margin-top: var(--sp-3);
  }
  .prefs-toggle {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    width: 100%;
    padding: var(--sp-2) var(--sp-4);
    border-radius: var(--rad-card);
    cursor: default;
  }
  .prefs-toggle:hover {
    color: var(--ink-2);
    background: var(--row-hover);
  }
  .prefs-count {
    margin-left: 2px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 15px;
  }
  .prefs-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0 var(--sp-2) var(--sp-2);
  }
  .pref-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: 6px;
  }
  .pref-row:hover {
    background: var(--row-hover);
  }
  .pref-jp {
    font-family: var(--font-cue);
    color: var(--ink);
    min-width: 80px;
  }
  .pref-arrow {
    color: var(--ink-3);
  }
  .pref-prefer {
    color: var(--ink-2);
  }
  .pref-avoid {
    font-size: var(--fs-label);
    color: var(--ink-3);
    margin-left: auto;
  }
  .pref-add {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
  }
  .pref-add input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .pref-add input:hover {
    background: var(--input-bg-hover);
  }
  .pref-add input:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .mini {
    appearance: none;
    border: 0;
    background: transparent;
    width: 24px;
    height: 24px;
    border-radius: 5px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
  }
  .mini.danger:hover {
    color: var(--danger);
    background: var(--danger-soft);
  }
</style>
