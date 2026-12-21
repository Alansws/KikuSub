<script lang="ts">
  /**
   * 疑难句人工备注轻量非模态浮层（portal 到 body + 视口夹紧）。
   * 挂载在 App.svelte 根部，ReviewView 与 DualView 共用；
   * 透明无暗底，点击空白 / 按 Esc / 点右上角 × 均可零负担跳过（保留黄旗）。
   */
  import { portal } from '../../lib/portal';
  import {
    closeNotePopover,
    getNotePopover,
    saveBatchFlagNotes,
  } from '../../lib/reviewFlags.svelte';
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';

  const pop = $derived(getNotePopover());

  let draft = $state('');
  let saving = $state(false);
  let inputEl = $state<HTMLTextAreaElement | null>(null);

  $effect(() => {
    if (pop) {
      draft = pop.note;
      saving = false;
      queueMicrotask(() => {
        inputEl?.focus();
        inputEl?.select();
      });
    }
  });

  $effect(() => {
    if (!pop || typeof window === 'undefined') return;
    const onWinKey = (e: KeyboardEvent) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closeNotePopover();
      }
    };
    window.addEventListener('keydown', onWinKey, true);
    return () => window.removeEventListener('keydown', onWinKey, true);
  });

  const posStyle = $derived.by(() => {
    if (!pop) return '';
    const maxX = typeof window !== 'undefined' ? Math.max(8, window.innerWidth - 312) : pop.x;
    const maxY = typeof window !== 'undefined' ? Math.max(8, window.innerHeight - 200) : pop.y;
    const left = Math.max(8, Math.min(pop.x, maxX));
    const top = Math.max(8, Math.min(pop.y, maxY));
    return `left:${left}px;top:${top}px`;
  });

  const titleText = $derived.by(() => {
    if (!pop) return '';
    if (pop.cueIds.length > 1) return `疑难备注（已选 ${pop.cueIds.length} 句）`;
    const rowNum = (pop.indices[0] ?? 0) + 1;
    return `疑难备注（第 ${rowNum} 句）`;
  });

  async function submit() {
    if (!pop || saving) return;
    if (pop.autoOpened && draft.trim() === '' && pop.note === '') {
      closeNotePopover();
      return;
    }
    saving = true;
    const ok = await saveBatchFlagNotes(pop.cueIds, draft);
    saving = false;
    if (ok) closeNotePopover();
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closeNotePopover();
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void submit();
    }
  }
</script>

{#if pop}
  <button
    type="button"
    class="unc-pop-backdrop"
    use:portal
    onclick={closeNotePopover}
    aria-label="关闭备注浮层"
  ></button>
  <div
    class="unc-pop"
    style={posStyle}
    use:portal
    role="dialog"
    aria-label={titleText}
    onpointerdown={(e) => e.stopPropagation()}
  >
    <div class="unc-pop-head">
      <div class="unc-pop-title">{titleText}</div>
      <button
        type="button"
        class="unc-pop-close"
        onclick={closeNotePopover}
        aria-label="关闭"
        title="暂不备注并关闭"
      >
        <Icon name="close" size={12} />
      </button>
    </div>
    <textarea
      bind:this={inputEl}
      bind:value={draft}
      class="unc-pop-input"
      rows="3"
      maxlength="300"
      placeholder="可选，如：原文没错，帮看译文；或前半段漏词"
      onkeydown={onKeyDown}
    ></textarea>
    <div class="unc-pop-foot">
      <span class="unc-pop-hint">Enter 保存 · 点空白处跳过</span>
      <MacButton variant="primary" size="sm" onclick={submit} disabled={saving}>
        保存
      </MacButton>
    </div>
  </div>
{/if}

<style>
  .unc-pop-backdrop {
    position: fixed;
    inset: 0;
    z-index: 310;
    border: 0;
    padding: 0;
    background: transparent;
    cursor: default;
  }
  .unc-pop {
    position: fixed;
    z-index: 311;
    width: 300px;
    padding: var(--sp-3);
    border-radius: var(--rad-sheet, 12px);
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
    color: var(--ink);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .unc-pop-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .unc-pop-title {
    font-size: var(--fs-body, 13px);
    font-weight: 600;
    color: var(--ink);
    line-height: 18px;
  }
  .unc-pop-close {
    width: 24px;
    height: 24px;
    padding: 0;
    border: 0;
    border-radius: var(--rad-sm, 6px);
    background: transparent;
    color: var(--ink-3);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    transition: background 120ms var(--ease), color 120ms var(--ease);
  }
  .unc-pop-close:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .unc-pop-input {
    width: 100%;
    box-sizing: border-box;
    resize: vertical;
    min-height: 58px;
    max-height: 140px;
    padding: var(--sp-2);
    border-radius: var(--rad-sm, 6px);
    border: 1px solid var(--well-line, var(--line));
    background: var(--input-bg);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: var(--fs-sm, 12px);
    line-height: 1.45;
  }
  .unc-pop-input:focus {
    outline: 2px solid var(--accent-ring);
    outline-offset: -1px;
  }
  .unc-pop-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .unc-pop-hint {
    font-size: var(--fs-label, 11px);
    color: var(--ink-3);
  }
</style>
