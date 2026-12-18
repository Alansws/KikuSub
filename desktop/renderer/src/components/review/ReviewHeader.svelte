<script lang="ts">
  /**
   * 核对台页头工具条（Stage 4A）。
   *
   * 2026-12-16 从 `Toolbar.svelte` 迁出：窗口标题栏只留全局动作（文件名 / 页名 /
   * 撤销重做历史 / 外观 / 设置 / 检查器），**页面级操作回到页面自己的头部**：
   *   - 左：识别引擎（重转此句 / 质检补录用）+ 当前监看来源只读徽标；
   *   - 右：清理标点、⋯ 更多菜单（语气词 / 监看画面 / 导入字幕 / 删除轨道）、导出。
   *
   * 为什么单独成组件而不是写进 `ReviewView.svelte`：后者有行数预算（红线 11，只许
   * 变短）；这里只读 store 与传入的 `engine` 绑定，不持有任何核对台状态机逻辑。
   *
   * 放在视频舞台上方（`.review` 的第一行）：舞台仍是通栏暗底，本工具条是画布色
   * 页头 + 底部发丝线，与其它页面的页头同层。
   */
  import Icon from '../Icon.svelte';
  import EngineSwitch from '../EngineSwitch.svelte';
  import ReviewGlossaryEntry from '../glossary/ReviewGlossaryEntry.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import PunctCleanPanel from '../PunctCleanPanel.svelte';
  import { openFillerPanel } from '../../lib/fillerClean.svelte';
  import { clearOriginalTrack, removeTranslationTrack } from '../../lib/trackRemoval.svelte';
  import {
    app,
    importSubtitleFromExport,
    importTranslationFromExport,
    setView,
  } from '../../lib/store.svelte';
  import { openMonitorPanel } from '../../lib/monitorPanel.svelte';
  import { closePunctPanel, openPunctPanel, punctPanel } from '../../lib/punctuationPanel.svelte';
  import { openSettings } from '../../lib/settings/nav.svelte';

  let { engine = $bindable('whisper') }: { engine?: string } = $props();

  let cleanOpen = $state(false);
  let subOpen = $state(false);

  const proxyBusy = $derived(
    app.jobKind === 'proxy' && (app.job?.status === 'running' || app.job?.status === 'queued'),
  );
  const jobBusy = $derived(app.job?.status === 'running' || app.job?.status === 'queued');
  const proxyPct = $derived(app.jobKind === 'proxy' ? (app.job?.percent ?? 0) : 0);
  /** 监看画面的真实来源：自选视频 / 软件压的缓存代理 / 原片。 */
  const monitorKind = $derived(app.media?.monitor_kind ?? 'source');
  const monitorName = $derived.by(() => {
    const path = app.media?.monitor_path || app.media?.path || '';
    const parts = path.split(/[\\/]/);
    return parts[parts.length - 1] || path;
  });
  const proxyHint = $derived(
    proxyBusy
      ? '正在后台压制 480p 监看代理（进度见底栏任务胶囊）'
      : monitorKind === 'proxy'
        ? '480p 监看代理已就绪，无需再压'
        : '为高码率 / 特殊编码视频压制 480p 监看代理，拖动进度条更流畅',
  );
  const hasTranslation = $derived(Boolean(app.translations[app.trackLang]));

  // 设置页可以停用引擎；这里只显示启用的那几个。
  const engines = $derived((app.config?.engines ?? []).filter((e) => e.enabled));

  function deleteOriginal() {
    subOpen = false;
    void clearOriginalTrack();
  }

  function deleteTranslation() {
    subOpen = false;
    void removeTranslationTrack();
  }

  function manageEngines() {
    openSettings('engines');
  }
</script>

