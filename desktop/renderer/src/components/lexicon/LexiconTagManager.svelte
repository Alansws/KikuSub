<script lang="ts">
  /**
   * 标签管理弹窗（T3）：查看各标签计数，支持重命名 / 合并（改成已有标签名即合并）/
   * 删除。所有写操作都走词库独立 50 步 ⌘Z 撤销栈。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, ModalSheet } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    deleteLexiconTag,
    lexicon,
    lexiconTagOptions,
    renameLexiconTag,
  } from '../../lib/lexicon.svelte';

  let { open = $bindable(false) }: { open?: boolean } = $props();

  let editingTag = $state('');
  let editValue = $state('');
  let editEl = $state<HTMLInputElement | null>(null);
  let busy = $state(false);

  const rows = $derived(lexiconTagOptions());
  const total = $derived(rows.reduce((sum, row) => sum + row.count, 0));

  async function startRename(tag: string) {
    editingTag = tag;
    editValue = tag;
    await tick();
    editEl?.focus();
    editEl?.select();
  }

  function cancelRename() {
    editingTag = '';
    editValue = '';
  }

  async function commitRename(oldTag: string) {
    const next = editValue.trim();
    if (!next || next === oldTag) {
      cancelRename();
      return;
    }
    busy = true;
    const ok = await renameLexiconTag(oldTag, next);
    busy = false;
    if (ok) cancelRename();
  }

  async function removeTag(tag: string, count: number) {
    const ok = await confirmSheet({
      title: `删除标签「${tag}」？`,
      message: `会从 ${count} 张词条上移除该标签（词条本身保留）。\n\n可用 ⌘Z 一步撤回。`,
      confirmLabel: '删除标签',
      destructive: true,
    });
    if (!ok) return;
    busy = true;
    await deleteLexiconTag(tag);
    busy = false;
    if (editingTag === tag) cancelRename();
  }

  function existsTag(tag: string): boolean {
    const value = tag.trim();
    return Boolean(value) && rows.some((row) => row.tag === value && row.tag !== editingTag);
  }
</script>

<ModalSheet
  bind:open
  title="管理标签"
  subtitle="重命名时改成已有标签名会自动合并去重 · 所有改动可用 ⌘Z 撤回"
  width={520}
>
  <div class="tm" data-lex-tag-manager>
    {#if !rows.length}
      <p class="tm-empty">还没有任何标签。在词条详情、新建弹窗或批量操作里给词条打上第一个标签。</p>
    {:else}
      <div class="tm-summary">{rows.length} 个标签 · 共打标 {total} 次</div>
      <ul class="tm-list">
        {#each rows as row (row.tag)}
          <li class="tm-row" data-lex-tag-row={row.tag}>
            {#if editingTag === row.tag}
              <input
                bind:this={editEl}
                class="tm-input"
                value={editValue}
                maxlength="32"
                aria-label="新的标签名"
                oninput={(e) => (editValue = e.currentTarget.value)}
                onkeydown={(e) => {
                  if (e.key === 'Enter' && !e.isComposing) void commitRename(row.tag);
                  if (e.key === 'Escape') cancelRename();
                }}
              />
              <span class="tm-hint">
                {#if existsTag(editValue)}
                  已有同名标签 → 将合并去重
                {:else}
                  重命名
                {/if}
              </span>
              <div class="tm-acts">
                <MacButton size="sm" variant="primary" disabled={!editValue.trim() || busy} onclick={() => void commitRename(row.tag)}>
                  {existsTag(editValue) ? '合并' : '保存'}
                </MacButton>
                <MacButton size="sm" variant="ghost" onclick={cancelRename}>取消</MacButton>
              </div>
            {:else}
              <span class="tm-tag">{row.tag}</span>
              <span class="tm-count">{row.count} 张</span>
              <div class="tm-acts">
                <IconButton label="重命名或合并「{row.tag}」" hint="改成已有标签名即自动合并" onclick={() => void startRename(row.tag)}>
                  <Icon name="pencil" size={11} />
                </IconButton>
                <IconButton label="删除标签「{row.tag}」" hint="从所有词条上移除" onclick={() => void removeTag(row.tag, row.count)}>
                  <Icon name="trash" size={11} />
                </IconButton>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  </div>
</ModalSheet>

<style>
  .tm {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    min-height: 120px;
  }
  .tm-empty {
    margin: var(--sp-4) 0;
    font-size: var(--fs-sm);
    color: var(--ink-3);
    text-align: center;
  }
  .tm-summary {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .tm-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    max-height: 360px;
    overflow: auto;
  }
  .tm-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 36px;
    padding: var(--sp-1) var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
  }
  .tm-tag {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tm-count {
    flex: none;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .tm-acts {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .tm-input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .tm-input:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .tm-hint {
    flex: none;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
