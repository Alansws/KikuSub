<script lang="ts">
  /**
   * 退出前清理（2026-12-12 重做 · 问题四 C5）。
   *
   * 旧版是「几十个裸文件名 + 默认全删」：用户既看不懂「删了会怎样」，也没法规模化决策，
   * 而真正占空间的音频缓存根本不在清单里（退出面板只盯碎片字幕与代理）。
   *
   * 现在按**分组卡片**问，每组回答三件事：**是什么 / 删了会怎样 / 多大**；默认值由
   * 主进程按判据算好（`files.cjs::computeDefaultKeep`）并通过 `defaultKeep` 下发——
   * 渲染层只负责展示与回传 `keep` 列表，**不做任何删除判断**。
   *
   * 三条文案底线：
   * - 底部按钮写清数量与体积，不写「确定」；
   * - 「取消（不退出）」保留原文案，不改「返回」；
   * - 无 ACK / 双击 ⌘Q 的兜底语义不动：**无人确认就保留全部**。
   */
  import { CheckBox, MacButton, ModalSheet } from './ui';
  import { formatBytes } from '../lib/time';
  import type { CleanupFile, CleanupSummary, QuitCleanupPolicy } from '../global';

  let {
    files,
    summary = null,
    policy = 'ask',
    busy,
    onconfirm,
    oncancel,
  }: {
    files: CleanupFile[];
    summary?: CleanupSummary | null;
    policy?: QuitCleanupPolicy;
    busy: boolean;
    onconfirm: (keep: string[], remember?: boolean) => void;
    oncancel: () => void;
  } = $props();

  /** 默认勾选 = 主进程给的 `defaultKeep`（破坏性动作不该是默认值），随 files 变更重置。 */
  let keep = $state<Record<string, boolean>>({});
  $effect(() => {
    keep = Object.fromEntries(files.map((file) => [file.path, file.defaultKeep ?? true]));
  });
  let remember = $state(false);
  let expanded = $state<Record<string, boolean>>({});

  const keepPaths = $derived(files.filter((file) => keep[file.path]).map((file) => file.path));
  const deleting = $derived(files.length - keepPaths.length);
  const totalBytes = $derived(files.reduce((n, file) => n + (file.size || 0), 0));
  const deleteBytes = $derived(
    files.filter((file) => !keep[file.path]).reduce((n, file) => n + (file.size || 0), 0),
  );

  /** 分组：优先用主进程的 summary（含 note / 默认保留数），缺省时按 kind 现拼。 */
  const groups = $derived.by(() => {
    if (summary?.groups?.length) return summary.groups;
    const kinds = Array.from(new Set(files.map((file) => file.kind)));
    return kinds.map((kind) => {
      const rows = files.filter((file) => file.kind === kind);
      return {
        kind,
        label: kind === 'proxy' ? '视频代理' : '片段字幕',
        note: '',
        count: rows.length,
        bytes: rows.reduce((n, file) => n + (file.size || 0), 0),
        defaultKeepCount: rows.filter((file) => file.defaultKeep ?? true).length,
        defaultKeepBytes: 0,
        regenerable: kind === 'proxy',
      };
    });
  });

  function toggle(path: string, checked: boolean) {
    keep = { ...keep, [path]: checked };
  }

  function setGroup(kind: string, value: boolean) {
    const next = { ...keep };
    for (const file of files) {
      if (file.kind === kind) next[file.path] = value;
    }
    keep = next;
  }

  /** 每条文件的「删了会怎样」：判据与主进程同源（`defaultKeep` / `current` / `superseded`）。 */
  function risk(file: CleanupFile): string {
    if (file.kind === 'proxy') {
      return file.current ? '当前影片的代理 · 重压约几分钟' : '可重建 · 重压约几分钟';
    }
    if (file.superseded) return '已被工程字幕覆盖';
    return '没有工程快照 · 可能是唯一副本';
  }

  function confirm() {
    onconfirm(keepPaths, remember);
  }
</script>

