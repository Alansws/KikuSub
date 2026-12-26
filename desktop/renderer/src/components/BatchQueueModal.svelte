<script lang="ts">
  /**
   * 批量队列大号可拖拽缩放弹窗（2026-12-18）。
   *
   * 融合 MacWhisper / HandBrake / Adobe Media Encoder / Subtitle Edit 设计：
   * - use:portal 挂在 document.body，Esc 与点空白遮罩关闭（拖拽/缩放松手不误关）；
   * - 标题栏自由拖拽移动、双击复位、右/底/右下角自由调整大小并钳位在视口内；
   * - 左栏任务清单（支持拖放追加、调序、单条状态/进度/错误、去核对台、访达显示）；
   * - 右栏流水线预设与参数配置（转写引擎、目标语种、导出格式/轨道/目录）。
   */
  import Icon from './Icon.svelte';
  import {
    Badge,
    CheckBox,
    EmptyState,
    IconButton,
    MacButton,
    SegmentedControl,
    SelectControl,
  } from './ui';
  import { portal } from '../lib/portal';
  import { app, openMedia, toast } from '../lib/store.svelte';
  import {
    clampModalRect,
    computeInitialRect,
    resizeModalRect,
    type ModalRect,
    type ResizeEdge,
  } from '../lib/batchModalGeometry';
  import {
    addStagedBatchPaths,
    applyBatchConfigToPending,
    BATCH_STEP_LABELS,
    batchState,
    clearFailedBatch,
    clearFinishedBatch,
    clearStagedBatchItems,
    closeBatchModal,
    enqueueBatch,
    moveStagedBatchPath,
    pauseBatch,
    removeBatchItem,
    removeStagedBatchPath,
    reorderBatch,
    resumeBatch,
    retryBatchItem,
    retryFailedBatch,
    type BatchStep,
  } from '../lib/batchStore.svelte';

  const LANG_OPTIONS = [
    { value: 'zh-CN', label: '简体中文 (zh-CN)' },
    { value: 'zh-TW', label: '繁體中文 (zh-TW)' },
    { value: 'en', label: 'English (en)' },
    { value: 'ko', label: '한국어 (ko)' },
    { value: 'ja', label: '日本語 (ja)' },
  ];

  const FORMAT_OPTIONS = [
    { value: 'srt', label: 'SRT' },
    { value: 'vtt', label: 'VTT' },
    { value: 'ass', label: 'ASS' },
  ];

  const TRACK_OPTIONS = [
    { value: 'auto', label: '自动双语' },
    { value: 'source', label: '仅原文' },
  ];

  const OUTPUT_MODE_OPTIONS = [
    { value: 'export_dir', label: '默认导出目录' },
    { value: 'source_dir', label: '源文件同目录' },
  ];

  let rect = $state<ModalRect>(
    typeof window !== 'undefined'
      ? computeInitialRect(window.innerWidth, window.innerHeight)
      : { x: 200, y: 90, width: 860, height: 620 },
  );
  let initializedRect = false;

  let stepPolish = $state(false);
  let stepTranslate = $state(false);
  let stepExport = $state(false);
  let advancedOpen = $state(false);
  let selectedEngine = $state('');
  let targetLang = $state('zh-CN');
  let exportFormat = $state('srt');
  let exportTrack = $state<'auto' | 'source'>('auto');
  let outputMode = $state<'export_dir' | 'source_dir'>('export_dir');

  let dropHover = $state(false);
  let backdropPointerDown = false;
  let didInteract = false;

  const selectedSteps = $derived.by<BatchStep[]>(() => {
    const out: BatchStep[] = ['transcribe'];
    if (stepPolish) out.push('polish');
    if (stepTranslate) out.push('translate');
    if (stepExport) out.push('export');
    return out;
  });

  const extraStepCount = $derived(
    (stepPolish ? 1 : 0) + (stepTranslate ? 1 : 0) + (stepExport ? 1 : 0),
  );

  const hasAiSelected = $derived(stepPolish || stepTranslate);

  const willRunAi = $derived(
    (batchState.stagedItems.some((it) => it.exists !== false) && hasAiSelected) ||
      batchState.items.some(
        (it) =>
          it.status === 'queued' &&
          (it.steps.includes('polish') || it.steps.includes('translate')),
      ),
  );

  const pendingEditableCount = $derived(batchState.counts.queued + batchState.counts.failed);

  const engineOptions = $derived.by(() => {
    const list = (app.config?.engines ?? []).filter((e) => e.enabled !== false);
    if (!list.length) {
      return [{ value: app.engine || 'whisper', label: app.engine || '默认引擎' }];
    }
    return list.map((e) => ({ value: e.key, label: e.short_label || e.label || e.key }));
  });

  const effectiveEngine = $derived(selectedEngine || app.engine || engineOptions[0]?.value || '');

  const totalCount = $derived(batchState.stagedItems.length + batchState.counts.total);

  const totalDurationSec = $derived.by(() => {
    const stagedDur = batchState.stagedItems.reduce((acc, it) => acc + (it.duration || 0), 0);
    const queuedDur = batchState.items.reduce((acc, it) => acc + (it.duration || 0), 0);
    return stagedDur + queuedDur;
  });

  const isPausing = $derived(batchState.paused && batchState.counts.running > 0);

  const hasActiveQueue = $derived(
    (batchState.counts.running > 0 || batchState.counts.queued > 0) && !batchState.paused,
  );

  const canStartQueue = $derived(
    (batchState.stagedItems.some((it) => it.exists !== false) ||
      (batchState.counts.queued > 0 && batchState.paused)) &&
      !isPausing,
  );

  const isResumeOnly = $derived(
    !batchState.stagedItems.some((it) => it.exists !== false) &&
      batchState.paused &&
      batchState.counts.queued > 0,
  );

  const startButtonLabel = $derived(
    isResumeOnly
      ? willRunAi
        ? '继续队列（含 AI）'
        : '继续队列'
      : willRunAi
        ? '开始队列（含 AI）'
        : '开始队列',
  );

  const queuedItemIds = $derived(
    batchState.items.filter((it) => it.status === 'queued').map((it) => it.id),
  );

  $effect(() => {
    if (!batchState.drawerOpen) return;
    if (!stepPolish && !stepTranslate && !stepExport) {
      advancedOpen = false;
    }
    if (!initializedRect && typeof window !== 'undefined') {
      rect = computeInitialRect(window.innerWidth, window.innerHeight);
      initializedRect = true;
    } else if (typeof window !== 'undefined') {
      rect = clampModalRect(rect, window.innerWidth, window.innerHeight);
    }

    const onKeydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        e.preventDefault();
        closeBatchModal();
      }
    };
    const onResize = () => {
      rect = clampModalRect(rect, window.innerWidth, window.innerHeight);
    };
    window.addEventListener('keydown', onKeydown, true);
    window.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('keydown', onKeydown, true);
      window.removeEventListener('resize', onResize);
    };
  });

  function engineLabel(key: string): string {
    if (!key) return '';
    return engineOptions.find((e) => e.value === key)?.label ?? key;
  }

  function formatDurationTotal(seconds: number): string {
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    const mins = Math.round(seconds / 60);
    if (mins < 1) return `约 ${Math.round(seconds)} 秒`;
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    if (h > 0) return `约 ${h} 小时 ${m} 分`;
    return `约 ${m} 分`;
  }

  function formatItemMeta(duration: number, size: number): string {
    const parts: string[] = [];
    if (duration > 0) {
      const m = Math.floor(duration / 60);
      const s = Math.floor(duration % 60);
      parts.push(`${m}:${String(s).padStart(2, '0')}`);
    }
    if (size > 0) {
      const mb = size / (1024 * 1024);
      parts.push(mb >= 100 ? `${Math.round(mb)} MB` : `${mb.toFixed(1)} MB`);
    }
    return parts.join(' · ');
  }

  function stepLabel(step: string): string {
    return BATCH_STEP_LABELS[step as BatchStep] ?? step;
  }

  function statusTone(status: string): 'neutral' | 'info' | 'ok' | 'bad' | 'warn' {
    switch (status) {
      case 'running':
        return 'info';
      case 'done':
        return 'ok';
      case 'failed':
        return 'bad';
      case 'cancelled':
        return 'warn';
      default:
        return 'neutral';
    }
  }

  function statusText(status: string, currentStep: string): string {
    switch (status) {
      case 'running':
        return currentStep ? `${stepLabel(currentStep)}中` : '处理中';
      case 'done':
        return '已完成';
      case 'failed':
        return '失败';
      case 'cancelled':
        return '已取消';
      default:
        return '排队中';
    }
  }

  function startDrag(e: PointerEvent) {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, input, select, [role="button"], .bq-no-drag')) return;
    e.preventDefault();
    const startX = e.clientX;
    const startY = e.clientY;
    const startRect = { ...rect };
    didInteract = false;

    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX;
      const dy = ev.clientY - startY;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) didInteract = true;
      rect = clampModalRect(
        {
          ...startRect,
          x: startRect.x + dx,
          y: startRect.y + dy,
        },
        window.innerWidth,
        window.innerHeight,
      );
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      setTimeout(() => {
        didInteract = false;
      }, 0);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }

  function startResize(edge: ResizeEdge, e: PointerEvent) {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX;
    const startY = e.clientY;
    const startRect = { ...rect };
    didInteract = true;

    const onMove = (ev: PointerEvent) => {
      rect = resizeModalRect(
        startRect,
        ev.clientX - startX,
        ev.clientY - startY,
        edge,
        window.innerWidth,
        window.innerHeight,
      );
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      setTimeout(() => {
        didInteract = false;
      }, 0);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }

  function resetRect(e: MouseEvent) {
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, input, select, [role="button"]')) return;
    rect = computeInitialRect(window.innerWidth, window.innerHeight);
  }

  function onBackdropPointerDown(e: PointerEvent) {
    backdropPointerDown = e.target === e.currentTarget;
  }

  function onBackdropClick(e: MouseEvent) {
    if (e.target === e.currentTarget && backdropPointerDown && !didInteract) {
      closeBatchModal();
    }
    backdropPointerDown = false;
  }

  async function onAddFiles() {
    const paths = await window.kikusub.pickMediaMany();
    if (paths && paths.length) {
      await addStagedBatchPaths(paths);
    }
  }

  function onListDragOver(e: DragEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer?.types.includes('Files')) {
      dropHover = true;
    }
  }

  function onListDragLeave(e: DragEvent) {
    e.stopPropagation();
    const current = e.currentTarget as HTMLElement | null;
    if (!current || !e.relatedTarget || !current.contains(e.relatedTarget as Node)) {
      dropHover = false;
    }
  }

  async function onListDrop(e: DragEvent) {
    e.preventDefault();
    e.stopPropagation();
    dropHover = false;
    const files = Array.from(e.dataTransfer?.files ?? []);
    if (!files.length) return;
    const paths = files
      .map((f) => window.kikusub.getPathForFile(f))
      .filter((p): p is string => Boolean(p));
    if (paths.length) {
      await addStagedBatchPaths(paths);
    }
  }

  async function onStartQueue() {
    try {
      const validStaged = batchState.stagedItems
        .filter((it) => it.exists !== false)
        .map((it) => it.path);
      if (validStaged.length > 0) {
        await enqueueBatch({
          media_paths: validStaged,
          steps: selectedSteps,
          engine_key: effectiveEngine,
          target_lang: targetLang,
          export_format: exportFormat,
          export_track: exportTrack,
          output_mode: outputMode,
          start_paused: false,
        });
        clearStagedBatchItems();
      }
      if (batchState.paused) {
        await resumeBatch();
      }
      toast('批量队列已开始');
    } catch (err) {
      toast(`启动失败：${(err as Error).message}`, 'error');
    }
  }

  async function onPauseQueue() {
    try {
      await pauseBatch();
      toast('已暂停批量队列');
    } catch (err) {
      toast(`暂停失败：${(err as Error).message}`, 'error');
    }
  }

  async function onRetryFailedAll() {
    const shouldPause = batchState.counts.running === 0;
    try {
      await retryFailedBatch(shouldPause);
      toast(shouldPause ? '已放回待处理队列，确认配置后点击开始' : '已重排全部失败任务');
    } catch (err) {
      toast(`操作失败：${(err as Error).message}`, 'error');
    }
  }

  async function onClearFailed() {
    try {
      await clearFailedBatch();
    } catch (err) {
      toast(`清空失败：${(err as Error).message}`, 'error');
    }
  }

  async function onClearFinished() {
    try {
      await clearFinishedBatch();
    } catch (err) {
      toast(`清空失败：${(err as Error).message}`, 'error');
    }
  }

  async function onApplyConfigToPending() {
    try {
      await applyBatchConfigToPending({
        steps: selectedSteps,
        engine_key: effectiveEngine,
        target_lang: targetLang,
        export_format: exportFormat,
        export_track: exportTrack,
        output_mode: outputMode,
      });
      toast(`已应用配置到 ${pendingEditableCount} 个待处理任务`);
    } catch (err) {
      toast(`应用配置失败：${(err as Error).message}`, 'error');
    }
  }

  async function onMoveQueuedItem(itemId: string, delta: number) {
    const nonRunning = batchState.items.filter((it) => it.status !== 'running');
    const queuedIndices = nonRunning
      .map((it, i) => (it.status === 'queued' ? i : -1))
      .filter((i) => i >= 0);
    const posInQueued = queuedIndices.findIndex((i) => nonRunning[i].id === itemId);
    const nextPos = posInQueued + delta;
    if (posInQueued < 0 || nextPos < 0 || nextPos >= queuedIndices.length) return;
    const ids = nonRunning.map((it) => it.id);
    const a = queuedIndices[posInQueued];
    const b = queuedIndices[nextPos];
    [ids[a], ids[b]] = [ids[b], ids[a]];
    try {
      await reorderBatch(ids);
    } catch (err) {
      toast(`调序失败：${(err as Error).message}`, 'error');
    }
  }

  async function onRetryItem(itemId: string) {
    const shouldPause = batchState.counts.running === 0;
    try {
      await retryBatchItem(itemId, shouldPause);
      toast(shouldPause ? '已放回待处理队列，确认配置后点击开始' : '已重新加入队列');
    } catch (err) {
      toast(`重试失败：${(err as Error).message}`, 'error');
    }
  }

  async function onRemoveItem(itemId: string) {
    try {
      await removeBatchItem(itemId);
    } catch (err) {
      toast(`移除失败：${(err as Error).message}`, 'error');
    }
  }

  async function onOpenInReview(mediaPath: string) {
    closeBatchModal();
    await openMedia(mediaPath);
  }
