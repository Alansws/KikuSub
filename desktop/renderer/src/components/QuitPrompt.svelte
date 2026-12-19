<script lang="ts">
  /**
   * 退出前清理确认弹窗（macOS Native Pro Studio 重构版）。
   *
   * 交互与视觉契约：
   * - 默认全部展开，固定边界双区 Grid，每区内部独立滚动（100+ 项也不挤压另一区）；
   * - 「勾选 = 退出时清理（删除）」，未勾选 = 保留；
   * - 组表头使用三态 CheckBox + InfoTooltip + 右侧等宽计数 + 按需出现的「恢复推荐」；
   * - Footer 主按钮在清理数 > 0 时使用 destructiveSolid，清理数 === 0 时切换为 primary 蓝。
   */
  import Icon from './Icon.svelte';
  import {
    Badge,
    CheckBox,
    IconButton,
    InfoTooltip,
    MacButton,
    ModalSheet,
  } from './ui';
  import { formatBytes } from '../lib/time';
  import {
    computeGroupState,
    describeDerivedRule,
    fileStatusBadge,
    initDeleteMap,
    keepPathsFromDeleteMap,
    resetGroupToRecommended,
    toggleGroupDelete,
    toggleItemDelete,
  } from '../lib/quitCleanupState';
  import type {
    CleanupFile,
    CleanupSummary,
    QuitActiveJobs,
    QuitCleanupConfig,
    QuitCleanupPolicy,
  } from '../global';

  let {
    files,
    summary = null,
    policy = 'ask',
    config = null,
    activeJobs = null,
    busy,
    onconfirm,
    oncancel,
    onOpenStorage = undefined,
  }: {
    files: CleanupFile[];
    summary?: CleanupSummary | null;
    policy?: QuitCleanupPolicy;
    config?: QuitCleanupConfig | null;
    activeJobs?: QuitActiveJobs | null;
    busy: boolean;
    onconfirm: (keep: string[], remember?: boolean) => void;
    oncancel: () => void;
    onOpenStorage?: () => void;
  } = $props();

  let deleteMap = $state<Record<string, boolean>>({});
  $effect(() => {
    deleteMap = initDeleteMap(files);
  });

  let remember = $state(false);

  const keepPaths = $derived(keepPathsFromDeleteMap(files, deleteMap));
  const deleteCount = $derived(files.length - keepPaths.length);
  const totalBytes = $derived(files.reduce((n, file) => n + (Number(file.size) || 0), 0));
  const deleteBytes = $derived(
    files
      .filter((file) => deleteMap[file.path])
      .reduce((n, file) => n + (Number(file.size) || 0), 0),
  );

  const GROUP_META: Record<
    'fragment' | 'proxy',
    { label: string; tooltip: string }
  > = {
    fragment: {
      label: '片段字幕',
      tooltip: '已覆盖的默认清理；无工程快照的默认保留，防误删唯一副本。',
    },
    proxy: {
      label: '视频代理',
      tooltip: '可随时重压的视频代理。当前打开影片的代理默认保留。',
    },
  };

  const groups = $derived.by(() => {
    const order: ('fragment' | 'proxy')[] = ['fragment', 'proxy'];
    const present = new Set(files.map((file) => (file.kind === 'proxy' ? 'proxy' : 'fragment')));
    const summaryMap = new Map((summary?.groups ?? []).map((g) => [g.kind, g]));
    return order
      .filter((kind) => present.has(kind))
      .map((kind) => ({
        kind,
        label: summaryMap.get(kind)?.label ?? GROUP_META[kind].label,
        tooltip: GROUP_META[kind].tooltip,
        items: files.filter((file) => (file.kind === 'proxy' ? 'proxy' : 'fragment') === kind),
      }));
  });

  const derivedRuleText = $derived(
    remember ? describeDerivedRule(files, deleteMap, config) : '',
  );

  const hasActiveJobs = $derived(Boolean(activeJobs?.active));
  const jobsOnly = $derived(hasActiveJobs && files.length === 0);
  const sheetTitle = $derived(jobsOnly ? '仍有后台任务正在进行' : '退出 KikuSub');
  const sheetSubtitle = $derived(
    jobsOnly
      ? '已完成并自动保存的工程进度不会丢失，但正在运行的任务会被立即中止'
      : `发现 ${files.length} 项临时文件（共 ${formatBytes(totalBytes)}）· 勾选的会在退出时清理`,
  );

  function confirm() {
    onconfirm(keepPaths, remember);
  }
</script>

<ModalSheet
  open={true}
  title={sheetTitle}
  subtitle={sheetSubtitle}
  width={640}
  maxHeight="min(84vh, 660px)"
  closeOnBackdrop={!busy}
  onclose={() => {
    if (!busy) oncancel();
  }}
