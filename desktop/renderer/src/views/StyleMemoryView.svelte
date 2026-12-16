<script lang="ts">
  /**
   * 风格校准库（一级独立页，2026-12-11 / Wave 2 重做）。
   *
   * 它解决的是「让 AI 越翻越像我要的味道」：把核对台里「AI 初译 vs 我的终稿」的
   * 对比沉淀成可检索的样本，再按当前批次动态注入翻译提示词。页面四段：
   *
   * 1. 页头：标题 + 常驻操作（从本片收割 / 粘贴导入 / 提炼规则 / 导出）；
   * 2. 录入卡：三列 **2 行自适应 textarea**（长句不横向裁切）+ 置顶星 + 主按钮，
   *    `⌘↵` 直接入库，成功后清空并焦点回填第一框；重复/更新都有明确 toast；
   * 3. 工具条：搜索（原文/反例/理想/备注/词锚）+ 分段（全部 / 黄金置顶 / 带反例）
   *    + 排序（最近更新 / 黄金优先 / 使用最多）；
   * 4. 对照清单：三列 + 底部元信息（来源 · 命中次数 · 另有 N 种译法），行内
   *    Hover 浮现置顶 / 编辑 / 复制 / 删除；底部「高频词译法偏好」是独立卡片。
   *
   * 状态与所有动作在 `lib/styleMemory.svelte.ts`（红线 11：不给 store 加行数），
   * 排序 / 搜索 / 近重复判定在纯模块 `lib/styleList.ts`（有单测）。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import {
    CheckBox,
    InsetGroup,
    MacButton,
    ModalSheet,
    PopoverControl,
    SegmentedControl,
    SelectControl,
    type SegmentOption,
  } from '../components/ui';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    activeExamples,
    activeTermPrefs,
    closeStyleEdit,
    closeStyleImport,
    copySelectedExamples,
    copyStyleEntry,
    copyVisibleExamples,
    createProfileAndTransfer,
    createStyleProfile,
    deleteSelectedExamples,
    deleteStyleEntry,
    exportStyleMemory,
    importStyleTriplets,
    loadStyleMemory,
    openStyleDistill,
    openStyleEdit,
    clearStyleSelect,
    moveSelectedExamples,
    openStyleHarvest,
    openStyleImport,
    pinSelectedExamples,
    recordCurrentPassRate,
    redoStyleMemory,
    selectStyleRange,
    toggleStyleSelectAll,
    undoStyleMemory,
    styleSources,
    toggleStyleSelect,
    removeStyleProfile,
    removeStyleTermPref,
    saveStyleEdit,
    saveStyleTermPref,
    setActiveStyleProfile,
    setStyleFilter,
    setStyleQuery,
    setStyleSort,
    styleMemory,
    submitStyleQuick,
    toggleStylePinned,
    transferExamples,
    visibleStyleExamples,
  } from '../lib/styleMemory.svelte';
  import { nearDuplicates, selectAllState, siblingCount, STYLE_FILTER_LABELS, STYLE_SORT_LABELS, type StyleFilterKey, type StyleSortKey } from '../lib/styleList';
  import { filmName } from '../lib/filmName';
  import { app } from '../lib/store.svelte';
  import type { StyleExample } from '../lib/api';

  let moreOpen = $state(false);
  let quickOpen = $state(false);
  let newProfileOpen = $state(false);
  let newProfileName = $state('');
  /** 防重入：回车提交后输入框被卸载会再触发一次 `blur`。 */
  let profileSaving = $state(false);
  let newProfileEl = $state<HTMLInputElement | null>(null);
  let termsOpen = $state(false);
  let termJp = $state('');
  let termPrefer = $state('');
  let termAvoid = $state('');
  let quickJpEl = $state<HTMLTextAreaElement | null>(null);
  /** 按来源影片筛（实测 52 条里 TRACK1 22 条、GVH-710 3 条）：`''` = 不筛。 */
  let sourceFilter = $state('');
  /** 批量条「移到 / 复制」弹层。 */
  let bulkMoveOpen = $state(false);
  let transferMode = $state<'move' | 'copy'>('move');
  let bulkNewGroup = $state('');
  let bulkCreating = $state(false);
  /** 行内快捷「移到 / 复制」弹层（当前打开的那一行 id；空串 = 都关着）。 */
  let rowMoveId = $state('');
  let rowTransferMode = $state<'move' | 'copy'>('move');
  let rowNewGroup = $state('');
  let rowCreating = $state(false);

  const allActive = $derived(activeExamples());
  /** 录入卡默认折叠；有草稿（或用户点开）才展开。 */
  const quickExpanded = $derived(
    quickOpen ||
      Boolean(
        styleMemory.quick.jp.trim() ||
          styleMemory.quick.bad_zh.trim() ||
          styleMemory.quick.good_zh.trim(),
      ),
  );
  /** 库里出现过的来源影片（按条数降序）。 */
  const sourceFilms = $derived(styleSources(allActive));
  const allVisible = $derived(visibleStyleExamples());
  const examples = $derived(
    sourceFilter
      ? allVisible.filter((row) => filmName(row.source) === sourceFilter)
      : allVisible,
  );
  const prefs = $derived(activeTermPrefs());
  const profiles = $derived(styleMemory.profiles);
  const stats = $derived(styleMemory.stats);
  /**
   * 顶栏统计必须按**当前分组**算（2026-12-14 / T2）。
   *
   * 旧实现直接读 `stats.examples / pinned / term_prefs`（全库聚合），于是切到一个
   * 刚建的空分组，顶上仍写着「52 条对比样本 · 12 黄金置顶」——用户据此以为新分组
   * 继承了默认库，实际列表是空的（列表用 `activeExamples()`，统计用全库，两套口径）。
   */
  const pinnedCount = $derived(allActive.filter((row) => row.pinned).length);
  /** 表头全选框的状态：全勾 / 半选 / 一个没勾（只按当前可见列表算）。 */
  const selectState = $derived(
    selectAllState(
      examples.map((row) => row.id),
      styleMemory.selectedIds,
    ),
  );
  const history = $derived(styleMemory.history);
  const passPercent = $derived(Math.round(stats.avg_pass_rate * 100));
  const profileOptions = $derived(
    profiles.map((row) => ({ value: row.id, label: row.name, title: row.description || row.name })),
  );
  const filterOptions: SegmentOption[] = [
    { value: 'all', label: STYLE_FILTER_LABELS.all, title: '不筛选' },
    { value: 'pinned', label: STYLE_FILTER_LABELS.pinned, title: '只看每批固定带入的黄金示范' },
    { value: 'with_bad', label: STYLE_FILTER_LABELS.with_bad, title: '只看带「✕ AI 不理想」反例的样本' },
  ];
  const sortOptions: { value: StyleSortKey; label: string }[] = (
    Object.keys(STYLE_SORT_LABELS) as StyleSortKey[]
  ).map((key) => ({ value: key, label: STYLE_SORT_LABELS[key] }));

  /** 顶部录入时的近重复提示（同原文、不同理想译文）。 */
  const quickDuplicates = $derived(
    nearDuplicates(allActive, { jp: styleMemory.quick.jp, good_zh: styleMemory.quick.good_zh }),
  );
  const editDuplicates = $derived(
    nearDuplicates(
      styleMemory.examples.filter(
        (row) => row.profile === (styleMemory.edit.profile || 'default'),
      ),
      {
        jp: styleMemory.edit.jp,
        good_zh: styleMemory.edit.good_zh,
        id: styleMemory.edit.id,
      },
    ),
  );
  const otherProfiles = $derived(profiles.filter((row) => row.id !== styleMemory.active));
  const transferOptions = [
    { value: 'move', label: '移动（原组移除）' },
    { value: 'copy', label: '复制（原组保留）' },
  ];

  /** 整行点击勾选（避开按钮 / 输入框 / 勾选框 / 行内操作区 / 划选文字）。 */
  function onRowClick(e: MouseEvent, id: string): void {
    const target = e.target as HTMLElement | null;
    if (
      target?.closest(
        'button, input, textarea, select, a, label, [role="checkbox"], .acts',
      )
    ) {
      return;
    }
    if (window.getSelection()?.toString().trim()) return;
    if (e.shiftKey) selectStyleRange(id);
    else toggleStyleSelect(id);
  }

  async function submitBulkNewGroup(close: () => void): Promise<void> {
    const name = bulkNewGroup.trim();
    if (bulkCreating || !name) return;
    bulkCreating = true;
    try {
      const ok = await createProfileAndTransfer([...styleMemory.selectedIds], name, transferMode);
      if (ok) {
        bulkNewGroup = '';
        close();
      }
    } finally {
      bulkCreating = false;
    }
  }

  async function submitRowNewGroup(rowId: string, close: () => void): Promise<void> {
    const name = rowNewGroup.trim();
    if (rowCreating || !name) return;
    rowCreating = true;
    try {
      const ok = await createProfileAndTransfer([rowId], name, rowTransferMode);
      if (ok) {
        rowNewGroup = '';
        close();
      }
    } finally {
      rowCreating = false;
    }
  }

  onMount(() => {
    void loadStyleMemory(true);
    // 打开风格库页也顺手记一次本片通过率（导出与切页之外的第三个时机）。
    void recordCurrentPassRate();
  });

  function pinLabel(row: StyleExample): string {
    return row.pinned ? '取消黄金置顶' : '置顶为黄金示范（每批固定带入）';
  }

  async function toggleProfileMenu() {
    newProfileOpen = true;
    newProfileName = '';
    await Promise.resolve();
    newProfileEl?.focus();
  }

  /**
   * 提交新建分组。
   *
   * 防重入是必须的：回车提交时输入框被卸载 → 触发 `blur` → 再进这里一次。
   * 老实现没有锁，两次都读到同一个 `newProfileName`，于是在磁盘上建出两个同名分组。
   * 顺序也很关键——**先**关面板并清空名字，再发请求：即便后续 `blur` 再来一次，
   * 名字已经空了，第二次直接返回。
   */
  async function commitProfile() {
    if (profileSaving || !newProfileOpen) return;
    const name = newProfileName.trim();
    if (!name) {
      cancelProfile();
      return;
    }
    profileSaving = true;
    newProfileOpen = false;
    newProfileName = '';
    try {
      await createStyleProfile(name);
    } finally {
      profileSaving = false;
    }
  }

  /** 取消：先清名字再关面板，避免卸载时 `blur` 拿着旧名字去建分组。 */
  function cancelProfile() {
    newProfileName = '';
    newProfileOpen = false;
  }

  async function confirmDeleteProfile() {
    if (styleMemory.active === 'default') return;
    const ok = await confirmSheet({
      title: '删除这个风格分组？',
      message: '分组里的样本不会删除，会归到「通用默认」。',
      confirmLabel: '删除分组',
      destructive: true,
    });
    if (ok) await removeStyleProfile(styleMemory.active);
  }

  /** 批量删除：一次确认、一次请求、一步撤销。 */
  async function removeSelected() {
    const count = styleMemory.selectedIds.length;
    if (!count) return;
    const ok = await confirmSheet({
      title: `删除选中的 ${count} 条样本？`,
      message: '删除后不再参与动态召回。',
      confirmLabel: `删除 ${count} 条`,
      destructive: true,
    });
    if (ok) await deleteSelectedExamples();
  }

  async function removeExample(row: StyleExample) {
    const ok = await confirmSheet({
      title: '删除这条对比样本？',
      message: `「${row.jp}」\n\n删除后不再参与动态召回。`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteStyleEntry(row.id);
  }

  async function submitTermPref() {
    const ok = await saveStyleTermPref({ jp: termJp, prefer: termPrefer, avoid: termAvoid });
    if (ok) {
      termJp = '';
      termPrefer = '';
      termAvoid = '';
    }
  }

  /** `⌘↵`（或回车）入库：清空后焦点回第一框，连续录不用摸鼠标。 */
  async function submitQuick() {
    if (styleMemory.saving) return;
    const ok = await submitStyleQuick();
    if (!ok) return;
    quickOpen = false;
    await tick();
  }

  /** 回车提交、`⇧↵` 换行（两行足够长句，多行仍可 Shift 保留）。 */
  function onQuickKey(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key !== 'Enter') return;
    if (e.shiftKey) return;
    e.preventDefault();
    void submitQuick();
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key !== 'Escape') return;
    if (!styleMemory.selectedIds.length) return;
    if (styleMemory.editOpen || styleMemory.importOpen || newProfileOpen) return;
    const el = e.target as HTMLElement | null;
    if (el?.closest('input, textarea, select, [contenteditable="true"]')) return;
    clearStyleSelect();
  }}
