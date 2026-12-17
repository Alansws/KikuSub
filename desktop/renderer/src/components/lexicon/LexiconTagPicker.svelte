<script lang="ts">
  /**
   * 统一可复用的标签输入组件（T3）：已选标签 × + 常用/已有标签（按频次）+
   * 预置快捷标签 + 输入回车新建/联想。
   *
   * 纯受控：`selected` 由调用方持有，变更通过 `onchange` 回传，组件自己只维护
   * 输入框草稿与联想列表。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { lexiconTagOptions } from '../../lib/lexicon.svelte';
  import { QUICK_TAGS } from '../../lib/lexiconReview';
  import { insertTagAt, stepBackspaceRemove } from '../../lib/lexiconTagUndo';

  let {
    selected = [],
    onchange = undefined,
    onRemove = undefined,
    showInlineUndo = true,
    onManageTags = undefined,
    placeholder = '输入标签后回车，或点下面的已有标签',
    max = 12,
    compact = false,
  }: {
    selected?: string[];
    onchange?: (tags: string[]) => void;
    onRemove?: (removed: { tag: string; index: number }) => void;
    showInlineUndo?: boolean;
    onManageTags?: () => void;
    placeholder?: string;
    max?: number;
    compact?: boolean;
  } = $props();

  let input = $state('');
  let focused = $state(false);
  let armedBackspace = $state('');
  let lastRemoved = $state<{ tag: string; index: number } | null>(null);
  let undoTimer: ReturnType<typeof setTimeout> | null = null;

  $effect(() => {
    return () => {
      if (undoTimer) clearTimeout(undoTimer);
    };
  });

  const allTags = $derived(lexiconTagOptions());
  const current = $derived(selected.map((tag) => String(tag).trim()).filter(Boolean));

  /** 已有标签按频次排（排除已选）；预置标签放在后面兜底。 */
  const frequent = $derived(
    allTags.filter((row) => !current.includes(row.tag)).slice(0, 14),
  );
  const preset = $derived(
    QUICK_TAGS.filter((tag) => !current.includes(tag) && !allTags.some((row) => row.tag === tag)),
  );
  const needle = $derived(input.trim().toLowerCase());
  const suggestions = $derived.by(() => {
    const pool = allTags
      .filter((row) => !current.includes(row.tag))
      .map((row) => row.tag);
    const extras = [...QUICK_TAGS, needle].filter(
      (tag) => tag && !current.includes(tag) && !pool.includes(tag),
    );
    const merged = [...pool, ...extras];
    if (!needle) return merged.slice(0, 10);
    return merged.filter((tag) => tag.toLowerCase().includes(needle)).slice(0, 8);
  });

  function emit(next: string[]) {
    onchange?.(next.slice(0, max));
  }

  function clearUndo() {
    if (undoTimer) {
      clearTimeout(undoTimer);
      undoTimer = null;
    }
    lastRemoved = null;
  }

  function triggerRemoved(removed: { tag: string; index: number }) {
    onRemove?.(removed);
    if (!showInlineUndo) return;
    clearUndo();
    lastRemoved = removed;
    undoTimer = setTimeout(() => {
      lastRemoved = null;
      undoTimer = null;
    }, 6000);
  }

  function undoLastRemove() {
    if (!lastRemoved) return;
    const target = lastRemoved;
    clearUndo();
    emit(insertTagAt(current, target.tag, target.index, max));
  }

  function addTag(raw: string) {
    armedBackspace = '';
    const value = String(raw || '').trim().slice(0, 32);
    if (!value) return;
    if (lastRemoved?.tag === value) clearUndo();
    if (!current.includes(value)) emit([...current, value]);
    input = '';
  }

  function removeTag(tag: string) {
    armedBackspace = '';
    const index = current.indexOf(tag);
    if (index < 0) return;
    emit(current.filter((item) => item !== tag));
    triggerRemoved({ tag, index });
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      armedBackspace = '';
      if (input.trim()) addTag(input);
      else if (suggestions.length) addTag(suggestions[0]);
    } else if (e.key === 'Backspace' && !input && current.length) {
      e.preventDefault();
      const step = stepBackspaceRemove(current, armedBackspace);
      armedBackspace = step.nextArmed;
      if (step.removed) {
        emit(step.nextTags);
        triggerRemoved(step.removed);
      }
    } else {
      armedBackspace = '';
    }
  }
</script>

