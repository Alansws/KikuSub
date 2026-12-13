<script lang="ts">
  /**
   * 监看画面（`ModalSheet`，宽 420）：把「代理」这一个实现手段，换成用户真正想控制的
   * 「核对台画面上放什么」（2026-12-12 · 问题三 B）。
   *
   * 两个正交轴：
   * - **画面来源**（本面板的全部内容）：原片 / 480p 缓存代理 / 自选视频 / 封面图 / 纯音频占位；
   * - **解码负担**（「压制 480p 代理」按钮）：只影响卡不卡，不改变画面来源。
   *
   * 为什么是 `ModalSheet` 而不是 `PopoverControl`：`⋯` 菜单项点下去菜单立刻关闭，
   * 锚点 DOM 消失，嵌套浮层无处可锚；而 `header.titlebar` 有 `backdrop-filter` 会造
   * 包含块，浮层会被夹进标题栏（与 `FillerCleanSheet` 同一个坑）。
   *
   * 面板不做任何删除判断，也不碰用户的文件：所有动作都只是「写一个指针 JSON」或
   * 「发起一次压制任务」，源文件一个字节都不动。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import { closeMonitorPanel, monitorPanel } from '../../lib/monitorPanel.svelte';
  import {
    clearMonitorOverride,
    revealMonitorFile,
    setMonitorFit,
    switchMonitorVideo,
  } from '../../lib/proxySwitch.svelte';
  import { api, mediaThumbUrl } from '../../lib/api';
  import { activeThumbVersion } from '../../lib/recentProjects';
  import { app, refreshMedia, startProxyJob, toast } from '../../lib/store.svelte';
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
    { value: 'cover', label: '铺满', title: '画框按封面图原比例贴合：零黑边、零裁切（推荐）' },
    { value: 'contain', label: '适应', title: '固定 16:9 画框，完整显示整张图（非 16:9 会留黑边）' },
  ];

  const proxyBusy = $derived(
    app.jobKind === 'proxy' && (app.job?.status === 'running' || app.job?.status === 'queued'),
  );

  /** 纯音频（没有视频轨）：隐藏「压制代理 / 强制原片」，把封面图提到前面。 */
  const audioOnly = $derived(Boolean(media && !media.has_video));

  /** 缓存代理的大小文案：即使当前挂着封面图也要能看到「已就绪 · 86 MB」。 */
  const cachedText = $derived(
    media?.cached_proxy_ready
      ? `480p · ${formatBytes(media.cached_proxy_size ?? 0)}`
      : '还没有压制',
  );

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
  subtitle="画面放什么由你决定；这里只记路径，不改动、不复制任何文件。"
  width={420}
  onclose={closeMonitorPanel}
