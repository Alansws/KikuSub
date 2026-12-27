<script lang="ts">
  /**
   * 全局命令面板（⇧⌘P）：Spotlight / Raycast 风格居中浮层。
   * 集中提供视图跳转、撤销/重做、外观切换、设置、词库检索与导出入口。
   */
  import { tick } from 'svelte';
  import Icon from './Icon.svelte';
  import { IconButton } from './ui';
  import { commandPalette } from '../lib/commandPalette.svelte';
  import { condensed, toggleAutoPause, toggleSkipSilence } from '../lib/condensedState.svelte';
  import { filterCommands, type CommandItem } from '../lib/commands';
  import { setAppearance } from '../lib/appearanceState.svelte';
  import { lexicon, openLexiconLookup, redoLexicon, undoLexicon } from '../lib/lexicon.svelte';
  import { openRulesHub, rememberRulesTab } from '../lib/rulesTab.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import { comboOf, formatCombo, shortcuts } from '../lib/shortcuts.svelte';
  import { toggleSidebar } from '../lib/sidebarPrefs.svelte';
  import { loadChapters } from '../lib/chapters.svelte';
  import { app, exporter, redo, setView, startExport, undo } from '../lib/store.svelte';
  import { redoStyleMemory, styleMemory, undoStyleMemory } from '../lib/styleMemory.svelte';

  let query = $state('');
  let activeIndex = $state(0);
  let inputEl = $state<HTMLInputElement | null>(null);
  let listEl = $state<HTMLDivElement | null>(null);

  function close() {
    commandPalette.open = false;
  }

  function runUndo() {
    if (app.view === 'style') {
      void undoStyleMemory();
      return;
    }
    if (app.view === 'lexicon') {
      void undoLexicon();
      return;
    }
    void undo().then(() => loadChapters(true));
  }

  function runRedo() {
    if (app.view === 'style') {
      void redoStyleMemory();
      return;
    }
    if (app.view === 'lexicon') {
      void redoLexicon();
      return;
    }
    void redo().then(() => loadChapters(true));
  }

  function sc(id: string): string {
    const combo = comboOf(id);
    return combo ? formatCombo(combo) : '';
  }

  function displayLabel(label: string): string {
    return label.replace(/^前往：/, '');
  }

  function shortcutTokens(text: string): string[] {
    if (!text) return [];
    const mods = new Set(['⌃', '⌥', '⇧', '⌘']);
    const tokens: string[] = [];
    let rest = '';
    for (const ch of text) {
      if (mods.has(ch) && !rest) {
        tokens.push(ch);
      } else {
        rest += ch;
      }
    }
    if (rest) tokens.push(rest);
    return tokens;
  }

  const allCommands = $derived.by<CommandItem[]>(() => {
    const canUndo =
      app.view === 'style'
        ? styleMemory.history.can_undo
        : app.view === 'lexicon'
          ? lexicon.canUndo
          : app.canUndo;
    const canRedo =
      app.view === 'style'
        ? styleMemory.history.can_redo
        : app.view === 'lexicon'
          ? lexicon.canRedo
          : app.canRedo;

    return [
      // 视图切换
      { id: 'view.import', label: '前往：导入媒体', group: '视图', icon: 'tray', keywords: ['import', 'daoru', '媒体库'], shortcutText: sc('view.import'), run: () => setView('import') },
      { id: 'view.transcribe', label: '前往：转写', group: '视图', icon: 'wave', keywords: ['transcribe', 'zhuanxie', 'asr'], shortcutText: sc('view.transcribe'), run: () => setView('transcribe') },
      { id: 'view.review', label: '前往：核对台', group: '视图', icon: 'listcheck', keywords: ['review', 'heduitai', '时间轴'], shortcutText: sc('view.review'), run: () => setView('review') },
      { id: 'view.dual', label: '前往：双引擎复核', group: '视图', icon: 'rows', keywords: ['dual', 'shuangyinqing', 'diff'], shortcutText: sc('view.dual'), run: () => setView('dual') },
      { id: 'view.polish', label: '前往：AI 锁轴润色', group: '视图', icon: 'pencil', keywords: ['polish', 'runse', 'ai'], shortcutText: sc('view.polish'), run: () => setView('polish') },
      { id: 'view.reshape', label: '前往：AI 重排润色', group: '视图', icon: 'pencil', keywords: ['reshape', 'chongpai', '断句'], shortcutText: sc('view.reshape'), run: () => setView('reshape') },
      { id: 'view.translate', label: '前往：双语翻译', group: '视图', icon: 'quote', keywords: ['translate', 'fanyi', 'bilingual'], shortcutText: sc('view.translate'), run: () => setView('translate') },
      { id: 'view.export', label: '前往：导出', group: '视图', icon: 'export', keywords: ['export', 'daochu', '成片', 'srt'], shortcutText: sc('view.export'), run: () => setView('export') },
      { id: 'view.lexicon', label: '前往：个人词库', group: '视图', icon: 'book', keywords: ['lexicon', 'ciku', 'srs'], shortcutText: sc('view.lexicon'), run: () => setView('lexicon') },
      { id: 'view.rules', label: '前往：译制规范', group: '视图', icon: 'layers', keywords: ['rules', 'guifan', '专名术语库', '风格校准库', '提示词库'], shortcutText: sc('view.style'), run: () => openRulesHub() },
      { id: 'view.glossary', label: '前往：译制规范 · 本片专名', group: '视图', icon: 'layers', keywords: ['glossary', 'zhuanming', '专名术语库', '本片设定'], shortcutText: sc('view.glossary'), run: () => { rememberRulesTab('glossary'); setView('glossary'); } },
      { id: 'view.style', label: '前往：译制规范 · 译文风格', group: '视图', icon: 'sparkle', keywords: ['style', 'fengge', '校准', '风格校准库'], shortcutText: sc('view.styleDirect'), run: () => { rememberRulesTab('style'); setView('style'); } },
      { id: 'view.prompts', label: '前往：译制规范 · 提示词模板', group: '视图', icon: 'doc', keywords: ['prompts', 'tishici', '模板', '提示词库'], shortcutText: sc('view.prompts'), run: () => { rememberRulesTab('prompts'); setView('prompts'); } },
      { id: 'view.report', label: '前往：任务详报', group: '视图', icon: 'info', keywords: ['report', 'baogao', '诊断'], run: () => setView('report') },
      // 编辑与历史
      { id: 'edit.undo', label: '撤销上一步', group: '编辑', icon: 'undo', keywords: ['undo', 'chexiao'], shortcutText: '⌘Z', disabled: !canUndo, run: runUndo },
      { id: 'edit.redo', label: '重做下一步', group: '编辑', icon: 'redo', keywords: ['redo', 'chongzuo'], shortcutText: '⇧⌘Z', disabled: !canRedo, run: runRedo },
      // 工具与操作
      { id: 'tool.lexiconLookup', label: '速查个人词库', group: '工具', icon: 'search', keywords: ['lookup', 'sucha', '词典'], shortcutText: sc('review.lexicon'), run: () => openLexiconLookup() },
      { id: 'tool.exportNow', label: '开始导出成片', group: '工具', icon: 'export', keywords: ['render', 'burn', '开始导出'], disabled: !app.media || (exporter.track !== 'none' && !app.cues.length), run: () => { setView('export'); void startExport(); } },
      { id: 'tool.settings', label: '打开偏好设置', group: '工具', icon: 'gear', keywords: ['settings', 'preferences', 'shezhi'], shortcutText: '⌘,', run: () => openSettings() },
      { id: 'tool.shortcuts', label: '打开键盘快捷键面板', group: '工具', icon: 'keyboard', keywords: ['shortcuts', 'keymap', 'kuaijiejian'], shortcutText: sc('shortcuts.open'), run: () => { shortcuts.open = true; } },
      { id: 'tool.toggleSidebar', label: '折叠 / 展开侧栏', group: '工具', icon: 'sidebar', keywords: ['sidebar', 'celan'], shortcutText: sc('global.toggleSidebar'), run: () => toggleSidebar() },
      { id: 'tool.toggleInspector', label: '显示 / 隐藏检查器', group: '工具', icon: 'sliders', keywords: ['inspector', 'jianchaqi'], run: () => { app.inspectorOpen = !app.inspectorOpen; } },
      { id: 'tool.toggleCondensed', label: condensed.skipSilence ? '关闭浓缩播放' : '开启浓缩播放', group: '工具', icon: 'sliders', keywords: ['condensed', 'nongsuo', '浓缩', '跳过静音'], shortcutText: sc('review.toggleCondensed'), run: () => toggleSkipSilence() },
      { id: 'tool.toggleAutoPause', label: condensed.autoPauseAfterCue ? '关闭单句末停顿' : '开启单句末停顿', group: '工具', icon: 'sliders', keywords: ['autopause', 'juting', '句停', '单句末停顿'], shortcutText: sc('review.toggleAutoPause'), run: () => toggleAutoPause() },
      // 外观
      { id: 'theme.auto', label: '外观：跟随系统', group: '外观', icon: 'appearance-auto', keywords: ['appearance', 'system', 'auto'], run: () => setAppearance('auto') },
      { id: 'theme.light', label: '外观：浅色模式', group: '外观', icon: 'sun', keywords: ['appearance', 'light', 'qianse'], run: () => setAppearance('light') },
      { id: 'theme.dark', label: '外观：深色模式', group: '外观', icon: 'moon', keywords: ['appearance', 'dark', 'shense'], run: () => setAppearance('dark') },
    ];
  });

  const hasQuery = $derived(query.trim().length > 0);
  const filtered = $derived(filterCommands(allCommands, query));

  interface CommandSection {
    group: string;
    items: { item: CommandItem; index: number }[];
  }

  const groupedSections = $derived.by<CommandSection[]>(() => {
    const map = new Map<string, { item: CommandItem; index: number }[]>();
    filtered.forEach((item, index) => {
      let bucket = map.get(item.group);
      if (!bucket) {
        bucket = [];
        map.set(item.group, bucket);
      }
      bucket.push({ item, index });
    });
    return Array.from(map, ([group, items]) => ({ group, items }));
  });

  $effect(() => {
    if (commandPalette.open) {
      query = '';
      activeIndex = 0;
      void tick().then(() => inputEl?.focus());
    }
  });

  $effect(() => {
    if (!commandPalette.open) return;
    const onWinKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    };
    window.addEventListener('keydown', onWinKey, true);
    return () => window.removeEventListener('keydown', onWinKey, true);
  });

  $effect(() => {
    if (activeIndex >= filtered.length) {
      activeIndex = Math.max(0, filtered.length - 1);
    }
  });

  function execute(item: CommandItem | undefined) {
    if (!item || item.disabled) return;
    close();
    item.run();
  }

  function scrollActiveIntoView() {
    const el = listEl?.querySelector<HTMLElement>(`[data-cmd-idx="${activeIndex}"]`);
    el?.scrollIntoView({ block: 'nearest' });
  }

  function onInputKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (filtered.length) {
        activeIndex = (activeIndex + 1) % filtered.length;
        scrollActiveIntoView();
      }
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (filtered.length) {
        activeIndex = (activeIndex - 1 + filtered.length) % filtered.length;
        scrollActiveIntoView();
      }
      return;
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      execute(filtered[activeIndex]);
    }
  }
