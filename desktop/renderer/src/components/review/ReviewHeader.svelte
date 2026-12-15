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
  import { Badge, MacButton, PopoverControl } from '../ui';
  import PunctCleanPanel from '../PunctCleanPanel.svelte';
  import { openFillerPanel } from '../../lib/fillerClean.svelte';
  import { clearOriginalTrack, removeTranslationTrack } from '../../lib/trackRemoval.svelte';
  import { app, importSubtitleFromExport, setView } from '../../lib/store.svelte';
  import { openMonitorPanel } from '../../lib/monitorPanel.svelte';
  import { closePunctPanel, openPunctPanel, punctPanel } from '../../lib/punctuationPanel.svelte';
  import { openSettings } from '../../lib/settings/nav.svelte';

  let { engine = $bindable('whisper') }: { engine?: string } = $props();

  /** 低频但重要的一次性动作收在「⋯」里，页头留给主路径。 */
  let moreOpen = $state(false);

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
    moreOpen = false;
    void clearOriginalTrack();
  }

  function deleteTranslation() {
    moreOpen = false;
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

    <!--
      监看画面状态：**纯只读徽标**（2026-12 §1.2 顶栏「原始画面」胶囊，方案 A）。
      它描述的是核对台舞台正在放什么，属于页面上下文，所以跟着页头走；
      「在访达中显示」在右侧「⋯」菜单里。
    -->
    {#if app.media}
      <span class="rh-sep" aria-hidden="true"></span>
      <Badge
        class="proxy-state {proxyBusy
          ? 'busy'
          : app.media.proxy_ready
            ? 'ready'
            : app.media.needs_proxy
              ? 'warn'
              : ''}"
        tone={proxyBusy
          ? 'info'
          : app.media.proxy_ready
            ? 'ok'
            : app.media.needs_proxy
              ? 'warn'
              : 'neutral'}
        title={proxyBusy
          ? proxyHint
          : `当前核对台正在播放：${monitorName}（在「⋯」菜单里可在访达中显示）`}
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
      </Badge>
    {/if}
  </div>

  <div class="rh-actions">
    <div class="punct-wrap">
      <MacButton
        variant="toolbar"
        size="sm"
        active={punctPanel.open}
        class="top-act {punctPanel.open ? 'on' : ''}"
        data-punct-trigger
        ariaExpanded={punctPanel.open}
        onclick={() => (punctPanel.open ? closePunctPanel() : openPunctPanel())}
        title="清理整轨里多余的标点（可只清原文 / 只清译文 / 两轨一起；译文的句中语义标点保留，只清行尾与重复；条数与时间轴不变；⌘⇧L）"
        ariaLabel="清理标点"
      >
        <Icon name="punct" size={12} /><span class="act-label">清理标点</span>
      </MacButton>
      <PunctCleanPanel />
    </div>

    <!-- 「⋯ 更多」菜单：迁到 `PopoverControl`（portal 到 body），不再受祖先
         backdrop-filter 造包含块的影响。 -->
    <PopoverControl
      bind:open={moreOpen}
      align="right"
      width={232}
      variant="menu"
      panelClass="more-menu"
      ariaLabel="更多操作"
      onclose={() => (moreOpen = false)}
    >
      {#snippet trigger({ open: isMoreOpen, toggle })}
        <MacButton
          variant="toolbar"
          size="sm"
          icon
          active={isMoreOpen}
          class="more {isMoreOpen ? 'on' : ''}"
          ariaLabel="更多"
          ariaExpanded={isMoreOpen}
          title="更多：代理 / 原文轨 / 译文轨"
          onclick={toggle}
          >⋯</MacButton
        >
      {/snippet}

      {#snippet children()}
        <div class="more-menu-inner" role="menu" aria-label="更多操作">
          <button
            class="menu-item"
            role="menuitem"
            onclick={() => {
              moreOpen = false;
              openFillerPanel();
            }}
            disabled={jobBusy || !app.cues.length}
            title="清理句首的「あっ」「あー」「んっ」（先看命中再决定删；只改文字，时间码不动；⌘⇧J）"
          >
            <Icon name="filler" size={12} />
            <span class="mi-label">清理句首语气词</span>
            <span class="mi-sub">⌘⇧J</span>
          </button>

          <div class="mi-sep" role="separator"></div>

          <button
            class="menu-item"
            role="menuitem"
            onclick={() => {
              moreOpen = false;
              openMonitorPanel();
            }}
            disabled={!app.media}
            title="选择核对台画面上放什么：原片 / 480p 代理 / 自选视频 / 封面图（只记路径，不改原文件）"
          >
            <Icon name="film" size={12} />
            <span class="mi-label">监看画面</span>
            <span class="mi-sub">{app.media?.monitor_label || '原始画面'}</span>
          </button>

          <div class="mi-sep" role="separator"></div>

          <!--
            G7 曾把「导入原文 / 导入译文」从这里删掉，结果用户想就地换一份基线
            （尤其是双语交付文件）必须跳回转写页或导入页，删完原文后甚至在同一个
            菜单里找不到「再导入一份」——动线断裂。这里补回**一个**入口：
            双语字幕会自动拆成原文 + 译文两轨，所以不必再单独放「导入译文」
            （右侧检查器贴着译文轨已有上下文更强的入口）。
          -->
          <button
            class="menu-item"
            role="menuitem"
            onclick={() => {
              moreOpen = false;
              void importSubtitleFromExport();
            }}
            disabled={jobBusy}
            title="导入 .srt / .vtt / .ass 字幕作为核对基线；双语字幕会自动拆分为原文 + 译文双轨（⌘Z 可撤回）"
          >
            <Icon name="doc" size={12} />
            <span class="mi-label">导入字幕（支持双语）</span>
            <span class="mi-sub">自动拆双语</span>
          </button>

          <div class="mi-sep" role="separator"></div>

          <button
            class="menu-item"
            role="menuitem"
            onclick={deleteOriginal}
            disabled={jobBusy || !app.cues.length}
            title="删除全部原文字幕与时间轴；所有译文轨会一起清空，⌘Z 可撤回"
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
            title="只删除当前语种的译文轨，原文与时间轴保留"
          >
            <Icon name="trash" size={12} />
            <span class="mi-label">删除译文字幕</span>
            <span class="mi-sub">{hasTranslation ? app.trackLang : '当前语种无译文'}</span>
          </button>
        </div>
      {/snippet}
    </PopoverControl>

    <!-- 「导出」与「清理标点」共用同一套字重、文字色与 Hover（不带强调态）。 -->
    <MacButton
      variant="toolbar"
      size="sm"
      class="top-act"
      onclick={() => setView('export')}
      title="把当前时间轴导出为字幕或带字幕的成片"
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

  /* 监看画面状态：只读 Badge，与引擎胶囊同一行；无 hover、无 pointer。 */
  .review-head :global(.proxy-state) {
    flex: 0 0 auto;
    height: 22px;
    border-radius: 11px;
    gap: 5px;
    font-size: var(--fs-label);
  }
  .ps-dot {
    width: 5px;
    height: 5px;
    flex: 0 0 5px;
    border-radius: 50%;
    background: currentColor;
    opacity: 0.55;
  }
  .review-head :global(.proxy-state.ready) {
    color: var(--success);
  }
  .review-head :global(.proxy-state.ready .ps-dot) {
    opacity: 1;
  }
  .review-head :global(.proxy-state.warn) {
    color: var(--warn);
  }
  .review-head :global(.proxy-state.busy) {
    color: var(--accent-text);
    border-color: var(--accent-line);
  }

  .punct-wrap {
    position: relative;
    display: flex;
    align-items: center;
  }
  .review-head :global(.more) {
    font-size: 15px;
    line-height: 1;
    color: var(--ink-2);
  }

  .more-menu-inner {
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
  }
</style>
