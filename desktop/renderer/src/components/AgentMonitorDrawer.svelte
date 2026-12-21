<script lang="ts">
  /**
   * Agent 实时可见性驾驶舱（Phase 4 · Step 4.3）：
   *
   * 悬浮于底栏上方右侧的可折叠监视抽屉：
   * - 展示锁定作用域、安全模式徽标、6 阶段流水线指示器；
   * - 运行中展示任务进度条、批/段范围、吞吐速率、ETA、累计计数与二次确认安全中断；
   * - 下方为最新置顶的实时操作时间线（零台词正文），带焦点信息可点击跳转核对台；
   * - 底部提供「打开本地模型回放页」与「跳到人耳交接」快捷入口。
   *
   * 全部视觉严格走 app.css 设计令牌，不写主题分支、不主动抢焦点。
   */
  import Icon from './Icon.svelte';
  import { MacButton } from './ui';
  import type { AgentCategory, AgentTimelineEntry } from '../lib/api';
  import { handoff, openHandoffPanel, refreshHandoff } from '../lib/handoff.svelte';
  import { openHistoryPanel, rollbackAgentEntry } from '../lib/historyStore.svelte';
  import { effectiveTimelineEntries, hasActivePipelineStage } from '../lib/workspaceSyncHelpers';
  import {
    agentTaskLabel,
    cancelActiveAgentTask,
    focusTimelineEntry,
    formatDurationShort,
    isAgentTaskRunning,
    openLatestTraceHtml,
    toggleAgentDrawer,
    workspaceSync,
  } from '../lib/workspaceSync.svelte';

  const PIPELINE_STAGES = [
    { key: 'transcribe', label: '转写' },
    { key: 'scan', label: '扫漏' },
    { key: 'retry', label: '补漏' },
    { key: 'polish', label: '仲裁/润色' },
    { key: 'translate', label: '翻译' },
    { key: 'export', label: '导出' },
  ] as const;

  let confirmCancel = $state(false);

  const running = $derived(isAgentTaskRunning());
  const activeBatch = $derived(
    workspaceSync.activeLocalBatch &&
      (workspaceSync.activeLocalBatch.status === 'running' ||
        workspaceSync.activeLocalBatch.status === 'cancelling')
      ? workspaceSync.activeLocalBatch
      : null,
  );
  const activeTask = $derived(activeBatch ?? (running ? workspaceSync.activeJob : null));

  $effect(() => {
    if (!running || !workspaceSync.drawerOpen) {
      confirmCancel = false;
    }
  });

  $effect(() => {
    if (workspaceSync.drawerOpen) {
      void refreshHandoff();
    }
  });

  function stageForRunningTask(): string {
    const task = activeTask;
    if (!task) return '';
    switch (task.kind) {
      case 'transcribe':
      case 'dual':
        return 'transcribe';
      case 'local_anomaly_scan':
        return 'scan';
      case 'local_polish':
      case 'local_arbitrate':
        return 'polish';
      case 'local_translate':
        return 'translate';
      case 'export':
        return 'export';
      default:
        return '';
    }
  }

  const stageStates = $derived.by(() => {
    const seen = new Set<string>();
    let latestStage = '';
    for (const item of workspaceSync.timeline) {
      if (item.stage) {
        seen.add(item.stage);
        latestStage = item.stage;
      }
    }
    const activeStage = stageForRunningTask() || latestStage;
    return PIPELINE_STAGES.map((st) => {
      const isCurrent = activeStage === st.key;
      const isDone = seen.has(st.key) && !(isCurrent && running);
      return {
        ...st,
        state: isCurrent && running ? 'running' : isCurrent ? 'current' : isDone ? 'done' : 'idle',
      };
    });
  });

  const effectiveTimeline = $derived(effectiveTimelineEntries(workspaceSync.timeline));
  const showPipelineStepper = $derived(hasActivePipelineStage(effectiveTimeline, activeTask));

  const reversedTimeline = $derived.by(() => {
    const list = effectiveTimeline;
    const out: AgentTimelineEntry[] = [];
    for (let i = list.length - 1; i >= 0; i -= 1) {
      out.push(list[i]);
    }
    return out;
  });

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

  const timingText = $derived.by(() => {
    const t = activeTask;
    if (!t) return '';
    const parts: string[] = [];
    const elapsed = formatDurationShort(t.elapsed_s);
    if (elapsed) parts.push(`已用 ${elapsed}`);
    const eta = formatDurationShort(t.eta_s);
    if (eta) parts.push(`剩 ~${eta}`);
    if (t.rate_label) parts.push(t.rate_label);
    if (activeBatch?.last_batch_s != null && activeBatch.last_batch_s > 0) {
      parts.push(`上批 ${activeBatch.last_batch_s.toFixed(1)}s`);
    }
    return parts.join(' · ');
  });

  function handleKeydown(e: KeyboardEvent): void {
    if (e.key === 'Escape' && workspaceSync.drawerOpen) {
      toggleAgentDrawer(false);
    }
  }

  async function handleConfirmStop(): Promise<void> {
    if (!confirmCancel) {
      confirmCancel = true;
      return;
    }
    confirmCancel = false;
    await cancelActiveAgentTask();
  }

  function handleJumpHandoff(): void {
    openHandoffPanel();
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

    {#if workspaceSync.activeScope}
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
    {:else if reversedTimeline.length > 0}
      <div class="ad-summary-strip">
        最近已完成 {reversedTimeline.length} 项操作 · 可直接回退
      </div>
    {/if}

    {#if activeTask}
      <section class="ad-task" aria-label="运行中任务">
        <div class="ad-task-top">
          <span class="ad-task-name">
            {agentTaskLabel(activeTask.kind)}
            {#if activeTask.status === 'cancelling'}
              <em class="ad-task-cancelling">正在停止…</em>
            {/if}
          </span>
          <span class="ad-task-pct">{activeTask.percent}%</span>
        </div>

        <div class="ad-bar" role="progressbar" aria-valuenow={activeTask.percent} aria-valuemin={0} aria-valuemax={100}>
          <div class="ad-bar-fill" style:width={`${Math.max(2, Math.min(100, activeTask.percent))}%`}></div>
        </div>

        <div class="ad-task-stage" title={activeTask.stage}>
          {activeTask.stage || '执行中…'}
        </div>

        {#if batchCounters}
          <div class="ad-task-meta strong">{batchCounters}</div>
        {/if}

        {#if timingText}
          <div class="ad-task-meta">{timingText}</div>
        {/if}

        {#if activeTask.model || activeTask.context_length || activeTask.scope_label}
          <div class="ad-task-tags">
            {#if activeTask.scope_label}
              <span class="ad-tag">{activeTask.scope_label}</span>
            {/if}
            {#if activeTask.model}
              <span class="ad-tag mono">{activeTask.model}</span>
            {/if}
            {#if activeTask.context_length}
              <span class="ad-tag mono">{activeTask.context_length} tok</span>
            {/if}
          </div>
        {/if}

        {#if activeTask.cancelable !== false && activeTask.status === 'running'}
          <div class="ad-task-actions">
            {#if confirmCancel}
              <button
                class="ad-stop confirm"
                onclick={() => void handleConfirmStop()}
                disabled={workspaceSync.cancelling}
              >
                <Icon name="stop" size={10} />
                再点一次确认安全停止
              </button>
              <button class="ad-cancel-confirm" onclick={() => (confirmCancel = false)}>
                取消
              </button>
            {:else}
              <button
                class="ad-stop"
                onclick={() => void handleConfirmStop()}
                disabled={workspaceSync.cancelling}
              >
                <Icon name="stop" size={10} />
                {activeBatch ? '安全停止并保留已完成批次' : '安全停止当前任务'}
              </button>
            {/if}
          </div>
        {/if}
      </section>
    {/if}

    <section class="ad-timeline-wrap" aria-label="实时操作时间线">
      <div class="ad-sec-head">
        <span>最近操作（{reversedTimeline.length}）</span>
        <button
          class="ad-sec-link"
          onclick={() => void openHistoryPanel({ tab: 'timeline', filter: 'agent' })}
        >
          查看全部历史 ›
        </button>
      </div>
      {#if reversedTimeline.length === 0}
        <div class="ad-empty">尚无外部 Agent 操作记录</div>
      {:else}
        <ul class="ad-timeline">
          {#each reversedTimeline as item (item.id)}
            {@const clickable = item.focus_index !== null || item.focus_time !== null}
            <li class="ad-row" class:undone={Boolean(item.undone)}>
              {#if clickable}
                <button
                  class="ad-row-btn"
                  onclick={() => focusTimelineEntry(item)}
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
              {:else if item.can_rollback}
                <MacButton
                  variant="secondary"
                  size="sm"
                  onclick={() => void rollbackAgentEntry(item)}
                  title="回退到此操作之前"
                >
                  撤回
                </MacButton>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    <footer class="ad-foot">
      {#if workspaceSync.latestTraceHtml}
        <button
          class="ad-foot-btn"
          onclick={openLatestTraceHtml}
          title={`在浏览器打开 ${workspaceSync.latestTraceHtml}`}
        >
          <Icon name="report" size={12} />
          打开本地模型回放页
        </button>
      {/if}
      <button class="ad-foot-btn" onclick={handleJumpHandoff} title="切换到核对台人耳交接清单">
        <Icon name="listcheck" size={12} />
        跳到人耳交接
        {#if handoff.pending > 0}
          <b class="ad-foot-badge">{handoff.pending}</b>
        {/if}
      </button>
      <button
        class="ad-foot-btn"
        onclick={() => void openHistoryPanel({ tab: 'milestones' })}
        title="查看历史时间线与里程碑存档"
      >
        <Icon name="history" size={12} />
        历史与存档
        {#if workspaceSync.milestoneCount > 0}
          <b class="ad-foot-badge neutral">{workspaceSync.milestoneCount}</b>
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
    width: min(392px, calc(100vw - 24px));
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
  .ad-sec-link {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .ad-sec-link:hover {
    text-decoration: underline;
  }
  .ad-undone-badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 0 5px;
  }
  .ad-rollback-btn {
    flex: 0 0 auto;
    appearance: none;
    border: 1px solid var(--btn-line);
    background: var(--btn-bg);
    color: var(--ink-2);
    height: 22px;
    padding: 0 7px;
    border-radius: var(--rad-xs);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .ad-rollback-btn:hover {
    background: var(--btn-bg-hover);
    color: var(--ink);
    border-color: var(--btn-line-hover);
  }
</style>