</script>

{#if commandPalette.open}
  <div
    class="cmd-scrim"
    role="presentation"
    onclick={(e) => {
      if (e.target === e.currentTarget) close();
    }}
  >
    <div class="cmd-panel" role="dialog" aria-modal="true" aria-label="命令面板">
      <div class="cmd-search-bar">
        <span class="cmd-search-icon" aria-hidden="true">
          <Icon name="search" size={16} />
        </span>
        <input
          bind:this={inputEl}
          bind:value={query}
          type="text"
          class="cmd-input"
          placeholder="输入命令、视图或快捷键"
          aria-label="搜索命令"
          onkeydown={onInputKeydown}
        />
        {#if query}
          <IconButton
            label="清空搜索"
            size="sm"
            onclick={() => {
              query = '';
              inputEl?.focus();
            }}
          >
            <Icon name="close" size={12} />
          </IconButton>
        {/if}
        <kbd class="cmd-esc">Esc</kbd>
      </div>

      <div class="cmd-list" bind:this={listEl} role="listbox" aria-label="命令列表">
        {#if filtered.length === 0}
          <div class="cmd-empty">没有匹配的命令</div>
        {:else if !hasQuery}
          {#each groupedSections as section (section.group)}
            <div class="cmd-sec-title">{section.group}</div>
            {#each section.items as entry (entry.item.id)}
              {@const item = entry.item}
              {@const i = entry.index}
              <button
                type="button"
                class="cmd-item"
                class:active={i === activeIndex}
                data-cmd-idx={i}
                role="option"
                aria-selected={i === activeIndex}
                disabled={item.disabled}
                onmouseenter={() => (activeIndex = i)}
                onclick={() => execute(item)}
              >
                <span class="cmd-item-left">
                  {#if item.icon}
                    <span class="cmd-item-icon" aria-hidden="true">
                      <Icon name={item.icon} size={14} />
                    </span>
                  {/if}
                  <span class="cmd-label">{displayLabel(item.label)}</span>
                </span>
                {#if item.shortcutText}
                  <span class="cmd-kbd-group" aria-hidden="true">
                    {#each shortcutTokens(item.shortcutText) as tok, ti (ti)}
                      <kbd class="cmd-key">{tok}</kbd>
                    {/each}
                  </span>
                {/if}
              </button>
            {/each}
          {/each}
        {:else}
          {#each filtered as item, i (item.id)}
            <button
              type="button"
              class="cmd-item"
              class:active={i === activeIndex}
              data-cmd-idx={i}
              role="option"
              aria-selected={i === activeIndex}
              disabled={item.disabled}
              onmouseenter={() => (activeIndex = i)}
              onclick={() => execute(item)}
            >
              <span class="cmd-item-left">
                {#if item.icon}
                  <span class="cmd-item-icon" aria-hidden="true">
                    <Icon name={item.icon} size={14} />
                  </span>
                {/if}
                <span class="cmd-label">{displayLabel(item.label)}</span>
                <span class="cmd-group-tag">{item.group}</span>
              </span>
              {#if item.shortcutText}
                <span class="cmd-kbd-group" aria-hidden="true">
                  {#each shortcutTokens(item.shortcutText) as tok, ti (ti)}
                    <kbd class="cmd-key">{tok}</kbd>
                  {/each}
                </span>
              {/if}
            </button>
          {/each}
        {/if}
      </div>

      <div class="cmd-foot">
        <span class="cmd-foot-hints">
          <span class="cmd-foot-hint"><kbd class="cmd-key cmd-key-xs">↑</kbd><kbd class="cmd-key cmd-key-xs">↓</kbd> 选择</span>
          <span class="cmd-foot-dot">·</span>
          <span class="cmd-foot-hint"><kbd class="cmd-key cmd-key-xs">↵</kbd> 执行</span>
          <span class="cmd-foot-dot">·</span>
          <span class="cmd-foot-hint"><kbd class="cmd-key cmd-key-xs">Esc</kbd> 关闭</span>
        </span>
        <span class="cmd-foot-count">共 {filtered.length} 项</span>
      </div>
    </div>
  </div>
{/if}

<style>
  .cmd-scrim {
    position: fixed;
    inset: 0;
    z-index: 220;
    background: var(--scrim);
    display: flex;
    justify-content: center;
    align-items: flex-start;
    padding: 13vh var(--sp-4) var(--sp-4);
  }
  .cmd-panel {
    width: min(580px, calc(100vw - var(--sp-8)));
    max-height: min(70vh, 480px);
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    animation: cmd-pop 140ms var(--ease) both;
  }
  @keyframes cmd-pop {
    from {
      opacity: 0;
      transform: translateY(-6px) scale(0.985);
    }
    to {
      opacity: 1;
      transform: translateY(0) scale(1);
    }
  }
  .cmd-search-bar {
    flex: 0 0 48px;
    height: 48px;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: 0 var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
  }
  .cmd-search-icon {
    display: inline-flex;
    align-items: center;
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .cmd-input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: var(--fs-body);
    line-height: 20px;
  }
  .cmd-input::placeholder {
    color: var(--ink-3);
  }
  .cmd-esc,
  .cmd-key {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 22px;
    height: 22px;
    padding: 0 6px;
    border-radius: 5px;
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow:
      0 1px 0 var(--line),
      inset 0 1px 0 color-mix(in srgb, #fff 55%, transparent);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-weight: 550;
    line-height: 1;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .cmd-esc {
    color: var(--ink-3);
  }
  .cmd-key-xs {
    min-width: 18px;
    height: 18px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-xs);
  }
  .cmd-kbd-group {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .cmd-list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .cmd-sec-title {
    padding: var(--sp-2) var(--sp-3) var(--sp-1);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .cmd-sec-title:first-child {
    padding-top: var(--sp-1);
  }
  .cmd-empty {
    padding: var(--sp-6) var(--sp-4);
    text-align: center;
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .cmd-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font-family: var(--font-sans);
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    cursor: pointer;
    text-align: left;
    transition: background var(--dur-fast) var(--ease);
  }
  .cmd-item.active {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .cmd-item:disabled {
    opacity: 0.42;
    cursor: default;
  }
  .cmd-item-left {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    color: inherit;
  }
  .cmd-item-icon {
    display: inline-flex;
    align-items: center;
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .cmd-item.active .cmd-item-icon {
    color: var(--accent-text);
  }
  .cmd-label {
    font-size: var(--fs-ui);
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cmd-group-tag {
    flex: 0 0 auto;
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 15px;
  }
  .cmd-item.active .cmd-group-tag {
    background: color-mix(in srgb, var(--accent) 16%, transparent);
    color: var(--accent-text);
  }
  .cmd-foot {
    flex: 0 0 32px;
    height: 32px;
    padding: 0 var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--paper);
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .cmd-foot-hints {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .cmd-foot-hint {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .cmd-foot-dot {
    opacity: 0.5;
  }
  .cmd-foot-count {
    font-variant-numeric: tabular-nums;
  }
</style>
