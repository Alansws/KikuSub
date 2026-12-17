<script lang="ts">
  /**
   * 「纠偏助手」外壳（2026-12-09 重做：**默认展开**）。
   *
   * 为什么改默认态：上一版只在「已有 B 稿或 AI 记录」时才自动展开，干净句收成
   * 36px 一条。结果是**新用户永远看不到这个功能能做什么**——它看起来像一行标题，
   * 而不是「点一下就能把这一句送到另一个引擎再听一遍」。用户明确要求默认展开。
   *
   * 布局也重排了，改的是「一屏能不能读懂三份证据」：
   *
   * - 标题条 = 角色声明 + 引擎状态 + 收折开关（右侧）。收折后仍是一行，点标题任处展开；
   * - 展开区不再把「三版对照」和「AI 判定」当成两张独立卡片堆叠，而是**同一列证据**：
   *   标题条自带分隔线，AI 判定直接接在 B 版下面（`SecondOpinionCard` 内部已按这个
   *   层次排），中间不再重复一层卡片边框 + 一圈 padding——1360 宽下那层边框会吃掉
   *   约 30px 的可读宽度。
   * - 收折态保留「重听 / AI判定」两个快捷按钮：高频动作不该强制展开才能点。
   *
   * 收折是**每个句子各自记住**的：手动收起一句后切到下一句会按默认（展开）显示，
   * 切回来仍是你收起的那个状态（`userToggle` 按句号存）。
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
    openArbitrationDialog,
    runArbitration,
    usesArbitrateOverride,
  } from '../../lib/arbitration.svelte';

  let { index, text }: { index: number; text: string } = $props();

  /** 手动收折状态（`null` = 用默认值：展开）。 */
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
  /** 默认展开（2026-12-09 用户要求）；只有用户主动收起才折叠。 */
  const expanded = $derived(userToggle !== 'closed');

  const readyEngine = $derived(selectedReviewEngine());
  const readyShort = $derived(selectedReviewEngineShortLabel());
  const busy = $derived(jobBusy() || bRunning);

  /** 标题条右侧的状态摘要：一眼看出这一句现在处于哪一步。 */
  const status = $derived.by(() => {
    if (arbitration.runningIndex === index) return { tone: 'busy', label: 'AI 判定中' };
    if (bRunning) return { tone: 'busy', label: '复核中' };
    if (hasB && hasArb) return { tone: 'ok', label: 'B 版 + AI 判定' };
    if (hasB) return { tone: 'ok', label: '已有 B 版' };
    if (bFailed) return { tone: 'warn', label: '复核失败' };
    if (hasArb) return { tone: 'ok', label: '已有 AI 判定' };
    return { tone: 'idle', label: '' };
  });

  // 换句重置手动收折状态：切到别的句子回到默认（展开）。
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

  function expandDialog() {
    openArbitrationDialog(index);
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
  <!-- 标题条：左边是「这是什么」，右边是「现在处于哪一步」+ 收折。
       整条都可点（不只是标题文字），因为收折开关本来就是它最可能的意图。 -->
  <div class="ra-bar">
    <button
      type="button"
      class="ra-title-btn"
      onclick={toggleOpen}
      aria-expanded={expanded}
      title={expanded ? '收起纠偏助手' : '展开三版对照与 AI 判定'}
    >
      <span class="ra-mark" aria-hidden="true"><Icon name="sparkle" size={12} /></span>
      <b>纠偏助手</b>
      {#if status.label}
        <span class="ra-status" class:busy={status.tone === 'busy'} class:ok={status.tone === 'ok'} class:warn={status.tone === 'warn'}>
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
        <!-- Stage 5：标题行只保留「展开对话」+ 折叠箭头；去掉与折叠箭头打架的「收起」。 -->
        <MacButton
          variant="ghost"
          size="sm"
          class="ra-expand arb-expand"
          onclick={expandDialog}
          title="展开多轮对话浮窗：完整历史、每轮朗读与采用"
        >
          <Icon name="sparkle" size={11} />
          <span>展开对话</span>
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
    <div class="ra-body">
      <SecondOpinionCard {index} {text} embedded />
    </div>
    <div class="ra-foot">
      <span>采用后才进历史</span>
      {#if readyShort}
        <span>可用 {readyShort} 重听</span>
      {/if}
    </div>
  {/if}
</div>

<style>
  /* 外壳就是一张 `--surface` 分组卡：标题条 + 内容。展开时不再套第二层卡片，
     所以这里的 padding 只负责和检查器其他卡片的左缘对齐。 */
  .assistant {
    margin-top: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .ra-bar {
    height: 34px;
    padding: 0 var(--sp-2) 0 5px;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  /* 展开时标题条下沿压一条发丝线：内容区与标题条是两个层次，靠线而不是靠底色区分。 */
  .assistant.expanded .ra-bar {
    box-shadow: inset 0 -1px 0 var(--line);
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
    gap: 5px;
    cursor: pointer;
    font: inherit;
    text-align: left;
  }
  /* 一枚很轻的方底托住星标：标题条本身没有底色，图标直接浮着会显得散。 */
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
  /* 状态摘要：值比角色轻一档，且允许省略——它只是「一眼知道」，不该挤掉标题 */
  .ra-status,
  .ra-hint {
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
  .ra-acts :global(.ra-expand) {
    height: 24px;
    padding: 0 6px;
    gap: var(--sp-1);
    font-size: 11px;
    color: var(--ink-2);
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
  /* 内容区：`SecondOpinionCard` 自带 0.5px 上边框 + 上内边距，这里不再叠 padding，
     否则标题条下方会出现两条线和约 8px 的空气，看起来像断了一截。 */
  .ra-body {
    min-width: 0;
  }
  /* 弱提示沉入卡片 Footer：采用口径与可用引擎只在这里说一次。 */
  .ra-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 5px var(--sp-3) 6px;
    border-top: 0.5px solid var(--line);
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
</style>