<ModalSheet
  open={true}
  title="退出 KikuSub"
  subtitle={`发现 ${files.length} 项临时文件 · ${formatBytes(totalBytes)} · 勾选的保留，未勾选的会在退出时删除`}
  width={600}
  closeOnBackdrop={!busy}
  onclose={() => {
    if (!busy) oncancel();
  }}
>
  <div class="quit-body">
    {#each groups as group (group.kind)}
      {@const selectedKeepCount = files.filter((file) => file.kind === group.kind && keep[file.path]).length}
      <section class="card">
        <header class="card-head">
          <span class="card-title">{group.label}</span>
          <span class="card-meta">{group.count} 个 · {formatBytes(group.bytes)}</span>
          <span class="card-actions">
            <MacButton
              variant="ghost"
              size="sm"
              disabled={busy}
              onclick={() => setGroup(group.kind, true)}
            >
              全部保留
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              disabled={busy}
              onclick={() => setGroup(group.kind, false)}
            >
              全部删除
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              disabled={busy}
              onclick={() => (expanded = { ...expanded, [group.kind]: !expanded[group.kind] })}
            >
              {expanded[group.kind] ? '收起' : '展开'}
            </MacButton>
          </span>
        </header>
        {#if group.note}
          <p class="card-note">{group.note}</p>
        {/if}
        <p class="card-default">
          已选保留 {selectedKeepCount} / {group.count} 个
          {#if group.defaultKeepCount !== selectedKeepCount}
            <span class="card-default-hint">（默认推荐 {group.defaultKeepCount}）</span>
          {/if}
        </p>

        {#if expanded[group.kind]}
          <div class="list">
            {#each files.filter((file) => file.kind === group.kind) as file (file.path)}
              <label class="item">
                <CheckBox
                  checked={!!keep[file.path]}
                  disabled={busy}
                  ariaLabel={`保留 ${file.name}`}
                  onclick={() => toggle(file.path, !keep[file.path])}
                />
                <span class="name" title={file.path}>{file.name}</span>
                <span class="risk">{risk(file)}</span>
                <span class="size">{formatBytes(file.size)}</span>
              </label>
            {/each}
          </div>
        {/if}
      </section>
    {/each}

    <label class="remember">
      <CheckBox
        checked={remember}
        disabled={busy}
        ariaLabel="以后按这次的选择自动处理"
        onclick={() => (remember = !remember)}
      />
      <span>以后按这次的选择自动处理（设置 → 环境与诊断 → 存储，可随时改回「每次询问」）</span>
    </label>
    {#if policy !== 'ask'}
      <p class="policy-hint">当前策略不是「每次询问」，本次仍按你的勾选处理。</p>
    {/if}
  </div>

  {#snippet footer()}
    <MacButton variant="secondary" size="md" onclick={oncancel} disabled={busy}>
      取消（不退出）
    </MacButton>
    <MacButton variant="destructive" destructiveSolid size="md" onclick={confirm} disabled={busy}>
      {busy
        ? '正在清理…'
        : deleting
          ? `删除 ${deleting} 项（${formatBytes(deleteBytes)}）并退出`
          : '保留全部并退出'}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .quit-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .card {
    border: 1px solid var(--line-2);
    border-radius: var(--rad-seg);
    background: var(--well);
    padding: var(--sp-2);
  }
  .card-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .card-title {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .card-meta {
    font-size: var(--fs-sm);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .card-actions {
    margin-left: auto;
    display: flex;
    gap: var(--sp-1);
  }
  .card-note {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-sm);
    line-height: 1.5;
    color: var(--ink-2);
  }
  .card-default {
    margin: 2px 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .list {
    margin-top: var(--sp-2);
    max-height: 260px;
    overflow-y: auto;
    border-radius: var(--rad-xs);
    background: var(--paper);
  }
  .item {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 4px var(--sp-2);
    border-radius: var(--rad-xs);
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .item:hover {
    background: var(--row-hover);
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-mono);
    user-select: text;
  }
  .risk {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .size {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .remember {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .policy-hint {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
