<script lang="ts">
  /**
   * 标题栏（44px，横跨整窗）。
   *
   * 结构照 Cue Script 原型：左侧「本次文档」（片名 + 规格 + 代理状态），
   * 中间「我在哪」（段号 / 页名 / 这一页的状态），右侧「这一屏能做什么」。
   *
   * 为什么标题栏横跨整窗而不是停在侧栏右缘：macOS 的红绿灯是原生绘制、
   * DOM 量不到，一旦标题栏从半腰开始，就得靠 `--tl-safe-x` 反算内边距、
   * 再给侧栏顶部铺一条「连续的顶带」，任何一处不同步就会出现「竖线穿过
   * 黄绿灯」。横跨整窗之后，红绿灯永远在标题栏的左侧安全区里，几何问题消失。
   *
   * 收起/展开侧栏的开关现在常驻标题栏最左（红绿灯右侧），不再有「收起态
   * 换位置」的分支。
   */
  import Icon from './Icon.svelte';
  import EngineSwitch from './EngineSwitch.svelte';
  import SidebarToggle from './SidebarToggle.svelte';
  import { Badge, MacButton, PopoverControl } from './ui';
  import { sidebarPrefs } from '../lib/sidebarPrefs.svelte';
  import PunctCleanPanel from './PunctCleanPanel.svelte';
  import { openFillerPanel } from '../lib/fillerClean.svelte';
  import { clearOriginalTrack, removeTranslationTrack } from '../lib/trackRemoval.svelte';
  import {
    app,
    cueHistory,
    jumpCueHistory,
    loadCueHistory,
    redo,
    setView,
    startProxyJob,
    toggleCueHistory,
    undo,
  } from '../lib/store.svelte';
  import { loadChapters } from '../lib/chapters.svelte';
  import {
    clearMonitorOverride,
    revealMonitorFile,
    switchMonitorVideo,
  } from '../lib/proxySwitch.svelte';
  import { formatBytes, formatDuration } from '../lib/time';
  import { mediaSpec, mediaSpecLine } from '../lib/mediaSpec';
  import { closePunctPanel, openPunctPanel, punctPanel } from '../lib/punctuationPanel.svelte';
  import { stageOf } from '../lib/viewMeta';
  import { openSettings, settingsNav, toggleSettings } from '../lib/settings/nav.svelte';
  import { appearanceName } from '../lib/themes';
  import { toggleAppearance } from '../lib/appearanceState.svelte';

  function clock(seconds: number) {
    return new Date(seconds * 1000).toLocaleTimeString('zh-CN', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  }

  let { engine = $bindable('whisper') }: { engine?: string } = $props();

  /** 低频但重要的一次性动作收在「⋯」里，标题栏留给主路径。 */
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
  const proxyLabel = $derived(
    proxyBusy ? '压制中…' : monitorKind === 'proxy' ? '代理已就绪' : '压制代理',
  );
  const proxyHint = $derived(
    proxyBusy
      ? '正在后台压制 480p 监看代理（进度见标题栏右侧的胶囊）'
      : monitorKind === 'proxy'
        ? '480p 监看代理已就绪，无需再压'
        : '为高码率 / 特殊编码视频压制 480p 监看代理，拖动进度条更流畅',
  );
  const hasTranslation = $derived(Boolean(app.translations[app.trackLang]));

  /**
   * 媒体规格：全站**唯一**的常驻出口是片名的悬停气泡。
   *
   * 2026-12 前端优化 · G1/G2：旧代码在顶栏、底栏、导出页三处各拼一份规格，
   * 而且帧率一处 `toFixed(3)` 一处 `Math.round`，同屏出现 `29.970 fps` 与 `30fps`。
   * 现在统一走 `lib/mediaSpec.ts`：底栏那份按决策 #1 删除，顶栏只留悬停气泡。
   */
  const mediaSpecLineText = $derived(mediaSpecLine(app.media));

  /** 没有媒体时的占位文案（导入页）。 */
  const mediaMeta = $derived.by(() => {
    const m = app.media;
    if (!m) return '拖入视频或字幕开始';
    return mediaSpecLineText || '拖入视频或字幕开始';
  });

  /**
   * 片名的悬停气泡：**规格在全站只在这里读一次**。
   *
   * 窄窗（≤1240px）下旧代码把规格整条 `display:none`，于是用户完全看不到片长
   * （决策 #1 的副作用二）。现在规格只活在气泡里，窄窗也拿得到。
   */
  const docTitle = $derived.by(() => {
    const path = app.media?.path ?? '';
    if (!path) return '拖入视频或字幕开始';
    return mediaSpecLineText ? `${path}\n${mediaSpecLineText}` : path;
  });

  const crumb = $derived(stageOf(app.view));

  /** 这一页「此刻在做什么」：一句话，和页面主体说的是同一件事。 */
  const crumbNote = $derived.by(() => {
    const m = app.media;
    const n = app.cues.length;
    switch (app.view) {
      case 'import':
        return m ? `${formatBytes(m.size)} · ${formatDuration(m.duration)}` : '继续上次工程，或换一部片';
      case 'transcribe':
        return app.job?.status === 'running'
          ? `转写中 ${app.job.percent}%`
          : n
            ? `${n} 条主稿`
            : '待转写';
      case 'review':
        return n ? '逐句核对时间轴和文本' : '还没有字幕';
      case 'dual':
        return '只读比较 · 编辑回核对台';
      case 'polish':
        return '时间轴锁定 · 只改文字';
      case 'reshape':
        return '会改条数与时间码';
      case 'translate':
        return '译文平行轨 · 不改原文';
      case 'export':
        // 2026-12（§1.2 顶栏副标题）：原来是死三元 `n ? '字幕 / 成片' : '字幕 / 成片'`，
        // 两个分支一模一样且用 `/` 并列碎片。改成一整句自然短语。
        return n ? '导出字幕或压制成片' : '先导入字幕再导出';
      case 'report':
        // 页名已经是「任务详报」，副标题再写一遍等于重复。空串即不渲染。
        return '';
      case 'prompts':
        return '模板与占位符管理';
      case 'settings':
        return '';
      default:
        return '';
    }
  });

  /**
   * 外观按钮是**两态开关**：图标 = 现在就是夜间（月亮）/ 现在就是日间（太阳），
   * 标题 = 点下去会变成什么。`auto` 不再有自己的第三个图标——按钮只回答
   * 「从眼前的画面翻到另一面」，跟随系统在设置 → 外观里。
   */
  const appearanceIcon = $derived(app.theme === 'dark' ? 'moon' : 'sun');
  const appearanceTitle = $derived(
    `现在：${app.theme === 'dark' ? appearanceName('dark') : appearanceName('light')} · 点击切到${
      app.theme === 'dark' ? appearanceName('light') : appearanceName('dark')
    }（⇧⌘A）`,
  );

  function runProxy() {
    moreOpen = false;
    void startProxyJob();
  }

  function importProxy() {
    moreOpen = false;
    void switchMonitorVideo();
  }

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

  // 统一历史：字幕 / 译文 / 质检 / 导出设置 / AI 草稿共用一个 cursor。
  const undoInfo = $derived({ label: app.canUndo ? app.undoLabel || '上一步' : '' });
  const redoInfo = $derived({ label: app.canRedo ? app.redoLabel || '下一步' : '' });
  const cueSteps = $derived(Math.max(0, cueHistory.cursor));
  const historyRows = $derived(
    cueHistory.items.map((item) => ({ item, index: item.id })).reverse(),
  );

  // 设置页可以停用引擎；标题栏只显示启用的那几个。
  const engines = $derived((app.config?.engines ?? []).filter((e) => e.enabled));

  /**
   * 引擎胶囊只属于「要选识别引擎」的两页：转写与核对台。
   * 其余页面与引擎无关，胶囊在那儿只是常驻杂音。
   */
  /**
   * 引擎胶囊（P2-1）：**只在核对台显示**。
   *
   * 转写页有一份自己的「识别引擎」列表（`TranscribeView` 的引擎选择卡），
   * 那里能显示就绪状态、内存门槛（≥12GB）、语种，比顶栏这枚胶囊信息更全。
   * 顶栏再放一份就成了「同一个事实有两个入口」。
   */
  const engineVisible = $derived(app.view === 'review');
</script>

<header class="titlebar">
  <SidebarToggle />
  <span class="tb-sep tb-sep-lead"></span>

  <div class="doc" title={docTitle}>
    <span class="doc-title">{app.media?.name ?? 'KikuSub'}</span>
  </div>

  <!--
    监看画面状态：**纯只读徽标**（2026-12 §1.2 顶栏「原始画面」胶囊，方案 A）。
    原来它是 `<button class="proxy-state">`，点一下会在访达里显示当前监看文件，
    但外观与只读状态圆点胶囊完全一致 —— 用户猜不到点它会开访达（隐藏点击）。
    现在：读状态只用 Badge（无 hover / 无 pointer / 无阴影），
    「在访达中显示」搬到 `⋯` 菜单里成为一个有文字的明确菜单项。
  -->
  {#if app.view === 'review' && app.media}
    <Badge
      class="proxy-state {proxyBusy
        ? 'busy'
        : app.media.proxy_ready
          ? 'ready'
          : app.media.needs_proxy
            ? 'warn'
            : ''}"
      tone={proxyBusy ? 'info' : app.media.proxy_ready ? 'ok' : app.media.needs_proxy ? 'warn' : 'neutral'}
      title={proxyBusy
        ? proxyHint
        : `当前核对台正在播放：${monitorName}（在「⋯」菜单里可在访达中显示）`}
    >
      <i class="ps-dot" aria-hidden="true"></i>
      {#if proxyBusy}
        <span>代理 {proxyPct}%</span>
      {:else if monitorKind === 'external'}
        <span>自选画面</span>
      {:else if monitorKind === 'proxy'}
        <span>监看代理</span>
      {:else if app.media.needs_proxy}
        <span>需代理</span>
      {:else}
        <span>原始画面</span>
      {/if}
    </Badge>
  {/if}

  <!-- 我在哪：页名 + 这一页的状态。居中，是标题栏唯一的「导航」信息。
       段号（04 /）已删（G4）：侧栏已经用文字分组（准备 / 核对 / 原文 / 交付），
       顶栏再写一遍数字是双份信息。 -->
  <div class="crumb">
    <span class="crumb-current">{crumb.label}</span>
    {#if crumbNote}
      <span class="crumb-note">{crumbNote}</span>
    {/if}
  </div>

  <div class="top-actions">
    {#if proxyBusy}
      <div
        class="proxy-chip"
        title={proxyHint}
        role="progressbar"
        aria-label="代理压制进度"
        aria-valuemin="0"
        aria-valuemax="100"
        aria-valuenow={proxyPct}
      >
        <Icon name="film" size={11} />
        <span class="pc-label">代理</span>
        <div class="pc-track"><i style="width:{Math.max(2, proxyPct)}%"></i></div>
        <b>{proxyPct}%</b>
      </div>
    {/if}

    {#if engineVisible}
      {#if engines.length}
        <EngineSwitch bind:engine {engines} onmanage={manageEngines} />
      {:else}
        <MacButton variant="ghost" size="sm" onclick={() => openSettings('engines')}>
          <Icon name="warn" size={12} />没有启用的引擎
        </MacButton>
      {/if}
      <span class="tb-sep"></span>
    {/if}

    {#if app.view === 'review'}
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
      <MacButton
        variant="toolbar"
        size="sm"
        class="top-act"
        onclick={() => setView('polish')}
        title="锁轴润色：按全片语境修正识别错误，只改文字、不动时间轴"
        ariaLabel="锁轴润色"
      >
        <Icon name="pencil" size={12} /><span class="act-label">锁轴润色</span>
      </MacButton>
      <!-- 「导出」不再带 `toolbarEmph`（2026-12-10 用户报障：它单独加粗发白，
           在「清理标点 / 锁轴润色 / 导出」三连里看着像误激活态）。三枚按钮现在
           共用同一套字重、文字色与 Hover。 -->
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

      <!-- 「⋯ 更多」菜单（2026-12-10）：从手写 absolute 弹层迁到 `PopoverControl`。
           旧实现挂在 `.more-wrap` 里，而祖先 `header.titlebar` 有 `backdrop-filter`，
           会给 `position: fixed` 后代另造包含块——这条谱系已经坏过两次
           （FillerCleanSheet / 速查浮层，见 App.svelte 的挂载注释）。 -->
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
              onclick={runProxy}
              disabled={jobBusy || monitorKind === 'proxy' || !app.media}
              title={proxyHint}
            >
              <Icon name="film" size={12} />
              <span class="mi-label">{proxyLabel}</span>
              <span class="mi-sub">{monitorKind === 'proxy' ? '已就绪' : '480p'}</span>
            </button>
            <button
              class="menu-item"
              role="menuitem"
              onclick={importProxy}
              disabled={jobBusy || !app.media}
              title={monitorKind === 'external'
                ? '换一个文件作为核对台监看画面（原片 / 代理 / 任意本地视频都行；只记路径，不改原文件）'
                : '指定核对台监看画面放哪个文件：原片、已有代理或任意本地视频都行（只记路径，不改原文件）'}
            >
              <Icon name="tray" size={12} />
              <span class="mi-label">导入代理</span>
              <span class="mi-sub">{monitorKind === 'external' ? '替换现有' : '已有文件'}</span>
            </button>
            {#if monitorKind === 'external' && app.media?.monitor_path !== app.media?.path}
              <button
                class="menu-item"
                role="menuitem"
                onclick={() => {
                  moreOpen = false;
                  void clearMonitorOverride();
                }}
                disabled={jobBusy}
                title="丢掉手动指定的监看文件，回到自动选择（缓存代理 → 原片）"
              >
                <Icon name="undo" size={12} />
                <span class="mi-label">回到自动监看</span>
                <span class="mi-sub">清除选择</span>
              </button>
            {/if}
            <!--
              2026-12（§1.2 方案 A）：「在访达中显示当前监看文件」原来挂在顶栏那颗
              看起来像只读胶囊的 `.proxy-state` 上（隐藏点击）。顶栏胶囊改成纯只读
              Badge 之后，这个能力搬到这里 —— 有文字、有图标、在菜单里，用户找得到。
            -->
            <button
              class="menu-item"
              role="menuitem"
              onclick={() => {
                moreOpen = false;
                void revealMonitorFile();
              }}
              disabled={!app.media}
              title={`在访达中显示当前核对台正在播放的文件：${monitorName}`}
            >
              <Icon name="folder" size={12} />
              <span class="mi-label">在访达中显示</span>
              <span class="mi-sub">监看文件</span>
            </button>

            <div class="mi-sep" role="separator"></div>

            <!--
              「导入原文字幕 / 导入译文字幕」已从本菜单删除（G7）：
              核对台右侧检查器的译文轨操作里已有「导入译文」（上下文更强：贴着那一轨），
              主进程「字幕与代理」菜单也还有同名项。顶栏再放一份就是第三个入口。
              导入原文仍可从转写页「已有字幕」卡与导入页进入。
            -->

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

      <span class="tb-sep"></span>
    {/if}

    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={undo}
      disabled={!undoInfo.label}
      title={undoInfo.label ? `撤回：${undoInfo.label}（⌘Z）` : '没有可撤回的操作'}
      ariaLabel="撤回"
    >
      <Icon name="undo" size={14} />
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={redo}
      disabled={!redoInfo.label}
      title={redoInfo.label ? `重做：${redoInfo.label}（⇧⌘Z）` : '没有可重做的操作'}
      ariaLabel="重做"
    >
      <Icon name="redo" size={14} />
    </MacButton>

    <!-- 撤销历史（2026-12-10）：同样迁到 `PopoverControl`，理由见上面「⋯ 更多」的注释。
         2026-12-11 修：这里原来写的是单向 `open={cueHistory.open}` + 触发器的 `onclick={toggle}`，
         于是点击只翻转了原语自己的局部 open，`cueHistory.open` 永远是 false ——
         `toggleCueHistory()` / `loadCueHistory()` 从未被调用，面板一直显示空态
         （「还没有可回溯的操作」），而服务端其实记满了 50 步。必须 `bind:open`，
         并且触发器回调要走 store 的 `toggleCueHistory()`，否则打开时不会拉取。 -->
    <PopoverControl
      bind:open={cueHistory.open}
      align="right"
      width={310}
      variant="menu"
      panelClass="hist-panel"
      ariaLabel="撤销与重做历史"
      onclose={() => toggleCueHistory(false)}
    >
      {#snippet trigger({ open: isHistOpen })}
        <MacButton
          variant="ghost"
          size="sm"
          icon
          active={isHistOpen}
          ariaPressed={isHistOpen}
          onclick={() => toggleCueHistory()}
          title="撤销 / 重做历史（所有操作共用一条时间线，可点任意一步跳回）"
          ariaLabel="撤销历史"
        >
          <Icon name="history" size={14} />
        </MacButton>
      {/snippet}

      {#snippet children()}
        <div class="hist-panel-inner" role="dialog" aria-label="撤销与重做历史">
          <div class="hist-head">
            <span>撤销 / 重做历史</span>
            <span class="hist-sub">全部操作 {cueSteps}/50</span>
          </div>
          <div class="hist-list">
            <!-- 空态分三种，绝不混为一谈：读取中 / 读取失败（可重试）/ 真的没有历史。
                 2026-12-11 的 bug 就是「请求根本没发」被显示成「还没有可回溯的操作」，
                 把服务端 37 步说成 0 步，所以错误必须显式暴露出来。 -->
            {#if cueHistory.error}
              <div class="hist-empty hist-error">
                <span>读取历史失败：{cueHistory.error}</span>
                <button class="hist-retry" onclick={() => void loadCueHistory()}>重试</button>
              </div>
            {:else if !cueHistory.items.length}
              <div class="hist-empty">
                {cueHistory.loading ? '正在读取历史…' : '还没有可回溯的操作'}
              </div>
            {/if}
            {#each historyRows as row (row.index)}
              <button
                class="hist-item"
                class:current={row.item.state === 'current'}
                class:undone={row.item.state === 'undone'}
                onclick={() => {
                  void jumpCueHistory(row.item.id);
                  void loadChapters(true);
                }}
                title={row.item.state === 'current'
                  ? '当前状态'
                  : row.item.state === 'undone'
                    ? '点击重做到这一步'
                    : '点击回到这一步'}
              >
                <span class="hist-icon">
                  {#if row.item.state === 'current'}
                    <Icon name="check" size={10} />
                  {:else if row.item.state === 'undone'}
                    <Icon name="redo" size={10} />
                  {:else}
                    <Icon name="undo" size={10} />
                  {/if}
                </span>
                <span class="hist-label">{row.item.label}</span>
                <span class="hist-time">{clock(row.item.at)}</span>
              </button>
            {/each}
          </div>
          <div class="hist-foot">点任意一步回到该状态；⌘Z 撤回最近一次操作</div>
        </div>
      {/snippet}
    </PopoverControl>

    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={toggleAppearance}
      title={appearanceTitle}
      ariaLabel={appearanceTitle}
    >
      <Icon name={appearanceIcon} size={14} />
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      active={settingsNav.open}
      onclick={() => toggleSettings()}
      title="偏好设置（⌘,）"
      ariaLabel="偏好设置"
    >
      <Icon name="gear" size={14} />
    </MacButton>
    <!-- 检查器开关：**只在核对台显示**（G5）。
         旧代码在所有页面都占位，只是永远 disabled —— 一个永远点不动的死按钮。 -->
    {#if app.view === 'review'}
      <MacButton
        variant="ghost"
        size="sm"
        icon
        onclick={() => (app.inspectorOpen = !app.inspectorOpen)}
        title="显示/隐藏检查器（⌥⌘I）"
        ariaLabel="显示/隐藏检查器"
      >
        <Icon name="sidebar" size={14} />
      </MacButton>
    {/if}
  </div>
</header>

<style>
  .titlebar {
    position: relative;
    z-index: 30;
    height: var(--topbar-h);
    flex: 0 0 var(--topbar-h);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    /* 红绿灯是原生绘制的：标题栏横跨整窗（48px），恒定让出安全区。
       右侧 12px 是与窗口右缘的呼吸。 */
    padding: 0 var(--sp-3) 0 var(--tl-safe-x);
    box-shadow: inset 0 -0.5px 0 var(--line-2);
    background: var(--bg-toolbar);
    backdrop-filter: saturate(180%) blur(20px);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    -webkit-app-region: drag;
  }
  /* 只有**真正可点的东西**断开拖拽。不能一刀切成 `.titlebar > * { no-drag }`：
     那样片名、面包屑与它们之间的空白都不再能拖窗口，标题栏只剩几像素可以抓。
     （子组件里的按钮也要覆盖，所以用 :global。） */
  .titlebar :global(button),
  .titlebar :global(a),
  .titlebar :global(input),
  .titlebar :global(select),
  .titlebar :global(textarea) {
    -webkit-app-region: no-drag;
  }
  .titlebar > :global(.sb-toggle) {
    flex: 0 0 auto;
  }

  .doc {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
    flex: 0 1 auto;
  }
  .doc-title {
    font-size: var(--fs-body);
    font-weight: 600;
    letter-spacing: -0.005em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 260px;
  }

  /* 面包屑是标题栏唯一的导航信息：页名 / 状态，居中且可省略 */
  .crumb {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    padding: 0 var(--sp-2);
  }
  .crumb-current {
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .crumb-note {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .top-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }

  .tb-sep {
    width: 1px;
    height: 16px;
    background: var(--line);
    flex: 0 0 1px;
  }

  .titlebar .btn.on {
    background: var(--accent-soft);
    color: var(--accent);
  }

  /* 代理压制在后台跑：标题栏常驻一条紧凑进度条，切到别的页面也看得见 */
  .proxy-chip {
    display: flex;
    align-items: center;
    gap: 6px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 11px;
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .pc-label {
    font-weight: 600;
  }
  .pc-track {
    width: 40px;
    height: 3px;
    border-radius: 2px;
    background: var(--fill-strong);
    overflow: hidden;
  }
  .pc-track > i {
    display: block;
    height: 100%;
    border-radius: 2px;
    background: var(--accent);
    transition: width 320ms var(--ease);
  }
  .proxy-chip b {
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    min-width: 28px;
    text-align: right;
  }

  /* 顶栏动作按钮统一走 `MacButton variant="toolbar"`（G6）。
     这里只留两个窄窗收窄用的钩子：`.act-label` 收成图标，`.top-act` 固定成方块。 */
  .titlebar :global(.top-act) {
    width: auto;
  }
  .titlebar :global(.more) {
    font-size: 15px;
    line-height: 1;
    color: var(--ink-2);
  }

  /* 「清理标点」的触发按钮还在这条 flex 里；面板本身已经 portal 出去了
     （`PunctCleanPanel` 用 `use:anchorPopover`）。
     「⋯ 更多」与「撤销历史」的触发器和面板都由 `PopoverControl` 包住，
     不再需要 `.more-wrap` / `.history-wrap` 这两层 relative 包裹。 */
  .punct-wrap {
    position: relative;
    display: flex;
    align-items: center;
  }
  .more-menu-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
    -webkit-app-region: no-drag;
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

  /* 位置 / 层级 / 外框由 `PopoverControl` 给；这里只排内容。 */
  .hist-panel-inner {
    width: 310px;
    max-width: 100%;
    max-height: min(420px, 64vh);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    -webkit-app-region: no-drag;
  }
  .hist-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 10px var(--sp-3) var(--sp-2);
    font-size: 12.5px;
    font-weight: 600;
    border-bottom: 1px solid var(--line);
  }
  .hist-sub {
    font-size: 11px;
    font-weight: 400;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .hist-list {
    overflow-y: auto;
    padding: var(--sp-1);
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .hist-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 5px 7px;
    border-radius: 4px;
    text-align: left;
    cursor: pointer;
  }
  .hist-item:hover {
    background: var(--row-hover);
  }
  .hist-item.current {
    background: var(--accent-soft);
    cursor: default;
  }
  .hist-item.current .hist-label {
    color: var(--accent-text);
    font-weight: 600;
  }
  .hist-item.undone {
    opacity: 0.55;
  }
  .hist-icon {
    width: 16px;
    flex: 0 0 16px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
  }
  .hist-item.current .hist-icon {
    color: var(--accent);
  }
  .hist-label {
    flex: 1;
    min-width: 0;
    font-size: 12.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hist-time {
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .hist-empty {
    padding: 18px var(--sp-3);
    text-align: center;
    font-size: 12.5px;
    color: var(--ink-3);
  }
  /* 读取失败：文案要能换行（带服务端 detail），重试按钮贴着它 */
  .hist-error {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
    color: var(--danger);
    overflow-wrap: anywhere;
  }
  .hist-retry {
    appearance: none;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 11.5px;
    padding: 3px 10px;
    border-radius: 6px;
    cursor: pointer;
  }
  .hist-retry:hover {
    background: var(--row-hover);
  }
  .hist-foot {
    padding: var(--sp-2) var(--sp-3) 9px;
    border-top: 1px solid var(--line);
    font-size: 11px;
    color: var(--ink-3);
  }

  /* 监看画面状态：只读 Badge，和片名同一行。
     2026-12 起它**不再可点**（原先是隐藏点击开访达），所以这里没有 hover、
     没有 focus 环、没有 cursor: pointer —— 只剩形状与间距的微调。 */
  .titlebar :global(.proxy-state) {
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
  .proxy-state.ready {
    color: var(--success);
  }
  .proxy-state.ready .ps-dot {
    opacity: 1;
  }
  .proxy-state.warn {
    color: var(--warn);
  }
  .proxy-state.busy {
    color: var(--accent-text);
    border-color: var(--accent-line);
  }

  /* 窄窗：先收动作文字，保住面包屑与主路径。
     **规格不再收进窄窗**（G2 决策 #1 副作用二）：规格现在只活在片名的悬停气泡里，
     窄窗把规格整条 `display:none` 的话用户就完全看不到片长了。 */
  @media (max-width: 1240px) {
    .act-label {
      display: none;
    }
    .top-act {
      width: 26px;
      padding: 0;
      justify-content: center;
    }
  }  @media (max-width: 1040px) {
    .crumb-note {
      display: none;
    }
    .doc-title {
      max-width: 150px;
    }
  }
  @media (max-width: 900px) {
    .titlebar {
      gap: 6px;
      padding-right: 10px;
    }
    .doc {
      display: none;
    }
  }
</style>