</script>

{#if batchState.drawerOpen}
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class="bq-backdrop"
    use:portal
    role="presentation"
    onpointerdown={onBackdropPointerDown}
    onclick={onBackdropClick}
  >
    <section
      class="bq-window"
      style:left="{rect.x}px"
      style:top="{rect.y}px"
      style:width="{rect.width}px"
      style:height="{rect.height}px"
      role="dialog"
      aria-modal="true"
      aria-label="批量处理队列"
      data-testid="batch-queue-modal"
    >
      <!-- 顶部标题栏：支持拖拽移动与双击复位 -->
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <header class="bq-header" onpointerdown={startDrag} ondblclick={resetRect}>
        <div class="bq-title-group">
          <Icon name="list" size={15} />
          <h2 class="bq-title">批量队列</h2>
          <Badge tone={batchState.paused ? 'warn' : batchState.counts.running > 0 ? 'info' : 'neutral'}>
            {batchState.counts.done}/{batchState.counts.total}
          </Badge>
          {#if totalCount > 0}
            <span class="bq-summary">
              共 {totalCount} 项{#if totalDurationSec > 0} · {formatDurationTotal(totalDurationSec)}{/if}
            </span>
          {/if}
        </div>
        <div class="bq-header-actions">
          <MacButton
            variant="secondary"
            size="sm"
            disabled={batchState.probing}
            onclick={onAddFiles}
            title="选择一个或多个音视频文件加入待处理列表"
          >
            <Icon name="plus" size={12} />
            添加文件
          </MacButton>
          <IconButton
            size="sm"
            label="关闭批量队列"
            title="关闭 (Esc)"
            onclick={closeBatchModal}
          >
            <Icon name="close" size={12} />
          </IconButton>
        </div>
      </header>

      <!-- 主体双栏 -->
      <div class="bq-body">
        <!-- 左栏：任务清单主区 -->
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <div
          class="bq-list-pane"
          class:drop-hover={dropHover}
          ondragover={onListDragOver}
          ondragleave={onListDragLeave}
          ondrop={onListDrop}
        >
          {#if batchState.stagedItems.length === 0 && batchState.items.length === 0}
            <div class="bq-empty-wrap">
              <EmptyState
                icon="list"
                size="panel"
                title="队列为空"
                text="点击右上角添加文件，或直接将多个音视频拖入此处"
              >
                {#snippet actions()}
                  <MacButton variant="primary" size="sm" onclick={onAddFiles}>
                    <Icon name="plus" size={12} />
                    选择文件
                  </MacButton>
                {/snippet}
              </EmptyState>
            </div>
          {:else}
            <div class="bq-scroll">
              {#if batchState.stagedItems.length > 0}
                <div class="bq-section-head">
                  <span>待入队（{batchState.stagedItems.length}）</span>
                  <MacButton variant="secondary" size="sm" onclick={clearStagedBatchItems}>
                    清空待入队
                  </MacButton>
                </div>
                <div class="bq-rows">
                  {#each batchState.stagedItems as staged, idx (staged.path)}
                    {@const meta = formatItemMeta(staged.duration ?? 0, staged.size ?? 0)}
                    <div class="bq-row staged" class:missing={!staged.exists}>
                      <span class="bq-idx">{idx + 1}</span>
                      <div class="bq-row-main">
                        <div class="bq-row-top">
                          <span class="bq-name" title={staged.path}>{staged.title}</span>
                          {#if !staged.exists}
                            <Badge tone="bad" title={staged.error || '文件不可读'}>不可用</Badge>
                          {:else}
                            <Badge tone="neutral">待开始</Badge>
                          {/if}
                        </div>
                        <div class="bq-row-meta">
                          {#if meta}<span>{meta}</span>{/if}
                          <span class="bq-steps-line">
                            {selectedSteps.map((s) => stepLabel(s)).join(' → ')}
                          </span>
                        </div>
                        {#if !staged.exists && staged.error}
                          <div class="bq-error">{staged.error}</div>
                        {/if}
                      </div>
                      <div class="bq-row-ops">
                        <IconButton
                          size="sm"
                          label="上移"
                          title="上移"
                          disabled={idx === 0}
                          onclick={() => moveStagedBatchPath(idx, -1)}
                        >
                          <Icon name="chevron-up" size={12} />
                        </IconButton>
                        <IconButton
                          size="sm"
                          label="下移"
                          title="下移"
                          disabled={idx === batchState.stagedItems.length - 1}
                          onclick={() => moveStagedBatchPath(idx, 1)}
                        >
                          <Icon name="chevron-down" size={12} />
                        </IconButton>
                        <IconButton
                          size="sm"
                          label="移除"
                          title="移除"
                          onclick={() => removeStagedBatchPath(staged.path)}
                        >
                          <Icon name="trash" size={12} />
                        </IconButton>
                      </div>
                    </div>
                  {/each}
                </div>
              {/if}

              {#if batchState.items.length > 0}
                <div class="bq-section-head">
                  <span>处理队列（{batchState.items.length}）</span>
                </div>
                <div class="bq-rows">
                  {#each batchState.items as item, idx (item.id)}
                    {@const meta = formatItemMeta(item.duration ?? 0, item.size ?? 0)}
                    {@const isRunning = item.status === 'running'}
                    {@const engLabel = engineLabel(item.engine_key ?? '')}
                    {@const queuedIdx = queuedItemIds.indexOf(item.id)}
                    <div class="bq-row" class:running={isRunning} class:failed={item.status === 'failed'}>
                      <span class="bq-idx">{idx + 1}</span>
                      <div class="bq-row-main">
                        <div class="bq-row-top">
                          <span class="bq-name" title={item.media_path}>{item.title}</span>
                          <Badge tone={statusTone(item.status)}>
                            {statusText(item.status, item.current_step ?? '')}
                          </Badge>
                        </div>
                        <div class="bq-row-meta">
                          {#if meta}<span>{meta}</span>{/if}
                          {#if engLabel}<span>{engLabel}</span>{/if}
                          <span class="bq-steps-line">
                            {item.steps.map((s) => stepLabel(s)).join(' → ')}
                          </span>
                          {#if item.steps.includes('export')}
                            <span>{(item.export_format || 'srt').toUpperCase()}</span>
                          {/if}
                        </div>
                        {#if isRunning || ((item.percent ?? 0) > 0 && item.status !== 'done')}
                          <div class="bq-progress-track">
                            <div class="bq-progress-fill" style:width="{item.percent ?? 0}%"></div>
                          </div>
                        {/if}
                        {#if item.error}
                          <div class="bq-error" title={item.error}>{item.error}</div>
                        {/if}
                      </div>
                      <div class="bq-row-ops">
                        {#if item.status === 'done'}
                          <MacButton
                            variant="secondary"
                            size="sm"
                            onclick={() => void onOpenInReview(item.media_path)}
                            title="在核对台打开此片"
                          >
                            去核对台
                          </MacButton>
                          {#if item.output_path}
                            {@const outPath = item.output_path}
                            <MacButton
                              variant="secondary"
                              size="sm"
                              onclick={() => void window.kikusub.revealInFinder(outPath)}
                              title="在访达中显示导出字幕"
                            >
                              访达显示
                            </MacButton>
                          {/if}
                        {:else if item.status === 'failed'}
                          <MacButton
                            variant="secondary"
                            size="sm"
                            disabled={batchState.busy}
                            onclick={() => void onRetryItem(item.id)}
                          >
                            重试
                          </MacButton>
                        {/if}
                        {#if item.status === 'queued'}
                          <IconButton
                            size="sm"
                            label="上移"
                            title="上移"
                            disabled={batchState.busy || queuedIdx <= 0}
                            onclick={() => void onMoveQueuedItem(item.id, -1)}
                          >
                            <Icon name="chevron-up" size={12} />
                          </IconButton>
                          <IconButton
                            size="sm"
                            label="下移"
                            title="下移"
                            disabled={batchState.busy || queuedIdx < 0 || queuedIdx >= queuedItemIds.length - 1}
                            onclick={() => void onMoveQueuedItem(item.id, 1)}
                          >
                            <Icon name="chevron-down" size={12} />
                          </IconButton>
                        {/if}
                        {#if !isRunning}
                          <IconButton
                            size="sm"
                            label="移除任务"
                            title="移除"
                            disabled={batchState.busy}
                            onclick={() => void onRemoveItem(item.id)}
                          >
                            <Icon name="trash" size={12} />
                          </IconButton>
                        {/if}
                      </div>
                    </div>
                  {/each}
                </div>
              {/if}
            </div>
          {/if}
        </div>

        <!-- 右栏：预转写与高级自动化配置 -->
        <aside class="bq-config-pane" aria-label="流水线配置">
          <div class="bq-cfg-group">
            <div class="bq-cfg-label">转写引擎</div>
            <SelectControl
              value={effectiveEngine}
              options={engineOptions}
              size="md"
              ariaLabel="转写引擎"
              onchange={(e) => (selectedEngine = e.currentTarget.value)}
            />
            <p class="bq-hint">
              默认仅执行本地转写并存入各自工作区，完成后可随时进核对台逐片精校，不调用外部 AI。
            </p>
          </div>

          <details class="bq-advanced" bind:open={advancedOpen}>
            <summary class="bq-advanced-summary">
              <span>高级自动化（AI 润色 / 翻译 / 导出）</span>
              {#if extraStepCount > 0}
                <Badge tone="info">已启 {extraStepCount} 项</Badge>
              {/if}
            </summary>
            <div class="bq-advanced-body">
              <div class="bq-checks">
                <label class="bq-check-row">
                  <CheckBox bind:checked={stepPolish} size="sm" />
                  <span>AI 润色</span>
                </label>
                <label class="bq-check-row">
                  <CheckBox bind:checked={stepTranslate} size="sm" />
                  <span>AI 翻译</span>
                </label>
                <label class="bq-check-row">
                  <CheckBox bind:checked={stepExport} size="sm" />
                  <span>自动导出字幕</span>
                </label>
              </div>

              {#if stepTranslate}
                <div class="bq-cfg-group">
                  <div class="bq-cfg-label">目标语种</div>
                  <SelectControl
                    bind:value={targetLang}
                    options={LANG_OPTIONS}
                    size="md"
                    ariaLabel="目标语种"
                  />
                </div>
              {/if}

              {#if stepExport}
                <div class="bq-cfg-group">
                  <div class="bq-cfg-label">导出格式</div>
                  <SegmentedControl
                    options={FORMAT_OPTIONS}
                    bind:value={exportFormat}
                    size="sm"
                    block
                  />
                </div>

                <div class="bq-cfg-group">
                  <div class="bq-cfg-label">导出轨道</div>
                  <SegmentedControl
                    options={TRACK_OPTIONS}
                    bind:value={exportTrack}
                    size="sm"
                    block
                  />
                </div>

                <div class="bq-cfg-group">
                  <div class="bq-cfg-label">输出位置</div>
                  <SegmentedControl
                    options={OUTPUT_MODE_OPTIONS}
                    bind:value={outputMode}
                    size="sm"
                    block
                  />
                </div>
              {/if}
            </div>
          </details>

          {#if hasAiSelected}
            <div class="bq-ai-warn" role="note">
              已启用 AI 步骤：开始队列后将按序调用已配置的 AI API 并产生对应费用。
            </div>
          {/if}

          {#if pendingEditableCount > 0}
            <div class="bq-apply-bar">
              <MacButton
                variant="secondary"
                size="sm"
                class="bq-apply-btn"
                disabled={batchState.busy}
                onclick={onApplyConfigToPending}
              >
                应用当前配置到已有 {pendingEditableCount} 项
              </MacButton>
            </div>
          {/if}
        </aside>
      </div>

      <!-- 底部动作栏 -->
      <footer class="bq-footer">
        <div class="bq-footer-left">
          {#if batchState.counts.failed > 0}
            <MacButton
              variant="secondary"
              size="sm"
              disabled={batchState.busy}
              onclick={onRetryFailedAll}
            >
              重试全部失败
            </MacButton>
            <MacButton
              variant="secondary"
              size="sm"
              disabled={batchState.busy}
              onclick={onClearFailed}
            >
              清空失败
            </MacButton>
          {/if}
          {#if batchState.counts.done > 0}
            <MacButton
              variant="secondary"
              size="sm"
              disabled={batchState.busy}
              onclick={onClearFinished}
            >
              清空已完成
            </MacButton>
          {/if}
        </div>
        <div class="bq-footer-right">
          {#if isPausing}
            <MacButton variant="secondary" size="sm" disabled>
              暂停中…
            </MacButton>
          {:else if hasActiveQueue}
            <MacButton
              variant="secondary"
              size="sm"
              disabled={batchState.busy}
              onclick={onPauseQueue}
            >
              <Icon name="pause" size={12} />
              暂停
            </MacButton>
          {:else}
            <MacButton
              variant="primary"
              size="sm"
              disabled={batchState.busy || !canStartQueue}
              onclick={onStartQueue}
            >
              <Icon name="play" size={12} />
              {startButtonLabel}
            </MacButton>
          {/if}
        </div>
      </footer>

      <!-- 边角缩放热区 -->
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div class="bq-resize-e" onpointerdown={(e) => startResize('e', e)}></div>
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div class="bq-resize-s" onpointerdown={(e) => startResize('s', e)}></div>
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div
        class="bq-resize-se"
        title="拖拽调整弹窗大小"
        onpointerdown={(e) => startResize('se', e)}
      ></div>
    </section>
  </div>
{/if}

<style>
  .bq-backdrop {
    position: fixed;
    inset: 0;
    z-index: 215;
    background: var(--scrim);
  }

  .bq-window {
    position: absolute;
    display: flex;
    flex-direction: column;
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
  }

  .bq-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 1px solid var(--line);
    background: var(--surface);
    cursor: grab;
    user-select: none;
    flex-shrink: 0;
  }
  .bq-header:active {
    cursor: grabbing;
  }

  .bq-title-group {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .bq-title {
    margin: 0;
    font-size: var(--fs-md);
    font-weight: 600;
    color: var(--ink);
  }
  .bq-summary {
    font-size: var(--fs-xs);
    color: var(--ink-3);
    white-space: nowrap;
  }

  .bq-header-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-shrink: 0;
  }

  .bq-body {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) 280px;
  }

  .bq-list-pane {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    border-right: 1px solid var(--line);
    background: var(--bg);
    transition: background var(--dur-fast) var(--ease);
  }
  .bq-list-pane.drop-hover {
    background: color-mix(in oklab, var(--accent) 8%, var(--bg));
  }

  .bq-empty-wrap {
    flex: 1;
    display: grid;
    place-items: center;
    padding: var(--sp-6);
  }

  .bq-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }

  .bq-section-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-3);
  }

  .bq-rows {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }

  .bq-row {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--surface);
  }
  .bq-row.running {
    border-color: var(--accent);
  }
  .bq-row.failed,
  .bq-row.missing {
    border-color: color-mix(in oklab, var(--bad) 45%, var(--line));
  }

  .bq-idx {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    color: var(--ink-3);
    min-width: 18px;
    padding-top: 2px;
  }

  .bq-row-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }

  .bq-row-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }

  .bq-name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink);
  }

  .bq-row-meta {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    font-size: var(--fs-xs);
    color: var(--ink-3);
    font-family: var(--font-mono);
  }
  .bq-steps-line {
    font-family: var(--font-sans);
  }

  .bq-progress-track {
    height: 3px;
    border-radius: 99px;
    background: var(--well);
    overflow: hidden;
  }
  .bq-progress-fill {
    height: 100%;
    background: var(--accent);
    transition: width 160ms ease;
  }

  .bq-error {
    font-size: var(--fs-xs);
    color: var(--bad);
    word-break: break-word;
  }

  .bq-row-ops {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-shrink: 0;
  }

  .bq-config-pane {
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    background: var(--surface);
  }

  .bq-cfg-group {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .bq-cfg-label {
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-2);
  }

  .bq-checks {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .bq-check-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
    color: var(--ink);
    cursor: pointer;
  }

  .bq-hint {
    margin: 0;
    font-size: var(--fs-xs);
    line-height: 1.5;
    color: var(--ink-3);
  }

  .bq-advanced {
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--canvas);
    padding: var(--sp-2);
  }

  .bq-advanced-summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-2);
    cursor: pointer;
    user-select: none;
    list-style: none;
  }
  .bq-advanced-summary::-webkit-details-marker {
    display: none;
  }

  .bq-advanced-body {
    margin-top: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 1px solid var(--line-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }

  .bq-ai-warn {
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-xs);
    line-height: 1.45;
  }

  .bq-apply-bar {
    margin-top: auto;
    padding-top: var(--sp-2);
  }
  .bq-apply-bar :global(.bq-apply-btn) {
    width: 100%;
    justify-content: center;
  }

  .bq-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border-top: 1px solid var(--line);
    background: var(--surface);
    flex-shrink: 0;
  }

  .bq-footer-left,
  .bq-footer-right {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }

  .bq-resize-e {
    position: absolute;
    top: 44px;
    right: 0;
    bottom: 12px;
    width: 6px;
    cursor: ew-resize;
    z-index: 2;
  }
  .bq-resize-s {
    position: absolute;
    left: 12px;
    right: 12px;
    bottom: 0;
    height: 6px;
    cursor: ns-resize;
    z-index: 2;
  }
  .bq-resize-se {
    position: absolute;
    right: 0;
    bottom: 0;
    width: 14px;
    height: 14px;
    cursor: nwse-resize;
    z-index: 3;
    background: linear-gradient(
      135deg,
      transparent 50%,
      color-mix(in oklab, var(--ink-3) 38%, transparent) 50%,
      color-mix(in oklab, var(--ink-3) 38%, transparent) 62%,
      transparent 62%,
      transparent 75%,
      color-mix(in oklab, var(--ink-3) 38%, transparent) 75%
    );
  }
</style>
