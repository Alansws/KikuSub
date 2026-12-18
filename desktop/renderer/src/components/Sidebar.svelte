<script lang="ts">
  /**
   * 侧栏：三段导航（01 准备 / 02 核对 / 03 交付）+ 底部工具页。
   *
   * 名字与分组来自 `lib/viewMeta.ts`——那里是唯一来源，标题栏面包屑、
   * 主进程菜单、快捷键面板都读同一份，避免「侧栏叫锁轴润色、菜单还叫润色」。
   *
   * 段内顺序与 ⌘1–⌘8 绑死，不按拼音重排。
   */
  import Icon from './Icon.svelte';
  import { app, setView } from '../lib/store.svelte';
  import { isAiView } from '../lib/aiTab';
  import { openAiPolish } from '../lib/aiTab.svelte';
  import {
    isSidebarGroupCollapsed,
    sidebarPrefs,
    toggleSidebar,
    toggleSidebarGroup,
  } from '../lib/sidebarPrefs.svelte';
  import { dual } from '../lib/dualReview.svelte';
  import { glossary } from '../lib/glossary.svelte';
  import { lexicon } from '../lib/lexicon.svelte';
  import { prompts } from '../lib/promptStore.svelte';
  import { styleMemory } from '../lib/styleMemory.svelte';
  import { NAV_GROUPS, UTILITY_ITEMS } from '../lib/viewMeta';
  import { FIXED_SHORTCUTS, comboOf, formatCombo } from '../lib/shortcuts.svelte';
  import { settingsNav, toggleSettings } from '../lib/settings/nav.svelte';
  import appIcon from '../assets/app-icon.png';

  /**
   * 每个页面当前的按键提示。
   *
   * **不写死字符串**（2026-12-11 · Wave 3）：用户在快捷键面板里把「核对台」改成
   * `⌥3` 之后，侧栏与 tooltip 必须立刻跟着变；旧实现把 `⌘1`..`⌘9` 写死在
   * `viewMeta.ts`，改键后两处各说各话。设置页的 `⌘,` 来自固定键表。
   */
  /** 固定键（菜单 / 系统）的展示文案：`system.settings` → `⌘,`。 */
  const FIXED_COMBOS: Record<string, string> = Object.fromEntries(
    FIXED_SHORTCUTS.map((item) => [item.id, formatCombo(item.combo)]),
  );

  const KEY_IDS: Record<string, string> = {
    import: 'view.import',
    transcribe: 'view.transcribe',
    review: 'view.review',
    dual: 'view.dual',
    polish: 'view.polish',
    translate: 'view.translate',
    export: 'view.export',
    lexicon: 'view.lexicon',
    style: 'view.style',
    settings: 'system.settings',
  };

  function keyOf(view: string): string {
    const id = KEY_IDS[view];
    if (!id) return '';
    // 固定键不在可自定义表里（`comboOf` 对它返回空串），直接查固定表。
    if (id.startsWith('system.')) return FIXED_COMBOS[id] ?? '';
    const combo = comboOf(id);
    return combo ? formatCombo(combo) : '';
  }

  /** 右侧计数：有数据时显示，为 0 留空。 */
  function countOf(view: string): string {
    if (view === 'review' && app.cues.length) return String(app.cues.length);
    if (view === 'dual' && dual.exists) return String(dual.stats?.badge ?? 0);
    if (view === 'lexicon' && lexicon.cards.length) return String(lexicon.cards.length);
    if (view === 'glossary' && glossary.entries.length) return String(glossary.entries.length);
    if (view === 'style' && styleMemory.examples.length) return String(styleMemory.examples.length);
    if (view === 'prompts' && prompts.items.length) return String(prompts.items.length);
    return '';
  }

  /**
   * 鼠标 / 触控点击侧栏时不让按钮拿到焦点（彻底杜绝鼠标点击后残留焦点外框），
   * 同时先把其他正在编辑的输入框失焦以提交草稿。纯键盘 Tab 导航仍正常触发 :focus-visible。
   */
  function onItemPointerDown(e: PointerEvent) {
    if (e.pointerType !== 'mouse' && e.pointerType !== 'touch') return;
    const active = document.activeElement;
    if (active instanceof HTMLElement && active !== e.currentTarget && !active.closest('.sidebar')) {
      active.blur();
    }
    e.preventDefault();
  }

  function isActive(view: string): boolean {
    if (view === 'settings') return settingsNav.open;
    if (view === 'polish') return isAiView(app.view);
    return app.view === view;
  }

  function activateItem(view: string) {
    if (view === 'settings') {
      toggleSettings();
      return;
    }
    // 「AI 润色」背后是两个子页签：侧栏只负责「回到上次停的那一页」，
    // 一律落到 polish 会把在重排断句里改到一半的人扔回初始态。
    if (view === 'polish') {
      openAiPolish();
      return;
    }
    setView(view as any);
  }