>
  {#if !media}
    <p class="ms-empty">还没有导入媒体。</p>
  {:else}
    <!-- ① 这是哪部片、现在放的是什么 -->
    <div class="ms-head">
      <span class="ms-thumb">
        <Icon name="film" size={16} />
        {#if headThumb}
          <img class="ms-thumb-img" src={headThumb} alt="" draggable="false" />
        {/if}
      </span>
      <div class="ms-meta">
        <span class="ms-name" title={media.path}>{media.name}</span>
        <span class="ms-spec">{specText || '元数据尚未就绪'}</span>
        <span class="ms-now">当前：{media.monitor_label || '原始画面'}</span>
      </div>
    </div>

    <!-- ② 来源（单选） -->
    <div class="ms-sec">
      <span class="ms-label">来源</span>
      <div class="ms-list" role="listbox" aria-label="画面来源">
        <button
          type="button"
          role="option"
          aria-selected={sourceValue === 'auto'}
          class="ms-opt"
          class:on={sourceValue === 'auto'}
          onclick={() => void pickAuto()}
        >
          <span class="ms-dot" aria-hidden="true"></span>
          <span class="ms-text">
            <span class="ms-t">自动（优先 480p 代理 → 原片）</span>
            <span class="ms-s">{audioOnly ? '纯音频没有画面，下面选一张封面图' : cachedText}</span>
          </span>
        </button>

        {#if !audioOnly && media.cached_proxy_ready}
          <button
            type="button"
            role="option"
            aria-selected="false"
            class="ms-opt"
            onclick={() => void forceSource()}
          >
            <span class="ms-dot" aria-hidden="true"></span>
            <span class="ms-text">
              <span class="ms-t">强制使用原片（跳过代理）</span>
              <span class="ms-s">拖大文件时更吃 CPU，但画面就是片源本身</span>
            </span>
          </button>
        {/if}

        {#if !audioOnly}
          <button
            type="button"
            role="option"
            aria-selected={sourceValue === 'custom'}
            class="ms-opt"
            class:on={sourceValue === 'custom'}
            onclick={() => void pickVideo()}
          >
            <span class="ms-dot" aria-hidden="true"></span>
            <span class="ms-text">
              <span class="ms-t">自选视频</span>
              <span class="ms-s">{sourceValue === 'custom' ? fileName(media.monitor_path) : '挑一个本地视频当画面（原片 / 剪辑 / 别的代理）'}</span>
            </span>
          </button>
        {/if}

        <button
          type="button"
          role="option"
          aria-selected={sourceValue === 'cover'}
          class="ms-opt"
          class:on={sourceValue === 'cover'}
          class:highlight={monitorPanel.focus === 'cover'}
          onclick={() => void pickCover()}
        >
          <span class="ms-dot" aria-hidden="true"></span>
          <span class="ms-text">
            <span class="ms-t">封面图</span>
            <span class="ms-s">
              {sourceValue === 'cover' ? fileName(media.monitor_path) : '用一张图片当画面（纯音频尤其适用）'}
            </span>
          </span>
        </button>
        {#if sourceValue === 'cover'}
          <div class="ms-fit-row">
            <span class="ms-s">摆放</span>
            <SegmentedControl
              value={media.monitor_fit ?? 'cover'}
              options={fitOptions}
              size="sm"
              onchange={(value) => void setMonitorFit(value as 'contain' | 'cover')}
            />
          </div>
        {/if}
      </div>
    </div>

    <!-- ③ 操作 -->
    <div class="ms-sec">
      <span class="ms-label">操作</span>
      <div class="ms-actions">
        {#if !audioOnly}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={proxyBusy}
            onclick={() => void startProxyJob()}
          >
            {proxyBusy ? '正在压制…' : '压制 480p 代理'}
          </MacButton>
        {/if}
        <MacButton variant="secondary" size="sm" onclick={() => void revealMonitorFile()}>
          在访达中显示
        </MacButton>
        {#if media.monitor_kind === 'external'}
          <MacButton variant="ghost" size="sm" onclick={() => void clearMonitorOverride()}>
            回到自动监看
          </MacButton>
        {/if}
      </div>
      {#if audioOnly}
        <p class="ms-note">纯音频不需要压制代理：声音走原片，画面用封面图或占位。</p>
      {:else if media.has_video && (media.proxy_reason === 'container' || media.proxy_reason === 'codec')}
        <p class="ms-note">
          这部片的容器/编码 Chromium 解不开：挂封面图后声音可能出不来，这种情况请用「自选视频」或压制代理。
        </p>
      {/if}
    </div>
  {/if}
</ModalSheet>

<style>
  .ms-empty {
    margin: 0;
    padding: var(--sp-4);
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .ms-head {
    display: flex;
    gap: var(--sp-3);
    align-items: center;
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 1px solid var(--line);
  }
  .ms-thumb {
    position: relative;
    display: grid;
    place-items: center;
    width: 40px;
    height: 40px;
    flex: 0 0 40px;
    border-radius: var(--rad-sm);
    background: var(--fill-2);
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
  }
  .ms-name {
    font-size: var(--fs-ui);
    color: var(--ink-1);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ms-spec,
  .ms-now {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .ms-now {
    color: var(--accent-ui);
  }
  .ms-sec {
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 1px solid var(--line);
  }
  .ms-sec:last-of-type {
    border-bottom: 0;
  }
  .ms-label {
    display: block;
    margin-bottom: var(--sp-2);
    font-size: var(--fs-label);
    letter-spacing: 0.04em;
    color: var(--ink-3);
  }
  .ms-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .ms-opt {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
    padding: var(--sp-2);
    border: 0;
    border-radius: var(--rad-sm);
    background: transparent;
    text-align: left;
    cursor: default;
    color: var(--ink-1);
  }
  .ms-opt:hover {
    background: var(--fill-1);
  }
  .ms-opt.highlight {
    box-shadow: inset 0 0 0 1px var(--accent-ui);
  }
  .ms-dot {
    width: 12px;
    height: 12px;
    flex: 0 0 12px;
    border-radius: var(--rad-pill);
    box-shadow: inset 0 0 0 1px var(--line-strong);
  }
  .ms-opt.on .ms-dot {
    box-shadow: inset 0 0 0 4px var(--accent-ui);
  }
  .ms-text {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }
  .ms-t {
    font-size: var(--fs-sm);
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
    padding: var(--sp-1) var(--sp-2) 0 26px;
  }
  .ms-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .ms-note {
    margin: var(--sp-2) 0 0;
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--ink-3);
  }
</style>
