<script lang="ts">
  /**
   * 单句 AI 判定卡片（议题二 · Phase 2 瘦身重构）：
   *
   * - 未配 AI 态彻底消灭常驻黄色「AI 优化未启用」刷屏，收敛为 `+ 线索 / 外部 AI` 入口；
   * - 线索框默认折叠为 `+ 线索` / `+ 追问`，点击或有未发送草稿时原地展开；
   * - AI 理由默认最多 2 行，点击展开全文；
   * - 遵循 `primaryAction` 裁决，全检查器最多 1 颗 `variant="primary"` 主按钮；
   * - 保留既有测试稳定类名：`arb-card / arb-text / arb-badge / arb-actions / arb-run / arb-hint`。
   */
  import { onDestroy, tick } from 'svelte';
  import Icon from './Icon.svelte';
  import CopyTextButton from './CopyTextButton.svelte';
  import { Badge, IconButton, MacButton } from './ui';
  import {
    arbitration,
    arbitrationDraft,
    arbitrationHasResult,
    arbitrationMessages,
    arbitrationRecord,
    arbitrationThreadStale,
    arbitrateModelName,
    adoptArbitration,
    cancelArbitration,
    copyArbitrationForExternal,
    loadArbitrationConfig,
    rejudgeArbitration,
    resetArbitrationThread,
    runArbitration,
    sendArbitrationFollowUp,
    setArbitrationDraft,
    usesArbitrateOverride,
  } from '../lib/arbitration.svelte';
  import {
    MAX_HINT_CHARS,
    adoptLabel,
    arbitrationButtonLabel,
    canAdopt,
    classifyText,
    contextFor,
    hasFollowUpHistory,
    rejudgeButtonLabel,
    type ArbitrationMatch,
  } from '../lib/arbitration';
  import { charDiff } from '../lib/textDiff';
  import { app, speakTextTagged, stopTts, tts } from '../lib/store.svelte';
  import { activeTtsSummary } from '../lib/ttsStore.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import type { AssistantMode, PrimaryAction } from '../lib/inspectorDensity';

  let {
    index,
    textA,
    textB,
    bAttempted = false,
    primaryAction = 'none',
    mode = 'compact',
    compactLead = false,
    onRunB,
    bRunLabel = '重听',
    bRunDisabled = false,
    bRunTitle = '',
    onRetryB,
    onAdoptB,
    adoptBDisabled = false,
  }: {
    index: number;
    textA: string;
    textB: string;
    bAttempted?: boolean;
    primaryAction?: PrimaryAction;
    mode?: AssistantMode;
    compactLead?: boolean;
    onRunB?: () => void;
    bRunLabel?: string;
    bRunDisabled?: boolean;
    bRunTitle?: string;
    onRetryB?: () => void;
    onAdoptB?: () => void;
    adoptBDisabled?: boolean;
  } = $props();

  let hintExpanded = $state(false);
  let noteExpanded = $state(false);

  const cfg = $derived(arbitration.config);
  const record = $derived(arbitrationRecord(index));
  const running = $derived(arbitration.runningIndex === index);
  const busyElsewhere = $derived(
    arbitration.runningIndex >= 0 && arbitration.runningIndex !== index,
  );
  const error = $derived(arbitration.errors[index] || '');
  const override = $derived(usesArbitrateOverride(cfg));
  const modelName = $derived(arbitrateModelName(cfg) || 'AI');
  const match: ArbitrationMatch = $derived(
    record ? classifyText(textA, textB, record.text) : 'third',
  );
  const draft = $derived(arbitrationDraft(index));
  const messages = $derived(arbitrationMessages(index));
  const hasResult = $derived(arbitrationHasResult(index) || Boolean(record));
  const hasHistory = $derived(hasFollowUpHistory(messages));
  const stale = $derived(arbitrationThreadStale(index));
  const bEmpty = $derived(bAttempted && !textB.trim());
  const runLabel = $derived(
    arbitrationButtonLabel({ textA, textB, hint: draft, hasRecord: hasResult }),
  );
  const mainLabel = $derived(hasResult ? rejudgeButtonLabel(hasHistory) : runLabel);
  const mainTitle = $derived.by(() => {
    if (!hasResult) return '按当前线索与上下文判定（消耗模型额度）';
    if (hasHistory) return '清空追问并按当前线索重新判定';
    return '按当前线索重新判定';
  });
  const context = $derived(contextFor(app.cues, index));
  const hasMaterials = $derived(
    Boolean(
      textA.trim() ||
        textB.trim() ||
        draft.trim() ||
        hasResult ||
        context.before.length ||
        context.after.length,
    ),
  );
  const canSendFollowUp = $derived(
    Boolean(hasResult && draft.trim() && !running && !busyElsewhere && !stale),
  );

  const configured = $derived(Boolean(cfg?.base_url && cfg?.model));
  const keyReady = $derived(
    override
      ? arbitration.hasArbKey || arbitration.hasGlobalKey || Boolean(cfg?.arbitrate_key_optional)
      : arbitration.hasGlobalKey || Boolean(cfg?.key_optional),
  );
  const setupHint = $derived.by(() => {
    if (!cfg) return arbitration.configLoading ? '正在读取 AI 配置…' : arbitration.configError;
    if (!cfg.enabled) return 'AI 优化未启用';
    if (!configured) return '还没有配置 AI 服务';
    if (!keyReady) return override ? '单句判定模型还没有配置 Key' : '还没有配置 API Key';
    return '';
  });

  const showHintBox = $derived(hintExpanded || Boolean(draft.trim()));
  const diff = $derived(charDiff(textA || '', record?.text || ''));
  const tag = $derived(`arb:${index}`);
  const playing = $derived(tts.playing && tts.tag === tag);
  const loading = $derived(tts.loading && tts.tag === tag);
  const ttsSummary = $derived(activeTtsSummary());
  const ttsBlocked = $derived(!tts.loaded || !tts.available || !ttsSummary.ready);
  const hintId = $derived(`arb-hint-${index}`);

  // 切换句子时重置临时展开态（有未发送草稿则自动保持展开）
  let lastIdx = -1;
  $effect(() => {
    const cur = index;
    if (cur !== lastIdx) {
      lastIdx = cur;
      hintExpanded = false;
      noteExpanded = false;
    }
  });

  $effect(() => {
    void loadArbitrationConfig(true);
  });

  let lastContextKey = '';
  $effect(() => {
    const key = `${index}|${textA}|${textB}`;
    if (!lastContextKey) {
      lastContextKey = key;
      return;
    }
    if (key === lastContextKey) return;
    lastContextKey = key;
    if (arbitration.runningIndex >= 0) cancelArbitration();
  });

  let copiedExt = $state(false);
  let copyExtTimer: ReturnType<typeof setTimeout> | null = null;

  function clearCopyExtTimer() {
    if (copyExtTimer !== null) {
      clearTimeout(copyExtTimer);
      copyExtTimer = null;
    }
  }

  async function copyExternal() {
    const ok = await copyArbitrationForExternal(index);
    if (!ok) return;
    copiedExt = true;
    clearCopyExtTimer();
    copyExtTimer = setTimeout(() => {
      copiedExt = false;
      copyExtTimer = null;
    }, 1500);
  }

  onDestroy(() => {
    clearCopyExtTimer();
    if (arbitration.runningIndex >= 0) cancelArbitration();
  });

  let cardEl = $state<HTMLElement | null>(null);
  let sawRunning = false;
  $effect(() => {
    const curRunning = arbitration.runningIndex === index;
    if (curRunning) {
      sawRunning = true;
      return;
    }
    if (!sawRunning) return;
    sawRunning = false;
    if (!arbitrationRecord(index)) return;
    void tick().then(() => cardEl?.scrollIntoView({ block: 'nearest' }));
  });

  function speakResult() {
    if (playing || loading) {
      stopTts();
      return;
    }
    if (record) void speakTextTagged(record.text, tag);
  }

  function runInitial() {
    if (stale) return;
    void runArbitration(index, { mode: 'initial' });
  }

  function sendFollowUp() {
    if (!canSendFollowUp) return;
    sendArbitrationFollowUp(index);
  }

  function rejudge() {
    if (stale) return;
    rejudgeArbitration(index);
  }

  function onHintKeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      if (hasResult) {
        if (draft.trim()) sendFollowUp();
      } else if (!setupHint) {
        runInitial();
      }
    }
  }

  function onHintInput(event: Event) {
    const input = event.currentTarget as HTMLTextAreaElement;
    setArbitrationDraft(index, input.value);
  }

  function reset() {
    resetArbitrationThread(index);
  }

  function adopt() {
    void adoptArbitration(index);
  }

  function goSettings() {
    openSettings('ai');
  }
