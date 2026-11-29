<script lang="ts">
  import { untrack } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import { app, openMedia, openSubtitle, toast } from '../lib/store.svelte';
  import { api, mediaThumbUrl } from '../lib/api';
  import { portal } from '../lib/portal';
  import { formatBytes, formatDuration } from '../lib/time';
  import { bookmarkForPath } from '../lib/reviewBookmark.svelte';
  import {
    MAX_RECENTS,
    migrateLocalMediaState,
    recentAssetSpecs,
    recentBookmarkSummary,
    relinkRecentEntries,
    type RecentItem,
    type RecentStatusItem,
  } from '../lib/recentProjects';

  type Recent = RecentItem;
  type RecentView = 'list' | 'grid';

  let recents = $state<Recent[]>([]);
  /** 「最近打开」的呈现方式：列表（信息密度高）或图标（封面画廊）。 */
  let recentView = $state<RecentView>('list');
  let recentStatus = $state<Record<string, RecentStatusItem>>({});
  let relinkingPath = $state('');
  let ctxMenu = $state<{ x: number; y: number; item: Recent } | null>(null);

  /** 字幕默认导出目录：设置页可改；旧配置没有 export_dir 时退回 output_dir。 */
  const exportDir = $derived(app.config?.export_dir || app.settings?.export_dir || app.config?.output_dir || '');

  /**
   * 缩略图必须等握手完成再挂载。
   *
   * `<img>` 的 URL 里带 `?token=`；内核还没 ready 时 TOKEN 是空串，请求必然 401，
   * 而 onerror 会把这张图摘掉——冷启动时「最近打开」就只能看到胶片图标。
   * 等 `app.connected` 变 true 再挂 `<img>`，一次就成功。
   */
  const thumbsReady = $derived(app.connected);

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
    // 读 recents 必须 unrack：否则「读一下再写回」会让 effect 自己触发自己，
    // 表现为 Svelte 的 effect_update_depth_exceeded，整个界面白屏。
    const prev = untrack(() => recents);
    persistRecents([entry, ...prev.filter((r) => r.path !== m.path)].slice(0, MAX_RECENTS));
  });

  // 连接就绪或列表变化时探测各部影片的草稿/译文进度与文件存在性
  $effect(() => {
    const connected = app.connected;
    const paths = recents.map((r) => r.path);
    if (!connected || !paths.length) return;
    let cancelled = false;
    void api
      .getRecentStatus(paths)
      .then((res) => {
        if (!cancelled) recentStatus = res.items ?? {};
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

  async function pick() {
    const file = await window.kikusub.pickMedia();
    if (file) await openMedia(file);
  }

  function when(at: number) {
    const d = new Date(at);
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    if (sameDay) return `今天 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
  }

  /** 画廊封面请求更大尺寸的缩略图：卡片约 220px 宽，2x 屏需要 ~440px。 */
  function coverUrl(r: Recent) {
    return mediaThumbUrl(r.path, String(r.size));
  }

  /** 音频没有画面可截，缩略图会 404；用波形图标而不是胶片，避免看起来像「加载失败」。 */
  function thumbIcon(name: string) {
    const ext = (name.split('.').pop() || '').toLowerCase();
    if (['wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff'].includes(ext)) {
      return 'wave';
    }
    if (['srt', 'vtt', 'txt'].includes(ext)) return 'doc';
    return 'film';
  }

  function openRecentMenu(e: MouseEvent, item: Recent) {
    e.preventDefault();
    e.stopPropagation();
    const menuW = 228;
    const menuH = 184;
    const x = Math.max(8, Math.min(e.clientX, window.innerWidth - menuW - 8));
    const y = Math.max(8, Math.min(e.clientY, window.innerHeight - menuH - 8));
    ctxMenu = { x, y, item };
  }

  function ctxOpenMedia(item: Recent) {
    ctxMenu = null;
    void openMedia(item.path);
  }

  function ctxRevealInFinder(item: Recent) {
    ctxMenu = null;
    void window.kikusub.revealInFinder(item.path);
  }

  function ctxRelink(item: Recent) {
    ctxMenu = null;
    void relink(item.path);
  }

  async function ctxCopyPath(item: Recent) {
    ctxMenu = null;
    try {
      await navigator.clipboard.writeText(item.path);
      toast('已复制文件路径', 'info');
    } catch {
      toast('复制路径失败', 'error');
    }
  }

  function ctxRemove(item: Recent) {
    ctxMenu = null;
    removeRecent(item.path);
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key === 'Escape' && ctxMenu) ctxMenu = null;
  }}
/>

<div class="pane" onscroll={() => { if (ctxMenu) ctxMenu = null; }}>
  <PageHeader
    title="导入素材"
    subtitle="把视频拖进窗口，或按 ⌘O 选择文件。导入不会复制文件——只记录路径。"
  />

  <!-- 本页的主视觉：一块大虚线拖放区。无论当前有没有打开的工程，形态都不变——
       导入页的心智是「拖入新片源或字幕」；要接着干上一部，点下面的最近打开或去核对台即可。 -->
  <button class="dropzone" onclick={pick} title="拖入视频或字幕，或打开选择文件（⌘O）">
    <span class="dz-ico"><Icon name="tray" size={20} /></span>
    <span class="dz-title">拖入视频或字幕</span>
    <span class="dz-sub">
      <code>.mkv</code> <code>.mp4</code> <code>.mov</code> <code>.srt</code> <code>.vtt</code>
    </span>
  </button>

  <!-- 代理能力说明：它回答「拖进来却放不出来怎么办」，紧跟主视觉下方一行，
       不占卡片、不抢焦点。 -->
  <p class="note" title="Chromium 解不开 MKV / HEVC；高码率 H.264 有时能播但拖动很卡。导入不会自动压制代理。">
    MKV / HEVC 画面出不来时，核对台黑框中央会提示手动压制 480p 监看代理；能正常播放的视频不会自动压。
  </p>

  {#if exportDir}
    <div class="ins-h section-h">导出文件夹</div>
    <div class="export-card">
      <span class="ec-ico"><Icon name="folder" size={15} /></span>
      <span class="ec-main">
        <b>上次转写的字幕在这里</b>
        <span class="ec-path mono" title={exportDir}>{exportDir}</span>
      </span>
      <button class="btn tiny" onclick={openExportFolder} title="在访达中打开导出文件夹">
        打开文件夹
      </button>
      <!-- 次级入口：导入原文是「接着上次的活干」，不是本页主流程（拖入素材才是），
           所以用描边按钮，别和拖入区抢主操作的视觉重心。 -->
      <button class="btn tiny" onclick={importFromExport} title="从导出文件夹选择原文字幕并导入核对台（可选，接着上次的活干）">
        <Icon name="export" size={10} />导入原文
      </button>
    </div>
  {/if}

  {#if recents.length}
    <div class="ins-h section-h">
      <span>最近打开</span>
      <div class="seg compact" role="group" aria-label="最近打开的显示方式">
        <button
          class:on={recentView === 'list'}
          aria-pressed={recentView === 'list'}
          title="列表：一次看清大小、时长与打开时间"
          aria-label="列表视图"
          onclick={() => setRecentView('list')}
        >
          <Icon name="rows" size={13} />
        </button>
        <button
          class:on={recentView === 'grid'}
          aria-pressed={recentView === 'grid'}
          title="图标：封面画廊，找片子更快"
          aria-label="图标视图"
          onclick={() => setRecentView('grid')}
        >
          <Icon name="grid" size={13} />
        </button>
      </div>
    </div>

    {#if recentView === 'list'}
      <div class="recent">
        {#each recents as r (r.path)}
          {@const status = recentStatus[r.path]}
          {@const specs = recentAssetSpecs(status)}
          {@const bm = recentBookmarkSummary(bookmarkForPath(r.path), status?.draft_count)}
          {@const missing = status?.exists === false}
          <div class="recent-row" oncontextmenu={(e) => openRecentMenu(e, r)}>
            <button class="recent-main" onclick={() => openMedia(r.path)} title={r.path}>
              <span class="ri">
                <Icon name={thumbIcon(r.name)} size={13} />
                {#if thumbsReady}
                  <img
                    class="ri-img"
                    src={mediaThumbUrl(r.path, String(r.size))}
                    alt=""
                    loading="lazy"
                    draggable="false"
                    onerror={(e) => e.currentTarget.remove()}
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
                  {#if missing}
                    <span class="rn-missing">文件已移动</span>
                  {/if}
                </span>
                <span class="rm">
                  <span>{formatBytes(r.size)} · {formatDuration(r.duration)}</span>
                  {#if specs.length}
                    <span class="rm-sep">·</span>
                    <span>{specs.join(' · ')}</span>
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
              <button
                class="btn tiny relink-btn"
                disabled={relinkingPath === r.path}
                onclick={() => void relink(r.path)}
                title="媒体文件已移动或重命名，重新选择文件以延续草稿与译文进度"
              >
                重新关联
              </button>
            {/if}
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
        {#each recents as r, index (r.path)}
          {@const status = recentStatus[r.path]}
          {@const specs = recentAssetSpecs(status)}
          {@const bm = recentBookmarkSummary(bookmarkForPath(r.path), status?.draft_count)}
          {@const missing = status?.exists === false}
          <div class="gcard" style={`--i:${index}`} oncontextmenu={(e) => openRecentMenu(e, r)}>
            <button class="gcard-main" onclick={() => openMedia(r.path)} title={r.path}>
              <span class="cover">
                <span class="cover-fb"><Icon name={thumbIcon(r.name)} size={22} /></span>
                {#if thumbsReady}
                  <img
                    class="cover-img"
                    src={coverUrl(r)}
                    alt=""
                    loading="lazy"
                    draggable="false"
                    onerror={(e) => e.currentTarget.remove()}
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
                <span class="gcard-name">{r.name}</span>
                <span class="gcard-meta">
                  {formatBytes(r.size)} · {when(r.at)}{specs.length ? ` · ${specs.slice(0, 2).join(' · ')}` : ''}
                  {#if missing}
                    · <span class="rb missing">文件已移动</span>
                  {/if}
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
                <button
                  class="btn tiny relink-btn"
                  disabled={relinkingPath === r.path}
                  onclick={() => void relink(r.path)}
                  title="媒体文件已移动或重命名，重新选择文件以延续草稿与译文进度"
                >
                  重新关联
                </button>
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
  {/if}

  {#if ctxMenu}
    {@const item = ctxMenu.item}
    {@const missing = recentStatus[item.path]?.exists === false}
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
      aria-label="媒体文件操作"
    >
      <div class="ctx-head" title={item.path}>
        <span class="ctx-title">{item.name}</span>
      </div>
      {#if missing}
        <button class="ctx-item" role="menuitem" onclick={() => ctxRelink(item)}>
          <Icon name="refresh" size={13} />
          <span class="ctx-label">重新关联文件</span>
        </button>
        <button class="ctx-item" role="menuitem" disabled>
          <Icon name="folder" size={13} />
          <span class="ctx-label">在访达中显示</span>
          <span class="ctx-hint">文件已移动</span>
        </button>
      {:else}
        <button class="ctx-item" role="menuitem" onclick={() => ctxOpenMedia(item)}>
          <Icon name="play" size={13} />
          <span class="ctx-label">打开素材</span>
        </button>
        <button class="ctx-item" role="menuitem" onclick={() => ctxRevealInFinder(item)}>
          <Icon name="folder" size={13} />
          <span class="ctx-label">在访达中显示</span>
        </button>
      {/if}
      <button class="ctx-item" role="menuitem" onclick={() => void ctxCopyPath(item)}>
        <Icon name="copy" size={13} />
        <span class="ctx-label">复制文件路径</span>
      </button>
      <div class="ctx-sep" role="separator"></div>
      <button class="ctx-item danger" role="menuitem" onclick={() => ctxRemove(item)}>
        <Icon name="trash" size={13} />
        <span class="ctx-label">从最近打开中移除</span>
        <span class="ctx-hint">不删除文件</span>
      </button>
    </div>
  {/if}

</div>

<style>
  .pane {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-8) var(--sp-10) var(--sp-12);
    display: grid;
    /* 导入页是单栏页面的例外：内容列是 760，比 1040 窄（拖放区不需要满行），
       所以居中之后左右留白更大——这里刻意让它居中，而不是贴左。 */
    grid-template-columns: minmax(0, var(--measure-card));
    justify-content: center;
    align-content: start;
    background: var(--canvas);
  }

  /* 分区标题：拖放区之下的两块辅助信息（导出文件夹 / 最近打开）共用同一条节奏：
     标题 11px 标签 + 下方一条发丝线（在块自己的 border-top 上）。 */
  .section-h {
    margin-top: var(--sp-6);
    padding-bottom: var(--sp-2);
    border-bottom: 0;
  }

  .note {
    font-size: var(--fs-label);
    line-height: 1.7;
    color: var(--text-3);
    margin: var(--sp-3) 0 0;
    max-width: 640px;
  }

  /* 本页的主操作就是这个拖入区，但它是一整块画布而不是按钮：
     给实心填充会压过内容，所以用「描边 + 浅蓝底 + 强调图标」表达焦点。 */
  .dropzone {
    appearance: none;
    display: block;
    width: 100%;
    border: 1.5px dashed var(--accent-line);
    border-radius: var(--rad-panel);
    padding: var(--sp-12) var(--sp-5);
    margin-top: var(--sp-1);
    text-align: center;
    background: transparent;
    color: inherit;
    font: inherit;
    transition: border-color var(--dur) var(--ease), background var(--dur) var(--ease);
  }
  .dropzone:hover {
    border-color: var(--accent-ring);
    background: var(--accent-soft);
  }
  .dz-ico {
    width: 40px;
    height: 40px;
    margin: 0 auto 10px;
    border-radius: 8px;
    background: var(--accent-soft);
    display: grid;
    place-items: center;
    color: var(--accent-text);
  }
  .dz-title {
    display: block;
    font-size: var(--fs-heading);
    font-weight: 600;
    margin-bottom: var(--sp-1);
  }
  .dz-sub {
    display: block;
    font-size: var(--fs-label);
    color: var(--text-3);
  }
  /* 扩展名走 Data 档（DESIGN.md typography.data）：等宽、中性、不做成药丸。 */
  code {
    font-family: var(--font-mono);
    font-size: 12px;
    letter-spacing: 0.01em;
    background: var(--fill);
    padding: 1px var(--sp-1);
    border-radius: var(--rad-control);
  }

  /* 导出文件夹：**一行**读数 + 两个动作，不再是一条灰色长条砖。
     它是「上次转写的字幕在哪」，属于辅助信息；用标题 + 发丝线分区，
     下面这一行直接就落在台面上（透明底），只有图标占一个凹槽。 */
  .export-card {
    display: flex;
    align-items: center;
    gap: 10px;
    border: 0;
    border-top: 1px solid var(--rule);
    border-radius: 0;
    padding: var(--sp-3) 0 0;
    background: transparent;
  }
  .ec-ico {
    width: 28px;
    height: 28px;
    border-radius: 7px;
    background: var(--well);
    display: grid;
    place-items: center;
    color: var(--text-2);
    flex: 0 0 28px;
  }
  .ec-main {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    flex: 1;
  }
  .ec-main b {
    font-size: 12.5px;
    font-weight: 500;
  }
  .ec-path {
    font-size: 12px;
    color: var(--text-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* 最近打开：**行 + 发丝线**，不再是整块灰色容器。
     缩略图占一个 well（那里真的该有底色：它是张封面），行本身落在台面上。 */
  .recent {
    border: 0;
    border-radius: 0;
    background: transparent;
    overflow: hidden;
    border-top: 1px solid var(--rule);
  }
  .recent-row {
    display: flex;
    align-items: stretch;
    border-bottom: 1px solid var(--rule);
  }
  .recent-row:last-child {
    border-bottom: 0;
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
    height: 58px;
    padding: 0 var(--sp-1) 0 var(--sp-3);
    text-align: left;
    cursor: default;
  }
  .recent-del {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--text-3);
    width: 36px;
    flex: 0 0 36px;
    display: grid;
    place-items: center;
    cursor: default;
    border-left: 1px solid transparent;
    opacity: 0.35;
    transition: opacity var(--dur) var(--ease), color var(--dur) var(--ease), background var(--dur) var(--ease);
  }
  .recent-row:hover .recent-del,
  .recent-del:focus-visible {
    opacity: 1;
  }
  .recent-del:hover {
    color: var(--danger);
    background: var(--danger-soft);
    border-left-color: var(--separator-soft);
  }
  .ri {
    position: relative;
    width: 64px;
    height: 36px;
    border-radius: 5px;
    background: var(--fill);
    box-shadow: inset 0 0 0 1px var(--line-2);
    display: grid;
    place-items: center;
    color: var(--text-2);
    flex: 0 0 64px;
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
    height: 2px;
    background: rgba(0, 0, 0, 0.35);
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
    font-size: 13px;
    font-weight: 500;
    color: var(--text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rn-missing {
    flex: 0 0 auto;
    font-size: 10.5px;
    line-height: 15px;
    padding: 0 5px;
    border-radius: 3px;
    background: var(--danger-soft);
    color: var(--danger);
  }
  .rm {
    font-size: 11.5px;
    color: var(--text-3);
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
    border-radius: 5px;
    background: var(--accent-soft);
    border: 1px solid var(--accent-line);
    color: var(--accent-text);
    font-size: 11px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .recent-resume-time {
    font-family: var(--font-mono);
    font-size: 10.5px;
    opacity: 0.85;
  }
  .rb.missing {
    color: var(--danger);
  }
  .relink-btn {
    flex: 0 0 auto;
    align-self: center;
    margin-left: var(--sp-2);
    margin-right: var(--sp-1);
    white-space: nowrap;
  }
  .gcard-foot {
    margin-top: var(--sp-1);
    display: flex;
    justify-content: flex-start;
  }
  .gcard-foot .relink-btn {
    margin-left: 0;
  }
  .rt {
    font-size: 12px;
    color: var(--text-3);
    flex: 0 0 auto;
  }

  /* ---------- 画廊（图标视图）---------- */
  .gallery {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-4) 14px;
  }

  .gcard {
    position: relative;
    min-width: 0;
    animation: card-in 220ms var(--ease) both;
    animation-delay: calc(var(--i, 0) * 26ms);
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
    gap: 7px;
    width: 100%;
    padding: 0;
    text-align: left;
    cursor: default;
  }
  .gcard-main:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 3px;
    border-radius: var(--rad-card);
  }

  .cover {
    position: relative;
    display: block;
    width: 100%;
    aspect-ratio: 16 / 9;
    border-radius: var(--rad-card);
    background: var(--fill);
    overflow: hidden;
  }
  .cover-fb {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--text-3);
  }
  .cover-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    transform: scale(1);
    transition: transform 320ms var(--ease), filter var(--dur) var(--ease);
  }
  .gcard-main:hover .cover-img {
    transform: scale(1.035);
  }
  /* 纯色/黑场封面上「放大」几乎不可见，补一圈与画面无关的轮廓说明整张卡可点。 */
  .gcard-main:hover .cover,
  .gcard-main:focus-visible .cover {
    box-shadow: 0 0 0 1px var(--accent-ring);
  }
  .gcard-main:hover .gcard-name {
    color: var(--text);
  }

  /* 封面上的控件是「压在媒体上的浮层」，黑白半透明在明暗两套主题下都成立。 */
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
    color: #fff;
    /* 压在图上的浮层要同时活在黑场与白场封面上：深色填充保证白字对比，
       浅色描边 + 投影保证在纯黑画面里仍有边界。 */
    background: rgba(0, 0, 0, 0.55);
    border: 1px solid rgba(255, 255, 255, 0.34);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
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
    border-radius: 3px;
    background: rgba(0, 0, 0, 0.55);
    color: #fff;
    font-size: 11px;
    line-height: 1.5;
    font-variant-numeric: tabular-nums;
  }

  .gcard-del {
    position: absolute;
    top: 6px;
    right: 6px;
    width: 24px;
    height: 24px;
    border: 1px solid rgba(255, 255, 255, 0.34);
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: #fff;
    background: rgba(0, 0, 0, 0.58);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
    cursor: default;
    opacity: 0;
    transform: scale(0.92);
    transition: opacity 160ms var(--ease), background var(--dur) var(--ease),
      transform 160ms var(--ease);
  }
  .gcard:hover .gcard-del,
  .gcard-del:focus-visible {
    opacity: 1;
    transform: scale(1);
  }
  .gcard-del:hover {
    background: var(--danger);
  }
  .gcard-del:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 2px;
  }

  .gcard-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .gcard-name {
    font-size: 12.5px;
    /* 与列表视图同色：同一份数据在两种视图里的「重量」应当一致。 */
    color: var(--text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    transition: color var(--dur) var(--ease);
  }
  .gcard-meta {
    font-size: 11.5px;
    color: var(--text-3);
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

  /* 窄窗口（分屏、小尺寸窗口）退成两列，封面仍然比列表缩略图大得多。 */
  @media (max-width: 720px) {
    .pane {
      padding-left: var(--sp-6);
      padding-right: var(--sp-6);
    }
    .gallery {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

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
    border-radius: 6px;
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
  }
  .ctx-head {
    padding: var(--sp-1) var(--sp-2) 5px;
    margin-bottom: var(--sp-1);
    border-bottom: 1px solid var(--line);
    font-size: var(--fs-label);
    color: var(--text-3);
    min-width: 0;
  }
  .ctx-title {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ctx-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--text);
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    cursor: pointer;
    text-align: left;
  }
  .ctx-item:hover:not(:disabled) {
    background: var(--accent);
    color: var(--on-accent);
  }
  .ctx-item:disabled {
    opacity: 0.45;
    cursor: default;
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
    color: var(--text-3);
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
    height: 1px;
    margin: var(--sp-1) 6px;
    background: var(--line);
  }
</style>
