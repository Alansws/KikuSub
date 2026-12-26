<script lang="ts">
  import Icon from '../Icon.svelte';
  import { Badge, IconButton } from '../ui';
  import { mediaThumbUrl } from '../../lib/api';
  import type { CollectionItem, CollectionMember } from '../../lib/collectionApi';
  import { formatCollectionSummary, normalizePathNfc } from '../../lib/collectionView';
  import { thumbVersion, type RecentStatusItem } from '../../lib/recentProjects';

  let {
    collection,
    expanded = false,
    currentPath = '',
    recentStatus = {},
    thumbsReady = false,
    failedThumbs = {},
    onToggle,
    onOpenMedia,
    onMemberContextMenu,
    onCollectionContextMenu,
    onMarkThumbFailed,
  }: {
    collection: CollectionItem;
    expanded?: boolean;
    currentPath?: string;
    recentStatus?: Record<string, RecentStatusItem>;
    thumbsReady?: boolean;
    failedThumbs?: Record<string, true>;
    onToggle: (collectionId: string) => void;
    onOpenMedia: (path: string) => void;
    onMemberContextMenu: (e: MouseEvent, member: CollectionMember, collection: CollectionItem) => void;
    onCollectionContextMenu: (e: MouseEvent, collection: CollectionItem) => void;
    onMarkThumbFailed: (src: string) => void;
  } = $props();

  const currentNorm = $derived(normalizePathNfc(currentPath));

  const coverThumbSrc = $derived.by(() => {
    if (!thumbsReady) return '';
    const candidate =
      collection.cover_media_path ||
      collection.members.find((m) => recentStatus[m.media_path]?.has_cover)?.media_path ||
      '';
    if (!candidate) return '';
    const st = recentStatus[candidate];
    return mediaThumbUrl(candidate, thumbVersion(0, st));
  });

  function memberThumbSrc(m: CollectionMember): string {
    if (!thumbsReady) return '';
    return mediaThumbUrl(m.media_path, thumbVersion(0, recentStatus[m.media_path]));
  }

  function memberStatusText(m: CollectionMember): string {
    const st = recentStatus[m.media_path];
    const cues = m.cue_count || st?.draft_count || 0;
    const langs = m.translation_langs?.length ? m.translation_langs : (st?.translation_langs ?? []);
    if (m.running_job_kind) return '后台处理中';
    if (cues > 0 && langs.length > 0) return `${cues} 条 · 已译 ${langs.join(', ')}`;
    if (cues > 0) return `${cues} 条 · 已转写`;
    return '未开始';
  }
</script>

