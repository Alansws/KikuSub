<script lang="ts">
  /**
   * 「三版对照」卡片（议题二 · Phase 2 瘦身重构）：
   *
   * - 砍掉非 `embedded` 死分支、独立图例行、重复「当前稿」卡头及重复的「朗读 / 复制」按钮；
   * - 严格按 `mode`（`running` / `compact` / `match` / `diff` / `full`）自适应密度；
   * - 任意时刻通过 `resolvePrimaryAction()` 确保全检查器最多 1 颗 `primary` 实心蓝主按钮；
   * - B 版行头改用 22px 图标按钮（朗读 / 复制），腾出宽度给引擎名与徽标。
   */
  import Icon from './Icon.svelte';
  import ArbitrationCard from './ArbitrationCard.svelte';
  import CopyTextButton from './CopyTextButton.svelte';
  import { Badge, IconButton, MacButton } from './ui';
  import { jobBusy } from '../lib/jobState';
  import { app, speakTextTagged, stopTts, tts } from '../lib/store.svelte';
  import { activeTtsSummary } from '../lib/ttsStore.svelte';
  import {
    adoptAlternative,
    alternativeText,
    cancelSecondOpinion,
    hasAlternative,
    resultEngineLabel,
    retrySecondOpinion,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngine,
    selectedReviewEngineLabel,
    selectedReviewEngineShortLabel,
  } from '../lib/secondOpinion.svelte';
  import { charDiff } from '../lib/textDiff';
  import { canAdopt, classifyText } from '../lib/arbitration';
  import {
    arbitration,
    arbitrationRecord,
    hasArbitration,
    loadArbitrationConfig,
    runArbitration,
    takeAutoArbitrationKey,
  } from '../lib/arbitration.svelte';
  import { resolvePrimaryAction, type AssistantMode } from '../lib/inspectorDensity';

  let {
    index,
    text,
    mode = 'compact',
    isDirty = false,
    onExpandMatch,
  }: {
    index: number;
    text: string;
    mode?: AssistantMode;
    isDirty?: boolean;
    onExpandMatch?: () => void;
  } = $props();

  const altText = $derived(alternativeText(index));
  const has = $derived(hasAlternative(index));
  const diff = $derived(charDiff(text || '', altText));
  const readyEngine = $derived(selectedReviewEngine());
  const readyLabel = $derived(selectedReviewEngineLabel());
  const readyShort = $derived(selectedReviewEngineShortLabel());
  const altLabel = $derived(resultEngineLabel() || readyLabel || '另一引擎');
  const altShort = $derived(readyShort || altLabel);
  const running = $derived(secondOpinion.status === 'running');
  const failed = $derived(
    secondOpinion.status === 'error' && secondOpinion.index === index ? secondOpinion.error : '',
  );
  const busy = $derived(jobBusy() || running);

  const arbRec = $derived(arbitrationRecord(index));
  const arbMatch = $derived(arbRec ? classifyText(text, altText, arbRec.text) : 'third');
  const canAdoptAi = $derived(Boolean(arbRec && canAdopt(arbMatch)));
  const hasAdoptableB = $derived(Boolean(has && altText.trim() && !diff.equal));
  const primaryAction = $derived(
    resolvePrimaryAction({ isDirty, canAdoptAi, hasAdoptableB }),
  );

  // 自动判定（保持既有开关语义不变）
  $effect(() => {
    const cfg = arbitration.config;
    if (!cfg) {
      void loadArbitrationConfig();
      return;
    }
    if (!cfg.auto_arbitrate || !cfg.enabled) return;
    if (secondOpinion.status !== 'done' || !has) return;
    const cue = app.cues[index];
    if (!cue) return;
    const a = (text || '').trim();
    const b = (altText || '').trim();
    if (!a || !b || a === b) return;
    if (hasArbitration(index) || arbitration.runningIndex >= 0) return;
    const key = `${app.media?.id || ''}:${index}:${cue.start}:${cue.end}:${b}`;
    if (!takeAutoArbitrationKey(key)) return;
    void runArbitration(index, { mode: 'auto' });
  });

  const tagAlt = $derived(`so:${index}:alt`);
  const playingAlt = $derived(tts.playing && tts.tag === tagAlt);
  const loadingAlt = $derived(tts.loading && tts.tag === tagAlt);
  const ttsSummary = $derived(activeTtsSummary());
  const ttsBlocked = $derived(!tts.loaded || !tts.available || !ttsSummary.ready);
  const ttsTitle = $derived.by(() => {
    if (!tts.loaded) return '正在读取朗读音色…';
    if (!ttsSummary.ready) return ttsSummary.reason || '当前朗读引擎未就绪';
    return `用「${ttsSummary.engineFull} · ${ttsSummary.voiceLabel}」朗读`;
  });

  const retryLabel = $derived.by(() => {
    if (!secondOpinion.engine || !readyEngine) return '再听';
    return secondOpinion.engine === readyEngine ? '再听' : '重听';
  });

  function run() {
    void runSecondOpinion([index]);
  }

  function retry() {
    retrySecondOpinion();
  }

  function adopt() {
    void adoptAlternative(index);
  }

  function speakAlt() {
    if (playingAlt || loadingAlt) {
      stopTts();
      return;
    }
    void speakTextTagged(altText || '', tagAlt);
  }
