<script lang="ts">
  /**
   * 当前工程专名速览抽屉（2026-12-17 收敛版）。
   *
   * 仅保留工作区侧滑速查 + 「快速新建」+ 底部「打开专名术语库 →」直达按钮；
   * AI 提取、我的总库沉淀、全片巡检与批量替换统一收敛到独立资产页 `GlossaryView`。
   */
  import Icon from '../Icon.svelte';
  import { untrack } from 'svelte';
  import { IconButton, MacButton, SelectControl } from '../ui';
  import EntityCard from './EntityCard.svelte';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import { hitCountsByEntity } from '../../lib/glossaryQueue';
  import { app, setView, toast } from '../../lib/store.svelte';
  import {
    blankEntity,
    closeGlossary,
    glossary,
    loadGlossary,
    saveGlossaryEntries,
    type GlossaryEntity,
  } from '../../lib/glossary.svelte';
  import type { GlossaryEntityPayload } from '../../lib/glossaryApi';

  let { animateEnter = true }: { animateEnter?: boolean } = $props();
  let panelEl = $state<HTMLElement | null>(null);

  const hitCounts = $derived(hitCountsByEntity(glossary.scan));

  $effect(() => {
    if (!glossary.open) return;
    void app.media?.id;
    untrack(() => void loadGlossary());
  });

  $effect(() => {
    if (!glossary.open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA') return;
        closeGlossary();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  async function patchEntity(entity: GlossaryEntity, patch: Partial<GlossaryEntity>) {
    const next: GlossaryEntityPayload[] = glossary.entries.map((item) =>
      item.id === entity.id ? { ...item, ...patch } : item,
    );
    await saveGlossaryEntries(next);
  }

  async function removeEntity(entity: GlossaryEntity) {
    const ok = await confirmSheet({
      title: `删除「${entity.canonical || '这条'}」？`,
      message: '只删这张专名卡，已经改过的字幕不受影响。',
      confirmLabel: '删除',
      destructive: true,
    });
    if (!ok) return;
    await saveGlossaryEntries(glossary.entries.filter((item) => item.id !== entity.id));
  }

  async function addEntity() {
    const next: GlossaryEntityPayload[] = [...glossary.entries, blankEntity()];
    await saveGlossaryEntries(next);
  }

  async function switchScope(value: string) {
    if (value === glossary.scope) return;
    const ok = await saveGlossaryEntries(
      glossary.entries.map((item) => ({ ...item })),
      value === 'media' ? 'media' : 'series',
    );
    if (ok) {
      toast(
        value === 'media'
          ? '已收窄为「仅本片」：别的音轨不再共享这份词表'
          : '已扩大为「本系列」：同目录下的其它音轨 / 分集共享这份词表',
      );
    }
  }

  function openFullGlossary() {
    setView('glossary');
    closeGlossary();
  }
</script>

{#if glossary.open}
  <aside
    class="gl-drawer"
    class:gl-animate-enter={animateEnter}
    bind:this={panelEl}
    aria-label="当前工程专名速览"
    data-gl-drawer
  >
    <div class="gl-head">
      <div class="gl-head-main">
        <span class="gl-title">
          <Icon name="book" size={12} />
          当前工程专名速览
        </span>
        <SelectControl
          class="gl-scope"
          selectClass="gl-scope-select"
          size="sm"
          value={glossary.scope}
          ariaLabel="词表作用范围"
          title={glossary.scope === 'series'
            ? '本系列目录：同目录下的其它音轨 / 分集共享这份词表'
            : '仅本片：只对当前影片生效'}
          onchange={(e) => void switchScope(e.currentTarget.value)}
        >
          <option value="series">本系列目录</option>
          <option value="media">仅本片</option>
        </SelectControl>
      </div>
      <IconButton label="关闭专名速览" size="sm" onclick={closeGlossary}>
        <Icon name="close" size={12} />
      </IconButton>
    </div>

    <div class="gl-body">
      <div class="gl-actions">
        <MacButton variant="secondary" size="sm" disabled={glossary.saving} onclick={() => void addEntity()}>
          <Icon name="plus" size={11} />
          <span>快速新建</span>
        </MacButton>
      </div>

      {#if glossary.loading && !glossary.entries.length}
        <p class="gl-hint">读取中…</p>
      {:else if !glossary.entries.length}
        <p class="gl-hint">
          当前工程还没有专名卡。可点击「快速新建」，或打开「专名术语库」使用 AI 提取与我的总库引入。
        </p>
      {:else}
        <div class="gl-cards">
          {#each glossary.entries as entity (entity.id)}
            <EntityCard
              {entity}
              hits={hitCounts.get(entity.id) ?? { exact: 0, suspect: 0 }}
              onpatch={(patch) => void patchEntity(entity, patch)}
              onremove={() => void removeEntity(entity)}
              onscanhits={openFullGlossary}
            />
          {/each}
        </div>
      {/if}
    </div>

    <div class="gl-foot">
      <span class="gl-count">
        共 <b>{glossary.entries.length}</b> 张卡
        {#if glossary.saving}· 保存中…{/if}
      </span>
      <MacButton variant="primary" size="sm" onclick={openFullGlossary}>
        <span>打开专名术语库 →</span>
      </MacButton>
    </div>
  </aside>
{/if}

<style>
  .gl-drawer {
    flex: 0 0 var(--glossary-w);
    width: var(--glossary-w);
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
    border-left: 0.5px solid var(--line);
    background: var(--bg-sidebar);
    backdrop-filter: saturate(180%) blur(24px);
    -webkit-backdrop-filter: saturate(180%) blur(24px);
    color: var(--ink);
    font-size: var(--fs-sm);
  }
  .gl-drawer.gl-animate-enter {
    animation: gl-fade-slide 150ms var(--ease) both;
  }
  @keyframes gl-fade-slide {
    from {
      opacity: 0;
      transform: translateX(8px);
    }
    to {
      opacity: 1;
      transform: translateX(0);
    }
  }
  .gl-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3) 0;
  }
  .gl-head-main {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .gl-title {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: none;
    color: var(--ink);
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .gl-head-main :global(.gl-scope) {
    flex: 0 1 auto;
    min-width: 0;
  }
  .gl-head-main :global(.gl-scope-select) {
    height: 24px;
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .gl-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 0 var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .gl-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    position: sticky;
    top: 0;
    z-index: 1;
    padding-bottom: var(--sp-1);
    background: color-mix(in srgb, var(--surface) 92%, transparent);
  }
  .gl-cards {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .gl-hint {
    margin: 0;
    padding: var(--sp-3);
    border: 1px dashed var(--line);
    border-radius: var(--rad-card);
    color: var(--ink-3);
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
  }
  .gl-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-top: 1px solid var(--line-2);
  }
  .gl-count {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .gl-count b {
    color: var(--ink-2);
  }
</style>
