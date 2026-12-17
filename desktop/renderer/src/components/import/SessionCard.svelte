<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { formatBytes, formatDuration } from '../../lib/time';
  import type { RecentItem } from '../../lib/recentProjects';

  interface BookmarkInfo {
    label: string;
    time?: string;
    title?: string;
    progress?: number | null;
  }

  interface Props {
    item: RecentItem;
    index: number;
    isCurrent: boolean;
    thumbSrc: string;
    thumbsReady: boolean;
    thumbFailed: boolean;
    iconName: string;
    whenText: string;
    progressText: string;
    bookmark: BookmarkInfo | null;
    missing: boolean;
    relinking: boolean;
    onOpen: (path: string) => void;
    onRemove: (path: string) => void;
    onRelink: (path: string) => void;
    onContextMenu: (e: MouseEvent, item: RecentItem) => void;
    onThumbError: (src: string) => void;
  }

  let {
    item,
    index,
    isCurrent,
    thumbSrc,
    thumbsReady,
    thumbFailed,
    iconName,
    whenText,
    progressText,
    bookmark,
    missing,
    relinking,
    onOpen,
    onRemove,
    onRelink,
    onContextMenu,
    onThumbError,
  }: Props = $props();
</script>

<div
  class="gcard"
  class:is-current={isCurrent}
  style={`--i:${index}`}
  oncontextmenu={(e) => onContextMenu(e, item)}
>
  <button class="gcard-main" onclick={() => onOpen(item.path)} title={item.path}>
    <span class="cover">
      <span class="cover-fb"><Icon name={iconName} size={22} /></span>
      {#if thumbsReady && !thumbFailed}
        <img
          class="cover-img"
          src={thumbSrc}
          alt=""
          decoding="async"
          draggable="false"
          onerror={() => onThumbError(thumbSrc)}
        />
      {/if}
      <span class="cover-play" aria-hidden="true"><Icon name="play" size={15} /></span>
      {#if item.duration > 0}
        <span class="cover-dur">{formatDuration(item.duration)}</span>
      {/if}
      {#if bookmark?.progress != null}
        <span class="cover-prog" aria-hidden="true">
          <i style="width:{Math.round(bookmark.progress * 100)}%"></i>
        </span>
      {/if}
    </span>
    <span class="gcard-body">
      <span class="gcard-name-row">
        <span class="gcard-name">{item.name}</span>
        {#if isCurrent}
          <span class="rn-current">当前</span>
        {/if}
      </span>
      <span class="gcard-meta">
        {formatBytes(item.size)} · {whenText}{progressText ? ` · ${progressText}` : ''}
      </span>
      {#if bookmark}
        <span class="gcard-resume" title={bookmark.title}>
          <Icon name="pencil" size={9} />
          <span>{bookmark.label}{bookmark.time ? ` · ${bookmark.time}` : ''}</span>
        </span>
      {/if}
    </span>
  </button>
  {#if missing}
    <div class="gcard-foot">
      <MacButton
        variant="secondary"
        size="sm"
        disabled={relinking}
        onclick={() => onRelink(item.path)}
        title="重新定位已移动的文件以保留进度"
      >
        重新关联
      </MacButton>
    </div>
  {/if}
  <button
    class="gcard-del"
    onclick={() => onRemove(item.path)}
    title="从最近打开中移除（不删除文件）"
    aria-label={`从最近打开中移除 ${item.name}`}
  >
    <Icon name="trash" size={12} />
  </button>
</div>

<style>
  .gcard {
    position: relative;
    min-width: 0;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    padding: var(--sp-2);
    animation: card-in 220ms var(--ease) both;
    animation-delay: calc(var(--i, 0) * 26ms);
    transition: background var(--dur-fast) var(--ease);
  }
  @keyframes card-in {
    from {
      opacity: 0;
      transform: translateY(4px);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }
  .gcard.is-current {
    box-shadow: var(--shadow-card), 0 0 0 1.5px var(--accent-ring);
  }
  .gcard-main {
    appearance: none;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    width: 100%;
    padding: 0;
    text-align: left;
    cursor: default;
  }
  .gcard-main:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 2px;
    border-radius: var(--rad-card);
  }
  .cover {
    position: relative;
    display: block;
    width: 100%;
    aspect-ratio: 16 / 9;
    border-radius: var(--rad-seg);
    background: var(--well);
    overflow: hidden;
  }
  .cover-fb {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--ink-3);
  }
  .cover-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    transform: scale(1);
    transition: transform 320ms var(--ease);
  }
  .gcard-main:hover .cover-img {
    transform: scale(1.035);
  }
  .gcard-main:hover .cover,
  .gcard-main:focus-visible .cover {
    box-shadow: 0 0 0 1px var(--accent-ring);
  }
  .cover-play {
    position: absolute;
    left: 50%;
    top: 50%;
    width: 34px;
    height: 34px;
    margin: -17px 0 0 -17px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: var(--ink-on-media);
    background: var(--media-scrim);
    border: 1px solid var(--media-border);
    box-shadow: var(--media-shadow);
    opacity: 0;
    transform: scale(0.9);
    transition: opacity 180ms var(--ease), transform 180ms var(--ease);
  }
  .gcard-main:hover .cover-play,
  .gcard-main:focus-visible .cover-play {
    opacity: 1;
    transform: scale(1);
  }
  .cover-dur {
    position: absolute;
    right: 6px;
    bottom: 6px;
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: var(--caption-bg);
    color: var(--ink-on-media);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 1.5;
    font-variant-numeric: tabular-nums;
  }
  .cover-prog {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 3px;
    background: var(--scrim-soft);
  }
  .cover-prog i {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .gcard-del {
    position: absolute;
    top: 14px;
    right: 14px;
    width: 24px;
    height: 24px;
    border: 1px solid var(--media-border);
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: var(--ink-on-media);
    background: var(--media-scrim);
    box-shadow: var(--media-shadow);
    cursor: default;
    opacity: 0;
    pointer-events: none;
    transform: scale(0.92);
    transition:
      opacity 160ms var(--ease),
      background var(--dur-fast) var(--ease),
      transform 160ms var(--ease);
  }
  .gcard:hover .gcard-del,
  .gcard:focus-within .gcard-del {
    opacity: 0.85;
    pointer-events: auto;
    transform: scale(1);
  }
  .gcard-del:hover,
  .gcard-del:focus-visible {
    opacity: 1 !important;
    background: var(--danger);
  }
  .gcard-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0 var(--sp-1) var(--sp-1);
    min-width: 0;
  }
  .gcard-name-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .gcard-name {
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rn-current {
    flex-shrink: 0;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
    line-height: 1.5;
  }
  .gcard-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .gcard-resume {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--accent-text);
    font-variant-numeric: tabular-nums;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .gcard-foot {
    padding: var(--sp-1) var(--sp-1) 0;
    display: flex;
    justify-content: flex-start;
  }
</style>