<section class="col-card" aria-label={`作品文件夹 ${collection.name}`}>
  <div
    class="col-head"
    oncontextmenu={(e) => onCollectionContextMenu(e, collection)}
  >
    <button
      type="button"
      class="col-toggle"
      aria-expanded={expanded}
      onclick={() => onToggle(collection.collection_id)}
      title={collection.root_dir || collection.name}
    >
      <span class="col-caret" class:is-open={expanded} aria-hidden="true">
        <Icon name="chevron-right" size={11} />
      </span>
      <span class="col-cover">
        <Icon name="folder" size={14} />
        {#if coverThumbSrc && !failedThumbs[coverThumbSrc]}
          <img
            class="col-cover-img"
            src={coverThumbSrc}
            alt=""
            decoding="async"
            draggable="false"
            onerror={() => onMarkThumbFailed(coverThumbSrc)}
          />
        {/if}
      </span>
      <span class="col-meta">
        <span class="col-title-row">
          <span class="col-name">{collection.name}</span>
          {#if collection.style_profile_name}
            <Badge tone="info">风格：{collection.style_profile_name}</Badge>
          {/if}
          {#if collection.glossary_count > 0}
            <Badge tone="neutral">词表 {collection.glossary_count}</Badge>
          {/if}
        </span>
        <span class="col-sub">{formatCollectionSummary(collection)}</span>
      </span>
    </button>
    <span class="col-head-more">
      <IconButton
        label={`操作 ${collection.name}`}
        size="sm"
        onclick={(e) => onCollectionContextMenu(e, collection)}
      >
        <Icon name="more" size={13} />
      </IconButton>
    </span>
  </div>

  {#if expanded}
    <div class="col-members" role="list">
      {#each collection.members as member, idx (member.project_id)}
        {@const isCurrent = normalizePathNfc(member.media_path) === currentNorm}
        {@const thumbSrc = memberThumbSrc(member)}
        <div
          class="col-member-row"
          class:is-current={isCurrent}
          role="listitem"
          oncontextmenu={(e) => onMemberContextMenu(e, member, collection)}
        >
          <button
            type="button"
            class="col-member-btn"
            onclick={() => onOpenMedia(member.media_path)}
            title={member.media_path}
          >
            <span class="col-idx">{idx + 1}</span>
            <span class="col-m-thumb">
              <Icon name={member.is_audio ? 'wave' : 'film'} size={12} />
              {#if thumbSrc && !failedThumbs[thumbSrc]}
                <img
                  class="col-m-img"
                  src={thumbSrc}
                  alt=""
                  decoding="async"
                  draggable="false"
                  onerror={() => onMarkThumbFailed(thumbSrc)}
                />
              {/if}
            </span>
            <span class="col-m-info">
              <span class="col-m-name-row">
                <span class="col-m-name">{member.name}</span>
                {#if isCurrent}
                  <span class="col-m-current">当前</span>
                {/if}
                {#if !member.exists}
                  <span class="col-m-missing">文件已移动</span>
                {/if}
              </span>
              <span class="col-m-sub">{memberStatusText(member)}</span>
            </span>
          </button>
          <span class="col-m-reveal">
            <IconButton
              label={`在访达中显示 ${member.name}`}
              size="sm"
              onclick={() => void window.kikusub.revealInFinder(member.media_path)}
            >
              <Icon name="folder" size={12} />
            </IconButton>
          </span>
        </div>
      {/each}
    </div>
  {/if}
</section>

<style>
  .col-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    overflow: hidden;
    box-shadow: var(--shadow-card);
  }

  .col-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
  }

  .col-toggle {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    background: transparent;
    border: 0;
    padding: 0;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }

  .col-caret {
    display: inline-grid;
    place-items: center;
    color: var(--ink-3);
    transition: transform 0.14s ease;
    width: 14px;
    flex-shrink: 0;
  }
  .col-caret.is-open {
    transform: rotate(90deg);
  }

  .col-cover {
    position: relative;
    width: 48px;
    height: 36px;
    border-radius: var(--rad-control);
    background: var(--stage-bg);
    color: var(--hud-ink-2);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    flex-shrink: 0;
  }

  .col-cover-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  .col-meta {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .col-title-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    flex-wrap: wrap;
  }

  .col-name {
    font-size: var(--fs-body);
    font-weight: 600;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .col-sub {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .col-head-more {
    flex: 0 0 auto;
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .col-head:hover .col-head-more,
  .col-head:focus-within .col-head-more {
    opacity: 1;
    pointer-events: auto;
  }

  .col-members {
    border-top: 0.5px solid var(--line-2);
    display: flex;
    flex-direction: column;
  }

  .col-member-row {
    position: relative;
    display: flex;
    align-items: center;
  }
  .col-member-row + .col-member-row::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-6);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  .col-member-row.is-current {
    background: var(--accent-soft);
  }
  .col-m-reveal {
    flex: 0 0 auto;
    margin-right: var(--sp-2);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .col-member-row:hover .col-m-reveal,
  .col-member-row:focus-within .col-m-reveal {
    opacity: 0.85;
    pointer-events: auto;
  }

  .col-member-btn {
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3) var(--sp-2) var(--sp-6);
    background: transparent;
    border: 0;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .col-member-btn:hover {
    background: var(--fill);
  }

  .col-idx {
    width: 18px;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    text-align: right;
    flex-shrink: 0;
  }

  .col-m-thumb {
    position: relative;
    width: 48px;
    height: 27px;
    border-radius: 4px;
    background: var(--stage-bg);
    color: var(--hud-ink-2);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    flex-shrink: 0;
  }

  .col-m-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  .col-m-info {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }

  .col-m-name-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }

  .col-m-name {
    font-size: var(--fs-body);
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .col-m-current {
    font-size: var(--fs-label);
    color: var(--accent-text);
    font-weight: 500;
    flex-shrink: 0;
  }

  .col-m-missing {
    font-size: var(--fs-label);
    color: var(--warn);
    flex-shrink: 0;
  }

  .col-m-sub {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
