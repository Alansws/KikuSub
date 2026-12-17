<script lang="ts">
  /**
   * 窗口标题栏（48px，横跨整窗）。
   *
   * 2026-12-16 · Stage 4A 顶栏瘦身：标题栏只承担**全局**信息与动作——
   *   左：侧栏开关 + 文件名；中：单行页名（+ 一句状态）；
   *   右：撤销 / 重做 / 历史 ｜ 外观 / 设置 / 检查器开关。
   * 页面级操作（引擎选择、清理标点、导出、⋯ 更多、监看来源徽标）回到各自页面头部，
   * 核对台那组见 `components/review/ReviewHeader.svelte`。代理压制进度由底栏任务胶囊
   * 承担（StatusBar 的「压制代理 NN%」），标题栏不再重复一条进度条。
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
  import SidebarToggle from './SidebarToggle.svelte';
  import { MacButton, PopoverControl } from './ui';
  import {
    app,
    cueHistory,
    jumpCueHistory,
    loadCueHistory,
    redo,
    toggleCueHistory,
    undo,
  } from '../lib/store.svelte';
  import { loadChapters } from '../lib/chapters.svelte';
  import { lexicon, redoLexicon, undoLexicon } from '../lib/lexicon.svelte';
  import { redoStyleMemory, styleMemory, undoStyleMemory } from '../lib/styleMemory.svelte';
  import { formatBytes, formatDuration } from '../lib/time';
  import { mediaSpecLine } from '../lib/mediaSpec';
  import { stageOf } from '../lib/viewMeta';
  import { settingsNav, toggleSettings } from '../lib/settings/nav.svelte';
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

  /**
   * 媒体规格：全站**唯一**的常驻出口是片名的悬停气泡。
   *
   * 2026-12 前端优化 · G1/G2：旧代码在顶栏、底栏、导出页三处各拼一份规格，
   * 而且帧率一处 `toFixed(3)` 一处 `Math.round`，同屏出现 `29.970 fps` 与 `30fps`。
   * 现在统一走 `lib/mediaSpec.ts`：底栏那份按决策 #1 删除，顶栏只留悬停气泡。
   */
  const mediaSpecLineText = $derived(mediaSpecLine(app.media));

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
        return '时间轴锁定 · 条数不变';
      case 'reshape':
        return '会改条数与时间码';
      case 'translate':
        return '译文平行轨 · 不改原文';
      case 'export':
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

  // 统一历史：字幕 / 译文 / 质检 / 导出设置 / AI 草稿共用一个 cursor。
  // 个人词库与风格校准库各自维护独立的 50 步撤销栈（与 App.svelte ⌘Z 口径一致）：
  // 在对应页面时，全局顶栏的撤销 / 重做直连各自独立栈。
  const inLexicon = $derived(app.view === 'lexicon');
  const inStyle = $derived(app.view === 'style');
  const undoInfo = $derived(
    inLexicon
      ? { label: lexicon.canUndo ? lexicon.undoLabel || '上一步' : '' }
      : inStyle
        ? { label: styleMemory.history.can_undo ? styleMemory.history.undo_label || '上一步' : '' }
        : { label: app.canUndo ? app.undoLabel || '上一步' : '' },
  );
  const redoInfo = $derived(
    inLexicon
      ? { label: lexicon.canRedo ? lexicon.redoLabel || '下一步' : '' }
      : inStyle
        ? { label: styleMemory.history.can_redo ? styleMemory.history.redo_label || '下一步' : '' }
        : { label: app.canRedo ? app.redoLabel || '下一步' : '' },
  );
  function doUndo() {
    if (inLexicon) void undoLexicon();
    else if (inStyle) void undoStyleMemory();
    else undo();
  }
  function doRedo() {
    if (inLexicon) void redoLexicon();
    else if (inStyle) void redoStyleMemory();
    else redo();
  }
  const cueSteps = $derived(Math.max(0, cueHistory.cursor));
  const historyRows = $derived(
    cueHistory.items.map((item) => ({ item, index: item.id })).reverse(),
  );
</script>

<header class="titlebar">
  <SidebarToggle />
  <span class="tb-sep tb-sep-lead"></span>

  <div class="doc" title={docTitle}>
    <span class="doc-title">{app.media?.name ?? 'KikuSub'}</span>
  </div>

  <!-- 我在哪：页名 + 这一页的状态。居中，是标题栏唯一的「导航」信息。
       段号（04 /）已删（G4）：侧栏已经用文字分组，顶栏再写一遍数字是双份信息。 -->
  <div class="crumb">
    <span class="crumb-current">{crumb.label}</span>
    {#if crumbNote}
      <span class="crumb-note">{crumbNote}</span>
    {/if}
  </div>

  <div class="top-actions">
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={doUndo}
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
      onclick={doRedo}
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
    {#if !inLexicon && !inStyle}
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
                    void jumpCueHistory(row.item.id).then(() => loadChapters(true));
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
    {/if}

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
      data-settings-toggle=""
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

  /* 窄窗：保住面包屑与全局工具组。 */
  @media (max-width: 1040px) {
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
