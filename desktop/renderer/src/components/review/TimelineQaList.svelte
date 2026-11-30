<script lang="ts">
  /**
   * 「时间轴体检」列表 —— 质检待核面板的第二个来源（2026-11-27）。
   *
   * 与「听写质检」的区别：那边查的是**模型有没有听错**（来自转写队列，服务端
   * 落盘），这里查的是**观众能不能看清**（从当前字幕表实时派生，不落盘：
   * 问题一旦修好就自动消失）。
   *
   * 三类问题：阅读速度超标（CPS）、闪轴 / 死轴、时间轴碰撞 / 极短间隙。
   * 碰撞与极短间隙给「一键对齐」，走 `applyCueTimes` 整表提交 = 一步 ⌘Z。
   * 阈值与判定全在 `lib/timelineQa.ts`（纯函数、有单测），组件只渲染与接线。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, SegmentedControl, type SegmentOption } from '../ui';
  import { app, applyCueTimes, jumpToCue, toast } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';
  import {
    KIND_META,
    LANG_PROFILES,
    minGapMs,
    planAllTimelineFixes,
    planTimelineFix,
    timelineQaCounts,
    timelineQaIssues,
    type TimelineQaIssue,
    type TimelineQaKind,
  } from '../../lib/timelineQa';

  const issues = $derived(
    timelineQaIssues(app.cues, { fps: app.media?.video_fps }),
  );
  const counts = $derived(timelineQaCounts(issues));
  const gapMs = $derived(minGapMs(app.media?.video_fps));
  const collideCount = $derived(counts.overlap + counts.gap);

  type Filter = 'all' | 'read' | 'time' | 'collide';
  let filter = $state<Filter>('all');
  let aligningAll = $state(false);

  const FILTERS: { key: Filter; label: string; kinds: TimelineQaKind[] }[] = [
    { key: 'all', label: '全部', kinds: ['cps', 'flash', 'ghost', 'overlap', 'gap'] },
    { key: 'read', label: '阅读速度', kinds: ['cps'] },
    { key: 'time', label: '长短', kinds: ['flash', 'ghost'] },
    { key: 'collide', label: '碰撞间隙', kinds: ['overlap', 'gap'] },
  ];

  function countOf(kinds: TimelineQaKind[]): number {
    return kinds.reduce((sum, kind) => sum + Number(counts[kind] ?? 0), 0);
  }

  const filterOptions = $derived<SegmentOption[]>(
    FILTERS.map((item) => {
      const n = countOf(item.kinds);
      return {
        value: item.key,
        label: item.label,
        badge: n || undefined,
        badgeTone: item.key !== 'all' && filter !== item.key ? 'warn' : undefined,
        title: `只看${item.label}`,
      };
    }),
  );

  const shown = $derived.by(() => {
    const active = FILTERS.find((item) => item.key === filter);
    if (!active || filter === 'all') return issues;
    return issues.filter((issue) => active.kinds.includes(issue.kind));
  });

  function locate(issue: TimelineQaIssue) {
    if (issue.cue_index < 0 || issue.cue_index >= app.cues.length) return;
    jumpToCue(issue.cue_index);
  }

  async function align(issue: TimelineQaIssue) {
    const changes = planTimelineFix(issue, app.cues);
    if (!changes) {
      toast('这两句没法自动对齐，请手动拖一下时间轴', 'warn');
      return;
    }
    const verb = issue.kind === 'overlap' ? '消除碰撞' : '贴齐间隙';
    await applyCueTimes(changes, `对齐时间轴：${verb}`);
    toast(`已${verb}（0ms 间隙，⌘Z 可撤回）`);
  }

  async function alignAll() {
    if (aligningAll) return;
    const plan = planAllTimelineFixes(app.cues, { fps: app.media?.video_fps });
    const fixedTotal = plan.fixedOverlaps + plan.fixedGaps;
    if (!plan.changes.length) {
      if (plan.skipped > 0) {
        toast(`有 ${plan.skipped} 处完全重叠无法自动收拢，请手动拖动时间轴`, 'warn');
      } else {
        toast('没有需要对齐的碰撞或极短间隙');
      }
      return;
    }
    aligningAll = true;
    try {
      await applyCueTimes(plan.changes, `一键对齐 ${fixedTotal} 处碰撞与间隙`);
      const extra = plan.skipped > 0 ? `，另有 ${plan.skipped} 处需手动调整` : '';
      toast(`已对齐 ${fixedTotal} 处碰撞与间隙（⌘Z 可撤回）${extra}`);
    } finally {
      aligningAll = false;
    }
  }

  const severityLabel = (issue: TimelineQaIssue) =>
    issue.severity === 'error' ? '必须处理' : '建议处理';
</script>

<div class="tqa">
  <div class="tqa-head">
    <span class="tqa-title">物理时间轴</span>
    <span class="tqa-meta">
      {#if !app.cues.length}
        还没有字幕
      {:else if counts.total}
        {counts.total} 处 · 点任意一条定位
      {:else}
        通过 · 无问题
      {/if}
    </span>
  </div>

  {#if app.cues.length}
    <div class="filters-wrap">
      <SegmentedControl
        class="filters"
        options={filterOptions}
        bind:value={filter}
        size="sm"
        block
        ariaLabel="时间轴问题类型"
      />
    </div>
    {#if collideCount > 0 && (filter === 'all' || filter === 'collide')}
      <div class="batch-bar">
        <span class="batch-meta">共 {collideCount} 处碰撞或极短间隙</span>
        <MacButton
          variant="primary"
          size="sm"
          class="act"
          onclick={() => void alignAll()}
          disabled={aligningAll}
          title="将所有碰撞与极短间隙一次性收拢为 0ms 无缝衔接（⌘Z 可撤回）"
        >
          {aligningAll ? '对齐中…' : '一键对齐全部'}
        </MacButton>
      </div>
    {/if}
  {/if}

  <div class="tqa-body">
    {#if !app.cues.length}
      <div class="tqa-empty">
        <div class="tqa-empty-icon"><Icon name="wave" size={18} /></div>
        <div class="tqa-empty-title">还没有可体检的字幕</div>
        <div class="tqa-empty-sub">转写完成或导入字幕后，这里会按 CPS、时长与相邻间隙逐条列出来。</div>
      </div>
    {:else if !shown.length}
      <div class="tqa-empty">
        <div class="tqa-empty-icon"><Icon name="check" size={18} /></div>
        <div class="tqa-empty-title">
          {filter === 'all' ? '时间轴体检通过' : `没有「${FILTERS.find((f) => f.key === filter)?.label}」问题`}
        </div>
        <div class="tqa-empty-sub">
          标准：中文 ≤ {LANG_PROFILES.zh.cps} 字/秒、日文 ≤ {LANG_PROFILES.ja.cps} 字/秒、英文 ≤
          {LANG_PROFILES.en.cps} 字符/秒；时长 {LANG_PROFILES.ja.minDur}–{LANG_PROFILES.zh.maxDur}s；相邻间隙 ≥ {gapMs}ms。
        </div>
      </div>
    {:else}
      {#each shown as issue (issue.id)}
        <article class="item" class:error={issue.severity === 'error'}>
          <button class="main" onclick={() => locate(issue)} title="定位到这一句">
            <span class="line1">
              <i class="dot" aria-hidden="true"></i>
              <span class="kind">{KIND_META[issue.kind].label}</span>
              <span class="sev">{severityLabel(issue)}</span>
              <span class="time">{tcShort(issue.start)}{issue.kind === 'gap' || issue.kind === 'overlap' ? ` ⇢ ${tcShort(issue.end)}` : ''}</span>
            </span>
            {#if issue.text}
              <span class="text">{issue.text}</span>
            {/if}
            <span class="detail">{issue.detail}</span>
          </button>
          {#if issue.fix === 'align'}
            <div class="acts">
              <MacButton variant="primary" size="sm" class="act" onclick={() => void align(issue)}>
                {issue.kind === 'overlap' ? '收拢重叠' : '贴齐间隙'}
              </MacButton>
            </div>
          {/if}
        </article>
      {/each}
    {/if}
  </div>
</div>

<style>
  .tqa {
    flex: 1 1 0;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    overflow-x: hidden;
    display: flex;
    flex-direction: column;
    min-height: 0;
    height: 100%;
    color: var(--ink);
  }
  .tqa-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
    max-width: 100%;
    padding: var(--sp-2) var(--sp-2) 6px;
    flex: 0 0 auto;
  }
  .tqa-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .tqa-meta {
    font-size: 10.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .filters-wrap {
    padding: 0 var(--sp-2) var(--sp-2);
    flex: 0 0 auto;
    min-width: 0;
    max-width: 100%;
  }
  .filters-wrap :global(.ui-seg-item) {
    padding: 0 var(--sp-1);
    gap: 3px;
    font-size: 11px;
    min-width: 0;
  }
  .batch-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
    max-width: 100%;
    margin: 0 var(--sp-2) var(--sp-2);
    padding: 5px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    flex: 0 0 auto;
  }
  .batch-meta {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tqa-body {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    padding: 0 var(--sp-1) var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .item {
    display: flex;
    flex-direction: column;
    min-width: 0;
    max-width: 100%;
    border-radius: 6px;
    border: 1px solid transparent;
  }
  .item:hover {
    background: var(--row-hover);
  }
  .item.error .dot {
    background: var(--danger);
  }
  .main {
    appearance: none;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    text-align: left;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    padding: 6px var(--sp-2) 5px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    cursor: default;
    border-radius: 6px;
  }
  .main:focus-visible {
    outline: 1px solid var(--accent-ring);
  }
  .line1 {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
  }
  .dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--warn);
    flex: 0 0 5px;
  }
  .kind {
    font-size: 11.5px;
    font-weight: 500;
    color: var(--ink);
    white-space: nowrap;
  }
  .sev {
    font-size: 9.5px;
    color: var(--ink-3);
    border: 1px solid var(--line);
    border-radius: 3px;
    padding: 0 3px;
    line-height: 12px;
    white-space: nowrap;
  }
  .item.error .sev {
    color: var(--danger);
    border-color: color-mix(in srgb, var(--danger) 32%, transparent);
  }
  .time {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .text {
    font-family: var(--font-cue);
    font-size: 12px;
    line-height: 17px;
    color: var(--ink-2);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
    max-width: 100%;
  }
  .detail {
    font-size: 10.5px;
    line-height: 14px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
    max-width: 100%;
  }
  .acts {
    display: flex;
    padding: 0 var(--sp-2) 6px;
  }
  .tqa-empty {
    padding: 26px 14px;
    text-align: center;
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: center;
  }
  .tqa-empty-icon {
    width: 30px;
    height: 30px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent);
  }
  .tqa-empty-title {
    font-size: 12.5px;
    font-weight: 600;
  }
  .tqa-empty-sub {
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
    max-width: 280px;
  }
</style>
