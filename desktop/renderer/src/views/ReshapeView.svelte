<script lang="ts">
  /**
   * 断句重排页：把字幕整份重排或做结构微调，再整段/逐项写回核对台。
   *
   * 版式：顶部 1 条紧凑工具栏 + 可选分段轨；下方 `--canvas` 底盘上
   * 左侧 `312px` 两个清爽 `InsetGroup` 分组卡（步骤操作 + 本段速览），
   * 右侧全宽圆角 `--surface` 对照舞台；粘贴统一走 `SrtPasteSheet`。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import AiApplyBar from '../components/ai/AiApplyBar.svelte';
  import ChunkRail from '../components/ai/ChunkRail.svelte';
  import ScopeChunkPopover from '../components/ai/ScopeChunkPopover.svelte';
  import SourceTemplatePopover from '../components/ai/SourceTemplatePopover.svelte';
  import StatusStrip, { type StatusItem } from '../components/ai/StatusStrip.svelte';
  import SrtPasteSheet from '../components/ai/SrtPasteSheet.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { EmptyState, InfoTooltip, MacButton, SegmentedControl, VirtualList, type SegmentOption } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { untrack } from 'svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { monitorSrc } from '../lib/monitorSource';
  import type { AiSegment } from '../lib/aiSegments';
  import GlossaryTriggerButton from '../components/GlossaryTriggerButton.svelte';
  import { loadGlossary } from '../lib/glossary.svelte';
  import { alignPreviewRows, bRefsFor, type PreviewRow } from '../lib/previewDiff';
  import {
    activeDraft,
    appliedCount,
    applyReshapeDraft,
    canKeepProgress,
    copyReshapePrompt,
    currentRangeFor,
    currentSegment,
    discardDraft,
    ensurePromptInfo,
    ensureReshapePlan,
    latestRestorablePlan,
    parseReshapeText,
    promptCategory,
    removeDraftCue,
    replanReshapeSegments,
    reshape,
    reshapeChunkList,
    reshapeChunkPlan,
    reshapeChunkSpan,
    reshapeScopeSpan,
    restoreReshapePlan,
    segmentKey,
    segmentState,
    setMode,
    setReshapeChunkOn,
    setReshapeChunkSize,
    setSegment,
    setSource,
    selectReshapeChunk,
    stepReshapeChunk,
    syncReshapeMedia,
    updateDraftCue,
    allChunksApplied,
  } from '../lib/reshape.svelte';
  import {
    altEngineLabel,
    dual,
    importAltReview,
    refreshAltReview,
  } from '../lib/dualReview.svelte';
  import {
    loadPrompts,
    promptItemsFor,
    prompts,
    selectPromptTemplate,
    promptSelectedId,
    setActivePromptCategory,
  } from '../lib/promptStore.svelte';
  import { rememberRulesTab } from '../lib/rulesTab.svelte';
  import { app, exporter, loadTranslations, setView, toast } from '../lib/store.svelte';
  import { tcShort } from '../lib/time';
  import { mediaUnplayable } from '../lib/videoFallback';
  import { loadAiProposal, aiApiReady, aiSetup } from '../lib/aiWorkspace.svelte';
  import { externalProposals, loadExternalReshape } from '../lib/externalProposals.svelte';

  let { modeTabs = undefined }: { modeTabs?: Snippet } = $props();

  let editing = $state(0);
  let editingText = $state('');
  let sourceOpen = $state(false);
  let scopeOpen = $state(false);

  const mediaSrc = $derived(
    monitorSrc(app.media),
  );

  /**
   * 「自动 API / 外部手动」通道（2026-12-14 T5）。
   *
   * 重排**不新增**后端直调管线（控复杂度），但顶栏要和锁轴润色**同一个位置、同一组控件**：
   * 旧实现重排页没有这组开关，从锁轴润色切过来顶栏会突然少一截、跳一下。
   * 这里固定选中「外部手动」，把「自动 API」置灰并用 tooltip 说明原因。
   */
  const apiReady = $derived(aiSetup.loaded && aiApiReady());
  const channelOptions: SegmentOption[] = [
    {
      value: 'api',
      label: '自动 API',
      icon: 'sparkle',
      disabled: true,
      title: '重排会改写时间轴，当前仅支持外部手动',
    },
    {
      value: 'manual',
      label: '外部手动',
      icon: 'paste',
      title: '复制提示词到网页版 / 任意聊天模型，再把回复粘回来',
    },
  ];

  const segment = $derived(currentSegment());
  const draft = $derived(activeDraft());
  const templates = $derived(promptItemsFor(promptCategory()));
  const activeTemplate = $derived(promptSelectedId(promptCategory()));
  /** 页面级空态（无字幕 / 重排尚无新稿）：不套整页白卡，由居中空态承接唯一 Primary。 */
  const isEmpty = $derived(!app.cues.length || !draft);

  const scopeSpan = $derived(reshapeScopeSpan());
  const batch = $derived(reshapeChunkSpan());
  const localRange = $derived(
    batch.count > 0 && (batch.from > 1 || batch.to < app.cues.length),
  );
  const chunkList = $derived(reshapeChunkList());
  /** Q1：刚复制完这一批 → 「粘贴结果」升级为蓝色主按钮并写明批号。 */
  const pendingPaste = $derived(
    Boolean(reshape.longMode && reshape.copied[String(segment?.from ?? '')]),
  );
  const chunkTotal = $derived(chunkList.length);

  const range = $derived.by(() => {
    if (!segment) return { from: 1, to: 0 };
    return reshape.longMode
      ? currentRangeFor(segment)
      : { from: segment.from, to: segment.to };
  });
  const segmentCues = $derived(
    range.to >= range.from ? app.cues.slice(range.from - 1, range.to) : [],
  );
  const segmentSpan = $derived.by(() => {
    if (!segmentCues.length) return null;
    return {
      start: segmentCues[0].start,
      end: segmentCues[segmentCues.length - 1].end,
    };
  });
  const rangeLabel = $derived.by(() => {
    if (!segment) return '范围内没有字幕';
    if (reshape.longMode) return `第 ${range.from}–${range.to} 条`;
    if (localRange) return `第 ${range.from}–${range.to} 条 · 全片 ${app.cues.length} 条`;
    return `全片 ${segment.count} 条`;
  });
  const segmentNo = $derived(String(reshape.longMode ? reshape.chunkIndex : 1).padStart(2, '0'));

  const previewRows = $derived(alignPreviewRows(segmentCues, draft?.cues ?? null));
  const bRefs = $derived(dual.exists ? bRefsFor(segmentCues, dual.cues) : []);
  const warnNotes = $derived(draft ? draft.notes.filter((note) => note.level === 'warn') : []);
  const outOfRange = $derived(draft?.diagnostics.totals?.out_of_range ?? 0);
  const countBefore = $derived(draft?.diagnostics.count_before ?? 0);
  const countAfter = $derived(draft?.cues.length ?? 0);
  const countDelta = $derived(countAfter - countBefore);
  const previewDual = $derived(reshape.source === 'dual' && dual.exists);
  const restorablePlan = $derived(latestRestorablePlan());

  const needsArm = $derived.by(() => {
    if (!draft) return false;
    const before = draft.diagnostics.count_before;
    if (!before) return false;
    return draft.cues.length < before * 0.5 || draft.cues.length > before * 2;
  });

  const copyTitle = $derived.by(() => {
    if (!app.cues.length) return '复制提示词';
    if (reshape.longMode && segment) {
      const current = currentRangeFor(segment);
      return `复制第 ${current.from}–${current.to} 条提示词`;
    }
    if (localRange && segment) {
      return `复制第 ${range.from}–${range.to} 条提示词`;
    }
    return '复制整份提示词';
  });

  const donePlanIndexes = $derived(
    reshape.segments
      .map((seg, i) => (reshape.applied[segmentKey(seg)] ? i + 1 : 0))
      .filter((idx) => idx > 0),
  );

  const sourceSummary = $derived(reshape.source === 'dual' ? '双源 A+B' : '单源');

  const scopeSummary = $derived.by(() => {
    if (reshape.longMode) return `分 ${chunkTotal} 批 · ${batch.count} 条`;
    if (exporter.clip.end > 0 && exporter.clip.label) return `${exporter.clip.label} · ${batch.count} 条`;
    return rangeLabel;
  });

  const infoTipText =
    '会调整条数与时间码；仅改字不改轴请切「锁轴润色」。\n应用后支持 ⌘Z 一次整批退回。';

  $effect(() => {
    void app.connected;
    void app.media?.id;
    if (!app.connected) return;
    untrack(() => syncReshapeMedia());
    untrack(() => void loadGlossary());
  });

  $effect(() => {
    void app.connected;
    void app.media?.id;
    void app.cuesRevision;
    void dual.exists;
    void dual.createdAt;
    void reshape.mode;
    void exporter.clip.start;
    void exporter.clip.end;
    void exporter.clip.label;
    if (!app.connected) return;
    untrack(() => ensureReshapePlan());
  });

  $effect(() => {
    void app.connected;
    void app.cuesRevision;
    void dual.exists;
    void reshape.mode;
    void reshape.source;
    void reshape.chunkIndex;
    void reshape.stale;
    void exporter.clip.start;
    void exporter.clip.end;
    void exporter.clip.label;
    void prompts.selectedReshapeSingle;
    void prompts.selectedReshapeDual;
    if (app.connected) void ensurePromptInfo();
  });

  $effect(() => {
    if (reshape.mode === 'ops') setMode('rewrite');
  });

  $effect(() => {
    void app.connected;
    if (app.connected) void loadPrompts();
  });

  $effect(() => () => stopAudition());

  function switchSource(source: 'single' | 'dual') {
    if (source === 'dual' && !dual.exists) {
      toast('还没有第二版字幕：先在转写页用另一个引擎转一次，或到双引擎复核页导入一份', 'warn');
      return;
    }
    setSource(source);
  }

  async function importB() {
    await importAltReview();
  }

  async function confirmReplan() {
    const done = appliedCount();
    const total = app.cues.length;
    const keep = canKeepProgress();
    const lines = [`按当前稿（${total} 条）重新切段？`];
    if (done > 0) {
      lines.push(
        '',
        `· 段轨上已覆盖的 ${done} 段成果仍在字幕里，不会被删；`,
        keep
          ? '· 它们的区间照旧，勾选会尽量保留；'
          : '· 但原稿被别处改过，这些区间已经不可信，勾选只能清空；',
        '· 其余段未覆盖的粘贴稿会作废，需要重新粘。',
      );
    }
    if (
      !(await confirmSheet({
        title: '按当前稿重新切段？',
        message: lines.join('\n'),
        confirmLabel: '重新切段',
        destructive: true,
      }))
    ) return;
    replanReshapeSegments({ keepProgress: keep });
  }

  function restorePlan(at: number) {
    restoreReshapePlan(at);
  }

  async function copyPrompt() {
    await copyReshapePrompt();
  }

  async function quickClipboardPaste() {
    try {
      const text = await navigator.clipboard?.readText?.();
      if (text && text.trim()) {
        reshape.text = text;
        reshape.pasteOpen = true;
        return;
      }
    } catch {
      /* 降级为打开弹窗让用户手动 ⌘V */
    }
    reshape.pasteOpen = true;
    toast('请在弹窗内按 ⌘V 粘贴重排后的 SRT');
  }

  async function parsePaste() {
    await parseReshapeText();
    if (activeDraft()) reshape.pasteOpen = false;
  }

  async function applyDraft() {
    const ok = await applyReshapeDraft();
    if (ok) afterApply();
  }

  function afterApply() {
    void loadTranslations();
    void refreshAltReview();
    void loadAiProposal(true);
  }

  function repaste() {
    discardDraft();
    reshape.pasteOpen = true;
  }

  async function onApplyClick() {
    if (!draft) return;
    if (needsArm) {
      const ok = await confirmSheet({
        title: '确认整段替换到核对台？',
        message: `新稿条数变化较大（${countBefore} → ${countAfter} 条），将替换${draft.range.full ? '整份字幕' : `第 ${draft.range.from}–${draft.range.to} 条`}。\n⌘Z 可一次整批退回。`,
        confirmLabel: '应用到核对台',
        destructive: true,
      });
      if (!ok) return;
    }
    void applyDraft();
  }

  function beginEdit(index: number, text: string) {
    editing = index;
    editingText = text;
  }

  function commitEdit(index: number) {
    if (editing !== index) return;
    updateDraftCue(index, editingText);
    editing = 0;
  }

  function onEditKey(event: KeyboardEvent, index: number) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      commitEdit(index);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      editing = 0;
    }
  }

  function focusOnMount(node: HTMLTextAreaElement) {
    node.focus();
  }

  function playSlice(key: string, start: number, end: number, text: string, label: string) {
    auditionCue({
      key,
      start,
      end,
      mediaSrc,
      unplayable: mediaUnplayable(app.media),
      tc: tcShort(start),
      label,
      text,
    });
  }

  function clock(value: number): string {
    const total = Math.max(0, Number(value) || 0);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = Math.floor(total % 60);
    const body = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
    return hours ? `${hours}:${body}` : body;
  }

  function oldIndexLabel(row: PreviewRow): string {
    if (!row.oldIndexes.length) return '';
    const first = row.oldIndexes[0] + range.from;
    const last = row.oldIndexes[row.oldIndexes.length - 1] + range.from;
    return first === last ? `#${first}` : `#${first}–${last}`;
  }

  function newIndexLabel(row: PreviewRow): string {
    if (!row.newIndexes.length) return '';
    const first = row.newIndexes[0] + 1;
    const last = row.newIndexes[row.newIndexes.length - 1] + 1;
    return first === last ? `#${first}` : `#${first}–${last}`;
  }

  function rowMark(row: PreviewRow): string {
    return row.kind === 'same' ? '=' : row.kind === 'diff' ? '~' : row.kind === 'old' ? '−' : '+';
  }

  function issuesForRow(row: PreviewRow): string[] {
    if (!draft) return [];
    return row.newIndexes
      .map((index) => draft?.issues[index + 1] ?? '')
      .filter((label) => Boolean(label));
  }

  function jumpToFirstIssue() {
    document
      .querySelector('.preview-row.compare.flagged')
      ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  function railStatus(item: AiSegment): 'done' | 'ready' | 'copied' | 'todo' {
    return reshape.longMode ? segmentState(item) : 'todo';
  }

  /**
   * K-3：把 5 条堆叠横幅收敛成**一个单槽状态条**（err > warn > info）。
   * 每条都带人话文案与动作；其余收进「详情 N 条」。
   */
  const statusItems = $derived.by<StatusItem[]>(() => {
    const items: StatusItem[] = [];
    if (reshape.stale) {
      items.push({
        id: 'stale',
        level: 0,
        tone: 'err',
        text: appliedCount()
          ? `分批计划已失效：${reshape.staleReason}。已覆盖 ${appliedCount()} 批的成果还在字幕里，但批轨不能再沿用。`
          : `分批计划已失效：${reshape.staleReason}`,
        detail: '先点「重新定计划」，再继续粘下一批；之前的粘贴稿需要重新取一次。',
        actions: staleActions,
      });
    }
    if (reshape.errors.length) {
      items.push({ id: 'reshape-err', level: 0, tone: 'err', text: reshape.errors[0] });
    }
    if (draft && outOfRange > 0) {
      items.push({
        id: 'out-of-range',
        level: 1,
        tone: 'warn',
        text: `粘贴的新稿里有 ${outOfRange} 条时间戳超出了本段，可能贴错了段；覆盖仍然只改本段。`,
      });
    }
    if (externalProposals.reshape) {
      const external = externalProposals.reshape;
      items.push({
        id: 'external',
        level: external.stale ? 1 : 2,
        tone: external.stale ? 'warn' : 'info',
        text: external.stale
          ? `外部 Agent 提交了 ${external.count} 条断句重排提案，但它绑定的字幕已经变过，不能直接载入。`
          : `外部 Agent 提交了 ${external.count} 条断句重排提案，可以载入到粘贴框。`,
        actions: external.stale ? undefined : externalActions,
      });
    }
    return items;
  });
</script>

{#snippet staleActions()}
  <button type="button" class="aiw-link" onclick={() => void confirmReplan()}>重新定计划</button>
  {#if restorablePlan}
    <button type="button" class="aiw-link" onclick={() => restorePlan(restorablePlan.at)}>
      恢复上一版分批
    </button>
  {/if}
{/snippet}

{#snippet externalActions()}
  <button type="button" class="aiw-link" onclick={() => void loadExternalReshape()}>
    载入到粘贴框
  </button>
{/snippet}

<WorkbenchDiffLayout framed={false} class="reshape">
  {#snippet left()}
    <div class="aiw-lane-wrap">
      {@render modeTabs?.()}
      <!-- 与 PolishView 同位置同控件（2026-12-14 T5）：切页时顶栏不再少一截。 -->
      {#if apiReady}
        <SegmentedControl
          size="sm"
          class="aiw-lane-seg"
          options={channelOptions}
          value="manual"
          ariaLabel="执行通道"
          onchange={() => {}}
        />
      {/if}
    </div>
  {/snippet}

  {#snippet center()}
    <SourceTemplatePopover
      bind:open={sourceOpen}
      summary={sourceSummary}
      highlighted={reshape.source === 'dual'}
      busy={reshape.applying}
      source={{
        source: reshape.source,
        hasB: dual.exists,
        aCount: app.cues.length,
        bCount: dual.count,
        bLabel: altEngineLabel(),
        dualLabel: '双源 A+B',
        onchange: switchSource,
        onimport: () => void importB(),
      }}
      templates={{
        items: templates,
        value: activeTemplate,
        title: '断句重排提示词模板',
        onchange: (id) => void selectPromptTemplate(id, promptCategory()),
      }}
      onManage={() => {
        setActivePromptCategory(promptCategory());
        rememberRulesTab('prompts');
        setView('prompts');
      }}
    />

    <ScopeChunkPopover
      bind:open={scopeOpen}
      summary={scopeSummary}
      highlighted={localRange || reshape.longMode}
      busy={reshape.applying}
      scopeCount={scopeSpan.count}
      scopeTotal={app.cues.length}
      chunkOn={reshape.chunkOn}
      chunkSize={reshape.chunkSize}
      preview={reshapeChunkPlan().chunks}
      disabled={reshape.applying}
      fmt={clock}
      onToggle={setReshapeChunkOn}
      onSize={setReshapeChunkSize}
    />

    <GlossaryTriggerButton />
  {/snippet}

  {#snippet right()}
    <div class="aiw-actions">
      {#if !isEmpty || pendingPaste}
        <MacButton
          variant={pendingPaste ? 'secondary' : 'primary'}
          size="sm"
          title={copyTitle}
          onclick={() => void copyPrompt()}
          disabled={!app.cues.length || reshape.stale || reshape.loadingPrompt}
        >
          {reshape.loadingPrompt ? '准备中…' : '复制提示词'}
        </MacButton>
      {/if}
      <MacButton
        variant={pendingPaste && !isEmpty ? 'primary' : 'secondary'}
        size="sm"
        onclick={() => (reshape.pasteOpen = true)}
        disabled={!app.cues.length}
      >
        {pendingPaste ? `粘贴第 ${reshape.chunkIndex} 批结果` : '粘贴结果'}
      </MacButton>

      <InfoTooltip text={infoTipText} placement="bottom" label="重排润色说明" />
    </div>
  {/snippet}

  {#snippet rail()}
    {#if reshape.longMode && chunkList.length > 1}
      <ChunkRail
        chunks={chunkList}
        active={reshape.chunkIndex}
        chunkSize={reshape.chunkSize}
        disabled={reshape.applying}
        fmt={clock}
        onSelect={selectReshapeChunk}
        onEditSize={() => (scopeOpen = true)}
        onDisable={() => setReshapeChunkOn(false)}
      />
    {/if}
  {/snippet}

  {#snippet status()}
    {#if statusItems.length}
      <StatusStrip items={statusItems} />
    {/if}
  {/snippet}

  <div class="body">
    <!--
      P7-2：整块左侧栏（260px「第 07 段 向导栏」）**删除**。
      它把右侧画布挤窄 1/4，底下又是一大块死黑空地。

      迁居后：
        - 三步向导压缩成主画布顶部一条**紧凑操作条**（起点 / 粘贴 / 应用）；
        - 「本段速览」浓缩成预览卡标题右侧的一行浅灰元信息；
        - ops 模式的逐项勾选列表是**主内容不是侧栏说明** → 铺进主画布右侧。

      A7 硬约束：「复制提示词」「粘贴结果」顶部工具栏已有 → 保留；
      「覆盖/应用」按钮必须迁进主画布（原来在左栏第 3 步）。
    -->

    <section class="preview wdl-surface" class:is-empty={isEmpty}>
      <!-- 本段速览：原来是一整块 InsetGroup，现在浓缩成标题右侧一行元信息（P7-2） -->
      {#if !isEmpty}
      <div class="preview-head">
        <span class="preview-title">本段预览</span>
        <span class="reshape-range-sub" title="本段条数与时间范围">
          {rangeLabel}{#if segmentSpan} · {clock(segmentSpan.start)}–{clock(segmentSpan.end)}{/if}
        </span>
        {#if draft}
          <span class="aiw-chip accent">新稿 <b>{draft.cues.length}</b> 条</span>
          <span class="aiw-hint">原稿 ↔ 新稿 · 双击新稿可改</span>
        {:else if previewDual}
          <span class="aiw-chip">B · {altEngineLabel()} <b>{dual.count}</b> 条</span>
        {/if}
        <div class="aiw-spacer"></div>
        {#if draft}
          <!-- P7-4：图例收进 ⓘ，卡片头只留「原稿 N → 新稿 M」 -->
          <span class="aiw-chip">{countBefore} → {countAfter}</span>
          <InfoTooltip
            text="= 未变 · ~ 修改 · − 合并删除 · + 新切分"
            placement="bottom"
            label="对照符号说明"
          />
        {/if}
      </div>
      {/if}

      {#if !app.cues.length}
        <EmptyState
          icon="split"
          title="还没有字幕"
          text="先在转写页跑一次，或从导入页导入一份 SRT，再回来重排断句。"
        >
          {#snippet actions()}
            <MacButton variant="primary" size="md" onclick={() => setView('transcribe')}>去转写页</MacButton>
            <MacButton variant="secondary" size="md" onclick={() => setView('import')}>导入字幕</MacButton>
          {/snippet}
        </EmptyState>
      {:else if isEmpty}
        <EmptyState
          icon="split"
          title="还没有粘贴重排结果"
          text="复制提示词给外部模型重排，再把 SRT 粘回来体检对比。"
          hint="可在「粘贴结果」弹窗内直接拖入 .srt 文件。"
        >
          {#snippet actions()}
            <MacButton variant="primary" size="md" onclick={() => void copyPrompt()}>复制提示词</MacButton>
            <MacButton variant="secondary" size="md" onclick={() => (reshape.pasteOpen = true)}>粘贴结果</MacButton>
          {/snippet}
        </EmptyState>
      {:else if draft}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols compare">
            <span>时间码</span>
            <span>原稿 · 第 {range.from}–{range.to} 条</span>
            <span class="mark-head">对照</span>
            <span>新稿 · {draft.cues.length} 条</span>
            <span></span>
          </div>
          <VirtualList
            class="aiw-list"
            items={previewRows}
            estimateSize={() => 56}
            getKey={(row, rowIndex) => `${row.start}-${row.oldIndexes.join('-')}:${row.newIndexes.join('-')}-${rowIndex}`}
          >
            {#snippet children(row, rowIndex)}
              {@const rowIssues = issuesForRow(row)}
              {@const key = `reshape-cmp:${rowIndex}:${row.start}`}
              {@const playing = audition.key === key}
              <div
                class="aiw-row preview-row compare"
                class:changed={row.kind === 'diff'}
                class:only-old={row.kind === 'old'}
                class:only-new={row.kind === 'new'}
                class:flagged={rowIssues.length > 0}
              >
                <div class="aiw-time">
                  <span class="aiw-tc">{tcShort(row.start)}</span>
                  <span class="aiw-idx">
                    {#if row.oldIndexes.length}{oldIndexLabel(row)}{:else}+{/if}
                    {#if row.newIndexes.length}<span class="idx-arrow">→</span>{newIndexLabel(row)}{/if}
                  </span>
                </div>
                <div class="aiw-cell old-cell">
                  {#each row.oldIndexes as oldIndex (oldIndex)}
                    <span class="line">{segmentCues[oldIndex]?.text ?? ''}</span>
                  {/each}
                  {#if !row.oldIndexes.length}<span class="aiw-placeholder">—</span>{/if}
                </div>
                <div class="aiw-mark">
                  <span class={row.kind === 'same' ? 'same' : row.kind === 'diff' ? 'diff' : row.kind === 'old' ? 'old' : 'new'}>
                    {rowMark(row)}
                  </span>
                </div>
                <div class="aiw-cell new-cell">
                  {#each row.newIndexes as newIndex (newIndex)}
                    {@const number = newIndex + 1}
                    {#if editing === number}
                      <textarea
                        use:focusOnMount
                        bind:value={editingText}
                        onkeydown={(event) => onEditKey(event, number)}
                        onblur={() => commitEdit(number)}
                        spellcheck="false"
                      ></textarea>
                    {:else}
                      <div class="new-line">
                        <span
                          class="line editable"
                          role="button"
                          tabindex="0"
                          aria-label={`编辑新稿第 ${number} 条`}
                          ondblclick={() => beginEdit(number, draft?.cues[newIndex]?.text ?? '')}
                          onkeydown={(event) => {
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault();
                              beginEdit(number, draft?.cues[newIndex]?.text ?? '');
                            }
                          }}
                          title="双击可改这一条"
                        >{draft?.cues[newIndex]?.text ?? ''}</span>
                        <button
                          type="button"
                          class="line-del"
                          onclick={() => removeDraftCue(number)}
                          title="删除这一条"
                          aria-label={`删除新稿第 ${number} 条`}
                        ><Icon name="close" size={9} /></button>
                      </div>
                      {#if draft?.issues[number]}
                        <span class="cue-issue">
                          <Icon name="warn" size={9} />{draft.issues[number]}
                        </span>
                      {/if}
                    {/if}
                  {/each}
                  {#if !row.newIndexes.length}<span class="aiw-placeholder">—</span>{/if}
                </div>
                <button
                  type="button"
                  class="row-play-btn"
                  class:on={playing}
                  onclick={() => {
                    const text =
                      row.newIndexes.map((idx) => draft?.cues[idx]?.text ?? '').join(' ') ||
                      row.oldIndexes.map((idx) => segmentCues[idx]?.text ?? '').join(' ');
                    playSlice(key, row.start, row.end, text, oldIndexLabel(row) || newIndexLabel(row));
                  }}
                  title={playing ? '停止试听' : '试听这一段'}
                  aria-label={playing ? '停止试听' : '试听这一段'}
                >
                  <Icon name={playing ? 'pause' : 'play'} size={10} />
                </button>
              </div>
            {/snippet}
          </VirtualList>
        </div>
      {:else if previewDual}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols ref-dual">
            <span>时间码</span>
            <span>A · 原稿</span>
            <span>B · {altEngineLabel()}（参考）</span>
            <span></span>
          </div>
          <VirtualList
            class="aiw-list"
            items={segmentCues}
            estimateSize={() => 48}
            getKey={(_, index) => index}
          >
            {#snippet children(cue, index)}
              {@const ref = bRefs[index] ?? null}
              {@const key = `reshape-ref:${range.from + index}`}
              {@const playing = audition.key === key}
              <div class="aiw-row preview-row ref-dual">
                <div class="aiw-time">
                  <span class="aiw-tc">{tcShort(cue.start)}</span>
                  <span class="aiw-idx">#{range.from + index}</span>
                  <span class="aiw-idx b-idx">
                    {ref ? `B#${ref.first + 1}${ref.last > ref.first ? `–B#${ref.last + 1}` : ''}` : 'B —'}
                  </span>
                </div>
                <div class="aiw-cell">{cue.text}</div>
                <div class="aiw-cell dim ref-cell">
                  {#if ref}
                    {#each ref.lines as line, lineIndex (lineIndex)}
                      <span class="line">{line}</span>
                    {/each}
                  {:else}
                    <span class="aiw-placeholder">—</span>
                  {/if}
                </div>
                <button
                  type="button"
                  class="row-play-btn"
                  class:on={playing}
                  onclick={() => playSlice(key, cue.start, cue.end, cue.text, `#${range.from + index}`)}
                  title={playing ? '停止试听' : '试听这一句'}
                  aria-label={playing ? '停止试听' : `试听第 ${range.from + index} 句`}
                >
                  <Icon name={playing ? 'pause' : 'play'} size={10} />
                </button>
              </div>
            {/snippet}
          </VirtualList>
        </div>
      {/if}

      {#if app.cues.length && draft}
        <AiApplyBar
          applyLabel="应用到核对台"
          requireAccepted={false}
          showSelectAll={false}
          busy={reshape.applying}
          invalid={reshape.stale}
          applyDisabled={!draft.cues.length}
          applyTitle={draft.range.full
            ? `整份覆盖核对台（${draft.cues.length} 条）；⌘Z 一次退回`
            : `覆盖第 ${draft.range.from}–${draft.range.to} 条（${draft.cues.length} 条）；⌘Z 一次退回`}
          onApply={() => void onApplyClick()}
        >
          {#snippet summary()}
            <div class="reshape-bar-meta">
              <span class="ab-done"><Icon name="check" size={11} /> 已预检 <b>{draft.cues.length}</b> 条</span>
              {#if warnNotes.length}
                <button type="button" class="aiw-chip warn" onclick={jumpToFirstIssue} title="跳到第一处体检提示">
                  提示 {warnNotes.length} 处
                </button>
              {:else}
                <span class="aiw-chip ok">体检通过</span>
              {/if}
              {#if countDelta !== 0}
                <span class="aiw-chip">{countDelta > 0 ? '+' : ''}{countDelta} 条</span>
              {/if}
            </div>
          {/snippet}
          {#snippet extra()}
            <button type="button" class="aiw-link" onclick={repaste} disabled={reshape.applying}>
              重新粘贴
            </button>
            <button type="button" class="aiw-link danger" onclick={() => discardDraft()} disabled={reshape.applying}>
              丢弃
            </button>
          {/snippet}
        </AiApplyBar>
      {/if}
    </section>
  </div>
</WorkbenchDiffLayout>

<SrtPasteSheet
  bind:open={reshape.pasteOpen}
  bind:value={reshape.text}
  title={`粘贴重排后的 SRT · ${rangeLabel}`}
  subtitle="必须带时间码；解析后先做体检并在右栏对照，覆盖仅替换本段。"
  placeholder={'1\n00:00:00,500 --> 00:00:02,200\n重排后的第一句\n\n2\n…'}
  parsing={reshape.parsing}
  parseLabel="解析并预检"
  acceptExt=".srt"
  showFlattenNewlines={true}
  bind:flattenNewlines={reshape.flattenNewlines}
  hint="必须带时间码 · 支持拖入 .srt"
  onParse={parsePaste}
/>


<style>
  .aiw-lane-wrap {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }

  /* 主画布全宽单栏 */
  .body {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--sp-4);
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
    background: var(--canvas);
  }

  .reshape-range-sub {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  /* 右栏预览画布（--surface 圆角容器） */
  .preview {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    border: 0.5px solid var(--line-2);
    overflow: hidden;
  }
  .preview.is-empty {
    background: transparent;
    border: 0;
    border-radius: 0;
    box-shadow: none;
    overflow: visible;
  }
  .preview-head {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .preview-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
  }

  .ab-done {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: 11.5px;
    font-weight: 500;
    color: var(--success);
    white-space: nowrap;
  }

  .preview-cols.ref-single-split {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr);
  }
  .preview-row.ref-single {
    grid-template-columns: 88px minmax(0, 1fr) 26px;
  }
  .preview-cols.ref-dual,
  .preview-row.ref-dual {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 26px;
  }
  .preview-cols.compare,
  .preview-row.compare {
    grid-template-columns: 88px minmax(0, 1fr) 36px minmax(0, 1fr) 26px;
  }
  .preview-row.compare.flagged {
    box-shadow: inset 2px 0 0 var(--warn);
    background: var(--warn-soft);
  }
  .mark-head {
    text-align: center;
  }
  .ref-cell {
    border-left: 0.5px solid var(--line-2);
    padding-left: var(--sp-2);
  }
  .b-idx {
    color: var(--ink-3);
  }
  .idx-arrow {
    color: var(--ink-3);
    margin: 0 2px;
  }
  .line {
    display: block;
    min-width: 0;
  }
  .old-cell .line + .line,
  .ref-cell .line + .line,
  .new-line + .new-line {
    margin-top: 2px;
  }
  .new-line {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-1);
    min-width: 0;
  }
  .new-line .editable {
    flex: 1;
    min-width: 0;
    cursor: text;
    margin: 0 -3px;
    padding: 0 3px;
    border-radius: 3px;
  }
  .new-line .editable:hover {
    background: var(--fill);
  }
  .line-del {
    flex: 0 0 18px;
    width: 18px;
    height: 18px;
    border: 0;
    border-radius: 3px;
    background: transparent;
    color: var(--ink-3);
    display: grid;
    place-items: center;
    cursor: default;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .new-line:hover .line-del,
  .line-del:focus-visible {
    opacity: 1;
  }
  .line-del:hover {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .cue-issue {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    margin-top: 2px;
    font-size: var(--fs-label);
    color: var(--warn);
  }
  .new-cell textarea {
    width: 100%;
    min-height: 38px;
    resize: vertical;
    font: inherit;
    line-height: inherit;
    padding: 3px 5px;
    border-radius: var(--rad-xs);
    border: 1px solid var(--accent);
    background: var(--well-focus);
    color: var(--ink);
    outline: none;
  }
  .empty-actions {
    display: flex;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }
  .reshape-bar-meta {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }

  @media (max-width: 960px) {
    .body {
      grid-template-columns: 1fr;
      overflow: auto;
    }
  }
</style>
