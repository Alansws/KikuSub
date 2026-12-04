<script lang="ts">
  /**
   * 底栏：24px，只读状态。
   *
   * 设计约束（DESIGN.md / HIG `windows.md › Desktop (macOS)`）：底栏不放关键动作。
   * 这里只有「引擎是否就绪 / 这份稿有多大 / 这一屏的静态规格 / 任务进度 /
   * 草稿时间 / 质检计数」——全部是读数。暂存、导出、切换都各有自己的位置。
   */
  import Icon from './Icon.svelte';
  import DraftDock from './DraftDock.svelte';
  import { app, qa, toggleQaPanel } from '../lib/store.svelte';
  import { mediaResolution } from '../lib/stagePrefs';
  import {
    focusAgentActivity,
    flushDeferredSync,
    workspaceSync,
  } from '../lib/workspaceSync.svelte';

  let { engine = '' }: { engine?: string } = $props();

  const chars = $derived(app.cues.reduce((n, c) => n + c.text.length, 0));
  // 必须跟随标题栏当前选中的引擎：用户切到 Qwen 后这里仍显示 Anime Whisper
  // 会被当成「引擎没切成功」。
  const engineLabel = $derived.by(() => {
    const key = engine || app.engine;
    const found = (app.config?.engines ?? []).find((e) => e.key === key);
    return found?.label ?? (key || '—');
  });
  const pendingQa = $derived<number>(qa.payload?.counts?.pending ?? 0);
  /** 静态媒体规格：分辨率 · fps。 */
  const spec = $derived.by(() => {
    const m = app.media;
    if (!m) return '';
    const parts = [mediaResolution(m)];
    if (m.video_fps && m.video_fps > 0) parts.push(`${m.video_fps.toFixed(3)} fps`);
    return parts.filter(Boolean).join(' · ');
  });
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
    {#if spec}
      <span class="st-item st-spec" title="源视频分辨率 · 帧率">{spec}</span>
    {/if}
  {/if}

  <span class="grow"></span>

  {#if workspaceSync.sensitive}
    <span class="st-badge sensitive" title="敏感内容零泄露隔离模式已开启：CLI 输出自动脱敏且禁止外泄帧图">
      敏感隔离
    </span>
  {/if}
  {#if workspaceSync.deferredRefresh}
    <button
      class="st-action warn"
      onclick={() => void flushDeferredSync()}
      title="外部修改了工作区，为避免覆盖你正在输入的内容已暂缓刷新；点击立即同步"
    >
      外部已更新 · 刷新
    </button>
  {:else if workspaceSync.activity && workspaceSync.activityVisible}
    <button
      class="st-action activity"
      onclick={focusAgentActivity}
      title={`最近一次外部动态：${workspaceSync.activity.label}（可按 ⌘Z 撤回）`}
    >
      <i class="act-dot" aria-hidden="true"></i>
      <span class="act-text">Agent：{workspaceSync.activity.label}</span>
      <span class="act-undo">⌘Z 可撤回</span>
    </button>
  {/if}

  {#if app.view === 'review' && app.cues.length}
    <DraftDock />
    <span class="sb-sep" aria-hidden="true"></span>
  {/if}
  {#if app.job?.status === 'running'}
    <span class="st-item" title="后台任务进度">
      {app.job.kind === 'proxy' ? '压制代理' : app.job.kind === 'export' ? '导出成片' : '转写'}
      {app.job.percent}%
    </span>
  {/if}
  <button class="qa" class:on={qa.open} onclick={() => toggleQaPanel()} title="质检待核队列">
    <Icon name="search" size={11} />
    质检
    {#if pendingQa}
      <b class="count">{pendingQa}</b>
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
    color: var(--text-3);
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
    color: var(--text-2);
    font-weight: 500;
  }
  .grow {
    flex: 1;
  }
  .st-spec {
    color: var(--text-3);
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 240px;
  }
  .sb-sep {
    width: 1px;
    height: 11px;
    flex: 0 0 1px;
    background: var(--line);
  }
  .st-badge {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    font-size: 10.5px;
    font-weight: 500;
  }
  .st-badge.sensitive {
    background: var(--warn-soft);
    color: var(--warn);
    border: 1px solid color-mix(in srgb, var(--warn) 28%, transparent);
  }
  .st-action {
    appearance: none;
    border: 1px solid transparent;
    background: transparent;
    font: inherit;
    font-size: 11px;
    height: 18px;
    padding: 0 7px;
    border-radius: var(--rad-pill);
    display: inline-flex;
    align-items: center;
    gap: 5px;
    max-width: 280px;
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
  .st-action.activity:hover {
    background: color-mix(in srgb, var(--accent-ui) 15%, transparent);
  }
  .act-dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 5px;
  }
  .act-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .act-undo {
    color: var(--text-3);
    font-size: 10px;
    flex: 0 0 auto;
  }
  .qa {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11px;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    color: var(--ink-3);
    padding: 2px 5px;
    border-radius: var(--rad-xs);
    height: 18px;
  }
  .qa:hover {
    background: var(--fill);
    color: var(--ink-2);
  }
  .qa.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .count {
    min-width: 15px;
    height: 15px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-pill);
    background: var(--accent);
    color: var(--on-accent);
    font-size: 10.5px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    display: grid;
    place-items: center;
  }
</style>
