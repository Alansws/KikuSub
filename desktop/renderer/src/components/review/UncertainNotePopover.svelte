<script lang="ts">
  /**
   * 疑难句人工备注编辑浮层（portal 到 body + 视口夹紧）。
   * 挂载在 ReviewContextMenu 的 `{#if menu}` 外部，关闭右键菜单时不被卸载。
   */
  import { portal } from '../../lib/portal';
  import {
    closeNotePopover,
    getNotePopover,
    saveFlagNote,
  } from '../../lib/reviewFlags.svelte';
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

  const posStyle = $derived.by(() => {
    if (!pop) return '';
    const maxX = typeof window !== 'undefined' ? Math.max(8, window.innerWidth - 308) : pop.x;
    const maxY = typeof window !== 'undefined' ? Math.max(8, window.innerHeight - 190) : pop.y;
    const left = Math.max(8, Math.min(pop.x, maxX));
    const top = Math.max(8, Math.min(pop.y, maxY));
    return `left:${left}px;top:${top}px`;
  });

  async function submit() {
    if (!pop || saving) return;
    saving = true;
    const ok = await saveFlagNote(pop.cueId, draft);
    saving = false;
    if (ok) closeNotePopover();
  }

  function onKeyDown(e: KeyboardEvent) {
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
    aria-label="编辑疑难备注"
    onpointerdown={(e) => e.stopPropagation()}
  >
    <div class="unc-pop-title">疑难备注（第 {pop.index + 1} 句）</div>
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
      <MacButton variant="secondary" size="sm" onclick={closeNotePopover} disabled={saving}>
        取消
      </MacButton>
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
    width: 296px;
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
  .unc-pop-title {
    font-size: var(--fs-body, 13px);
    font-weight: 600;
    color: var(--ink);
    line-height: 18px;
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
</style>
