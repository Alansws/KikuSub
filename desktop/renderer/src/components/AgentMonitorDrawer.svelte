<script lang="ts">
  /**
   * Agent 实时可见性驾驶舱（Phase 4 · Step 4.3）：
   *
   * 悬浮于底栏上方右侧的可折叠监视抽屉：
   * - 展示锁定作用域、安全模式徽标、5 阶段流水线指示器；
   * - 运行中展示任务进度条、批/段范围、吞吐速率、ETA、累计计数与二次确认安全中断；
   * - 下方为最新置顶的实时操作时间线（零台词正文），带焦点信息可点击跳转核对台；
   * - 底部提供「打开质检」、「人耳交接」与按需显示的「打开本地模型回放页」快捷入口。
   *
   * 全部视觉严格走 app.css 设计令牌，不写主题分支、不主动抢焦点。
   */
  import Icon from './Icon.svelte';
  import { MacButton, SegmentedControl } from './ui';
  import type { ActiveJobTelemetry, AgentCategory, AgentTimelineEntry } from '../lib/api';
  import { backgroundJobs } from '../lib/backgroundJobs.svelte';
  import { handoff, openHandoffPanel, refreshHandoff } from '../lib/handoff.svelte';
  import { getActiveProjectId } from '../lib/projectApi';
  import { openQaPanel } from '../lib/qaView.svelte';
  import { app, openMedia } from '../lib/store.svelte';
  import {
    effectiveTimelineEntries,
    hasActivePipelineStage,
    isLocalModelTimelineEntry,
    normalizePipelineStage,
    stageForRunningTask,
  } from '../lib/workspaceSyncHelpers';
  import {
    agentTaskLabel,
    cancelActiveAgentTask,
    focusTimelineEntry,
    formatDurationShort,
    isAgentTaskRunning,
    openLatestTraceHtml,
    setAgentDrawerScope,
    toggleAgentDrawer,
    workspaceSync,
  } from '../lib/workspaceSync.svelte';

  const PIPELINE_STAGES = [
    { key: 'transcribe', label: '转写' },
    { key: 'review', label: '精校' },
    { key: 'translate', label: '翻译' },
    { key: 'qa', label: '质检' },
    { key: 'export', label: '导出' },
  ] as const;

  let confirmCancelId = $state('');

  const running = $derived(isAgentTaskRunning());
  const activeBatch = $derived(
    workspaceSync.activeLocalBatch &&
      (workspaceSync.activeLocalBatch.status === 'running' ||
        workspaceSync.activeLocalBatch.status === 'cancelling')
      ? workspaceSync.activeLocalBatch
      : null,
  );
  const activeTasks = $derived.by(() => {
    const out: ActiveJobTelemetry[] = [];
    const seen = new Set<string>();
    const push = (t: ActiveJobTelemetry | null | undefined) => {
      if (!t || !t.id || seen.has(t.id)) return;
      if (!['running', 'queued', 'cancelling'].includes(String(t.status || ''))) return;
      seen.add(t.id);
      out.push(t);
    };
    push(activeBatch as any);
    for (const j of workspaceSync.activeJobs) push(j);
    push(workspaceSync.activeJob);
    return out;
  });
  const activeTask = $derived(activeTasks[0] ?? null);

  $effect(() => {
    if (!running || !workspaceSync.drawerOpen) {
      confirmCancelId = '';
    } else if (confirmCancelId && !activeTasks.some((t) => t.id === confirmCancelId)) {
      confirmCancelId = '';
    }
  });

  $effect(() => {
    if (workspaceSync.drawerOpen) {
      void refreshHandoff();
    }
  });

  const isAllScope = $derived(workspaceSync.drawerScope === 'all');
  const scopeOptions = $derived([
    { value: 'current', label: '当前工程' },
    {
      value: 'all',
      label: '全部工程',
      badge:
        workspaceSync.otherProjectsActivityCount > 0
          ? workspaceSync.otherProjectsActivityCount
          : undefined,
      badgeTone: 'accent' as const,
    },
  ]);

  const currentEffectiveTimeline = $derived(effectiveTimelineEntries(workspaceSync.timeline));
  const effectiveTimeline = $derived(
    isAllScope ? effectiveTimelineEntries(workspaceSync.globalTimeline) : currentEffectiveTimeline,
  );
  const showPipelineStepper = $derived(
    !isAllScope && hasActivePipelineStage(currentEffectiveTimeline, activeTask),
  );

  const stageStates = $derived.by(() => {
    const seen = new Set<string>();
    let latestStage = '';
    for (const item of currentEffectiveTimeline) {
      const stg = normalizePipelineStage(item.stage);
      if (stg) {
        seen.add(stg);
        latestStage = stg;
      }
    }
    const runningStage = stageForRunningTask(activeTask?.kind);
    const activeStage = runningStage || latestStage;
    return PIPELINE_STAGES.map((st) => {
      const isRunningStage = Boolean(runningStage) && runningStage === st.key;
      const isCurrent = activeStage === st.key;
      const isDone = seen.has(st.key) && !isRunningStage;
      return {
        ...st,
        state: isRunningStage ? 'running' : isCurrent ? 'current' : isDone ? 'done' : 'idle',
      };
    });
  });

  const showLocalTraceBtn = $derived(
    Boolean(workspaceSync.latestTraceHtml) &&
      (workspaceSync.sensitive ||
        Boolean(activeBatch) ||
        workspaceSync.timeline.some((it) => isLocalModelTimelineEntry(it))),
  );

  const reversedTimeline = $derived.by(() => {
    const list = effectiveTimeline;
    const out: AgentTimelineEntry[] = [];
    for (let i = list.length - 1; i >= 0; i -= 1) {
      out.push(list[i]);
    }
    return out;
  });

  const allRunningJobs = $derived.by(() => {
    if (!isAllScope) return [];
    const merged = new Map<string, Record<string, any>>();
    const activePid = getActiveProjectId();
    for (const task of activeTasks) {
      const id = String(task.id || `${activePid}:${task.kind}`);
      merged.set(id, {
        ...task,
        id,
        project_id: activePid,
        media_name: app.media?.name || activePid || '当前工程',
        media_path: app.media?.path || '',
      });
    }
    for (const bg of backgroundJobs.items) {
      const id = String(bg.id || `${bg.project_id}:${bg.kind}`);
      if (!merged.has(id)) merged.set(id, { ...bg, id });
    }
    for (const gj of workspaceSync.globalActiveJobs) {
      const id = String(gj.id || `${gj.project_id}:${gj.kind}`);
      if (!merged.has(id)) merged.set(id, { ...gj, id });
    }
    return Array.from(merged.values());
  });

  async function handleTimelineClick(item: AgentTimelineEntry): Promise<void> {
    const isOther = Boolean(isAllScope && item.project_id && item.project_id !== getActiveProjectId());
    const hasFocus = item.focus_index !== null || item.focus_time !== null;
    if (isOther && item.media_path) {
      await openMedia(item.media_path);
      if (getActiveProjectId() === item.project_id && hasFocus) {
        focusTimelineEntry(item);
      }
      return;
    }
    if (hasFocus) {
      focusTimelineEntry(item);
    }
  }

  function categoryIcon(cat: AgentCategory): string {
    switch (cat) {
      case 'transcribe':
        return 'wave';
      case 'scan':
        return 'search';
      case 'retry':
        return 'refresh';
      case 'qa':
        return 'listcheck';
      case 'local_llm':
        return 'sparkle';
      case 'export':
        return 'export';
      case 'checkpoint':
        return 'flag';
      default:
        return 'pencil';
    }
  }

  function formatClockTime(epochSec: number): string {
    if (!epochSec) return '--:--:--';
    const d = new Date(epochSec * 1000);
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');
    return `${hh}:${mm}:${ss}`;
  }

  const batchCounters = $derived.by(() => {
    const lb = activeBatch;
    if (!lb) return '';
    const parts: string[] = [];
    if (lb.total_batches && lb.total_batches > 0) {
      parts.push(`已完成 ${lb.done_batches ?? 0}/${lb.total_batches} 批`);
    }
    if (lb.kind === 'local_translate' && (lb.total_items ?? 0) > 0) {
      parts.push(`已译 ${lb.changed_so_far ?? 0}/${lb.total_items} 条`);
    } else if (lb.kind === 'local_polish' && (lb.total_items ?? 0) > 0) {
      parts.push(`已扫 ${lb.done_items ?? 0}/${lb.total_items} 条 · 改 ${lb.changed_so_far ?? 0} 处`);
    } else if (lb.kind === 'local_anomaly_scan' && (lb.total_items ?? 0) > 0) {
      parts.push(`已检 ${lb.done_items ?? 0}/${lb.total_items} 条 · 标记 ${lb.changed_so_far ?? 0} 处`);
    } else if (lb.kind === 'local_arbitrate' && (lb.total_items ?? 0) > 0) {
      parts.push(`已裁 ${lb.done_items ?? 0}/${lb.total_items} 条 · 改 ${lb.changed_so_far ?? 0} 处`);
    }
    if (lb.kind === 'local_translate' || lb.kind === 'local_polish') {
      parts.push(`二分自愈 ${lb.split_recoveries ?? 0} 次`);
    }
    return parts.join(' · ');
  });

  function timingTextFor(t: ActiveJobTelemetry): string {
    const parts: string[] = [];
    const elapsed = formatDurationShort(t.elapsed_s);
    if (elapsed) parts.push(`已用 ${elapsed}`);
    const eta = formatDurationShort(t.eta_s);
    if (eta) parts.push(`剩 ~${eta}`);
    if (t.rate_label) parts.push(t.rate_label);
    if (activeBatch && t.id === activeBatch.id && activeBatch.last_batch_s != null && activeBatch.last_batch_s > 0) {
      parts.push(`上批 ${activeBatch.last_batch_s.toFixed(1)}s`);
    }
    return parts.join(' · ');
  }

  function handleKeydown(e: KeyboardEvent): void {
    if (e.key === 'Escape' && workspaceSync.drawerOpen) {
      toggleAgentDrawer(false);
    }
  }

  async function handleConfirmStop(id: string): Promise<void> {
    if (confirmCancelId !== id) {
      confirmCancelId = id;
      return;
    }
    confirmCancelId = '';
    await cancelActiveAgentTask(id);
  }

  function handleJumpHandoff(): void {
    openHandoffPanel();
    toggleAgentDrawer(false);
  }

  function handleOpenQa(): void {
    openQaPanel('timeline');
    toggleAgentDrawer(false);
  }
