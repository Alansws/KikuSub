<script lang="ts">
  /**
   * 「纠偏助手」折叠外壳（Phase 4 · Q7=A）：
   *
   * - 核对干净成稿时默认收折为一行 36px 紧凑快捷栏（`✦ 纠偏助手 | 重听 | AI判定 | ▾`），
   *   消除底部常驻大表单的视觉疲劳；
   * - 当本句已有第二引擎 B 稿、正在复核/判定、已有 AI 判定记录或追问对话、
   *   或用户点击任一快捷按钮时自动展开完整三版对照与 AI 判定卡片；
   * - 切换句子时自动重置手动开关：干净句保持收折，有记录的句自动展开。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import SecondOpinionCard from '../SecondOpinionCard.svelte';
  import { jobBusy } from '../../lib/jobState';
  import {
    hasAlternative,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngine,
    selectedReviewEngineShortLabel,
  } from '../../lib/secondOpinion.svelte';
  import {
    arbitration,
    arbitrationHasResult,
    arbitrationRecord,
    arbitrationThreadStale,
    loadArbitrationConfig,
    runArbitration,
    usesArbitrateOverride,
  } from '../../lib/arbitration.svelte';

  let { index, text }: { index: number; text: string } = $props();

  let userToggle = $state<'open' | 'closed' | null>(null);

  const hasB = $derived(hasAlternative(index));
  const bRunning = $derived(secondOpinion.status === 'running');
  const bFailed = $derived(secondOpinion.status === 'error' && secondOpinion.index === index);
  const hasArb = $derived(
    Boolean(arbitrationRecord(index)) ||
      arbitrationHasResult(index) ||
      arbitration.runningIndex === index ||
      Boolean(arbitration.errors[index]) ||
      arbitrationThreadStale(index),
  );
  const autoExpanded = $derived(hasB || bRunning || bFailed || hasArb);
  const expanded = $derived(
    userToggle === 'open' ? true : userToggle === 'closed' ? false : autoExpanded,
  );

  const readyEngine = $derived(selectedReviewEngine());
  const readyShort = $derived(selectedReviewEngineShortLabel());
  const busy = $derived(jobBusy() || bRunning);

  // 换句重置手动收折状态：干净句自动收折，已有记录的句自动展开
  let lastIndex = -1;
  $effect(() => {
    const cur = index;
    if (cur !== lastIndex) {
      lastIndex = cur;
      userToggle = null;
    }
  });

  // 触发复核或判定时确保面板处于展开态
  $effect(() => {
    if (bRunning || arbitration.runningIndex === index) {
      userToggle = 'open';
    }
  });

  function toggleOpen() {
    userToggle = expanded ? 'closed' : 'open';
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

<div class="assistant" class:expanded aria-label="纠偏助手">
  <div class="ra-bar">
    <button
      type="button"
      class="ra-title-btn"
      onclick={toggleOpen}
      aria-expanded={expanded}
      title={expanded ? '收起纠偏助手' : '展开三版对照与 AI 判定'}
    >
      <Icon name="sparkle" size={12} />
      <b>纠偏助手</b>
      {#if !expanded && (hasB || hasArb)}
        <span class="ra-dot" title="本句已有复核或 AI 记录"></span>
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
          title={readyEngine
            ? `用 ${readyShort} 再听这一句`
            : '展开查看或启用第二引擎复核'}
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
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        icon
        class="ra-toggle"
        onclick={toggleOpen}
        ariaExpanded={expanded}
        title={expanded ? '收起纠偏助手' : '展开纠偏助手'}
        ariaLabel={expanded ? '收起纠偏助手' : '展开纠偏助手'}
      >
        <span class="ra-chev" class:up={expanded}><Icon name="chevron-down" size={11} /></span>
      </MacButton>
    </div>
  </div>

  {#if expanded}
    <SecondOpinionCard {index} {text} embedded />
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
  .ra-title-btn b {
    font-size: var(--fs-label);
    font-weight: 600;
    letter-spacing: 0.03em;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .ra-title-btn:hover b,
  .ra-title-btn:hover {
    color: var(--ink);
  }
  .ra-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 auto;
  }
  .ra-acts {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .ra-acts :global(.ra-quick-b),
  .ra-acts :global(.ra-quick-ai) {
    height: 24px;
    padding: 0 6px;
    font-size: 11px;
    color: var(--ink-2);
  }
  .ra-acts :global(.ra-toggle) {
    width: 24px;
    height: 24px;
    color: var(--ink-3);
  }
  .ra-chev {
    display: inline-flex;
    transition: transform var(--dur-fast) var(--ease);
  }
  .ra-chev.up {
    transform: rotate(180deg);
  }
</style>
