<script lang="ts">
  /**
   * 多文件串行批量处理队列抽屉（Phase 8）。
   *
   * 悬浮于底栏上方右侧，展示队列项状态、当前步骤进度、失败报错、重试/移除与暂停/恢复控制。
   * 视觉严格遵循 DESIGN.md 与 app.css 语义令牌。
   */
  import Icon from './Icon.svelte';
  import { Badge, EmptyState, IconButton, MacButton } from './ui';
  import { openMedia, toast } from '../lib/store.svelte';
  import {
    BATCH_STEP_LABELS,
    batchState,
    closeBatchDrawer,
    pauseBatch,
    removeBatchItem,
    resumeBatch,
    retryBatchItem,
    type BatchStep,
  } from '../lib/batchStore.svelte';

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

  async function onTogglePause() {
    try {
      if (batchState.paused) {
        await resumeBatch();
        toast('已恢复批量队列');
      } else {
        await pauseBatch();
        toast('已暂停批量队列');
      }
    } catch (err) {
      toast(`操作失败：${(err as Error).message}`, 'error');
    }
  }

  async function onRetry(id: string) {
    try {
      await retryBatchItem(id);
      toast('已重新加入队列');
    } catch (err) {
      toast(`重试失败：${(err as Error).message}`, 'error');
    }
  }

  async function onRemove(id: string) {
    try {
      await removeBatchItem(id);
    } catch (err) {
      toast(`移除失败：${(err as Error).message}`, 'error');
    }
  }
</script>

{#if batchState.drawerOpen}
  <aside class="batch-drawer" aria-label="批量处理队列">
    <header class="bd-head">
      <div class="bd-title-row">
        <Icon name="list" size={14} />
        <h3 class="bd-title">批量队列</h3>
        <Badge tone={batchState.paused ? 'warn' : batchState.counts.running > 0 ? 'info' : 'neutral'}>
          {batchState.counts.done}/{batchState.counts.total}
        </Badge>
      </div>
      <div class="bd-actions">
        {#if batchState.counts.total > 0}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={batchState.busy}
            onclick={onTogglePause}
            title={batchState.paused ? '恢复批量队列' : '暂停批量队列'}
          >
            <Icon name={batchState.paused ? 'play' : 'pause'} size={12} />
            {batchState.paused ? '恢复' : '暂停'}
          </MacButton>
        {/if}
        <IconButton
          size="sm"
          label="关闭批量队列抽屉"
          title="关闭"
          onclick={closeBatchDrawer}
        >
          <Icon name="close" size={12} />
        </IconButton>
      </div>
    </header>

    <div class="bd-body">
      {#if !batchState.items.length}
        <EmptyState
          icon="list"
          size="panel"
          title="批量队列为空"
          text="在导入页拖入或选择多个媒体文件即可入队串行处理。"
        />
      {:else}
        <ul class="bd-list">
          {#each batchState.items as item (item.id)}
            <li class="bd-item" class:is-running={item.status === 'running'} class:is-failed={item.status === 'failed'}>
              <div class="bd-item-top">
                <span class="bd-item-title" title={item.title}>{item.title}</span>
                <Badge tone={statusTone(item.status)}>
                  {statusText(item.status, item.current_step ?? '')}
                </Badge>
              </div>

              <div class="bd-item-meta">
                <span class="bd-steps">{item.steps.map(stepLabel).join(' → ')}</span>
                {#if item.status === 'running'}
                  <span class="bd-pct">{item.percent}%</span>
                {/if}
              </div>

              {#if item.status === 'running'}
                <div class="bd-progress" aria-hidden="true">
                  <div class="bd-progress-fill" style="width: {Math.max(4, item.percent ?? 0)}%"></div>
                </div>
              {/if}

              {#if item.error}
                <p class="bd-error" title={item.error}>{item.error}</p>
              {/if}

              <div class="bd-item-ops">
                {#if item.status === 'done'}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    onclick={() => {
                      closeBatchDrawer();
                      void openMedia(item.media_path);
                    }}
                    title="在核对台打开"
                  >
                    打开工作区
                  </MacButton>
                {/if}
                {#if item.status === 'failed' || item.status === 'cancelled'}
                  <MacButton
                    variant="secondary"
                    size="sm"
                    disabled={batchState.busy}
                    onclick={() => onRetry(item.id)}
                    title="重新排队处理"
                  >
                    重试
                  </MacButton>
                {/if}
                {#if item.status !== 'running'}
                  <IconButton
                    size="sm"
                    label="移除队列项"
                    title="从队列移除"
                    disabled={batchState.busy}
                    onclick={() => onRemove(item.id)}
                  >
                    <Icon name="trash" size={12} />
                  </IconButton>
                {/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  </aside>
{/if}

<style>
  .batch-drawer {
    position: fixed;
    right: var(--sp-3);
    bottom: calc(24px + var(--sp-2));
    width: 372px;
    max-height: min(520px, calc(100vh - 96px));
    z-index: 62;
    display: flex;
    flex-direction: column;
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
  }

  .bd-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
    background: var(--surface);
  }

  .bd-title-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }

  .bd-title {
    margin: 0;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
  }

  .bd-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }

  .bd-body {
    flex: 1 1 auto;
    overflow-y: auto;
    padding: var(--sp-2);
  }

  .bd-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }

  .bd-item {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--surface);
    border: 1px solid var(--line-2);
  }

  .bd-item.is-running {
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }

  .bd-item.is-failed {
    border-color: color-mix(in srgb, var(--danger) 35%, transparent);
  }

  .bd-item-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }

  .bd-item-title {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .bd-item-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .bd-pct {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    color: var(--accent-text);
  }

  .bd-progress {
    height: 4px;
    border-radius: var(--rad-pill);
    background: var(--well);
    overflow: hidden;
  }

  .bd-progress-fill {
    height: 100%;
    background: var(--accent);
    transition: width 180ms ease;
  }

  .bd-error {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--danger);
    line-height: 1.4;
    word-break: break-word;
  }

  .bd-item-ops {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-1);
    margin-top: var(--sp-1);
  }
</style>
