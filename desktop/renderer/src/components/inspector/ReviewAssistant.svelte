<script lang="ts">
  /**
   * 「复核与判定」卡片外壳（2026-12-25 合并双层标题头）：
   *
   * 旧版卡片顶行写「纠偏助手」，下面又紧挨一行「三版对照 + 引擎选择」，白吃 34px 高度。
   * 现在合并成唯一顶栏：
   *   左：星标 + 「复核与判定」+ 状态短标（已有 B 版 / 复核中 / AI 判定中）；
   *   右：复核引擎下拉（展开态）+ 多轮对话图标钮 + 收折箭头。
   * 收折态保留「重听 / AI判定」快捷入口。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, SelectControl } from '../ui';
  import SecondOpinionCard from '../SecondOpinionCard.svelte';
  import { jobBusy } from '../../lib/jobState';
  import { openSettings } from '../../lib/settings/nav.svelte';
  import { charDiff } from '../../lib/textDiff';
  import { resolveAssistantMode } from '../../lib/inspectorDensity';
  import {
    alternativeText,
    hasAlternative,
    reviewEngineCandidates,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngine,
    selectedReviewEngineShortLabel,
    setReviewEngine,
  } from '../../lib/secondOpinion.svelte';
  import {
    arbitration,
    arbitrationHasResult,
    arbitrationRecord,
    arbitrationThreadStale,
    loadArbitrationConfig,
    openArbitrationDialog,
    runArbitration,
    usesArbitrateOverride,
  } from '../../lib/arbitration.svelte';

  let {
    index,
    text,
    isDirty = false,
  }: { index: number; text: string; isDirty?: boolean } = $props();

  let userToggle = $state<'open' | 'closed' | null>(null);
  let manualExpand = $state(false);

  const altText = $derived(alternativeText(index));
  const hasB = $derived(hasAlternative(index));
  const diff = $derived(charDiff(text || '', altText));
  const bRunning = $derived(secondOpinion.status === 'running');
  const bFailed = $derived(secondOpinion.status === 'error' && secondOpinion.index === index);
  const arbRunning = $derived(arbitration.runningIndex === index);
  const hasArbResult = $derived(
    Boolean(arbitrationRecord(index)) || arbitrationHasResult(index),
  );
  const hasArbError = $derived(Boolean(arbitration.errors[index]));
  const arbStale = $derived(arbitrationThreadStale(index));
  const mode = $derived(
    resolveAssistantMode({
      bRunning,
      arbRunning,
      hasB,
      diffEqual: hasB ? diff.equal : false,
      hasArbResult,
      hasArbError,
      arbThreadStale: arbStale,
      manualExpand,
    }),
  );
  const expanded = $derived(userToggle !== 'closed');

  const candidates = $derived(reviewEngineCandidates());
  const readyEngine = $derived(selectedReviewEngine());
  const readyShort = $derived(selectedReviewEngineShortLabel());
  const busy = $derived(jobBusy() || bRunning);

  const status = $derived.by(() => {
    if (arbRunning) return { tone: 'busy', label: 'AI 判定中' };
    if (bRunning) return { tone: 'busy', label: '复核中' };
    if (hasB && hasArbResult) return { tone: 'ok', label: 'B + AI' };
    if (hasArbResult) return { tone: 'ok', label: '已有判定' };
    if (hasB && !diff.equal) return { tone: 'warn', label: `${diff.hunks} 处不同` };
    if (hasB && diff.equal) return { tone: 'ok', label: '✓ 一致' };
    if (bFailed) return { tone: 'warn', label: '复核失败' };
    return { tone: 'idle', label: '' };
  });

  let lastIndex = -1;
  $effect(() => {
    const cur = index;
    if (cur !== lastIndex) {
      lastIndex = cur;
      userToggle = null;
      manualExpand = false;
    }
  });

  $effect(() => {
    if (bRunning || arbRunning) {
      userToggle = 'open';
    }
  });

  function toggleOpen() {
    userToggle = expanded ? 'closed' : 'open';
  }

  function expandDialog() {
    openArbitrationDialog(index);
  }

  function onEngineChange(event: Event) {
    const select = event.currentTarget as HTMLSelectElement;
    setReviewEngine(select.value);
  }

  function quickSecondOpinion() {
    userToggle = 'open';
    if (readyEngine && !busy) {
      void runSecondOpinion([index]);
    }
  }

  async function quickArbitrate() {
    userToggle = 'open';
    if (arbitration.runningIndex >= 0) return;
    const cfg = arbitration.config ?? (await loadArbitrationConfig());
    if (!cfg || !cfg.enabled || !cfg.base_url || !cfg.model) return;
    const override = usesArbitrateOverride(cfg);
    const keyReady = override
      ? arbitration.hasArbKey || arbitration.hasGlobalKey || Boolean(cfg.arbitrate_key_optional)
      : arbitration.hasGlobalKey || Boolean(cfg.key_optional);
    if (!keyReady) return;
    if (arbitrationThreadStale(index)) return;
    if (!arbitrationRecord(index)) {
      void runArbitration(index, { mode: 'initial' });
    }
  }
</script>

<div class="assistant" class:expanded aria-label="复核与判定">
  <div class="ra-bar">
    <button
      type="button"
      class="ra-title-btn"
      onclick={toggleOpen}
      aria-expanded={expanded}
      title={expanded ? '收起复核与判定' : '展开三版对照与 AI 判定'}
    >
      <span class="ra-mark" aria-hidden="true"><Icon name="sparkle" size={11} /></span>
      <b>复核与判定</b>
      {#if status.label}
        <span
          class="ra-status"
          class:busy={status.tone === 'busy'}
          class:ok={status.tone === 'ok'}
          class:warn={status.tone === 'warn'}
        >
          {#if status.tone === 'busy'}<span class="ra-pulse" aria-hidden="true"></span>{/if}
          {status.label}
        </span>
      {/if}
    </button>

    <div class="ra-acts">
      {#if !expanded}
        <MacButton
          variant="ghost"
          size="sm"
          class="ra-quick-b"
          onclick={quickSecondOpinion}
          disabled={busy}
          title={readyEngine ? `用 ${readyShort} 再听这一句` : '展开查看或启用第二引擎复核'}
        >
          重听
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          class="ra-quick-ai"
          onclick={quickArbitrate}
          disabled={arbitration.runningIndex >= 0}
          title="展开并用 AI 判定这一句"
        >
          AI判定
        </MacButton>
      {:else}
        {#if candidates.length && (readyEngine || hasB || bRunning)}
          <div class="ra-engine-pick">
            <SelectControl
              value={readyEngine}
              size="sm"
              selectClass="so-select"
              ariaLabel="复核引擎"
              title="选择另一引擎对照重听"
              onchange={onEngineChange}
            >
              {#if !readyEngine}
                <option value="" disabled>未就绪</option>
              {/if}
              {#each candidates as engine (engine.key)}
                <option
                  value={engine.key}
                  disabled={!engine.enabled || !engine.installed}
                  title={engine.label}
                >
                  {engine.shortLabel}{engine.enabled ? '' : ' · 已停用'}{engine.installed
                    ? ''
                    : ' · 未下载'}
                </option>
              {/each}
            </SelectControl>
          </div>
        {:else if !readyEngine && !hasB && !bRunning}
          <MacButton
            variant="ghost"
            size="sm"
            class="ra-setup-link"
            onclick={() => openSettings('engines')}
            title="前往设置启用第二引擎"
          >
            <span>启用引擎</span>
            <Icon name="chevron-right" size={10} />
          </MacButton>
        {/if}

        <IconButton
          class="ra-expand arb-expand"
          label="展开多轮对话"
          onclick={expandDialog}
        >
          <Icon name="chat" size={12} />
        </IconButton>
      {/if}

      <IconButton
        class="ra-toggle"
        label={expanded ? '收起复核与判定' : '展开复核与判定'}
        ariaExpanded={expanded}
        onclick={toggleOpen}
      >
        <span class="ra-chev" class:up={expanded}><Icon name="chevron-down" size={11} /></span>
      </IconButton>
    </div>
  </div>

  {#if expanded}
    <div class="ra-body">
      <SecondOpinionCard
        {index}
        {text}
        {mode}
        {isDirty}
        onExpandMatch={() => (manualExpand = true)}
      />
    </div>
  {/if}
</div>

<style>
  .assistant {
    margin-top: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .ra-bar {
    height: 36px;
    padding: 0 var(--sp-2) 0 var(--sp-3);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .assistant.expanded .ra-bar {
    box-shadow: inset 0 -0.5px 0 var(--line-2);
  }
  .ra-title-btn {
    flex: 1 1 auto;
    min-width: 0;
    height: 28px;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    display: inline-flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
    font: inherit;
    text-align: left;
  }
  .ra-mark {
    flex: 0 0 auto;
    width: 18px;
    height: 18px;
    border-radius: 5px;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .ra-title-btn b {
    flex: 0 0 auto;
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
  }
  .ra-status {
    flex: 0 1 auto;
    min-width: 0;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ra-status.ok {
    color: var(--accent-text);
  }
  .ra-status.warn {
    color: var(--warn);
    font-weight: 600;
  }
  .ra-status.busy {
    color: var(--ink-2);
  }
  .ra-pulse {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
    animation: ra-pulse 1.1s ease-in-out infinite;
  }
  @keyframes ra-pulse {
    0%,
    100% {
      opacity: 0.35;
      transform: scale(0.85);
    }
    50% {
      opacity: 1;
      transform: scale(1);
    }
  }
  .ra-acts {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .ra-engine-pick {
    flex: 0 0 auto;
    margin-right: 2px;
  }
  .ra-engine-pick :global(.so-select) {
    max-width: 108px;
  }
  .ra-acts :global(.ra-setup-link) {
    color: var(--accent-text);
    font-size: var(--fs-label);
    padding: 0 6px;
    gap: 2px;
  }
  .ra-acts :global(.ra-quick-b),
  .ra-acts :global(.ra-quick-ai) {
    height: 24px;
    padding: 0 6px;
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .ra-chev {
    display: inline-flex;
    transition: transform var(--dur-fast) var(--ease);
  }
  .ra-chev.up {
    transform: rotate(180deg);
  }
  .ra-body {
    min-width: 0;
  }
</style>