/>

<main class="sty-page" class:has-bulk={styleMemory.selectedIds.length > 0} data-sty-page>
  <header class="sty-head">
    <div class="titles">
      <h1>风格校准库</h1>
      <p class="lead">把你精修过的译文变成对比范本 · 翻译时会按「✓ 理想」对齐</p>
    </div>
    <div class="head-actions">
      {#if app.cues.length}
        <MacButton
          size="sm"
          variant="primary"
          data-sty-harvest
          title="从当前影片收割 AI 初译与终稿的差异句"
          onclick={() => void openStyleHarvest()}
        >
          <Icon name="sparkle" size={11} />
          从本片收割
        </MacButton>
        <MacButton
          size="sm"
          variant="secondary"
          data-sty-distill
          title="把样本打包成蒸馏提示词，交给更强的模型升级翻译 V2"
          onclick={() => void openStyleDistill()}
        >
          <Icon name="sparkle" size={11} />
          提炼风格规则
        </MacButton>
      {:else}
        <MacButton
          size="sm"
          variant="primary"
          data-sty-distill
          title="把样本打包成蒸馏提示词，交给更强的模型升级翻译 V2"
          onclick={() => void openStyleDistill()}
        >
          <Icon name="sparkle" size={11} />
          提炼风格规则
        </MacButton>
      {/if}
      <PopoverControl
        bind:open={moreOpen}
        align="right"
        width={184}
        variant="menu"
        panelClass="sty-more-pop"
        ariaLabel="风格库更多操作"
        onclose={() => (moreOpen = false)}
      >
        {#snippet trigger({ open: isOpen, toggle })}
          <MacButton
            size="sm"
            variant="ghost"
            icon
            active={isOpen}
            data-sty-more
            ariaHaspopup="menu"
            ariaExpanded={isOpen}
            title="更多操作：粘贴导入 / 导出 / 撤回重做"
            ariaLabel="风格库更多操作"
            onclick={toggle}
          >
            <Icon name="more" size={14} />
          </MacButton>
        {/snippet}
        {#snippet children()}
          <div class="menu" role="menu" data-sty-menu>
            <button
              type="button"
              role="menuitem"
              data-sty-import
              onclick={() => {
                moreOpen = false;
                openStyleImport();
              }}
            >
              <Icon name="tray" size={11} />粘贴导入
            </button>
            <div class="menu-sep" role="separator"></div>
            <button
              type="button"
              role="menuitem"
              data-sty-export
              onclick={() => {
                moreOpen = false;
                void exportStyleMemory('json');
              }}
            >
              <Icon name="export" size={11} />导出 JSON 备份
            </button>
            <button
              type="button"
              role="menuitem"
              onclick={() => {
                moreOpen = false;
                void exportStyleMemory('tsv');
              }}
            >
              <Icon name="export" size={11} />导出 TSV 表格
            </button>
            <button
              type="button"
              role="menuitem"
              onclick={() => {
                moreOpen = false;
                void exportStyleMemory('md');
              }}
            >
              <Icon name="export" size={11} />导出 Markdown 表格
            </button>
            <div class="menu-sep" role="separator"></div>
            <button
              type="button"
              role="menuitem"
              data-sty-undo
              disabled={!history.can_undo}
              title={history.can_undo ? `撤回：${history.undo_label || '上一步操作'}（⌘Z）` : '没有可撤回的操作'}
              onclick={() => {
                moreOpen = false;
                void undoStyleMemory();
              }}
            >
              <Icon name="undo" size={11} />撤回
            </button>
            <button
              type="button"
              role="menuitem"
              data-sty-redo
              disabled={!history.can_redo}
              title={history.can_redo ? `重做：${history.redo_label || '下一步操作'}（⇧⌘Z）` : '没有可重做的操作'}
              onclick={() => {
                moreOpen = false;
                void redoStyleMemory();
              }}
            >
              <Icon name="redo" size={11} />重做
            </button>
          </div>
        {/snippet}
      </PopoverControl>
    </div>
  </header>

  <div class="profile-bar">
    <SegmentedControl
      options={profileOptions}
      value={styleMemory.active}
      size="sm"
      ariaLabel="风格分组"
      onchange={(value) => {
        setActiveStyleProfile(value);
        // 来源下拉的选项来自上一个分组的样本：切组后旧选择可能根本不存在。
        sourceFilter = '';
      }}
    />
    {#if newProfileOpen}
      <input
        bind:this={newProfileEl}
        class="profile-new"
        bind:value={newProfileName}
        placeholder="新分组名（如：成人互动）"
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) {
            e.preventDefault();
            void commitProfile();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            cancelProfile();
          }
        }}
        onblur={() => void commitProfile()}
      />
    {:else}
      <button type="button" class="profile-add" title="新建风格分组（防成人 / 动漫 / 纪录片串味）" onclick={() => void toggleProfileMenu()}>
        + 新建分组
      </button>
    {/if}
    {#if styleMemory.active !== 'default'}
      <button type="button" class="profile-del" title="删除当前分组（样本归到通用默认）" onclick={() => void confirmDeleteProfile()}>
        删除分组
      </button>
    {/if}

    <div class="stats">
      <span class="stat"><b>{allActive.length}</b> 条对比样本</span>
      <span class="dot"></span>
      <span class="stat"><b>{pinnedCount}</b> 黄金置顶</span>
      <span class="dot"></span>
      <span class="stat" class:tone-accent={stats.films > 0}>
        近 5 片平均初译通过率 <b>{passPercent}%</b>
      </span>
      {#if prefs.length}
        <span class="dot"></span>
        <span class="stat"><b>{prefs.length}</b> 条词偏好</span>
      {/if}
    </div>
  </div>

  <!-- 录入入口默认折叠为一行；点击展开三列对照录入卡（有草稿时自动保持展开）。 -->
  {#if !quickExpanded}
    <button
      type="button"
      class="quick-toggle"
      data-sty-quick-toggle
      aria-expanded="false"
      onclick={() => (quickOpen = true)}
    >
      <span class="quick-toggle-main"><Icon name="plus" size={12} />记一条对比</span>
      <span class="quick-toggle-hint">原文 · AI 不理想 · 我的理想译文</span>
    </button>
  {:else}
    <section class="quick" aria-label="快速录入">
      <div class="quick-fields">
        <label class="qf">
          <span class="qf-label">日语原文</span>
          <textarea
            bind:this={quickJpEl}
            class="qf-area jp"
            data-sty-quick-jp
            rows="2"
            bind:value={styleMemory.quick.jp}
            placeholder="粘贴或输入日语原文"
            autocomplete="off"
            spellcheck="false"
            onkeydown={onQuickKey}
          ></textarea>
        </label>
        <label class="qf">
          <span class="qf-label bad">✕ AI 不理想（选填）</span>
          <textarea
            class="qf-area bad"
            data-sty-quick-bad
            rows="2"
            bind:value={styleMemory.quick.bad_zh}
            placeholder="AI 译得不理想的地方"
            autocomplete="off"
            spellcheck="false"
            onkeydown={onQuickKey}
          ></textarea>
        </label>
        <label class="qf">
          <span class="qf-label good">✓ 我的理想译文</span>
          <textarea
            class="qf-area good"
            data-sty-quick-good
            rows="2"
            bind:value={styleMemory.quick.good_zh}
            placeholder="你希望的中文译法"
            autocomplete="off"
            spellcheck="false"
            onkeydown={onQuickKey}
          ></textarea>
        </label>
      </div>
      <div class="quick-acts">
        <button
          type="button"
          class="pin-toggle"
          class:on={styleMemory.quick.pinned}
          title={styleMemory.quick.pinned ? '已置顶为黄金示范' : '置顶为黄金示范'}
          aria-label={styleMemory.quick.pinned ? '取消置顶' : '置顶为黄金示范'}
          aria-pressed={styleMemory.quick.pinned}
          onclick={() => (styleMemory.quick.pinned = !styleMemory.quick.pinned)}
        >
          <Icon name={styleMemory.quick.pinned ? 'star-fill' : 'star'} size={12} />
        </button>
        <MacButton
          variant="secondary"
          size="md"
          data-sty-quick-add
          disabled={!styleMemory.quick.jp.trim() || !styleMemory.quick.good_zh.trim() || styleMemory.saving}
          title="加入库（⌘↵，同内容不会重复）"
          onclick={() => void submitQuick()}
        >
          加入库 ⌘↵
        </MacButton>
      </div>
      {#if quickDuplicates.length}
        <p class="quick-dup" role="note" title={quickDuplicates[0].good_zh}>
          <Icon name="warn" size={10} />
          这句已收过 {quickDuplicates.length} 种别的译法（{quickDuplicates[0].good_zh.slice(0, 20)}）·
          提交会并列一条
        </p>
      {/if}
    </section>
  {/if}

  <!-- 工具条：搜索 + 分段 + 排序 -->
  <section class="tools" aria-label="筛选与排序">
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={styleMemory.query}
        data-sty-search
        placeholder="搜原文、反例、理想译文、备注、词锚"
        autocomplete="off"
        spellcheck="false"
        oninput={(e) => setStyleQuery(e.currentTarget.value)}
      />
      {#if styleMemory.query}
        <button type="button" class="clear" title="清空搜索" aria-label="清空搜索" onclick={() => setStyleQuery('')}>
          <Icon name="close" size={10} />
        </button>
      {/if}
    </div>
    <SegmentedControl
      options={filterOptions}
      value={styleMemory.filter}
      size="sm"
      ariaLabel="分段筛选"
      onchange={(value) => setStyleFilter(value as StyleFilterKey)}
    />
    {#if sourceFilms.length > 1 || sourceFilter}
      <label class="sort">
        <span>来源</span>
        <SelectControl
          class="sort-select"
          selectClass="sty-source"
          size="md"
          value={sourceFilter}
          ariaLabel="按来源影片筛选"
          data-sty-source
          onchange={(e) => (sourceFilter = e.currentTarget.value)}
        >
          <option value="">全部影片</option>
          {#each sourceFilms as film (film.source)}
            <option value={film.source}>{film.source}（{film.count}）</option>
          {/each}
        </SelectControl>
      </label>
    {/if}
    <label class="sort">
      <span>排序</span>
      <!-- 2026-12：裸 `<select>` → `SelectControl`。 -->
      <SelectControl
        class="sort-select"
        selectClass="sty-sort"
        size="md"
        value={styleMemory.sort}
        ariaLabel="排序方式"
        onchange={(e) => setStyleSort(e.currentTarget.value as StyleSortKey)}
      >
        {#each sortOptions as option (option.value)}
          <option value={option.value}>{option.label}</option>
        {/each}
      </SelectControl>
    </label>
    <MacButton
      size="sm"
      variant="ghost"
      data-sty-copy-all
      disabled={!examples.length}
      title="复制对照文本供外部 AI 挑选"
      onclick={() => void copyVisibleExamples()}
    >
      <Icon name="copy" size={13} />
      复制列表
    </MacButton>
    <span class="count">{examples.length} / {allActive.length}</span>
  </section>

  {#if styleMemory.selectedIds.length}
    <div class="bulk-bar" data-sty-bulk>
      <span>已选 {styleMemory.selectedIds.length} 条</span>
      <MacButton
        size="sm"
        variant="ghost"
        data-sty-bulk-copy
        title="复制已选（三列文本，可发给外部 AI）"
        onclick={() => void copySelectedExamples()}
      >
        <Icon name="copy" size={13} />
        复制
      </MacButton>
      <MacButton
        size="sm"
        variant="ghost"
        data-sty-bulk-pin
        title="把已选的设为黄金置顶（每批固定带入）"
        onclick={() => void pinSelectedExamples(true)}
      >
        <Icon name="star" size={11} />
        置顶
      </MacButton>
      <MacButton
        size="sm"
        variant="ghost"
        data-sty-bulk-unpin
        title="取消已选的黄金置顶"
        onclick={() => void pinSelectedExamples(false)}
      >
        取消置顶
      </MacButton>
      <PopoverControl
        bind:open={bulkMoveOpen}
        align="right"
        width={264}
        ariaLabel="移动或复制到分组"
        panelClass="sty-move-pop"
      >
        {#snippet trigger({ toggle })}
          <MacButton
            size="sm"
            variant="secondary"
            data-sty-bulk-move-trigger
            data-sty-bulk-target
            onclick={toggle}
          >
            <Icon name="folder" size={12} />
            移到或复制
            <Icon name="chevron-down" size={10} />
          </MacButton>
        {/snippet}
        {#snippet children({ close })}
          <div class="move-panel" data-sty-transfer-mode>
            <SegmentedControl
              size="sm"
              value={transferMode}
              options={transferOptions}
              ariaLabel="转移方式"
              onchange={(v) => (transferMode = v as 'move' | 'copy')}
            />
            <div class="move-list">
              {#each otherProfiles as profile (profile.id)}
                <button
                  type="button"
                  class="move-opt"
                  data-sty-move-option={profile.id}
                  onclick={() => {
                    void moveSelectedExamples(profile.id, transferMode);
                    close();
                  }}
                >
                  <Icon name="folder" size={12} />
                  <span>{profile.name}</span>
                </button>
              {:else}
                <p class="move-empty">还没有其他分组，在下方新建即可</p>
              {/each}
            </div>
            <div class="move-new">
              <input
                class="move-new-input"
                data-sty-move-new-input
                bind:value={bulkNewGroup}
                placeholder="新分组名（回车即执行）"
                onkeydown={(e) => {
                  if (e.key === 'Enter' && !e.isComposing) {
                    e.preventDefault();
                    e.stopPropagation();
                    void submitBulkNewGroup(close);
                  }
                }}
              />
              <MacButton
                size="sm"
                variant="secondary"
                disabled={bulkCreating || !bulkNewGroup.trim()}
                onclick={() => void submitBulkNewGroup(close)}
              >
                创建
              </MacButton>
            </div>
          </div>
        {/snippet}
      </PopoverControl>
      <MacButton
        size="sm"
        variant="destructive"
        data-sty-bulk-del
        title="删除已选（一次确认，一步撤销）"
        onclick={() => void removeSelected()}
      >
        <Icon name="trash" size={13} />
        删除
      </MacButton>
      <MacButton size="sm" variant="ghost" onclick={clearStyleSelect}>取消选择</MacButton>
    </div>
  {/if}

  <div class="list-scroll">
    {#if !styleMemory.loaded}
      <div class="sty-empty">正在读取风格库…</div>
    {:else if !examples.length}
      <div class="sty-empty">
        {#if styleMemory.query || styleMemory.filter !== 'all'}
          没有匹配的样本。换个关键词，或把筛选切回「全部」。
        {:else}
          还没有对比样本。最省力的入口是「从本片收割」：先应用一版 AI 译文，在核对台把不满意的句子改到满意，
          再来这里一键收下。
        {/if}
      </div>
    {:else}
      <div class="rows" role="list">
        <div class="row-head">
          <label class="row-check" title="全选 / 取消全选（只作用于当前列表）">
            <CheckBox
              size="sm"
              checked={selectState === 'all'}
              indeterminate={selectState === 'some'}
              ariaLabel={selectState === 'all' ? '取消全选' : '全选当前列表'}
              data-sty-select-all
              onclick={() => toggleStyleSelectAll()}
            />
          </label>
          <span>日语原文</span>
          <span>✕ AI 不理想</span>
          <span>✓ 我的理想译文</span>
          <span></span>
        </div>
        {#each examples as row (row.id)}
          {@const siblings = siblingCount(allActive, row)}
          <div
            class="row"
            class:pinned={row.pinned}
            class:selected={styleMemory.selectedIds.includes(row.id)}
            data-sty-row={row.id}
            role="listitem"
            onclick={(e) => onRowClick(e, row.id)}
          >
            <label class="row-check" title="勾选后可批量复制 / 置顶 / 移动 / 删除（⇧ 点击连选）">
              <CheckBox
                checked={styleMemory.selectedIds.includes(row.id)}
                ariaLabel={`勾选「${row.jp}」`}
                onclick={(e) => (e.shiftKey ? selectStyleRange(row.id) : toggleStyleSelect(row.id))}
              />
            </label>
            <div class="cell jp">
              <span class="jp-text">{row.jp}</span>
              {#if row.terms?.length}
                <span class="terms">{row.terms.join(' · ')}</span>
              {/if}
            </div>
            <div class="cell bad">{row.bad_zh || '—'}</div>
            <div class="cell good">
              {row.good_zh}
              {#if row.reason}<span class="reason">{row.reason}</span>{/if}
            </div>
            <div class="acts">
              <button
                type="button"
                class="mini"
                class:on={row.pinned}
                title={pinLabel(row)}
                aria-label={pinLabel(row)}
                onclick={() => void toggleStylePinned(row)}
              >
                <Icon name={row.pinned ? 'star-fill' : 'star'} size={13} />
              </button>
              <button
                type="button"
                class="mini"
                data-sty-edit={row.id}
                title="编辑这条样本"
                aria-label="编辑这条样本"
                onclick={() => openStyleEdit(row)}
              >
                <Icon name="pencil" size={13} />
              </button>
              <PopoverControl
                bind:open={
                  () => rowMoveId === row.id,
                  (v) => {
                    if (v) rowMoveId = row.id;
                    else if (rowMoveId === row.id) rowMoveId = '';
                  }
                }
                align="right"
                width={252}
                ariaLabel="移动或复制到其他分组"
                panelClass="sty-move-pop"
                onclose={() => {
                  if (rowMoveId === row.id) rowMoveId = '';
                }}
              >
                {#snippet trigger()}
                  <button
                    type="button"
                    class="mini"
                    data-sty-row-move={row.id}
                    title="移动或复制到其他分组"
                    aria-label="移动或复制到其他分组"
                    onclick={() => {
                      rowTransferMode = 'move';
                      rowNewGroup = '';
                      rowMoveId = rowMoveId === row.id ? '' : row.id;
                    }}
                  >
                    <Icon name="folder" size={13} />
                  </button>
                {/snippet}
                {#snippet children({ close })}
                  <div class="move-panel">
                    <SegmentedControl
                      size="sm"
                      value={rowTransferMode}
                      options={transferOptions}
                      ariaLabel="转移方式"
                      onchange={(v) => (rowTransferMode = v as 'move' | 'copy')}
                    />
                    <div class="move-list">
                      {#each otherProfiles as profile (profile.id)}
                        <button
                          type="button"
                          class="move-opt"
                          data-sty-row-move-option={profile.id}
                          onclick={() => {
                            void transferExamples([row.id], profile.id, rowTransferMode);
                            close();
                          }}
                        >
                          <Icon name="folder" size={12} />
                          <span>{profile.name}</span>
                        </button>
                      {:else}
                        <p class="move-empty">还没有其他分组，在下方新建即可</p>
                      {/each}
                    </div>
                    <div class="move-new">
                      <input
                        class="move-new-input"
                        data-sty-row-move-new
                        bind:value={rowNewGroup}
                        placeholder="新分组名（回车即执行）"
                        onkeydown={(e) => {
                          if (e.key === 'Enter' && !e.isComposing) {
                            e.preventDefault();
                            e.stopPropagation();
                            void submitRowNewGroup(row.id, close);
                          }
                        }}
                      />
                      <MacButton
                        size="sm"
                        variant="secondary"
                        disabled={rowCreating || !rowNewGroup.trim()}
                        onclick={() => void submitRowNewGroup(row.id, close)}
                      >
                        创建
                      </MacButton>
                    </div>
                  </div>
                {/snippet}
              </PopoverControl>
              <button
                type="button"
                class="mini"
                data-sty-copy={row.id}
                title="复制三列"
                aria-label="复制三列"
                onclick={() => void copyStyleEntry(row)}
              >
                <Icon name="copy" size={13} />
              </button>
              <button
                type="button"
                class="mini danger"
                data-sty-del={row.id}
                title="删除这条样本"
                aria-label="删除这条样本"
                onclick={() => void removeExample(row)}
              >
                <Icon name="trash" size={13} />
              </button>
            </div>
            <div class="meta">
              {#if row.pinned}<span class="meta-pill pin">黄金</span>{/if}
              {#if row.source}<span class="meta-pill" title={row.source}>{row.source}</span>{/if}
              {#if siblings}<span class="meta-pill">另有 {siblings} 种译法</span>{/if}
              {#if row.used_count}<span class="meta-pill">命中 {row.used_count}</span>{/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}

    <div class="prefs-wrap">
      <InsetGroup
        title="高频词译法偏好"
        description="按假名折叠后子串命中即注入提示词：`我慢汁 → 前列腺液（不用：先走汁）`，比整句示范更省篇幅。"
      >
        <button
          type="button"
          class="prefs-toggle"
          aria-expanded={termsOpen}
          aria-label={termsOpen ? '收起术语替换规则' : '展开术语替换规则'}
          data-sty-prefs-toggle
          onclick={() => (termsOpen = !termsOpen)}
        >
          <Icon name={termsOpen ? 'chevron-down' : 'chevron-right'} size={10} />
          {termsOpen ? '收起' : '展开'}
          <span class="prefs-count">{prefs.length}</span>
        </button>
        {#if termsOpen}
          <div class="prefs-body">
            {#each prefs as row (row.id)}
              <div class="pref-row">
                <span class="pref-jp">{row.jp}</span>
                <span class="pref-arrow">→</span>
                <span class="pref-prefer">{row.prefer}</span>
                {#if row.avoid?.length}
                  <span class="pref-avoid">不用：{row.avoid.join(' / ')}</span>
                {/if}
                <button
                  type="button"
                  class="mini danger"
                  title="删除这条词偏好"
                  aria-label="删除这条词偏好"
                  onclick={() => void removeStyleTermPref(row.id)}
                >
                  <Icon name="close" size={10} />
                </button>
              </div>
            {/each}
            <div class="pref-add">
              <input bind:value={termJp} placeholder="日语词（我慢汁）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
              <span class="pref-arrow">→</span>
              <input bind:value={termPrefer} placeholder="我要的译法（前列腺液）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
              <input bind:value={termAvoid} placeholder="不要的译法（先走汁，逗号分隔）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
              <MacButton size="sm" disabled={!termJp.trim() || !termPrefer.trim()} onclick={() => void submitTermPref()}>
                添加
              </MacButton>
            </div>
          </div>
        {/if}
      </InsetGroup>
    </div>
  </div>
</main>

<ModalSheet
  bind:open={styleMemory.importOpen}
  title="批量导入风格样本"
  subtitle="每行一条：原文；AI 初译；我的理想译文（分号 / Tab / 竖线都认，两列表示没有 AI 初译）"
  width={760}
  onclose={closeStyleImport}
>
  <div class="import">
    <textarea
      class="import-box mono"
      rows="9"
      bind:value={styleMemory.importText}
      data-sty-import-box
      placeholder={'我慢汁出ちゃってるなの？；先走汁都流出来啦？；前列腺液都流出来了？\n焦らされて怒ってるでしょ；被吊着胃口不爽了吧；被我们这样挑逗，受不了吧'}
    ></textarea>
    <div class="import-foot">
      <span class="import-hint">导入到当前分组「{profiles.find((row) => row.id === styleMemory.active)?.name ?? ''}」· 重复内容会自动跳过</span>
      <MacButton size="sm" variant="ghost" onclick={closeStyleImport}>取消</MacButton>
      <MacButton
        size="sm"
        variant="primary"
        disabled={!styleMemory.importText.trim() || styleMemory.importing}
        onclick={() => void importStyleTriplets()}
      >
        {styleMemory.importing ? '导入中…' : '导入'}
      </MacButton>
    </div>
  </div>
</ModalSheet>

<!-- 编辑已有样本（旧版只能删不能改） -->
<ModalSheet
  bind:open={styleMemory.editOpen}
  title="编辑这条对比样本"
  subtitle="改完保存仍是同一条 · 同内容不会多出一条"
  width={640}
  onclose={closeStyleEdit}
>
  <div class="caps">
    <label class="f">
      <span class="lb">日语原文</span>
      <textarea class="in jp" rows="2" data-sty-edit-jp bind:value={styleMemory.edit.jp}></textarea>
    </label>
    <div class="cols">
      <label class="f">
        <span class="lb">✕ AI 不理想（选填）</span>
        <textarea class="in bad" rows="2" data-sty-edit-bad bind:value={styleMemory.edit.bad_zh}></textarea>
      </label>
      <label class="f">
        <span class="lb">✓ 我的理想译文</span>
        <textarea class="in good" rows="2" data-sty-edit-good bind:value={styleMemory.edit.good_zh}></textarea>
      </label>
    </div>
    <div class="cols">
      <label class="f">
        <span class="lb">纠偏备注（选填）</span>
        <input class="in" bind:value={styleMemory.edit.reason} placeholder="为什么这么改" />
      </label>
      <label class="f">
        <span class="lb">词锚（选填，逗号分隔）</span>
        <input class="in" bind:value={styleMemory.edit.terms} placeholder="我慢汁, 立ってる" />
      </label>
    </div>
    <label class="f">
      <span class="lb">所属分组</span>
      <SelectControl
        class="sort-select"
        selectClass="edit-profile"
        size="md"
        value={styleMemory.edit.profile || 'default'}
        ariaLabel="所属分组"
        data-sty-edit-profile
        onchange={(e) => (styleMemory.edit.profile = e.currentTarget.value)}
      >
        {#each profiles as profile (profile.id)}
          <option value={profile.id}>{profile.name}</option>
        {/each}
      </SelectControl>
    </label>
    <label class="check">
      <CheckBox bind:checked={styleMemory.edit.pinned} ariaLabel="置顶这条样本" />
      置顶为黄金示范（每批固定带入，稳定全片语感）
    </label>
    {#if editDuplicates.length}
      <p class="dup" role="note">
        <Icon name="warn" size={10} />
        同原文已有 {editDuplicates.length} 条别的译法 · 保存后会并列
      </p>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">⌘↵ 保存</span>
      <div class="foot-acts">
        <MacButton size="sm" variant="ghost" onclick={closeStyleEdit}>取消</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          data-sty-edit-save
          disabled={!styleMemory.edit.jp.trim() || !styleMemory.edit.good_zh.trim() || styleMemory.saving}
          onclick={() => void saveStyleEdit()}
        >
          保存
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .sty-page {
    position: relative;
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5) var(--sp-3);
    background: var(--canvas);
    overflow: hidden;
  }
  .sty-head {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--sp-4);
    flex-wrap: wrap;
  }
  .titles {
    flex: 1 1 auto;
    min-width: 240px;
  }
  .titles h1 {
    margin: 0;
    font-size: 20px;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .lead {
    margin: 3px 0 0;
    font-size: 11.5px;
    color: var(--ink-3);
  }
  .head-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .head-actions :global(.ui-btn) {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .menu {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .menu button {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 12px;
    text-align: left;
    padding: 6px 9px;
    border-radius: 6px;
    color: var(--ink-2);
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  .menu button:hover:not(:disabled) {
    background: var(--fill);
    color: var(--ink);
  }
  .menu button:disabled {
    opacity: 0.4;
  }
  .menu-sep {
    height: 0.5px;
    margin: var(--sp-1) var(--sp-1);
    background: var(--line-2);
  }

  .profile-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .profile-add,
  .profile-del {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11px;
    color: var(--ink-3);
    padding: 2px var(--sp-1);
    cursor: default;
  }
  .profile-add:hover,
  .profile-del:hover {
    color: var(--ink);
  }
  .profile-del {
    color: var(--danger);
    opacity: 0.8;
  }
  .profile-new {
    width: 170px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--accent-ui);
    background: var(--input-bg);
    box-shadow: 0 0 0 3px var(--accent-soft);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
  }
  .stats {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stat b {
    font-family: var(--font-mono);
    font-weight: 600;
    color: var(--ink-2);
  }
  .stat.tone-accent b {
    color: var(--accent-text);
  }
  .dot {
    width: 3px;
    height: 3px;
    border-radius: 50%;
    background: var(--line-2);
  }

  /* ---------------- 录入入口 / 录入卡 ---------------- */
  .quick-toggle {
    appearance: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    width: 100%;
    height: 34px;
    padding: 0 var(--sp-3);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-body);
    cursor: default;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
  }
  .quick-toggle:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .quick-toggle-main {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-weight: 550;
    color: var(--ink);
  }
  .quick-toggle-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .quick {
    display: flex;
    flex-wrap: wrap;
    align-items: stretch;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .quick-fields {
    flex: 1 1 520px;
    min-width: 0;
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr) minmax(0, 1.15fr);
    gap: var(--sp-2);
  }
  .qf {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    padding: 5px 9px;
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .qf:hover {
    background: var(--input-bg-hover);
  }
  .qf:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .qf-label {
    font-size: var(--fs-label);
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }
  .qf-label.bad {
    color: color-mix(in srgb, var(--danger) 78%, var(--ink-3));
  }
  .qf-label.good {
    color: var(--accent-text);
  }
  .qf-area {
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    resize: none;
    font: inherit;
    font-size: 12.5px;
    line-height: 1.5;
    color: var(--ink);
    padding: 1px 0;
    min-width: 0;
    min-height: 36px;
  }
  .qf-area.jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
  }
  .qf-area.bad {
    color: var(--ink-2);
  }
  .quick-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .quick-dup {
    flex: 1 1 100%;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin: 0;
    font-size: var(--fs-label);
    line-height: 1.4;
    color: var(--warn);
  }
  .pin-toggle {
    appearance: none;
    width: 30px;
    height: 30px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--raise);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    cursor: default;
    transition:
      color var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      background var(--dur) var(--ease);
  }
  .pin-toggle:hover {
    color: var(--ink);
    background: var(--input-bg-hover);
  }
  .pin-toggle.on {
    color: var(--warn);
    border-color: color-mix(in srgb, var(--warn) 34%, transparent);
    background: var(--warn-soft);
  }
  .dup {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    line-height: 1.4;
    color: var(--warn);
  }

  /* ---------------- 工具条 ---------------- */
  .tools {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .search {
    position: relative;
    flex: 1 1 260px;
    min-width: 200px;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    color: var(--ink-3);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .search:hover {
    background: var(--input-bg-hover);
  }
  .search:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .search input {
    flex: 1;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
  }
  .search .clear {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    border-radius: 50%;
  }
  .search .clear:hover {
    color: var(--ink);
    background: var(--fill);
  }
  .sort {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--ink-3);
  }
  /* 皮肤由 SelectControl 提供；只把字号收到 11.5px 跟列表头一致。 */
  .sort :global(.sty-sort) {
    height: 26px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .count {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  /* ---------------- 对照清单 ---------------- */
  .list-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding-right: 2px;
    padding-bottom: var(--sp-3);
  }
  .rows {
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .row-head,
  .row {
    display: grid;
    /* 2026-12-13：最左多一列 22px 勾选框（批量迁移用），其余列宽不变。 */
    grid-template-columns: 22px minmax(180px, 1.1fr) minmax(160px, 1fr) minmax(200px, 1.3fr) 116px;
    gap: var(--sp-3);
    align-items: start;
    padding: var(--sp-2) var(--sp-3);
  }
  .row-head {
    font-size: var(--fs-label);
    letter-spacing: 0.02em;
    color: var(--ink-3);
    border-bottom: 0.5px solid var(--line-2);
    padding-bottom: 6px;
  }
  .row {
    position: relative;
    cursor: default;
    border-bottom: 0.5px solid var(--line-2);
    transition: background var(--dur-fast) var(--ease);
  }
  .row:last-child {
    border-bottom: 0;
  }
  .row:hover {
    background: var(--row-hover);
  }
  .row.selected {
    background: var(--accent-soft);
  }
  .row.pinned::before {
    content: '';
    position: absolute;
    left: 0;
    top: 8px;
    bottom: 8px;
    width: 2px;
    border-radius: 1px;
    background: color-mix(in srgb, var(--warn) 62%, transparent);
  }
  .cell {
    font-size: 12px;
    line-height: 1.55;
    word-break: break-word;
    min-width: 0;
  }
  .jp-text {
    display: block;
    font-family: var(--font-cue);
    font-size: 13.5px;
    color: var(--ink);
  }
  .terms {
    display: block;
    margin-top: 2px;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .cell.bad {
    color: color-mix(in srgb, var(--danger) 62%, var(--ink-2));
  }
  .cell.good {
    color: var(--ink-2);
  }
  .reason {
    display: block;
    margin-top: 2px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    gap: 1px;
    opacity: 0;
    transition: opacity var(--dur) var(--ease);
  }
  .row:hover .acts,
  .row:focus-within .acts,
  .row.pinned .acts {
    opacity: 1;
  }
  .meta {
    grid-column: 1 / -1;
    display: flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
    margin-top: 2px;
  }
  .meta-pill {
    display: inline-flex;
    align-items: center;
    max-width: 240px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 16px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta-pill.pin {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .mini {
    appearance: none;
    border: 0;
    background: transparent;
    width: 24px;
    height: 24px;
    border-radius: 5px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
  }
  .mini:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .mini.on {
    color: var(--warn);
    opacity: 1;
  }
  .row .mini.on {
    opacity: 1;
  }
  .mini.danger:hover {
    color: var(--danger);
    background: var(--danger-soft);
  }

  /* ---------------- 词偏好 ---------------- */
  .prefs-wrap {
    margin-top: var(--sp-3);
  }
  .prefs-toggle {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    width: 100%;
    padding: 8px var(--sp-4);
    border-radius: var(--rad-card);
    cursor: default;
  }
  .prefs-toggle:hover {
    color: var(--ink-2);
    background: var(--row-hover);
  }
  .prefs-count {
    margin-left: 2px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 15px;
  }
  .prefs-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0 var(--sp-2) var(--sp-2);
  }
  .pref-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: 6px;
  }
  .pref-row:hover {
    background: var(--row-hover);
  }
  .pref-jp {
    font-family: var(--font-cue);
    color: var(--ink);
    min-width: 80px;
  }
  .pref-arrow {
    color: var(--ink-3);
  }
  .pref-prefer {
    color: var(--ink-2);
  }
  .pref-avoid {
    font-size: var(--fs-label);
    color: var(--ink-3);
    margin-left: auto;
  }
  .pref-add {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
  }
  .pref-add input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .pref-add input:hover {
    background: var(--input-bg-hover);
  }
  .pref-add input:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }

  .sty-empty {
    margin-top: var(--sp-12);
    text-align: center;
    font-size: 12.5px;
    line-height: 1.8;
    color: var(--ink-3);
  }

  /* ---------------- 弹窗表单 ---------------- */
  .import,
  .caps {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .import-box,
  .in {
    width: 100%;
    resize: vertical;
    padding: 7px 9px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 12px;
    line-height: 1.6;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .import-box:hover,
  .in:hover {
    background: var(--input-bg-hover);
  }
  .import-box:focus,
  .in:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .in.jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
  }
  .in.bad {
    color: var(--ink);
  }
  .cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lb {
    font-size: var(--fs-label);
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .mono {
    font-family: var(--font-mono);
  }
  .import-foot,
  .foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .foot {
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-3);
  }
  /* ---- 多选与批量迁移 ---- */
  /* 多选批量条：居中浮动底栏，脱离文档流，出现/消失都不挤压上方工具条与筛选条。 */
  .bulk-bar {
    position: absolute;
    left: 50%;
    bottom: var(--sp-4);
    transform: translateX(-50%);
    z-index: 20;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    max-width: calc(100% - var(--sp-8));
    padding: 6px var(--sp-3);
    border-radius: var(--rad-card);
    border: 0.5px solid var(--line);
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    font-size: var(--fs-label);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .bulk-bar > span {
    flex: 0 1 auto;
    margin-right: var(--sp-1);
  }
  .move-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .move-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: 220px;
    overflow-y: auto;
  }
  .move-opt {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    text-align: left;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    display: flex;
    align-items: center;
    gap: 6px;
    cursor: default;
  }
  .move-opt:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .move-empty {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .move-new {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .move-new-input {
    flex: 1 1 auto;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    outline: none;
  }
  .move-new-input:focus {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .sty-page.has-bulk .list-scroll {
    padding-bottom: 56px;
  }
  .row-check {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
  }

  .import-hint {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .acts2 {
    display: inline-flex;
    gap: var(--sp-2);
  }
  .foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
