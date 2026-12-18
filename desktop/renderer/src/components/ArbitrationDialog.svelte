<script lang="ts">
  /**
   * 单句纠偏对话浮窗。
   *
   * 右侧检查器太窄，长对话放不下；这里把「当前句与前后文 + 完整追问历史 + Diff 高亮与朗读/采用」
   * 摊开。浮窗固定在打开时那一句（`arbitration.dialogIndex`），不随选中句跳动；
   * 支持拖动标题栏、双击标题栏归位、右下角缩放与 Esc 关闭。
   */
  import { onDestroy, untrack } from 'svelte';
  import Icon from './Icon.svelte';
  import CopyTextButton from './CopyTextButton.svelte';
  import { Badge, IconButton, MacButton } from './ui';
  import {
    arbitration,
    adoptArbitrationMessage,
    arbitrateModelName,
    arbitrationDraft,
    arbitrationMessages,
    arbitrationThread,
    arbitrationThreadStale,
    cancelArbitration,
    closeArbitrationDialog,
    copyArbitrationForExternal,
    loadArbitrationConfig,
    resetArbitrationThread,
    runArbitration,
    sendArbitrationFollowUp,
    setArbitrationDraft,
    undoArbitrationFrom,
    usesArbitrateOverride,
  } from '../lib/arbitration.svelte';
  import {
    MAX_HINT_CHARS,
    classifyText,
    contextFor,
    type ArbitrationMessage,
  } from '../lib/arbitration';
  import {
    clampFloatBox,
    defaultFloatBox,
    parseFloatBox,
    type FloatBox,
    type Viewport,
  } from '../lib/floatBox';
  import { alternativeText } from '../lib/secondOpinion.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import {
    app,
    cloneEngineReady,
    previewRange,
    speakTextTagged,
    stopTts,
    tts,
    ttsVoice,
  } from '../lib/store.svelte';
  import { charDiff } from '../lib/textDiff';
  import { tcShort } from '../lib/time';

  const FLOAT_KEY = 'kikusub.arbitrationDialog.v1';
  const BOX_OPTIONS = { minW: 380, minH: 320, preferredW: 500, preferredH: 580 };

  function viewport(): Viewport {
    if (typeof window === 'undefined') return { w: 1440, h: 900 };
    return { w: window.innerWidth, h: window.innerHeight };
  }

  function loadBox(): FloatBox {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(FLOAT_KEY) : null;
    return parseFloatBox(raw, viewport(), BOX_OPTIONS) ?? defaultFloatBox(viewport(), BOX_OPTIONS);
  }

  let floatBox = $state<FloatBox>(loadBox());
  let dragState = $state<{ sx: number; sy: number; x: number; y: number } | null>(null);
  let resizeState = $state<{ sx: number; sy: number; w: number; h: number } | null>(null);
  let listEl = $state<HTMLDivElement | null>(null);
  const dragging = $derived(Boolean(dragState));
  const resizing = $derived(Boolean(resizeState));
  const panelStyle = $derived(
    `left:${floatBox.x}px;top:${floatBox.y}px;width:${floatBox.w}px;height:${floatBox.h}px;`,
  );

  const index = $derived(arbitration.dialogIndex);
  const cue = $derived(app.cues[index]);
  const textA = $derived(cue?.text ?? '');
  const textB = $derived(cue ? alternativeText(index) : '');
  const thread = $derived(arbitrationThread(index));
  const messages = $derived(arbitrationMessages(index));
  const draft = $derived(arbitrationDraft(index));
  const stale = $derived(arbitrationThreadStale(index));
  const running = $derived(arbitration.runningIndex === index);
  const busyElsewhere = $derived(
    arbitration.runningIndex >= 0 && arbitration.runningIndex !== index,
  );
  const error = $derived(arbitration.errors[index] || '');
  const cfg = $derived(arbitration.config);
  const override = $derived(usesArbitrateOverride(cfg));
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
  const modelName = $derived(arbitrateModelName(cfg) || 'AI');
  const context = $derived(contextFor(app.cues, index));
  const contextCount = $derived(context.before.length + context.after.length);
  const hasConversation = $derived(messages.length > 0);
  const primaryLabel = $derived(
    busyElsewhere
      ? '等待另一句…'
      : hasConversation
        ? '发送追问'
        : draft.trim()
          ? '带线索推断'
          : '让 AI 推断',
  );
  const canSend = $derived(
    !setupHint &&
      !stale &&
      !running &&
      !busyElsewhere &&
      (hasConversation ? Boolean(draft.trim()) : true),
  );
  const ttsBlocked = $derived(
    !tts.loaded || !tts.available || (ttsVoice()?.kind === 'clone' && !cloneEngineReady()),
  );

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
  });

  $effect(() => {
    void loadArbitrationConfig(true);
  });

  $effect(() => {
    if (arbitration.dialogOpen && !app.cues[arbitration.dialogIndex]) {
      closeArbitrationDialog();
    }
  });

  // 新消息后滚到底部；只在条数变化时触发，不打断用户往上翻。
  $effect(() => {
    void messages.length;
    const el = listEl;
    if (!el) return;
    requestAnimationFrame(() => {
      el.scrollTop = el.scrollHeight;
    });
  });

  function persistBox() {
    try {
      localStorage.setItem(FLOAT_KEY, JSON.stringify(floatBox));
    } catch {
      /* 忽略 */
    }
  }

  function resetPosition() {
    floatBox = defaultFloatBox(viewport(), BOX_OPTIONS);
    persistBox();
  }

  function onHeadPointerDown(event: PointerEvent) {
    const target = event.target as HTMLElement | null;
    if (target?.closest('button, input, textarea, select, a, summary')) return;
    event.preventDefault();
    dragState = { sx: event.clientX, sy: event.clientY, x: floatBox.x, y: floatBox.y };
  }

  function onHeadDblClick(event: MouseEvent) {
    if ((event.target as HTMLElement | null)?.closest('button')) return;
    resetPosition();
  }

  function onResizePointerDown(event: PointerEvent) {
    event.preventDefault();
    event.stopPropagation();
    resizeState = { sx: event.clientX, sy: event.clientY, w: floatBox.w, h: floatBox.h };
  }

  // window 级监听：面板移出指针下方后仍能继续拖动 / 缩放。
  $effect(() => {
    if (!dragState && !resizeState) return;
    const move = (event: PointerEvent) => {
      const box = untrack(() => floatBox);
      if (dragState) {
        floatBox = clampFloatBox(
          {
            ...box,
            x: dragState.x + event.clientX - dragState.sx,
            y: dragState.y + event.clientY - dragState.sy,
          },
          viewport(),
          BOX_OPTIONS,
        );
      } else if (resizeState) {
        floatBox = clampFloatBox(
          {
            ...box,
            w: resizeState.w + event.clientX - resizeState.sx,
            h: resizeState.h + event.clientY - resizeState.sy,
          },
          viewport(),
          BOX_OPTIONS,
        );
      }
    };
    const up = () => {
      dragState = null;
      resizeState = null;
      persistBox();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
  });

  $effect(() => {
    const onResize = () => {
      floatBox = clampFloatBox(floatBox, viewport(), BOX_OPTIONS);
      persistBox();
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  });

  function send() {
    if (!cue || !canSend) return;
    if (hasConversation) {
      sendArbitrationFollowUp(index);
      return;
    }
    void runArbitration(index, { mode: 'initial' });
  }

  function undoFrom(position: number) {
    undoArbitrationFrom(index, position);
  }

  function onInput(event: Event) {
    setArbitrationDraft(index, (event.currentTarget as HTMLTextAreaElement).value);
  }

  function onKeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      send();
    }
  }

  function reset() {
    resetArbitrationThread(index);
  }

  function goSettings() {
    if (!cfg) {
      void loadArbitrationConfig(true);
      return;
    }
    openSettings('ai');
  }

  function playOriginal() {
    if (cue) previewRange(cue.start, cue.end);
  }

  function diffOf(message: ArbitrationMessage) {
    return charDiff(textA || '', message.text);
  }

  function matchOf(message: ArbitrationMessage) {
    return classifyText(textA, textB, message.text);
  }

  function tagFor(pos: number): string {
    return `arbdlg:${thread?.key || index}:${pos}`;
  }

  function isPlaying(pos: number): boolean {
    return tts.playing && tts.tag === tagFor(pos);
  }

  function isLoading(pos: number): boolean {
    return tts.loading && tts.tag === tagFor(pos);
  }

  function speak(message: ArbitrationMessage, pos: number) {
    const tag = tagFor(pos);
    if (isPlaying(pos) || isLoading(pos)) {
      stopTts();
      return;
    }
    void speakTextTagged(message.text, tag);
  }

  function adopt(message: ArbitrationMessage) {
    void adoptArbitrationMessage(index, message);
  }

  function sameAsCurrent(message: ArbitrationMessage): boolean {
    return message.text.trim() === textA.trim();
  }

  function close() {
    closeArbitrationDialog();
  }
