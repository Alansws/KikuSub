<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';
  import { jobBusy } from '../../lib/jobState';
  import {
    adoptAlternative,
    alternativeText,
    cueIndexForItem,
    dismissAlternative,
    resultEngineLabel,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngineLabel,
  } from '../../lib/secondOpinion.svelte';

  const RESOLUTION_LABEL: Record<string, string> = {
    filled: '已补录',
    restored: '已恢复',
    deleted: '已删除',
    kept: '已保留',
    confirmed: '已确认删除',
    'not-speech': '不是台词',
    skipped: '已跳过',
    handoff: '已转人耳',
  };

  const KIND_LABEL: Record<string, string> = {
    coverage: '未覆盖空白',
    missed: '切片内为空',
    dropped: '误删待核',
    suspect: '短句待确认',
    nonverbal: '纯发声待核',
    ensemble: '双引擎补漏',
  };

  let {
    item,
    status,
    resolution,
    busy,
    onToggle,
    onLocate,
    onFill,
    onAct,
  }: {
    item: any;
    status: string;
    resolution: string;
    busy: boolean;
    onToggle: (item: any) => void;
    onLocate: (item: any) => void;
    onFill: (item: any) => void;
    onAct: (item: any, cmd: { action: string; status?: string; resolution?: string }) => void;
  } = $props();

  const cueIndex = $derived(cueIndexForItem(Number(item.start), Number(item.end)));
</script>

