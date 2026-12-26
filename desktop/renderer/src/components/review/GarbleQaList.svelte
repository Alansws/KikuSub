<script lang="ts">
  /**
   * 「高置信乱码」置顶阻断条 —— 挂载在时间轴体检列表顶部。
   * 仅在当前章节范围内存在客观乱码 error 时渲染（0 条零占位）。
   */
  import { MacButton } from '../ui';
  import { dismissGarbleItem, garble } from '../../lib/garble.svelte';
  import type { QaGarbleItem } from '../../lib/cuesApi';
  import { spanInChapter, type QaChapterRange } from '../../lib/qaView.svelte';
  import { app, jumpToCue } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';

  let { activeChapter = null }: { activeChapter?: QaChapterRange | null } = $props();

  const scopedErrors = $derived<QaGarbleItem[]>(
    activeChapter
      ? garble.errors.filter((it) => spanInChapter(it.start, it.end, activeChapter))
      : garble.errors,
  );

  function kindLabel(kind: string): string {
    if (kind === 'kana_repeat_4+') return '异常假名连复';
    if (kind === 'corrupt_or_foreign_script') return '损坏/异语种字符';
    return '高置信乱码';
  }

  function previewText(item: QaGarbleItem): string {
    if (app.mode === 'sensitive') return '（敏感模式已脱敏）';
    const raw = String(item.text ?? '').trim();
    return raw || '（无正文预览）';
  }
</script>

{#if scopedErrors.length > 0}
  <section class="garble-wrap" aria-label="高置信乱码阻断">
    <div class="garble-head">
      <span class="garble-pill">高置信乱码</span>
      <span class="garble-count">{scopedErrors.length} 条待处理</span>
    </div>
    <div class="garble-list">
      {#each scopedErrors as item (item.id || item.cue_id)}
        <article class="garble-card">
          <div class="garble-top">
            <span class="garble-idx">#{item.cue_index}</span>
            <span class="garble-tc">{tcShort(item.start)}–{tcShort(item.end)}</span>
            <span class="garble-kind">{kindLabel(item.kind)}</span>
          </div>
          <div class="garble-text" title={previewText(item)}>{previewText(item)}</div>
          <div class="garble-acts">
            <MacButton
              variant="ghost"
              size="sm"
              onclick={() => jumpToCue(Math.max(0, item.cue_index - 1))}
            >
              定位
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              disabled={garble.dismissingId === item.cue_id}
              onclick={() => void dismissGarbleItem(item.cue_id)}
            >
              {garble.dismissingId === item.cue_id ? '放行中…' : '放行'}
            </MacButton>
          </div>
        </article>
      {/each}
    </div>
  </section>
{/if}

<style>
  .garble-wrap {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line);
    background: color-mix(in oklch, var(--danger-soft, var(--fill)) 55%, transparent);
  }
  .garble-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .garble-pill {
    display: inline-flex;
    align-items: center;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--danger-soft, var(--fill));
    color: var(--danger);
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .garble-count {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .garble-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .garble-card {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-sm);
    border: 1px solid var(--line);
    background: var(--bg-panel, var(--surface));
  }
  .garble-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .garble-idx,
  .garble-tc {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .garble-kind {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--danger);
    font-weight: 500;
  }
  .garble-text {
    font-size: var(--fs-body);
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .garble-acts {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-1);
  }
</style>
