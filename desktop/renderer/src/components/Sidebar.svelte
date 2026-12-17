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
  import { sidebarPrefs } from '../lib/sidebarPrefs.svelte';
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

  /** 右侧计数：只给「有东西可数」的两页，其余留空。 */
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
      <span class="brand-sub">字幕工作台</span>
    </span>
  </div>

  <nav class="sb-nav" aria-label="工作阶段">
    {#each NAV_GROUPS as group (group.stage)}
      <div class="sb-group">
        <div class="sb-label">{group.label}</div>
        {#each group.items as item (item.view)}
          <button
            class="sb-item"
            class:active={isActive(item.view)}
            onpointerdown={onItemPointerDown}
            onclick={() => activateItem(item.view)}
            title={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
            aria-label={keyOf(item.view) ? `${item.label}（${keyOf(item.view)}）` : item.label}
            aria-current={isActive(item.view) ? 'page' : undefined}
          >
            <span class="ico"><Icon name={item.icon} /></span>
            <span class="sb-text">{item.label}</span>
            <!-- 右侧两轨（Stage 4A）：计数常驻自己的槽位，快捷键独立占最右槽位，
                 两者不再互相顶掉；快捷键在悬停 / 聚焦时浮现（工具组常驻）。 -->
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
    {/each}
  </nav>

  <div class="sb-spacer"></div>

  <nav class="sb-foot" aria-label="资源库">
    <div class="sb-label">资源库</div>
    {#each UTILITY_ITEMS as item (item.view)}
      <button
        class="sb-item"
        class:active={isActive(item.view)}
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
  </nav>
</aside>

<style>
  .sb-brand {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: var(--sp-1) var(--sp-2) var(--sp-4);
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
  .brand-sub {
    display: block;
    font-size: 11px;
    color: var(--ink-3);
    margin-top: 2px;
    letter-spacing: 0.02em;
  }

  .sb-nav {
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow-y: auto;
  }
  .sb-group + .sb-group {
    margin-top: var(--sp-4);
  }
  /* Finder / Pro Apps 风格分组标题：克制 11px，无装饰性编号 */
  .sb-label {
    display: flex;
    align-items: center;
    padding: 0 10px var(--sp-1);
    font-family: var(--font-sans);
    font-size: 11px;
    font-weight: 600;
    line-height: 15px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }

  .sb-item {
    appearance: none;
    border: 0;
    background: transparent;
    height: var(--row-h);
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 0 10px;
    border-radius: var(--rad-control);
    color: var(--ink-2);
    font: inherit;
    font-size: 13px;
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
  /* 右侧元信息轨：计数与快捷键各占一槽，互不覆盖 */
  .sb-meta {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .sb-count {
    min-width: 16px;
    text-align: right;
    font-family: var(--font-mono);
    font-size: 11px;
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
  }
  .sb-item.active .sb-count {
    color: var(--accent-text);
    opacity: 0.78;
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

  /* 快捷键固定占最右一槽（min-width 给 ⌘1 / ⌘, 留够宽度，悬停不抖）；
     导航分组统一悬停 / 聚焦浮现（含激活项，常驻会变成一片杂音），工具组常驻；
     计数始终留在自己左侧的槽位，两者互不顶替。 */
  .sb-key {
    min-width: 24px;
    text-align: right;
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
    opacity: 0;
    flex: 0 0 auto;
    transition: opacity var(--dur) var(--ease);
  }
  .sb-item:hover .sb-key,
  .sb-item:focus-visible .sb-key {
    opacity: 1;
  }
  .sb-item.active:hover .sb-key,
  .sb-item.active:focus-visible .sb-key {
    color: var(--accent-text);
    opacity: 0.78;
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
  .sb-foot .sb-item {
    height: 28px;
    font-size: var(--fs-sm);
  }
  .sb-foot .ico :global(svg) {
    width: 14px;
    height: 14px;
  }

  /* 紧凑模式（≤900px）：标签与快捷键的显隐在 app.css 统一处理，
     品牌文字这里收起——组件样式排在 app.css 之后，同一份规则放这里才生效。 */
  @media (max-width: 900px) {
    .sb-brand {
      justify-content: center;
      gap: 0;
      padding: var(--sp-2) 0 var(--sp-3);
    }
    .brand-name,
    .brand-sub,
    .sb-key {
      display: none;
    }
  }
</style>
