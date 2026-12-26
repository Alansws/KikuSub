<script lang="ts">
  import { untrack } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import OfflineSessionCard from '../components/OfflineSessionCard.svelte';
  import ActiveProjectCard from '../components/import/ActiveProjectCard.svelte';
  import RecentList from '../components/import/RecentList.svelte';
  import SessionCard from '../components/import/SessionCard.svelte';
  import CollectionCard from '../components/import/CollectionCard.svelte';
  import ImportContextMenus from '../components/import/ImportContextMenus.svelte';
  import CollectionModals from '../components/import/CollectionModals.svelte';
  import QuickstartGuide from '../components/import/QuickstartGuide.svelte';
  import ImportModeDialog from '../components/ImportModeDialog.svelte';
  import ProjectPurgeDialog from '../components/ProjectPurgeDialog.svelte';
  import {
    Badge,
    EmptyState,
    IconButton,
    MacButton,
    PopoverControl,
    SegmentedControl,
    type SegmentOption,
  } from '../components/ui';
  import {
    app,
    openMedia,
    refreshMedia,
    relinkOfflineSession,
    setView,
    syncAfterProjectPurge,
    toast,
  } from '../lib/store.svelte';
  import { api, mediaThumbUrl } from '../lib/api';
  import { collectionApi, type CollectionItem, type CollectionMember } from '../lib/collectionApi';
  import {
    defaultExpandedCollectionIds,
    filterCollections,
    filterLooseRecents,
    mergeProbePaths,
    normalizePathNfc,
  } from '../lib/collectionView';
  import { openSettings } from '../lib/settings/nav.svelte';
  import { onWorkspaceEvent } from '../lib/workspaceSocket.svelte';
  import { bookmarkForPath } from '../lib/reviewBookmark.svelte';
  import {
    activeThumbVersion,
    buildImportContextMenu,
    excludeCurrentProject,
    importMenuHeight,
    MAX_RECENTS,
    recentRowMeta,
    thumbVersion,
    type ImportMenuItem,
    type RecentItem,
    type RecentStatusItem,
  } from '../lib/recentProjects';
  import { clampMenuPoint } from '../lib/reviewCues';
  import { switchMonitorVideo } from '../lib/proxySwitch.svelte';
  import { audioSiblings } from '../lib/mediaCoverApi';
  import type { MediaImportMode } from '../lib/mediaImportApi';
  import { batchState, openBatchModal } from '../lib/batchStore.svelte';
  import {
    addMediaToCollection,
    bindMediaCoverBatch,
    consolidateMediaEntry,
    copyMediaAndOpen,
    disbandCollectionEntry,
    executePurgeProject,
    formatRecentWhen,
    importSubtitleFor,
    readStoredRecents,
    readStoredRecentView,
    relinkMediaEntry,
    removeCollectionMember,
    renameCollectionEntry,
    thumbIconFor,
    updateCollectionStyleEntry,
    writeStoredRecents,
    writeStoredRecentView,
    type RecentView,
  } from '../lib/importActions';

  const VIEW_OPTIONS: SegmentOption[] = [
    { value: 'list', label: '列表', icon: 'rows', title: '列表视图：信息密度高' },
    { value: 'grid', label: '画廊', icon: 'grid', title: '图标视图：封面画廊' },
  ];
  const CTX_MENU_W = 228;

  let recents = $state<RecentItem[]>([]);
  let collections = $state<CollectionItem[]>([]);
  let expandedCollections = $state<Record<string, boolean>>({});
  let colMenu = $state<{ x: number; y: number; collection: CollectionItem } | null>(null);
  let ctxCollectionMember = $state<{ collectionId: string; projectId: string } | null>(null);
  let moveTarget = $state<{ path: string; name: string } | null>(null);
  let renameTarget = $state<{ collectionId: string; name: string } | null>(null);
  let disbandTarget = $state<CollectionItem | null>(null);
  let disbanding = $state(false);
  let styleTarget = $state<{ collectionId: string; name: string; styleProfileId: string } | null>(null);
  let styleProfiles = $state<Array<{ id: string; name: string }>>([]);
  let recentView = $state<RecentView>('list');
  let recentStatus = $state<Record<string, RecentStatusItem>>({});
  let relinkingPath = $state('');
  let mediaImportMode = $state<MediaImportMode>('leave');
  let pendingImport = $state<{ path: string; name: string } | null>(null);
  let pendingPurge = $state<{ path: string; name: string; mode: 'reset' | 'delete' } | null>(null);
  let purging = $state(false);
  let moreOpen = $state(false);
  let sessionQuery = $state('');
  let ctxMenu = $state<{ x: number; y: number; item: RecentItem; isCurrent: boolean } | null>(null);
  let failedThumbs = $state<Record<string, true>>({});

  $effect(() => {
    if (!app.connected) return;
    void api.getSettings().then((s) => {
      mediaImportMode = s.settings.media_import_mode ?? 'leave';
    }).catch(() => {});
  });

  const importSubtitle = $derived(importSubtitleFor(mediaImportMode));
  const exportDir = $derived(app.config?.export_dir || app.settings?.export_dir || app.config?.output_dir || '');
  const thumbsReady = $derived(app.connected);
  const currentPath = $derived(String(app.media?.path ?? ''));
  const hasAnyLibrary = $derived(recents.length > 0 || collections.length > 0);
  const looseRecents = $derived(filterLooseRecents(recents, collections));
  const withoutCurrent = $derived(excludeCurrentProject(looseRecents, currentPath));
  const baseRecents = $derived(
    !withoutCurrent.length && looseRecents.length > 0 ? looseRecents.slice(0, 1) : withoutCurrent,
  );
  const visibleCollections = $derived(filterCollections(collections, sessionQuery));
  const visibleRecents = $derived.by(() => {
    const q = sessionQuery.trim().toLowerCase();
    if (!q) return baseRecents;
    return baseRecents.filter((r) => {
      const meta = recentRowMeta(r, recentStatus[r.path], bookmarkForPath(r.path));
      return `${r.name} ${r.path} ${meta.progressText}`.toLowerCase().includes(q);
    });
  });
  const translationLangs = $derived(Object.keys(app.translations).sort());
  const activeMeta = $derived(
    app.media
      ? recentRowMeta({ path: app.media.path }, recentStatus[app.media.path], bookmarkForPath(app.media.path))
      : null,
  );
  const activeBookmark = $derived(activeMeta?.bookmark ?? null);
  const activeThumbSrc = $derived(
    app.media ? mediaThumbUrl(app.media.path, activeThumbVersion(app.media)) : '',
  );
  const recentMetaByPath = $derived.by(() => {
    const map = new Map<string, ReturnType<typeof recentRowMeta>>();
    for (const r of visibleRecents) {
      map.set(r.path, recentRowMeta(r, recentStatus[r.path], bookmarkForPath(r.path)));
    }
    return map;
  });

  function persistRecents(next: RecentItem[]) {
    recents = next;
    writeStoredRecents(next);
  }
  function setRecentView(next: RecentView) {
    if (recentView === next) return;
    recentView = next;
    writeStoredRecentView(next);
  }
  function coverUrl(r: RecentItem) {
    return mediaThumbUrl(r.path, thumbVersion(r.size, recentStatus[r.path]));
  }
  function markThumbFailed(src: string) {
    failedThumbs[src] = true;
  }

  $effect(() => {
    recents = readStoredRecents();
    const saved = readStoredRecentView();
    if (saved) recentView = saved;
  });

  $effect(() => {
    const m = app.media;
    if (!m) return;
    const entry: RecentItem = { path: m.path, name: m.name, size: m.size, duration: m.duration, at: Date.now() };
    const prev = untrack(() => recents);
    persistRecents([entry, ...prev.filter((r) => r.path !== m.path)].slice(0, MAX_RECENTS));
  });

  async function refreshCollections() {
    if (!app.connected) return;
    try {
      const res = await collectionApi.listCollections();
      const items = res.items ?? [];
      collections = items;
      const defaults = defaultExpandedCollectionIds(items, currentPath);
      if (Object.keys(defaults).length) {
        const next = { ...expandedCollections };
        let changed = false;
        for (const [cid, val] of Object.entries(defaults)) {
          if (next[cid] === undefined) { next[cid] = val; changed = true; }
        }
        if (changed) expandedCollections = next;
      }
    } catch { /* 拉取失败不影响本地最近列表 */ }
  }

  async function refreshRecentStatus() {
    const paths = mergeProbePaths(recents, collections);
    if (!paths.length) { recentStatus = {}; return; }
    try {
      const res = await api.getRecentStatus(paths);
      recentStatus = res.items ?? {};
      failedThumbs = {};
    } catch { /* 忽略 */ }
  }

  $effect(() => {
    if (!app.connected || app.view !== 'import') return;
    void refreshCollections();
  });

  $effect(() => {
    const unsub = onWorkspaceEvent((ev) => {
      if (ev.type === 'assets_changed' && (ev as { domain?: string }).domain === 'collections') {
        void refreshCollections();
      }
    });
    return () => unsub();
  });

  $effect(() => {
    const connected = app.connected;
    const paths = mergeProbePaths(recents, collections);
    const stamp = `${app.view}|${app.media?.proxy_version ?? ''}`;
    if (!connected || !paths.length) return;
    void stamp;
    let cancelled = false;
    void api.getRecentStatus(paths).then((res) => {
      if (cancelled) return;
      recentStatus = res.items ?? {};
      failedThumbs = {};
    }).catch(() => {});
    return () => { cancelled = true; };
  });

  function openExportFolder() {
    if (!exportDir) {
      toast('还没有可用的导出文件夹，请先到设置里选择', 'warn');
      return;
    }
    void window.kikusub.openPath(exportDir);
  }

  async function importWithPolicy(file: string) {
    if (/\.(srt|vtt|ass)$/i.test(file)) { await openMedia(file); return; }
    if (mediaImportMode === 'copy') { await copyMediaAndOpen(file, openMedia, toast); return; }
    if (mediaImportMode === 'ask') {
      pendingImport = { path: file, name: file.split(/[\\/]/).pop() || file };
      return;
    }
    await openMedia(file);
  }

  async function handleImportChoice(mode: 'leave' | 'copy', remember: boolean) {
    const target = pendingImport;
    pendingImport = null;
    if (!target) return;
    if (remember) {
      try {
        const s = await api.patchSettings({ media_import_mode: mode });
        mediaImportMode = s.settings.media_import_mode ?? mode;
      } catch { /* 仍继续本次导入 */ }
    }
    if (mode === 'copy') await copyMediaAndOpen(target.path, openMedia, toast);
    else await openMedia(target.path);
  }

  async function pick() {
    const file = await window.kikusub.pickMedia();
    if (!file) return;
    if (app.lastSessionOffline && !app.media) await relinkOfflineSession(file);
    else await importWithPolicy(file);
  }

  async function relink(oldPath: string) {
    if (relinkingPath) return;
    relinkingPath = oldPath;
    try {
      await relinkMediaEntry({ oldPath, recents: untrack(() => recents), persistRecents, openMedia, toast });
    } finally { relinkingPath = ''; }
  }

  function requestPurge(path: string, mode: 'reset' | 'delete', name?: string) {
    const item = untrack(() => recents).find((r) => r.path === path);
    const label = name || item?.name || (app.media?.path === path ? app.media.name : '') || path.split(/[\\/]/).pop() || path;
    pendingPurge = { path, name: label, mode };
  }

  async function confirmPurge(deleteExports: boolean) {
    const target = pendingPurge;
    if (!target || purging) return;
    purging = true;
    try {
      const ok = await executePurgeProject({
        target,
        deleteExports,
        recents: untrack(() => recents),
        persistRecents,
        syncAfterProjectPurge,
        refreshCollections,
        refreshRecentStatus,
        toast,
      });
      if (ok) pendingPurge = null;
    } finally { purging = false; }
  }

  function menuItemsFor(item: RecentItem, isCurrent: boolean): ImportMenuItem[] {
    const status = recentStatus[item.path];
    return buildImportContextMenu({
      isCurrent,
      missing: status ? status.exists === false : false,
      inRecents: recents.some((r) => r.path === item.path),
      isAudioOnly: isCurrent
        ? Boolean(app.media && !app.media.has_video)
        : (status?.is_audio ?? thumbIconFor(item.name) === 'wave'),
      siblingCount: audioSiblings(item.path, [...recents.map((r) => r.path), ...(app.media?.path ? [app.media.path] : [])]).length,
      managed: isCurrent ? Boolean((app.media as any)?.managed) : status?.managed,
    });
  }

  function openMenuAt(e: MouseEvent, item: RecentItem, isCurrent: boolean, member: { collectionId: string; projectId: string } | null) {
    e.preventDefault();
    e.stopPropagation();
    colMenu = null;
    ctxCollectionMember = member;
    ctxMenu = {
      ...clampMenuPoint(e.clientX, e.clientY, { width: innerWidth, height: innerHeight }, {
        width: CTX_MENU_W,
        height: importMenuHeight(menuItemsFor(item, isCurrent)) + (collections.length || member ? 34 : 0),
      }),
      item,
      isCurrent,
    };
  }

  function openCollectionMemberMenu(e: MouseEvent, member: CollectionMember, col: CollectionItem) {
    const item: RecentItem = { path: member.media_path, name: member.name, size: 0, duration: 0, at: member.saved_at * 1000 };
    const isCurrent = normalizePathNfc(member.media_path) === normalizePathNfc(currentPath);
    openMenuAt(e, item, isCurrent, { collectionId: col.collection_id, projectId: member.project_id });
  }

  function openCollectionMenu(e: MouseEvent, col: CollectionItem) {
    e.preventDefault();
    e.stopPropagation();
    ctxMenu = null;
    ctxCollectionMember = null;
    colMenu = { ...clampMenuPoint(e.clientX, e.clientY, { width: innerWidth, height: innerHeight }, { width: CTX_MENU_W, height: 170 }), collection: col };
  }

  function openCurrentMenu(e: MouseEvent) {
    const m = app.media;
    if (!m) return;
    openMenuAt(e, { path: m.path, name: m.name, size: m.size, duration: m.duration, at: Date.now() }, true, null);
  }

  function bindCover(paths: string[], coverPath: string, includeSiblings: boolean, fit: 'cover' | 'contain' = 'cover') {
    return bindMediaCoverBatch({ paths, coverPath, includeSiblings, fit, currentMediaPath: app.media?.path, refreshRecentStatus, refreshMedia, toast });
  }

  function ctxAction(action: ImportMenuItem['action'], item: RecentItem) {
    const isCurrent = ctxMenu?.isCurrent ?? false;
    ctxMenu = null;
    switch (action) {
      case 'open-media': void openMedia(item.path); return;
      case 'resume-review': setView('review'); return;
      case 'goto-transcribe': setView('transcribe'); return;
      case 'relink': void relink(item.path); return;
      case 'reveal': void window.kikusub.revealInFinder(item.path); return;
      case 'copy-path':
        void navigator.clipboard.writeText(item.path).then(
          () => toast('已复制文件路径', 'info'),
          () => toast('复制路径失败', 'error'),
        );
        return;
      case 'set-cover':
        if (isCurrent) void switchMonitorVideo('image');
        else void window.kikusub.pickMedia({ purpose: 'image' }).then((p) => { if (p) void bindCover([item.path], p, false); });
        return;
      case 'apply-cover-siblings': {
        const existing = isCurrent && app.media?.monitor_visual === 'image'
          ? app.media.monitor_path || ''
          : recentStatus[item.path]?.cover_path || '';
        const fit: 'cover' | 'contain' = isCurrent && app.media?.monitor_visual === 'image'
          ? (app.media.monitor_fit || 'cover')
          : (recentStatus[item.path]?.cover_fit || 'cover');
        if (existing) void bindCover([item.path], existing, true, fit);
        else void window.kikusub.pickMedia({ purpose: 'image' }).then((p) => { if (p) void bindCover([item.path], p, true, fit); });
        return;
      }
      case 'consolidate':
        void consolidateMediaEntry({ path: item.path, isCurrent, recents: untrack(() => recents), persistRecents, openMedia, toast });
        return;
      case 'reset-project': requestPurge(item.path, 'reset', item.name); return;
      case 'delete-project': requestPurge(item.path, 'delete', item.name); return;
    }
  }

  async function openStylePicker(col: CollectionItem) {
    colMenu = null;
    try {
      const store = await api.styleMemory();
      styleProfiles = (store.profiles ?? []).map((p: { id: string; name: string }) => ({ id: p.id, name: p.name }));
    } catch { styleProfiles = []; }
    styleTarget = { collectionId: col.collection_id, name: col.name, styleProfileId: col.style_profile_id };
  }

  async function batchSetCollectionCover(col: CollectionItem) {
    colMenu = null;
    const audioPaths = col.members.filter((m) => m.is_audio && m.exists).map((m) => m.media_path);
    if (!audioPaths.length) { toast('该文件夹内没有可设封面的音频文件', 'warn'); return; }
    const picked = await window.kikusub.pickMedia({ purpose: 'image' });
    if (picked) await bindCover(audioPaths, picked, false);
  }
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') { ctxMenu = null; colMenu = null; } }} />

