<script lang="ts">
  /**
   * 双引擎复核页：全宽双栏 Diff 舞台（Xcode Diff / Kaleidoscope 质感）。
   * 契约不变：1:1 对齐、实时 diff、单句采用走 updateCue 统一历史、范围写回二次确认。
   */
  import Icon from '../components/Icon.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import StatusStrip, { type StatusItem } from '../components/ai/StatusStrip.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { CheckBox, EmptyState, IconButton, InfoTooltip, MacButton, PopoverControl, SegmentedControl, VirtualList } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { app, focusRange, jumpToCue, setView, toast, updateCue } from '../lib/store.svelte';
  import { setAiMode } from '../lib/aiWorkspace.svelte';
  import { rememberAiTab } from '../lib/aiTab.svelte';
  import { hasBlockingModalOpen } from '../lib/modalGuard.svelte';
  import { isCueFlagged } from '../lib/reviewFlags';
  import { toggleFlagAt } from '../lib/reviewFlags.svelte';
  import { chooseTarget } from '../lib/transcribeTask.svelte';
  import { monitorSrc } from '../lib/monitorSource';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { mediaUnplayable } from '../lib/videoFallback';
  import {
    adoptAltText,
    altEngineLabel,
    altParamsLabel,
    altIsImported,
    deleteAltReview,
    dual,
    importAltReview,
    insertAltCue,
    loadAltDiff,
    refreshAltReview,
    replacePrimaryWithAlt,
    setDualScope,
    setDualSort,
    setIgnorePunct,
  } from '../lib/dualReview.svelte';
  import {
    replaceConfirmText,
    replaceIsDestructive,
    replaceLabel,
    scopeBanner,
    scopeEmptyHint,
    scopeName,
    scopeRangeLabel,
    scopeStatSuffix,
    scopeTabLabel,
  } from '../lib/dualScope';
  import { tcShort } from '../lib/time';
  import { recallScroll, rememberScroll } from '../lib/scrollMemory';
  import type { DualRow } from '../lib/api';

  type FilterTab = 'all' | 'diff' | 'only_a' | 'only_b';

  let filterOpen = $state(false);
  let altMenuOpen = $state(false);
  let filterTab = $state<FilterTab>(dual.onlyDiff ? 'diff' : 'all');
  let listEl = $state<HTMLDivElement | null>(null);
  let virtualList = $state<ReturnType<typeof VirtualList<DualRow>> | null>(null);
  let activeIdx = $state(-1);
  let editingKey = $state('');
  let editDraft = $state('');

  const mediaSrc = $derived(
    monitorSrc(app.media),
  );

  const stats = $derived(dual.stats);
  const aCount = $derived(stats?.a_count ?? app.cues.length);
  const bCount = $derived(stats?.b_count ?? dual.count);
  const scope = $derived(dual.scope);
  const scoped = $derived(Boolean(scope && scope.kind !== 'all'));
  const banner = $derived(scopeBanner(scope));
  const totalA = $derived(dual.totalA || app.cues.length);
  const totalB = $derived(dual.totalB || dual.count);

  const diffTotal = $derived(
    (stats?.diff ?? 0) + (stats?.only_a ?? 0) + (stats?.only_b ?? 0),
  );

  /**
   * 顶部过滤分段的四个徽标（2026-12 前端优化 · P5-1 · 决策 #6）。
   *
   * **四个都有框**：同色系淡底 + 描边的统一徽标皮肤 ——
   * 全部 12（中性灰）/ 差异 5（warn 琥珀）/ 仅 A 3（danger 红）/ 仅 B（accent 蓝）。
   *
   * 旧代码只有「仅 A」有框（`badgeTone: 'danger'`），其余三个是纯文字，
   * 看起来像样式坏了。而且颜色成了唯一的信息载体 —— `DESIGN.md` 的无障碍
   * 要求不认这个。现在四个的形状一致，靠**颜色 + 位置**区分。
   */
  const filterOptions = $derived([
    {
      value: 'all',
      label: '全部',
      badge: String(dual.rows.length),
      badgeTone: 'muted' as const,
      title: '显示当前范围的全部对照行',
    },
    {
      value: 'diff',
      label: '差异',
      badge: String(diffTotal),
      badgeTone: 'warn' as const,
      title: '只看文本不同、仅 A、仅 B 的差异行',
    },
    {
      value: 'only_a',
      label: '仅 A',
      badge: String(stats?.only_a ?? 0),
      badgeTone: 'danger' as const,
      title: '只看 A 独有（B 漏句）',
    },
    {
      value: 'only_b',
      label: '仅 B',
      badge: String(stats?.only_b ?? 0),
      badgeTone: 'accent' as const,
      title: '只看 B 独有（A 漏句）',
    },
  ]);

  function onFilterTabChange(next: string) {
    const tab = next as FilterTab;
    filterTab = tab;
    dual.onlyDiff = tab !== 'all';
  }

  function onOnlyDiffToggle(checked: boolean) {
    dual.onlyDiff = checked;
    filterTab = checked ? 'diff' : 'all';
  }

  const filteredRows = $derived.by(() => {
    if (filterTab === 'all') return dual.rows;
    if (filterTab === 'only_a') return dual.rows.filter((row) => row.kind === 'only_a');
    if (filterTab === 'only_b') return dual.rows.filter((row) => row.kind === 'only_b');
    return dual.rows.filter((row) => row.kind !== 'same');
  });

  const CHAR_HIGHLIGHT_MIN_RATIO = 0.35;

  const rows = $derived(
    dual.sort === 'ratio-asc'
      ? [...filteredRows].sort((a, b) => {
          const rank = (row: (typeof filteredRows)[number]) =>
            row.kind === 'diff' ? (row.ratio < CHAR_HIGHLIGHT_MIN_RATIO ? 0 : 1) : 2;
          return rank(a) - rank(b) || a.ratio - b.ratio || a.start - b.start;
        })
      : filteredRows,
  );

  const replaceTitle = $derived(
    scope?.replace_mode === 'range'
      ? `只替换${scopeRangeLabel(scope)}窗口内的 A 字幕，其它章节一条不动；一步历史，⌘Z 可整批退回`
      : '整列用第二版覆盖核对台；只压一步历史，⌘Z 可整批退回',
  );

  const infoTipText = 'j/k 换行 · Space 试听 · E 原地编辑 · B 存疑书签';

  function sendToDualPolish(): void {
    altMenuOpen = false;
    setAiMode('dual');
    rememberAiTab('polish');
    setView('polish');
    if (scoped && scope) {
      toast(`已切换到 AI 双源润色（当前聚焦：${scopeName(scope)}）`);
    }
  }

  const statusItems = $derived.by((): StatusItem[] => {
    const out: StatusItem[] = [];
    if (dual.exists && dual.error) {
      out.push({
        id: 'dual-err',
        level: 0,
        tone: 'err',
        text: dual.error,
        actions: retryAction,
      });
    }
    if (dual.exists && scoped && banner) {
      out.push({
        id: 'dual-scope',
        level: 2,
        tone: 'info',
        text: banner,
        actions: dualPolishAction,
      });
    }
    return out;
  });

  function goTranscribe(): void {
    if (app.cues.length) chooseTarget('alt');
    setView('transcribe');
  }

  async function importB() {
    altMenuOpen = false;
    await importAltReview();
  }

  let loadedDiffSignature = '';
  $effect(() => {
    if (!app.connected || app.view !== 'dual') return;
    const sig = `${app.media?.id ?? ''}:${app.cuesRevision}`;
    if (sig === loadedDiffSignature) return;
    loadedDiffSignature = sig;
    void loadAltDiff();
  });

  function rowKey(row: DualRow): string {
    return `${row.a_indices.join('-')}:${row.b_indices.join('-')}`;
  }

  const listKey = $derived(
    `dual:${dual.mediaId}:${dual.createdAt}:${filterTab}:${
      dual.ignorePunct ? 'punct' : 'strict'
    }:${dual.sort}`,
  );
  let restoredKey = '';

  $effect(() => {
    const key = listKey;
    if (!listEl || !dual.rows.length || restoredKey === key) return;
    restoredKey = key;
    const target = recallScroll(key);
    const apply = () => {
      if (!listEl) return;
      listEl.scrollTop = target;
      rememberScroll(key, listEl.scrollTop);
    };
    apply();
    requestAnimationFrame(apply);
  });

  function onListScroll() {
    if (listEl) rememberScroll(listKey, listEl.scrollTop);
  }

  $effect(() => {
    if (!rows.length) {
      activeIdx = -1;
      return;
    }
    if (activeIdx >= rows.length) activeIdx = rows.length - 1;
  });

  function selectRow(idx: number, scroll = false) {
    if (!rows.length) return;
    const clamped = Math.max(0, Math.min(rows.length - 1, idx));
    activeIdx = clamped;
    if (scroll) virtualList?.scrollToIndex(clamped, 'auto');
  }

  function focusOnMount(node: HTMLTextAreaElement) {
    node.focus();
    node.setSelectionRange(node.value.length, node.value.length);
  }

  function startRowEdit(row: DualRow) {
    const aIdx = row.a_indices[0];
    if (aIdx === undefined) {
      toast('这一行只有第二版有，无法直接编辑 A 稿', 'warn');
      return;
    }
    editingKey = rowKey(row);
    editDraft = app.cues[aIdx]?.text ?? row.a_text;
  }

  async function commitRowEdit(row: DualRow) {
    const key = rowKey(row);
    if (editingKey !== key) return;
    editingKey = '';
    const aIdx = row.a_indices[0];
    if (aIdx === undefined) return;
    const next = editDraft.trim();
    const prev = app.cues[aIdx]?.text ?? row.a_text;
    if (!next || next === prev) return;
    await updateCue(aIdx, { text: next }, `双引擎复核编辑：第 ${aIdx + 1} 条`);
  }

  function onRowEditKey(e: KeyboardEvent, row: DualRow) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void commitRowEdit(row);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      editingKey = '';
    }
  }

  function isEditableTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
  }

  function onWindowKey(e: KeyboardEvent) {
    if (app.view !== 'dual' || !rows.length) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (hasBlockingModalOpen()) return;
    if (editingKey || isEditableTarget(e.target)) return;

    const k = e.key;
    if (k === 'j' || k === 'ArrowDown') {
      e.preventDefault();
      selectRow(activeIdx < 0 ? 0 : activeIdx + 1, true);
    } else if (k === 'k' || k === 'ArrowUp') {
      e.preventDefault();
      selectRow(activeIdx <= 0 ? 0 : activeIdx - 1, true);
    } else if (k === ' ') {
      e.preventDefault();
      const idx = activeIdx < 0 ? 0 : activeIdx;
      selectRow(idx, true);
      auditionRow(rows[idx]);
    } else if (k === 'b' || k === 'B') {
      e.preventDefault();
      const idx = activeIdx < 0 ? 0 : activeIdx;
      const aIdx = rows[idx]?.a_indices[0];
      if (aIdx === undefined) {
        toast('B 独有条目暂不支持存疑书签', 'warn');
        return;
      }
      void toggleFlagAt(aIdx);
    } else if (k === 'e' || k === 'E') {
      e.preventDefault();
      const idx = activeIdx < 0 ? 0 : activeIdx;
      selectRow(idx, true);
      startRowEdit(rows[idx]);
    }
  }

  $effect(() => () => stopAudition());

  function goto(row: DualRow) {
    const index = row.a_indices[0];
    if (index === undefined) {
      toast('这一行只有第二版有，先在核对台补上对应句子再定位', 'warn');
      return;
    }
    dual.anchor = rowKey(row);
    setView('review');
    jumpToCue(index, { seek: false });
    focusRange(row.start, row.end);
  }

  function auditionRow(row: DualRow) {
    auditionCue({
      key: rowKey(row),
      start: row.start,
      end: row.end,
      mediaSrc,
      unplayable: mediaUnplayable(app.media),
      tc: tcShort(row.start),
      label: row.a_indices.length ? `#${row.a_indices[0] + 1}` : '仅 B',
      text: row.a_text || row.b_text,
    });
  }

  async function adopt(row: DualRow) {
    const index = row.a_indices[0];
    if (index === undefined) {
      toast('这一行只有第二版有，先在核对台插入对应句子再采用', 'warn');
      return;
    }
    if (dual.adopting >= 0) return;
    if (await adoptAltText(index, row.b_text)) {
      toast(`已采用第二版：第 ${index + 1} 条（⌘Z 可撤回）`);
    }
  }

  async function discard() {
    altMenuOpen = false;
    if (
      !(await confirmSheet({
        title: '丢弃第二版字幕？',
        message: '核对台不会改动；下次切回这部片也不会再出现。',
        confirmLabel: '丢弃',
        destructive: true,
      }))
    ) return;
    if (await deleteAltReview()) await refreshAltReview();
  }

  async function replaceAll() {
    const focus = dual.scope;
    const mode = focus?.replace_mode ?? 'all';
    if (
      !(await confirmSheet({
        title: '用第二版覆盖主稿？',
        message: replaceConfirmText(focus, totalA, totalB),
        confirmLabel: '覆盖',
        destructive: true,
      }))
    ) return;
    const confirmTrim = mode === 'all' && (focus?.would_trim ?? 0) > 0;
    if (await replacePrimaryWithAlt(true, { mode, confirmTrim })) {
      setView('review');
    }
  }

  function isLowSimilarity(row: (typeof dual.rows)[number]): boolean {
    return Boolean(row.char_ops) && row.ratio < CHAR_HIGHLIGHT_MIN_RATIO;
  }

  function phraseOps(
    row: (typeof dual.rows)[number],
    side: 'a' | 'b',
  ): { op: string; text: string }[] {
    const ops = row.char_ops ?? [];
    const want = side === 'a' ? 'del' : 'ins';
    const out: { op: string; text: string }[] = [];
    let buffer = '';
    const flush = () => {
      if (!buffer) return;
      out.push({ op: want, text: buffer });
      buffer = '';
    };
    for (const op of ops) {
      if (op.op === want) {
        buffer += op.text;
      } else if (op.op === 'eq') {
        flush();
        out.push({ op: 'eq', text: op.text });
      } else {
        continue;
      }
    }
    flush();
    return out.length ? out : [{ op: 'eq', text: side === 'a' ? row.a_text : row.b_text }];
  }

  function opText(row: (typeof dual.rows)[number], side: 'a' | 'b'): { op: string; text: string }[] {
    if (!row.char_ops) {
      return [{ op: 'eq', text: side === 'a' ? row.a_text : row.b_text }];
    }
    if (row.ratio < CHAR_HIGHLIGHT_MIN_RATIO) return phraseOps(row, side);
    return row.char_ops
      .filter((op) => (side === 'a' ? op.op !== 'ins' : op.op !== 'del'))
      .map((op) => ({ op: op.op, text: op.text }));
  }
