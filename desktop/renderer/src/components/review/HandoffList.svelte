<script lang="ts">
  /**
   * 「人耳交接（Handoff）」列表 —— 质检待核面板的第三个来源。
   *
   * 展示 Agent 多轮试探仍无法收敛（极轻气声、耳语、强噪覆盖或拟声边界）的时间段。
   * 人类最后只需聚焦这里：点击任意一条即可跳到对应波形选区试听、手动补录后标为已解决。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, SegmentedControl, type SegmentOption } from '../ui';
  import { chapters } from '../../lib/chapters.svelte';
  import { app, focusRange, setView } from '../../lib/store.svelte';
  import {
    clearResolvedHandoffs,
    extractVisualTextRange,
    handoff,
    isVisualTextHint,
    refreshHandoff,
    removeHandoffItem,
    setHandoffStatus,
    type HandoffItem,
  } from '../../lib/handoff.svelte';

  type Filter = 'pending' | 'resolved' | 'all';
  let filter = $state<Filter>('pending');
  let chapterFilter = $state<string>('all');
  let busyId = $state<string>('');

  interface ChapterPill {
    id: string;
    title: string;
    start: number;
    end: number;
    count: number;
  }

  const chapterPills = $derived.by<ChapterPill[]>(() => {
    const marks = chapters.marks ?? [];
    if (!marks.length) return [];
    const dur = Number(app.media?.duration ?? 0);
    const ordered = [...marks].sort((a, b) => Number(a.start) - Number(b.start));
    return ordered.map((m, idx) => {
      const s0 = Number(m.start || 0);
      let s1 = m.end !== null && m.end !== undefined ? Number(m.end) : 0;
      if (m.end === null || m.end === undefined) {
        const next = ordered.slice(idx + 1).find((n) => Number(n.start) > s0);
        s1 = next ? Number(next.start) : dur > s0 ? dur : s0 + 1;
      }
      const count = handoff.items.filter((it) => {
        if (it.chapter_id) return it.chapter_id === m.id;
        return Number(it.end) > s0 && Number(it.start) < s1;
      }).length;
      return {
        id: m.id,
        title: m.title || `章节 ${idx + 1}`,
        start: s0,
        end: s1,
        count,
      };
    });
  });

  $effect(() => {
    void handoff.openTrigger;
    if (handoff.preferredChapterId) {
      chapterFilter = handoff.preferredChapterId;
      handoff.preferredChapterId = '';
    }
  });

  $effect(() => {
    if (chapterFilter !== 'all' && !chapterPills.some((c) => c.id === chapterFilter)) {
      chapterFilter = 'all';
    }
  });

  const chapterScoped = $derived.by(() => {
    if (chapterFilter === 'all') return handoff.items;
    const ch = chapterPills.find((c) => c.id === chapterFilter);
    if (!ch) return handoff.items;
    return handoff.items.filter((it) => {
      if (it.chapter_id) return it.chapter_id === ch.id;
      return Number(it.end) > ch.start && Number(it.start) < ch.end;
    });
  });

  const scopedPending = $derived(chapterScoped.filter((it) => it.status === 'pending').length);
  const scopedResolved = $derived(chapterScoped.filter((it) => it.status === 'resolved').length);

  const filterOptions = $derived<SegmentOption[]>([
    {
      value: 'pending',
      label: '待核',
      badge: scopedPending || undefined,
      badgeTone: scopedPending && filter !== 'pending' ? 'warn' : undefined,
      title: '等待人耳听音确认的片段',
    },
    {
      value: 'resolved',
      label: '已解决',
      badge: scopedResolved || undefined,
      title: '已处理完成的片段',
    },
    {
      value: 'all',
      label: '全部',
      badge: chapterScoped.length || undefined,
      title: '查看全部交接记录',
    },
  ]);

  const ordered = $derived(
    [...chapterScoped].sort((a, b) => {
      const sa = a.status === 'pending' ? 0 : 1;
      const sb = b.status === 'pending' ? 0 : 1;
      if (sa !== sb) return sa - sb;
      return Number(a.start) - Number(b.start);
    }),
  );

  const shown = $derived(
    ordered.filter((item) => {
      if (filter === 'pending') return item.status === 'pending';
      if (filter === 'resolved') return item.status === 'resolved';
      return true;
    }),
  );

  function locate(item: HandoffItem) {
    setView('review');
    focusRange(Number(item.start), Number(item.end));
  }

  function advance(justHandledId: string) {
    const next = ordered.find((it) => it.id !== justHandledId && it.status === 'pending');
    if (next) locate(next);
  }

  async function toggleStatus(item: HandoffItem) {
    if (busyId) return;
    busyId = item.id;
    try {
      const nextStatus = item.status === 'pending' ? 'resolved' : 'pending';
      const ok = await setHandoffStatus(item.id, nextStatus);
      if (ok && nextStatus === 'resolved') {
        advance(item.id);
      }
    } finally {
      busyId = '';
    }
  }

  async function removeItem(item: HandoffItem) {
    if (busyId || handoff.ocrBusy) return;
    busyId = item.id;
    try {
      await removeHandoffItem(item.id);
    } finally {
      busyId = '';
    }
  }

  async function extractOcr(item: HandoffItem) {
    if (busyId || handoff.ocrBusy) return;
    const res = await extractVisualTextRange(Number(item.start), Number(item.end), {
      handoffId: item.id,
    });
    if (res && res.inserted > 0) {
      advance(item.id);
    }
  }

  function attemptLabel(entry: { summary?: string; [k: string]: unknown }): string {
    if (entry.summary) return String(entry.summary);
    const parts = Object.entries(entry)
      .filter(([, v]) => v !== null && v !== undefined && v !== '')
      .slice(0, 3)
      .map(([k, v]) => `${k}=${String(v)}`);
    return parts.join('·') || '重识尝试';
  }
</script>

<div class="ho">
  <div class="ho-head">
    <span class="ho-title">人耳兜底交接</span>
    <span class="ho-meta">
      {#if !app.media}
        还没有媒体
      {:else if handoff.total}
        {handoff.pending} 待核 · {handoff.resolved} 已解决
      {:else}
        暂无待交接片段
      {/if}
    </span>
  </div>

  {#if app.media}
    {#if chapterPills.length > 0 && handoff.total > 0}
      <div class="chapter-pills" role="group" aria-label="按章节筛选人耳交接">
        <button
          type="button"
          class="ch-pill"
          class:active={chapterFilter === 'all'}
          onclick={() => (chapterFilter = 'all')}
        >
          全部 ({handoff.total})
        </button>
        {#each chapterPills as ch (ch.id)}
          <button
            type="button"
            class="ch-pill"
            class:active={chapterFilter === ch.id}
            onclick={() => (chapterFilter = ch.id)}
            title={`${ch.title} (${ch.count})`}
          >
            {ch.title} ({ch.count})
          </button>
        {/each}
      </div>
    {/if}
    <div class="filters-wrap">
      <SegmentedControl
        class="filters"
        options={filterOptions}
        bind:value={filter}
        size="sm"
        block
        ariaLabel="人耳交接筛选"
      />
    </div>
    {#if handoff.resolved > 0 || handoff.error}
      <div class="batch-bar">
        <span class="batch-meta">
          {handoff.error ? handoff.error : `已有 ${handoff.resolved} 条标记完成`}
        </span>
        <div class="batch-acts">
          <MacButton
            variant="ghost"
            size="sm"
            class="act"
            onclick={() => void refreshHandoff()}
            disabled={handoff.loading}
          >
            刷新
          </MacButton>
          {#if handoff.resolved > 0}
            <MacButton
              variant="ghost"
              size="sm"
              class="act"
              onclick={() => void clearResolvedHandoffs()}
              title="清除所有已解决的交接记录"
            >
              清空已解决
            </MacButton>
          {/if}
        </div>
      </div>
    {/if}
  {/if}

  <div class="ho-body">
    {#if !app.media}
      <div class="ho-empty">
        <div class="ho-empty-icon"><Icon name="wave" size={18} /></div>
        <div class="ho-empty-title">还没有打开媒体</div>
        <div class="ho-empty-sub">导入影片后，Agent 登记的人耳兜底时间点会在这里按时间轴顺序列出。</div>
      </div>
    {:else if !shown.length}
      <div class="ho-empty">
        <div class="ho-empty-icon"><Icon name="check" size={18} /></div>
        <div class="ho-empty-title">
          {#if !handoff.total}
            没有需要人耳兜底的片段
          {:else if filter === 'pending'}
            所有交接片段都已处理完
          {:else}
            当前筛选下没有记录
          {/if}
        </div>
        <div class="ho-empty-sub">
          {#if !handoff.total}
            当 Agent 连续多轮重识仍无法收敛（极轻气声、耳语或强噪覆盖）时，会把精确时间段和已试参数登记到这里。
          {:else}
            可以切换到「全部」回顾已处理记录，或继续在波形上核对字幕。
          {/if}
        </div>
      </div>
    {:else}
      {#each shown as item (item.id)}
        {@const visualHint = isVisualTextHint(item)}
        {@const ocrRunning = handoff.ocrBusy && handoff.ocrBusyId === item.id}
        {@const itemBusy = busyId === item.id || ocrRunning}
        <article class="item" class:resolved={item.status === 'resolved'}>
          <button
            class="main"
            onclick={() => locate(item)}
            title={`定位到 ${item.range_tc_precise} 试听`}
          >
            <span class="line1">
              <i class="dot" aria-hidden="true"></i>
              <span class="time">{item.range_tc || `${item.start_tc}–${item.end_tc}`}</span>
              <span class="dur">{Number(item.dur || 0).toFixed(1)}s</span>
              {#if visualHint && item.status === 'pending'}
                <span class="ocr-tag" title="视觉初筛或交接备注提示含画面文字/提示卡">画面文字</span>
              {/if}
              {#if chapterFilter === 'all' && item.chapter_title}
                <span class="ch-tag">{item.chapter_title}</span>
              {/if}
              {#if item.between_cues?.label}
                <span class="between">{item.between_cues.label}</span>
              {/if}
            </span>
            {#if item.reason}
              <span class="reason">{item.reason}</span>
            {/if}
            {#if item.resolution}
              <span class="resolution">备注：{item.resolution}</span>
            {/if}
            {#if item.tried_attempts?.length || item.raw_dbfs !== null}
              <span class="chips">
                {#if item.raw_dbfs !== null}
                  <span class="chip">raw {Number(item.raw_dbfs).toFixed(1)} dB</span>
                {/if}
                {#if item.vocals_dbfs !== null}
                  <span class="chip">人声 {Number(item.vocals_dbfs).toFixed(1)} dB</span>
                {/if}
                {#each item.tried_attempts.slice(0, 3) as att}
                  <span class="chip">{attemptLabel(att)}</span>
                {/each}
              </span>
            {/if}
          </button>
          <div class="acts">
            {#if item.status === 'pending'}
              <MacButton
                variant={visualHint ? 'primary' : 'ghost'}
                size="sm"
                class="act"
                disabled={itemBusy || handoff.ocrBusy}
                onclick={() => void extractOcr(item)}
                title="调用本机多模态模型定位并识别该区间的画面文字/提示卡，安全插入字幕轨（可 ⌘Z 撤回）"
              >
                {#if ocrRunning}
                  <span class="mini-spin" aria-hidden="true"></span>提取中…
                {:else}
                  <Icon name="sparkle" size={11} />提取画面文字
                {/if}
              </MacButton>
            {/if}
            <MacButton
              variant={item.status === 'pending' && !visualHint ? 'primary' : 'ghost'}
              size="sm"
              class="act"
              disabled={itemBusy}
              onclick={() => void toggleStatus(item)}
            >
              {item.status === 'pending' ? '标记已解决' : '重新待核'}
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              class="act"
              disabled={itemBusy}
              onclick={() => locate(item)}
            >
              定位试听
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              class="act"
              disabled={itemBusy}
              onclick={() => void removeItem(item)}
              title="删除这条交接记录"
            >
              移除
            </MacButton>
          </div>
        </article>
      {/each}
    {/if}
  </div>
</div>

<style>
  .ho {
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
  .ho-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
    max-width: 100%;
    padding: var(--sp-2) var(--sp-2) 6px;
    flex: 0 0 auto;
  }
  .ho-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .ho-meta {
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
  .chapter-pills {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding: 0 var(--sp-2) 6px;
    flex: 0 0 auto;
  }
  .ch-pill {
    appearance: none;
    border: 1px solid var(--line);
    background: var(--fill);
    color: var(--text-2);
    border-radius: var(--rad-sm);
    padding: 2px 7px;
    font-size: 10.5px;
    line-height: 1.4;
    cursor: pointer;
    font-variant-numeric: tabular-nums;
    max-width: 140px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
  }
  .ch-pill:hover {
    border-color: var(--line-2);
    color: var(--ink);
  }
  .ch-pill.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 600;
  }
  .ch-tag {
    font-size: 10px;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--accent-soft);
    color: var(--accent);
    max-width: 96px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ocr-tag {
    font-size: 10px;
    font-weight: 500;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--warn-soft, var(--accent-soft));
    color: var(--warn);
    white-space: nowrap;
  }
  .mini-spin {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: ho-spin 650ms linear infinite;
  }
  @keyframes ho-spin {
    to {
      transform: rotate(360deg);
    }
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
    padding: var(--sp-1) var(--sp-2) var(--sp-2);
    flex: 0 0 auto;
    box-shadow: inset 0 -1px 0 var(--separator-soft);
  }
  .batch-meta {
    font-size: 11px;
    color: var(--text-3);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .batch-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .ho-body {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    padding: var(--sp-1) var(--sp-2) var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .item {
    border: 1px solid var(--line);
    border-radius: var(--rad-md);
    background: var(--surface);
    padding: var(--sp-2) 9px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }
  .item:hover {
    border-color: var(--line-2);
  }
  .item.resolved {
    opacity: 0.65;
  }
  .main {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    margin: 0;
    text-align: left;
    color: inherit;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .line1 {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    min-width: 0;
  }
  .dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
    flex: 0 0 6px;
  }
  .item.resolved .dot {
    background: var(--ok);
  }
  .time {
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text);
  }
  .dur {
    font-size: 10.5px;
    font-variant-numeric: tabular-nums;
    color: var(--text-3);
    background: var(--fill);
    padding: 1px 5px;
    border-radius: 4px;
  }
  .between {
    font-size: 10.5px;
    color: var(--accent);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .reason {
    font-size: 11.5px;
    line-height: 1.45;
    color: var(--text-2);
    word-break: break-word;
  }
  .resolution {
    font-size: 11px;
    color: var(--ok);
    word-break: break-word;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    margin-top: 2px;
  }
  .chip {
    font-size: 10px;
    line-height: 1.3;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--fill);
    color: var(--text-3);
    font-variant-numeric: tabular-nums;
  }
  .acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
    padding-top: 2px;
  }
  .ho-empty {
    padding: var(--sp-6) var(--sp-4);
    text-align: center;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
  }
  .ho-empty-icon {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    background: var(--fill);
    color: var(--text-3);
    display: grid;
    place-items: center;
    margin-bottom: 2px;
  }
  .ho-empty-title {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--text-2);
  }
  .ho-empty-sub {
    font-size: 11.5px;
    line-height: 1.5;
    color: var(--text-3);
    max-width: 240px;
  }
</style>
