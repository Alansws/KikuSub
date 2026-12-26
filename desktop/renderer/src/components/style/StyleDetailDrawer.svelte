<script lang="ts">
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, SelectControl } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import { nearDuplicates } from '../../lib/styleList';
  import {
    closeStyleDrawer,
    deleteStyleEntry,
    saveStyleEdit,
    styleMemory,
  } from '../../lib/styleMemory.svelte';

  interface Props {
    canPrev?: boolean;
    canNext?: boolean;
    onPrev?: () => void;
    onNext?: () => void;
  }

  let { canPrev = false, canNext = false, onPrev, onNext }: Props = $props();

  const isNew = $derived(styleMemory.drawerId === '__new__');
  const currentRow = $derived(
    isNew || !styleMemory.drawerId
      ? null
      : (styleMemory.examples.find((row) => row.id === styleMemory.drawerId) ?? null),
  );
  const profileOptions = $derived(
    styleMemory.profiles.map((row) => ({ value: row.id, label: row.name })),
  );
  const editDuplicates = $derived(
    nearDuplicates(
      styleMemory.examples.filter(
        (row) => row.profile === (styleMemory.edit.profile || 'default'),
      ),
      {
        jp: styleMemory.edit.jp,
        good_zh: styleMemory.edit.good_zh,
        id: styleMemory.edit.id,
      },
    ),
  );
  const canSave = $derived(
    Boolean(styleMemory.edit.jp.trim()) &&
      Boolean(styleMemory.edit.good_zh.trim()) &&
      !styleMemory.saving,
  );

  function onDrawerKeydown(e: KeyboardEvent) {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && canSave) {
      e.preventDefault();
      void saveStyleEdit();
    }
  }

  async function removeCurrent() {
    if (!currentRow) return;
    const ok = await confirmSheet({
      title: '删除这条样本？',
      message: `${currentRow.jp}\n→ ${currentRow.good_zh}`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteStyleEntry(currentRow.id);
  }
</script>

{#if styleMemory.drawerId}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <aside
    class="sty-drawer"
    aria-label={isNew ? '新建对比样本' : '样本详情'}
    data-sty-drawer
    onkeydown={onDrawerKeydown}
  >
    <header class="drawer-head">
      <div class="drawer-title">
        <h2>{isNew ? '新建对比样本' : '样本详情'}</h2>
        {#if !isNew && currentRow}
          <span class="drawer-meta">
            {#if currentRow.used_count > 0}
              命中 {currentRow.used_count} 次
            {:else}
              尚未命中
            {/if}
            {#if currentRow.source}
              · {currentRow.source}
            {/if}
          </span>
        {/if}
      </div>
      <div class="drawer-nav">
        {#if !isNew}
          <MacButton
            size="sm"
            variant="ghost"
            icon
            disabled={!canPrev}
            title="上一条（↑）"
            ariaLabel="上一条"
            data-sty-drawer-prev
            onclick={() => onPrev?.()}
          >
            <Icon name="chevron-left" size={12} />
          </MacButton>
          <MacButton
            size="sm"
            variant="ghost"
            icon
            disabled={!canNext}
            title="下一条（↓）"
            ariaLabel="下一条"
            data-sty-drawer-next
            onclick={() => onNext?.()}
          >
            <Icon name="chevron-right" size={12} />
          </MacButton>
        {/if}
        <MacButton
          size="sm"
          variant="ghost"
          icon
          title="关闭（Esc）"
          ariaLabel="关闭抽屉"
          data-sty-drawer-close
          onclick={closeStyleDrawer}
        >
          <Icon name="close" size={12} />
        </MacButton>
      </div>
    </header>

    <div class="drawer-body">
      <label class="sty-field">
        <span class="sty-field-lb">日语原文</span>
        <textarea
          class="sty-field-in jp"
          rows="3"
          data-sty-edit-jp
          placeholder="输入日语原文"
          bind:value={styleMemory.edit.jp}
        ></textarea>
      </label>

      <label class="sty-field">
        <span class="sty-field-lb">✕ AI 不理想（选填）</span>
        <textarea
          class="sty-field-in"
          rows="2"
          data-sty-edit-bad
          placeholder="AI 原来的翻法"
          bind:value={styleMemory.edit.bad_zh}
        ></textarea>
      </label>

      <label class="sty-field">
        <span class="sty-field-lb">✓ 我的理想译文</span>
        <textarea
          class="sty-field-in good"
          rows="3"
          data-sty-edit-good
          placeholder="输入理想的中文译文"
          bind:value={styleMemory.edit.good_zh}
        ></textarea>
      </label>

      <div class="sty-field-row">
        <span class="sty-field-lb">所属分组</span>
        <SelectControl
          value={styleMemory.edit.profile || 'default'}
          options={profileOptions}
          size="sm"
          ariaLabel="所属分组"
          data-sty-edit-profile
          onchange={(e) => (styleMemory.edit.profile = e.currentTarget.value)}
        />
      </div>

      <label class="pin-row">
        <CheckBox bind:checked={styleMemory.edit.pinned} ariaLabel="置顶为黄金示范" />
        <span>置顶为黄金示范（每批固定带入）</span>
      </label>

      {#if editDuplicates.length}
        <p class="dup-note" role="note">
          <Icon name="warn" size={11} />
          同原文已有 {editDuplicates.length} 条别的译法 · 保存后会并列
        </p>
      {/if}

      <details class="extra">
        <summary>备注与词锚</summary>
        <div class="extra-body">
          <label class="sty-field">
            <span class="sty-field-lb">纠偏备注（选填）</span>
            <input
              class="sty-field-in"
              type="text"
              placeholder="为什么这么改"
              bind:value={styleMemory.edit.reason}
            />
          </label>
          <label class="sty-field">
            <span class="sty-field-lb">词锚（选填，逗号分隔）</span>
            <input
              class="sty-field-in"
              type="text"
              placeholder="我慢汁, 立ってる"
              bind:value={styleMemory.edit.terms}
            />
          </label>
          <label class="sty-field">
            <span class="sty-field-lb">出处（选填）</span>
            <input
              class="sty-field-in"
              type="text"
              placeholder="片名或时间码"
              bind:value={styleMemory.edit.source}
            />
          </label>
        </div>
      </details>
    </div>

    <footer class="drawer-foot">
      <div class="foot-left">
        {#if !isNew && currentRow}
          <MacButton
            size="sm"
            variant="ghost"
            title="删除这条样本"
            data-sty-drawer-delete
            onclick={() => void removeCurrent()}
          >
            <Icon name="trash" size={11} />
            删除
          </MacButton>
        {:else}
          <span class="foot-hint">⌘↵ 保存</span>
        {/if}
      </div>
      <div class="foot-right">
        <MacButton size="sm" variant="ghost" onclick={closeStyleDrawer}>取消</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          data-sty-edit-save
          disabled={!canSave}
          title="保存（⌘↵）"
          onclick={() => void saveStyleEdit()}
        >
          保存
        </MacButton>
      </div>
    </footer>
  </aside>
{/if}

<style>
  .sty-drawer {
    position: absolute;
    top: var(--sp-2);
    right: var(--sp-2);
    bottom: var(--sp-2);
    z-index: 15;
    width: min(390px, 36vw);
    min-width: 320px;
    display: flex;
    flex-direction: column;
    min-height: 0;
    border-radius: var(--rad-sheet);
    border: 1px solid var(--drawer-glass-border);
    background: var(--drawer-glass-bg);
    backdrop-filter: saturate(180%) blur(24px);
    -webkit-backdrop-filter: saturate(180%) blur(24px);
    box-shadow: var(--drawer-glass-shadow);
    overflow: hidden;
  }
  .drawer-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-3) var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
  }
  .drawer-title {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .drawer-title h2 {
    margin: 0;
    font-size: var(--fs-heading);
    font-weight: 600;
    color: var(--ink);
  }
  .drawer-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .drawer-nav {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex-shrink: 0;
  }
  .drawer-body {
    flex: 1 1 0;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .drawer-body > * {
    flex-shrink: 0;
  }
  .sty-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .sty-field-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .sty-field-lb {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .sty-field-in {
    width: 100%;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: var(--fs-sm);
    line-height: 1.55;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  textarea.sty-field-in {
    min-height: 54px;
    resize: vertical;
    flex: 0 0 auto;
  }
  input.sty-field-in {
    height: 30px;
    padding: 0 var(--sp-2);
  }
  .sty-field-in:hover {
    background: var(--input-bg-hover);
  }
  .sty-field-in:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .sty-field-in.jp {
    font-family: var(--font-cue);
    font-size: var(--fs-cue, 13.5px);
  }
  .sty-field-in.good {
    color: var(--accent-text);
  }
  .pin-row {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    cursor: default;
  }
  .dup-note {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    color: var(--warn);
  }
  .extra {
    margin-top: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: color-mix(in srgb, var(--well) 70%, transparent);
    border: 0.5px solid var(--line-2);
  }
  .extra summary {
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-2);
    cursor: default;
  }
  .extra-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
  }
  .drawer-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
  }
  .foot-left,
  .foot-right {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .foot-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