<div class="import-pane" class:is-empty={!hasAnyLibrary} onscroll={() => { ctxMenu = null; colMenu = null; }}>
  <div class="import-col">
    {#if hasAnyLibrary}
      <PageHeader title="导入素材" subtitle={importSubtitle}>
        <!-- 严格遵守 DESIGN.md #20：[ ⋯ ] → [ 批量队列 ] → [ + 打开文件 ⌘O ] -->
        <PopoverControl bind:open={moreOpen} align="right" width={208} variant="menu" ariaLabel="导入更多操作">
          {#snippet trigger({ toggle })}
            <IconButton label="导入更多操作" size="md" onclick={toggle}>
              <Icon name="more" size={14} />
            </IconButton>
          {/snippet}
          {#snippet children({ close })}
            <div class="more-menu">
              <button type="button" class="more-item" onclick={() => { close(); openExportFolder(); }}>打开导出文件夹</button>
              <button type="button" class="more-item" onclick={() => { close(); openSettings('storage'); }}>设置导入策略</button>
            </div>
          {/snippet}
        </PopoverControl>
        <MacButton variant="secondary" size="md" onclick={openBatchModal} title="打开批量处理队列">
          <Icon name="list" size={12} />批量队列
          {#if batchState.counts.total > 0}
            <Badge tone={batchState.counts.running > 0 ? 'info' : 'neutral'}>
              {batchState.counts.running > 0 ? `${batchState.counts.done}/${batchState.counts.total}` : batchState.counts.total}
            </Badge>
          {/if}
        </MacButton>
        <MacButton variant="primary" size="md" onclick={pick} title="打开视频、音频或字幕（⌘O）">
          <Icon name="plus" size={12} />打开文件 <kbd class="kbd-hint">⌘O</kbd>
        </MacButton>
      </PageHeader>
    {:else}
      <div class="empty-top-bar">
        <PopoverControl bind:open={moreOpen} align="right" width={208} variant="menu" ariaLabel="导入更多操作">
          {#snippet trigger({ toggle })}
            <IconButton label="导入更多操作" size="md" onclick={toggle}>
              <Icon name="more" size={14} />
            </IconButton>
          {/snippet}
          {#snippet children({ close })}
            <div class="more-menu">
              <button type="button" class="more-item" onclick={() => { close(); openExportFolder(); }}>打开导出文件夹</button>
              <button type="button" class="more-item" onclick={() => { close(); openSettings('storage'); }}>设置导入策略</button>
            </div>
          {/snippet}
        </PopoverControl>
      </div>
    {/if}

    <OfflineSessionCard />

    {#if app.media}
      <ActiveProjectCard
        media={app.media}
        cueCount={app.cues.length}
        {translationLangs}
        bookmarkTime={activeBookmark?.time ?? ''}
        bookmarkProgress={activeBookmark?.progress ?? null}
        thumbSrc={activeThumbSrc}
        {thumbsReady}
        thumbFailed={Boolean(failedThumbs[activeThumbSrc])}
        iconName={thumbIconFor(app.media.name)}
        onTranscribe={() => setView('transcribe')}
        onResumeReview={() => setView('review')}
        onContextMenu={openCurrentMenu}
        onThumbError={markThumbFailed}
      />
    {/if}

    {#if hasAnyLibrary}
      <div class="library-bar">
        <label class="session-search-wrap">
          <Icon name="search" size={12} />
          <input
            type="search"
            class="session-search"
            bind:value={sessionQuery}
            placeholder="搜索工程、作品文件夹或风格"
            aria-label="搜索工程、作品文件夹或风格"
          />
        </label>
        {#if looseRecents.length > 0}
          <SegmentedControl
            options={VIEW_OPTIONS}
            value={recentView}
            size="sm"
            ariaLabel="最近打开的显示方式"
            onchange={(v) => setRecentView(v as RecentView)}
          />
        {/if}
      </div>
    {/if}

    {#if !hasAnyLibrary}
      <div class="page-empty-wrap">
        <EmptyState
          size="hero"
          icon="film"
          title="打开影片或音频开始制作字幕"
          text="支持拖入窗口或点击选择，原文件不会被修改或上传。"
        >
          {#snippet actions()}
            <MacButton variant="secondary" size="lg" onclick={openBatchModal}>
              <Icon name="list" size={13} />批量队列
            </MacButton>
            <MacButton variant="primary" size="lg" onclick={pick}>
              <Icon name="plus" size={14} />打开文件 <kbd class="kbd-hint">⌘O</kbd>
            </MacButton>
          {/snippet}
        </EmptyState>
        <p class="empty-formats">MP4 · MKV · MOV · WAV · MP3 · FLAC · SRT · ASS</p>
        <QuickstartGuide />
      </div>
    {:else if sessionQuery.trim() && !visibleCollections.length && !visibleRecents.length}
      <EmptyState size="panel" icon="film" title="没有匹配的工程" text="试试更换关键词或清空搜索。">
        {#snippet actions()}
          <MacButton variant="secondary" size="sm" onclick={() => (sessionQuery = '')}>清空搜索</MacButton>
        {/snippet}
      </EmptyState>
    {:else}
      {#if visibleCollections.length}
        <section class="collections-sec" aria-label="作品文件夹">
          <div class="library-title-wrap">
            <h2 class="library-title">作品文件夹</h2>
            <span class="library-count">{visibleCollections.length}</span>
          </div>
          <div class="collections-list">
            {#each visibleCollections as col (col.collection_id)}
              <CollectionCard
                collection={col}
                expanded={Boolean(expandedCollections[col.collection_id])}
                {currentPath}
                {recentStatus}
                {thumbsReady}
                {failedThumbs}
                onToggle={(cid) => { expandedCollections = { ...expandedCollections, [cid]: !expandedCollections[cid] }; }}
                onOpenMedia={(path) => void openMedia(path)}
                onMemberContextMenu={openCollectionMemberMenu}
                onCollectionContextMenu={openCollectionMenu}
                onMarkThumbFailed={markThumbFailed}
              />
            {/each}
          </div>
        </section>
      {/if}

      {#if looseRecents.length}
        <section class="library-sec" aria-label="最近打开媒体库">
          <div class="library-title-wrap">
            <h2 class="library-title">最近打开</h2>
            <span class="library-count">{visibleRecents.length}</span>
          </div>
          {#if !visibleRecents.length && !sessionQuery.trim()}
            <EmptyState size="panel" icon="film" title="没有其他工程" text="当前打开的就是最近用的那一个；换一部片或导入另一份字幕试试。" />
          {:else if recentView === 'list'}
            <RecentList
              items={visibleRecents}
              {currentPath}
              metaByPath={recentMetaByPath}
              {thumbsReady}
              {failedThumbs}
              {relinkingPath}
              {coverUrl}
              thumbIcon={thumbIconFor}
              whenText={formatRecentWhen}
              onOpen={(p) => void openMedia(p)}
              onRelink={(p) => void relink(p)}
              onReveal={(p) => void window.kikusub.revealInFinder(p)}
              onRemove={(p, n) => requestPurge(p, 'delete', n)}
              onContextMenu={(e, item) => openMenuAt(e, item, false, null)}
              onThumbError={markThumbFailed}
            />
          {:else}
            <div class="gallery">
              {#each visibleRecents as r, index (r.path)}
                {@const meta = recentMetaByPath.get(r.path)}
                {@const src = coverUrl(r)}
                <SessionCard
                  item={r}
                  {index}
                  isCurrent={r.path === currentPath}
                  thumbSrc={src}
                  {thumbsReady}
                  thumbFailed={Boolean(failedThumbs[src])}
                  iconName={thumbIconFor(r.name)}
                  whenText={formatRecentWhen(r.at)}
                  progressText={meta?.progressText ?? ''}
                  bookmark={meta?.bookmark ?? null}
                  missing={meta?.missing === true}
                  relinking={relinkingPath === r.path}
                  onOpen={openMedia}
                  onRemove={(p) => requestPurge(p, 'delete')}
                  onRelink={(p) => void relink(p)}
                  onContextMenu={(e, item) => openMenuAt(e, item, false, null)}
                  onThumbError={markThumbFailed}
                />
              {/each}
            </div>
          {/if}
        </section>
      {/if}
    {/if}

    <ImportContextMenus
      {ctxMenu}
      {colMenu}
      {ctxCollectionMember}
      hasCollections={collections.length > 0}
      {menuItemsFor}
      onCloseCtx={() => (ctxMenu = null)}
      onCloseCol={() => (colMenu = null)}
      onCtxAction={ctxAction}
      onRemoveFromCollection={(cid, pid) => {
        ctxMenu = null;
        ctxCollectionMember = null;
        void removeCollectionMember(cid, pid, refreshCollections, toast);
      }}
      onRequestMove={(item) => (moveTarget = { path: item.path, name: item.name })}
      onRequestRename={(col) => (renameTarget = { collectionId: col.collection_id, name: col.name })}
      onOpenStylePicker={(col) => void openStylePicker(col)}
      onBatchSetCover={(col) => void batchSetCollectionCover(col)}
      onRequestDisband={(col) => (disbandTarget = col)}
    />

    <CollectionModals
      {collections}
      bind:renameTarget
      bind:styleTarget
      bind:moveTarget
      bind:disbandTarget
      {styleProfiles}
      {disbanding}
      onSubmitRename={() => {
        const t = renameTarget;
        if (!t || !t.name.trim()) return;
        renameTarget = null;
        void renameCollectionEntry(t.collectionId, t.name.trim(), refreshCollections, toast);
      }}
      onSubmitStyle={(pid) => {
        const t = styleTarget;
        styleTarget = null;
        if (t) void updateCollectionStyleEntry(t.collectionId, pid, refreshCollections, toast);
      }}
      onMoveToCollection={(cid) => {
        const t = moveTarget;
        moveTarget = null;
        if (t) void addMediaToCollection(cid, t.path, t.name, refreshCollections, toast);
      }}
      onConfirmDisband={() => {
        const t = disbandTarget;
        if (!t || disbanding) return;
        disbanding = true;
        void disbandCollectionEntry(t.collection_id, t.name, refreshCollections, toast).finally(() => {
          disbanding = false;
          disbandTarget = null;
        });
      }}
    />

    <ImportModeDialog
      open={Boolean(pendingImport)}
      fileName={pendingImport?.name ?? ''}
      onchoose={(mode, remember) => void handleImportChoice(mode, remember)}
      oncancel={() => (pendingImport = null)}
    />

    <ProjectPurgeDialog
      open={Boolean(pendingPurge)}
      mode={pendingPurge?.mode ?? 'delete'}
      fileName={pendingPurge?.name ?? ''}
      busy={purging}
      onconfirm={(deleteExports) => void confirmPurge(deleteExports)}
      oncancel={() => { if (!purging) pendingPurge = null; }}
    />
  </div>
</div>

<style>
  .import-pane {
    flex: 1; min-height: 0; overflow-y: auto;
    padding: var(--sp-6) var(--sp-8) var(--sp-10);
    display: grid; grid-template-columns: minmax(0, 860px);
    justify-content: center; align-content: start;
    background: var(--canvas);
  }
  .import-pane.is-empty { align-content: stretch; }
  .import-col { display: flex; flex-direction: column; gap: var(--sp-5); min-width: 0; }
  .import-pane.is-empty .import-col { min-height: 100%; }
  .import-col :global(.page-head) { margin-bottom: 0; }
  .empty-top-bar { display: flex; justify-content: flex-end; }
  .page-empty-wrap {
    flex: 1; min-height: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: var(--sp-6);
    padding-bottom: clamp(var(--sp-6), 6vh, var(--sp-12));
  }
  .empty-formats {
    margin: calc(var(--sp-3) * -1) 0 0; font-family: var(--font-mono);
    font-size: var(--fs-label); letter-spacing: 0.04em; color: var(--ink-3); text-align: center;
  }
  .more-menu { display: flex; flex-direction: column; gap: 1px; }
  .more-item {
    appearance: none; border: 0; background: transparent; color: var(--ink);
    font: inherit; font-size: var(--fs-sm); text-align: left;
    padding: var(--sp-1) var(--sp-2); border-radius: var(--rad-control);
    cursor: default; white-space: nowrap;
  }
  .more-item:hover { background: var(--accent); color: var(--on-accent); }
  .kbd-hint {
    font-family: var(--font-mono); font-size: var(--fs-label); padding: 1px 5px;
    border-radius: var(--rad-xs); background: color-mix(in srgb, var(--on-accent) 18%, transparent);
    color: inherit; line-height: 1.3;
  }
  .library-bar { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); min-width: 0; }
  .session-search-wrap {
    width: 240px; max-width: 100%; height: 28px; padding: 0 var(--sp-2);
    display: inline-flex; align-items: center; gap: 6px;
    border-radius: var(--rad-control); border: 1px solid var(--well-line);
    background: var(--input-bg); box-shadow: var(--input-shadow);
    color: var(--ink-3);
  }
  .session-search-wrap:focus-within {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .session-search {
    flex: 1 1 auto; min-width: 0; border: 0; background: transparent;
    outline: none; color: var(--ink); font: inherit; font-size: var(--fs-sm);
  }
  .collections-sec, .library-sec { display: flex; flex-direction: column; gap: var(--sp-2); min-width: 0; }
  .collections-list { display: flex; flex-direction: column; gap: var(--sp-2); }
  .library-title-wrap { display: flex; align-items: center; gap: var(--sp-2); padding: 0 var(--sp-1); }
  .library-title { margin: 0; font-size: 12px; font-weight: 600; color: var(--ink-2); }
  .library-count {
    font-family: var(--font-mono); font-size: 11px; font-variant-numeric: tabular-nums;
    padding: 1px 6px; border-radius: var(--rad-pill); background: var(--well); color: var(--ink-3);
  }
  .gallery { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-4); }
  @media (max-width: 720px) {
    .import-pane { padding-left: var(--sp-6); padding-right: var(--sp-6); }
    .gallery { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
