<script lang="ts">
  import { MacButton, ModalSheet } from './ui';
  import { formatBytes } from '../lib/time';

  type CleanupFile = {
    path: string;
    name: string;
    kind: 'fragment' | 'proxy';
    size: number;
    mtime: number;
  };

  let {
    files,
    busy,
    onconfirm,
    oncancel,
  }: {
    files: CleanupFile[];
    busy: boolean;
    onconfirm: (keep: string[]) => void;
    oncancel: () => void;
  } = $props();

  let keep = $state<Record<string, boolean>>({});
  const selected = $derived(files.filter((f) => keep[f.path]).length);
  const fragments = $derived(files.filter((f) => f.kind === 'fragment'));
  const proxies = $derived(files.filter((f) => f.kind === 'proxy'));
  const totalBytes = $derived(files.reduce((n, f) => n + (f.size || 0), 0));
  const deleting = $derived(files.length - selected);

  function toggle(path: string, checked: boolean) {
    keep = { ...keep, [path]: checked };
  }

  function setAll(value: boolean) {
    const next: Record<string, boolean> = {};
    for (const file of files) next[file.path] = value;
    keep = next;
  }

  function confirm() {
    onconfirm(files.filter((f) => keep[f.path]).map((f) => f.path));
  }
</script>

<ModalSheet
  open={true}
  title="退出前清理临时文件"
  subtitle={`${files.length} 个 · ${formatBytes(totalBytes)} · 勾选的保留，未勾选的会在退出时删除`}
  width={580}
  closeOnBackdrop={!busy}
  onclose={() => {
    if (!busy) oncancel();
  }}
>
  <div class="quit-body">
    <div class="tools">
      <MacButton variant="secondary" size="sm" onclick={() => setAll(true)} disabled={busy}>
        全选
      </MacButton>
      <MacButton variant="secondary" size="sm" onclick={() => setAll(false)} disabled={busy}>
        全不选
      </MacButton>
      <span class="count">{selected} 个保留 · {deleting} 个删除</span>
    </div>

    <div class="list">
      {#if fragments.length}
        <div class="group">选区字幕 · {fragments.length}</div>
        {#each fragments as file (file.path)}
          <label class="item">
            <input
              type="checkbox"
              checked={!!keep[file.path]}
              onchange={(e) => toggle(file.path, (e.currentTarget as HTMLInputElement).checked)}
              disabled={busy}
            />
            <span class="name" title={file.path}>{file.name}</span>
            <span class="size">{formatBytes(file.size)}</span>
          </label>
        {/each}
      {/if}

      {#if proxies.length}
        <div class="group">视频代理 · {proxies.length}</div>
        {#each proxies as file (file.path)}
          <label class="item">
            <input
              type="checkbox"
              checked={!!keep[file.path]}
              onchange={(e) => toggle(file.path, (e.currentTarget as HTMLInputElement).checked)}
              disabled={busy}
            />
            <span class="name" title={file.path}>{file.name}</span>
            <span class="size">{formatBytes(file.size)}</span>
          </label>
        {/each}
      {/if}
    </div>
  </div>

  {#snippet footer()}
    <MacButton variant="secondary" size="md" onclick={oncancel} disabled={busy}>
      取消（不退出）
    </MacButton>
    <MacButton variant="destructive" destructiveSolid size="md" onclick={confirm} disabled={busy}>
      {busy ? '正在清理…' : deleting ? `删除 ${deleting} 个并退出` : '保留全部并退出'}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .quit-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .tools {
    display: flex;
    align-items: center;
    gap: 6px;
    padding-bottom: var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
  }
  .count {
    margin-left: auto;
    font-size: 12px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .list {
    max-height: 360px;
    overflow-y: auto;
    border-radius: var(--rad-seg);
    background: var(--well);
    padding: var(--sp-1);
  }
  .group {
    position: sticky;
    top: 0;
    background: var(--well);
    padding: var(--sp-2) var(--sp-2) var(--sp-1);
    font-size: 11px;
    font-weight: 600;
    color: var(--ink-3);
    letter-spacing: 0.02em;
    z-index: 1;
  }
  .item {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 5px var(--sp-2);
    border-radius: var(--rad-xs);
    font-size: 12px;
    color: var(--ink);
  }
  .item:hover {
    background: var(--row-hover);
  }
  .item input {
    flex: 0 0 auto;
    margin: 0;
    accent-color: var(--accent);
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: 12px;
    user-select: text;
  }
  .size {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
</style>
