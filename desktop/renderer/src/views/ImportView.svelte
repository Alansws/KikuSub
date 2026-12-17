<script lang="ts">
  import { untrack } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import OfflineSessionCard from '../components/OfflineSessionCard.svelte';
  import ImportModeDialog from '../components/ImportModeDialog.svelte';
  import { EmptyState, InsetGroup, MacButton, SegmentedControl, type SegmentOption } from '../components/ui';
  import { app, openMedia, openSubtitle, relinkOfflineSession, setView, toast } from '../lib/store.svelte';
  import { api, mediaThumbUrl } from '../lib/api';
  import { portal } from '../lib/portal';
  import { formatBytes, formatDuration } from '../lib/time';
  import { bookmarkForPath } from '../lib/reviewBookmark.svelte';
  import {
    activeThumbVersion,
    buildImportContextMenu,
    excludeCurrentProject,
    importMenuHeight,
    MAX_RECENTS,
    migrateLocalMediaState,
    recentRowMeta,
    relinkRecentEntries,
    thumbVersion,
    type ImportMenuItem,
    type RecentItem,
    type RecentStatusItem,
  } from '../lib/recentProjects';
  import { clampMenuPoint } from '../lib/reviewCues';
  import { switchMonitorVideo } from '../lib/proxySwitch.svelte';
  import { audioSiblings } from '../lib/mediaCoverApi';
  import { consolidateMedia, importMediaWithMode, type MediaImportMode } from '../lib/mediaImportApi';

  type Recent = RecentItem;
  type RecentView = 'list' | 'grid';

  const VIEW_OPTIONS: SegmentOption[] = [
    { value: 'list', label: '列表', icon: 'rows', title: '列表视图：信息密度高' },
    { value: 'grid', label: '画廊', icon: 'grid', title: '图标视图：封面画廊' },
  ];

  let recents = $state<Recent[]>([]);
  /** 「最近打开」的呈现方式：列表（信息密度高）或图标（封面画廊）。 */
  let recentView = $state<RecentView>('list');
  let recentStatus = $state<Record<string, RecentStatusItem>>({});
  let relinkingPath = $state('');
  let mediaImportMode = $state<MediaImportMode>('leave');
  let pendingImport = $state<{ path: string; name: string } | null>(null);

  $effect(() => {
    if (!app.connected) return;
    void api.getSettings().then((s) => {
      mediaImportMode = s.settings.media_import_mode ?? 'leave';
    }).catch(() => {});
  });

  const importSubtitle = $derived(
    mediaImportMode === 'copy'
      ? '拖入或选择媒体将自动拷贝到受管资源库，删原片不影响工程。'
      : mediaImportMode === 'ask'
        ? '导入视频或音频时将询问「保留在原位」或「拷贝到资源库」。'
        : '拖入视频、音频或字幕即可打开，不会复制原文件。',
  );
  /**
   * 右键菜单。`isCurrent` 区分「当前工程卡」与「最近打开的一行」——两者的
   * 「打开素材」语义不同（前者已经在打开，只能是继续核对 / 前往转写）。
   */
  let ctxMenu = $state<{ x: number; y: number; item: Recent; isCurrent: boolean } | null>(
    null,
  );
  /**
   * 取图失败的缩略图 URL（按完整 URL 记）。
   *
   * 旧实现是 `onerror={(e) => e.currentTarget.remove()}`：首次没有封面时后端 404，
   * `<img>` 节点被直接从 DOM 抹掉；而 `App.svelte` 对 ImportView 做了 Keep-Alive
   * （只切 `view-hidden` 不卸载），于是用户去核对台选好封面再切回来，小框里的
   * `<img>` 早就没了，永远补不回来。现在只记一个标记，URL 变了（版本号变了）
   * 就自动重试。
   */
  let failedThumbs = $state<Record<string, true>>({});

  /** 字幕默认导出目录：设置页可改；旧配置没有 export_dir 时退回 output_dir。 */
  const exportDir = $derived(app.config?.export_dir || app.settings?.export_dir || app.config?.output_dir || '');

  /**
   * 缩略图必须等握手完成再挂载。
   * `<img>` 的 URL 里带 `?token=`；内核还没 ready 时 TOKEN 是空串，请求必然 401。
   */
  const thumbsReady = $derived(app.connected);

  /**
   * P1-1（2026-12 前端优化）：「最近打开」**不重复说当前已打开的工程**。
   *
   * 旧界面上「当前工程」卡与「最近打开 #1」是同一文件、同一缩略图、同一时刻 ——
   * 同一件事说两遍。现在按 path 比对剔掉它。
   *
   * **但列表不能因此空掉**：如果剔完一条不剩（用户只开过这一部片），
   * 就把当前工程这一行**留着并标「当前」** —— 列表空着比重复更让人困惑
   * （会以为历史记录丢了）。
   */
  const currentPath = $derived(String(app.media?.path ?? ''));
  const withoutCurrent = $derived(excludeCurrentProject(recents, currentPath));
  const onlyCurrentLeft = $derived(!withoutCurrent.length && recents.length > 0);
  const visibleRecents = $derived(onlyCurrentLeft ? recents.slice(0, 1) : withoutCurrent);
  const hasTranslation = $derived(Object.keys(app.translations).length > 0);

  /**
   * P1-3：列表视图与画廊视图**共用一份派生结果**。
   *
   * 旧代码两处各算一遍 `{@const specs}` / `progressText` / `bm` / `missing`，
   * 改一处忘一处是必然的。现在按 path 建一张表，模板只读。
   */
  const recentMetaByPath = $derived.by(() => {
    const map = new Map<
      string,
      ReturnType<typeof recentRowMeta>
    >();
    for (const r of visibleRecents) {
      map.set(
        r.path,
        recentRowMeta(r, recentStatus[r.path], bookmarkForPath(r.path)),
      );
    }
    return map;
  });

  function persistRecents(next: Recent[]) {
    recents = next;
    try {
      localStorage.setItem('kikusub.recent', JSON.stringify(next));
    } catch {
      /* 隐私模式 / 存储满：界面状态保留在内存里即可 */
    }
  }

  function setRecentView(next: RecentView) {
    if (recentView === next) return;
    recentView = next;
    try {
      localStorage.setItem('kikusub.recent.view', next);
    } catch {
      /* 同上：记不住偏好不影响使用 */
    }
  }

  $effect(() => {
    try {
      const raw = JSON.parse(localStorage.getItem('kikusub.recent') || '[]');
      recents = Array.isArray(raw) ? raw.filter((r) => r && typeof r.path === 'string') : [];
      const saved = localStorage.getItem('kikusub.recent.view');
      if (saved === 'grid' || saved === 'list') recentView = saved;
    } catch {
      recents = [];
    }
  });

  // 媒体变化时记一笔「最近打开」
  $effect(() => {
    const m = app.media;
    if (!m) return;
    const entry: Recent = {
      path: m.path,
      name: m.name,
      size: m.size,
      duration: m.duration,
      at: Date.now(),
    };
    const prev = untrack(() => recents);
    persistRecents([entry, ...prev.filter((r) => r.path !== m.path)].slice(0, MAX_RECENTS));
  });

  // 连接就绪、列表变化、切回导入页或当前工程换了监看画面时，重探一次
  // 各影片的草稿/译文进度、文件存在性与封面图版本。
  $effect(() => {
    const connected = app.connected;
    const paths = recents.map((r) => r.path);
    // 依赖锚点：`stamp` 一变（从核对台切回来 / 刚给当前工程换过封面图）就重探。
    // 纯音频的封面绑定不在 `recents` 里，只靠 paths 变化是看不到的。
    const stamp = `${app.view}|${app.media?.proxy_version ?? ''}`;
    if (!connected || !paths.length) return;
    void stamp;
    let cancelled = false;
    void api
      .getRecentStatus(paths)
      .then((res) => {
        if (cancelled) return;
        recentStatus = res.items ?? {};
        // 每次状态刷新都把「取图失败」的标记清掉：缩略图 URL 带版本号，换了封面
        // 就是新 URL；但**没有封面 → 有封面 → 又没有封面**这类来回会让旧 URL 的
        // 404 标记一直挂在那儿（Keep-Alive 下 DOM 不重建，图就永远不回来）。
        // 代价只是真 404 的图会再请求一次，换来「状态一变就一定重试」。
        failedThumbs = {};
      })
      .catch(() => {
        /* 探测失败不影响打开 */
      });
    return () => {
      cancelled = true;
    };
  });

  /** 重新定位已移动/重命名的媒体并迁移草稿、译文与边车进度。 */
  async function relink(oldPath: string) {
    if (relinkingPath) return;
    const newPath = await window.kikusub.pickMedia();
    if (!newPath) return;
    relinkingPath = oldPath;
    try {
      const res = await api.relinkMedia(oldPath, newPath);
      migrateLocalMediaState(oldPath, res.new_path);
      persistRecents(relinkRecentEntries(untrack(() => recents), oldPath, res.new_path));
      toast(
        res.migrated.length
          ? `已重新关联媒体并迁移 ${res.migrated.length} 项进度`
          : '已更新媒体路径',
      );
      await openMedia(res.new_path);
    } catch (err) {
      toast(`重新关联失败：${(err as Error).message}`, 'error');
    } finally {
      relinkingPath = '';
    }
  }

  /** 单条删除最近打开记录；不影响磁盘上的视频与字幕。 */
  function removeRecent(path: string) {
    const prev = untrack(() => recents);
    const item = prev.find((r) => r.path === path);
    persistRecents(prev.filter((r) => r.path !== path));
    toast(item ? `已从最近打开中移除「${item.name}」` : '已从最近打开中移除');
  }

  function openExportFolder() {
    if (!exportDir) {
      toast('还没有可用的导出文件夹，请先到设置里选择', 'warn');
      return;
    }
    void window.kikusub.openPath(exportDir);
  }

  /** 原生对话框直接落在导出文件夹，用户挑一个上次转写的 SRT/VTT 就进核对台。 */
  async function importFromExport() {
    if (!exportDir) {
      toast('还没有可用的导出文件夹，请先到设置里选择', 'warn');
      return;
    }
    const file = await window.kikusub.pickSubtitle(exportDir);
    if (file) await openSubtitle(file);
  }

  async function importWithPolicy(file: string) {
    if (/\.(srt|vtt|ass)$/i.test(file)) {
      await openMedia(file);
      return;
    }
    if (mediaImportMode === 'copy') {
      try {
        const info = await importMediaWithMode(file, 'copy');
        await openMedia(info.path);
      } catch (err) {
        toast(`拷贝入库失败：${(err as Error).message}`, 'error');
      }
      return;
    }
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
      } catch {
        /* 忽略保存失败，仍继续本次导入 */
      }
    }
    if (mode === 'copy') {
      try {
        const info = await importMediaWithMode(target.path, 'copy');
        await openMedia(info.path);
      } catch (err) {
        toast(`拷贝入库失败：${(err as Error).message}`, 'error');
      }
      return;
    }
    await openMedia(target.path);
  }

  async function consolidate(path: string, isCurrent: boolean) {
    try {
      const res = await consolidateMedia(path);
      migrateLocalMediaState(path, res.new_path);
      persistRecents(relinkRecentEntries(untrack(() => recents), path, res.new_path));
      toast(
        res.migrated.length
          ? `已拷贝到资源库并迁移 ${res.migrated.length} 项进度`
          : '已拷贝原片到资源库',
      );
      if (isCurrent) await openMedia(res.new_path);
    } catch (err) {
      toast(`拷贝入库失败：${(err as Error).message}`, 'error');
    }
  }

  async function pick() {
    const file = await window.kikusub.pickMedia();
    if (!file) return;
    if (app.lastSessionOffline && !app.media) await relinkOfflineSession(file);
    else await importWithPolicy(file);
  }

  function when(at: number) {
    const d = new Date(at);
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    if (sameDay) return `今天 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
  }

  function coverUrl(r: Recent) {
    return mediaThumbUrl(r.path, thumbVersion(r.size, recentStatus[r.path]));
  }

  /** 当前工程小框的缩略图：核对台一换封面，`proxy_version` 变，这里零延迟跟着变。 */
  const activeThumbSrc = $derived(
    app.media ? mediaThumbUrl(app.media.path, activeThumbVersion(app.media)) : '',
  );

  /** 缩略图取不到时只记标记，不清 DOM —— URL 换版本后会自动重试。 */
  function markThumbFailed(src: string) {
    failedThumbs[src] = true;
  }

  function thumbIcon(name: string) {
    const ext = (name.split('.').pop() || '').toLowerCase();
    if (['wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff', 'aif'].includes(ext)) {
      return 'wave';
    }
    if (['srt', 'vtt', 'txt'].includes(ext)) return 'doc';
    return 'film';
  }

  function openRecentMenu(e: MouseEvent, item: Recent) {
    e.preventDefault();
    e.stopPropagation();
    ctxMenu = { ...clampMenuPoint(e.clientX, e.clientY, { width: innerWidth, height: innerHeight }, {
      width: CTX_MENU_W,
      height: importMenuHeight(menuItemsFor(item, false)),
    }), item, isCurrent: false };
  }

  /** 当前工程卡与「最近打开」共用同一个菜单，只是动作语义不同。 */
  function openCurrentMenu(e: MouseEvent) {
    const media = app.media;
    if (!media) return;
    e.preventDefault();
    e.stopPropagation();
    const item: Recent = {
      path: media.path,
      name: media.name,
      size: media.size,
      duration: media.duration,
      at: Date.now(),
    };
    ctxMenu = { ...clampMenuPoint(e.clientX, e.clientY, { width: innerWidth, height: innerHeight }, {
      width: CTX_MENU_W,
      height: importMenuHeight(menuItemsFor(item, true)),
    }), item, isCurrent: true };
  }

  const CTX_MENU_W = 228;

  /** 某个媒体行该有哪些菜单项（纯函数在 `lib/recentProjects.ts`，这里只喂状态）。 */
  function menuItemsFor(item: Recent, isCurrent: boolean): ImportMenuItem[] {
    const status = recentStatus[item.path];
    return buildImportContextMenu({
      isCurrent,
      // 当前工程的媒体文件刚打开过，`exists` 缺省按「在」处理。
      missing: status ? status.exists === false : false,
      inRecents: recents.some((r) => r.path === item.path),
      // 2026-12-14 P7：非当前项也要按真实类型判定。旧实现硬编码 `false`，同专辑的
      // TRACK2..5 在「最近打开」里连「设置封面图」都没有——那些卡片只能永远空白。
      isAudioOnly: isCurrent
        ? Boolean(app.media && !app.media.has_video)
        : (status?.is_audio ?? thumbIcon(item.name) === 'wave'),
      siblingCount: siblingAudioCount(item.path),
      managed: isCurrent ? Boolean((app.media as any)?.managed) : status?.managed,
    });
  }

  /** 同目录还有几条音频（只用已知的「最近打开」+ 当前工程估算，精确集合交给后端）。 */
  function siblingAudioCount(path: string): number {
    const known = [
      ...recents.map((r) => r.path),
      ...(app.media?.path ? [app.media.path] : []),
    ];
    return audioSiblings(path, known).length;
  }

  function ctxAction(action: ImportMenuItem['action'], item: Recent) {
    // `ctxMenu` 下面立刻被清空：当前项的语义要先取出来。
    const isCurrent = ctxMenu?.isCurrent ?? false;
    ctxMenu = null;
    switch (action) {
      case 'open-media':
        void openMedia(item.path);
        return;
      case 'resume-review':
        setView('review');
        return;
      case 'goto-transcribe':
        setView('transcribe');
        return;
      case 'relink':
        void relink(item.path);
        return;
      case 'reveal':
        void window.kikusub.revealInFinder(item.path);
        return;
      case 'copy-path':
        void ctxCopyPath(item);
        return;
      case 'set-cover':
        void setCoverFor(item, isCurrent);
        return;
      case 'apply-cover-siblings':
        void applyCoverToSiblings(item);
        return;
      case 'consolidate':
        void consolidate(item.path, isCurrent);
        return;
      case 'remove-recent':
        removeRecent(item.path);
        return;
    }
  }

  /**
   * 给某一行设封面。
   *
   * - 当前工程：走老链路 `switchMonitorVideo('image')`（会同时刷新 `app.media`，
   *   核对台画面立刻跟着变）；
   * - 「最近打开」的音频项：**没有打开过工程**，只能走 `POST /api/media/cover`
   *   直接写指针，然后重探 `recent-status` 让缩略图换版本号。
   */
  async function setCoverFor(item: Recent, isCurrent: boolean) {
    if (isCurrent) {
      await switchMonitorVideo('image');
      return;
    }
    const picked = await window.kikusub.pickMedia({ purpose: 'image' });
    if (!picked) return;
    await bindCover([item.path], picked, false);
  }

  /** 把这一项**已绑定的封面**应用到同目录其它音频（同专辑多轨）。 */
  async function applyCoverToSiblings(item: Recent) {
    const existing = recentStatus[item.path]?.cover_path || '';
    let cover = existing;
    if (!cover) {
      // 还没挂封面：先让用户选一张，再一次性铺给同目录所有音频。
      const picked = await window.kikusub.pickMedia({ purpose: 'image' });
      if (!picked) return;
      cover = picked;
    }
    await bindCover([item.path], cover, true);
  }

  /** 批量写封面指针 → 重探状态（缩略图靠 `cover_version` 换 URL）。 */
  async function bindCover(paths: string[], coverPath: string, includeSiblings: boolean) {
    try {
      const res = await api.bindMediaCover({
        paths,
        cover_path: coverPath,
        fit: 'cover',
        include_siblings: includeSiblings,
      });
      await refreshRecentStatus();
      const count = res.written?.length ?? 0;
      if (count === 0) {
        toast('封面没能写入，检查图片格式或文件权限', 'warn');
        return;
      }
      toast(
        count > 1 ? `已给 ${count} 条音频设为同一张封面` : '已设置封面图',
        'info',
      );
    } catch (err) {
      toast(`设置封面失败：${(err as Error).message}`, 'error');
    }
  }

  /** 单独重探一次（绑完封面后立刻要新版本号，不能等下一次 effect）。 */
  async function refreshRecentStatus() {
    const paths = recents.map((r) => r.path);
    if (!paths.length) return;
    try {
      const res = await api.getRecentStatus(paths);
      recentStatus = res.items ?? {};
      failedThumbs = {};
    } catch {
      /* 探测失败不影响已写入的指针 */
    }
  }

  async function ctxCopyPath(item: Recent) {
    try {
      await navigator.clipboard.writeText(item.path);
      toast('已复制文件路径', 'info');
    } catch {
      toast('复制路径失败', 'error');
    }
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key === 'Escape' && ctxMenu) ctxMenu = null;
  }}
/>

<div class="import-pane" class:is-empty={!recents.length} onscroll={() => { if (ctxMenu) ctxMenu = null; }}>
  <div class="import-col">
    <PageHeader
      title="导入素材"
      subtitle={importSubtitle}
    >
      {#if exportDir}
        <MacButton
          variant="secondary"
          size="md"
          onclick={openExportFolder}
          title="在访达中打开导出目录"
        >
          <Icon name="folder" size={12} />导出目录
        </MacButton>
        <MacButton
          variant="secondary"
          size="md"
          onclick={importFromExport}
          title="导入 SRT/VTT/ASS，自动拆分双语"
        >
          <Icon name="doc" size={12} />导入原文
        </MacButton>
      {/if}
      {#if visibleRecents.length}
        <MacButton
          variant="primary"
          size="md"
          onclick={pick}
          title="打开视频、音频或字幕（⌘O）"
        >
          <Icon name="plus" size={12} />打开文件 <kbd class="kbd-hint">⌘O</kbd>
        </MacButton>
      {/if}
    </PageHeader>

    <OfflineSessionCard />

    {#if app.media}
      <InsetGroup title="当前工程">
        <!--
          D1（2026-12-13）：当前工程卡也要能右键。P1-1 把当前工程从「最近打开」
          里剔掉之后，用户在这里右键「在访达中显示 / 复制路径」的入口整个消失了。
        -->
        <div class="active-row" oncontextmenu={openCurrentMenu}>
          <span class="ri">
            <Icon name={thumbIcon(app.media.name)} size={14} />
            {#if thumbsReady && activeThumbSrc && !failedThumbs[activeThumbSrc]}
              <img
                class="ri-img"
                src={activeThumbSrc}
                alt=""
                decoding="async"
                draggable="false"
                onerror={() => markThumbFailed(activeThumbSrc)}
              />
            {/if}
          </span>
          <div class="active-info">
            <div class="active-name" title={app.media.path}>{app.media.name}</div>
            <div class="active-meta">
              <span>{formatBytes(app.media.size)}</span>
              <span aria-hidden="true">·</span>
              <span>{formatDuration(app.media.duration)}</span>
              <span aria-hidden="true">·</span>
              <span>{app.cues.length} 条{hasTranslation ? '（含译文）' : ''}</span>
            </div>
          </div>
          <div class="active-ops">
            <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
              转写
            </MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => setView('review')}>
              继续核对
            </MacButton>
          </div>
        </div>
      </InsetGroup>
    {/if}

    <section class="library-sec" aria-label="最近打开媒体库">
      {#if recents.length}
        <div class="library-head">
          <div class="library-title-wrap">
            <h2 class="library-title">最近打开</h2>
            <span class="library-count">{recents.length}</span>
          </div>
          <SegmentedControl
            options={VIEW_OPTIONS}
            value={recentView}
            size="sm"
            ariaLabel="最近打开的显示方式"
            onchange={(v) => setRecentView(v as RecentView)}
          />
        </div>
      {/if}

      {#if !recents.length}
        <div class="page-empty-wrap">
          <EmptyState
            icon="film"
            title="还没有最近打开的素材"
            text="支持常见视频、音频与字幕格式，也可以直接拖入窗口。"
          >
            {#snippet actions()}
              <MacButton variant="primary" size="md" onclick={pick}>
                <Icon name="plus" size={12} />打开文件 <kbd class="kbd-hint">⌘O</kbd>
              </MacButton>
            {/snippet}
          </EmptyState>
        </div>
      {:else if !visibleRecents.length}
        <!--
          P1-1：有历史记录，但它们全是当前这一个工程（已被过滤掉）。
          这时显示一句「没有其他工程」，而不是留一片空白让人以为列表坏了。
        -->
        <div class="page-empty-wrap">
          <EmptyState
            icon="film"
            title="没有其他工程"
            text="当前打开的就是最近用的那一个；换一部片或导入另一份字幕试试。"
          >
            {#snippet actions()}
              <MacButton variant="primary" size="md" onclick={pick}>
                <Icon name="plus" size={12} />打开文件
              </MacButton>
            {/snippet}
          </EmptyState>
        </div>
      {:else if recentView === 'list'}
        <div class="recent-card">
          {#each visibleRecents as r (r.path)}
            {@const meta = recentMetaByPath.get(r.path)}
            {@const specs = meta?.specs ?? []}
            {@const progressText = meta?.progressText ?? ''}
            {@const bm = meta?.bookmark ?? null}
            {@const missing = meta?.missing === true}
            <div
              class="recent-row"
              class:is-current={r.path === currentPath}
              oncontextmenu={(e) => openRecentMenu(e, r)}
            >
              <button class="recent-main" onclick={() => openMedia(r.path)} title={r.path}>
                <span class="ri">
                  <Icon name={thumbIcon(r.name)} size={13} />
                  {#if thumbsReady && !failedThumbs[coverUrl(r)]}
                    <img
                      class="ri-img"
                      src={coverUrl(r)}
                      alt=""
                      decoding="async"
                      draggable="false"
                      onerror={() => markThumbFailed(coverUrl(r))}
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
                <span class="rt">{when(r.at)}</span>
              </button>
              {#if missing}
                <div class="relink-wrap">
                  <MacButton
                    variant="secondary"
                    size="sm"
                    disabled={relinkingPath === r.path}
                    onclick={() => void relink(r.path)}
                    title="重新定位已移动的文件以保留进度"
                  >
                    重新关联
                  </MacButton>
                </div>
              {/if}
              <button
                class="recent-reveal"
                onclick={() => void window.kikusub.revealInFinder(r.path)}
                title="在访达中显示"
                aria-label={`在访达中显示 ${r.name}`}
              >
                <Icon name="folder" size={12} />
              </button>
              <button
                class="recent-del"
                onclick={() => removeRecent(r.path)}
                title="从最近打开中移除（不删除文件）"
                aria-label={`从最近打开中移除 ${r.name}`}
              >
                <Icon name="trash" size={12} />
              </button>
            </div>
          {/each}
        </div>
      {:else}
        <div class="gallery">
          {#each visibleRecents as r, index (r.path)}
            {@const meta = recentMetaByPath.get(r.path)}
            {@const progressText = meta?.progressText ?? ''}
            {@const bm = meta?.bookmark ?? null}
            {@const missing = meta?.missing === true}
            <div
              class="gcard"
              class:is-current={r.path === currentPath}
              style={`--i:${index}`}
              oncontextmenu={(e) => openRecentMenu(e, r)}
            >
              <button class="gcard-main" onclick={() => openMedia(r.path)} title={r.path}>
                <span class="cover">
                  <span class="cover-fb"><Icon name={thumbIcon(r.name)} size={22} /></span>
                  {#if thumbsReady && !failedThumbs[coverUrl(r)]}
                    <img
                      class="cover-img"
                      src={coverUrl(r)}
                      alt=""
                      decoding="async"
                      draggable="false"
                      onerror={() => markThumbFailed(coverUrl(r))}
                    />
                  {/if}
                  <span class="cover-play" aria-hidden="true"><Icon name="play" size={15} /></span>
                  {#if r.duration > 0}
                    <span class="cover-dur">{formatDuration(r.duration)}</span>
                  {/if}
                  {#if bm?.progress != null}
                    <span class="cover-prog" aria-hidden="true">
                      <i style="width:{Math.round(bm.progress * 100)}%"></i>
                    </span>
                  {/if}
                </span>
                <span class="gcard-body">
                  <span class="gcard-name-row">
                    <span class="gcard-name">{r.name}</span>
                    {#if r.path === currentPath}
                      <span class="rn-current">当前</span>
                    {/if}
                  </span>
                  <span class="gcard-meta">
                    {formatBytes(r.size)} · {when(r.at)}{progressText ? ` · ${progressText}` : ''}
                  </span>
                  {#if bm}
                    <span class="gcard-resume" title={bm.title}>
                      <Icon name="pencil" size={9} />
                      <span>{bm.label}{bm.time ? ` · ${bm.time}` : ''}</span>
                    </span>
                  {/if}
                </span>
              </button>
              {#if missing}
                <div class="gcard-foot">
                  <MacButton
                    variant="secondary"
                    size="sm"
                    disabled={relinkingPath === r.path}
                    onclick={() => void relink(r.path)}
                    title="重新定位已移动的文件以保留进度"
                  >
                    重新关联
                  </MacButton>
                </div>
              {/if}
              <button
                class="gcard-del"
                onclick={() => removeRecent(r.path)}
                title="从最近打开中移除（不删除文件）"
                aria-label={`从最近打开中移除 ${r.name}`}
              >
                <Icon name="trash" size={12} />
              </button>
            </div>
          {/each}
        </div>
      {/if}
    </section>

    {#if ctxMenu}
      {@const item = ctxMenu.item}
      {@const isCurrent = ctxMenu.isCurrent}
      {@const items = menuItemsFor(item, isCurrent)}
      <button
        class="ctx-backdrop"
        use:portal
        aria-label="关闭菜单"
        onclick={() => (ctxMenu = null)}
        oncontextmenu={(e) => {
          e.preventDefault();
          ctxMenu = null;
        }}
      ></button>
      <div
        class="ctx-menu"
        use:portal
        style="left:{ctxMenu.x}px;top:{ctxMenu.y}px"
        role="menu"
        aria-label={isCurrent ? '当前工程操作' : '媒体文件操作'}
      >
        <div class="ctx-head" title={item.path}>
          <span class="ctx-title">{item.name}</span>
          {#if isCurrent}
            <span class="ctx-badge">当前</span>
          {/if}
        </div>
        {#each items as entry (entry.action)}
          {#if entry.sep}
            <div class="ctx-sep" role="separator"></div>
          {/if}
          <button
            class="ctx-item"
            class:danger={entry.danger === true}
            role="menuitem"
            disabled={entry.disabled === true}
            onclick={() => ctxAction(entry.action, item)}
          >
            <Icon name={entry.icon} size={13} />
            <span class="ctx-label">{entry.label}</span>
            {#if entry.hint}
              <span class="ctx-hint">{entry.hint}</span>
            {/if}
          </button>
        {/each}
      </div>
    {/if}

    <ImportModeDialog
      open={Boolean(pendingImport)}
      fileName={pendingImport?.name ?? ''}
      onchoose={(mode, remember) => void handleImportChoice(mode, remember)}
      oncancel={() => {
        pendingImport = null;
      }}
    />
  </div>
</div>

<style>
  .import-pane {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-6) var(--sp-8) var(--sp-10);
    display: grid;
    grid-template-columns: minmax(0, 820px);
    justify-content: center;
    align-content: start;
    background: var(--canvas);
  }
  .import-pane.is-empty {
    align-content: stretch;
  }

  .import-col {
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
    min-width: 0;
  }
  .import-pane.is-empty .import-col {
    min-height: 100%;
  }
  .page-empty-wrap {
    flex: 1;
    min-height: 0;
    display: flex;
  }
  .import-col :global(.page-head) {
    margin-bottom: 0;
  }

  .kbd-hint {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: color-mix(in srgb, var(--on-accent) 18%, transparent);
    color: inherit;
    line-height: 1.3;
  }

  /* 当前工程卡片 */
  .active-row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    min-width: 0;
  }
  .active-info {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .active-name {
    font-size: var(--fs-body);
    font-weight: 550;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .active-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .active-ops {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }

  /* 最近打开媒体库 */
  .library-sec {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .library-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 0 var(--sp-1);
  }
  .library-title-wrap {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .library-title {
    margin: 0;
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .library-count {
    font-family: var(--font-mono);
    font-size: 11px;
    font-variant-numeric: tabular-nums;
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-3);
  }


  /* 列表视图（--surface 圆角卡片） */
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
    background: var(--well);
    box-shadow: inset 0 0 0 0.5px var(--line-2);
    display: grid;
    place-items: center;
    color: var(--ink-3);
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
  .ri-prog,
  .cover-prog {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 2.5px;
    background: var(--media-scrim-soft);
    pointer-events: none;
  }
  .ri-prog i,
  .cover-prog i {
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
  .rb.missing {
    color: var(--danger);
  }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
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

  /* ---------- 画廊（图标视图）---------- */
  .gallery {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-4);
  }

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
    backdrop-filter: blur(2px);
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
    font-size: 12.5px;
    font-weight: 500;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .gcard-meta {
    font-size: 11px;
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
    font-size: 11px;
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

  @media (max-width: 720px) {
    .import-pane {
      padding-left: var(--sp-6);
      padding-right: var(--sp-6);
    }
    .gallery {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  /* 右键菜单 */
  .ctx-backdrop {
    position: fixed;
    inset: 0;
    z-index: 70;
    border: 0;
    padding: 0;
    margin: 0;
    background: transparent;
    cursor: default;
  }
  .ctx-menu {
    position: fixed;
    z-index: 71;
    width: 228px;
    padding: var(--sp-1);
    border-radius: var(--rad-sheet);
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
  }
  .ctx-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2) 5px;
    margin-bottom: var(--sp-1);
    border-bottom: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    min-width: 0;
  }
  .ctx-title {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* 「当前」徽标：菜单头部一眼看出这一行是正在打开的工程。 */
  .ctx-badge {
    flex: 0 0 auto;
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
    color: var(--accent);
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .ctx-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    cursor: default;
    text-align: left;
  }
  .ctx-item:hover:not(:disabled) {
    background: var(--accent);
    color: var(--on-accent);
  }
  .ctx-item:disabled {
    opacity: 0.45;
  }
  .ctx-item.danger {
    color: var(--danger);
  }
  .ctx-item.danger:hover:not(:disabled) {
    background: var(--danger);
    color: var(--on-accent);
  }
  .ctx-label {
    flex: 0 0 auto;
    font-size: 12.5px;
    white-space: nowrap;
  }
  .ctx-hint {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    text-align: right;
  }
  .ctx-item:hover:not(:disabled) .ctx-hint {
    color: var(--on-accent);
    opacity: 0.78;
  }
  .ctx-sep {
    height: 0.5px;
    margin: var(--sp-1) 6px;
    background: var(--line-2);
  }
</style>
