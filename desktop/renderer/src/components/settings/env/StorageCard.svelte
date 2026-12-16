<script lang="ts">
  /**
   * 设置 → 环境与诊断 → 存储（2026-12-12 · 问题四 C5）。
   *
   * 退出面板只能「退出时清一次」，而用户真正需要的是**随时**看得见、点得掉：
   * 本机实测 `outputs/.cache/audio` 有 3.4 GB，退出面板却一个字都没提。
   *
   * 三条约束：
   * - **纯展示与偏好**：不进工作区历史，不写草稿；
   * - 每个「清理」先弹 `confirmSheet`，文案写清「可重建 / 重压约几分钟」；
   * - 409（任务进行中）**明确 toast 原因**，不静默吞错；
   * - 「退出前清理策略」选择器必须在这里，让用户在退出面板记住选择后还能改回「每次询问」。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, MacButton, SegmentedControl, type SegmentOption } from '../../ui';
  import { confirmSheet } from '../../../lib/confirmSheet.svelte';
  import { storageApi, type StorageCategory, type StorageUsage } from '../../../lib/storageApi';
  import { formatBytes } from '../../../lib/time';
  import { api } from '../../../lib/api';
  import { openPath } from '../../../lib/settings/paths.svelte';
  import { toast } from '../../../lib/store.svelte';
  import type { MediaImportMode } from '../../../lib/mediaImportApi';
  import type { QuitCleanupPolicy } from '../../../global';

  let usage = $state<StorageUsage | null>(null);
  let loading = $state(false);
  let busy = $state('');
  let policy = $state<QuitCleanupPolicy>('ask');
  let importMode = $state<MediaImportMode>('leave');

  const importModeOptions: SegmentOption[] = [
    { value: 'leave', label: '保留在原位', title: '不复制原片，零额外磁盘占用（默认）' },
    { value: 'copy', label: '拷贝到资源库', title: '导入时复制到受管媒体库，删原片不影响工程' },
    { value: 'ask', label: '每次询问', title: '导入文件时弹窗选择保留或拷贝' },
  ];

  const policyOptions: SegmentOption[] = [
    { value: 'ask', label: '每次询问', title: '退出时弹面板逐项确认（默认）' },
    { value: 'auto-default', label: '按推荐', title: '当前影片的代理保留，其它可重建项清理' },
    { value: 'auto-keep', label: '全部保留', title: '退出时不删任何临时文件' },
    { value: 'auto-delete', label: '全部删除', title: '退出时清掉全部候选（谨慎）' },
  ];

  const total = $derived(usage?.total ?? 0);
  const categories = $derived(usage?.categories ?? []);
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

  async function loadPolicy() {
    try {
      policy = (await window.kikusub.getQuitPolicy?.()) ?? 'ask';
    } catch {
      policy = 'ask';
    }
    try {
      const s = await api.getSettings();
      importMode = s.settings.media_import_mode ?? 'leave';
    } catch {
      importMode = 'leave';
    }
  }

  async function changeImportMode(next: string) {
    const value = next as MediaImportMode;
    try {
      const s = await api.patchSettings({ media_import_mode: value });
      importMode = s.settings.media_import_mode ?? value;
    } catch (err) {
      toast(`保存导入策略失败：${(err as Error).message}`, 'error');
    }
  }

  async function changePolicy(next: string) {
    const value = next as QuitCleanupPolicy;
    try {
      policy = (await window.kikusub.setQuitPolicy?.(value)) ?? value;
    } catch (err) {
      toast(`保存策略失败：${(err as Error).message}`, 'error');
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
      // 409 = 相关任务在跑：把原因说清楚，别让用户以为按钮坏了。
      toast(`清理${cat.label}失败：${(err as Error).message}`, 'error');
    } finally {
      busy = '';
    }
  }

  async function pruneAll() {
    const ok = await confirmSheet({
      title: '清理全部可重建项',
      message: '音频缓存、视频代理、导出预览、缩略图与配音缓存都会被清掉。\n它们都能重新生成（代理要重压几分钟）。诊断包与日志不在其中。',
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
    void loadPolicy();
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

  {#each categories as cat (cat.key)}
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

  <div class="st-policy">
    <span class="st-policy-label">导入媒体策略</span>
    <SegmentedControl
      value={importMode}
      options={importModeOptions}
      size="sm"
      onchange={(value) => void changeImportMode(value)}
    />
  </div>

  <div class="st-policy">
    <span class="st-policy-label">退出前清理策略</span>
    <SegmentedControl
      value={policy}
      options={policyOptions}
      size="sm"
      onchange={(value) => void changePolicy(value)}
    />
  </div>
  <p class="st-hint">
    退出面板里勾「以后按这次的选择自动处理」会改这一项；随时可以改回「每次询问」。
    日志只删轮转备份，正在写的 kikusub.log / main.log 永不删除。
  </p>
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
  .st-actions {
    display: flex;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
  }
  .st-policy {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
  }
  .st-policy-label {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .st-hint {
    margin: 0;
    padding: 0 var(--sp-3) var(--sp-3);
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--ink-3);
  }
</style>
