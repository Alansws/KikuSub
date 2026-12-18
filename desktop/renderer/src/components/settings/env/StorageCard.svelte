<script lang="ts">
  /**
   * 设置 → 路径与存储 → 存储占用与清理。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, MacButton } from '../../ui';
  import { confirmSheet } from '../../../lib/confirmSheet.svelte';
  import { storageApi, type StorageCategory, type StorageUsage } from '../../../lib/storageApi';
  import { formatBytes } from '../../../lib/time';
  import { openPath } from '../../../lib/settings/paths.svelte';
  import { toast } from '../../../lib/store.svelte';

  let usage = $state<StorageUsage | null>(null);
  let loading = $state(false);
  let busy = $state('');

  const total = $derived(usage?.total ?? 0);
  const categories = $derived(usage?.categories ?? []);
  const activeCats = $derived(categories.filter((c) => c.bytes > 0 || c.protected));
  const emptyCats = $derived(categories.filter((c) => c.bytes === 0 && !c.protected));
  /** 每类的占比条：以最大那一类为满格，避免 3.4 GB 把其它全压成 0。 */
  const peak = $derived(Math.max(1, ...categories.map((cat) => cat.bytes)));

  async function refresh() {
    loading = true;
    try {
      usage = await storageApi.usage();
    } catch (err) {
      toast(`读取存储占用失败：${(err as Error).message}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function prune(cat: StorageCategory) {
    const ok = await confirmSheet({
      title: `清理${cat.label}`,
      message: `${cat.files} 个文件 · ${formatBytes(cat.bytes)}\n${cat.note}`,
      confirmLabel: cat.regenerable ? '清理（可重建）' : '仍然清理',
      destructive: !cat.regenerable,
    });
    if (!ok) return;
    busy = cat.key;
    try {
      const result = await storageApi.prune(cat.key);
      toast(`已清理 ${cat.label}：释放 ${formatBytes(result.freed)}`);
      await refresh();
    } catch (err) {
      toast(`清理${cat.label}失败：${(err as Error).message}`, 'error');
    } finally {
      busy = '';
    }
  }

  async function pruneAll() {
    const targets = categories
      .filter((c) => c.regenerable && !c.protected && c.bytes > 0)
      .map((c) => c.label);
    const listText = targets.length ? targets.join('、') : '所有可重建缓存';
    const ok = await confirmSheet({
      title: '清理全部可重建项',
      message: `${listText}都会被清掉。\n它们都能重新生成（代理要重压几分钟）。诊断包与日志不在其中。`,
      confirmLabel: '全部清理',
      destructive: false,
    });
    if (!ok) return;
    busy = 'regenerable';
    try {
      const result = await storageApi.prune('regenerable');
      toast(`已清理 ${result.removed} 个文件，释放 ${formatBytes(result.freed)}`);
      await refresh();
    } catch (err) {
      toast(`清理失败：${(err as Error).message}`, 'error');
    } finally {
      busy = '';
    }
  }

  $effect(() => {
    void refresh();
  });
</script>

<InsetGroup>
  <div class="st-head">
    <span class="st-total">共 {formatBytes(total)}</span>
    <span class="st-free">磁盘剩余 {formatBytes(usage?.disk_free ?? 0)}</span>
    <MacButton variant="ghost" size="sm" onclick={() => void refresh()} disabled={loading}>
      刷新
    </MacButton>
  </div>

  {#if activeCats.length}
    {#each activeCats as cat (cat.key)}
      <div class="st-row">
        <span class="st-label">{cat.label}</span>
        <span class="st-bar" aria-hidden="true">
          <span class="st-fill" style="width:{Math.round((cat.bytes / peak) * 100)}%"></span>
        </span>
        <span class="st-size">{formatBytes(cat.bytes)}</span>
        <span class="st-files">{cat.files ? `${cat.files} 个` : '—'}</span>
        {#if cat.protected}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={!cat.path}
            onclick={() => void openPath(cat.path)}
          >
            打开
          </MacButton>
        {:else}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={Boolean(busy) || cat.bytes === 0}
            onclick={() => void prune(cat)}
          >
            {busy === cat.key ? '清理中…' : '清理'}
          </MacButton>
        {/if}
      </div>
    {/each}
  {:else if !loading}
    <p class="st-empty-hint">暂无缓存或输出文件占用。</p>
  {/if}

  {#if emptyCats.length}
    <details class="st-empty-more">
      <summary class="st-empty-summary">其余 {emptyCats.length} 项暂无占用</summary>
      {#each emptyCats as cat (cat.key)}
        <div class="st-row st-row-muted">
          <span class="st-label">{cat.label}</span>
          <span class="st-bar" aria-hidden="true">
            <span class="st-fill" style="width:0%"></span>
          </span>
          <span class="st-size">{formatBytes(cat.bytes)}</span>
          <span class="st-files">—</span>
          <MacButton variant="secondary" size="sm" disabled>清理</MacButton>
        </div>
      {/each}
    </details>
  {/if}

  <div class="st-actions">
    <MacButton variant="secondary" size="sm" onclick={() => void openPath(usage?.output_dir ?? '')}>
      <Icon name="folder" size={11} />打开输出目录
    </MacButton>
    <MacButton
      variant="secondary"
      size="sm"
      disabled={Boolean(busy) || total === 0}
      onclick={() => void pruneAll()}
    >
      {busy === 'regenerable' ? '清理中…' : '全部可重建项清理'}
    </MacButton>
  </div>

  <p class="st-hint">日志只删轮转备份，正在写的 kikusub.log / main.log 永不删除。</p>
</InsetGroup>

<style>
  .st-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
  }
  .st-total {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .st-free {
    font-size: var(--fs-sm);
    color: var(--ink-3);
  }
  .st-head :global(.ui-btn) {
    margin-left: auto;
  }
  .st-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
    font-size: var(--fs-sm);
  }
  .st-row-muted {
    opacity: 0.72;
  }
  .st-label {
    flex: 0 0 84px;
    color: var(--ink);
  }
  .st-bar {
    flex: 1;
    height: 6px;
    border-radius: var(--rad-pill);
    background: var(--fill-2);
    overflow: hidden;
  }
  .st-fill {
    display: block;
    height: 100%;
    background: var(--accent-ui);
    opacity: 0.75;
  }
  .st-size {
    flex: 0 0 76px;
    text-align: right;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .st-files {
    flex: 0 0 52px;
    text-align: right;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .st-empty-hint {
    margin: 0;
    padding: var(--sp-3);
    font-size: var(--fs-sm);
    color: var(--ink-3);
    border-bottom: 1px solid var(--line-2);
  }
  .st-empty-more {
    border-bottom: 1px solid var(--line-2);
  }
  .st-empty-summary {
    padding: var(--sp-2) var(--sp-3);
    font-size: var(--fs-label);
    color: var(--ink-3);
    cursor: pointer;
    user-select: none;
  }
  .st-empty-summary:hover {
    color: var(--ink-2);
  }
  .st-actions {
    display: flex;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
  }
  .st-hint {
    margin: 0;
    padding: 0 var(--sp-3) var(--sp-3);
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--ink-3);
  }
</style>
