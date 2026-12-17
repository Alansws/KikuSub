<script lang="ts">
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { activeExamples, styleMemory, submitStyleQuick } from '../../lib/styleMemory.svelte';
  import { nearDuplicates } from '../../lib/styleList';

  let quickOpen = $state(false);
  let quickJpEl = $state<HTMLTextAreaElement | null>(null);

  const allActive = $derived(activeExamples());
  const quickExpanded = $derived(
    quickOpen ||
      Boolean(
        styleMemory.quick.jp.trim() ||
          styleMemory.quick.bad_zh.trim() ||
          styleMemory.quick.good_zh.trim(),
      ),
  );
  const quickDuplicates = $derived(
    nearDuplicates(allActive, { jp: styleMemory.quick.jp, good_zh: styleMemory.quick.good_zh }),
  );

  async function submitQuick() {
    if (styleMemory.saving) return;
    const ok = await submitStyleQuick();
    if (!ok) return;
    quickOpen = false;
    await tick();
  }

  function onQuickKey(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key !== 'Enter') return;
    if (e.shiftKey) return;
    e.preventDefault();
    void submitQuick();
  }
</script>

{#if !quickExpanded}
  <button
    type="button"
    class="quick-toggle"
    data-sty-quick-toggle
    aria-expanded="false"
    onclick={() => (quickOpen = true)}
  >
    <span class="quick-toggle-main"><Icon name="plus" size={12} />记一条对比</span>
    <span class="quick-toggle-hint">原文 · AI 不理想 · 我的理想译文</span>
  </button>
{:else}
  <section class="quick" aria-label="快速录入">
    <div class="quick-fields">
      <label class="qf">
        <span class="qf-label">日语原文</span>
        <textarea
          bind:this={quickJpEl}
          class="qf-area jp"
          data-sty-quick-jp
          rows="2"
          bind:value={styleMemory.quick.jp}
          placeholder="粘贴或输入日语原文"
          autocomplete="off"
          spellcheck="false"
          onkeydown={onQuickKey}
        ></textarea>
      </label>
      <label class="qf">
        <span class="qf-label bad">✕ AI 不理想（选填）</span>
        <textarea
          class="qf-area bad"
          data-sty-quick-bad
          rows="2"
          bind:value={styleMemory.quick.bad_zh}
          placeholder="AI 译得不理想的地方"
          autocomplete="off"
          spellcheck="false"
          onkeydown={onQuickKey}
        ></textarea>
      </label>
      <label class="qf">
        <span class="qf-label good">✓ 我的理想译文</span>
        <textarea
          class="qf-area good"
          data-sty-quick-good
          rows="2"
          bind:value={styleMemory.quick.good_zh}
          placeholder="你希望的中文译法"
          autocomplete="off"
          spellcheck="false"
          onkeydown={onQuickKey}
        ></textarea>
      </label>
    </div>
    <div class="quick-acts">
      <button
        type="button"
        class="pin-toggle"
        class:on={styleMemory.quick.pinned}
        title={styleMemory.quick.pinned ? '已置顶为黄金示范' : '置顶为黄金示范'}
        aria-label={styleMemory.quick.pinned ? '取消置顶' : '置顶为黄金示范'}
        aria-pressed={styleMemory.quick.pinned}
        onclick={() => (styleMemory.quick.pinned = !styleMemory.quick.pinned)}
      >
        <Icon name={styleMemory.quick.pinned ? 'star-fill' : 'star'} size={12} />
      </button>
      <MacButton
        variant="secondary"
        size="md"
        data-sty-quick-add
        disabled={!styleMemory.quick.jp.trim() || !styleMemory.quick.good_zh.trim() || styleMemory.saving}
        title="加入库（⌘↵）"
        onclick={() => void submitQuick()}
      >
        加入库 ⌘↵
      </MacButton>
    </div>
    {#if quickDuplicates.length}
      <p class="quick-dup" role="note" title={quickDuplicates[0].good_zh}>
        <Icon name="warn" size={10} />
        这句已收过 {quickDuplicates.length} 种别的译法（{quickDuplicates[0].good_zh.slice(0, 20)}）·
        提交会并列一条
      </p>
    {/if}
  </section>
{/if}

<style>
  .quick-toggle {
    appearance: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    width: 100%;
    height: 34px;
    padding: 0 var(--sp-3);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-body);
    cursor: default;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
  }
  .quick-toggle:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .quick-toggle-main {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-weight: 550;
    color: var(--ink);
  }
  .quick-toggle-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .quick {
    display: flex;
    flex-wrap: wrap;
    align-items: stretch;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .quick-fields {
    flex: 1 1 520px;
    min-width: 0;
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr) minmax(0, 1.15fr);
    gap: var(--sp-2);
  }
  .qf {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    padding: 5px 9px;
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .qf:hover {
    background: var(--input-bg-hover);
  }
  .qf:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .qf-label {
    font-size: var(--fs-label);
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }
  .qf-label.bad {
    color: color-mix(in srgb, var(--danger) 78%, var(--ink-3));
  }
  .qf-label.good {
    color: var(--accent-text);
  }
  .qf-area {
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    resize: none;
    font: inherit;
    font-size: 12.5px;
    line-height: 1.5;
    color: var(--ink);
    padding: 1px 0;
    min-width: 0;
    min-height: 36px;
  }
  .qf-area.jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
  }
  .qf-area.bad {
    color: var(--ink-2);
  }
  .quick-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .quick-dup {
    flex: 1 1 100%;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin: 0;
    font-size: var(--fs-label);
    line-height: 1.4;
    color: var(--warn);
  }
  .pin-toggle {
    appearance: none;
    width: 30px;
    height: 30px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--raise);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    cursor: default;
    transition:
      color var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      background var(--dur) var(--ease);
  }
  .pin-toggle:hover {
    color: var(--ink);
    background: var(--input-bg-hover);
  }
  .pin-toggle.on {
    color: var(--warn);
    border-color: color-mix(in srgb, var(--warn) 34%, transparent);
    background: var(--warn-soft);
  }
</style>
