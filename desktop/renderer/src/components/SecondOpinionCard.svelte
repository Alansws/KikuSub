<script lang="ts">
  /**
   * 「三版对照」卡片（右侧检查器）。
   *
   * 嵌入 `ReviewAssistant` 时复用上方统一顶栏（消除重复的双层标题头），
   * 三版的朗读按钮直接共享上方听觉坞选定的引擎（系统 / ZONOS3 极速 / OmniVoice 高保真）与音色。
   */
  import Icon from './Icon.svelte';
  import ArbitrationCard from './ArbitrationCard.svelte';
  import CopyTextButton from './CopyTextButton.svelte';
  import { Badge, InfoTooltip, MacButton, SelectControl } from './ui';
  import { jobBusy } from '../lib/jobState';
  import {
    app,
    speakCue,
    speakTextTagged,
    stopTts,
    tts,
  } from '../lib/store.svelte';
  import { activeTtsSummary } from '../lib/ttsStore.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import {
    adoptAlternative,
    alternativeText,
    cancelSecondOpinion,
    currentEngineLabel,
    currentEngineShortLabel,
    hasAlternative,
    resultEngineLabel,
    retrySecondOpinion,
    reviewEngineCandidates,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngine,
    selectedReviewEngineLabel,
    selectedReviewEngineShortLabel,
    setReviewEngine,
  } from '../lib/secondOpinion.svelte';
  import { charDiff } from '../lib/textDiff';
  import {
    arbitration,
    hasArbitration,
    loadArbitrationConfig,
    runArbitration,
    takeAutoArbitrationKey,
  } from '../lib/arbitration.svelte';

  let {
    index,
    text,
    embedded = false,
  }: { index: number; text: string; embedded?: boolean } = $props();

  const altText = $derived(alternativeText(index));
  const has = $derived(hasAlternative(index));
  const diff = $derived(charDiff(text || '', altText));
  const candidates = $derived(reviewEngineCandidates());
  const readyEngine = $derived(selectedReviewEngine());
  const readyLabel = $derived(selectedReviewEngineLabel());
  const readyShort = $derived(selectedReviewEngineShortLabel());
  const currentLabel = $derived(currentEngineLabel());
  const altLabel = $derived(resultEngineLabel() || readyLabel || '另一引擎');
  const running = $derived(secondOpinion.status === 'running');
  const failed = $derived(secondOpinion.status === 'error' ? secondOpinion.error : '');
  const busy = $derived(jobBusy() || running);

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
  const playingCurrent = $derived(tts.playing && !tts.tag && tts.index === index);
  const loadingCurrent = $derived(tts.loading && !tts.tag && tts.index === index);
  const playingAlt = $derived(tts.playing && tts.tag === tagAlt);
  const loadingAlt = $derived(tts.loading && tts.tag === tagAlt);

  const ttsSummary = $derived(activeTtsSummary());
  const ttsBlocked = $derived(!tts.loaded || !tts.available || !ttsSummary.ready);
  const ttsTitle = $derived.by(() => {
    if (!tts.loaded) return '正在读取朗读音色…';
    if (!ttsSummary.ready) return ttsSummary.reason || '当前朗读引擎未就绪';
    return `用「${ttsSummary.engineFull} · ${ttsSummary.voiceLabel}」朗读`;
  });

  const engineHint = $derived.by(() => {
    if (readyEngine) return '';
    if (!candidates.length) {
      return '当前稿没有可复核的同语种引擎：到「设置 → 转写引擎」启用另一个同语种引擎。';
    }
    const detail = candidates
      .map((engine) => {
        if (!engine.enabled) return `${engine.label}（已停用）`;
        if (!engine.installed) return `${engine.label}（未下载）`;
        return engine.label;
      })
      .join(' / ');
    return `${detail} 还不能用：到「设置 → 转写引擎」启用并下载模型。`;
  });

  const tip = $derived.by(() => {
    const target = readyLabel || '另一个引擎';
    return `把这一句送给「${target}」再听一遍；采用后才进历史。`;
  });

  const retryLabel = $derived.by(() => {
    if (!secondOpinion.engine || !readyEngine) return '再听一遍';
    return secondOpinion.engine === readyEngine ? '再听一遍' : '换引擎重听';
  });

  function onEngineChange(event: Event) {
    const select = event.currentTarget as HTMLSelectElement;
    setReviewEngine(select.value);
  }

  function run() {
    void runSecondOpinion([index]);
  }

  function retry() {
    retrySecondOpinion();
  }

  function adopt() {
    void adoptAlternative(index);
  }

  function speakCurrent() {
    if (playingCurrent || loadingCurrent) {
      stopTts();
      return;
    }
    void speakCue(index);
  }

  function speakAlt() {
    if (playingAlt || loadingAlt) {
      stopTts();
      return;
    }
    void speakTextTagged(altText || '', tagAlt);
  }
