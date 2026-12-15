<script lang="ts">
  /**
   * 检查器「章节」页签 —— 分章生产驾驶舱（Track B Phase 5–6 重构）。
   *
   * 1. **区间章节一等公民**：顶部创建区优先支持 `I/O` 标起止新建、从波形选区新建、
   *    展开手填起止时间（带「取当前播放头」按钮），以及「补建空白段章节」快捷入口；
   *    「+ 时刻点」与「在播放头拆分」作为轻量次级动作。
   * 2. **编号顺序守卫**：检测到「章节四排在章节一前」等倒挂时，顶栏立刻浮现
   *    「编号顺序倒挂 · 按时间重排编号」提醒条，一键重排且单步 ⌘Z 可撤回。
   * 3. **分章生产驾驶舱**：直接消费后端 `/api/chapters` 返回的 `coverage`
   *    （字幕句数 / 已译进度 / 过期数 / 人耳待核 / 质检待核），高亮当前活跃处理范围，
   *    点击「人耳 N」直跳人耳交接并预选该章。
   */
  import Icon from './Icon.svelte';
  import { IconButton, MacButton, PopoverControl } from './ui';
  import type { ChapterGap, ChapterMark } from '../lib/api';
  import {
    addChapterByTimes,
    addChapterFromGap,
    addPointAtPlayhead,
    addRangeChapter,
    cancelChapterDraft,
    chapters,
    removeMark,
    renumberChapters,
    saveChapterDraft,
    seekToMark,
    setChapterDraftEdge,
    setChapterDraftTitle,
    splitChapterAtPlayhead,
    startFreeChapterDraft,
    updateMark,
    useChapterAsTranscribe,
  } from '../lib/chapters.svelte';
  import { pendingEdge, readyError, span as draftSpan } from '../lib/chapterDraft';
  import { clipCaption, formatClock, isFullClip } from '../lib/clipRange';
  import { scopeForChapterSelection } from '../lib/exportSegments';
  import { openHandoffPanel } from '../lib/handoff.svelte';
  import { openQaPanel } from '../lib/qaView.svelte';
  import { app, exporter, play, refreshQa, setExportClip, toast } from '../lib/store.svelte';
  import { formatDuration, parseTimeInput, tcShort } from '../lib/time';

  let title = $state('');
  /** 草稿态专用的时刻点标题（与 `title` / `draft.title` 三者互不影响）。 */
  let pointTitle = $state('');
  /** Stage 5：创建区默认折叠，页头只留「＋ 新建章节」+ 次级下拉（⋯）。 */
  let composeOpen = $state(false);
  let moreOpen = $state(false);
  let manualOpen = $state(false);
  let manualStart = $state('');
  let manualEnd = $state('');
  let manualError = $state('');
  /** 正在编辑的那一条（同一时间只允许一条，避免多个输入框抢历史）。 */
  let editing = $state<{
    id: string;
    title: string;
    start: string;
    end: string;
    isRange: boolean;
  } | null>(null);

  const orderedMarks = $derived([...chapters.marks].sort((a, b) => a.start - b.start));
  const rangeMarks = $derived(orderedMarks.filter((m) => m.end !== null && m.end > m.start));
  const pointMarks = $derived(orderedMarks.filter((m) => m.end === null));
  const hasSelection = $derived(
    Boolean(chapters.selection && chapters.selection.end - chapters.selection.start >= 0.2),
  );

  /** 当前播放头正落在某条区间章节内部（距两端 ≥ 0.2s）时，可直接一键拆分。 */
  const splittableAtPlayhead = $derived.by(() => {
    const t = play.time;
    return (
      rangeMarks.find((m) => m.end !== null && t - m.start >= 0.2 && m.end - t >= 0.2) ?? null
    );
  });

  /** 未覆盖空白段建议（仅在已有至少 1 条区间章节时显示，优先选包含当前播放头的空白段）。 */
  const suggestedGap = $derived.by<ChapterGap | null>(() => {
    if (!rangeMarks.length || !chapters.uncoveredGaps.length) return null;
    const t = play.time;
    return (
      chapters.uncoveredGaps.find((g) => t >= g.start && t <= g.end) ?? chapters.uncoveredGaps[0]
    );
  });

  /** 区间章节时间序编号映射（id → 1-based 序号）。 */
  const rangeOrdinalMap = $derived.by(() => {
    const map = new Map<string, number>();
    let n = 0;
    for (const m of orderedMarks) {
      if (m.end !== null) {
        n += 1;
        map.set(m.id, n);
      }
    }
    return map;
  });

  /** 章节草稿状态（与浮动 ChapterDraftBar 共用同一份 chapters.draft）。 */
  const draft = $derived(chapters.draft);
  const preview = $derived(draftSpan(draft, play.time));
  const draftError = $derived(readyError(draft));
  const draftPending = $derived(draft ? pendingEdge(draft) : null);
  const isAnchoredDraft = $derived(Boolean(draft?.from));
  const shortDraft = $derived(
    Boolean(draft && draft.start !== null && draft.end !== null && draftError),
  );

  function isActiveScope(mark: ChapterMark): boolean {
    if (mark.end === null) return false;
    if (chapters.activeScope?.chapter_id && chapters.activeScope.chapter_id === mark.id) {
      return true;
    }
    const clip = exporter.clip;
    if (isFullClip(clip)) return false;
    if (clip.chapterId && clip.chapterId === mark.id) return true;
    return Math.abs(mark.start - clip.start) < 0.05 && Math.abs(mark.end - clip.end) < 0.05;
  }

  function compactDur(seconds: number): string {
    const total = Math.max(0, Math.round(seconds));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h${String(m).padStart(2, '0')}m`;
    if (m > 0) return `${m}m${String(s).padStart(2, '0')}s`;
    return `${s}s`;
  }

  function submitNew() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    if (hasSelection && chapters.selection) {
      void addRangeChapter(chapters.selection, text);
    } else {
      startFreeChapterDraft(text);
    }
  }

  function onNewKeydown(e: KeyboardEvent) {
    if (e.key === 'Enter') {
      e.preventDefault();
      submitNew();
    }
  }

  function startIoDraft() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    startFreeChapterDraft(text);
  }

  function addPoint() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    void addPointAtPlayhead(text);
  }

  /**
   * 草稿进行中插时刻点：**独立输入框**，不碰 `draft.title`。
   *
   * 草稿的标题属于「正在标起止的那一章」，时刻点的标题是另一条标记的名字；
   * 共用一个变量会让用户打完点后草稿标题被清掉（2026-12 实测）。
   */
  function addPointFromDraft() {
    const text = pointTitle.trim();
    pointTitle = '';
    void addPointAtPlayhead(text);
  }

  function addRange() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    void addRangeChapter(chapters.selection, text);
  }

  function toggleManual() {
    manualOpen = !manualOpen;
    manualError = '';
    if (manualOpen) composeOpen = true;
    if (manualOpen && !manualStart && !manualEnd) {
      manualStart = formatClock(play.time);
      const endDefault = play.duration > play.time + 30 ? play.time + 60 : play.duration || play.time + 60;
      manualEnd = formatClock(Math.min(endDefault, play.duration || endDefault));
    }
  }

  function openManual() {
    moreOpen = false;
    if (!manualOpen) toggleManual();
    else composeOpen = true;
  }

  function fromMenu(action: () => void) {
    moreOpen = false;
    action();
  }

  async function submitManual() {
    manualError = '';
    const s = parseTimeInput(manualStart);
    const e = parseTimeInput(manualEnd);
    if (s === null) {
      manualError = '起点时间格式不合法（支持 MM:SS / HH:MM:SS / 秒数）';
      return;
    }
    if (e === null) {
      manualError = '终点时间格式不合法（支持 MM:SS / HH:MM:SS / 秒数）';
      return;
    }
    if (Math.abs(e - s) < 0.2) {
      manualError = '章节时长至少需要 0.2 秒';
      return;
    }
    const text = title.trim();
    const ok = await addChapterByTimes(s, e, text);
    if (ok) {
      title = '';
      manualStart = '';
      manualEnd = '';
      manualOpen = false;
      composeOpen = false;
    }
  }

  function beginEdit(mark: ChapterMark) {
    editing = {
      id: mark.id,
      title: mark.title,
      start: tcShort(mark.start),
      end: mark.end === null ? '' : tcShort(mark.end),
      isRange: mark.end !== null,
    };
  }

  function commitEdit() {
    const draftEdit = editing;
    if (!draftEdit) return;
    editing = null;
    const start = parseTimeInput(draftEdit.start);
    if (start === null) return;
    if (draftEdit.isRange) {
      const end = parseTimeInput(draftEdit.end);
      // 章节必须有有效终点；清空或过短视为取消本次编辑，不把章节偷偷降级成时刻点
      if (end === null || end - start < 0.2) return;
      void updateMark(draftEdit.id, {
        start,
        end,
        title: draftEdit.title.trim() || `章节 ${tcShort(start)}`,
      });
      return;
    }
    void updateMark(draftEdit.id, {
      start,
      end: null,
      title: draftEdit.title.trim() || `时刻点 ${tcShort(start)}`,
    });
  }

  function cancelEdit() {
    editing = null;
  }

  /** 把区间章节设为「处理范围」：润色、翻译、导出三处共用这一份。 */
  function useAsClip(mark: ChapterMark) {
    if (mark.end === null) return;
    // Stage 4C 起导出 / 处理范围走 segments 模型：单章也要包成一段，
    // 这样 ExportScopePopover 能显示章节名并按该章 coverage 计句数（2 条），
    // 重命名 / 重排后标题自动同步。
    const scope = scopeForChapterSelection([mark], [mark.id]);
    setExportClip(scope);
    toast(`处理范围已设为 ${clipCaption(scope)}（润色 / 翻译 / 导出通用）`);
  }

  function useAsTranscribe(mark: ChapterMark) {
    if (mark.end === null) return;
    useChapterAsTranscribe(mark);
  }
</script>

<section class="chapters-panel" aria-label="章节标记">
  <header class="panel-head">
    <div class="head-left">
      <b>章节</b>
      <span class="count" title="区间章节会写入导出容器；时刻点是独立书签，不切分章节、不充数">
        {rangeMarks.length} 章{#if pointMarks.length} · {pointMarks.length} 点{/if}
        {#if chapters.layoutCount && chapters.layoutCount !== rangeMarks.length}
          · 导出 {chapters.layoutCount} 段
        {/if}
      </span>
    </div>
    <div class="head-acts">
      <MacButton
        variant={composeOpen ? 'secondary' : 'primary'}
        size="sm"
        class="new-chapter-btn"
        active={composeOpen}
        ariaExpanded={composeOpen}
        onclick={() => {
          composeOpen = !composeOpen;
          if (!composeOpen) manualOpen = false;
        }}
        title="展开新建区：输入标题后按 Enter 创建，或从右侧 ⋯ 选择选区新建 / 标起止 / 手填起止"
      >
        <Icon name="plus" size={11} /> 新建章节
      </MacButton>
      <PopoverControl
        bind:open={moreOpen}
        align="right"
        width={228}
        variant="menu"
        panelClass="chapter-menu"
        ariaLabel="更多章节操作"
        onclose={() => (moreOpen = false)}
      >
        {#snippet trigger({ open: isOpen, toggle })}
          <IconButton
            class="chapter-more"
            label="更多章节操作"
            hint="选区新建 / 标起止 / 时刻点 / 重排"
            active={isOpen}
            ariaExpanded={isOpen}
            onclick={toggle}
          >
            <Icon name="more" size={13} />
          </IconButton>
        {/snippet}
        {#snippet children()}
          <div class="chapter-menu-inner" role="menu" aria-label="更多章节操作">
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving || !hasSelection}
              onclick={() => fromMenu(addRange)}
              title={hasSelection
                ? '把当前波形选区直接建为区间章节'
                : '先在波形上框选一段（或先播放并拖选）'}
            >
              <Icon name="range" size={12} />
              <span class="cm-label">用选区新建</span>
              <span class="cm-sub">{hasSelection ? '当前选区' : '未框选'}</span>
            </button>
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={() => fromMenu(startIoDraft)}
              title="以当前播放头为入点启动标起止草稿（快捷键 I / O）"
            >
              <Icon name="flag" size={12} />
              <span class="cm-label">标起止新建</span>
              <span class="cm-sub">I / O</span>
            </button>
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={openManual}
              title="直接输入起止时间新建章节"
            >
              <Icon name="pencil" size={12} />
              <span class="cm-label">手填起止</span>
            </button>
            <div class="cm-sep" role="separator"></div>
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={() => fromMenu(addPoint)}
              title="在当前播放头插入一个关键时刻点（快捷键 M）"
            >
              <Icon name="flag" size={12} />
              <span class="cm-label">插入时刻点</span>
              <span class="cm-sub">M</span>
            </button>
            {#if splittableAtPlayhead}
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                disabled={chapters.saving}
                onclick={() => fromMenu(() => void splitChapterAtPlayhead(splittableAtPlayhead.id))}
                title={`在 ${tcShort(play.time)} 将「${splittableAtPlayhead.title}」一分为二`}
              >
                <Icon name="split" size={12} />
                <span class="cm-label">拆分「{splittableAtPlayhead.title}」</span>
              </button>
            {/if}
            {#if rangeMarks.length >= 2}
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                disabled={chapters.saving}
                onclick={() => fromMenu(() => void renumberChapters(true))}
                title="按时间升序重新编排自动模板编号（保留自定义章节名，⌘Z 可撤回）"
              >
                <Icon name="refresh" size={12} />
                <span class="cm-label">重排编号</span>
              </button>
            {/if}
            {#if suggestedGap && !draft}
              <div class="cm-sep" role="separator"></div>
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                disabled={chapters.saving}
                onclick={() => fromMenu(() => addChapterFromGap(suggestedGap))}
                title={`将未划章空白段 ${formatClock(suggestedGap.start)} → ${formatClock(
                  suggestedGap.end,
                )}（${compactDur(suggestedGap.duration)}）填入新建草稿，可微调后保存`}
              >
                <Icon name="plus" size={12} />
                <span class="cm-label">补建空白段章节</span>
                <span class="cm-sub">{compactDur(suggestedGap.duration)}</span>
              </button>
            {/if}
          </div>
        {/snippet}
      </PopoverControl>
    </div>
  </header>

  {#if chapters.outOfOrderNumbers}
    <div class="order-banner" role="status">
      <span class="order-msg">
        <Icon name="warn" size={12} />
        编号与时间顺序倒挂
      </span>
      <MacButton
        variant="primary"
        size="sm"
        class="order-btn"
        disabled={chapters.saving}
        onclick={() => void renumberChapters(true)}
      >
        按时间重排编号
      </MacButton>
    </div>
  {/if}

  {#if draft}
    <div class="draft" aria-label="章节草稿">
      <div class="draft-head">
        <b>{draft.from === null ? '新建章节草稿' : '补全为区间章节'}</b>
        <MacButton
          variant="ghost"
          size="sm"
          icon
          class="iconbtn"
          onclick={() => cancelChapterDraft()}
          title="取消草稿（Esc）"
          ariaLabel="取消草稿"
        >
          <Icon name="close" size={10} />
        </MacButton>
      </div>
      <input
        class="ch-title"
        type="text"
        maxlength="120"
        value={draft.title}
        oninput={(e) => setChapterDraftTitle((e.currentTarget as HTMLInputElement).value)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && !draftError) {
            e.preventDefault();
            void saveChapterDraft();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            cancelChapterDraft();
          }
        }}
        placeholder="标题（留空按模板自动编号）"
      />
      <div class="draft-rows">
        <div class="draft-slot" class:todo={draft.start === null}>
          <span class="k">入点</span>
          <span class="v">{draft.start === null ? '待定' : tcShort(draft.start)}</span>
        </div>
        <span class="arrow" aria-hidden="true">→</span>
        <div class="draft-slot" class:todo={draft.end === null}>
          <span class="k">出点</span>
          <span class="v">{draft.end === null ? '待定' : tcShort(draft.end)}</span>
        </div>
      </div>
      {#if preview}
        <p class="draft-live">
          预览 {tcShort(preview.start)} → {tcShort(preview.end)} · 时长 {formatDuration(
            preview.end - preview.start,
          )}
        </p>
      {/if}
      <div class="draft-actions">
        <MacButton
          variant="secondary"
          size="sm"
          disabled={Boolean(isAnchoredDraft && draftPending && draftPending !== 'start')}
          title="把当前播放头设为入点（快捷键 I）"
          onclick={() => setChapterDraftEdge('start', play.time)}
        >
          设为入点
        </MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          disabled={Boolean(isAnchoredDraft && draftPending && draftPending !== 'end')}
          title="把当前播放头设为出点（快捷键 O）"
          onclick={() => setChapterDraftEdge('end', play.time)}
        >
          设为出点
        </MacButton>
        <MacButton
          variant="primary"
          size="sm"
          disabled={Boolean(draftError) || chapters.saving}
          onclick={() => void saveChapterDraft()}
        >
          保存章节
        </MacButton>
      </div>
      {#if shortDraft}
        <p class="err">{draftError}</p>
      {/if}
      <!--
        草稿态也要能打时刻点（2026-12-14）：以前 `+ 时刻点` 只活在非草稿分支里，
        一按 `I` 就整条消失，用户只能先取消草稿再打点。底层 `applyPayload()` 一直
        保留 `chapters.draft`，所以这里只是把入口补回来。
      -->
      <div class="draft-point">
        <input
          class="ch-point-title"
          type="text"
          maxlength="120"
          bind:value={pointTitle}
          disabled={chapters.saving}
          placeholder="时刻点标题（留空自动命名）"
          aria-label="时刻点标题"
          onkeydown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              addPointFromDraft();
            }
          }}
        />
        <MacButton
          variant="ghost"
          size="sm"
          disabled={chapters.saving}
          onclick={addPointFromDraft}
          title="在播放头插一个时刻点（快捷键 M），草稿保持不动"
        >
          <Icon name="flag" size={10} /> 插时刻点
        </MacButton>
      </div>
    </div>
  {:else if composeOpen}
    <div class="compose">
      <input
        class="ch-title"
        type="text"
        placeholder="章节标题（留空按模板自动编号）"
        bind:value={title}
        onkeydown={onNewKeydown}
        disabled={chapters.saving}
        maxlength="120"
      />
      <div class="compose-primary">
        <MacButton
          variant="secondary"
          size="sm"
          onclick={startIoDraft}
          disabled={chapters.saving}
          title="以当前播放头为入点启动标起止草稿（快捷键 I / O，也可随时在核对台直接按）"
        >
          <Icon name="range" size={10} /> 标起止
        </MacButton>
        <MacButton
          variant={hasSelection ? 'primary' : 'secondary'}
          size="sm"
          onclick={addRange}
          disabled={chapters.saving || !hasSelection}
          title={hasSelection ? '把当前波形选区直接建为区间章节' : '先在波形上框选一段'}
        >
          选区新建
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          active={manualOpen}
          onclick={toggleManual}
          disabled={chapters.saving}
          title="直接输入起止时间新建章节"
        >
          手填起止
        </MacButton>
      </div>

      {#if manualOpen}
        <div class="manual-box">
          <div class="manual-row">
            <label class="manual-field">
              <span>起点</span>
              <div class="manual-input-wrap">
                <input
                  class="e-time"
                  type="text"
                  bind:value={manualStart}
                  placeholder="00:00"
                  aria-label="章节起点时间"
                  onkeydown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void submitManual();
                    }
                  }}
                />
                <button
                  type="button"
                  class="iconbtn"
                  title="填入当前播放头时间"
                  aria-label="起点取当前播放头"
                  onclick={() => (manualStart = formatClock(play.time))}
                >
                  <Icon name="target" size={10} />
                </button>
              </div>
            </label>
            <label class="manual-field">
              <span>终点</span>
              <div class="manual-input-wrap">
                <input
                  class="e-time"
                  type="text"
                  bind:value={manualEnd}
                  placeholder="10:00"
                  aria-label="章节终点时间"
                  onkeydown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void submitManual();
                    }
                  }}
                />
                <button
                  type="button"
                  class="iconbtn"
                  title="填入当前播放头时间"
                  aria-label="终点取当前播放头"
                  onclick={() => (manualEnd = formatClock(play.time))}
                >
                  <Icon name="target" size={10} />
                </button>
              </div>
            </label>
          </div>
          {#if manualError}
            <p class="err">{manualError}</p>
          {/if}
          <div class="manual-actions">
            <MacButton variant="secondary" size="sm" onclick={() => void submitManual()} disabled={chapters.saving}>
              新建章节
            </MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => (manualOpen = false)}>
              收起
            </MacButton>
          </div>
        </div>
      {/if}

      <div class="compose-sub">
        <button
          type="button"
          class="sub-link"
          onclick={addPoint}
          disabled={chapters.saving}
          title="在当前播放头插入一个关键时刻点（快捷键 M）"
        >
          <Icon name="flag" size={10} /> + 时刻点
        </button>
        {#if splittableAtPlayhead}
          <button
            type="button"
            class="sub-link"
            onclick={() => void splitChapterAtPlayhead(splittableAtPlayhead.id)}
            disabled={chapters.saving}
            title={`在 ${tcShort(play.time)} 将「${splittableAtPlayhead.title}」一分为二`}
          >
            <Icon name="split" size={10} /> 拆分「{splittableAtPlayhead.title}」
          </button>
        {/if}
      </div>
    </div>
  {/if}

  {#if chapters.error}
    <p class="err">{chapters.error}</p>
  {/if}

  {#if !orderedMarks.length && !draft}
    <p class="chapter-empty">
      还没有章节：点「＋ 新建章节」输入标题即可创建，或在核对台按 I 设入点、移到结尾按 O 设出点，再按 Enter 快速建章。
    </p>
  {:else if rangeMarks.length || pointMarks.length}
    {#if rangeMarks.length}
      <ul class="list" aria-label="章节列表">
        {#each rangeMarks as mark (mark.id)}
          {@const active = isActiveScope(mark)}
          {@const ord = rangeOrdinalMap.get(mark.id)}
          {@const cov = mark.coverage}
          <!--
            译文进度按**当前译文轨**取：`coverage.translations[lang]` 才是这条轨的真实计数。
            只有该语言没有条目（例如当前轨刚建、后端还没算）时才退回全片口径
            `translated_count / missing_count / stale_count`——直接读全片口径会在
            用户切到 `ja` / 双语另一条轨时显示成另一条轨的数字。
          -->
          {@const trackCov = cov?.translations?.[app.trackLang]}
          {@const translated = trackCov ? trackCov.translated : (cov?.translated_count ?? 0)}
          {@const missing = trackCov ? trackCov.missing : (cov?.missing_count ?? 0)}
          {@const stale = trackCov ? trackCov.stale : (cov?.stale_count ?? 0)}
          <li
            class="item"
            class:active-scope={active}
            class:is-draft={draft?.from === mark.id}
          >
            {#if editing && editing.id === mark.id}
              <div class="edit">
                <input
                  class="e-title"
                  type="text"
                  bind:value={editing.title}
                  maxlength="120"
                  placeholder="标题"
                  onkeydown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      commitEdit();
                    } else if (e.key === 'Escape') {
                      cancelEdit();
                    }
                  }}
                />
                <div class="e-times">
                  <input class="e-time" type="text" bind:value={editing.start} title="起点（mm:ss.mmm）" />
                  <span>→</span>
                  <input
                    class="e-time"
                    type="text"
                    bind:value={editing.end}
                    title="终点（mm:ss.mmm）"
                    placeholder="终点"
                  />
                </div>
                <div class="e-actions">
                  <MacButton variant="primary" size="sm" onclick={commitEdit}>保存</MacButton>
                  <MacButton variant="ghost" size="sm" onclick={cancelEdit}>取消</MacButton>
                </div>
              </div>
            {:else}
              <div class="row-top">
                <button
                  class="jump"
                  onclick={() => seekToMark(mark.id)}
                  title={`跳到 ${formatClock(mark.start)}`}
                >
                  {#if ord}
                    <span class="ord">#{ord}</span>
                  {/if}
                  <span class="t">{mark.title || '未命名'}</span>
                  {#if active}
                    <span class="active-dot" title="当前活跃处理范围 / Agent 作用域"></span>
                  {/if}
                </button>
                <span class="times">
                  {#if mark.end !== null}
                    {formatClock(mark.start)}→{formatClock(mark.end)} · {compactDur(
                      mark.end - mark.start,
                    )}
                  {/if}
                </span>
              </div>

              <div class="row-bottom">
                <div class="pills">
                  {#if cov}
                    <span class="pill neutral" title={cov.cue_count ? `字幕 #${cov.cue_from}–#${cov.cue_to}` : '该章节暂无字幕'}>
                      {cov.cue_count} 句
                    </span>
                    {#if cov.cue_count > 0}
                      {#if translated === cov.cue_count && stale === 0}
                        <span class="pill ok">已译 {translated}/{cov.cue_count}</span>
                      {:else if translated > 0}
                        <span class="pill accent">已译 {translated}/{cov.cue_count}</span>
                      {:else}
                        <span class="pill muted">待译 {missing}</span>
                      {/if}
                      {#if stale > 0}
                        <span class="pill warn">过期 {stale}</span>
                      {/if}
                    {/if}
                    {#if cov.handoff_pending > 0}
                      <button
                        type="button"
                        class="pill handoff"
                        onclick={() => openHandoffPanel(mark.id)}
                        title="点击跳转到人耳交接面板并筛选此章节"
                      >
                        人耳 {cov.handoff_pending}
                      </button>
                    {/if}
                    {#if cov.qa_pending > 0}
                      <button
                        type="button"
                        class="pill qa-link"
                        onclick={() => {
                          openQaPanel('listen', mark.id);
                          void refreshQa();
                        }}
                        title="点击跳转到听写补漏并筛选此章节"
                      >
                        质检 {cov.qa_pending}
                      </button>
                    {/if}
                  {/if}
                </div>

                <div class="row-actions">
                  <button
                    type="button"
                    class="scope-btn"
                    class:on={active}
                    onclick={() => useAsClip(mark)}
                    title="设为处理范围：润色 / 翻译 / 导出通用这一段"
                  >
                    {active ? '当前范围' : '设为范围'}
                  </button>
                  <button
                    type="button"
                    class="iconbtn"
                    onclick={() => useAsTranscribe(mark)}
                    title="发送到转写页只转写这一章"
                    aria-label="局部转写此章"
                  >
                    <Icon name="range" size={11} />
                  </button>
                  <button
                    type="button"
                    class="iconbtn"
                    onclick={() => void splitChapterAtPlayhead(mark.id)}
                    title="在当前播放头处拆分这一章"
                    aria-label="拆分章节"
                  >
                    <Icon name="split" size={11} />
                  </button>
                  <button
                    type="button"
                    class="iconbtn"
                    onclick={() => beginEdit(mark)}
                    title="改名或调整起止时间"
                    aria-label="编辑章节"
                  >
                    <Icon name="pencil" size={11} />
                  </button>
                  <button
                    type="button"
                    class="iconbtn"
                    onclick={() => void removeMark(mark.id)}
                    title="删除此章（可 ⌘Z 撤回）"
                    aria-label="删除章节"
                  >
                    <Icon name="trash" size={11} />
                  </button>
                </div>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {:else}
      <p class="chapter-empty">
        还没有区间章节：按 I / O 标起止新建，或从「＋ 新建章节」旁的下拉选择选区新建。下面的时刻点是独立书签，不会自动变成章节。
      </p>
    {/if}

    {#if pointMarks.length}
      <section class="points-section" aria-label="独立时刻点">
        <header class="section-head">
          <b>时刻点</b>
          <span class="section-hint">{pointMarks.length} 个 · 独立书签，不切分章节、不写入导出容器</span>
        </header>
        <ul class="list point-list">
          {#each pointMarks as mark (mark.id)}
            <li class="item point" class:is-draft={draft?.from === mark.id}>
              {#if editing && editing.id === mark.id}
                <div class="edit">
                  <input
                    class="e-title"
                    type="text"
                    bind:value={editing.title}
                    maxlength="120"
                    placeholder="时刻点标题"
                    onkeydown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        commitEdit();
                      } else if (e.key === 'Escape') {
                        cancelEdit();
                      }
                    }}
                  />
                  <div class="e-times">
                    <input class="e-time" type="text" bind:value={editing.start} title="时刻（mm:ss.mmm）" />
                  </div>
                  <div class="e-actions">
                    <MacButton variant="primary" size="sm" onclick={commitEdit}>保存</MacButton>
                    <MacButton variant="ghost" size="sm" onclick={cancelEdit}>取消</MacButton>
                  </div>
                </div>
              {:else}
                <div class="row-top">
                  <button
                    class="jump"
                    onclick={() => seekToMark(mark.id)}
                    title={`跳到 ${formatClock(mark.start)}`}
                  >
                    <span class="kind" aria-hidden="true">◆</span>
                    <span class="t">{mark.title || '未命名'}</span>
                  </button>
                  <span class="times">{formatClock(mark.start)}</span>
                </div>
                <div class="row-bottom point-ops">
                  <span class="pill muted">时刻点</span>
                  <div class="row-actions">
                    <button
                      type="button"
                      class="iconbtn"
                      onclick={() => beginEdit(mark)}
                      title="改名或调整时间"
                      aria-label="编辑时刻点"
                    >
                      <Icon name="pencil" size={11} />
                    </button>
                    <button
                      type="button"
                      class="iconbtn"
                      onclick={() => void removeMark(mark.id)}
                      title="删除时刻点（可 ⌘Z 撤回）"
                      aria-label="删除时刻点"
                    >
                      <Icon name="trash" size={11} />
                    </button>
                  </div>
                </div>
              {/if}
            </li>
          {/each}
        </ul>
      </section>
    {/if}
  {/if}
</section>

<style>
  .chapters-panel {
    padding: 10px var(--sp-3) 14px;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
  }

  .panel-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    justify-content: space-between;
  }

  .head-left {
    display: flex;
    align-items: baseline;
    gap: 6px;
    min-width: 0;
  }

  .head-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .chapters-panel :global(.new-chapter-btn) {
    height: 24px;
    padding: 0 var(--sp-2);
    gap: var(--sp-1);
    font-size: 11.5px;
  }
  .chapters-panel :global(.chapter-more) {
    width: 24px;
    height: 24px;
    font-size: 14px;
  }
  .chapter-menu-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .cm-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    text-align: left;
    cursor: default;
  }
  .cm-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .cm-item:disabled {
    opacity: 0.42;
  }
  .cm-label {
    flex: 1 1 auto;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cm-sub {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cm-sep {
    height: 1px;
    margin: var(--sp-1) 6px;
    background: var(--line-2);
  }

  .panel-head b {
    font-size: 12px;
  }

  .count {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .chapters-panel :global(.renum-head-btn) {
    height: 22px;
    padding: 0 6px;
    font-size: 11px;
    gap: var(--sp-1);
  }

  .order-banner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid color-mix(in srgb, var(--warn) 36%, transparent);
    background: var(--warn-soft);
  }

  .order-msg {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 500;
    color: var(--warn);
    white-space: nowrap;
  }

  .chapters-panel :global(.order-btn) {
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: 11px;
    flex: none;
  }

  .compose {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }

  .ch-title {
    width: 100%;
    height: 26px;
    padding: 0 var(--sp-2);
    font-size: 12px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
  }

  .compose-primary {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }

  .compose-sub {
    display: flex;
    align-items: center;
    gap: 10px;
    padding-top: 2px;
    border-top: 1px solid var(--line);
  }

  .sub-link {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    border: 0;
    padding: 2px 0;
    background: transparent;
    color: var(--ink-3);
    font-size: 11px;
    cursor: pointer;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .sub-link:hover:not(:disabled) {
    color: var(--accent-text);
  }

  .manual-box {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 6px;
    border-radius: var(--rad-control);
    border: 1px solid var(--line);
    background: color-mix(in srgb, var(--well) 55%, transparent);
  }

  .manual-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }

  .manual-field {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .manual-input-wrap {
    display: flex;
    align-items: center;
    gap: 2px;
  }

  .manual-input-wrap .e-time {
    flex: 1;
    width: auto;
    min-width: 0;
  }

  .manual-actions {
    display: flex;
    gap: 6px;
  }

  .gap-strip {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px dashed var(--accent-line);
    background: var(--accent-soft);
  }

  .gap-info {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }

  .gap-label {
    font-size: var(--fs-label);
    font-weight: 500;
    color: var(--accent-text);
  }

  .gap-tc {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .chapters-panel :global(.gap-btn) {
    flex: none;
    height: 22px;
    padding: 0 7px;
    font-size: 11px;
  }

  .list {
    list-style: none;
    margin: 0;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }

  .points-section {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }

  .section-head {
    display: flex;
    align-items: baseline;
    gap: 6px;
    padding: 2px 2px 0;
  }

  .section-head b {
    font-size: 11.5px;
    color: var(--ink-2);
  }

  .section-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .point-list {
    gap: 0;
  }

  .item.point {
    gap: 2px;
  }

  .item {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    border-radius: 7px;
    padding: 6px 7px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }

  .item:hover {
    background: var(--hover);
  }

  .item.active-scope {
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }

  .item.is-draft {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
  }

  .row-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    min-width: 0;
  }

  .jump {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 5px;
    background: transparent;
    border: 0;
    padding: 0;
    text-align: left;
    color: var(--ink);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
  }

  .ord {
    flex: none;
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    padding: 0 var(--sp-1);
    height: 15px;
    line-height: 15px;
    border-radius: 4px;
    background: var(--well);
    color: var(--ink-2);
  }

  .item.active-scope .ord {
    background: var(--accent);
    color: var(--on-accent);
  }

  .kind {
    color: var(--accent);
    font-size: var(--fs-label);
    width: 12px;
    text-align: center;
    flex: none;
  }

  .t {
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }

  .active-dot {
    flex: none;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
  }

  .times {
    flex: none;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .row-bottom {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    flex-wrap: wrap;
  }

  .pills {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
    min-width: 0;
  }

  .pill {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 5px;
    border-radius: 4px;
    font-size: var(--fs-label);
    line-height: 17px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    border: 0;
  }

  .pill.neutral {
    background: var(--well);
    color: var(--ink-2);
  }

  .pill.muted {
    background: transparent;
    color: var(--ink-3);
    padding: 0 3px;
  }

  .pill.ok {
    background: var(--success-soft);
    color: var(--success);
    font-weight: 500;
  }

  .pill.accent {
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 500;
  }

  .pill.warn {
    background: var(--warn-soft);
    color: var(--warn);
    font-weight: 500;
  }

  .pill.handoff {
    background: var(--warn-soft);
    color: var(--warn);
    font-weight: 600;
    cursor: pointer;
    border: 1px solid color-mix(in srgb, var(--warn) 30%, transparent);
  }

  .pill.handoff:hover {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
  }

  .pill.qa-link {
    background: var(--fill);
    color: var(--ink-2);
    font-weight: 600;
    cursor: pointer;
    border: 1px solid var(--line);
  }

  .pill.qa-link:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }

  .row-actions {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    margin-left: auto;
  }

  .scope-btn {
    height: 20px;
    padding: 0 6px;
    border-radius: 4px;
    border: 1px solid var(--btn-line);
    background: var(--raise);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
  }

  .scope-btn:hover {
    border-color: var(--accent-line);
    color: var(--accent-text);
  }

  .scope-btn.on {
    border-color: var(--accent-line);
    background: var(--accent);
    color: var(--on-accent);
  }

  .text-op {
    height: 20px;
    padding: 0 5px;
    border-radius: 4px;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--ink-2);
    font-size: var(--fs-label);
    cursor: pointer;
  }

  .text-op:hover {
    border-color: var(--accent-line);
    color: var(--accent-text);
  }

  .iconbtn {
    display: grid;
    place-items: center;
    width: 20px;
    height: 20px;
    border-radius: 4px;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    cursor: pointer;
    opacity: 0.78;
  }

  .item:hover .iconbtn,
  .item:focus-within .iconbtn,
  .iconbtn:hover {
    opacity: 1;
  }

  .iconbtn:hover {
    background: var(--line);
    color: var(--ink);
  }

  .edit {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: 2px 0;
  }

  .e-title,
  .e-time {
    height: 24px;
    padding: 0 6px;
    font-size: 12px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
  }

  .e-title {
    width: 100%;
  }

  .e-times {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: 11px;
    color: var(--ink-3);
  }

  .e-time {
    width: 84px;
    font-variant-numeric: tabular-nums;
  }

  .e-actions {
    display: flex;
    gap: 6px;
  }

  .chapter-empty {
    margin: 0;
    font-size: 11px;
    line-height: 17px;
    color: var(--ink-3);
  }

  .err {
    margin: 0;
    font-size: 11px;
    color: var(--danger);
  }

  .draft {
    border: 1px dashed var(--accent);
    border-radius: 8px;
    padding: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: 6px;
    background: color-mix(in srgb, var(--accent) 6%, transparent);
  }

  .draft-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }

  .draft-head b {
    font-size: 12px;
  }

  .draft-rows {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .draft-slot {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 3px 6px;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: var(--field);
  }

  .draft-slot .k {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .draft-slot .v {
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }

  .draft-slot.todo .v {
    color: var(--ink-3);
  }

  .arrow {
    flex: none;
    font-size: 11px;
    color: var(--ink-3);
  }

  .draft-live {
    margin: 0;
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }

  .draft-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  /* 草稿卡片底部那一行「插时刻点」：输入框吃掉剩余宽度，按钮靠右。 */
  .draft-point {
    display: flex;
    align-items: center;
    gap: 5px;
    padding-top: 5px;
    border-top: 1px dashed var(--line);
  }

  .ch-point-title {
    flex: 1 1 auto;
    min-width: 0;
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: 11.5px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
  }

  .draft-point :global(.ui-btn) {
    flex: none;
  }

  kbd {
    font: inherit;
    font-size: var(--fs-label);
    padding: 0 3px;
    border-radius: 3px;
    border: 1px solid var(--line);
    color: var(--ink-3);
  }
</style>
