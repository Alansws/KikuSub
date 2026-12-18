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
  import {
    InfoTooltip,
    InsetGroup,
    MacButton,
    SegmentedControl,
    ToggleSwitch,
    type SegmentOption,
  } from '../../ui';
  import { confirmSheet } from '../../../lib/confirmSheet.svelte';
  import { storageApi, type StorageCategory, type StorageUsage } from '../../../lib/storageApi';
  import { formatBytes } from '../../../lib/time';
  import { api } from '../../../lib/api';
  import { openPath } from '../../../lib/settings/paths.svelte';
  import { toast } from '../../../lib/store.svelte';
  import type { MediaImportMode } from '../../../lib/mediaImportApi';
  import type {
    FragmentCleanupRule,
    ProxyCleanupRule,
    QuitCleanupConfig,
    QuitCleanupMode,
  } from '../../../global';

  const DEFAULT_QUIT_CONFIG: QuitCleanupConfig = {
    mode: 'ask',
    fragments: 'superseded',
    proxies: 'non-current',
    skipPromptWhenNothingToClean: true,
  };

  let usage = $state<StorageUsage | null>(null);
  let loading = $state(false);
  let busy = $state('');
  let quitConfig = $state<QuitCleanupConfig>({ ...DEFAULT_QUIT_CONFIG });
  let importMode = $state<MediaImportMode>('leave');

  const importModeOptions: SegmentOption[] = [
    { value: 'leave', label: '保留在原位', title: '不复制原片，零额外磁盘占用（默认）' },
    { value: 'copy', label: '拷贝到资源库', title: '导入时复制到受管媒体库，删原片不影响工程' },
    { value: 'ask', label: '每次询问', title: '导入文件时弹窗选择保留或拷贝' },
  ];

  const quitModeOptions: SegmentOption[] = [
    { value: 'ask', label: '每次询问', title: '退出时弹面板确认（默认）' },
    { value: 'auto', label: '自动清理', title: '退出时按规则静默清理' },
    { value: 'never', label: '不清理', title: '退出时不删任何临时文件' },
  ];

  const fragmentRuleOptions: SegmentOption[] = [
    { value: 'superseded', label: '仅已覆盖', title: '仅清理已有工程快照的片段字幕' },
    { value: 'all', label: '全部清理', title: '清理全部区间转写片段字幕' },
    { value: 'keep', label: '保留', title: '保留全部片段字幕' },
  ];

  const proxyRuleOptions: SegmentOption[] = [
    { value: 'non-current', label: '仅历史片', title: '保留当前影片代理，清理其它影片代理' },
    { value: 'all', label: '全部清理', title: '清理全部视频代理' },
    { value: 'keep', label: '保留', title: '保留全部视频代理' },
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
      quitConfig = (await window.kikusub.getQuitConfig?.()) ?? { ...DEFAULT_QUIT_CONFIG };
    } catch {
      quitConfig = { ...DEFAULT_QUIT_CONFIG };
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

  async function saveQuitConfig(patch: Partial<QuitCleanupConfig>) {
    const next: QuitCleanupConfig = { ...quitConfig, ...patch };
    try {
      quitConfig = (await window.kikusub.setQuitConfig?.(next)) ?? next;
    } catch (err) {
      toast(`保存退出清理策略失败：${(err as Error).message}`, 'error');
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
    <span class="st-policy-label">退出行为</span>
    <SegmentedControl
      value={quitConfig.mode}
      options={quitModeOptions}
      size="sm"
      onchange={(value) => void saveQuitConfig({ mode: value as QuitCleanupMode })}
    />
  </div>
  {#if quitConfig.mode !== 'never'}
    <div class="st-policy">
      <span class="st-policy-label">片段字幕</span>
      <SegmentedControl
        value={quitConfig.fragments}
        options={fragmentRuleOptions}
        size="sm"
        onchange={(value) => void saveQuitConfig({ fragments: value as FragmentCleanupRule })}
      />
      <InfoTooltip text="已覆盖的默认清理；无工程快照的默认保留，防误删唯一副本。" />
    </div>
    <div class="st-policy">
      <span class="st-policy-label">视频代理</span>
      <SegmentedControl
        value={quitConfig.proxies}
        options={proxyRuleOptions}
        size="sm"
        onchange={(value) => void saveQuitConfig({ proxies: value as ProxyCleanupRule })}
      />
      <InfoTooltip text="可随时重压的视频代理。当前打开影片的代理默认保留。" />
    </div>
  {/if}
  {#if quitConfig.mode === 'ask'}
    <div class="st-policy">
      <span class="st-policy-label">无建议清理项时直接退出</span>
      <ToggleSwitch
        size="sm"
        checked={quitConfig.skipPromptWhenNothingToClean}
        ariaLabel="无建议清理项时直接退出"
        onclick={() =>
          void saveQuitConfig({
            skipPromptWhenNothingToClean: !quitConfig.skipPromptWhenNothingToClean,
          })}
      />
    </div>
  {/if}
  <p class="st-hint">
    退出弹窗里勾「以后按本次规则自动处理」会更新上述规则；随时可改回「每次询问」。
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