</script>

<section class="second-opinion" class:embedded aria-label="三版对照">
  {#if !readyEngine && !has && !running}
    {#if !embedded}
      <div class="so-head so-collapsed">
        <b>三版对照</b>
        <InfoTooltip text={engineHint} placement="top" label="第二引擎说明" />
        <MacButton
          variant="ghost"
          size="sm"
          class="so-setup-link"
          onclick={() => openSettings('engines')}
          title="到「设置 → 转写引擎」启用并下载一个与当前稿同语种的引擎"
        >
          <span>启用第二引擎</span>
          <Icon name="chevron-right" size={10} />
        </MacButton>
      </div>
    {:else}
      <p class="so-tip">{engineHint}</p>
    {/if}
  {:else}
    {#if !embedded}
      <div class="so-head">
        <b>三版对照</b>
        <InfoTooltip text={tip} placement="top" label="三版对照说明" />
        <div class="so-pick">
          {#if candidates.length}
            <SelectControl
              value={readyEngine}
              size="sm"
              selectClass="so-select"
              ariaLabel="复核引擎"
              title="选一个引擎当「另一个引擎」"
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
          {/if}
        </div>
      </div>
    {/if}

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
      <div class="so-stage">
        {#if secondOpinion.stage}{secondOpinion.stage}{:else}正在用 {readyShort || '另一引擎'} 复核…{/if}
      </div>
      <div class="so-actions">
        <MacButton variant="ghost" size="sm" onclick={() => cancelSecondOpinion()}>取消</MacButton>
      </div>
    {:else if has}
      {#if !diff.equal && text.trim() && altText.trim()}
        <div class="so-legend" aria-label="差异图例">
          <span class="lg-item"><i class="lg-sw del" aria-hidden="true"></i>仅当前稿</span>
          <span class="lg-item"><i class="lg-sw ins" aria-hidden="true"></i>仅另一引擎</span>
        </div>
      {/if}

      <div class="so-pair">
        <article class="so-card current">
          <div class="so-card-head">
            <span class="so-engine" title={currentLabel}>
              <i class="so-dot" aria-hidden="true"></i>
              <b class="so-role">当前稿</b>
              <span class="so-name">{currentEngineShortLabel()}</span>
            </span>
            <MacButton
              variant="ghost"
              size="sm"
              active={playingCurrent}
              class="so-tts"
              onclick={speakCurrent}
              disabled={ttsBlocked}
              title={loadingCurrent ? '再点一次取消生成' : ttsTitle}
              ariaLabel={playingCurrent || loadingCurrent ? '停止朗读当前稿' : '朗读当前稿'}
            >
              {#if loadingCurrent}
                <span class="spin"></span><span>生成中</span>
              {:else if playingCurrent}
                <Icon name="stop" size={10} /><span>停止</span>
              {:else}
                <Icon name="speaker" size={11} /><span>朗读</span>
              {/if}
            </MacButton>
            <CopyTextButton text={text} title="复制当前稿这句文本" />
          </div>
          <div class="so-text" class:blank={!text}>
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
        </article>

        <article class="so-card alt">
          <div class="so-card-head">
            <span class="so-engine alt" title={altLabel}>
              <i class="so-dot" aria-hidden="true"></i>
              <b class="so-role">另一引擎</b>
              <span class="so-name">{readyShort}</span>
            </span>
            {#if !text.trim() && !altText.trim()}
              <Badge tone="ok">两版均无内容</Badge>
            {:else if diff.equal}
              <Badge tone="ok">两版一致</Badge>
            {:else}
              <Badge tone="warn">{diff.hunks} 处不同</Badge>
            {/if}
            <MacButton
              variant="ghost"
              size="sm"
              active={playingAlt}
              class="so-tts"
              onclick={speakAlt}
              disabled={ttsBlocked}
              title={loadingAlt ? '再点一次取消生成' : ttsTitle}
              ariaLabel={playingAlt || loadingAlt ? '停止朗读另一引擎稿' : '朗读另一引擎稿'}
            >
              {#if loadingAlt}
                <span class="spin"></span><span>生成中</span>
              {:else if playingAlt}
                <Icon name="stop" size={10} /><span>停止</span>
              {:else}
                <Icon name="speaker" size={11} /><span>朗读</span>
              {/if}
            </MacButton>
            <CopyTextButton text={altText} title="复制另一引擎这句文本" />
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
      </div>

      <!-- 主按钮遵循 DESIGN.md 反模式 20 固定居右 -->
      <div class="so-actions">
        <MacButton
          variant="secondary"
          size="sm"
          onclick={retry}
          disabled={busy || !readyEngine}
          title={readyLabel ? `用 ${readyLabel} 重新听这一句` : '没有可用的复核引擎'}
        >{retryLabel}</MacButton>
        <MacButton
          variant="primary"
          size="sm"
          onclick={adopt}
          disabled={!altText.trim()}
          title={!altText.trim()
            ? '另一引擎没有识别到内容'
            : '把 B 版写回当前字幕（采用后才进历史，可 ⌘Z 撤销）'}
        >采用 B 版</MacButton>
      </div>
    {:else}
      {#if failed}
        <div class="so-tip warn">{failed}</div>
      {/if}
      <div class="so-idle-row">
        <MacButton
          variant="secondary"
          size="sm"
          class="so-run"
          onclick={run}
          disabled={busy}
          title={busy
            ? '有任务在跑，结束后再复核'
            : `把这一句送给 ${readyLabel} 再听一遍`}
        >
          <Icon name="wave" size={12} />
          <span>{failed ? '重试听写' : '用另一引擎重听'}</span>
        </MacButton>
        <span class="so-idle-note">采用后才进历史</span>
      </div>
    {/if}
  {/if}

  <ArbitrationCard {index} textA={text} textB={altText} bAttempted={has} />
</section>

<style>
  .second-opinion {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    margin-top: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border: 0;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .second-opinion.embedded {
    margin-top: 0;
    padding: var(--sp-2) var(--sp-3) var(--sp-3);
    border-top: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }

  .so-head {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .so-head b {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 16px;
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .so-head.so-collapsed :global(.so-setup-link) {
    margin-left: auto;
    color: var(--accent-text);
    font-size: var(--fs-label);
    padding: 0 6px;
    gap: 2px;
  }
  .so-pick {
    flex: 0 0 auto;
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .so-pick :global(.so-select) {
    max-width: 132px;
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
  .so-stage {
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 15px;
  }

  .so-tip {
    margin: 0;
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 1.5;
  }
  .so-tip.warn {
    color: var(--danger);
  }

  .so-idle-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .so-idle-note {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .so-pair {
    display: flex;
    flex-direction: column;
  }
  .so-card {
    padding: 2px 0 var(--sp-1);
    border: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
    min-width: 0;
  }
  .so-card + .so-card {
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-2);
    margin-top: var(--sp-1);
  }
  .so-card-head {
    display: flex;
    align-items: center;
    gap: 6px;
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
    color: var(--ink-2);
  }
  .so-name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .so-engine.alt .so-role {
    color: var(--accent-text);
  }
  .so-dot {
    flex: none;
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--ink-3);
  }
  .so-engine.alt .so-dot {
    background: var(--accent);
  }

  .so-card-head :global(.so-tts) {
    height: 22px;
    font-size: var(--fs-label);
  }
  .so-card-head :global(.so-tts .spin) {
    width: 9px;
    height: 9px;
    border-width: 1.4px;
  }

  .so-text {
    font-family: var(--font-cue);
    font-size: 14.5px;
    line-height: 1.5;
    font-weight: 500;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    letter-spacing: -0.01em;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .so-card.alt .so-text {
    font-size: 13.5px;
    line-height: 1.55;
    font-weight: 450;
    color: var(--ink-2);
  }
  .so-legend {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
  }
  .lg-item {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    white-space: nowrap;
  }
  .lg-sw {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 2px;
  }
  .lg-sw.del {
    background: color-mix(in srgb, var(--danger) 22%, transparent);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--danger) 40%, transparent);
  }
  .lg-sw.ins {
    background: color-mix(in srgb, var(--success) 26%, transparent);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--success) 40%, transparent);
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

  .so-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-2);
  }
  :global(.so-run) {
    align-self: flex-start;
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
