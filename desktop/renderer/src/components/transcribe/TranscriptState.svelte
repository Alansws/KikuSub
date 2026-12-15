<script lang="ts">
  import Icon from '../Icon.svelte';
  import { InsetGroup, MacButton } from '../ui';
  import {
    app,
    importSubtitleFromExport,
    importTranslationFromExport,
    setView,
    toast,
  } from '../../lib/store.svelte';
  import { altEngineLabel, deleteAltReview, dual } from '../../lib/dualReview.svelte';
  import { tcShort } from '../../lib/time';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import type { OutputTarget } from '../../lib/transcribePlan';
  import type { LastRunView } from '../../lib/transcribeTask.svelte';

  let {
    primaryEngineKey = '',
    primaryEngineLabel = '',
    target = 'primary' as OutputTarget,
    lastRun = null as LastRunView | null,
    onSuggestAlt,
    onPickAlt,
    onReplayAlt,
  }: {
    primaryEngineKey?: string;
    primaryEngineLabel?: string;
    target?: OutputTarget;
    lastRun?: LastRunView | null;
    onSuggestAlt?: (engineKey: string) => void;
    onPickAlt?: () => void;
    onReplayAlt?: () => void;
  } = $props();

  const cues = $derived(app.cues);
  const running = $derived(
    app.job?.status === 'queued' ||
      app.job?.status === 'running' ||
      app.job?.status === 'cancelling',
  );

  const primarySpanText = $derived.by(() => {
    if (!cues.length) return '';
    return `${tcShort(cues[0].start)} – ${tcShort(cues[cues.length - 1].end)}`;
  });

  const altSpanText = $derived.by(() => {
    if (!dual.cues.length) return `${dual.count} 条`;
    const first = dual.cues[0];
    const last = dual.cues[dual.cues.length - 1];
    return `${tcShort(first.start)} – ${tcShort(last.end)} · ${dual.count} 条`;
  });

  const knownMainKey = $derived(primaryEngineKey || String(app.reviewSource?.engine || ''));

  const suggest = $derived.by(() => {
    const enabled = (app.config?.engines ?? []).filter(
      (item) => item.enabled && (item.family === 'whisper' || item.family === 'qwen'),
    );
    if (!enabled.length || !knownMainKey) return null;
    return (
      enabled.find((item) => item.key !== knownMainKey && item.installed) ??
      enabled.find((item) => item.key !== knownMainKey) ??
      null
    );
  });

  function clock(seconds: number): string {
    if (!seconds) return '';
    return new Date(seconds).toLocaleTimeString('zh-CN', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  async function dropAlt() {
    if (
      !(await confirmSheet({
        title: '删除当前第二版？',
        message: '核对台不受影响。',
        confirmLabel: '删除',
        destructive: true,
      }))
    ) return;
    await deleteAltReview();
  }

  function suggestAlt() {
    if (!suggest || !onSuggestAlt) return;
    onSuggestAlt(suggest.key);
    toast(`已切到 ${suggest.label}，产出改为「第二版」；确认范围后点生成第二版`);
  }
</script>

<aside class="state" aria-label="现在的稿">
  <InsetGroup title="主稿 · 核对台">
    <div class="rail-card">
      {#if cues.length}
        <div class="rail-head">
          <span class="mark ok" aria-hidden="true"></span>
          <span class="rail-num">{cues.length}<small>条 · 主稿</small></span>
        </div>
        <div class="rail-meta">{primarySpanText}</div>
        <div class="rail-meta">
          {#if primaryEngineLabel}
            最近一版来自 {primaryEngineLabel}
          {:else}
            <span title="逐章替换选区不会改写主稿来源；以「最近一次」为准">来源未记录</span>
          {/if}
        </div>
        <div class="rail-actions">
          <MacButton variant="secondary" size="sm" onclick={() => setView('review')} disabled={running}>
            <Icon name="listcheck" size={11} />去核对台
          </MacButton>
        </div>
      {:else}
        <div class="rail-head">
          <span class="mark" aria-hidden="true"></span>
          <span class="rail-num dim">还没有<small>字幕</small></span>
        </div>
        <div class="rail-meta">转写完成后自动写进核对台。</div>
      {/if}
    </div>
  </InsetGroup>

  <InsetGroup title="第二版 · 对照">
    <div class="rail-card">
      {#if dual.exists}
        <div class="rail-head">
          <span class="mark ok" aria-hidden="true"></span>
          <span class="rail-title">{altEngineLabel()}</span>
        </div>
        <div class="rail-meta">{altSpanText}</div>
        <div class="rail-actions">
          <MacButton variant="secondary" size="sm" onclick={() => setView('dual')}>
            <Icon name="rows" size={11} />查看差异
          </MacButton>
          <MacButton variant="destructive" size="sm" onclick={dropAlt} disabled={running}>
            丢弃
          </MacButton>
        </div>
      {:else if cues.length}
        <div class="rail-head">
          <span class="mark" aria-hidden="true"></span>
          <span class="rail-num dim">还没有</span>
        </div>
        {#if target === 'alt'}
          <div class="rail-meta">产出已选「第二版」，确认引擎与范围后即可生成。</div>
        {:else if target === 'both'}
          <div class="rail-meta">「两版一起」将同时生成第二版。</div>
        {:else}
          <div class="rail-meta">换用另一个引擎转写同一段，逐句对照差异。</div>
          <div class="rail-actions">
            {#if suggest}
              <MacButton variant="secondary" size="sm" onclick={suggestAlt}>
                用 {suggest.label} 生成第二版
              </MacButton>
            {:else}
              <MacButton variant="secondary" size="sm" onclick={onPickAlt}>
                把产出改为「第二版」
              </MacButton>
            {/if}
          </div>
        {/if}
      {:else}
        <div class="rail-head">
          <span class="mark" aria-hidden="true"></span>
          <span class="rail-num dim">还没有</span>
        </div>
        <div class="rail-meta">先有一版主稿，第二版才有东西可对照。</div>
        <div class="rail-actions">
          <MacButton variant="secondary" size="sm" onclick={() => setView('dual')}>
            打开双引擎复核
          </MacButton>
        </div>
      {/if}
    </div>
  </InsetGroup>

  {#if lastRun}
    <InsetGroup title="最近一次">
      <div class="rail-card">
        <div class="rail-head">
          <span class="rail-line">{lastRun.engineLabel} · {lastRun.targetText}</span>
          {#if lastRun.at}<span class="at">{clock(lastRun.at)}</span>{/if}
        </div>
        <div class="rail-meta">{lastRun.rangeText} · {lastRun.countText}</div>
        {#if lastRun.canReplay && onReplayAlt}
          <div class="rail-actions">
            <MacButton variant="secondary" size="sm" onclick={onReplayAlt} disabled={running}>
              <Icon name="refresh" size={11} />作为第二版重跑这段
            </MacButton>
          </div>
        {/if}
      </div>
    </InsetGroup>
  {/if}

  <InsetGroup title="已有字幕">
    <div class="rail-card">
      <div class="rail-meta">不重新转写，直接把原文或逐条对齐译文导入核对台。</div>
      <div class="rail-actions col">
        <MacButton
          variant="secondary"
          size="sm"
          onclick={importSubtitleFromExport}
          disabled={!app.connected || running}
          title="导入 .srt / .vtt / .ass 字幕作为核对基线；支持直接导入双语字幕，自动拆为原文 + 译文两轨"
        >
          <Icon name="doc" size={11} />导入原文
        </MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => void importTranslationFromExport()}
          disabled={!app.connected || running || !cues.length}
          title={cues.length ? '选择与当前原文逐条对齐的译文' : '先导入原文字幕，再导入译文'}
        >
          <Icon name="quote" size={11} />导入译文
        </MacButton>
      </div>
    </div>
  </InsetGroup>
</aside>

<style>
  /* 紧凑摘要（Stage 4B）：右栏吸顶后要在常见窗口高度里尽量一屏放下四组卡片。 */
  .state {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }

  .rail-card {
    padding: var(--sp-2) var(--sp-3) var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }

  .rail-head {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .at {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .mark {
    width: 6px;
    height: 6px;
    flex: 0 0 6px;
    border-radius: 50%;
    background: var(--well-hover);
  }
  .mark.ok {
    background: var(--success);
  }

  .rail-num {
    font-size: 20px;
    line-height: 26px;
    font-weight: 600;
    letter-spacing: -0.02em;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .rail-num small {
    font-size: 11px;
    font-weight: 450;
    color: var(--ink-3);
    margin-left: 5px;
    letter-spacing: 0;
  }
  .rail-num.dim {
    font-size: 14px;
    line-height: 20px;
    font-weight: 500;
    color: var(--ink-3);
    letter-spacing: 0;
  }

  .rail-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .rail-line {
    font-size: 12.5px;
    font-weight: 550;
    line-height: 18px;
    color: var(--ink);
  }
  .rail-meta {
    font-size: 11.5px;
    line-height: 1.5;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .rail-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    margin-top: var(--sp-1);
  }
  /**
   * P2-2（2026-12 前端优化）：两个导入按钮原来是**拉满全宽的细边框竖排方框**，
   * 看着像输入框不像按钮。现在改成**一行两列**的紧凑填充按钮，
   * 高 28px、并排、等宽。
   */
  .rail-actions.col {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-2);
    align-items: center;
  }
  .rail-actions.col :global(.ui-btn) {
    justify-content: center;
    height: 28px;
  }
</style>