<div class="review-head">
  <div class="rh-left">
    {#if engines.length}
      <EngineSwitch bind:engine {engines} onmanage={manageEngines} />
    {:else}
      <MacButton variant="ghost" size="sm" onclick={() => openSettings('engines')}>
        <Icon name="warn" size={12} />没有启用的引擎
      </MacButton>
    {/if}

    <!-- 监看画面来源按钮：点击直达「监看画面 / 压制 480p 代理」面板。 -->
    {#if app.media}
      <span class="rh-sep" aria-hidden="true"></span>
      <MacButton
        variant="secondary"
        size="sm"
        class="proxy-state {proxyBusy
          ? 'busy'
          : app.media.proxy_ready
            ? 'ready'
            : app.media.needs_proxy
              ? 'warn'
              : ''}"
        onclick={() => openMonitorPanel()}
        ariaLabel="监看画面与代理设置"
        title={proxyBusy ? '正在后台压制 480p 代理' : '切换监看画面或压制 480p 代理'}
      >
        <i class="ps-dot" aria-hidden="true"></i>
        {#if proxyBusy}
          <span>代理 {proxyPct}%</span>
        {:else if app.media.needs_proxy && !app.media.proxy_ready}
          <span>需代理</span>
        {:else}
          <!-- 来源名直接由服务端算（原始画面 / 480p 代理 / 自选视频 / 封面图 / 纯音频）：
               前端不再自己拼「自选画面 / 监看代理」这套第二套词。 -->
          <span>{app.media.monitor_label || '原始画面'}</span>
        {/if}
      </MacButton>
    {/if}
  </div>

  <div class="rh-actions">
    <ReviewGlossaryEntry />
    <div class="punct-wrap">
      <PopoverControl
        bind:open={cleanOpen}
        align="right"
        width={212}
        variant="menu"
        panelClass="clean-menu"
        ariaLabel="清理操作"
        onclose={() => (cleanOpen = false)}
      >
        {#snippet trigger({ open: isCleanOpen, toggle })}
          <MacButton
            variant="toolbar"
            size="sm"
            active={isCleanOpen || punctPanel.open}
            class="top-act clean-menu-trigger {isCleanOpen || punctPanel.open ? 'on' : ''}"
            data-punct-trigger
            ariaExpanded={isCleanOpen || punctPanel.open}
            onclick={() => {
              if (punctPanel.open) {
                closePunctPanel();
                return;
              }
              toggle();
            }}
            title="清理多余标点与句首语气词"
            ariaLabel="清理"
          >
            <Icon name="punct" size={12} /><span class="act-label">清理</span><Icon name="chevron-down" size={11} />
          </MacButton>
        {/snippet}

        {#snippet children()}
          <div class="clean-menu-inner" role="menu" aria-label="清理操作">
            <button
              class="menu-item"
              role="menuitem"
              onclick={() => {
                cleanOpen = false;
                openPunctPanel();
              }}
              title="批量清理多余标点（⌘⇧L）"
            >
              <Icon name="punct" size={12} />
              <span class="mi-label">清理多余标点</span>
              <span class="mi-sub">⌘⇧L</span>
            </button>
            <button
              class="menu-item"
              role="menuitem"
              onclick={() => {
                cleanOpen = false;
                openFillerPanel();
              }}
              disabled={jobBusy || !app.cues.length}
              title="批量筛查并清理句首语气词（⌘⇧J）"
            >
              <Icon name="filler" size={12} />
              <span class="mi-label">清理句首语气词</span>
              <span class="mi-sub">⌘⇧J</span>
            </button>
          </div>
        {/snippet}
      </PopoverControl>
      <PunctCleanPanel />
    </div>

    <PopoverControl
      bind:open={subOpen}
      align="right"
      width={224}
      variant="menu"
      panelClass="sub-menu"
      ariaLabel="字幕轨道操作"
      onclose={() => (subOpen = false)}
    >
      {#snippet trigger({ open: isSubOpen, toggle })}
        <MacButton
          variant="toolbar"
          size="sm"
          active={isSubOpen}
          class="top-act sub-menu-trigger {isSubOpen ? 'on' : ''}"
          ariaLabel="字幕"
          ariaExpanded={isSubOpen}
          title="导入或删除字幕轨道"
          onclick={toggle}
        >
          <Icon name="doc" size={12} /><span class="act-label">字幕</span><Icon name="chevron-down" size={11} />
        </MacButton>
      {/snippet}

      {#snippet children()}
        <div class="sub-menu-inner" role="menu" aria-label="字幕轨道操作">
          <button
            class="menu-item"
            role="menuitem"
            onclick={() => {
              subOpen = false;
              void importSubtitleFromExport();
            }}
            disabled={jobBusy}
            title="导入字幕基线，自动拆分双语（可 ⌘Z）"
          >
            <Icon name="doc" size={12} />
            <span class="mi-label">导入字幕（支持双语）</span>
            <span class="mi-sub">自动拆双语</span>
          </button>
          <button
            class="menu-item"
            role="menuitem"
            onclick={() => {
              subOpen = false;
              void importTranslationFromExport();
            }}
            disabled={jobBusy || !app.cues.length}
            title={app.cues.length ? '将外部译文按时间轴对齐挂载到当前原文' : '请先转写或导入原文字幕'}
          >
            <Icon name="quote" size={12} />
            <span class="mi-label">导入译文</span>
            <span class="mi-sub">挂载到当前原文</span>
          </button>

          <div class="mi-sep" role="separator"></div>

          <button
            class="menu-item"
            role="menuitem"
            onclick={deleteOriginal}
            disabled={jobBusy || !app.cues.length}
            title="清空原文与全部译文轨（可 ⌘Z）"
          >
            <Icon name="trash" size={12} />
            <span class="mi-label">删除原文字幕</span>
            <span class="mi-sub">{app.cues.length} 条</span>
          </button>
          <button
            class="menu-item"
            role="menuitem"
            onclick={deleteTranslation}
            disabled={jobBusy || !hasTranslation}
            title="仅清空当前语种译文轨"
          >
            <Icon name="trash" size={12} />
            <span class="mi-label">删除译文字幕</span>
            <span class="mi-sub">{hasTranslation ? app.trackLang : '当前语种无译文'}</span>
          </button>
        </div>
      {/snippet}
    </PopoverControl>

    <span class="rh-sep" aria-hidden="true"></span>

    <MacButton
      variant="secondary"
      size="sm"
      class="top-act export-act"
      onclick={() => setView('export')}
      title="前往导出字幕或压制成片"
      ariaLabel="导出"
    >
      <Icon name="export" size={12} /><span class="act-label">导出</span>
    </MacButton>
  </div>
</div>

<style>
  .review-head {
    flex: 0 0 auto;
    height: 40px;
    min-width: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 0 var(--sp-4);
    background: var(--canvas);
    box-shadow: inset 0 -0.5px 0 var(--line);
  }
  .rh-left,
  .rh-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .rh-left {
    flex: 1 1 auto;
    overflow: hidden;
  }
  .rh-actions {
    flex: 0 0 auto;
    gap: 6px;
  }
  .rh-sep {
    width: 1px;
    height: 16px;
    background: var(--line);
    flex: 0 0 1px;
  }

  /* 监看画面来源按钮：与引擎胶囊同一行，点击打开监看/代理面板。 */
  .review-head :global(.proxy-state) {
    flex: 0 0 auto;
    height: 26px;
    border-radius: var(--rad-control);
    gap: 5px;
    font-size: var(--fs-sm);
    padding: 0 var(--sp-2);
    color: var(--ink);
  }
  .ps-dot {
    width: 6px;
    height: 6px;
    flex: 0 0 6px;
    border-radius: 50%;
    background: var(--ink-3);
    opacity: 1;
  }
  .review-head :global(.proxy-state.ready .ps-dot) {
    background: var(--success);
  }
  .review-head :global(.proxy-state.warn) {
    color: var(--warn);
  }
  .review-head :global(.proxy-state.warn .ps-dot) {
    background: var(--warn);
  }
  .review-head :global(.proxy-state.busy) {
    color: var(--accent-text);
    border-color: var(--accent-line);
  }
  .review-head :global(.proxy-state.busy .ps-dot) {
    background: var(--accent-ui);
  }
  .review-head :global(.export-act) {
    height: 26px;
  }

  .punct-wrap {
    position: relative;
    display: flex;
    align-items: center;
  }
  .clean-menu-inner,
  .sub-menu-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
    width: 100%;
    height: var(--row-h);
    padding: 0 var(--sp-2);
    border-radius: 4px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    text-align: left;
    cursor: default;
  }
  .menu-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .menu-item:disabled {
    opacity: 0.45;
  }
  .mi-label {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .mi-sub {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .mi-sep {
    height: 1px;
    margin: var(--sp-1) 6px;
    background: var(--line-2);
  }

  /* 窄窗：动作按钮收成图标，保住引擎胶囊与监看徽标。 */
  @media (max-width: 1240px) {
    .review-head .act-label {
      display: none;
    }
    .review-head :global(.top-act) {
      width: 26px;
      padding: 0;
      justify-content: center;
    }
    .review-head :global(.clean-menu-trigger),
    .review-head :global(.sub-menu-trigger) {
      width: auto;
      min-width: 26px;
      padding: 0 var(--sp-1);
    }
  }
</style>
