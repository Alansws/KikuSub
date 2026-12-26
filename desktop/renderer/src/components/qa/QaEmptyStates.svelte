<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app } from '../../lib/store.svelte';
  import { qaView, type ListenGroup } from '../../lib/qaView.svelte';

  let {
    detached,
    detachedReason,
    detachedSource,
    hasItems,
    phase,
    reportFindings,
    scanned,
    missCount,
    lowCount,
    hasLowGroup,
    effectiveGroup,
    onGoTranscribe,
    onSwitchGroup,
  }: {
    detached: boolean;
    detachedReason: string;
    detachedSource: string;
    hasItems: boolean;
    phase: string;
    reportFindings: number;
    scanned: any;
    missCount: number;
    lowCount: number;
    hasLowGroup: boolean;
    effectiveGroup: ListenGroup;
    onGoTranscribe: () => void;
    onSwitchGroup: (group: ListenGroup) => void;
  } = $props();
</script>

{#if detached}
  <div class="empty">
    <div class="empty-icon"><Icon name="doc" size={18} /></div>
    <div class="empty-title">当前字幕不是这次转写的结果</div>
    <div class="empty-sub">{detachedReason}</div>
    <div class="source-chip" title={app.reviewSource?.path ?? ''}>
      <span>{app.reviewSource?.kind === 'draft' ? '暂存草稿' : '导入字幕'}</span>
      <b>{detachedSource}</b>
    </div>
    <div class="empty-tip">
      质检查的是转写结果；换一版字幕后队列暂停，避免删错句或补错区间。
    </div>
    {#if app.media}
      <MacButton variant="primary" size="md" class="empty-cta" onclick={onGoTranscribe}>去转写并生成质检</MacButton>
    {/if}
  </div>
{:else if !hasItems}
  <div class="empty">
    <div class="empty-icon"><Icon name={phase === 'idle' ? 'wave' : 'check'} size={18} /></div>
    {#if phase === 'idle' && reportFindings > 0}
      <div class="empty-title">队列为空，但报告里有 {reportFindings} 处待核</div>
      <div class="empty-sub">
        这通常是旧版本局部转写没有把队列落盘。请重新转写一次；若仍为空，到「设置 →
        日志与诊断」复制日志反馈。
      </div>
    {:else if phase === 'idle'}
      <div class="empty-title">还没有可核对的转写</div>
      <div class="empty-sub">转写完成后，这里会列出需要人工试听确认的片段；入口会一直保留。</div>
    {:else}
      <div class="empty-title">本次检查完成 · 0 处待核</div>
      <div class="empty-sub">
        检查了 {scanned.segments ?? 0} 个切片 / {scanned.cues ?? 0} 条字幕；
        另审计出 {scanned.coverage ?? 0} 段未覆盖空白。
      </div>
    {/if}
    <div class="coverage">
      <span class="cov" class:off={missCount === 0}>漏检 <b>{missCount}</b></span>
      <span class="cov" class:off={lowCount === 0}>低置信 <b>{lowCount}</b></span>
      <span class="cov off">
        空 {scanned.missed ?? 0} / 删 {scanned.dropped ?? 0} / 短 {scanned.suspect ?? 0}
      </span>
    </div>
  </div>
{:else}
  <div class="empty">
    <div class="empty-icon"><Icon name={effectiveGroup === 'miss' ? 'search' : 'check'} size={18} /></div>
    <div class="empty-title">
      {#if effectiveGroup === 'miss' && missCount === 0}
        没有未覆盖空白
      {:else if effectiveGroup === 'low' && lowCount === 0}
        没有低置信条目
      {:else}
        {qaView.listenFilter === 'pending' ? '所有条目都已核对' : '这一栏没有条目'}
      {/if}
    </div>
    <div class="empty-sub">
      {#if effectiveGroup === 'miss' && missCount === 0}
        {hasLowGroup
          ? '主 VAD 切片里没有发现新的空白语音；可切到「低置信」查看切片内异常。'
          : '当前范围没有未覆盖空白或双引擎补漏项。'}
      {:else if effectiveGroup === 'low' && lowCount === 0}
        切片内没有空结果 / 短句 / 误删。
      {:else}
        可以切到「全部」回看已处理的记录。
      {/if}
    </div>
    {#if effectiveGroup === 'miss' && missCount === 0 && lowCount > 0}
      <MacButton
        variant="secondary"
        size="sm"
        class="empty-cta"
        onclick={() => onSwitchGroup('low')}
      >
        查看低置信 ({lowCount})
      </MacButton>
    {:else if effectiveGroup === 'low' && lowCount === 0 && missCount > 0}
      <MacButton
        variant="secondary"
        size="sm"
        class="empty-cta"
        onclick={() => onSwitchGroup('miss')}
      >
        查看漏检 ({missCount})
      </MacButton>
    {/if}
  </div>
{/if}

<style>
  .empty {
    padding: var(--sp-6) var(--sp-5) 22px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    text-align: center;
  }
  .empty-icon {
    width: 40px;
    height: 40px;
    border-radius: 12px;
    background: var(--fill);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    margin-bottom: 2px;
  }
  .empty-title {
    font-size: 13px;
    line-height: 18px;
    font-weight: 600;
    color: var(--ink);
  }
  .empty-sub {
    font-size: 12px;
    line-height: 18px;
    color: var(--ink-3);
    max-width: 330px;
    overflow-wrap: anywhere;
  }
  .empty-tip {
    font-size: 11.5px;
    line-height: 16px;
    color: var(--ink-3);
    max-width: 330px;
    overflow-wrap: anywhere;
  }
  .source-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    max-width: 100%;
    margin-top: 3px;
    padding: 3px var(--sp-2);
    border-radius: 6px;
    background: var(--fill);
    font-size: 12px;
    color: var(--ink-2);
  }
  .source-chip span {
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .source-chip b {
    min-width: 0;
    font-weight: 500;
    font-family: var(--font-mono);
    font-size: 11.5px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  :global(.empty-cta) {
    margin-top: var(--sp-2);
  }
  .coverage {
    display: flex;
    gap: 6px;
    margin-top: var(--sp-2);
    flex-wrap: wrap;
    justify-content: center;
  }
  .cov {
    font-size: 11.5px;
    line-height: 16px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent);
    font-variant-numeric: tabular-nums;
  }
  .cov b {
    font-weight: 600;
  }
  .cov.off {
    background: var(--fill);
    color: var(--ink-3);
  }
  @media (max-width: 900px) {
    .empty {
      padding: 18px 14px;
    }
  }
</style>
