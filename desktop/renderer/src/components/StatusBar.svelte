<script lang="ts">
  /**
   * 底栏：24px，只读状态 + 轻量可展开 Agent 进度胶囊。
   *
   * 设计约束（DESIGN.md / HIG `windows.md › Desktop (macOS)`）：底栏不放关键破坏动作。
   * 这里呈现「引擎是否就绪 / 这份稿有多大 / 这一屏的静态规格 / Agent 实时进度胶囊 /
   * 草稿时间 / 质检计数」；点击 Agent 胶囊可展开/收起可折叠监视抽屉。
   */
  import Icon from './Icon.svelte';
  import DraftDock from './DraftDock.svelte';
  import { Badge } from './ui';
  import { app, exporter, openMedia, qa, setView, toggleQaPanel } from '../lib/store.svelte';
  import { backgroundJobs } from '../lib/backgroundJobs.svelte';
  import { telemetryOf } from '../lib/exportProgress';
  import { etaChipText, percentText } from '../lib/exportTelemetryText';
  import { garble } from '../lib/garble.svelte';
  import { handoff } from '../lib/handoff.svelte';
  import { glossary } from '../lib/glossary.svelte';
  import { summarizeQaState } from '../lib/qaSummary';
  import { qaView } from '../lib/qaView.svelte';
  import { dismissedSetFor, mediaDismissKey } from '../lib/timelineQaDismiss.svelte';
  import {
    effectiveTimelineEntries,
    isQaButtonActive,
    jobActionTitle,
    jobTargetView,
  } from '../lib/workspaceSyncHelpers';
  import {
    agentTaskLabel,
    flushDeferredSync,
    formatDurationShort,
    isAgentTaskRunning,
    toggleAgentDrawer,
    workspaceSync,
  } from '../lib/workspaceSync.svelte';
  import { batchState, toggleBatchModal } from '../lib/batchStore.svelte';
  import {
    hasVisibleUpdate,
    openReleasePage,
    scheduleBackgroundUpdateCheck,
    updateState,
  } from '../lib/updateState.svelte';

  let { engine = '' }: { engine?: string } = $props();

  $effect(() => {
    scheduleBackgroundUpdateCheck();
  });

  const chars = $derived(app.cues.reduce((n, c) => n + c.text.length, 0));
  // 必须跟随标题栏当前选中的引擎：用户切到 Qwen 后这里仍显示 Anime Whisper
  // 会被当成「引擎没切成功」。
  const engineLabel = $derived.by(() => {
    const key = engine || app.engine;
    const found = (app.config?.engines ?? []).find((e) => e.key === key);
    return found?.label ?? (key || '—');
  });
  const activeTrack = $derived(app.translations[app.trackLang]);
  const activeTranslationTexts = $derived(
    activeTrack && activeTrack.texts.length === app.cues.length ? activeTrack.texts : undefined,
  );
  const qaSummary = $derived(
    summarizeQaState({
      qaPayload: qa.payload,
      reviewSourceKind: app.reviewSource?.kind,
      handoffPending: handoff.pending,
      garbleErrorCount: garble.errors.length,
      cues: app.cues,
      videoFps: app.media?.video_fps,
      translations: activeTranslationTexts,
      targetLang: app.trackLang,
      timelinePreset: qaView.timelinePreset,
      glossaryEntities: glossary.entries,
      dismissedTimelineIds: dismissedSetFor(mediaDismissKey(app.media)),
    }),
  );
  const qaActive = $derived(
    isQaButtonActive({
      floating: qa.floating,
      open: qa.open,
      inspectorOpen: app.inspectorOpen,
      inspectorTab: app.inspectorTab,
      view: app.view,
    }),
  );
  const qaDisabled = $derived(!app.connected || !app.media);
  /**
   * 底栏**不再显示视频规格**（2026-12 前端优化 · G2 · 决策 #1）。
   *
   * 旧代码这里有 `1920×1080 · H264 · 29.970 fps`，而顶栏片名旁边还有一份，
   * 导出页还有三份 —— 同一件事在同屏出现 3–5 遍。现在规格只在**顶栏片名的
   * 悬停气泡**里读一次（`lib/mediaSpec.ts` 的 `mediaSpecLine`）。
   *
   * 底栏是全站唯一的**常驻读数位**，留的是全片读数：条数与字数。
   */

  const agentRunning = $derived(isAgentTaskRunning());
  const activeBatch = $derived(
    workspaceSync.activeLocalBatch &&
      (workspaceSync.activeLocalBatch.status === 'running' ||
        workspaceSync.activeLocalBatch.status === 'cancelling')
      ? workspaceSync.activeLocalBatch
      : null,
  );
  const activeTask = $derived(activeBatch ?? (agentRunning ? workspaceSync.activeJob : null));
  const showAgentCapsule = $derived(app.connected);
  const agentIdle = $derived(
    !agentRunning &&
      !activeTask &&
      workspaceSync.otherProjectsActivityCount === 0 &&
      effectiveTimelineEntries(workspaceSync.timeline).length === 0 &&
      !workspaceSync.activeScope,
  );

  const capsuleText = $derived.by(() => {
    const scopePrefix = workspaceSync.activeScope?.label
      ? `[${workspaceSync.activeScope.label}] `
      : '';
    if (activeTask) {
      const name = agentTaskLabel(activeTask.kind);
      const batchPart =
        activeBatch && activeBatch.total_batches && activeBatch.total_batches > 0
          ? ` ${activeBatch.done_batches ?? 0}/${activeBatch.total_batches} 批`
          : '';
      const pctPart = ` · ${activeTask.percent}%`;
      const eta = formatDurationShort(activeTask.eta_s);
      const etaPart = eta ? ` · 剩 ~${eta}` : '';
      return `${scopePrefix}${name}${batchPart}${pctPart}${etaPart}`;
    }
    if (workspaceSync.otherProjectsActivityCount > 0) {
      return `Agent · 其他工程 +${workspaceSync.otherProjectsActivityCount}`;
    }
    const effective = effectiveTimelineEntries(workspaceSync.timeline);
    const count = effective.length;
    if (count > 1) {
      const scopeSuffix = workspaceSync.activeScope?.label
        ? ` · ${workspaceSync.activeScope.label}`
        : '';
      return `Agent：已完成 ${count} 项操作${scopeSuffix}`;
    }
    if (count === 1) {
      return `Agent：${effective[0].label}`;
    }
    if (workspaceSync.activeScope?.label) {
      return `Agent：锁定 ${workspaceSync.activeScope.label}`;
    }
    return 'Agent';
  });

  const capsuleTitle = $derived.by(() => {
    if (activeTask) {
      return `${activeTask.stage || capsuleText}（点击展开 Agent 监视抽屉）`;
    }
    if (workspaceSync.otherProjectsActivityCount > 0) {
      return `其他工程有 ${workspaceSync.otherProjectsActivityCount} 条新 Agent 动态（点击查看全部工程）`;
    }
    if (workspaceSync.activity) {
      return `最近操作：${workspaceSync.activity.label}（点击展开 Agent 监视抽屉）`;
    }
    return '打开 Agent 动态（当前工程 / 全部工程）';
  });

  const showSeparateJobBadge = $derived(
    (app.job?.status === 'running' || app.job?.status === 'paused') &&
      (!activeTask || activeTask.id !== app.job.id) &&
      !(app.job.kind === 'export' && app.view === 'export'),
  );