</script>

<svelte:window onkeydown={handleKeydown} />

{#if workspaceSync.drawerOpen}
  <aside
    class="agent-drawer"
    role="region"
    aria-label="Agent 托管动态"
    data-testid="agent-monitor-drawer"
  >
    <header class="ad-head">
      <div class="ad-title-row">
        <span class="ad-pulse" class:live={running} aria-hidden="true"></span>
        <h3 class="ad-title">Agent 托管动态</h3>
        {#if workspaceSync.sensitive}
          <span class="ad-pill warn">敏感隔离</span>
        {/if}
      </div>
      <button
        class="ad-close"
        onclick={() => toggleAgentDrawer(false)}
        title="收起监视抽屉 (Esc)"
        aria-label="收起监视抽屉"
      >
        <Icon name="close" size={12} />
      </button>
    </header>

    <div class="ad-seg-wrap">
      <SegmentedControl
        value={workspaceSync.drawerScope}
        options={scopeOptions}
        onchange={(v) => setAgentDrawerScope(v as 'current' | 'all')}
        size="sm"
        ariaLabel="切换动态范围"
      />
    </div>

    {#if !isAllScope && workspaceSync.activeScope}
      <div class="ad-scope">
        <Icon name="lock" size={11} />
        <span class="ad-scope-label">
          锁定：{workspaceSync.activeScope.label || workspaceSync.activeScope.range_tc}
        </span>
        {#if workspaceSync.activeScope.range_tc && workspaceSync.activeScope.label !== workspaceSync.activeScope.range_tc}
          <span class="ad-scope-tc">{workspaceSync.activeScope.range_tc}</span>
        {/if}
      </div>
    {/if}

    {#if showPipelineStepper}
      <div class="ad-stepper" aria-label="流程阶段">
        {#each stageStates as st, i (st.key)}
          {#if i > 0}
            <span class="ad-step-arrow" aria-hidden="true">›</span>
          {/if}
          <span class="ad-step" class:done={st.state === 'done'} class:current={st.state === 'current'} class:running={st.state === 'running'}>
            <i class="ad-step-dot" aria-hidden="true"></i>
            {st.label}
          </span>
        {/each}
      </div>
    {:else if !isAllScope && reversedTimeline.length > 0}
      <div class="ad-summary-strip">
        最近已完成 {reversedTimeline.length} 项操作 · 点击条目可定位
      </div>
    {/if}

    {#if isAllScope && allRunningJobs.length > 0}
      <section class="ad-all-jobs" aria-label="全部工程运行中任务">
        {#each allRunningJobs as job (job.id)}
          {@const isOtherJob = Boolean(job.project_id && job.project_id !== getActiveProjectId())}
          {@const canSwitchJob = Boolean(isOtherJob && job.media_path)}
          {#if canSwitchJob}
            <button
              class="ad-job-card clickable"
              data-row-hit
              onclick={() => { if (job.media_path) void openMedia(String(job.media_path)); }}
              title={`点击切到工程「${job.media_name || job.project_id}」`}
            >
              <div class="ad-task-top">
                <span class="ad-proj-pill">{job.media_name || job.project_id}</span>
                <span class="ad-task-name">{agentTaskLabel(String(job.kind || ''))}</span>
                <span class="ad-task-pct">{Math.round(Number(job.percent ?? 0))}%</span>
              </div>
              <div class="ad-bar" role="progressbar" aria-valuenow={Number(job.percent ?? 0)} aria-valuemin={0} aria-valuemax={100}>
                <div class="ad-bar-fill" style:width={`${Math.max(2, Math.min(100, Number(job.percent ?? 0)))}%`}></div>
              </div>
              {#if job.stage}
                <div class="ad-task-stage">{job.stage}</div>
              {/if}
            </button>
          {:else}
            <div class="ad-job-card">
              <div class="ad-task-top">
                <span class="ad-proj-pill">{job.media_name || job.project_id || '当前工程'}</span>
                <span class="ad-task-name">{agentTaskLabel(String(job.kind || ''))}</span>
                <span class="ad-task-pct">{Math.round(Number(job.percent ?? 0))}%</span>
              </div>
              <div class="ad-bar" role="progressbar" aria-valuenow={Number(job.percent ?? 0)} aria-valuemin={0} aria-valuemax={100}>
                <div class="ad-bar-fill" style:width={`${Math.max(2, Math.min(100, Number(job.percent ?? 0)))}%`}></div>
              </div>
              {#if job.stage}
                <div class="ad-task-stage">{job.stage}</div>
              {/if}
            </div>
          {/if}
        {/each}
      </section>
    {/if}

    {#if !isAllScope && activeTasks.length > 0}
      {#each activeTasks as task (task.id)}
        {@const isLocalTask = Boolean(activeBatch && task.id === activeBatch.id)}
        {@const taskTiming = timingTextFor(task)}
        <section class="ad-task" aria-label="运行中任务">
          <div class="ad-task-top">
            <span class="ad-task-name">
              {agentTaskLabel(task.kind)}
              {#if task.status === 'cancelling'}
                <em class="ad-task-cancelling">正在停止…</em>
              {/if}
            </span>
            <span class="ad-task-pct">{task.percent}%</span>
          </div>

          <div class="ad-bar" role="progressbar" aria-valuenow={task.percent} aria-valuemin={0} aria-valuemax={100}>
            <div class="ad-bar-fill" style:width={`${Math.max(2, Math.min(100, task.percent))}%`}></div>
          </div>

          <div class="ad-task-stage" title={task.stage}>
            {task.stage || '执行中…'}
          </div>

          {#if isLocalTask && batchCounters}
            <div class="ad-task-meta strong">{batchCounters}</div>
          {/if}

          {#if taskTiming}
            <div class="ad-task-meta">{taskTiming}</div>
          {/if}

          {#if task.slot || task.model || task.context_length || task.scope_label}
            <div class="ad-task-tags">
              {#if task.slot}
                <span class="ad-tag">{task.slot === 'io' ? 'I/O' : '计算'}</span>
              {/if}
              {#if task.scope_label}
                <span class="ad-tag">{task.scope_label}</span>
              {/if}
              {#if task.model}
                <span class="ad-tag mono">{task.model}</span>
              {/if}
              {#if task.context_length}
                <span class="ad-tag mono">{task.context_length} tok</span>
              {/if}
            </div>
          {/if}

          {#if task.cancelable !== false && task.status === 'running'}
            <div class="ad-task-actions">
              {#if confirmCancelId === task.id}
                <button
                  class="ad-stop confirm"
                  onclick={() => void handleConfirmStop(task.id)}
                  disabled={Boolean(workspaceSync.cancellingIds[task.id])}
                >
                  <Icon name="stop" size={10} />
                  再点一次确认安全停止
                </button>
                <button class="ad-cancel-confirm" onclick={() => (confirmCancelId = '')}>
                  取消
                </button>
              {:else}
                <button
                  class="ad-stop"
                  onclick={() => void handleConfirmStop(task.id)}
                  disabled={Boolean(workspaceSync.cancellingIds[task.id])}
                >
                  <Icon name="stop" size={10} />
                  {isLocalTask ? '安全停止并保留已完成批次' : '安全停止当前任务'}
                </button>
              {/if}
            </div>
          {/if}
        </section>
      {/each}
    {/if}

    <section class="ad-timeline-wrap" aria-label="实时操作时间线">
      <div class="ad-sec-head">
        <span>{isAllScope ? `全部工程动态（${reversedTimeline.length}）` : `最近操作（${reversedTimeline.length}）`}</span>
      </div>
      {#if reversedTimeline.length === 0}
        <div class="ad-empty">{isAllScope ? '近期各工程尚无 Agent 动态' : '尚无外部 Agent 操作记录'}</div>
      {:else}
        <ul class="ad-timeline">
          {#each reversedTimeline as item (`${item.project_id ?? ''}:${item.id}`)}
            {@const isOtherProject = Boolean(isAllScope && item.project_id && item.project_id !== getActiveProjectId())}
            {@const hasFocus = item.focus_index !== null || item.focus_time !== null}
            {@const clickable = hasFocus || (isOtherProject && Boolean(item.media_path))}
            <li class="ad-row" class:undone={Boolean(item.undone)}>
              {#if isAllScope}
                {#if clickable}
                  <button
                    class="ad-row-card clickable"
                    data-row-hit
                    onclick={() => void handleTimelineClick(item)}
                    title={isOtherProject
                      ? `点击切到工程「${item.media_name || item.project_id}」${hasFocus ? '并定位' : ''}`
                      : `${item.label}（点击定位到核对台）`}
                  >
                    <div class="ad-card-top">
                      <span class="ad-ic"><Icon name={categoryIcon(item.category)} size={11} /></span>
                      {#if item.media_name || item.project_id}
                        <span class="ad-proj-pill">{item.media_name || item.project_id}</span>
                      {/if}
                      <span class="ad-time">{formatClockTime(item.at)}</span>
                      {#if item.undone}
                        <span class="ad-undone-badge">已撤回</span>
                      {/if}
                    </div>
                    <div class="ad-card-body">
                      <span class="ad-card-lbl">{item.label}</span>
                      {#if item.delta}
                        <span class="ad-delta">{item.delta}</span>
                      {/if}
                    </div>
                  </button>
                {:else}
                  <div class="ad-row-card" title={item.label}>
                    <div class="ad-card-top">
                      <span class="ad-ic"><Icon name={categoryIcon(item.category)} size={11} /></span>
                      {#if item.media_name || item.project_id}
                        <span class="ad-proj-pill">{item.media_name || item.project_id}</span>
                      {/if}
                      <span class="ad-time">{formatClockTime(item.at)}</span>
                      {#if item.undone}
                        <span class="ad-undone-badge">已撤回</span>
                      {/if}
                    </div>
                    <div class="ad-card-body">
                      <span class="ad-card-lbl">{item.label}</span>
                      {#if item.delta}
                        <span class="ad-delta">{item.delta}</span>
                      {/if}
                    </div>
                  </div>
                {/if}
              {:else}
                {#if clickable}
                  <button
                    class="ad-row-btn"
                    data-row-hit
                    onclick={() => void handleTimelineClick(item)}
                    title={`${item.label}（点击定位到核对台）`}
                  >
                    <span class="ad-time">{formatClockTime(item.at)}</span>
                    <span class="ad-ic"><Icon name={categoryIcon(item.category)} size={11} /></span>
                    <span class="ad-lbl">{item.label}</span>
                    {#if item.delta}
                      <span class="ad-delta">{item.delta}</span>
                    {/if}
                  </button>
                {:else}
                  <div class="ad-row-static" title={item.label}>
                    <span class="ad-time">{formatClockTime(item.at)}</span>
                    <span class="ad-ic"><Icon name={categoryIcon(item.category)} size={11} /></span>
                    <span class="ad-lbl">{item.label}</span>
                    {#if item.delta}
                      <span class="ad-delta">{item.delta}</span>
                    {/if}
                  </div>
                {/if}
                {#if item.undone}
                  <span class="ad-undone-badge">已撤回</span>
                {/if}
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    {#if showLocalTraceBtn}
      <div class="ad-trace-row">
        <MacButton
          variant="secondary"
          size="sm"
          style="flex: 1;"
          onclick={openLatestTraceHtml}
          title={`在浏览器打开 ${workspaceSync.latestTraceHtml}`}
        >
          <Icon name="report" size={12} />
          打开本地模型回放页
        </MacButton>
      </div>
    {/if}

    <footer class="ad-foot">
      <button class="ad-foot-btn" onclick={handleOpenQa} title="打开质检面板">
        <Icon name="search" size={12} />
        打开质检
      </button>
      <button class="ad-foot-btn" onclick={handleJumpHandoff} title="切换到核对台人耳交接清单">
        <Icon name="listcheck" size={12} />
        人耳交接
        {#if handoff.pending > 0}
          <b class="ad-foot-badge">{handoff.pending}</b>
        {/if}
      </button>
    </footer>
  </aside>
{/if}

<style>
  .agent-drawer {
    position: fixed;
    right: 12px;
    bottom: calc(var(--statusbar-h) + 8px);
    width: min(432px, calc(100vw - 24px));
    max-height: min(560px, calc(100vh - var(--topbar-h) - var(--statusbar-h) - 24px));
    z-index: 60;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: 10px var(--sp-3);
    border-radius: var(--rad-sheet);
    border: 1px solid var(--line);
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    isolation: isolate;
    contain: layout paint;
    color: var(--ink);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }

  .ad-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .ad-title-row {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .ad-pulse {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 7px;
  }
  .ad-pulse.live {
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .ad-title {
    margin: 0;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
  }
  .ad-pill {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    font-size: var(--fs-label);
    font-weight: 500;
  }
  .ad-pill.warn {
    background: var(--warn-soft);
    color: var(--warn);
    border: 1px solid color-mix(in srgb, var(--warn) 28%, transparent);
  }
  .ad-close {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    width: 22px;
    height: 22px;
    border-radius: var(--rad-xs);
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  .ad-close:hover {
    background: var(--fill);
    color: var(--ink);
  }

  .ad-scope {
    display: flex;
    align-items: center;
    gap: 5px;
    padding: 5px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    border: 1px solid var(--accent-line);
    color: var(--accent-text);
    font-size: 11px;
  }
  .ad-scope-label {
    font-weight: 500;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ad-scope-tc {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    opacity: 0.85;
    flex: 0 0 auto;
  }

  .ad-stepper {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 2px;
    padding: 5px 7px;
    border-radius: var(--rad-control);
    background: var(--fill);
    border: 1px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
  }
  .ad-step {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px 3px;
    border-radius: var(--rad-xs);
  }
  .ad-step-dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--line);
    flex: 0 0 5px;
  }
  .ad-step.done {
    color: var(--success);
  }
  .ad-step.done .ad-step-dot {
    background: var(--success);
  }
  .ad-step.current,
  .ad-step.running {
    color: var(--accent-text);
    background: var(--accent-soft);
    font-weight: 600;
  }
  .ad-step.current .ad-step-dot,
  .ad-step.running .ad-step-dot {
    background: var(--accent);
  }
  .ad-step-arrow {
    color: var(--ink-3);
    opacity: 0.45;
  }

  .ad-task {
    display: flex;
    flex-direction: column;
    gap: 5px;
    padding: var(--sp-2) 10px;
    border-radius: var(--rad-card);
    background: var(--paper);
    border: 1px solid var(--line);
  }
  .ad-task-top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .ad-task-name {
    font-weight: 600;
    color: var(--ink);
    font-size: 12px;
  }
  .ad-task-cancelling {
    font-style: normal;
    font-weight: 500;
    color: var(--warn);
    margin-left: 6px;
    font-size: 11px;
  }
  .ad-task-pct {
    font-family: var(--font-mono);
    font-weight: 600;
    color: var(--accent-text);
    font-size: 12px;
  }
  .ad-bar {
    height: 4px;
    border-radius: var(--rad-pill);
    background: var(--fill-strong);
    overflow: hidden;
  }
  .ad-bar-fill {
    height: 100%;
    background: var(--accent);
    border-radius: var(--rad-pill);
    transition: width 240ms var(--ease);
  }
  .ad-task-stage {
    font-size: 11.5px;
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ad-task-meta {
    font-size: 11px;
    color: var(--ink-3);
  }
  .ad-task-meta.strong {
    color: var(--ink-2);
  }
  .ad-task-tags {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    margin-top: 1px;
  }
  .ad-tag {
    display: inline-flex;
    align-items: center;
    height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-xs);
    background: var(--fill);
    border: 1px solid var(--line-2);
    color: var(--ink-2);
    font-size: var(--fs-label);
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ad-tag.mono {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
  }
  .ad-task-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 3px;
  }
  .ad-stop {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    padding: 0 9px;
    border-radius: var(--rad-control);
    border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent);
    background: var(--danger-soft);
    color: var(--danger);
    font: inherit;
    font-size: 11px;
    font-weight: 500;
    cursor: pointer;
  }
  .ad-stop:hover:not(:disabled) {
    filter: brightness(0.95);
  }
  .ad-stop.confirm {
    background: var(--danger);
    color: var(--on-accent);
    border-color: var(--danger);
  }
  .ad-stop:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .ad-cancel-confirm {
    appearance: none;
    border: 1px solid var(--line);
    background: var(--btn-bg);
    color: var(--ink-2);
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    font: inherit;
    font-size: 11px;
    cursor: pointer;
  }
  .ad-cancel-confirm:hover {
    background: var(--btn-bg-hover);
  }

  .ad-timeline-wrap {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-height: 0;
    flex: 1 1 auto;
  }
  .ad-sec-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11px;
    color: var(--ink-3);
  }
  .ad-sec-hint {
    font-size: var(--fs-label);
    opacity: 0.85;
  }
  .ad-empty {
    padding: 18px var(--sp-2);
    text-align: center;
    color: var(--ink-3);
    font-size: 11.5px;
    border-radius: var(--rad-control);
    background: var(--fill);
  }
  .ad-timeline {
    list-style: none;
    margin: 0;
    padding: 0;
    overflow-y: auto;
    max-height: 210px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    overscroll-behavior: contain;
    contain: layout paint;
    transform: translateZ(0);
  }
  .ad-row {
    margin: 0;
    contain: layout style;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .ad-row.undone {
    opacity: 0.55;
  }
  .ad-row-btn,
  .ad-row-static {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-1) 6px;
    border-radius: var(--rad-xs);
    text-align: left;
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .ad-row-btn {
    appearance: none;
    border: 0;
    background: transparent;
    cursor: pointer;
  }
  .ad-row-btn:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .ad-time {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .ad-ic {
    display: inline-flex;
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .ad-lbl {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ad-delta {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    padding: 0 5px;
    height: 16px;
    line-height: 16px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
  }

  .ad-foot {
    display: flex;
    align-items: center;
    gap: 6px;
    padding-top: 6px;
    border-top: 1px solid var(--line-2);
  }
  .ad-foot-btn {
    appearance: none;
    flex: 1 1 0;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--btn-line);
    background: var(--btn-bg);
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    cursor: pointer;
    white-space: nowrap;
  }
  .ad-foot-btn:hover:not(:disabled) {
    background: var(--btn-bg-hover);
    color: var(--ink);
    border-color: var(--btn-line-hover);
  }
  .ad-foot-btn:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .ad-foot-badge {
    min-width: 15px;
    height: 15px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-pill);
    background: var(--warn);
    color: var(--on-accent);
    font-size: var(--fs-label);
    font-weight: 600;
    display: grid;
    place-items: center;
  }
  .ad-foot-badge.neutral {
    background: var(--fill);
    color: var(--ink-2);
  }
  .ad-summary-strip {
    padding: 5px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .ad-seg-wrap {
    display: flex;
    align-items: center;
  }
  .ad-all-jobs {
    display: flex;
    flex-direction: column;
    gap: 5px;
    max-height: 150px;
    overflow-y: auto;
  }
  .ad-job-card {
    appearance: none;
    width: 100%;
    text-align: left;
    font: inherit;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--paper);
    border: 1px solid var(--line);
    color: var(--ink);
  }
  .ad-job-card.clickable {
    cursor: pointer;
  }
  .ad-job-card.clickable:hover {
    background: var(--row-hover);
    border-color: var(--line-hover);
  }
  .ad-proj-pill {
    flex: 0 1 auto;
    max-width: 190px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-label);
    padding: 0 5px;
    height: 16px;
    line-height: 16px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    border: 1px solid var(--line-2);
    color: var(--ink-2);
  }
  .ad-row-card {
    appearance: none;
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--paper);
    color: var(--ink-2);
    font: inherit;
    font-size: 11.5px;
    text-align: left;
  }
  .ad-row-card.clickable {
    cursor: pointer;
  }
  .ad-row-card.clickable:hover {
    background: var(--row-hover);
    border-color: var(--line-hover);
    color: var(--ink);
  }
  .ad-card-top {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .ad-card-top .ad-time {
    margin-left: auto;
  }
  .ad-card-body {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 6px;
    min-width: 0;
  }
  .ad-card-lbl {
    flex: 1 1 auto;
    min-width: 0;
    line-height: 1.38;
    display: -webkit-box;
    line-clamp: 2;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    word-break: break-word;
  }
  .ad-trace-row {
    display: flex;
    padding-top: 2px;
  }
  .ad-undone-badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 0 5px;
  }
</style>
