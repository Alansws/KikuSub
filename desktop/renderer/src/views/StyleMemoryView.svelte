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
    copyStyleEntry,
    createStyleProfile,
    deleteStyleEntry,
    exportStyleMemory,
    importStyleTriplets,
    loadStyleMemory,
    openStyleDistill,
    openStyleEdit,
    adoptMinedPin,
    adoptMinedPref,
    clearStyleSelect,
    closeStyleMine,
    copyStyleRule,
    moveSelectedExamples,
    openStyleHarvest,
    openStyleImport,
    recordCurrentPassRate,
    removeMinedDuplicates,
    runStyleMine,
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
    visibleStyleExamples,
  } from '../lib/styleMemory.svelte';
  import { nearDuplicates, siblingCount, STYLE_FILTER_LABELS, STYLE_SORT_LABELS, type StyleFilterKey, type StyleSortKey } from '../lib/styleList';
  import { filmName } from '../lib/filmName';
  import { app } from '../lib/store.svelte';
  import type { StyleExample } from '../lib/api';

  let exportMenu = $state(false);
  let newProfileOpen = $state(false);
  let newProfileName = $state('');
  let newProfileEl = $state<HTMLInputElement | null>(null);
  let termsOpen = $state(false);
  let termJp = $state('');
  let termPrefer = $state('');
  let termAvoid = $state('');
  let quickJpEl = $state<HTMLTextAreaElement | null>(null);
  /** 按来源影片筛（实测 52 条里 TRACK1 22 条、GVH-710 3 条）：`''` = 不筛。 */
  let sourceFilter = $state('');

  const allActive = $derived(activeExamples());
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
    nearDuplicates(allActive, {
      jp: styleMemory.edit.jp,
      good_zh: styleMemory.edit.good_zh,
      id: styleMemory.edit.id,
    }),
  );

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

  async function commitProfile() {
    const ok = await createStyleProfile(newProfileName);
    if (ok) newProfileOpen = false;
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
    await tick();
    quickJpEl?.focus();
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

<svelte:window onclick={() => (exportMenu = false)} />

<main class="sty-page" data-sty-page>
  <header class="sty-head">
    <div class="titles">
      <h1>风格校准库</h1>
      <p class="lead">把你精修过的译文变成对比范本 · 翻译时会按「✓ 理想」对齐</p>
    </div>
    <div class="head-actions">
      {#if app.cues.length}
        <MacButton size="sm" data-sty-harvest title="从当前影片收割 AI 初译与终稿的差异句" onclick={() => void openStyleHarvest()}>
          <Icon name="sparkle" size={11} />
          从本片收割
        </MacButton>
      {/if}
      <MacButton size="sm" data-sty-import title="批量粘贴三列文本" onclick={openStyleImport}>
        <Icon name="tray" size={11} />
        粘贴导入
      </MacButton>
      <MacButton
        size="sm"
        data-sty-mine
        title="从已有样本里挖出重复出现的词偏好、标点规律与近重复（纯本地 0 token）"
        onclick={() => void runStyleMine()}
      >
        <Icon name="sparkle" size={11} />
        挖出规律
      </MacButton>
      <MacButton
        size="sm"
        data-sty-distill
        title="把样本打包成蒸馏提示词，交给更强的模型升级翻译 V2"
        onclick={() => void openStyleDistill()}
      >
        <Icon name="sparkle" size={11} />
        提炼风格规则
      </MacButton>
      <div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
        <MacButton
          size="sm"
          data-sty-export
          ariaHaspopup="menu"
          ariaExpanded={exportMenu}
          title="导出为 JSON / TSV / Markdown"
          onclick={() => (exportMenu = !exportMenu)}
        >
          <Icon name="export" size={11} />
          导出
        </MacButton>
        {#if exportMenu}
          <div class="menu" role="menu">
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('json')}>JSON 备份</button>
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('tsv')}>TSV 表格</button>
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('md')}>Markdown 表格</button>
          </div>
        {/if}
      </div>
    </div>
  </header>

  <div class="profile-bar">
    <SegmentedControl
      options={profileOptions}
      value={styleMemory.active}
      size="sm"
      ariaLabel="风格分组"
      onchange={(value) => setActiveStyleProfile(value)}
    />
    {#if newProfileOpen}
      <input
        bind:this={newProfileEl}
        class="profile-new"
        bind:value={newProfileName}
        placeholder="新分组名（如：成人互动）"
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) void commitProfile();
          if (e.key === 'Escape') newProfileOpen = false;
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
      <span class="stat"><b>{stats.examples}</b> 条对比样本</span>
      <span class="dot"></span>
      <span class="stat"><b>{stats.pinned}</b> 黄金置顶</span>
      <span class="dot"></span>
      <span class="stat" class:tone-accent={stats.films > 0}>
        近 5 片平均初译通过率 <b>{passPercent}%</b>
      </span>
      {#if stats.term_prefs}
        <span class="dot"></span>
        <span class="stat"><b>{stats.term_prefs}</b> 条词偏好</span>
      {/if}
    </div>
  </div>

  <!-- 录入卡：三列 2 行自适应 textarea（长句完整可见，不横向裁切） -->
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
          placeholder="焦らされて怒ってるでしょ"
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
          placeholder="被吊着胃口不爽了吧"
          autocomplete="off"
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
          placeholder="被我们这样挑逗，受不了吧"
          autocomplete="off"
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
        <Icon name="star" size={12} />
      </button>
      <MacButton
        variant="primary"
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
    <span class="count">{examples.length} / {allActive.length}</span>
  </section>

  {#if styleMemory.selectedIds.length}
    <div class="bulk-bar" data-sty-bulk>
      <span>已选 {styleMemory.selectedIds.length} 条</span>
      <SelectControl
        class="sort-select"
        selectClass="sty-move"
        value={styleMemory.active}
        ariaLabel="移到哪个分组"
        data-sty-bulk-target
        onchange={(e) => void moveSelectedExamples(e.currentTarget.value)}
      >
        {#each profiles as profile (profile.id)}
          <option value={profile.id}>移到「{profile.name}」</option>
        {/each}
      </SelectControl>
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
          <span></span>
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
          >
            <label class="row-check" title="勾选后可批量移到别的分组">
              <CheckBox
                checked={styleMemory.selectedIds.includes(row.id)}
                ariaLabel={`勾选「${row.jp}」`}
                onclick={() => toggleStyleSelect(row.id)}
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
                <Icon name="star" size={11} />
              </button>
              <button
                type="button"
                class="mini"
                data-sty-edit={row.id}
                title="编辑这条样本"
                aria-label="编辑这条样本"
                onclick={() => openStyleEdit(row)}
              >
                <Icon name="pencil" size={11} />
              </button>
              <button
                type="button"
                class="mini"
                data-sty-copy={row.id}
                title="复制三列"
                aria-label="复制三列"
                onclick={() => void copyStyleEntry(row)}
              >
                <Icon name="copy" size={11} />
              </button>
              <button
                type="button"
                class="mini danger"
                data-sty-del={row.id}
                title="删除这条样本"
                aria-label="删除这条样本"
                onclick={() => void removeExample(row)}
              >
                <Icon name="trash" size={11} />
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
        description="按假名折叠后子串命中即注入提示词：`我慢汁 → 前列腺液（不用：先走汁）`，比整句示范更省 token。"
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

<!-- 0-token 挖矿：把已躺在样本里的规律摆出来，采纳才落库（S-B5） -->
<ModalSheet
  bind:open={styleMemory.mineOpen}
  title="从样本里挖出的规律"
  subtitle="纯本地统计，不联网、不花 token · 每条都要你点「采纳」才会写进库"
  width={720}
  onclose={closeStyleMine}
>
  <div class="mine" data-sty-mine-sheet>
    {#if styleMemory.mineBusy}
      <p class="mine-empty">正在统计…</p>
    {:else}
      {#if styleMemory.mineRule}
        <section class="mine-sec">
          <h3>标点规律</h3>
          <p class="mine-rule">{styleMemory.mineRule}</p>
          <div class="mine-acts">
            <MacButton size="sm" variant="ghost" data-sty-mine-copy-rule onclick={() => void copyStyleRule()}>
              复制这条规则
            </MacButton>
          </div>
        </section>
      {/if}

      {#if styleMemory.mineTermPrefs.length}
        <section class="mine-sec">
          <h3>词偏好建议（{styleMemory.mineTermPrefs.length}）</h3>
          <p class="mine-tip">比整句示范省得多，而且 100% 命中这几种说法。</p>
          {#each styleMemory.mineTermPrefs as row (row.jp)}
            <div class="mine-row" data-sty-mine-pref>
              <span class="mine-jp">{row.jp}</span>
              <span class="mine-arrow">→</span>
              <span class="mine-good">{row.prefer}</span>
              {#if row.avoid.length}
                <span class="mine-avoid">不用：{row.avoid.join(' / ')}</span>
              {/if}
              <span class="mine-support">出现 {row.support} 次</span>
              <MacButton size="sm" variant="ghost" onclick={() => void adoptMinedPref(row)}>
                采纳
              </MacButton>
            </div>
          {/each}
        </section>
      {/if}

      {#if styleMemory.mineDuplicates.length}
        <section class="mine-sec">
          <h3>近重复（{styleMemory.mineDuplicates.length} 组）</h3>
          <p class="mine-tip">只差标点或空格的变体，保留最早那条、删掉其余的。</p>
          {#each styleMemory.mineDuplicates as group (group.key)}
            <div class="mine-row" data-sty-mine-dup>
              <span class="mine-dup-terms">{group.terms.join(' ／ ')}</span>
              <span class="mine-support">{group.remove_ids.length} 条可清理</span>
              <MacButton size="sm" variant="ghost" onclick={() => void removeMinedDuplicates(group)}>
                只留最早那条
              </MacButton>
            </div>
          {/each}
        </section>
      {/if}

      {#if styleMemory.minePins.length}
        <section class="mine-sec">
          <h3>黄金置顶推荐（{styleMemory.minePins.length}）</h3>
          <p class="mine-tip">还没有置顶时，这几条最能体现「差在哪」。</p>
          {#each styleMemory.minePins as pin (pin.id)}
            <div class="mine-row" data-sty-mine-pin>
              <span class="mine-jp">{pin.jp}</span>
              <span class="mine-good">{pin.good_zh}</span>
              <MacButton size="sm" variant="ghost" onclick={() => void adoptMinedPin(pin)}>
                置顶
              </MacButton>
            </div>
          {/each}
        </section>
      {/if}

      {#if !styleMemory.mineRule && !styleMemory.mineTermPrefs.length && !styleMemory.mineDuplicates.length && !styleMemory.minePins.length}
        <p class="mine-empty">样本还太少（或已经很干净），没有可采纳的建议。</p>
      {/if}
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">挖矿只读 · 采纳才落库</span>
      <MacButton size="sm" variant="ghost" onclick={closeStyleMine}>知道了</MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .sty-page {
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
  .menu-anchor {
    position: relative;
  }
  .menu {
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: 10;
    min-width: 170px;
    display: flex;
    flex-direction: column;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    border: 0.5px solid var(--line);
    background: var(--raise);
    box-shadow: var(--shadow-card);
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
  }
  .menu button:hover {
    background: var(--fill);
    color: var(--ink);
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

  /* ---------------- 录入卡 ---------------- */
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
    font-size: 10px;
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
    font-size: 10.5px;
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
    font-size: 10.5px;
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
    font-size: 10.5px;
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
    grid-template-columns: 22px minmax(180px, 1.1fr) minmax(160px, 1fr) minmax(200px, 1.3fr) 92px;
    gap: var(--sp-3);
    align-items: start;
    padding: var(--sp-2) var(--sp-3);
  }
  .row-head {
    font-size: 10.5px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
    border-bottom: 0.5px solid var(--line-2);
    padding-bottom: 6px;
  }
  .row {
    position: relative;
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
    font-size: 9.5px;
    color: var(--ink-3);
  }
  .cell.bad {
    color: var(--danger);
    text-decoration: line-through;
    text-decoration-thickness: 1px;
    opacity: 0.84;
  }
  .cell.good {
    color: var(--ink-2);
  }
  .reason {
    display: block;
    margin-top: 2px;
    font-size: 10.5px;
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
    font-size: 10px;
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
    width: 22px;
    height: 22px;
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
    font-size: 10px;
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
    font-size: 10.5px;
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
    color: var(--danger);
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
    font-size: 10.5px;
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
  /* ---- 挖矿弹窗（2026-12-13 / S-B5） ---- */
  .mine {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    max-height: 60vh;
    overflow: auto;
  }
  .mine-sec {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .mine-sec h3 {
    margin: 0;
    font-size: var(--fs-section);
    font-weight: 600;
    color: var(--ink);
  }
  .mine-tip,
  .mine-empty {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .mine-rule {
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    font-size: var(--fs-sm);
    line-height: 1.6;
    color: var(--ink-2);
  }
  .mine-acts {
    display: flex;
    gap: var(--sp-2);
  }
  .mine-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 5px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    font-size: var(--fs-sm);
  }
  .mine-jp {
    font-family: var(--font-cue);
    color: var(--ink);
  }
  .mine-arrow {
    color: var(--ink-3);
  }
  .mine-good {
    color: var(--accent-text);
  }
  .mine-avoid {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .mine-support {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .mine-dup-terms {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-cue);
    color: var(--ink-2);
  }

  /* ---- 多选与批量迁移 ---- */
  .bulk-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 5px var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .bulk-bar > span {
    flex: 1 1 auto;
  }
  .row-check {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
  }

  .import-hint {
    flex: 1;
    min-width: 0;
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .hint {
    font-size: 10.5px;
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