</script>

<footer class="statusbar">
  <span class="st-item">
    <i class="dot" class:off={!app.connected}></i>
    <b>{app.config?.device?.toUpperCase() ?? '—'}</b>
    {app.connected ? '就绪' : '未连接'}
  </span>
  <span class="st-item">{engineLabel}</span>
  {#if app.media}
    <span class="st-item"><b>{app.cues.length}</b> 条 · <b>{chars}</b> 字</span>
  {/if}

  <span class="grow"></span>

  {#if hasVisibleUpdate()}
    <button
      class="st-action"
      data-testid="update-available-capsule"
      onclick={() => void openReleasePage()}
      title="前往下载新版本"
    >
      新版本 v{updateState.latestVersion}
    </button>
  {/if}
  {#if app.connected && app.media && workspaceSync.sensitive}
    <Badge
      tone="warn"
      title="当前影片已开启敏感隔离（按片记忆）：CLI 输出自动脱敏、禁止外泄帧图与远端 AI"
    >
      敏感隔离
    </Badge>
  {/if}
  {#if workspaceSync.deferredRefresh}
    <button
      class="st-action warn"
      onclick={() => void flushDeferredSync()}
      title="外部修改了工作区，为避免覆盖你正在输入的内容已暂缓刷新；点击立即同步"
    >
      外部已更新 · 刷新
    </button>
  {/if}
  {#if batchState.counts.total > 0}
    {@const batchRunning = batchState.counts.running > 0}
    {@const batchDone = batchState.counts.done}
    {@const batchTotal = batchState.counts.total}
    <button
      class="st-action activity"
      class:running={batchRunning}
      class:open={batchState.drawerOpen}
      onclick={() => toggleBatchModal()}
      aria-expanded={batchState.drawerOpen}
      data-testid="batch-status-capsule"
      title="展开批量队列"
    >
      <i class="act-dot" class:live={batchRunning} aria-hidden="true"></i>
      <span class="act-text">
        {batchState.paused && batchRunning
          ? '批量暂停中'
          : batchState.paused
            ? '批量已暂停'
            : batchRunning
              ? '批量处理中'
              : '批量队列'} · {batchDone}/{batchTotal}
      </span>
    </button>
  {/if}
  {#if showAgentCapsule}
    <button
      class="st-action activity"
      class:running={agentRunning}
      class:idle={agentIdle}
      class:open={workspaceSync.drawerOpen}
      onclick={() => toggleAgentDrawer()}
      aria-expanded={workspaceSync.drawerOpen}
      data-testid="agent-status-capsule"
      title={capsuleTitle}
    >
      <i class="act-dot" class:live={agentRunning} class:idle={agentIdle} aria-hidden="true"></i>
      <span class="act-text">{capsuleText}</span>
      {#if activeTask}
        <span
          class="act-progress"
          style:width={`${Math.max(4, Math.min(100, activeTask.percent))}%`}
          aria-hidden="true"
        ></span>
      {/if}
    </button>
  {/if}

  {#if backgroundJobs.items.length > 0}
    {@const bgJob = backgroundJobs.items[0]}
    {@const bgTitle = backgroundJobs.items
      .map((it) => `后台工程「${it.media_name || it.project_id}」正在${agentTaskLabel(it.kind)}（${it.slot === 'io' ? 'I/O' : '计算'} · ${Math.round(it.percent)}%）`)
      .join('\n')}
    <button
      class="st-action activity running"
      data-testid="background-job-capsule"
      title={`${bgTitle}\n点击切回主后台工程`}
      onclick={() => { if (bgJob.media_path) void openMedia(bgJob.media_path); }}
    >
      <i class="act-dot live" aria-hidden="true"></i>
      <span class="act-text">
        后台：{bgJob.media_name || bgJob.project_id} · {Math.round(bgJob.percent)}%{backgroundJobs.items.length > 1 ? ` · +${backgroundJobs.items.length - 1}` : ''}
      </span>
      <span
        class="act-progress"
        style:width={`${Math.max(4, Math.min(100, bgJob.percent))}%`}
        aria-hidden="true"
      ></span>
    </button>
  {/if}
  {#if showSeparateJobBadge && app.job}
    <!--
      长任务胶囊（2026-12-13 E1）：导出时显示「小数百分比 · 剩余时间」并可点回对应工作页。
      切去核对台/翻译页以后，用户不用猜还剩多久——底栏就是常驻读数位。
    -->
    {@const jobTelemetry = app.job.kind === 'export' ? telemetryOf(exporter) : null}
    {@const jobPercent = jobTelemetry?.percentFloat || app.job.percent || 0}
    {@const jobEta = etaChipText(app.job.kind === 'export' ? exporter.run.etaS : (app.job.eta_s ?? null))}
    {@const jobKind = app.job.kind}
    <button
      class="st-action job"
      class:live={app.job.status === 'running' || app.job.status === 'paused'}
      title={jobActionTitle(jobKind, app.job.stage)}
      data-testid="export-job-capsule"
      onclick={() => setView(jobTargetView(jobKind))}
    >
      <i class="act-dot" class:live={app.job.status === 'running'} aria-hidden="true"></i>
      <span class="act-text">
        {jobKind === 'proxy' ? '压制代理' : jobKind === 'export' ? '导出成片' : '转写'}
        {percentText(jobPercent)}
        {#if jobEta}<span class="job-eta">{jobEta}</span>{/if}
      </span>
      <span
        class="act-progress"
        style:width={`${Math.max(3, Math.min(100, jobPercent))}%`}
        aria-hidden="true"
      ></span>
    </button>
  {/if}

  {#if app.connected && app.media && app.cues.length > 0}
    <DraftDock />
    <span class="sb-sep" aria-hidden="true"></span>
  {/if}
  <button
    class="qa"
    class:on={qaActive}
    disabled={qaDisabled}
    onclick={() => toggleQaPanel()}
    title={qaDisabled ? '导入媒体后可查看质检待核' : qaSummary.title}
  >
    <Icon name="search" size={11} />
    质检
    {#if qaSummary.totalBadge}
      <b class="count">{qaSummary.totalBadge}</b>
    {/if}
  </button>
</footer>

<style>
  .statusbar {
    height: var(--statusbar-h);
    line-height: 16px;
    flex: 0 0 var(--statusbar-h);
    box-shadow: inset 0 1px 0 var(--line);
    background: var(--bg-status);
    backdrop-filter: saturate(180%) blur(20px);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0 var(--sp-3);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
  }
  /* 底栏读数项。**不再叫 .sb-item**（2026-11-25 Step 4.3）：那个类名属于侧栏导航，
     两处同名会让 `document.querySelectorAll('.sb-item')` 把底栏读数一起数进去
     （设置页布局回归按「侧栏最后一项」找入口，于是一直点到「Anime Whisper」）。 */
  .st-item {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .statusbar .dot {
    margin-right: 0;
  }
  b {
    color: var(--ink-2);
    font-weight: 500;
  }
  .grow {
    flex: 1;
  }
  .sb-sep {
    width: 1px;
    height: 11px;
    flex: 0 0 1px;
    background: var(--line);
  }
  .st-action {
    position: relative;
    overflow: hidden;
    appearance: none;
    border: 1px solid transparent;
    background: transparent;
    font: inherit;
    font-size: 11px;
    height: 18px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    display: inline-flex;
    align-items: center;
    gap: 5px;
    max-width: 360px;
    cursor: pointer;
  }
  .st-action.warn {
    background: var(--warn-soft);
    color: var(--warn);
    border-color: color-mix(in srgb, var(--warn) 32%, transparent);
  }
  .st-action.warn:hover {
    filter: brightness(0.96);
  }
  .st-action.activity {
    background: var(--accent-soft);
    color: var(--accent-text);
    border-color: var(--accent-line);
  }
  .st-action.activity:hover,
  .st-action.activity.open {
    background: color-mix(in srgb, var(--accent-ui) 16%, transparent);
  }
  .st-action.activity.idle {
    background: transparent;
    border-color: var(--line);
    color: var(--ink-3);
  }
  .st-action.activity.idle:hover,
  .st-action.activity.idle.open {
    background: var(--fill);
    color: var(--ink-2);
  }
  .act-dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 5px;
  }
  .act-dot.idle {
    background: var(--ink-3);
    opacity: 0.55;
  }
  .act-dot.live {
    box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 28%, transparent);
  }
  .act-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .act-undo {
    color: var(--ink-3);
    font-size: var(--fs-label);
    flex: 0 0 auto;
  }
  .act-progress {
    position: absolute;
    left: 0;
    bottom: 0;
    height: 2px;
    background: var(--accent);
    transition: width 240ms var(--ease);
    pointer-events: none;
  }
  /* 长任务胶囊：与 Agent 胶囊同款，但底边细条代表这次任务的百分比。 */
  .st-action.job {
    position: relative;
    overflow: hidden;
  }
  .job-eta {
    margin-left: var(--sp-1);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .qa {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-label);
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    color: var(--ink-2);
    padding: 2px 6px;
    border-radius: var(--rad-xs);
    height: 18px;
  }
  .qa:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .qa.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .qa:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .qa:disabled:hover {
    background: transparent;
    color: var(--ink-3);
  }
  .count {
    min-width: 15px;
    height: 15px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-pill);
    background: var(--accent);
    color: var(--on-accent);
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    display: grid;
    place-items: center;
  }
</style>