<article class="item" class:done={status !== 'pending'}>
  <button
    class="check"
    class:on={status !== 'pending'}
    onclick={() => onToggle(item)}
    role="checkbox"
    aria-checked={status !== 'pending'}
    aria-label={status === 'pending' ? '标记为已核对' : '重新放回待核'}
    title={status === 'pending' ? '标记为已核对' : '重新放回待核'}
  >
    {#if status !== 'pending'}<Icon name="check" size={10} />{/if}
  </button>

  <div class="body">
    <div class="line1">
      <span class="kind k-{item.kind}">{KIND_LABEL[item.kind] ?? item.kind}</span>
      <span class="time">{tcShort(Number(item.start))} → {tcShort(Number(item.end))}</span>
      <span class="dur">{Number(item.dur ?? 0).toFixed(2)}s</span>
      {#if status !== 'pending'}
        <span class="stamp">
          <Icon name="check" size={8} />
          {RESOLUTION_LABEL[resolution] ?? (status === 'skipped' ? '已跳过' : '已核对')}
        </span>
      {/if}
    </div>

    {#if item.text}
      <div class="text">{item.text}</div>
    {/if}

    <div class="acts">
      <MacButton variant="ghost" size="sm" class="act" onclick={() => onLocate(item)} title="在核对台定位这一段">
        <Icon name="target" size={10} />定位
      </MacButton>

      {#if item.kind === 'coverage' || item.kind === 'missed'}
        <MacButton variant="primary" size="sm" class="act" onclick={() => onFill(item)} disabled={busy}>
          {#if app.qaFillId === item.id}<span class="spin"></span>{/if}
          补录
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'not-speech' })}
        >不是台词</MacButton>
      {:else if item.kind === 'dropped'}
        <MacButton variant="secondary" size="sm" class="act" onclick={() => onAct(item, { action: 'restore' })}>
          恢复原句
        </MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'confirmed' })}
        >确认删除</MacButton>
      {:else if item.kind === 'nonverbal'}
        <MacButton
          variant="secondary"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'kept' })}
        >保留</MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'confirmed' })}
        >确认删除</MacButton>
      {:else if item.kind === 'ensemble'}
        <MacButton
          variant="primary"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'kept' })}
        >采纳补漏</MacButton>
        {#if item.nearest_a}
          <span class="ensemble-ref" title="主稿最近的句子">主稿：{item.nearest_a}</span>
        {/if}
      {:else}
        <MacButton
          variant="secondary"
          size="sm"
          class="act"
          onclick={() => onAct(item, { action: 'mark', status: 'done', resolution: 'kept' })}
        >保留</MacButton>
        <MacButton variant="destructive" size="sm" class="act" onclick={() => onAct(item, { action: 'delete_cue' })}>
          删除此句
        </MacButton>
      {/if}

      {#if cueIndex >= 0}
        <MacButton
          variant="ghost"
          size="sm"
          class="act"
          onclick={() => runSecondOpinion([cueIndex])}
          disabled={jobBusy() || secondOpinion.status === 'running'}
          title={jobBusy()
            ? '有任务在跑（同一时间只允许一个重任务）'
            : secondOpinion.status === 'running'
              ? '正在复核另一条…'
              : `把这一句送给 ${selectedReviewEngineLabel() || '另一个引擎'} 再听一遍（换引擎约 20–40 秒）`}
        >
          {#if secondOpinion.status === 'running' && secondOpinion.requested.includes(cueIndex)}
            <span class="spin"></span>复核中
          {:else}
            🎧 复核
          {/if}
        </MacButton>
      {/if}
      <MacButton variant="ghost" size="sm" class="act skip" onclick={() => onAct(item, { action: 'skip' })}>跳过</MacButton>
      {#if status !== 'pending'}
        <MacButton variant="ghost" size="sm" class="act" onclick={() => onToggle(item)}>放回</MacButton>
      {/if}
    </div>

    {#if cueIndex >= 0 && alternativeText(cueIndex)}
      <div class="alt">
        <div class="alt-label">{resultEngineLabel() || selectedReviewEngineLabel()}</div>
        <div class="alt-text">{alternativeText(cueIndex)}</div>
        <div class="alt-acts">
          <MacButton variant="primary" size="sm" class="act" onclick={() => adoptAlternative(cueIndex)}>
            采用
          </MacButton>
          <MacButton variant="ghost" size="sm" class="act" onclick={() => dismissAlternative()}>收起</MacButton>
        </div>
      </div>
    {/if}
  </div>
</article>

<style>
  .item {
    display: flex;
    gap: 9px;
    min-width: 0;
    max-width: 100%;
    padding: 11px 13px 10px var(--sp-3);
    position: relative;
    transition: background var(--dur-fast) var(--ease);
    animation: qaItemIn 180ms var(--ease) both;
  }
  @keyframes qaItemIn {
    from {
      opacity: 0;
      transform: translateY(3px);
    }
  }
  .item + .item {
    box-shadow: inset 0 1px 0 var(--separator-soft);
  }
  .item:hover {
    background: var(--row-hover);
  }
  .item.done {
    opacity: 0.64;
  }
  .item.done:hover {
    opacity: 0.82;
  }
  .check {
    appearance: none;
    width: 16px;
    height: 16px;
    flex: 0 0 16px;
    margin-top: 1px;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: var(--raise);
    display: grid;
    place-items: center;
    color: var(--on-accent);
    padding: 0;
    transition: background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .check:hover {
    border-color: var(--accent);
  }
  .check:active {
    transform: scale(0.92);
  }
  .check.on {
    background: var(--control-on);
    border-color: var(--control-on);
  }
  .body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .line1 {
    display: flex;
    align-items: baseline;
    gap: 7px;
    min-width: 0;
    font-size: 12px;
    line-height: 16px;
  }
  .kind {
    font-weight: 600;
    font-size: 11.5px;
    line-height: 16px;
    padding: 1px 7px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .k-coverage {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .k-missed {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .k-dropped {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .k-suspect {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .k-nonverbal {
    background: var(--fill);
    color: var(--ink-2);
  }
  .k-ensemble {
    background: var(--success-soft);
    color: var(--success);
  }
  .ensemble-ref {
    min-width: 0;
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 11px;
    color: var(--ink-3);
  }
  .time {
    font-family: var(--font-mono);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .dur {
    font-family: var(--font-mono);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stamp {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    color: var(--success);
    white-space: nowrap;
  }
  .text {
    font-size: 13px;
    line-height: 19px;
    color: var(--ink);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
  }
  .acts {
    display: flex;
    gap: var(--sp-1);
    flex-wrap: wrap;
    margin-top: 2px;
  }
  .acts :global(.act) {
    height: 22px;
    padding: 0 7px;
    font-size: 11.5px;
  }
  .acts :global(.act.skip) {
    margin-left: auto;
    color: var(--ink-3);
  }
  .alt {
    margin-top: 6px;
    padding: 6px var(--sp-2);
    border: 1px solid var(--accent-line, var(--line));
    border-radius: var(--rad-control);
    background: var(--accent-soft);
  }
  .alt-label {
    font-size: 11px;
    color: var(--ink-3);
    margin-bottom: 2px;
  }
  .alt-text {
    font-size: 12px;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    overflow-wrap: anywhere;
  }
  .alt-acts {
    display: flex;
    gap: 6px;
    margin-top: var(--sp-1);
  }
  .spin {
    width: 9px;
    height: 9px;
    flex: 0 0 9px;
    border-radius: 50%;
    border: 1.4px solid currentColor;
    border-top-color: transparent;
    animation: spin 650ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