>
  <div class="quit-body">
    {#if hasActiveJobs}
      <div class="quit-jobs-banner" role="alert">
        <Icon name="warn" size={16} />
        <span>
          正在运行后台任务：{activeJobs?.labels?.length ? activeJobs.labels.join('、') : '后台任务'}。现在退出将立即中止这些任务，已完成并自动保存的工程进度不会丢失。
        </span>
      </div>
    {/if}
    {#if files.length > 0}
    <div class="quit-panes" class:split={groups.length >= 2}>
      {#each groups as group (group.kind)}
        {@const groupState = computeGroupState(files, deleteMap, group.kind)}
        <section class="pane" data-kind={group.kind}>
          <header class="pane-head">
            <CheckBox
              size="sm"
              checked={groupState.allSelected}
              indeterminate={groupState.someSelected}
              disabled={busy}
              ariaLabel={`全选清理${group.label}`}
              onclick={() =>
                (deleteMap = toggleGroupDelete(
                  files,
                  deleteMap,
                  group.kind,
                  !groupState.allSelected,
                ))}
            />
            <span class="pane-title">{group.label}</span>
            <InfoTooltip text={group.tooltip} placement="bottom" />
            <div class="pane-meta">
              {#if !groupState.matchesRecommended}
                <MacButton
                  variant="link"
                  size="sm"
                  disabled={busy}
                  onclick={() =>
                    (deleteMap = resetGroupToRecommended(files, deleteMap, group.kind))}
                >
                  恢复推荐
                </MacButton>
              {/if}
              <span class="pane-count" class:is-clean={groupState.deleteCount > 0}>
                {groupState.deleteCount > 0
                  ? `将清理 ${groupState.deleteCount} / ${groupState.totalCount} · ${formatBytes(groupState.deleteBytes)}`
                  : `保留全部 (${groupState.totalCount})`}
              </span>
            </div>
          </header>

          <div class="pane-list">
            {#each group.items as file (file.path)}
              {@const badge = fileStatusBadge(file)}
              <div class="item">
                <CheckBox
                  size="sm"
                  checked={!!deleteMap[file.path]}
                  disabled={busy}
                  ariaLabel={`清理 ${file.name}`}
                  onclick={() => (deleteMap = toggleItemDelete(deleteMap, file.path))}
                />
                <span class="name" title={file.name}>{file.name}</span>
                <Badge tone={badge.tone}>{badge.label}</Badge>
                <span class="size" class:is-delete={!!deleteMap[file.path]}>
                  {formatBytes(file.size)}
                </span>
                <span class="reveal-slot">
                  <IconButton
                    label="在访达中显示"
                    size="sm"
                    disabled={busy}
                    onclick={() => void window.kikusub?.revealQuitFile?.(file.path)}
                  >
                    <Icon name="folder" size={12} />
                  </IconButton>
                </span>
              </div>
            {/each}
          </div>
        </section>
      {/each}
    </div>

    <div class="quit-prefs">
      <div class="quit-prefs-row">
        <label class="remember">
          <CheckBox
            checked={remember}
            disabled={busy}
            ariaLabel="以后按本次规则自动处理"
            onclick={() => (remember = !remember)}
          />
          <span>以后按本次规则自动处理</span>
        </label>
        {#if onOpenStorage}
          <MacButton variant="link" size="sm" disabled={busy} onclick={onOpenStorage}>
            存储设置
          </MacButton>
        {/if}
      </div>
      {#if remember}
        <p class="rule-preview">{derivedRuleText}</p>
      {:else if policy !== 'ask'}
        <p class="rule-preview">当前默认策略非「每次询问」，本次仍按勾选处理。</p>
      {/if}
    </div>
    {/if}
  </div>

  {#snippet footer()}
    <span class="quit-escape">连按两次 ⌘Q 可直接保留全部并退出</span>
    <MacButton variant="secondary" size="md" onclick={oncancel} disabled={busy}>
      {jobsOnly ? '继续运行' : '取消（不退出）'}
    </MacButton>
    {#if jobsOnly}
      <MacButton
        variant="destructive"
        destructiveSolid
        size="md"
        onclick={confirm}
        disabled={busy}
      >
        {busy ? '正在退出…' : '仍要退出'}
      </MacButton>
    {:else if deleteCount > 0}
      <MacButton
        variant="destructive"
        destructiveSolid
        size="md"
        onclick={confirm}
        disabled={busy}
      >
        {busy ? '正在清理…' : `清理 ${deleteCount} 项（${formatBytes(deleteBytes)}）并退出`}
      </MacButton>
    {:else}
      <MacButton variant="primary" size="md" onclick={confirm} disabled={busy}>
        {busy ? '正在退出…' : '保留全部并退出'}
      </MacButton>
    {/if}
  {/snippet}
</ModalSheet>

<style>
  .quit-body {
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .quit-jobs-banner {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-sm);
    border: 1px solid var(--danger);
    background: var(--danger-soft, rgba(255, 59, 48, 0.08));
    color: var(--ink);
    font-size: var(--fs-sm);
    line-height: 20px;
  }
  .quit-panes {
    display: grid;
    grid-template-rows: minmax(0, 1fr);
    height: clamp(200px, 36vh, 300px);
    gap: var(--sp-3);
  }
  .quit-panes.split {
    grid-template-rows: minmax(0, 1fr) minmax(0, 1fr);
    height: clamp(320px, 48vh, 420px);
  }
  .pane {
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow: hidden;
    background: var(--surface);
    border: 1px solid var(--line-2);
    border-radius: var(--rad-card);
  }
  .pane-head {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
  }
  .pane-title {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .pane-meta {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .pane-count {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .pane-count.is-clean {
    color: var(--ink-2);
  }
  .pane-list {
    flex: 1 1 0;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-1);
  }
  .item {
    height: 32px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-xs);
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .item:hover {
    background: var(--row-hover);
  }
  .name {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
  }
  .size {
    flex: 0 0 auto;
    min-width: 56px;
    text-align: right;
    color: var(--ink-3);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .size.is-delete {
    color: var(--danger);
  }
  .reveal-slot {
    flex: 0 0 auto;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.12s ease;
  }
  .item:hover .reveal-slot,
  .item:focus-within .reveal-slot {
    opacity: 1;
    pointer-events: auto;
  }
  .quit-prefs {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .quit-prefs-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .remember {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    cursor: pointer;
  }
  .rule-preview {
    margin: 0;
    padding-left: var(--sp-6);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .quit-escape {
    margin-right: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