<div class="tag-picker" class:compact data-lex-tag-picker>
  {#if current.length}
    <div class="tp-selected">
      {#each current as tag (tag)}
        <span class="tp-chip on" class:armed={armedBackspace === tag}>
          {tag}
          <button
            type="button"
            class="tp-x"
            aria-label="移除标签「{tag}」"
            title="移除"
            onclick={() => removeTag(tag)}
          >
            <Icon name="close" size={9} />
          </button>
        </span>
      {/each}
    </div>
  {/if}

  {#if showInlineUndo && lastRemoved}
    <div class="tp-undo" role="status">
      <span>已移除「{lastRemoved.tag}」</span>
      <MacButton variant="link" size="sm" class="tp-undo-btn" onclick={undoLastRemove}>撤回</MacButton>
    </div>
  {/if}

  <div class="tp-input-row">
    <input
      class="tp-input"
      value={input}
      data-lex-tag-input
      placeholder={current.length >= max ? `最多 ${max} 个标签` : placeholder}
      autocomplete="off"
      spellcheck="false"
      disabled={current.length >= max}
      oninput={(e) => {
        armedBackspace = '';
        input = e.currentTarget.value;
      }}
      onkeydown={onKeydown}
      onfocus={() => (focused = true)}
      onblur={() => {
        armedBackspace = '';
        setTimeout(() => (focused = false), 120);
      }}
    />
    {#if input.trim()}
      <button type="button" class="tp-add" onclick={() => addTag(input)}>添加</button>
    {/if}
  </div>

  {#if (focused || needle) && suggestions.length}
    <div class="tp-suggest" role="listbox" aria-label="标签联想">
      {#each suggestions as tag (tag)}
        <button
          type="button"
          class="tp-chip"
          role="option"
          aria-selected="false"
          data-lex-tag-option={tag}
          onmousedown={(e) => e.preventDefault()}
          onclick={() => addTag(tag)}
        >
          + {tag}
        </button>
      {/each}
      {#if onManageTags && allTags.length > 0}
        <MacButton
          variant="link"
          size="sm"
          class="tp-manage"
          data-lex-tag-manage-link
          onmousedown={(e) => e.preventDefault()}
          onclick={() => onManageTags?.()}
        >
          管理标签
        </MacButton>
      {/if}
    </div>
  {:else if !current.length && (frequent.length || preset.length)}
    <div class="tp-suggest">
      {#each frequent.slice(0, 8) as row (row.tag)}
        <button
          type="button"
          class="tp-chip"
          data-lex-tag-option={row.tag}
          onclick={() => addTag(row.tag)}
        >
          + {row.tag}
        </button>
      {/each}
      {#each preset as tag (tag)}
        <button
          type="button"
          class="tp-chip preset"
          data-lex-tag-option={tag}
          onclick={() => addTag(tag)}
        >
          + {tag}
        </button>
      {/each}
      {#if onManageTags && allTags.length > 0}
        <MacButton
          variant="link"
          size="sm"
          class="tp-manage"
          data-lex-tag-manage-link
          onmousedown={(e) => e.preventDefault()}
          onclick={() => onManageTags?.()}
        >
          管理标签
        </MacButton>
      {/if}
    </div>
  {/if}
</div>

<style>
  .tag-picker {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .tp-selected,
  .tp-suggest {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-1);
  }
  .tp-input-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .tp-input {
    flex: 1;
    min-width: 0;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .compact .tp-input {
    height: 24px;
  }
  .tp-input:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .tp-add {
    appearance: none;
    border: 0;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .tp-chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    height: 20px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    border: 1px solid var(--line-2);
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
    white-space: nowrap;
    cursor: default;
  }
  .tp-chip:hover {
    color: var(--ink-2);
    background: var(--fill);
  }
  .tp-chip.on {
    gap: var(--sp-1);
    padding-right: 3px;
    border-color: transparent;
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .tp-chip.on.armed {
    background: var(--danger-soft);
    color: var(--danger);
    border-color: var(--danger);
  }
  .tp-chip.preset {
    border-style: dashed;
  }
  .tp-x {
    appearance: none;
    border: 0;
    padding: 0;
    width: 15px;
    height: 15px;
    border-radius: var(--rad-pill);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: transparent;
    color: inherit;
    opacity: 0.55;
    cursor: default;
  }
  .tp-x:hover {
    opacity: 1;
    background: var(--danger-soft);
    color: var(--danger);
  }
  .tp-undo {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  :global(.tp-undo-btn) {
    height: auto;
    padding: 0;
    font-size: var(--fs-label);
  }
  :global(.tp-manage) {
    height: auto;
    padding: 0 var(--sp-1);
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  :global(.tp-manage:hover) {
    color: var(--accent-text);
  }
</style>