</script>

<div
  class="arb-dialog"
  class:dragging
  class:resizing
  style={panelStyle}
  role="dialog"
  aria-label="纠偏对话"
>
  <header
    class="dlg-head"
    role="group"
    aria-label="浮窗标题栏（可拖动）"
    onpointerdown={onHeadPointerDown}
    ondblclick={onHeadDblClick}
  >
    <span class="dlg-mark"><Icon name="sparkle" size={13} /></span>
    <div class="dlg-title">
      <b>纠偏对话</b>
      <span>
        {#if cue}
          #{index + 1} · {tcShort(cue.start)} · {modelName}
        {:else}
          这一句已不存在
        {/if}
      </span>
    </div>
    {#if running}
      <span class="dlg-running" role="status"><span class="spin"></span>思考中</span>
    {/if}
    <MacButton
      variant="secondary"
      size="sm"
      class="dlg-listen"
      onclick={playOriginal}
      disabled={!cue}
      title="试听这一句的原声"
    >
      <Icon name="play" size={10} /><span>试听原声</span>
    </MacButton>
    <IconButton
      label="关闭浮窗"
      hint="Esc"
      size="sm"
      class="dlg-icon"
      onclick={close}
    >
      <Icon name="close" size={12} />
    </IconButton>
  </header>

  {#if !cue}
    <div class="dlg-empty">
      <p>这一句已经被删除或替换，浮窗会自动关闭。</p>
    </div>
  {:else}
    <div class="dlg-body">
      <details class="ctx">
        <summary class="ctx-summary">
          <span class="ctx-chevron" aria-hidden="true">▸</span>
          <span class="ctx-tag">当前句</span>
          <span class="ctx-current" class:blank={!textA}>{textA || '（空字幕）'}</span>
          <span class="ctx-more">前后文 ({contextCount})</span>
        </summary>
        <div class="ctx-body">
          {#if context.before.length}
            <div class="ctx-row">
              <span class="ctx-label">前文</span>
              <span class="ctx-text">
                {#each context.before as line, i (i)}<span class="ctx-line">{line}</span>{/each}
              </span>
            </div>
          {/if}
          <div class="ctx-row is-current">
            <span class="ctx-label">当前稿</span>
            <span class="ctx-text" class:blank={!textA}>{textA || '（空字幕）'}</span>
          </div>
          {#if textB.trim()}
            <div class="ctx-row">
              <span class="ctx-label">另一引擎</span>
              <span class="ctx-text">{textB}</span>
            </div>
          {/if}
          {#if context.after.length}
            <div class="ctx-row">
              <span class="ctx-label">后文</span>
              <span class="ctx-text">
                {#each context.after as line, i (i)}<span class="ctx-line">{line}</span>{/each}
              </span>
            </div>
          {/if}
        </div>
      </details>

      {#if stale}
        <div class="dlg-stale">
          <p>这一句的时间或文本已改动，之前的对话已失效。</p>
          <MacButton variant="ghost" size="sm" onclick={reset}>清空重来</MacButton>
        </div>
      {/if}

      <div class="thread" bind:this={listEl}>
        {#if !messages.length}
          <p class="thread-empty">
            输入空耳或罗马音线索，或直接让 AI 结合上下文推断。
          </p>
        {/if}
        {#if setupHint && !messages.length}
          <div class="dlg-setup">
            <p class="dlg-setup-tip">{setupHint}</p>
            <MacButton variant="ghost" size="sm" onclick={goSettings} title="打开设置 → AI 优化">
              <Icon name="gear" size={11} />
              <span>{cfg ? '去设置' : '重试读取配置'}</span>
            </MacButton>
          </div>
        {/if}
        {#each messages as message, pos (pos)}
          {#if message.role === 'user'}
            <div class="msg user">
              <div class="msg-user-head">
                <span class="msg-role">你</span>
                <button
                  class="msg-undo"
                  type="button"
                  onclick={() => undoFrom(pos)}
                  title="撤销这条追问以及它之后的 AI 回复；右侧结果卡会同步回上一层，不重新请求模型"
                >撤销这轮及之后</button>
              </div>
              <p>{message.text}</p>
            </div>
          {:else}
            {@const match = matchOf(message)}
            {@const diff = diffOf(message)}
            <article class="msg ai">
              <div class="msg-head">
                <span class="msg-model" title={message.model || modelName}>{message.model || modelName}</span>
                {#if match === 'a'}
                  <Badge tone="ok" class="msg-badge">与当前稿一致</Badge>
                {:else if match === 'b'}
                  <Badge tone="ok" class="msg-badge">与 B 版相同</Badge>
                {:else}
                  <Badge tone="info" class="msg-badge">{diff.hunks} 处不同</Badge>
                {/if}
                <button
                  class="msg-tts"
                  class:on={isPlaying(pos)}
                  onclick={() => speak(message, pos)}
                  disabled={ttsBlocked}
                  title={isLoading(pos) ? '再点一次取消生成' : '朗读这一轮 AI 回复'}
                >
                  {#if isLoading(pos)}
                    <span class="spin"></span><span>生成中</span>
                  {:else if isPlaying(pos)}
                    <Icon name="stop" size={10} /><span>停止</span>
                  {:else}
                    <Icon name="speaker" size={11} /><span>朗读</span>
                  {/if}
                </button>
                <CopyTextButton
                  text={message.text}
                  compact
                  title="复制这一轮 AI 回复"
                />
              </div>
              <div class="msg-text">
                {#each diff.ops as op, i (i)}
                  {#if op.op === 'eq'}
                    {op.text}
                  {:else if op.op === 'ins'}
                    <mark class="ins" title="相对当前稿的改动">{op.text}</mark>
                  {/if}
                {/each}
              </div>
              {#if message.note}
                <p class="msg-note">推理：{message.note}</p>
              {/if}
              <div class="msg-actions">
                <MacButton
                  variant="primary"
                  size="sm"
                  onclick={() => adopt(message)}
                  disabled={stale || sameAsCurrent(message)}
                  title={stale
                    ? '这一句已改动，先清空重来再采用'
                    : sameAsCurrent(message)
                      ? '这一轮与当前稿一致'
                      : '写回当前字幕（可 ⌘Z 撤销）'}
                >
                  {stale ? '已失效' : sameAsCurrent(message) ? '当前稿' : '采用此版'}
                </MacButton>
              </div>
            </article>
          {/if}
        {/each}
      </div>
    </div>

    <footer class="dlg-foot">
      {#if error}
        <p class="dlg-error">{error}</p>
      {/if}
      <textarea
        rows="2"
        maxlength={MAX_HINT_CHARS}
        value={draft}
        placeholder="补充空耳 / 罗马音线索或继续追问…（⌘↩ 发送）"
        oninput={onInput}
        onkeydown={onKeydown}
        disabled={stale}
      ></textarea>
      <div class="dlg-actions">
        <div class="dlg-foot-left">
          <MacButton
            variant="ghost"
            size="sm"
            onclick={copyExternal}
            title="复制上下文与线索给外部 AI"
          >
            <Icon name={copiedExt ? 'check' : 'copy'} size={11} />
            <span>{copiedExt ? '已复制' : '复制到外部'}</span>
          </MacButton>
          {#if hasConversation || stale}
            <MacButton
              variant="ghost"
              size="sm"
              onclick={reset}
              title="清空这一句的对话与结果"
            >
              <Icon name="refresh" size={11} />
              <span>清空重来</span>
            </MacButton>
          {/if}
        </div>
        <div class="dlg-foot-right">
          {#if draft.length >= 250}
            <span class="dlg-budget">{draft.length}/{MAX_HINT_CHARS}</span>
          {/if}
          {#if running}
            <MacButton variant="ghost" size="sm" onclick={() => cancelArbitration()}>取消</MacButton>
          {:else}
            <MacButton
              variant="primary"
              size="sm"
              onclick={send}
              disabled={!canSend}
              title={setupHint
                ? setupHint
                : busyElsewhere
                  ? 'AI 正在判定另一句，等它完成或取消后再试'
                  : hasConversation && !draft.trim()
                    ? '先在输入框里写下一条新线索'
                    : '⌘↩ 发送'}
            >
              {primaryLabel}
            </MacButton>
          {/if}
        </div>
      </div>
    </footer>
  {/if}

  <div class="dlg-resize" onpointerdown={onResizePointerDown} aria-hidden="true"></div>
</div>

<style>
  .arb-dialog {
    position: fixed;
    z-index: 70;
    display: flex;
    flex-direction: column;
    min-width: 380px;
    min-height: 320px;
    border: 1px solid var(--line);
    border-radius: 14px;
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
  }
  .arb-dialog.dragging,
  .arb-dialog.resizing {
    user-select: none;
  }
  .dlg-head {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 9px var(--sp-2) 9px var(--sp-3);
    border-bottom: 1px solid var(--separator-soft);
    background: var(--paper);
    cursor: grab;
    touch-action: none;
  }
  .arb-dialog.dragging .dlg-head {
    cursor: grabbing;
  }
  .dlg-mark {
    flex: 0 0 24px;
    width: 24px;
    height: 24px;
    display: grid;
    place-items: center;
    border-radius: 7px;
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .dlg-title {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .dlg-title b {
    font-size: var(--fs-body);
    color: var(--ink);
  }
  .dlg-title span {
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .dlg-running {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .dlg-body {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    overflow: hidden;
  }
  .ctx {
    flex: 0 0 auto;
    border: 1px solid var(--line-2);
    border-radius: 7px;
    background: var(--paper);
    padding: 0 var(--sp-2);
  }
  .ctx-summary {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    cursor: pointer;
    list-style: none;
  }
  .ctx-summary::-webkit-details-marker {
    display: none;
  }
  .ctx-chevron {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 1;
    color: var(--ink-3);
    transition: transform var(--dur) var(--ease);
  }
  .ctx[open] .ctx-chevron {
    transform: rotate(90deg);
  }
  .ctx-tag {
    flex: 0 0 auto;
    font-weight: 600;
    color: var(--ink-3);
  }
  .ctx-current {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
    font-family: var(--font-cue);
    font-size: var(--fs-sm);
  }
  .ctx-current.blank {
    color: var(--ink-3);
  }
  .ctx-more {
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
  }
  .ctx-body {
    display: flex;
    flex-direction: column;
    gap: 5px;
    padding: 2px 0 var(--sp-2);
    border-top: 1px solid var(--line-2);
  }
  .ctx-row {
    display: flex;
    gap: 7px;
    padding: 2px var(--sp-1);
    border-radius: 5px;
    font-size: var(--fs-label);
    line-height: 1.5;
  }
  .ctx-row.is-current {
    background: var(--surface);
  }
  .ctx-row.is-current .ctx-text {
    font-weight: 500;
    color: var(--ink);
  }
  .ctx-label {
    flex: 0 0 46px;
    color: var(--ink-3);
  }
  .ctx-text {
    flex: 1 1 auto;
    color: var(--ink-2);
    word-break: break-word;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .ctx-text.blank {
    color: var(--ink-3);
  }
  .ctx-line {
    display: block;
  }
  .ctx-line + .ctx-line {
    margin-top: 2px;
  }
  .dlg-stale {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 7px 9px;
    border: 1px solid color-mix(in srgb, var(--warn) 40%, transparent);
    border-radius: 7px;
    background: color-mix(in srgb, var(--warn) 10%, transparent);
    font-size: var(--fs-sm);
    color: var(--warn);
  }
  .dlg-stale p {
    flex: 1 1 auto;
    margin: 0;
  }
  .dlg-setup {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 6px var(--sp-2);
    border: 1px solid color-mix(in srgb, var(--warn) 35%, transparent);
    border-radius: 7px;
    background: color-mix(in srgb, var(--warn) 8%, transparent);
  }
  .dlg-setup-tip {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--warn);
  }
  .thread {
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-right: 2px;
  }
  .thread-empty {
    margin: var(--sp-3) auto;
    text-align: center;
    color: var(--ink-3);
    font-size: var(--fs-sm);
    line-height: 1.6;
  }
  .msg {
    border-radius: 9px;
    padding: 7px 10px;
    font-size: var(--fs-sm);
    line-height: 1.55;
  }
  .msg.user {
    align-self: flex-end;
    max-width: 86%;
    background: var(--accent-soft);
    color: var(--ink-2);
  }
  .msg.user p {
    margin: 2px 0 0;
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .msg-user-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .msg-role {
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--accent-text);
  }
  .msg-undo {
    appearance: none;
    flex: 0 0 auto;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 1.2;
    padding: 0;
    cursor: pointer;
    white-space: nowrap;
    opacity: 0;
    transition: opacity var(--dur) var(--ease);
  }
  .msg.user:hover .msg-undo,
  .msg.user:focus-within .msg-undo {
    opacity: 1;
  }
  .msg-undo:hover {
    color: var(--accent-text);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .msg.ai {
    border: 1px solid var(--accent-line);
    background: var(--surface);
  }
  .msg-head {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 3px;
  }
  .msg-model {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-label);
    color: var(--accent-text);
  }
  .msg-tts {
    appearance: none;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 21px;
    padding: 0 7px;
    border: 1px solid var(--line-2);
    border-radius: 6px;
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .msg-tts:hover:not(:disabled),
  .msg-tts.on {
    color: var(--accent-text);
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }
  .msg-tts:disabled {
    opacity: 0.55;
    cursor: default;
  }
  .msg-text {
    margin: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    line-height: 1.6;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .msg-text mark {
    border-radius: 2px;
    padding: 0 1px;
    color: inherit;
  }
  .msg-text mark.ins {
    background: color-mix(in srgb, var(--success) 26%, transparent);
  }
  .msg-note {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }
  .msg-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-1);
    margin-top: 6px;
  }
  .dlg-foot {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: var(--sp-2) var(--sp-3) var(--sp-3);
    border-top: 1px solid var(--separator-soft);
    background: var(--paper);
  }
  .dlg-foot textarea {
    width: 100%;
    min-height: 46px;
    max-height: 140px;
    resize: vertical;
    padding: 6px var(--sp-2);
    border: 1px solid var(--well-line);
    border-radius: 6px;
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    line-height: 1.5;
  }
  .dlg-foot textarea:focus {
    outline: none;
    border-color: var(--accent-line);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .dlg-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .dlg-foot-left,
  .dlg-foot-right {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .dlg-budget {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
  }
  .dlg-error {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--warn);
  }
  .dlg-empty {
    padding: var(--sp-4);
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .dlg-resize {
    position: absolute;
    right: 0;
    bottom: 0;
    width: 16px;
    height: 16px;
    cursor: nwse-resize;
    background: linear-gradient(
      135deg,
      transparent 0 55%,
      var(--line-2) 55% 62%,
      transparent 62% 72%,
      var(--line-2) 72% 79%,
      transparent 79%
    );
  }
  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: dlg-spin 650ms linear infinite;
  }
  @keyframes dlg-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
