<script lang="ts">
  import Icon from '../Icon.svelte';
  import { Badge, IconButton, MacButton } from '../ui';
  import { formatBytes, formatDuration } from '../../lib/time';
  import type { MediaInfo } from '../../lib/api';

  let {
    media,
    cueCount = 0,
    translationLangs = [],
    bookmarkTime = '',
    bookmarkProgress = null,
    thumbSrc = '',
    thumbsReady = false,
    thumbFailed = false,
    iconName = 'film',
    onTranscribe,
    onResumeReview,
    onContextMenu,
    onThumbError,
  }: {
    media: MediaInfo;
    cueCount?: number;
    translationLangs?: string[];
    bookmarkTime?: string;
    bookmarkProgress?: number | null;
    thumbSrc?: string;
    thumbsReady?: boolean;
    thumbFailed?: boolean;
    iconName?: string;
    onTranscribe: () => void;
    onResumeReview: () => void;
    onContextMenu: (e: MouseEvent) => void;
    onThumbError: (src: string) => void;
  } = $props();
</script>

<section class="hero-card" aria-label="当前工程">
  <div class="active-row" role="group" aria-label={media.name} oncontextmenu={onContextMenu}>
    <div class="hero-thumb">
      <Icon name={iconName} size={22} />
      {#if thumbsReady && thumbSrc && !thumbFailed}
        <img
          class="hero-img"
          src={thumbSrc}
          alt=""
          decoding="async"
          draggable="false"
          onerror={() => onThumbError(thumbSrc)}
        />
      {/if}
      {#if media.duration > 0}
        <span class="hero-dur">{formatDuration(media.duration)}</span>
      {/if}
      {#if bookmarkProgress != null}
        <span class="hero-prog" aria-hidden="true">
          <i style="width:{Math.round(Math.max(0, Math.min(1, bookmarkProgress)) * 100)}%"></i>
        </span>
      {/if}
    </div>

    <div class="active-info">
      <div class="active-status">
        <span class="status-dot" aria-hidden="true"></span>
        <span class="status-text">当前打开</span>
        {#if translationLangs.length}
          <Badge tone="info">已译 {translationLangs.join(', ')}</Badge>
        {/if}
        {#if bookmarkTime}
          <span class="status-bm">断点 {bookmarkTime}</span>
        {/if}
      </div>
      <div class="active-name" title={media.path}>{media.name}</div>
      <div class="active-meta">
        <span>{formatBytes(media.size)}</span>
        <span aria-hidden="true">·</span>
        <span>{formatDuration(media.duration)}</span>
        <span aria-hidden="true">·</span>
        <span>{cueCount} 条字幕</span>
      </div>
    </div>

    <div class="active-ops">
      {#if cueCount > 0}
        <MacButton variant="secondary" size="md" onclick={onTranscribe}>
          转写
        </MacButton>
        <MacButton variant="primary" size="md" onclick={onResumeReview}>
          继续核对
        </MacButton>
      {:else}
        <MacButton variant="secondary" size="md" onclick={onResumeReview}>
          核对台
        </MacButton>
        <MacButton variant="primary" size="md" onclick={onTranscribe}>
          开始转写
        </MacButton>
      {/if}
      <IconButton variant="secondary" label="当前工程操作" size="md" onclick={onContextMenu}>
        <Icon name="more" size={14} />
      </IconButton>
    </div>
  </div>
</section>

<style>
  .hero-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .active-row {
    display: flex;
    align-items: center;
    gap: var(--sp-4);
    padding: var(--sp-3) var(--sp-4);
    min-width: 0;
  }
  .hero-thumb {
    position: relative;
    width: 144px;
    height: 81px;
    flex: 0 0 144px;
    border-radius: var(--rad-seg);
    background: var(--stage-bg);
    color: var(--hud-ink-2);
    display: grid;
    place-items: center;
    overflow: hidden;
  }
  .hero-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .hero-dur {
    position: absolute;
    right: 6px;
    bottom: 6px;
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: var(--hud-bg);
    color: var(--hud-ink);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 14px;
    font-variant-numeric: tabular-nums;
  }
  .hero-prog {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 3px;
    background: var(--media-scrim-soft);
    pointer-events: none;
  }
  .hero-prog i {
    display: block;
    height: 100%;
    background: var(--accent);
  }

  .active-info {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .active-status {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .status-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--success);
    flex: 0 0 6px;
  }
  .status-text {
    font-size: var(--fs-label);
    font-weight: 550;
    color: var(--ink-2);
  }
  .status-bm {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--accent-text);
    font-variant-numeric: tabular-nums;
  }
  .active-name {
    font-size: 15px;
    line-height: 22px;
    font-weight: 600;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .active-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .active-ops {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }

  @media (max-width: 680px) {
    .active-row {
      flex-direction: column;
      align-items: stretch;
      gap: var(--sp-3);
    }
    .hero-thumb {
      width: 100%;
      flex: none;
      height: auto;
      aspect-ratio: 16 / 9;
    }
    .active-ops {
      justify-content: flex-end;
    }
  }
</style>