</script>

<svelte:window onkeydown={onWindowKey} />

{#snippet retryAction()}
  <MacButton variant="link" size="sm" onclick={() => void loadAltDiff()}>重试</MacButton>
{/snippet}

{#snippet dualPolishAction()}
  <MacButton variant="link" size="sm" onclick={sendToDualPolish}>
    <span>用 AI 双源润色本段</span>
    <Icon name="arrow-right" size={11} />
  </MacButton>
{/snippet}

<WorkbenchDiffLayout framed={dual.exists} class="dual">
  {#snippet left()}
    {#if dual.exists}
      <SegmentedControl
        size="sm"
        options={filterOptions}
        value={filterTab}
        ariaLabel="行筛选"
        onchange={onFilterTabChange}
      />
    {/if}
  {/snippet}

  {#snippet center()}
    {#if dual.exists}
      <div class="versions">
        <span class="ver a"><b>A</b> 核对台 <i>{aCount}</i></span>
        <span class="arrow" aria-hidden="true">⇄</span>
        <span class="ver b" title={altParamsLabel()}>
          <b>B</b> {altEngineLabel()} <i>{bCount}</i>
        </span>
        {#if scoped && (totalA !== aCount || totalB !== bCount)}
          <span class="count-note total" title={`整份：A ${totalA} 条 / B ${totalB} 条`}>
            全片 {totalA}·{totalB}
          </span>
        {/if}
        <!--
          P5-3：「行数不同」这枚胶囊删了 —— 右侧已经写着
          `A 核对台 12 ⇄ B Qwen3-ASR 9`，两个数字就在那里，
          这枚胶囊说的是同一件事（废话胶囊）。
        -->
      </div>

      <PopoverControl bind:open={filterOpen} align="right" width={360} ariaLabel="筛选与范围">
        {#snippet trigger({ open: isOpen, toggle })}
          <MacButton
            variant="secondary"
            size="sm"
            active={isOpen || scoped || dual.sort === 'ratio-asc'}
            class="dual-filter-btn"
            ariaExpanded={isOpen}
            ariaHaspopup="dialog"
            onclick={toggle}
            title="筛选范围、忽略标点与排序"
          >
            <Icon name="range" size={12} />
            <span>{scoped && scope ? scopeName(scope) : '对照范围'}</span>
            <Icon name="chevron-down" size={10} />
          </MacButton>
        {/snippet}

        {#snippet children()}
          <div class="df-pop">
            {#if scope}
              <div class="df-sec">
                <div class="df-sec-head">
                  <span>对照范围</span>
                  {#if dual.scopeTouched}
                    <button
                      type="button"
                      class="aiw-link"
                      onclick={() => void setDualScope('auto')}
                    >
                      自动聚焦
                    </button>
                  {/if}
                </div>
                <div class="scope-tabs" role="group" aria-label="对照范围">
                  {#each scope.options as option (option.key)}
                    <button
                      type="button"
                      class="scope-tab"
                      class:on={scope.key === option.key}
                      aria-pressed={scope.key === option.key}
                      onclick={() => void setDualScope(option.key)}
                      title={`${scopeRangeLabel(option)}：A ${option.a_count} 条 / B ${option.b_count} 条`}
                    >
                      {scopeTabLabel(option)}
                    </button>
                  {/each}
                </div>
              </div>
            {/if}

            <div class="df-sec">
              <div class="df-sec-head"><span>比对选项</span></div>
              <div class="df-checks">
                <label class="chk" title="勾选时仅标点/空格差异不计入差异">
                  <CheckBox
                    checked={dual.ignorePunct}
                    ariaLabel="忽略标点与空格"
                    onclick={() => void setIgnorePunct(!dual.ignorePunct)}
                  />
                  <span>忽略标点与空格</span>
                  {#if dual.ignorePunct && (stats?.punct_only ?? 0) > 0}
                    <span class="punct-badge">已忽略 {stats?.punct_only} 处</span>
                  {/if}
                </label>
                <label class="chk">
                  <CheckBox
                    checked={dual.onlyDiff}
                    ariaLabel="只看差异"
                    onclick={() => onOnlyDiffToggle(!dual.onlyDiff)}
                  />
                  <span>只看差异</span>
                </label>
                <label class="chk" title="相似度最低排最前">
                  <CheckBox
                    checked={dual.sort === 'ratio-asc'}
                    ariaLabel="按差异大小排"
                    onclick={() => setDualSort(dual.sort === 'ratio-asc' ? 'time' : 'ratio-asc')}
                  />
                  <span>按差异大小排</span>
                </label>
              </div>
            </div>

            <div class="df-sec">
              <div class="df-sec-head">
                <span>统计口径</span>
                {#if scoped && scope}
                  <span class="scope-chip">{scopeName(scope)} · {scopeStatSuffix(scope)}</span>
                {/if}
              </div>
              <div class="stats">
                <span class="chip same">一致 <b>{stats?.same ?? 0}</b></span>
                <span class="chip diff">修改 <b>{stats?.diff ?? 0}</b></span>
                <span class="chip only-a">仅 A <b>{stats?.only_a ?? 0}</b></span>
                <span class="chip only-b">仅 B <b>{stats?.only_b ?? 0}</b></span>
              </div>
              <p class="stats-note">
                侧栏数字是<b>待复核区段</b>
                <b class="block-count">{stats?.badge ?? 0}</b>
                段 —— 上面四项合计
                <b>{diffTotal}</b>
                行，首尾相接（间隔 ≤2 秒）的分歧并成一段，相似度 ≥85% 的措辞微调与一两字的语气词不计。
              </p>
            </div>
          </div>
        {/snippet}
      </PopoverControl>
    {/if}
  {/snippet}

  {#snippet right()}
    {#if dual.exists}
      <MacButton
        variant={replaceIsDestructive(scope) ? 'destructive' : 'secondary'}
        size="sm"
        class="overwrite {replaceIsDestructive(scope) ? 'danger' : 'safe'}"
        onclick={replaceAll}
        disabled={dual.loading || dual.replacing}
        title={replaceTitle}
      >
        <Icon name={scope?.replace_mode === 'range' ? 'range' : 'merge'} size={11} />
        <span>{replaceLabel(scope, dual.replacing)}</span>
      </MacButton>

      <PopoverControl
        bind:open={altMenuOpen}
        align="right"
        variant="menu"
        width={184}
        panelClass="dual-b-menu"
        ariaLabel="B 版字幕操作"
      >
        {#snippet trigger({ open: isOpen, toggle })}
          <MacButton
            variant="secondary"
            size="sm"
            class="dual-b-trigger"
            active={isOpen}
            onclick={toggle}
            title="导入或丢弃第二版字幕"
            ariaLabel="B 版操作"
            ariaExpanded={isOpen}
            ariaHaspopup="menu"
          >
            <Icon name="doc" size={12} />
            <span>B 版</span>
            <Icon name="chevron-down" size={10} />
          </MacButton>
        {/snippet}

        {#snippet children()}
          <div class="dual-menu" role="menu">
            <button type="button" class="dual-menu-item" role="menuitem" onclick={sendToDualPolish}>
              <Icon name="sparkle" size={12} />
              <span>送去 AI 双源润色 →</span>
            </button>
            <div class="dual-menu-sep" role="separator"></div>
            <button type="button" class="dual-menu-item" role="menuitem" onclick={importB}>
              <Icon name="folder" size={12} />
              <span>导入字幕替换 B 版</span>
            </button>
            <div class="dual-menu-sep" role="separator"></div>
            <button type="button" class="dual-menu-item danger" role="menuitem" onclick={discard}>
              <Icon name="trash" size={12} />
              <span>丢弃第二版</span>
            </button>
          </div>
        {/snippet}
      </PopoverControl>

      <InfoTooltip text={infoTipText} placement="bottom" label="对照说明与快捷键" />
    {/if}
  {/snippet}

  {#snippet banners()}
    {#if statusItems.length}
      <StatusStrip items={statusItems} variant="inline" />
    {/if}
  {/snippet}

  {#if dual.loading && !dual.rows.length}
    <div class="blank"><div class="et">正在对齐两份字幕…</div></div>
  {:else if !dual.exists}
    <EmptyState
      icon="rows"
      title="还没有第二版字幕"
      text="在转写页把产出选成「第二版」并换一个引擎转写，或直接导入已有字幕作为 B 版对照。"
    >
      {#snippet actions()}
        <MacButton variant="primary" size="md" onclick={goTranscribe}>去转写页生成第二版</MacButton>
        <MacButton variant="secondary" size="md" onclick={importB}>导入已有字幕作为 B 版</MacButton>
      {/snippet}
    </EmptyState>
  {:else}
    <div class="cols">
      <span class="c-time">时间码</span>
      <span class="c-side">A · 核对台（双击可改）{#if scoped}<i class="col-scope">仅本段</i>{/if}</span>
      <span class="c-mark" title="一致 / 修改 / 仅 A / 仅 B">
        对照
      </span>
      <span class="c-side">B · {altEngineLabel()}（只读参考）</span>
      <span class="c-act">操作</span>
    </div>

    {#if !rows.length}
      <div class="blank small">
        <EmptyState
          size="panel"
          icon="check"
          title={scoped ? `「${scopeName(scope)}」没有匹配条目` : '没有匹配条目'}
          text={scoped
            ? `${scopeEmptyHint(scope)} 切换到「全部」可以查看本段全量对照。`
            : '两份字幕在当前过滤条件下没有差异，切换到「全部」可以查看全量对照。'}
        />
      </div>
    {:else}
      <VirtualList
        bind:this={virtualList}
        class="list"
        bind:scrollEl={listEl}
        onscroll={onListScroll}
        items={rows}
        estimateSize={() => 44}
        getKey={(row) => rowKey(row)}
        resetKey={`${filterTab}:${dual.sort}:${dual.ignorePunct}`}
      >
        {#snippet children(row, rowIdx)}
          {@const key = rowKey(row)}
          {@const playing = audition.key === key}
          {@const low = isLowSimilarity(row)}
          {@const aIdx = row.a_indices[0]}
          {@const flagged = aIdx !== undefined && isCueFlagged(app.cues[aIdx], app.uncertain)}
          <div
            class="row kind-{row.kind}"
            class:anchor={dual.anchor === key}
            class:active={activeIdx === rowIdx}
            class:auditioning={playing}
            data-kind={row.kind}
            data-low={low ? 'true' : undefined}
            onclick={() => selectRow(rowIdx)}
          >
            <button
              class="c-time"
              onclick={() => goto(row)}
              title={row.a_indices.length ? '回到核对台定位这一句' : 'B 独有的句子'}
            >
              <span class="tc">{tcShort(row.start)}</span>
              <span class="idx">
                {#if row.a_indices.length}#{row.a_indices[0] + 1}{/if}
                {#if flagged}<span class="flag-dot" title="已标记存疑书签">●</span>{/if}
              </span>
            </button>

            <div class="c-side a" class:editable={row.a_indices.length > 0} ondblclick={() => startRowEdit(row)}>
              {#if editingKey === key}
                <textarea
                  class="edit-box"
                  use:focusOnMount
                  bind:value={editDraft}
                  onkeydown={(e) => onRowEditKey(e, row)}
                  onblur={() => void commitRowEdit(row)}
                  spellcheck="false"
                ></textarea>
              {:else if row.a_indices.length}
                {#if row.char_ops}
                  {#each opText(row, 'a') as op}
                    {#if op.op === 'del'}<mark class="del" title="仅 A 存在，B 无对应文本">{op.text}</mark>{:else}{op.text}{/if}
                  {/each}
                {:else}
                  {row.a_text}
                {/if}
              {:else}
                <span class="placeholder">—</span>
              {/if}
            </div>

            <div class="c-mark">
              <span
                class="mark"
                class:same={row.kind === 'same'}
                class:diff={row.kind === 'diff'}
                class:only-a={row.kind === 'only_a'}
                class:only-b={row.kind === 'only_b'}
                class:low={low}
                title={row.kind === 'same'
                  ? '文本一致'
                  : row.kind === 'diff'
                    ? low
                      ? `整句差异较大（相似度 ${(row.ratio * 100).toFixed(0)}%）：专名听错或整句幻觉多落在这一档，彩色片段是对侧没有的字`
                      : `文本不同（相似度 ${(row.ratio * 100).toFixed(0)}%）`
                    : row.kind === 'only_a'
                      ? '仅 A 有（B 漏句）'
                      : '仅 B 有（A 漏句）'}
              >
                {row.kind === 'same' ? '一致' : row.kind === 'diff' ? '修改' : row.kind === 'only_a' ? '仅 A' : '仅 B'}
              </span>
            </div>

            <div class="c-side b">
              {#if row.b_indices.length}
                {#if row.char_ops}
                  {#each opText(row, 'b') as op}
                    {#if op.op === 'ins'}<mark class="ins" title="只在第二版中出现">{op.text}</mark>{:else}{op.text}{/if}
                  {/each}
                {:else}
                  {row.b_text}
                {/if}
              {:else}
                <span class="placeholder">—</span>
              {/if}
            </div>

            <div class="c-act">
              <MacButton
                variant="ghost"
                size="sm"
                active={playing}
                class="act-btn {playing ? 'on' : ''}"
                onclick={() => auditionRow(row)}
                title={playing ? '停止试听' : '试听这一句（原声）'}
                ariaLabel={playing ? '停止试听这一句' : '试听这一句'}
              >
                <Icon name={playing ? 'pause' : 'play'} size={10} />
                <span class="act-t">{playing ? '停止' : '试听'}</span>
              </MacButton>
              {#if row.a_indices.length > 0}
                <IconButton
                  size="sm"
                  label="原地微调 A 稿（E）"
                  onclick={() => startRowEdit(row)}
                >
                  <Icon name="pencil" size={11} />
                </IconButton>
              {/if}
              {#if row.kind === 'diff'}
                <MacButton
                  variant="ghost"
                  size="sm"
                  class="act-btn adopt"
                  onclick={() => void adopt(row)}
                  disabled={dual.adopting >= 0}
                  title="采用 B 版替换此句（⌘Z）"
                  ariaLabel={`采用第二句：第 ${(row.a_indices[0] ?? 0) + 1} 条`}
                >
                  <Icon name="check" size={10} />
                  <span class="act-t">{dual.adopting === row.a_indices[0] ? '采用中…' : '采用 B'}</span>
                </MacButton>
              {:else if row.kind === 'only_b'}
                <MacButton
                  variant="ghost"
                  size="sm"
                  class="act-btn adopt"
                  onclick={() => void insertAltCue(row)}
                  disabled={dual.adopting >= 0}
                  title="按 B 版时间码插入到核对台（⌘Z 可撤回）"
                  ariaLabel="插入第二版漏句到核对台"
                >
                  <Icon name="plus" size={10} />
                  <span class="act-t">插入</span>
                </MacButton>
              {/if}
            </div>
          </div>
        {/snippet}
      </VirtualList>
    {/if}
  {/if}
</WorkbenchDiffLayout>

<style>
  .versions {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    margin-left: auto;
  }
  .ver {
    display: inline-flex;
    align-items: baseline;
    gap: var(--sp-1);
    font-size: 12px;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .ver b {
    font-size: var(--fs-label);
    font-weight: 700;
    color: var(--ink-3);
  }
  .ver i {
    font-style: normal;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .arrow {
    color: var(--ink-3);
    font-size: 11px;
  }
  .count-note {
    font-size: 11px;
    line-height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .count-note.total {
    color: var(--accent-text);
    background: var(--accent-soft);
  }

  /* 筛选与范围 Popover */
  .df-pop {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .df-sec {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .df-sec + .df-sec {
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .df-sec-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11px;
    font-weight: 600;
    color: var(--ink-3);
  }
  .df-checks {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink);
    cursor: default;
    user-select: none;
  }
  .punct-badge {
    font-size: 11px;
    color: var(--ink-3);
    margin-left: auto;
    font-variant-numeric: tabular-nums;
  }
  .scope-tabs {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
  }
  .scope-tab {
    appearance: none;
    height: 24px;
    padding: 0 var(--sp-2);
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-pill);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    color: var(--ink-2);
    font: inherit;
    font-size: 11.5px;
    cursor: default;
  }
  .scope-tab:hover {
    background: var(--raise-hover);
    color: var(--ink);
  }
  .scope-tab.on {
    background: var(--accent-soft);
    border-color: var(--accent-line);
    box-shadow: none;
    color: var(--accent-text);
    font-weight: 600;
  }
  .stats {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
  }
  .chip {
    display: inline-flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-1);
    font-size: 11.5px;
    line-height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .chip b {
    font-weight: 600;
    color: var(--ink);
  }
  .chip.same b { color: var(--success); }
  .chip.diff b { color: var(--warn); }
  .chip.only-a b { color: var(--danger); }
  .chip.only-b b { color: var(--accent-text); }

  /* 统计口径脚注：把「行数」与「区段数」两个口径摆在一起，避免读成互相矛盾的两个数。 */
  .stats-note {
    margin: var(--sp-2) 0 0;
    font-size: 11px;
    line-height: 1.6;
    color: var(--ink-3);
  }
  .stats-note b {
    font-weight: 600;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .stats-note b.block-count {
    color: var(--accent-text);
  }

  .scope-chip {
    font-size: var(--fs-label);
    color: var(--accent-text);
    background: var(--accent-soft);
    padding: 0 6px;
    border-radius: var(--rad-pill);
    line-height: 18px;
  }

  .dual-menu {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .dual-menu-item {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 7px;
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
    line-height: 18px;
    text-align: left;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-xs);
    cursor: default;
    white-space: nowrap;
  }
  .dual-menu-item:hover {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .dual-menu-item.danger {
    color: var(--danger);
  }
  .dual-menu-item.danger:hover {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .dual-menu-sep {
    height: 0.5px;
    margin: 2px var(--sp-1);
    background: var(--line-2);
  }

  /* 全宽双栏 Diff 表 */
  .cols,
  .row {
    display: grid;
    grid-template-columns: 88px minmax(0, 1fr) 48px minmax(0, 1fr) 144px;
    column-gap: var(--sp-4);
    align-items: start;
    padding: var(--sp-2) var(--sp-4);
  }
  .cols {
    position: sticky;
    top: 0;
    z-index: 1;
    font-size: var(--fs-label);
    line-height: var(--lh-label);
    letter-spacing: 0.04em;
    color: var(--ink-3);
    background: var(--surface);
    border-bottom: 1px solid var(--line-2);
    padding-top: 7px;
    padding-bottom: 7px;
  }
  .cols .c-mark {
    text-align: center;
  }
  .cols .c-act {
    text-align: right;
  }
  .col-scope {
    margin-left: 6px;
    padding: 0 5px;
    border-radius: 3px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
    font-style: normal;
    font-weight: 600;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow: auto;
  }
  .row {
    border-bottom: 0.5px solid var(--line-2);
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    line-height: var(--lh-cue);
    transition: background var(--dur-fast) var(--ease);
  }
  .row:hover {
    background: var(--row-hover);
  }
  /* 2026-12 4D：去掉全表左缘红/绿/蓝竖条（每行都带一条像报错），
     差异类型改由中间的自解释小徽标（一致 / 修改 / 仅 A / 仅 B）承担。 */
  .row.anchor,
  .row.active {
    background: var(--accent-soft);
    box-shadow: inset 2px 0 0 var(--accent);
  }
  .flag-dot {
    margin-left: var(--sp-1);
    color: var(--warn);
    font-size: var(--fs-label);
  }
  .edit-box {
    width: 100%;
    min-height: 44px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    line-height: inherit;
    resize: vertical;
  }

  .c-time {
    display: flex;
    flex-direction: column;
    gap: 1px;
    border: 0;
    background: transparent;
    padding: 0;
    text-align: left;
    cursor: default;
    font: inherit;
  }
  .tc {
    color: var(--ink-2);
    font-family: var(--font-mono);
    font-size: 12px;
    line-height: 17px;
    font-weight: 550;
    letter-spacing: -0.01em;
    font-variant-numeric: tabular-nums;
  }
  .c-time:hover .tc {
    color: var(--accent-text);
  }
  .idx {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .c-side {
    white-space: pre-wrap;
    word-break: break-word;
    min-width: 0;
  }
  .c-side.a {
    color: var(--ink);
  }
  .c-side.a.editable {
    cursor: text;
    border-radius: var(--rad-control);
    padding: 2px 6px;
    margin: -2px -6px;
    border: 1px solid transparent;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }
  .c-side.a.editable:hover {
    border-color: var(--line);
    background: var(--row-hover);
  }
  .c-side.b {
    color: var(--ink-2);
  }

  .c-mark {
    display: grid;
    place-items: center;
  }
  .mark {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    height: 20px;
    padding: 0 6px;
    border-radius: 5px;
    font-family: var(--font-sans);
    font-size: var(--fs-label);
    font-weight: 600;
    line-height: 1;
    white-space: nowrap;
  }
  .mark.same {
    color: var(--ink-3);
    background: var(--fill);
  }
  .mark.diff {
    color: var(--warn);
    background: var(--warn-soft);
  }
  .mark.only-a {
    color: var(--danger);
    background: var(--danger-soft);
  }
  .mark.only-b {
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  /**
   * 外框**只保留一个语义**（2026-12 前端优化 · P5-2）：
   * 整句差异过大（相似度 < 阈值）时给琥珀色描边。
   *
   * 旧代码是 `class:low`（**无条件的**）—— 于是每一行的 `~` 都带着描边，
   * 看起来像样式随机出错。现在只在真正「差异过大」时才描边，语义唯一。
   */
  .mark.low {
    outline: 1px solid color-mix(in srgb, var(--diff-mod-gutter) 55%, transparent);
    outline-offset: 1px;
  }

  mark {
    border-radius: 3px;
    padding: 0 2px;
  }
  mark.del {
    background: var(--diff-del-bg);
    color: var(--diff-del-ink);
  }
  mark.ins {
    background: var(--diff-ins-bg);
    color: var(--diff-ins-ink);
  }

  .placeholder {
    color: color-mix(in srgb, var(--ink-3) 50%, transparent);
  }

  .c-act {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-1);
    min-width: 0;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .row:hover .c-act,
  .row:focus-within .c-act,
  .row.anchor .c-act,
  .row.auditioning .c-act {
    opacity: 1;
  }
  .c-act :global(.act-btn.adopt) {
    color: var(--accent-text);
    font-weight: 550;
  }

  .blank {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-2);
    padding: var(--sp-10) var(--sp-6);
    text-align: center;
    color: var(--ink-2);
  }
  .blank.small {
    padding: var(--sp-8);
    flex: 0 0 auto;
  }
  .blank-icon {
    width: 44px;
    height: 44px;
    border-radius: var(--rad-card);
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-text);
    margin-bottom: var(--sp-1);
  }
  .et {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .es {
    font-size: 12.5px;
    line-height: 18px;
    max-width: 440px;
    color: var(--ink-3);
  }
  .ea {
    display: flex;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }

  @media (max-width: 900px) {
    .cols,
    .row {
      grid-template-columns: 74px minmax(0, 1fr) 44px minmax(0, 1fr) 60px;
      column-gap: var(--sp-2);
      padding: var(--sp-2) var(--sp-3);
    }
    .act-t {
      display: none;
    }
  }
</style>
