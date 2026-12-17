<script lang="ts">
  /**
   * 全局命令面板（⇧⌘P）：基于 DESIGN.md 原语与语义令牌的轻量面板。
   * 集中提供视图跳转、撤销/重做、外观切换、设置、词库检索与导出入口。
   */
  import { tick } from 'svelte';
  import Icon from './Icon.svelte';
  import { ModalSheet } from './ui';
  import { commandPalette } from '../lib/commandPalette.svelte';
  import { filterCommands, type CommandItem } from '../lib/commands';
  import { setAppearance } from '../lib/appearanceState.svelte';
  import { lexicon, openLexiconLookup, redoLexicon, undoLexicon } from '../lib/lexicon.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import { comboOf, formatCombo, shortcuts } from '../lib/shortcuts.svelte';
  import { toggleSidebar } from '../lib/sidebarPrefs.svelte';
  import { loadChapters } from '../lib/chapters.svelte';
  import { app, redo, setView, startExport, undo } from '../lib/store.svelte';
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
      { id: 'view.style', label: '前往：风格校准库', group: '视图', icon: 'sparkle', keywords: ['style', 'fengge', '校准'], shortcutText: sc('view.style'), run: () => setView('style') },
      { id: 'view.prompts', label: '前往：提示词库', group: '视图', icon: 'file', keywords: ['prompts', 'tishici', '模板'], run: () => setView('prompts') },
      { id: 'view.report', label: '前往：任务详报', group: '视图', icon: 'info', keywords: ['report', 'baogao', '诊断'], run: () => setView('report') },
      // 编辑与历史
      { id: 'edit.undo', label: '撤销上一步', group: '编辑', icon: 'undo', keywords: ['undo', 'chexiao'], shortcutText: '⌘Z', disabled: !canUndo, run: runUndo },
      { id: 'edit.redo', label: '重做下一步', group: '编辑', icon: 'redo', keywords: ['redo', 'chongzuo'], shortcutText: '⇧⌘Z', disabled: !canRedo, run: runRedo },
      // 工具与操作
      { id: 'tool.lexiconLookup', label: '速查个人词库', group: '工具', icon: 'search', keywords: ['lookup', 'sucha', '词典'], shortcutText: sc('lexicon.lookup'), run: () => openLexiconLookup() },
      { id: 'tool.exportNow', label: '开始导出成片', group: '工具', icon: 'export', keywords: ['render', 'burn', '开始导出'], disabled: !app.media || !app.cues.length, run: () => { setView('export'); void startExport(); } },
      { id: 'tool.settings', label: '打开偏好设置', group: '工具', icon: 'gear', keywords: ['settings', 'preferences', 'shezhi'], shortcutText: '⌘,', run: () => openSettings() },
      { id: 'tool.shortcuts', label: '打开键盘快捷键面板', group: '工具', icon: 'keyboard', keywords: ['shortcuts', 'keymap', 'kuaijiejian'], shortcutText: sc('shortcuts.open'), run: () => { shortcuts.open = true; } },
      { id: 'tool.toggleSidebar', label: '折叠 / 展开侧栏', group: '工具', icon: 'sidebar', keywords: ['sidebar', 'celan'], shortcutText: sc('global.toggleSidebar'), run: () => toggleSidebar() },
      { id: 'tool.toggleInspector', label: '显示 / 隐藏检查器', group: '工具', icon: 'sliders', keywords: ['inspector', 'jianchaqi'], run: () => { app.inspectorOpen = !app.inspectorOpen; } },
      // 外观
      { id: 'theme.auto', label: '外观：跟随系统', group: '外观', icon: 'monitor', keywords: ['appearance', 'system', 'auto'], run: () => setAppearance('auto') },
      { id: 'theme.light', label: '外观：浅色模式', group: '外观', icon: 'sun', keywords: ['appearance', 'light', 'qianse'], run: () => setAppearance('light') },
      { id: 'theme.dark', label: '外观：深色模式', group: '外观', icon: 'moon', keywords: ['appearance', 'dark', 'shense'], run: () => setAppearance('dark') },
    ];
  });

  const filtered = $derived(filterCommands(allCommands, query));

  $effect(() => {
    if (commandPalette.open) {
      query = '';
      activeIndex = 0;
      void tick().then(() => inputEl?.focus());
    }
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

<ModalSheet
  bind:open={commandPalette.open}
  title="命令面板"
  width={560}
  maxHeight="min(70vh, 480px)"
  onclose={close}
>
  <div class="cmd-root">
    <div class="cmd-input-row">
      <Icon name="search" size={14} />
      <input
        bind:this={inputEl}
        bind:value={query}
        type="text"
        class="cmd-input"
        placeholder="输入命令、视图或快捷键"
        aria-label="搜索命令"
        onkeydown={onInputKeydown}
      />
      <kbd class="cmd-esc">Esc</kbd>
    </div>
    <div class="cmd-list" bind:this={listEl} role="listbox" aria-label="命令列表">
      {#if filtered.length === 0}
        <div class="cmd-empty">没有匹配的命令</div>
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
                <Icon name={item.icon} size={14} />
              {/if}
              <span class="cmd-group">{item.group}</span>
              <span class="cmd-label">{item.label}</span>
            </span>
            {#if item.shortcutText}
              <kbd class="cmd-kbd">{item.shortcutText}</kbd>
            {/if}
          </button>
        {/each}
      {/if}
    </div>
  </div>
</ModalSheet>

<style>
  .cmd-root {
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .cmd-input-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    box-shadow: var(--input-shadow);
    color: var(--ink-3);
  }
  .cmd-input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--ink);
    font-size: var(--fs-md);
    line-height: 20px;
  }
  .cmd-input::placeholder {
    color: var(--ink-3);
  }
  .cmd-esc,
  .cmd-kbd {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 16px;
    padding: 1px 6px;
    border-radius: var(--rad-xs);
    background: var(--well);
    border: 1px solid var(--line);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cmd-list {
    max-height: 320px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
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
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    cursor: pointer;
    text-align: left;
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
  .cmd-group {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    min-width: 32px;
  }
  .cmd-label {
    font-size: var(--fs-sm);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