</script>

<section class="arb" class:no-top={compactLead} aria-label="AI 判定">
  {#if stale}
    <p class="arb-tip warn">这一句的时间或文本已改动，之前的对话已失效。</p>
    <MacButton variant="secondary" size="sm" class="arb-run" onclick={reset} title="清掉这一句的临时对话，重新开始">
      <Icon name="sparkle" size={12} />
      <span>重置对话后重新开始</span>
    </MacButton>
  {:else}
    {#if record}
      <article class="arb-card" bind:this={cardEl}>
        <div class="arb-head arb-card-head">
          <b title="本次判定使用的模型：{record.model || modelName}">AI 判定</b>
          {#if match === 'a'}
            <Badge tone="ok" class="arb-badge">与当前稿一致</Badge>
          {:else if match === 'b'}
            <Badge tone="ok" class="arb-badge">与 B 版相同</Badge>
          {:else}
            <Badge tone="info" class="arb-badge">第三版 · {diff.hunks} 处不同</Badge>
          {/if}
          <IconButton
            class="arb-ico-btn"
            active={playing}
            disabled={ttsBlocked}
            label={playing || loading ? '停止朗读 AI 版' : '朗读 AI 版'}
            onclick={speakResult}
          >
            {#if loading}
              <span class="spin"></span>
            {:else if playing}
              <Icon name="stop" size={10} />
            {:else}
              <Icon name="speaker" size={11} />
            {/if}
          </IconButton>
          <CopyTextButton text={record.text} iconOnly title="复制 AI 判定文本" />
        </div>
        <div class="arb-text">
          {#each diff.ops as op, i (i)}
            {#if op.op === 'eq'}
              {op.text}
            {:else if op.op === 'ins'}
              <mark class="ins" title="只在 AI 版里出现">{op.text}</mark>
            {/if}
          {/each}
        </div>
        {#if record.note}
          <button
            type="button"
            class="arb-note"
            class:expanded={noteExpanded}
            onclick={() => (noteExpanded = !noteExpanded)}
            title={noteExpanded ? '点击收起理由' : '点击展开完整理由'}
          >
            理由：{record.note}
          </button>
        {/if}
      </article>
    {/if}

    {#if bEmpty && !compactLead}
      <p class="arb-tip hint">另一引擎未识别到内容，可补充听音线索让 AI 推断。</p>
    {/if}
    {#if error}
      <p class="arb-tip warn">{error}</p>
    {/if}

    <!-- 单行操作坞：依据 mode 整合重听/再听 + AI 判定 + +线索/外部 AI + 唯一 Primary 居右 -->
    {#if running}
      <div class="arb-running" role="status">
        <span class="spin"></span>
        <span>{arbitration.stage || 'AI 正在判定…'}</span>
        <MacButton variant="ghost" size="sm" class="arb-link" onclick={() => cancelArbitration()}>
          取消
        </MacButton>
      </div>
    {:else}
      <div class="arb-actions arb-run-row">
        <div class="arb-left-acts">
          {#if compactLead && onRunB}
            <MacButton
              variant="secondary"
              size="sm"
              class="so-run"
              onclick={onRunB}
              disabled={bRunDisabled}
              title={bRunTitle}
            >
              <Icon name="wave" size={12} />
              <span>{bRunLabel}</span>
            </MacButton>
          {:else if onRetryB}
            <MacButton
              variant="ghost"
              size="sm"
              onclick={onRetryB}
              disabled={adoptBDisabled}
              title="重新用另一引擎听这一句"
            >
              再听
            </MacButton>
          {/if}

          {#if !setupHint}
            <MacButton
              variant={compactLead ? 'ghost' : 'secondary'}
              size="sm"
              class="arb-run"
              onclick={hasResult ? rejudge : runInitial}
              disabled={busyElsewhere || !hasMaterials}
              title={!hasMaterials
                ? '这一句还没有可发送的文本、线索或上下文'
                : busyElsewhere
                  ? 'AI 正在判定另一句，等它完成或取消后再试'
                  : mainTitle}
            >
              <Icon name="sparkle" size={11} />
              <span>{busyElsewhere ? '判定中…' : hasResult ? '重判' : compactLead ? 'AI 判定' : mainLabel}</span>
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              class="arb-clue-toggle"
              onclick={() => (hintExpanded = !hintExpanded)}
              title="补充空耳或罗马音线索"
            >
              {hasResult ? '+追问' : '+线索'}
            </MacButton>
            <IconButton
              class="arb-copy-ext-ico"
              label={copiedExt ? '已复制上下文' : '复制上下文给外部 AI'}
              onclick={copyExternal}
            >
              <Icon name={copiedExt ? 'check' : 'copy'} size={11} />
            </IconButton>
          {:else}
            <MacButton
              variant="ghost"
              size="sm"
              class="arb-clue-toggle"
              onclick={() => (hintExpanded = !hintExpanded)}
              title="展开线索与外部 AI 复制入口"
            >
              {mode === 'diff' ? '外部 AI' : '+ 线索 / 外部 AI'}
            </MacButton>
          {/if}
        </div>

        <div class="arb-right-acts">
          {#if record && canAdopt(match)}
            <MacButton
              variant={primaryAction === 'adopt-ai' ? 'primary' : 'secondary'}
              size="sm"
              onclick={adopt}
              title="写回当前字幕（可 ⌘Z 撤销）"
            >
              {adoptLabel(match)}
            </MacButton>
          {:else if onAdoptB}
            <MacButton
              variant={primaryAction === 'adopt-b' ? 'primary' : 'secondary'}
              size="sm"
              onclick={onAdoptB}
              title="把 B 版写回当前字幕（⌘Z 可撤销）"
            >
              采用 B 版
            </MacButton>
          {/if}
        </div>
      </div>
    {/if}

    <!-- 按需展开的线索 / 外部 AI 面板（未配 AI 时也不常驻黄字刷屏） -->
    {#if showHintBox}
      <div class="arb-hint">
        <div class="arb-hint-row">
          <label for={hintId} class="arb-hint-label">线索</label>
          <textarea
            id={hintId}
            rows="1"
            title="输入空耳或罗马音线索（仅发文本）"
            maxlength={MAX_HINT_CHARS}
            value={draft}
            placeholder={hasResult ? '补充线索或继续追问' : '例：斯国一 / sugoi / 像「やばい」'}
            oninput={onHintInput}
            onkeydown={onHintKeydown}
          ></textarea>
          {#if hasResult && !setupHint}
            <MacButton
              variant="secondary"
              size="sm"
              class="arb-send-followup"
              onclick={sendFollowUp}
              disabled={!canSendFollowUp}
              title={!draft.trim() ? '先输入新线索' : '追加线索继续追问（⌘↩）'}
            >
              发送
            </MacButton>
          {/if}
        </div>
        <div class="arb-hint-foot">
          <span>只发文本 · 不进历史</span>
          <div class="arb-hint-foot-acts">
            {#if setupHint}
              <MacButton
                variant="ghost"
                size="sm"
                class="arb-link"
                onclick={copyExternal}
                title="复制上下文与线索给外部 AI"
              >
                {copiedExt ? '已复制' : '复制到外部'}
              </MacButton>
            {/if}
            {#if hasResult}
              <MacButton
                variant="ghost"
                size="sm"
                class="arb-link"
                onclick={reset}
                title="清掉这一句的临时对话与结果"
              >
                重置对话
              </MacButton>
            {/if}
          </div>
        </div>
      </div>
      {#if setupHint}
        <button type="button" class="arb-cfg-link" onclick={goSettings}>
          配置软件内自动判定 →
        </button>
      {/if}
    {/if}
  {/if}
</section>

<style>
  .arb {
    display: flex;
    flex-direction: column;
    gap: 5px;
    padding-top: 5px;
    border-top: 1px solid var(--line);
    min-width: 0;
  }
  .arb.no-top {
    padding-top: 0;
    border-top: 0;
  }

  .arb-head {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
  }
  .arb-head b {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 14px;
    font-weight: 600;
    color: var(--accent-hover);
    white-space: nowrap;
  }
  .arb-card-head :global(.arb-ico-btn) {
    flex: 0 0 auto;
    width: 22px;
    height: 22px;
    margin-left: auto;
  }
  .arb-card-head :global(.arb-badge) {
    flex: 0 1 auto;
    min-width: 0;
  }
  .arb-tip {
    margin: 0;
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 1.45;
  }
  .arb-tip.warn {
    color: var(--warn);
  }
  .arb-tip.hint {
    color: var(--accent-hover);
  }

  .arb-card {
    padding: 1px 0 2px var(--sp-2);
    border: 0;
    border-left: 2px solid var(--accent-line);
    background: transparent;
    min-width: 0;
  }
  .arb-text {
    font-family: var(--font-cue);
    font-size: 14.5px;
    line-height: 1.45;
    font-weight: 500;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    letter-spacing: -0.01em;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  mark {
    border-radius: 2px;
    padding: 0 1px;
    color: inherit;
  }
  mark.ins {
    background: color-mix(in srgb, var(--success) 26%, transparent);
  }
  .arb-note {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow: hidden;
    width: 100%;
    padding: 0;
    margin: 2px 0 0;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 1.4;
    text-align: left;
    cursor: pointer;
  }
  .arb-note.expanded {
    display: block;
    overflow: visible;
  }

  /* 动作行：左辅右主，唯一 primary 固定最右 */
  .arb-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-1);
    min-width: 0;
    min-height: 28px;
  }
  .arb-left-acts {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 2px;
    flex-wrap: nowrap;
  }
  .arb-right-acts {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .arb-left-acts :global(.arb-clue-toggle) {
    color: var(--ink-3);
    padding: 0 5px;
    font-size: var(--fs-label);
  }
  .arb-left-acts :global(.arb-copy-ext-ico) {
    width: 22px;
    height: 22px;
    flex: 0 0 auto;
  }

  .arb-hint {
    display: flex;
    flex-direction: column;
    padding: 2px var(--sp-2);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .arb-hint:hover {
    background: var(--input-bg-hover);
  }
  .arb-hint:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .arb-hint-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .arb-hint-label {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-3);
  }
  .arb-hint textarea {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 24px;
    max-height: 92px;
    resize: none;
    padding: 3px 0;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    line-height: 1.45;
  }
  .arb-hint textarea:focus {
    outline: none;
    min-height: 44px;
  }
  .arb-hint-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 2px 0;
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .arb-hint-foot-acts {
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }
  .arb-hint-row :global(.arb-send-followup) {
    flex: 0 0 auto;
    height: 22px;
    font-size: var(--fs-label);
  }
  .arb-cfg-link {
    align-self: flex-start;
    padding: 0 2px;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .arb-cfg-link:hover {
    color: var(--accent-text);
    text-decoration: underline;
  }
  .arb-running {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  :global(.arb-link) {
    color: var(--accent-text);
    height: 20px;
    padding: 0 var(--sp-1);
    font-size: var(--fs-label);
  }
  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: arb-spin 650ms linear infinite;
  }
  @keyframes arb-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