</script>

<aside class="sidebar" class:collapsed={sidebarPrefs.collapsed}>
  <div class="sb-brand" aria-label="KikuSub 字幕工作台">
    <img class="brand-mark" src={appIcon} width="20" height="20" alt="" aria-hidden="true" />
    <span class="brand-text">
      <span class="brand-name">KikuSub</span>
    </span>
  </div>

  <nav class="sb-nav" aria-label="工作阶段">
    {#each NAV_GROUPS as group, idx (group.stage)}
      <div class="sb-group">
        {#if idx > 0}
          <div class="sb-rail-sep" aria-hidden="true"></div>
        {/if}
        <button
          type="button"
          class="sb-label-btn"
          aria-expanded={!isSidebarGroupCollapsed(group.stage)}
          onpointerdown={onItemPointerDown}
          onclick={() => toggleSidebarGroup(group.stage)}
        >
          <span>{group.label}</span>
          <span
            class="sb-chevron"
            class:collapsed={isSidebarGroupCollapsed(group.stage)}
            aria-hidden="true"
          >
            <Icon name="chevron-down" size={10} />
          </span>
        </button>
        <div class="sb-group-items" class:is-collapsed={isSidebarGroupCollapsed(group.stage)}>
          {#each group.items as item (item.view)}
            <button
              class="sb-item"
              class:active={isActive(item.view)}
              class:has-key={Boolean(keyOf(item.view))}
              onpointerdown={onItemPointerDown}
              onclick={() => activateItem(item.view)}
              title={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
              aria-label={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
              aria-current={isActive(item.view) ? 'page' : undefined}
            >
              <span class="ico"><Icon name={item.icon} /></span>
              <span class="sb-text">{item.label}</span>
              {#if item.view === 'dual' && dual.exists && (dual.stats?.badge ?? 0) > 0}
                <span class="sb-dot" aria-hidden="true"></span>
              {/if}
              <!-- 右侧单槽元信息轨：计数与快捷键同格右对齐，悬停/聚焦有快捷键项时平滑切换，
                   消除无快捷键项与有快捷键项之间的 28px 错位。 -->
              <span class="sb-meta">
                {#if countOf(item.view)}
                  <span
                    class="sb-count"
                    class:alt={item.view === 'dual'}
                    title={item.view === 'dual'
                      ? `待复核的分歧区段数（${dual.stats?.block_rows ?? 0} 行分歧，同一处断句漂移只算一段）`
                      : ''}
                  >
                    {countOf(item.view)}
                  </span>
                {/if}
                {#if keyOf(item.view)}
                  <kbd class="sb-key" aria-hidden="true">{keyOf(item.view)}</kbd>
                {/if}
              </span>
            </button>
          {/each}
        </div>
      </div>
    {/each}
  </nav>

  <div class="sb-spacer"></div>

  <nav class="sb-foot" aria-label="资源库">
    <div class="sb-rail-sep" aria-hidden="true"></div>
    <button
      type="button"
      class="sb-label-btn"
      aria-expanded={!isSidebarGroupCollapsed('utility')}
      onpointerdown={onItemPointerDown}
      onclick={() => toggleSidebarGroup('utility')}
    >
      <span>资源库</span>
      <span
        class="sb-chevron"
        class:collapsed={isSidebarGroupCollapsed('utility')}
        aria-hidden="true"
      >
        <Icon name="chevron-down" size={10} />
      </span>
    </button>
    <div class="sb-group-items" class:is-collapsed={isSidebarGroupCollapsed('utility')}>
      {#each UTILITY_ITEMS as item (item.view)}
        <button
          class="sb-item"
          class:active={isActive(item.view)}
          class:has-key={Boolean(keyOf(item.view))}
          onpointerdown={onItemPointerDown}
          onclick={() => activateItem(item.view)}
          title={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
          aria-label={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
          aria-current={item.view !== 'settings' && isActive(item.view) ? 'page' : undefined}
          data-settings-toggle={item.view === 'settings' ? '' : undefined}
        >
          <span class="ico"><Icon name={item.icon} /></span>
          <span class="sb-text">{item.label}</span>
          <span class="sb-meta">
            {#if countOf(item.view)}
              <span
                class="sb-count"
                title={item.view === 'style'
                  ? '风格校准库里的样本数'
                  : item.view === 'glossary'
                    ? '当前工程专名词条数'
                    : item.view === 'prompts'
                      ? '提示词模板数'
                      : '词库里的词条数'}
              >
                {countOf(item.view)}
              </span>
            {/if}
            {#if keyOf(item.view)}
              <kbd class="sb-key" aria-hidden="true">{keyOf(item.view)}</kbd>
            {/if}
          </span>
        </button>
      {/each}
    </div>
  </nav>

  <button
    type="button"
    class="sb-edge-hit"
    tabindex="-1"
    aria-label={sidebarPrefs.collapsed ? '展开侧边栏' : '收起侧边栏'}
    title="双击展开或收起侧边栏"
    ondblclick={toggleSidebar}
  ></button>
</aside>

<style>
  .sidebar {
    position: relative;
  }
  .sb-brand {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: var(--sp-1) var(--sp-2) var(--sp-3);
    color: var(--ink);
  }
  .brand-mark {
    display: block;
    width: 20px;
    height: 20px;
    flex: 0 0 20px;
    border-radius: 5px;
    overflow: hidden;
    user-select: none;
    -webkit-user-drag: none;
  }
  .brand-name {
    display: block;
    font-size: 13.5px;
    font-weight: 650;
    letter-spacing: -0.01em;
    line-height: 1.1;
  }

  .sb-nav {
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow-y: auto;
  }
  .sb-group + .sb-group {
    margin-top: var(--sp-3);
  }
  .sb-rail-sep {
    display: none;
  }
  /* Finder / Pro Apps 风格可折叠分组标题：11px 披露行 */
  .sb-label-btn {
    appearance: none;
    border: 0;
    background: transparent;
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 var(--sp-2) var(--sp-1);
    border-radius: var(--rad-control);
    font-family: var(--font-sans);
    font-size: var(--fs-label);
    font-weight: 600;
    line-height: 15px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
    cursor: pointer;
    transition: color var(--dur) var(--ease);
  }
  .sb-label-btn:hover {
    color: var(--ink-2);
  }
  .sb-label-btn:focus {
    outline: none;
  }
  .sb-label-btn:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }
  .sb-chevron {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    opacity: 0;
    transition:
      opacity var(--dur) var(--ease),
      transform var(--dur) var(--ease);
  }
  .sb-label-btn:hover .sb-chevron,
  .sb-label-btn:focus-visible .sb-chevron,
  .sb-chevron.collapsed {
    opacity: 0.7;
  }
  .sb-chevron.collapsed {
    transform: rotate(-90deg);
  }
  .sb-group-items {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sb-group-items.is-collapsed {
    display: none;
  }

  .sb-item {
    appearance: none;
    border: 0;
    background: transparent;
    height: 28px;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-ui);
    text-align: left;
    outline: none;
    transition:
      background var(--dur) var(--ease),
      color var(--dur) var(--ease);
  }
  .sb-item:hover {
    background: var(--fill);
    color: var(--ink);
  }
  /* 选中：无边框柔和半透明圆角填充（DESIGN.md §4.2） */
  .sb-item.active {
    background: var(--sb-active-bg);
    color: var(--accent-text);
    font-weight: 600;
  }
  .sb-item:focus {
    outline: none;
    box-shadow: none;
  }
  .sb-item:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }
  .ico {
    width: 16px;
    height: 16px;
    flex: 0 0 16px;
    color: var(--ink-3);
    display: grid;
    place-items: center;
  }
  .ico :global(svg) {
    stroke-width: 1.6;
  }
  .sb-item:hover .ico {
    color: var(--ink-2);
  }
  .sb-item.active .ico {
    color: var(--accent-text);
  }
  .sb-item.active .ico :global(svg) {
    stroke-width: 1.75;
  }
  .sb-text {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* 右侧元信息轨：单槽网格叠加计数与快捷键并严格右对齐 */
  .sb-meta {
    flex: 0 0 auto;
    display: grid;
    align-items: center;
    justify-items: end;
    min-height: 16px;
  }
  .sb-meta > .sb-count,
  .sb-meta > .sb-key {
    grid-area: 1 / 1;
  }
  .sb-count {
    text-align: right;
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 16px;
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
    transition: opacity var(--dur) var(--ease);
  }
  .sb-item.active .sb-count {
    color: var(--accent-text);
    opacity: 0.85;
    font-weight: 500;
  }
  .sb-count.alt {
    min-width: 18px;
    padding: 0 5px;
    height: 16px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  /* 快捷键与计数同格右对齐：平时隐形且不向外顶宽，仅在有快捷键项悬停/聚焦时平滑切换 */
  .sb-key {
    white-space: nowrap;
    text-align: right;
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur) var(--ease);
  }
  .sb-item.has-key:hover .sb-count,
  .sb-item.has-key:focus-visible .sb-count {
    opacity: 0;
  }
  .sb-item.has-key:hover .sb-key,
  .sb-item.has-key:focus-visible .sb-key {
    opacity: 1;
  }
  .sb-item.active.has-key:hover .sb-key,
  .sb-item.active.has-key:focus-visible .sb-key {
    color: var(--accent-text);
    opacity: 0.78;
  }

  .sb-dot {
    display: none;
    position: absolute;
    top: 5px;
    right: 5px;
    width: 5px;
    height: 5px;
    border-radius: var(--rad-pill);
    background: var(--accent-ui);
    pointer-events: none;
  }

  .sb-spacer {
    flex: 1;
    min-height: var(--sp-3);
  }
  .sb-foot {
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sidebar.collapsed .sb-foot {
    border-top: 0;
    padding-top: 0;
  }

  .sb-edge-hit {
    appearance: none;
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    width: 6px;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: col-resize;
  }
  .sb-edge-hit::after {
    content: '';
    position: absolute;
    top: var(--sp-2);
    bottom: var(--sp-2);
    right: 0;
    width: 1.5px;
    background: var(--accent-line);
    opacity: 0;
    transition: opacity var(--dur) var(--ease);
    pointer-events: none;
  }
  .sb-edge-hit:hover::after {
    opacity: 1;
  }

  /* 紧凑模式（≤900px）：组件样式排在 app.css 之后，32×32 正方、角标与折叠兜底放这里才生效。 */
  @media (max-width: 900px) {
    .sb-brand {
      justify-content: center;
      gap: 0;
      padding: var(--sp-1) 0 var(--sp-3);
    }
    .brand-text,
    .brand-name,
    .sb-label-btn,
    .sb-meta,
    .sb-text,
    .sb-key {
      display: none;
    }
    .sb-rail-sep {
      display: block;
      width: 18px;
      height: 1px;
      margin: var(--sp-2) auto;
      background: var(--line-2);
    }
    .sb-group + .sb-group {
      margin-top: 0;
    }
    .sb-foot {
      border-top: 0;
      padding-top: 0;
    }
    .sb-group-items,
    .sb-group-items.is-collapsed {
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .sb-item {
      width: 32px;
      height: 32px;
      margin: 0 auto;
      padding: 0;
      gap: 0;
      justify-content: center;
      position: relative;
    }
    .sb-dot {
      display: block;
    }
  }
</style>
