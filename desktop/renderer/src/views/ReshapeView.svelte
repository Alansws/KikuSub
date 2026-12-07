<script lang="ts">
  /**
   * 断句重排页：把字幕整份重排或做结构微调，再整段/逐项写回核对台。
   *
   * 版式：顶部 1 条紧凑工具栏 + 可选分段轨；下方 `--canvas` 底盘上
   * 左侧 `312px` 两个清爽 `InsetGroup` 分组卡（步骤操作 + 本段速览），
   * 右侧全宽圆角 `--surface` 对照舞台；粘贴统一走 `SrtPasteSheet`。
   */
  import Icon from '../components/Icon.svelte';
  import BatchParamsPopover from '../components/ai/BatchParamsPopover.svelte';
  import GlossaryDrawer from '../components/ai/GlossaryDrawer.svelte';
  import SegmentRail from '../components/ai/SegmentRail.svelte';
  import SrtPasteSheet from '../components/ai/SrtPasteSheet.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { InfoTooltip, InsetGroup, MacButton, SegmentedControl } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { untrack } from 'svelte';
  import { mediaUrl, type StructureOpView } from '../lib/api';
  import type { AiSegment } from '../lib/aiSegments';
  import { glossary, loadGlossary } from '../lib/glossary.svelte';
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
    resetReshapeBatch,
    reshape,
    reshapeBatchSpan,
    reshapeScopeSpan,
    restoreReshapePlan,
    segmentKey,
    segmentState,
    setMode,
    setReshapeBatch,
    setReshapeBatchSize,
    setSegment,
    setSource,
    stepReshapeBatch,
    syncReshapeMedia,
    updateDraftCue,
  } from '../lib/reshape.svelte';
  import {
    applyStructureOps,
    copyStructurePrompt,
    discardStructure,
    loadStructure,
    parseStructurePaste,
    selectedStructureCount,
    setAllStructureOps,
    structure,
    toggleStructureOp,
  } from '../lib/structure.svelte';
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
  } from '../lib/promptStore.svelte';
  import { app, exporter, loadTranslations, setView, toast } from '../lib/store.svelte';
  import { tcShort } from '../lib/time';
  import { mediaUnplayable } from '../lib/videoFallback';
  import { loadAiProposal } from '../lib/aiWorkspace.svelte';
  import { externalProposals, loadExternalReshape } from '../lib/externalProposals.svelte';

  let editing = $state(0);
  let editingText = $state('');
  let armed = $state('');
  let opsPasting = $state(false);
  let paramsOpen = $state(false);

  const mediaSrc = $derived(
    app.media ? mediaUrl(app.media.id, Boolean(app.media.proxy_ready), app.media.proxy_version) : '',
  );

  const segment = $derived(currentSegment());
  const draft = $derived(activeDraft());
  const templates = $derived(promptItemsFor(promptCategory()));
  const activeTemplate = $derived(promptSelectedId(promptCategory()));
  const isOps = $derived(reshape.mode === 'ops');

  const modeOptions = [
    {
      value: 'rewrite',
      label: '整份重写',
      title: '让模型自由重切，整份换掉这一段（条数与时间码都可变）',
    },
    {
      value: 'ops',
      label: '只改几处',
      title: '只改模型点名的那几处（合并 / 改时间 / 增删），逐项可拒',
    },
  ];

  const scopeSpan = $derived(reshapeScopeSpan());
  const batch = $derived(reshapeBatchSpan());
  const localRange = $derived(
    batch.count > 0 && (batch.from > 1 || batch.to < app.cues.length),
  );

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
  const segmentNo = $derived(String((reshape.longMode ? reshape.segmentIndex : 0) + 1).padStart(2, '0'));

  const railSegments: AiSegment[] = $derived.by(() => {
    if (isOps || !app.cues.length || !segment) return [];
    if (reshape.longMode && reshape.segments.length) {
      return reshape.segments.map((item) => {
        const delta = reshape.applied[segmentKey(item)]?.delta ?? 0;
        return delta ? { ...item, count: item.count + delta } : item;
      });
    }
    return [segment];
  });

  const step = $derived.by(() => {
    if (isOps) {
      if (structure.ops.length) return 3;
      return structure.text.trim() || opsPasting ? 2 : 1;
    }
    if (draft) return 3;
    return reshape.text.trim() ? 2 : 1;
  });

  const opsGroups = $derived.by(() => {
    const defs = [
      { key: 'merge', label: '合并连续句', ops: [] as StructureOpView[] },
      { key: 'retime', label: '改时间', ops: [] as StructureOpView[] },
      { key: 'replace_text', label: '改文字', ops: [] as StructureOpView[] },
      { key: 'insert', label: '新增', ops: [] as StructureOpView[] },
      { key: 'delete', label: '删除', ops: [] as StructureOpView[] },
    ];
    const map = new Map(defs.map((item) => [item.key, item]));
    for (const op of structure.ops) map.get(op.op)?.ops.push(op);
    return defs.filter((item) => item.ops.length > 0);
  });

  const hitMap = $derived.by(() => {
    const map = new Map<number, string[]>();
    const add = (index: number | null, label: string) => {
      if (!index || index < 1) return;
      const list = map.get(index) ?? [];
      if (!list.includes(label)) list.push(label);
      map.set(index, list);
    };
    const rangeAdd = (from: number | null, to: number | null, label: string) => {
      if (!from) return;
      const start = from;
      const end = Math.max(from, to ?? from);
      for (let index = start; index <= end; index += 1) add(index, label);
    };
    const indexesFromLabel = (label: string): number[] => {
      if (!label) return [];
      if (label.startsWith('最前')) return [1];
      const match = /#(\d+)(?:\s*[–-]\s*#(\d+))?/.exec(label);
      if (!match) return [];
      const start = Number(match[1]);
      const end = match[2] ? Number(match[2]) : start;
      if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return [];
      return Array.from({ length: Math.min(end - start + 1, 500) }, (_, step) => start + step);
    };
    for (const op of structure.ops) {
      const label = opLabel(op.op);
      if (op.op === 'merge' && op.from_index) {
        rangeAdd(op.from_index, op.to_index, label);
      } else if (op.op === 'insert') {
        add(op.after_index === 0 ? 1 : op.after_index, label);
      } else {
        const indexes = op.from_index ? [op.from_index] : indexesFromLabel(op.index_label);
        for (const index of indexes) add(index, label);
      }
    }
    return map;
  });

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
  const isArmed = $derived(Boolean(draft && armed === draft.digest));

  const copyLabel = $derived.by(() => {
    if (isOps) return '复制提示词';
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

  const metaText = $derived.by(() => {
    if (isOps) {
      if (structure.promptLoading) return '正在准备提示词…';
      return app.cues.length ? `共 ${app.cues.length} 条 · 模型只回 ops JSON` : '还没有字幕';
    }
    const info = reshape.prompt;
    if (!info) return reshape.loadingPrompt ? '正在准备提示词…' : '';
    const parts = [info.alt_count ? `参考 ${info.alt_count} 条` : `${info.count} 条`];
    parts.push(`≈${(info.chars / 1000).toFixed(1)}k 字`);
    return parts.join(' · ');
  });

  const applyLabel = $derived.by(() => {
    if (!draft) return '';
    if (reshape.applying) return '覆盖中…';
    if (needsArm && isArmed) return `再点一次：覆盖 ${draft.cues.length} 条`;
    if (needsArm) return `确认覆盖 · ${draft.cues.length} 条`;
    if (draft.range.full) return `覆盖核对台 · ${draft.cues.length} 条`;
    return `覆盖第 ${draft.range.from}–${draft.range.to} 条 · ${draft.cues.length} 条`;
  });

  const paramsSummary = $derived.by(() => {
    const src = reshape.source === 'dual' ? '双源 A+B' : '单源';
    if (isOps) return `${src} · 全片 ${app.cues.length} 条`;
    if (reshape.batchManual) return `${src} · ${batch.from}–${batch.to}`;
    if (exporter.clip.end > 0 && exporter.clip.label) return `${src} · ${exporter.clip.label}`;
    return `${src} · ${rangeLabel}`;
  });

  let pasteOpen = $derived(isOps ? opsPasting : reshape.pasteOpen);
  function setPasteOpen(next: boolean) {
    if (isOps) opsPasting = next;
    else reshape.pasteOpen = next;
  }

  let pasteValue = $derived(isOps ? structure.text : reshape.text);
  function setPasteValue(next: string) {
    if (isOps) structure.text = next;
    else reshape.text = next;
  }

  $effect(() => {
    void app.connected;
    void app.media?.id;
    if (!app.connected) return;
    if (untrack(() => syncReshapeMedia())) opsPasting = false;
    void loadGlossary(app.media?.path ?? '');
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
    void reshape.batchManual;
    void reshape.batchFrom;
    void reshape.batchTo;
    if (!app.connected) return;
    untrack(() => ensureReshapePlan());
  });

  $effect(() => {
    void app.connected;
    void app.cuesRevision;
    void dual.exists;
    void reshape.mode;
    void reshape.source;
    void reshape.segmentIndex;
    void reshape.stale;
    void exporter.clip.start;
    void exporter.clip.end;
    void exporter.clip.label;
    void reshape.batchManual;
    void reshape.batchFrom;
    void reshape.batchTo;
    void prompts.selectedReshapeSingle;
    void prompts.selectedReshapeDual;
    if (app.connected) void ensurePromptInfo();
  });

  $effect(() => {
    void app.connected;
    void app.media?.id;
    void app.cuesRevision;
    void reshape.mode;
    if (app.connected && reshape.mode === 'ops') void loadStructure();
  });

  $effect(() => {
    void app.connected;
    if (app.connected) void loadPrompts();
  });

  $effect(() => () => stopAudition());

  function switchMode(mode: 'rewrite' | 'ops') {
    if (reshape.mode === mode) return;
    setMode(mode);
    opsPasting = false;
    if (mode === 'ops') void loadStructure();
  }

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

  function confirmReplan() {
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
    if (!window.confirm(lines.join('\n'))) return;
    replanReshapeSegments({ keepProgress: keep });
  }

  function restorePlan(at: number) {
    restoreReshapePlan(at);
  }

  async function copyPrompt() {
    if (isOps) {
      const ok = await copyStructurePrompt(reshape.source);
      if (ok) opsPasting = true;
      return;
    }
    await copyReshapePrompt();
  }

  async function quickClipboardPaste() {
    try {
      const text = await navigator.clipboard?.readText?.();
      if (text && text.trim()) {
        setPasteValue(text);
        setPasteOpen(true);
        return;
      }
    } catch {
      /* 降级为打开弹窗让用户手动 ⌘V */
    }
    setPasteOpen(true);
    toast(isOps ? '请在弹窗内按 ⌘V 粘贴 ops JSON' : '请在弹窗内按 ⌘V 粘贴重排后的 SRT');
  }

  async function parsePaste() {
    if (isOps) {
      await parseStructurePaste();
      if (structure.ops.length) opsPasting = false;
      return;
    }
    await parseReshapeText();
    if (activeDraft()) reshape.pasteOpen = false;
  }

  async function applyDraft() {
    if (isOps) {
      const applied = await applyStructureOps();
      if (applied) {
        opsPasting = false;
        afterApply();
      }
      return;
    }
    const ok = await applyReshapeDraft();
    if (ok) afterApply();
  }

  function afterApply() {
    void loadTranslations();
    void refreshAltReview();
    void loadAiProposal(true);
  }

  function repaste() {
    if (isOps) {
      structure.text = '';
      opsPasting = true;
      return;
    }
    discardDraft();
    reshape.pasteOpen = true;
  }

  function onApplyClick() {
    if (!draft) return;
    if (needsArm && !isArmed) {
      armed = draft.digest;
      return;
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

  function opLabel(op: string): string {
    return (
      ({
        merge: '合并',
        retime: '改时间',
        replace_text: '改文字',
        insert: '新增',
        delete: '删除',
      }) as Record<string, string>
    )[op] ?? op;
  }

  function opTime(op: StructureOpView): string {
    const fmt = (value: number | null) => (value === null ? '—' : tcShort(value));
    if (op.op === 'insert') return `${fmt(op.new_start)}–${fmt(op.new_end)}`;
    if (op.op === 'retime') return `${fmt(op.old_start)} → ${fmt(op.new_start)}`;
    if (op.op === 'merge') return `${fmt(op.old_start)}–${fmt(op.old_end)}`;
    return fmt(op.old_start);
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

  function railStatus(item: AiSegment): 'done' | 'ready' | 'todo' {
    return reshape.longMode ? segmentState(item) : 'todo';
  }
</script>

<WorkbenchDiffLayout framed={false} class="reshape">
  {#snippet left()}
    <div class="aiw-lane-wrap">
      <SegmentedControl
        size="sm"
        options={modeOptions}
        value={reshape.mode}
        ariaLabel="做法"
        onchange={(next) => switchMode(next as 'rewrite' | 'ops')}
      />
      <InfoTooltip
        text="重排润色会改条数与时间码，整段替换前先过体检；如果只是改字不改轴，请用「锁轴润色」。"
        placement="bottom"
      />
    </div>
  {/snippet}

  {#snippet center()}
    <BatchParamsPopover
      bind:open={paramsOpen}
      summary={paramsSummary}
      highlighted={localRange || reshape.source === 'dual'}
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
      templates={isOps
        ? null
        : {
            items: templates,
            value: activeTemplate,
            title: '断句重排提示词模板',
            onchange: (id) => void selectPromptTemplate(id, promptCategory()),
          }}
      rangeVisible={!isOps}
      batch={isOps
        ? null
        : {
            from: batch.from,
            to: batch.to,
            spanFrom: scopeSpan.from,
            spanTo: scopeSpan.to,
            count: batch.count,
            total: app.cues.length,
            size: reshape.batchSize,
            manual: reshape.batchManual,
            disabled: reshape.applying,
            onApply: setReshapeBatch,
            onStep: stepReshapeBatch,
            onSize: setReshapeBatchSize,
            onReset: resetReshapeBatch,
          }}
    >
      {#snippet footerLink()}
        <button type="button" class="aiw-link" onclick={() => setView('polish')}>
          只是改字？去锁轴润色 →
        </button>
      {/snippet}
    </BatchParamsPopover>

    <MacButton
      variant="secondary"
      size="sm"
      active={glossary.entries.length > 0}
      onclick={() => (glossary.open = true)}
      title="维护本片人名与术语写法，复制提示词都会自动带入"
    >
      <Icon name="quote" size={11} />
      <span>专名词表</span>
      {#if glossary.entries.length > 0}
        <span class="aiw-glossary-badge">{glossary.entries.length}</span>
      {/if}
    </MacButton>

    {#if isOps && app.cues.length}
      <span class="aiw-chip" title="结构建议按全片原稿索引应用，不叠加处理范围 / 批次">
        全片 <b>{app.cues.length}</b> 条
      </span>
    {/if}
  {/snippet}

  {#snippet right()}
    <MacButton
      variant="secondary"
      size="sm"
      onclick={() => void copyPrompt()}
      disabled={!app.cues.length ||
        (!isOps && reshape.stale) ||
        (isOps ? structure.promptLoading : reshape.loadingPrompt)}
    >
      {isOps
        ? structure.promptLoading
          ? '准备中…'
          : '复制提示词'
        : reshape.loadingPrompt
          ? '准备中…'
          : copyLabel}
    </MacButton>
    <MacButton
      variant="primary"
      size="sm"
      onclick={() => setPasteOpen(true)}
      disabled={!app.cues.length}
    >
      {isOps ? '粘贴 JSON' : '粘贴结果'}
    </MacButton>
  {/snippet}

  {#snippet rail()}
    {#if railSegments.length > 1}
      <SegmentRail
        compact
        label={reshape.longMode ? '智能分段' : '当前分段'}
        badge={reshape.longMode ? `已覆盖 ${appliedCount()}/${reshape.segments.length} 段` : ''}
        segments={railSegments}
        active={reshape.longMode ? reshape.segmentIndex : 0}
        status={railStatus}
        onselect={(index) => {
          if (reshape.longMode) setSegment(index);
        }}
        disabled={!reshape.longMode}
      />
    {/if}
  {/snippet}

  {#snippet banners()}
    {#if externalProposals.reshape}
      {@const external = externalProposals.reshape}
      <div class="external-proposal" class:stale={external.stale}>
        <span>
          外部 Agent 提交了断句重排提案：<b>{external.count}</b> 条
          {#if external.stale}（这份提案绑定的字幕已经变过，不能直接载入）{/if}
        </span>
        <span class="external-actions">
          <MacButton
            variant="secondary"
            size="sm"
            disabled={external.stale}
            onclick={() => void loadExternalReshape()}
          >
            载入到粘贴框
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            onclick={() => (externalProposals.reshape = null)}
          >
            忽略
          </MacButton>
        </span>
      </div>
    {/if}

    {#if reshape.stale && !isOps}
      <div class="aiw-banner warn stale">
        <Icon name="warn" size={11} />
        <span class="note-text">
          <b>分段计划已失效</b>：{reshape.staleReason}。
          {#if appliedCount() > 0}
            已覆盖的 <b>{appliedCount()}</b> 段成果仍在字幕里，但段轨区间不能再沿用。
          {/if}
        </span>
        <div class="note-actions">
          {#if restorablePlan}
            <MacButton
              variant="ghost"
              size="sm"
              onclick={() => restorePlan(restorablePlan.at)}
              title="回到失效前那套分段（原稿与已覆盖进度都还原）"
            >
              恢复上一版分段
            </MacButton>
          {/if}
          <MacButton variant="primary" size="sm" onclick={confirmReplan}>重新定计划</MacButton>
        </div>
      </div>
    {/if}

    {#if reshape.errors.length}
      <div class="aiw-banner err"><Icon name="warn" size={11} /><span>{reshape.errors[0]}</span></div>
    {/if}
    {#if !isOps && draft && outOfRange > 0}
      <div class="aiw-banner warn range-warn" role="alert">
        <Icon name="warn" size={11} />
        <span>
          粘贴的新稿里有 <b>{outOfRange}</b> 条时间戳明显超出本次处理范围
          （第 {draft.range.from}–{draft.range.to} 条{#if segmentSpan} · {clock(segmentSpan.start)}–{clock(segmentSpan.end)}{/if}）：
          请确认没有贴错段；覆盖仍只替换本段，范围外字幕不受影响。
        </span>
      </div>
    {/if}
    {#if isOps && structure.errors.length}
      <div class="aiw-banner err"><Icon name="warn" size={11} /><span>{structure.errors[0]}</span></div>
    {/if}
  {/snippet}

  <div class="body">
    <aside class="side">
      <InsetGroup
        title={isOps ? '结构建议' : localRange ? '本次批次' : `第 ${segmentNo} 段`}
      >
        {#snippet headerAction()}
          <span class="reshape-range-sub">{isOps ? `${app.cues.length} 条` : rangeLabel}</span>
        {/snippet}

        <div class="step-list">
          <div class="step-row" class:on={step === 1} class:done={step > 1}>
            <span class="step-no">{step > 1 ? '✓' : '1'}</span>
            <div class="step-body">
              <MacButton
                variant={step === 1 ? 'primary' : 'secondary'}
                size="md"
                class="step-wide"
                onclick={() => void copyPrompt()}
                disabled={!app.cues.length ||
                  (!isOps && reshape.stale) ||
                  (isOps ? structure.promptLoading : reshape.loadingPrompt)}
              >
                {isOps
                  ? structure.promptLoading
                    ? '正在准备…'
                    : '复制提示词'
                  : reshape.loadingPrompt
                    ? '正在准备…'
                    : copyLabel}
              </MacButton>
              {#if metaText}
                <span class="step-meta">{metaText}</span>
              {/if}
            </div>
          </div>

          <div
            class="step-row"
            class:on={step === 2}
            class:done={isOps ? structure.ops.length > 0 : Boolean(draft)}
          >
            <span class="step-no">
              {isOps ? (structure.ops.length ? '✓' : '2') : draft ? '✓' : '2'}
            </span>
            <div class="step-body">
              {#if isOps && structure.ops.length && !opsPasting}
                <div class="parsed-line">
                  <span class="parsed-icon"><Icon name="check" size={12} /></span>
                  <span>已解析 <b>{structure.ops.length}</b> 项</span>
                  <div class="aiw-spacer"></div>
                  <button type="button" class="aiw-link" onclick={repaste}>重新粘贴</button>
                </div>
                {#if structure.summary}
                  <span class="step-meta">
                    结果 {structure.summary.input_count} → {structure.summary.output_count} 条
                    {#if structure.summary.conflicts}
                      · <span class="warn-ink">冲突 {structure.summary.conflicts}</span>
                    {/if}
                  </span>
                {/if}
              {:else if !isOps && draft}
                <div class="parsed-line">
                  <span class="parsed-icon"><Icon name="check" size={12} /></span>
                  <span>已预检 <b>{draft.cues.length}</b> 条</span>
                  <div class="aiw-spacer"></div>
                  <button type="button" class="aiw-link" onclick={repaste}>重新粘贴</button>
                </div>
                <span class="step-meta">右栏对照 · 双击新稿可改</span>
              {:else}
                <div class="step-actions">
                  <MacButton
                    variant={step === 2 ? 'primary' : 'secondary'}
                    size="sm"
                    onclick={() => void quickClipboardPaste()}
                    disabled={!app.cues.length}
                  >
                    ⌘V 读剪贴板
                  </MacButton>
                  <MacButton
                    variant="secondary"
                    size="sm"
                    onclick={() => setPasteOpen(true)}
                    disabled={!app.cues.length}
                  >
                    打开粘贴窗
                  </MacButton>
                </div>
                <span class="step-meta">
                  {isOps ? '粘贴 ops JSON 后逐项确认' : '支持 ⌘V 或拖入 .srt 文件预检'}
                </span>
              {/if}
            </div>
          </div>

          <div class="step-row" class:on={step === 3}>
            <span class="step-no">3</span>
            <div class="step-body">
              {#if isOps}
                {#if structure.ops.length}
                  <div class="step-actions">
                    <span class="aiw-chip">已选 <b>{selectedStructureCount()}</b></span>
                    <button type="button" class="aiw-link" onclick={() => setAllStructureOps(true)}>
                      全选
                    </button>
                    <button type="button" class="aiw-link" onclick={() => setAllStructureOps(false)}>
                      全不选
                    </button>
                    <div class="aiw-spacer"></div>
                    <button type="button" class="aiw-link danger" onclick={() => void discardStructure()}>
                      丢弃
                    </button>
                  </div>
                  <div class="ops-list">
                    {#each opsGroups as group (group.key)}
                      <div class="ops-group">
                        <div class="ops-group-title">{group.label} <b>{group.ops.length}</b></div>
                        {#each group.ops as op (op.id)}
                          <label class="op-row" class:conflict={op.conflict.length > 0}>
                            <input
                              type="checkbox"
                              checked={Boolean(structure.selected[op.id])}
                              disabled={op.conflict.length > 0}
                              onchange={() => toggleStructureOp(op.id)}
                            />
                            <span class="op-badge">{opLabel(op.op)}</span>
                            <span class="op-idx">{op.index_label}</span>
                            <span class="op-body">
                              <span class="op-line">
                                {#if op.op === 'retime' || op.op === 'insert' || op.before === op.after}
                                  {op.after}
                                {:else}
                                  {op.before}
                                  <span class="op-arrow">→</span>
                                  {#if op.op === 'delete'}<span class="op-dim">（删除）</span>{:else}{op.after}{/if}
                                {/if}
                              </span>
                              {#if op.reason}<span class="op-reason">{op.reason}</span>{/if}
                              {#if op.conflict.length}<span class="op-conflict">{op.conflict.join('；')}</span>{/if}
                            </span>
                            <span class="op-time">{opTime(op)}</span>
                          </label>
                        {/each}
                      </div>
                    {/each}
                  </div>
                  <MacButton
                    variant="primary"
                    size="md"
                    class="step-wide"
                    onclick={() => void applyDraft()}
                    disabled={structure.applying || selectedStructureCount() === 0}
                  >
                    {structure.applying
                      ? '应用中…'
                      : `应用所选${selectedStructureCount() ? ` · ${selectedStructureCount()}` : ''}`}
                  </MacButton>
                  <span class="step-meta">⌘Z 一次整批撤回</span>
                {:else}
                  <span class="step-meta">粘回 ops JSON 后按分类逐项勾选应用</span>
                {/if}
              {:else if draft}
                <div class="aiw-delta">
                  <span class="aiw-fig muted">{countBefore}</span>
                  <span class="aiw-fig-arrow">→</span>
                  <span class="aiw-fig">{countAfter}</span>
                  <span class="step-meta">条</span>
                  {#if warnNotes.length}
                    <button
                      type="button"
                      class="aiw-chip warn"
                      onclick={jumpToFirstIssue}
                      title="跳到第一处体检提示"
                    >
                      体检 {warnNotes.length}
                    </button>
                  {:else}
                    <span class="aiw-chip ok">体检通过</span>
                  {/if}
                  {#if countDelta !== 0}
                    <span class="aiw-chip">{countDelta > 0 ? '+' : ''}{countDelta}</span>
                  {/if}
                </div>
                {#if warnNotes.length}
                  <span class="step-meta warn-ink">
                    {warnNotes.slice(0, 2).map((note) => note.text).join(' · ')}
                    {warnNotes.length > 2 ? ` …另有 ${warnNotes.length - 2} 条` : ''}
                  </span>
                {/if}
                <MacButton
                  variant={needsArm && isArmed ? 'destructive' : 'primary'}
                  destructiveSolid={needsArm && isArmed}
                  size="md"
                  class="step-wide"
                  onclick={onApplyClick}
                  disabled={reshape.applying || !draft.cues.length || reshape.stale}
                >
                  {applyLabel}
                </MacButton>
                <div class="step-actions">
                  <span class="step-meta">⌘Z 一次撤回{draft.range.full ? '' : ' · 只换本段'}</span>
                  <div class="aiw-spacer"></div>
                  <button
                    type="button"
                    class="aiw-link"
                    onclick={() => discardDraft()}
                    disabled={reshape.applying}
                  >
                    丢弃
                  </button>
                </div>
              {:else}
                <span class="step-meta">粘回新稿并预检后，在此确认条数并覆盖本段</span>
              {/if}
            </div>
          </div>
        </div>
      </InsetGroup>

      <InsetGroup title={isOps ? '结构速览' : '本段速览'}>
        {#snippet headerAction()}
          <span class="reshape-range-sub">只读</span>
        {/snippet}
        <div class="brief-grid">
          <div class="brief-item">
            <span class="brief-k">{isOps ? '原稿' : '本段'}</span>
            <span class="brief-v">{isOps ? app.cues.length : segmentCues.length} 条</span>
          </div>
          <div class="brief-item">
            <span class="brief-k">{isOps ? '命中' : '覆盖后'}</span>
            <span class="brief-v">
              {isOps ? `${hitMap.size} 条` : draft ? `${draft.cues.length} 条` : '—'}
            </span>
          </div>
          <div class="brief-item">
            <span class="brief-k">{isOps ? '结果' : '时长'}</span>
            <span class="brief-v mono">
              {isOps
                ? structure.summary
                  ? `${structure.summary.input_count}→${structure.summary.output_count}`
                  : '—'
                : segmentSpan
                  ? `${clock(segmentSpan.start)}–${clock(segmentSpan.end)}`
                  : '—'}
            </span>
          </div>
          <div class="brief-item">
            <span class="brief-k">{isOps ? '冲突' : '体检'}</span>
            <span
              class="brief-v"
              class:warn-ink={isOps ? (structure.summary?.conflicts ?? 0) > 0 : warnNotes.length > 0}
            >
              {isOps
                ? structure.summary?.conflicts ?? 0
                : draft
                  ? warnNotes.length
                    ? `${warnNotes.length} 项`
                    : '通过'
                  : '—'}
            </span>
          </div>
        </div>
      </InsetGroup>
    </aside>

    <section class="preview wdl-surface">
      <div class="preview-head">
        <span class="preview-title">{isOps ? '原稿预览' : '本段预览'}</span>
        {#if !isOps}
          <span class="aiw-chip">{rangeLabel}</span>
        {/if}
        {#if draft}
          <span class="aiw-chip accent">新稿 <b>{draft.cues.length}</b> 条</span>
          <span class="aiw-hint">原稿 ↔ 新稿 · 双击新稿可改</span>
        {:else if isOps}
          <span class="aiw-chip">命中 <b>{hitMap.size}</b> 条</span>
          <span class="aiw-hint">
            {structure.ops.length ? '受影响的句子已在表中标出' : '粘贴后这里会标出受影响的句子'}
          </span>
        {:else if previewDual}
          <span class="aiw-chip">B · {altEngineLabel()} <b>{dual.count}</b> 条</span>
        {/if}
        <div class="aiw-spacer"></div>
        {#if draft}
          <span class="legend">= 同 · ~ 改 · − 删 · + 增</span>
        {/if}
      </div>

      {#if !app.cues.length}
        <div class="aiw-empty">
          <div class="aiw-empty-title">还没有字幕</div>
          <div class="aiw-empty-text">先在转写页跑一次，或从导入页导入一份 SRT，再回来重排断句。</div>
          <div class="empty-actions">
            <MacButton variant="primary" size="sm" onclick={() => setView('transcribe')}>去转写页</MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => setView('import')}>导入字幕</MacButton>
          </div>
        </div>
      {:else if isOps}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols ops">
            <span>时间码</span>
            <span>原稿（全部）</span>
            <span>结构</span>
            <span></span>
          </div>
          <div class="aiw-list">
            {#each app.cues as cue, index (index)}
              {@const hits = hitMap.get(index + 1) ?? []}
              {@const playing = audition.key === `reshape-ops:${index}`}
              <div class="aiw-row preview-row ops" class:hit={hits.length > 0}>
                <div class="aiw-time">
                  <span class="aiw-tc">{tcShort(cue.start)}</span>
                  <span class="aiw-idx">#{index + 1}</span>
                </div>
                <div class="aiw-cell">{cue.text}</div>
                <div class="struct-cell">
                  {#each hits as hit (hit)}
                    <span class="struct-chip">{hit}</span>
                  {/each}
                </div>
                <button
                  type="button"
                  class="row-play-btn"
                  class:on={playing}
                  onclick={() =>
                    playSlice(`reshape-ops:${index}`, cue.start, cue.end, cue.text, `#${index + 1}`)}
                  title={playing ? '停止试听' : '试听这一句'}
                  aria-label={playing ? '停止试听' : `试听第 ${index + 1} 句`}
                >
                  <Icon name={playing ? 'pause' : 'play'} size={10} />
                </button>
              </div>
            {/each}
          </div>
        </div>
      {:else if draft}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols compare">
            <span>时间码</span>
            <span>原稿 · 第 {range.from}–{range.to} 条</span>
            <span class="mark-head">对照</span>
            <span>新稿 · {draft.cues.length} 条</span>
            <span></span>
          </div>
          <div class="aiw-list">
            {#each previewRows as row, rowIndex (`${row.start}-${row.oldIndexes.join('-')}:${row.newIndexes.join('-')}-${rowIndex}`)}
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
            {/each}
          </div>
        </div>
      {:else if previewDual}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols ref-dual">
            <span>时间码</span>
            <span>A · 原稿</span>
            <span>B · {altEngineLabel()}（参考）</span>
            <span></span>
          </div>
          <div class="aiw-list">
            {#each segmentCues as cue, index (index)}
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
            {/each}
          </div>
        </div>
      {:else}
        <div class="aiw-table">
          <div class="aiw-cols preview-cols ref-single-split">
            <span>时间码</span>
            <span>原文 · 第 {range.from}–{range.to} 条</span>
            <span>重排新稿</span>
          </div>
          <div class="aiw-split-body">
            <div class="aiw-split-left">
              {#each segmentCues as cue, index (index)}
                {@const key = `reshape-ref:${range.from + index}`}
                {@const playing = audition.key === key}
                <div class="aiw-row preview-row ref-single">
                  <div class="aiw-time">
                    <span class="aiw-tc">{tcShort(cue.start)}</span>
                    <span class="aiw-idx">#{range.from + index}</span>
                  </div>
                  <div class="aiw-cell">{cue.text}</div>
                  <button
                    type="button"
                    class="row-play-btn"
                    class:on={playing}
                    onclick={() =>
                      playSlice(key, cue.start, cue.end, cue.text, `#${range.from + index}`)}
                    title={playing ? '停止试听' : '试听这一句'}
                    aria-label={playing ? '停止试听' : `试听第 ${range.from + index} 句`}
                  >
                    <Icon name={playing ? 'pause' : 'play'} size={10} />
                  </button>
                </div>
              {/each}
            </div>
            <div class="aiw-split-right">
              <div class="aiw-split-empty">
                <span class="aiw-split-icon">
                  <Icon name="split" size={18} />
                </span>
                <h3 class="aiw-split-title">还没有粘贴重排结果</h3>
                <p class="aiw-split-sub">
                  复制提示词给外部模型重排断句，再将返回的 SRT 粘回此处体检与对比。
                </p>
                <div class="aiw-split-actions">
                  <MacButton
                    variant="primary"
                    size="md"
                    onclick={() => void copyPrompt()}
                    disabled={!app.cues.length || reshape.stale || reshape.loadingPrompt}
                  >
                    复制提示词
                  </MacButton>
                  <MacButton
                    variant="secondary"
                    size="md"
                    onclick={() => void quickClipboardPaste()}
                  >
                    ⌘V 粘贴结果
                  </MacButton>
                </div>
              </div>
            </div>
          </div>
        </div>
      {/if}
    </section>
  </div>
</WorkbenchDiffLayout>

<SrtPasteSheet
  open={pasteOpen}
  value={pasteValue}
  onValueChange={setPasteValue}
  title={isOps ? '粘贴结构建议（ops JSON）' : `粘贴重排后的 SRT · ${rangeLabel}`}
  subtitle={isOps
    ? '模型只返回 ops JSON，解析后按操作类型分组并逐项勾选应用。'
    : '必须带时间码；解析后先做体检并在右栏对照，覆盖仅替换本段。'}
  placeholder={isOps
    ? '{\n  "ops": [\n    { "op": "merge", "from_index": 1, "to_index": 2 }\n  ]\n}'
    : '1\n00:00:00,500 --> 00:00:02,200\n重排后的第一句\n\n2\n…'}
  parsing={isOps ? structure.parsing : reshape.parsing}
  parseLabel={isOps ? '解析改动' : '解析并预检'}
  acceptExt={isOps ? '.json' : '.srt'}
  showFlattenNewlines={!isOps}
  bind:flattenNewlines={reshape.flattenNewlines}
  hint={isOps ? '只收 ops JSON · ⌘Enter 解析' : '必须带时间码 · 支持拖入 .srt'}
  onParse={parsePaste}
  onclose={() => setPasteOpen(false)}
/>

<GlossaryDrawer />

<style>
  .aiw-lane-wrap {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }

  .external-proposal {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
    background: var(--accent-soft);
    font-size: 12px;
  }
  .external-proposal.stale {
    background: var(--warn-soft);
  }
  .external-actions {
    display: flex;
    gap: 6px;
    flex: none;
  }

  .note-text {
    flex: 1;
    min-width: 0;
  }
  .note-actions {
    display: flex;
    flex-shrink: 0;
    gap: 6px;
  }

  /* 左侧步骤区（312px）与右侧圆角 --surface 对照舞台 */
  .body {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 312px minmax(0, 1fr);
    gap: var(--sp-4);
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
    background: var(--canvas);
  }

  .side {
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    overflow-y: auto;
  }

  .reshape-range-sub {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .step-list {
    display: flex;
    flex-direction: column;
  }
  .step-row {
    display: grid;
    grid-template-columns: 20px minmax(0, 1fr);
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    min-width: 0;
  }
  .step-row + .step-row {
    border-top: 0.5px solid var(--line-2);
  }
  .step-no {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    font-size: 10.5px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .step-row.on .step-no {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }
  .step-row.done .step-no {
    background: var(--success-soft);
    border-color: transparent;
    color: var(--success);
  }
  .step-body {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }
  .step-body :global(.step-wide) {
    width: 100%;
    justify-content: center;
  }
  .step-meta {
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .step-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .parsed-line {
    display: flex;
    align-items: center;
    gap: 6px;
    min-height: 22px;
    font-size: 12px;
    color: var(--ink-2);
  }
  .parsed-line b {
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .parsed-icon {
    display: grid;
    place-items: center;
    color: var(--success);
  }
  .warn-ink {
    color: var(--warn);
  }

  .aiw-delta {
    display: flex;
    align-items: baseline;
    gap: 5px;
    font-variant-numeric: tabular-nums;
    flex-wrap: wrap;
  }
  .aiw-fig {
    font-family: var(--font-mono);
    font-size: 15px;
    line-height: 20px;
    font-weight: 600;
    color: var(--ink);
  }
  .aiw-fig.muted {
    color: var(--ink-3);
    font-weight: 500;
  }
  .aiw-fig-arrow {
    color: var(--ink-3);
    font-size: 12px;
  }

  .brief-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-2) var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .brief-item {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }
  .brief-k {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
  }
  .brief-v {
    font-size: 13px;
    line-height: 18px;
    font-weight: 600;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .brief-v.mono {
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-weight: 500;
  }

  /* 结构建议 ops */
  .ops-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    max-height: 260px;
    overflow-y: auto;
  }
  .ops-group {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .ops-group-title {
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .op-row {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 5px 7px;
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-control);
    background: var(--well);
    cursor: default;
  }
  .op-row.conflict {
    border-color: color-mix(in srgb, var(--danger) 45%, transparent);
    background: var(--danger-soft);
  }
  .op-badge {
    font-size: 10.5px;
    padding: 0 var(--sp-1);
    border-radius: 3px;
    background: var(--fill);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .op-idx {
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--ink-3);
    white-space: nowrap;
  }
  .op-body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .op-line {
    font-size: 12px;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .op-arrow {
    color: var(--ink-3);
    margin: 0 2px;
  }
  .op-dim,
  .op-reason {
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .op-conflict {
    font-size: 10.5px;
    color: var(--danger);
  }
  .op-time {
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--ink-3);
    white-space: nowrap;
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
  .legend {
    font-size: 11px;
    color: var(--ink-3);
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
  .preview-cols.ops,
  .preview-row.ops {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 0.55fr) 26px;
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
    font-size: 10.5px;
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
  .struct-cell {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    align-content: flex-start;
  }
  .struct-chip {
    display: inline-flex;
    align-items: center;
    height: 19px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 11px;
    white-space: nowrap;
  }
  .empty-actions {
    display: flex;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }

  @media (max-width: 960px) {
    .body {
      grid-template-columns: 1fr;
      overflow: auto;
    }
  }
</style>