</script>

<section class="second-opinion embedded" aria-label="三版对照">
  {#if running}
    <div
      class="so-progress"
      role="progressbar"
      aria-label="复核进度"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(secondOpinion.ratio * 100)}
    >
      <i style="width:{Math.round(secondOpinion.ratio * 100)}%"></i>
    </div>
    <div class="so-stage-row">
      <span class="so-stage">
        {#if secondOpinion.stage}{secondOpinion.stage}{:else}正在用 {altShort} 复核…{/if}
      </span>
      <MacButton variant="ghost" size="sm" onclick={() => cancelSecondOpinion()}>取消</MacButton>
    </div>
  {:else if mode === 'match'}
    <div class="so-match-bar" role="status">
      <span class="so-match-text">
        <Icon name="check" size={11} />
        <span>与 {altShort} 识别完全一致</span>
      </span>
      <div class="so-match-acts">
        <MacButton
          variant="ghost"
          size="sm"
          onclick={retry}
          disabled={busy || !readyEngine}
          title={readyLabel ? `用 ${readyLabel} 重新听这一句` : '没有可用的复核引擎'}
        >
          {retryLabel}
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          onclick={() => onExpandMatch?.()}
          title="展开查看 B 版与 AI 判定"
        >
          展开
        </MacButton>
      </div>
    </div>
  {:else if has && (mode === 'diff' || mode === 'full')}
    <!-- 精简 A 差异条（不重复卡头、朗读、复制） -->
    {#if !diff.equal}
      <div class="so-a-line" aria-label="当前稿差异">
        <span class="so-a-tag">当前</span>
        <div class="so-a-text" class:blank={!text}>
          {#if text}
            {#each diff.ops as op, i (i)}
              {#if op.op === 'eq'}
                {op.text}
              {:else if op.op === 'del'}
                <mark class="del" title="只在当前稿里出现">{op.text}</mark>
              {/if}
            {/each}
          {:else}
            <span class="placeholder">∅</span>
          {/if}
        </div>
      </div>
    {/if}

    <!-- B 版微头 + 正文 -->
    <article class="so-card alt">
      <div class="so-card-head">
        <span class="so-engine alt" title={altLabel}>
          <i class="so-dot" aria-hidden="true"></i>
          <b class="so-role">{altShort}</b>
        </span>
        {#if !text.trim() && !altText.trim()}
          <Badge tone="ok">两版均无内容</Badge>
        {:else if diff.equal}
          <Badge tone="ok">一致</Badge>
        {:else}
          <Badge tone="warn">{diff.hunks} 处不同</Badge>
        {/if}
        <IconButton
          class="so-ico-btn"
          active={playingAlt}
          disabled={ttsBlocked}
          label={playingAlt || loadingAlt ? '停止朗读 B 版' : '朗读 B 版'}
          onclick={speakAlt}
        >
          {#if loadingAlt}
            <span class="spin"></span>
          {:else if playingAlt}
            <Icon name="stop" size={10} />
          {:else}
            <Icon name="speaker" size={11} />
          {/if}
        </IconButton>
        <CopyTextButton text={altText} iconOnly title="复制 B 版文本" />
        {#if mode === 'full' && hasAdoptableB}
          <MacButton
            variant="ghost"
            size="sm"
            class="so-use-b"
            onclick={adopt}
            title="把 B 版写回当前字幕（⌘Z 可撤销）"
          >
            用 B
          </MacButton>
        {/if}
      </div>
      <div class="so-text" class:blank={!altText}>
        {#if altText}
          {#each diff.ops as op, i (i)}
            {#if op.op === 'eq'}
              {op.text}
            {:else if op.op === 'ins'}
              <mark class="ins" title="只在另一引擎稿里出现">{op.text}</mark>
            {/if}
          {/each}
        {:else}
          <span class="placeholder">∅</span>
        {/if}
      </div>
    </article>

    <!-- AI 判定区（在 diff 态下紧接单行动作条） -->
    <ArbitrationCard
      {index}
      textA={text}
      textB={altText}
      bAttempted={has}
      {primaryAction}
      {mode}
      onRetryB={readyEngine ? retry : undefined}
      onAdoptB={mode === 'diff' && hasAdoptableB ? adopt : undefined}
      adoptBDisabled={busy}
    />
  {:else}
    <!-- compact 态（无 B 版、无 AI 结果，或 B 失败） -->
    {#if failed}
      <div class="so-tip warn">{failed}</div>
    {/if}
    <ArbitrationCard
      {index}
      textA={text}
      textB={altText}
      bAttempted={has}
      {primaryAction}
      {mode}
      compactLead
      onRunB={readyEngine ? run : undefined}
      bRunLabel={failed ? '重试听写' : `用 ${readyShort || '另一引擎'} 重听`}
      bRunDisabled={busy}
      bRunTitle={busy
        ? '有任务在跑，结束后再复核'
        : `把这一句送给 ${readyLabel} 再听一遍`}
    />
  {/if}
</section>

<style>
  .second-opinion {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 6px var(--sp-3) var(--sp-2);
    background: transparent;
    min-width: 0;
  }

  .so-progress {
    height: 3px;
    border-radius: 2px;
    background: var(--line-2);
    overflow: hidden;
  }
  .so-progress i {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 0.12s linear;
  }
  .so-stage-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .so-stage {
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 15px;
  }
  .so-tip {
    margin: 0;
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 1.45;
  }
  .so-tip.warn {
    color: var(--danger);
  }

  /* 两版一致：30px 绿色安心条 */
  .so-match-bar {
    height: 30px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 0 2px;
    min-width: 0;
  }
  .so-match-text {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--success);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .so-match-acts {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }

  /* 精简 A 差异条（不重复卡头/朗读/复制） */
  .so-a-line {
    display: flex;
    align-items: baseline;
    gap: 6px;
    padding: 1px 0 5px;
    border-bottom: 0.5px solid var(--line-2);
    min-width: 0;
  }
  .so-a-tag {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .so-a-text {
    flex: 1 1 auto;
    min-width: 0;
    font-family: var(--font-cue);
    font-size: 13px;
    line-height: 1.45;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
    -webkit-user-select: text;
  }
  .so-a-text.blank {
    color: var(--ink-3);
  }

  .so-card {
    min-width: 0;
  }
  .so-card-head {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    margin-bottom: 2px;
  }
  .so-engine {
    flex: 1 1 auto;
    min-width: 0;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    overflow: hidden;
    white-space: nowrap;
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
  }
  .so-role {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--accent-text);
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .so-dot {
    flex: none;
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
  }
  .so-card-head :global(.so-ico-btn) {
    flex: 0 0 auto;
    width: 22px;
    height: 22px;
  }
  .so-card-head :global(.so-use-b) {
    flex: 0 0 auto;
    height: 20px;
    padding: 0 6px;
    font-size: var(--fs-label);
    color: var(--accent-text);
  }

  .so-text {
    font-family: var(--font-cue);
    font-size: 13.5px;
    line-height: 1.48;
    font-weight: 450;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    letter-spacing: -0.01em;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .so-text.blank {
    color: var(--ink-3);
    font-weight: 400;
  }
  .placeholder {
    color: color-mix(in srgb, var(--ink-3) 60%, transparent);
  }
  mark {
    border-radius: 2px;
    padding: 0 1px;
    color: inherit;
  }
  mark.del {
    background: color-mix(in srgb, var(--danger) 20%, transparent);
    text-decoration: line-through;
    text-decoration-color: color-mix(in srgb, var(--danger) 60%, transparent);
    text-decoration-thickness: 1px;
  }
  mark.ins {
    background: color-mix(in srgb, var(--success) 26%, transparent);
  }

  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: so-spin 650ms linear infinite;
  }
  @keyframes so-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
