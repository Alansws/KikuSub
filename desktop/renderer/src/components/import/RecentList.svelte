<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { formatBytes, formatDuration } from '../../lib/time';
  import type { RecentItem, recentRowMeta } from '../../lib/recentProjects';

  let {
    items,
    currentPath = '',
    metaByPath,
    thumbsReady = false,
    failedThumbs = {},
    relinkingPath = '',
    coverUrl,
    thumbIcon,
    whenText,
    onOpen,
    onRelink,
    onReveal,
    onRemove,
    onContextMenu,
    onThumbError,
  }: {
    items: RecentItem[];
    currentPath?: string;
    metaByPath: Map<string, ReturnType<typeof recentRowMeta>>;
    thumbsReady?: boolean;
    failedThumbs?: Record<string, true>;
    relinkingPath?: string;
    coverUrl: (r: RecentItem) => string;
    thumbIcon: (name: string) => string;
    whenText: (at: number) => string;
    onOpen: (path: string) => void;
    onRelink: (path: string) => void;
    onReveal: (path: string) => void;
    onRemove: (path: string, name: string) => void;
    onContextMenu: (e: MouseEvent, item: RecentItem) => void;
    onThumbError: (src: string) => void;
  } = $props();
</script>

<div class="recent-card">
  {#each items as r (r.path)}
    {@const meta = metaByPath.get(r.path)}
    {@const specs = meta?.specs ?? []}
    {@const progressText = meta?.progressText ?? ''}
    {@const bm = meta?.bookmark ?? null}
    {@const missing = meta?.missing === true}
    {@const src = coverUrl(r)}
    <div
      class="recent-row"
      class:is-current={r.path === currentPath}
      role="group"
      aria-label={r.name}
      oncontextmenu={(e) => onContextMenu(e, r)}
    >
      <button type="button" class="recent-main" onclick={() => onOpen(r.path)} title={r.path}>
        <span class="ri">
          <Icon name={thumbIcon(r.name)} size={13} />
          {#if thumbsReady && !failedThumbs[src]}
            <img
              class="ri-img"
              {src}
              alt=""
              decoding="async"
              draggable="false"
              onerror={() => onThumbError(src)}
            />
          {/if}
          {#if bm?.progress != null}
            <span class="ri-prog" aria-hidden="true">
              <i style="width:{Math.round(bm.progress * 100)}%"></i>
            </span>
          {/if}
        </span>
        <span class="rn-wrap">
          <span class="rn-top">
            <span class="rn">{r.name}</span>
            {#if r.path === currentPath}
              <span class="rn-current">当前</span>
            {/if}
            {#if missing}
              <span class="rn-missing">文件已移动</span>
            {/if}
          </span>
          <span class="rm">
            <span>{formatBytes(r.size)} · {formatDuration(r.duration)}</span>
            {#if specs.length}
              <span class="rm-sep">·</span>
              <span class="rb">{progressText}</span>
            {/if}
          </span>
        </span>
        {#if bm}
          <span class="recent-resume" title={bm.title}>
            <Icon name="pencil" size={10} />
            <span>{bm.label}</span>
            {#if bm.time}
              <span class="recent-resume-time">{bm.time}</span>
            {/if}
          </span>
        {/if}
        <span class="rt">{whenText(r.at)}</span>
      </button>
      {#if missing}
        <div class="relink-wrap">
          <MacButton
            variant="secondary"
            size="sm"
            disabled={relinkingPath === r.path}
            onclick={() => onRelink(r.path)}
            title="重新定位已移动的文件以保留进度"
          >
            重新关联
          </MacButton>
        </div>
      {/if}
      <button
        type="button"
        class="recent-reveal"
        onclick={() => onReveal(r.path)}
        title="在访达中显示"
        aria-label={`在访达中显示 ${r.name}`}
      >
        <Icon name="folder" size={12} />
      </button>
      <button
        type="button"
        class="recent-del"
        onclick={() => onRemove(r.path, r.name)}
        title="删除工程（不删原媒体）"
        aria-label={`删除工程 ${r.name}`}
      >
        <Icon name="trash" size={12} />
      </button>
    </div>
  {/each}
</div>

<style>
  .recent-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .recent-row {
    position: relative;
    display: flex;
    align-items: center;
    transition: background var(--dur-fast) var(--ease);
  }
  .recent-row + .recent-row::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  .recent-row:hover {
    background: var(--row-hover);
  }
  .recent-main {
    appearance: none;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    min-width: 0;
    flex: 1;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    min-height: 58px;
    padding: var(--sp-2) var(--sp-2) var(--sp-2) var(--sp-4);
    text-align: left;
    cursor: default;
  }

  .recent-reveal,
  .recent-del {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    width: 28px;
    height: 28px;
    border-radius: var(--rad-control);
    flex: 0 0 28px;
    display: grid;
    place-items: center;
    cursor: default;
    opacity: 0;
    pointer-events: none;
    transition:
      opacity var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .recent-reveal {
    margin-left: var(--sp-1);
  }
  .recent-del {
    margin-right: var(--sp-2);
  }
  .recent-row:hover .recent-reveal,
  .recent-row:focus-within .recent-reveal,
  .recent-row:hover .recent-del,
  .recent-row:focus-within .recent-del {
    opacity: 0.65;
    pointer-events: auto;
  }
  .recent-reveal:hover,
  .recent-reveal:focus-visible {
    opacity: 1 !important;
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  .recent-del:hover,
  .recent-del:focus-visible {
    opacity: 1 !important;
    color: var(--danger);
    background: var(--danger-soft);
  }

  .ri {
    position: relative;
    width: 68px;
    height: 38px;
    border-radius: 5px;
    background: var(--stage-bg);
    display: grid;
    place-items: center;
    color: var(--hud-ink-2);
    flex: 0 0 68px;
    overflow: hidden;
  }
  .ri-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .ri-prog {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 2.5px;
    background: var(--media-scrim-soft);
    pointer-events: none;
  }
  .ri-prog i {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .rn-wrap {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    flex: 1;
  }
  .rn-top {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .rn {
    font-size: var(--fs-body);
    font-weight: 500;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rn-current {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 550;
  }
  .rn-missing {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--danger-soft);
    color: var(--danger);
  }
  .rm {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .rm-sep {
    opacity: 0.5;
  }
  .recent-resume {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 11px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .recent-resume-time {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    opacity: 0.85;
  }
  .relink-wrap {
    flex: 0 0 auto;
    margin-right: var(--sp-2);
  }
  .rt {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    flex: 0 0 auto;
    padding-right: var(--sp-1);
  }
</style>
