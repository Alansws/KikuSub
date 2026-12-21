<script lang="ts">
  /**
   * 监看画面（`ModalSheet`，宽 460）：把「代理」这一个实现手段，换成用户真正想控制的
   * 「核对台画面上放什么」（2026-12-12 · 问题三 B；2026-12-16 视觉重做）。
   *
   * 两个正交轴：
   * - **画面来源**（本面板的全部内容）：原片 / 480p 缓存代理 / 自选视频 / 封面图 / 纯音频占位；
   * - **解码负担**（「压制 480p 代理」按钮）：只影响卡不卡，不改变画面来源。
   *
   * 视觉遵循 `DESIGN.md` v2.0：`--well` 内凹容器 + `--surface` 浮起选中卡建立层次；
   * 全部令牌取自 `app.css`，零未定义变量；弹窗内卡片动作一律 `secondary`，唯一
   * `primary`「完成」归 `ModalSheet` 的标准 Footer（反模式 #16）。
   *
   * 为什么是 `ModalSheet` 而不是 `PopoverControl`：`⋯` 菜单项点下去菜单立刻关闭，
   * 锚点 DOM 消失，嵌套浮层无处可锚；而 `header.titlebar` 有 `backdrop-filter` 会造
   * 包含块，浮层会被夹进标题栏（与 `FillerCleanSheet` 同一个坑）。
   *
   * 面板不做任何删除判断，也不碰用户的文件：所有动作都只是「写一个指针 JSON」或
   * 「发起一次压制任务」，源文件一个字节都不动。
   */
  import Icon from '../Icon.svelte';
  import { Badge, InlineNotice, MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import { closeMonitorPanel, monitorPanel } from '../../lib/monitorPanel.svelte';
  import {
    clearMonitorOverride,
    revealMonitorFile,
    setMonitorFit,
    switchMonitorVideo,
  } from '../../lib/proxySwitch.svelte';
  import { api, mediaThumbUrl } from '../../lib/api';
  import { activeThumbVersion } from '../../lib/recentProjects';
  import { app, cancelJob, refreshMedia, startProxyJob, toast } from '../../lib/store.svelte';
  import { dockEtaText, dockPercentText } from '../../lib/dockBadge';
  import { formatBytes, tcShort } from '../../lib/time';

  const media = $derived(app.media);

  /** 面板左上角的小方框：挂了封面图就直接显示封面，别再画静态胶片图标。 */
  const headThumb = $derived(
    media && media.monitor_visual === 'image' && media.proxy_version
      ? mediaThumbUrl(media.path, activeThumbVersion(media))
      : '',
  );

  /** 当前来源的「单选值」，与后端 `monitor_kind` / `monitor_visual` 一一对应。 */
  const sourceValue = $derived(
    !media
      ? 'auto'
      : media.monitor_kind === 'external'
        ? media.monitor_visual === 'image'
          ? 'cover'
          : 'custom'
        : 'auto',
  );

  const fitOptions: SegmentOption[] = [
    { value: 'cover', label: '铺满', title: '填满画框，无黑边（可能裁切边缘）' },
    { value: 'contain', label: '适应', title: '完整显示整张图，不裁切（留黑边）' },
  ];

  const proxyBusy = $derived(
    app.jobKind === 'proxy' &&
      (app.job?.status === 'running' ||
        app.job?.status === 'queued' ||
        app.job?.status === 'cancelling'),
  );
  const proxyCancelling = $derived(app.jobKind === 'proxy' && app.job?.status === 'cancelling');
  const proxyPct = $derived(
    Math.max(0, Math.min(100, Number(app.job?.progress_pct ?? app.job?.percent ?? 0) || 0)),
  );
  const proxyEta = $derived.by(() => {
    const value = app.job?.eta_s;
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
  });
  const proxyReadout = $derived(
    `${dockPercentText(proxyPct)} · ${proxyEta !== null ? `剩余 ${dockEtaText(proxyEta)}` : '估算中…'}`,
  );

  /** 纯音频（没有视频轨）：隐藏「压制代理 / 强制原片」，把封面图提到前面。 */
  const audioOnly = $derived(Boolean(media && !media.has_video));
  let applyingSiblings = $state(false);

  async function applyCoverToSiblings() {
    if (!media?.monitor_path || applyingSiblings) return;
    applyingSiblings = true;
    try {
      const res = await api.bindMediaCover({
        paths: [media.path],
        cover_path: media.monitor_path,
        fit: media.monitor_fit ?? 'cover',
        include_siblings: true,
      });
      if ((res.siblings_blocked?.length ?? 0) > 0) {
        toast(
          '文件位于下载/桌面等通用目录，请先归入独立作品子目录后再应用到同目录',
          'warn',
        );
        return;
      }
      const count = res.written?.length ?? 0;
      if (count > 1) {
        toast(`已将此封面应用到同目录共 ${count} 条音频`, 'info');
      } else {
        toast('同目录没有其它音频文件', 'info');
      }
    } catch (err) {
      toast(`应用到同目录失败：${(err as Error).message}`, 'error');
    } finally {
      applyingSiblings = false;
    }
  }

  /** 已压好缓存代理但用户显式固定回原片（自动模式下的「强制使用原片」选中态）。 */
  const forceSelected = $derived(
    sourceValue === 'auto' &&
      Boolean(media?.cached_proxy_ready) &&
      media?.monitor_kind === 'source' &&
      media?.monitor_visual !== 'image',
  );
  const autoSelected = $derived(sourceValue === 'auto' && !forceSelected);

  const autoHint = $derived.by(() => {
    if (audioOnly) return '纯音频没有画面，下面选一张封面图';
    if (media?.cached_proxy_ready) {
      const size = media.cached_proxy_size ? ` · ${formatBytes(media.cached_proxy_size)}` : '';
      return `当前优先使用 480p 代理${size}`;
    }
    if (proxyBusy) return '正在压制 480p 代理，完成后自动切换';
    return '当前回退到原片；压制完成后自动切换';
  });

  /** 顶部媒体卡右侧徽标：当前实际生效的画面来源。 */
  const sourceBadge = $derived.by((): { tone: 'ok' | 'warn' | 'info' | 'neutral'; label: string } => {
    if (!media) return { tone: 'neutral', label: '' };
    if (sourceValue === 'custom') return { tone: 'info', label: '自选视频' };
    if (sourceValue === 'cover') return { tone: 'info', label: '封面图' };
    if (media.monitor_kind === 'proxy') return { tone: 'ok', label: '480p 代理' };
    return { tone: media.needs_proxy ? 'warn' : 'neutral', label: '原始画面' };
  });

  const specText = $derived.by(() => {
    if (!media) return '';
    const parts: string[] = [];
    if (media.video_width && media.video_height) {
      parts.push(`${media.video_width}×${media.video_height}`);
    }
    if (media.video_codec) parts.push(media.video_codec.toUpperCase());
    if (media.duration > 0) parts.push(tcShort(media.duration));
    return parts.join(' · ');
  });

  function fileName(path: string | undefined): string {
    if (!path) return '';
    const parts = path.split(/[\\/]/);
    return parts[parts.length - 1] || path;
  }

  async function pickVideo() {
    await switchMonitorVideo('visual-video');
  }

  async function pickCover() {
    await switchMonitorVideo('image');
  }

  async function pickAuto() {
    await clearMonitorOverride();
  }

  /** 「强制使用原片（跳过代理）」：把指针指回片源本身，自动模式就不会再挑缓存代理。 */
  async function forceSource() {
    if (!media) return;
    app.busy = true;
    try {
      await api.attachProxy(media.id, media.path);
      await refreshMedia();
      toast('已固定使用原片画面');
    } catch (err) {
      toast(`切换失败：${(err as Error).message}`, 'error');
    } finally {
      app.busy = false;
    }
  }
</script>

<ModalSheet
  bind:open={monitorPanel.open}
  title="监看画面"
  subtitle="仅记录路径指针，不改动也不复制原文件"
  width={460}
  onclose={closeMonitorPanel}
>
  {#if !media}
    <p class="ms-empty">还没有导入媒体。</p>
  {:else}
    <div class="ms-body">
      <!-- ① 这是哪部片、现在放的是什么 -->
      <div class="ms-summary">
        <span class="ms-thumb">
          <Icon name="film" size={16} />
          {#if headThumb}
            <img class="ms-thumb-img" src={headThumb} alt="" draggable="false" />
          {/if}
        </span>
        <div class="ms-meta">
          <span class="ms-name" title={media.path}>{media.name}</span>
          <span class="ms-spec">{specText || '元数据尚未就绪'}</span>
        </div>
        <span class="ms-badge">
          <Badge tone={sourceBadge.tone}>{sourceBadge.label}</Badge>
        </span>
      </div>

      <!-- ② 代理状态 / 实时进度 -->
      {#if !audioOnly}
        <div class="ms-proxy">
          {#if proxyBusy}
            <div class="ms-proxy-head">
              <span class="ms-live">
                <i class="ms-pulse" aria-hidden="true"></i>
                正在压制 480p 代理
              </span>
              <span class="ms-readout">{proxyReadout}</span>
              <MacButton
                variant="ghost"
                size="sm"
                disabled={proxyCancelling}
                onclick={() => void cancelJob()}
              >
                {proxyCancelling ? '正在取消…' : '取消'}
              </MacButton>
            </div>
            <div
              class="ms-meter"
              role="progressbar"
              aria-label="代理压制进度"
              aria-valuemin="0"
              aria-valuemax="100"
              aria-valuenow={Math.round(proxyPct)}
            >
              <span class="ms-meter-fill" style:width={`${proxyPct}%`}></span>
            </div>
          {:else if media.cached_proxy_ready}
            <div class="ms-proxy-line">
              <span class="ms-live">
                <i class="ms-dot ok" aria-hidden="true"></i>
                480p 代理已就绪
              </span>
              {#if media.cached_proxy_size}
                <span class="ms-readout">{formatBytes(media.cached_proxy_size)}</span>
              {/if}
            </div>
          {:else}
            <div class="ms-proxy-line">
              <span class="ms-proxy-hint">
                {media.needs_proxy
                  ? '当前片源较重，压制 480p 代理可显著提升拖动流畅度'
                  : '按需生成 480p 轻量化代理'}
              </span>
              <MacButton variant="secondary" size="sm" onclick={() => void startProxyJob()}>
                压制 480p 代理
              </MacButton>
            </div>
          {/if}
        </div>
      {/if}

      <!-- ③ 画面来源（单选） -->
      <div class="ms-sec">
        <span class="ms-group">画面来源</span>
        <div class="ms-list" role="listbox" aria-label="画面来源">
          <div class="ms-opt" role="presentation" class:on={autoSelected}>
            <button
              type="button"
              role="option"
              aria-selected={autoSelected}
              class="ms-pick"
              onclick={() => void pickAuto()}
            >
              <span class="ms-dot" aria-hidden="true"></span>
              <span class="ms-text">
                <span class="ms-t">自动（优先 480p 代理 → 原片）</span>
                <span class="ms-s">{autoHint}</span>
              </span>
            </button>
          </div>

          {#if !audioOnly && media.cached_proxy_ready}
            <div class="ms-opt" role="presentation" class:on={forceSelected}>
              <button
                type="button"
                role="option"
                aria-selected={forceSelected}
                class="ms-pick"
                onclick={() => void forceSource()}
              >
                <span class="ms-dot" aria-hidden="true"></span>
                <span class="ms-text">
                  <span class="ms-t">强制使用原片</span>
                  <span class="ms-s">高码率片源拖动可能掉帧，但画面就是片源本身</span>
                </span>
              </button>
            </div>
          {/if}

          {#if !audioOnly}
            <div class="ms-opt" role="presentation" class:on={sourceValue === 'custom'}>
              <div class="ms-opt-main">
                <button
                  type="button"
                  role="option"
                  aria-selected={sourceValue === 'custom'}
                  class="ms-pick"
                  onclick={() => void pickVideo()}
                >
                  <span class="ms-dot" aria-hidden="true"></span>
                  <span class="ms-text">
                    <span class="ms-t">自选视频</span>
                    <span class="ms-s">
                      {sourceValue === 'custom'
                        ? fileName(media.monitor_path)
                        : '指定任意本地视频作监看画面'}
                    </span>
                  </span>
                </button>
                <MacButton variant="ghost" size="sm" onclick={() => void pickVideo()}>
                  {sourceValue === 'custom' ? '更换…' : '选择…'}
                </MacButton>
              </div>
            </div>
          {/if}

          <div
            class="ms-opt"
            role="presentation"
            class:on={sourceValue === 'cover'}
            class:highlight={monitorPanel.focus === 'cover'}
          >
            <div class="ms-opt-main">
              <button
                type="button"
                role="option"
                aria-selected={sourceValue === 'cover'}
                class="ms-pick"
                onclick={() => void pickCover()}
              >
                <span class="ms-dot" aria-hidden="true"></span>
                <span class="ms-text">
                  <span class="ms-t">封面图</span>
                  <span class="ms-s">
                    {sourceValue === 'cover'
                      ? fileName(media.monitor_path)
                      : '用静帧图片作背景（纯音频推荐）'}
                  </span>
                </span>
              </button>
              <MacButton variant="ghost" size="sm" onclick={() => void pickCover()}>
                {sourceValue === 'cover' ? '更换…' : '选择…'}
              </MacButton>
            </div>
            {#if sourceValue === 'cover'}
              <div class="ms-fit-row">
                <span class="ms-s">摆放</span>
                <SegmentedControl
                  value={media.monitor_fit ?? 'cover'}
                  options={fitOptions}
                  size="sm"
                  onchange={(value) => void setMonitorFit(value as 'contain' | 'cover')}
                />
                {#if audioOnly && media.monitor_path}
                  <span class="ms-fit-push">
                    <MacButton
                      variant="secondary"
                      size="sm"
                      disabled={applyingSiblings}
                      onclick={() => void applyCoverToSiblings()}
                    >
                      应用到同目录音频
                    </MacButton>
                  </span>
                {/if}
              </div>
            {/if}
          </div>
        </div>
      </div>

      <!-- ④ 条件提示 -->
      {#if audioOnly}
        <InlineNotice tone="info">
          纯音频不需要压制代理：声音走原片，画面用封面图或占位。
        </InlineNotice>
      {:else if media.has_video && (media.proxy_reason === 'container' || media.proxy_reason === 'codec')}
        <InlineNotice tone="warn">
          这部片的容器/编码 Chromium 解不开：挂封面图后声音可能出不来，这种情况请用「自选视频」或压制代理。
        </InlineNotice>
      {/if}
    </div>
  {/if}

  {#snippet footer()}
    <div class="ms-foot">
      <div class="ms-foot-left">
        {#if media}
          <MacButton variant="ghost" size="sm" onclick={() => void revealMonitorFile()}>
            在访达中显示
          </MacButton>
          {#if media.monitor_kind === 'external'}
            <MacButton variant="ghost" size="sm" onclick={() => void clearMonitorOverride()}>
              回到自动监看
            </MacButton>
          {/if}
        {/if}
      </div>
      <MacButton variant="primary" size="sm" onclick={closeMonitorPanel}>完成</MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .ms-empty {
    margin: 0;
    padding: var(--sp-4);
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .ms-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
    min-width: 0;
  }
  .ms-summary {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding-bottom: var(--sp-3);
    border-bottom: 0.5px solid var(--line-2);
  }
  .ms-thumb {
    position: relative;
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    flex: 0 0 44px;
    border-radius: var(--rad-control);
    background: var(--stage-bg);
    border: 1px solid var(--line-2);
    color: var(--ink-3);
    overflow: hidden;
  }
  .ms-thumb-img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .ms-meta {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    flex: 1 1 auto;
  }
  .ms-name {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ms-spec {
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
  }
  .ms-badge {
    flex: 0 0 auto;
    align-self: flex-start;
  }

  .ms-proxy {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--fill);
  }
  .ms-proxy-head,
  .ms-proxy-line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .ms-live {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink);
    white-space: nowrap;
  }
  .ms-proxy-hint {
    flex: 1 1 auto;
    min-width: 0;
    font-size: var(--fs-sm);
    line-height: 1.45;
    color: var(--ink-2);
  }
  .ms-readout {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .ms-pulse {
    width: 7px;
    height: 7px;
    flex: 0 0 7px;
    border-radius: var(--rad-pill);
    background: var(--accent);
    animation: msPulse 1.2s ease-in-out infinite;
  }
  @keyframes msPulse {
    0%,
    100% {
      opacity: 1;
      transform: scale(1);
    }
    50% {
      opacity: 0.35;
      transform: scale(0.8);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .ms-pulse {
      animation: none;
    }
  }
  .ms-meter {
    height: 6px;
    border-radius: var(--rad-pill);
    background: var(--meter-track);
    overflow: hidden;
  }
  .ms-meter-fill {
    display: block;
    height: 100%;
    border-radius: var(--rad-pill);
    background: var(--accent);
    transition: width var(--dur-fast) var(--ease);
  }

  .ms-sec {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .ms-group {
    font-size: var(--fs-label);
    font-weight: 500;
    letter-spacing: 0.04em;
    color: var(--ink-3);
  }
  .ms-list {
    display: flex;
    flex-direction: column;
    gap: 0;
    padding: 0;
    background: transparent;
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    overflow: hidden;
  }
  .ms-opt {
    display: flex;
    flex-direction: column;
    border-radius: 0;
    padding: var(--sp-3);
    background: transparent;
    transition: background var(--dur-fast) var(--ease);
  }
  .ms-opt + .ms-opt {
    border-top: 0.5px solid var(--line-2);
  }
  .ms-opt:not(.on):hover {
    background: var(--row-hover);
  }
  .ms-opt.on {
    background: var(--accent-soft);
  }
  .ms-opt.highlight {
    outline: 1.5px solid var(--accent-ui);
    outline-offset: -1px;
  }
  .ms-opt-main {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .ms-pick {
    appearance: none;
    border: 0;
    padding: 0;
    background: transparent;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 1 1 auto;
    min-width: 0;
    text-align: left;
    cursor: default;
    color: inherit;
  }
  .ms-dot {
    width: 15px;
    height: 15px;
    flex: 0 0 15px;
    border-radius: var(--rad-pill);
    border: 1.5px solid var(--line);
    box-sizing: border-box;
    background: transparent;
  }
  .ms-dot.ok {
    width: 7px;
    height: 7px;
    flex: 0 0 7px;
    border: 0;
    background: var(--success);
  }
  .ms-opt.on .ms-dot {
    border-color: var(--accent);
    background: var(--accent);
    box-shadow: inset 0 0 0 3px var(--raise);
  }
  .ms-text {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
    flex: 1 1 auto;
  }
  .ms-t {
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .ms-opt.on .ms-t {
    font-weight: 550;
  }
  .ms-s {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ms-fit-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) 0 0 23px;
  }
  .ms-fit-push {
    margin-left: auto;
  }

  .ms-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    width: 100%;
    min-width: 0;
  }
  .ms-foot-left {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
</style>
