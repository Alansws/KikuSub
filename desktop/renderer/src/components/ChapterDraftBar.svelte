<script lang="ts">
  /**
   * 剪辑级「新建 / 补全章节」轻量浮动确认条。
   *
   * 核对台任意时刻按 `I` / `O`（无需先打开右侧检查器）即弹出在走带条正上方：
   * 展示入点 → 出点、实时时长、可选标题输入框、入/出点快捷按钮与保存/取消。
   * 独立挂载在 `ReviewTransport.svelte` 内，零膨胀 `ReviewView.svelte`。
   */
  import Icon from './Icon.svelte';
  import { FloatingPill, MacButton } from './ui';
  import {
    addPointAtPlayhead,
    cancelChapterDraft,
    chapters,
    saveChapterDraft,
    setChapterDraftEdge,
    setChapterDraftTitle,
  } from '../lib/chapters.svelte';
  import { pendingEdge, readyError, span as draftSpan } from '../lib/chapterDraft';
  import { play } from '../lib/store.svelte';
  import { formatDuration, tcShort } from '../lib/time';

  const draft = $derived(chapters.draft);
  const preview = $derived(draftSpan(draft, play.time));
  const draftError = $derived(readyError(draft));
  const draftPending = $derived(draft ? pendingEdge(draft) : null);
  const isAnchored = $derived(Boolean(draft?.from));
  const startDisabled = $derived(Boolean(isAnchored && draftPending && draftPending !== 'start'));
  const endDisabled = $derived(Boolean(isAnchored && draftPending && draftPending !== 'end'));

  function onTitleInput(e: Event) {
    setChapterDraftTitle((e.currentTarget as HTMLInputElement).value);
  }

  function onTitleKeydown(e: KeyboardEvent) {
    e.stopPropagation();
    if (e.key === 'Enter') {
      e.preventDefault();
      if (!draftError) void saveChapterDraft();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelChapterDraft();
    }
  }
</script>

{#if draft}
  <div class="draft-hud-anchor" role="region" aria-label="章节草稿">
    <FloatingPill class="draft-bar" position="static" ariaLabel="章节草稿">
      <span class="draft-tag">{draft.from === null ? '新章节' : '补章节'}</span>
      <span class="draft-times">
        <span class:todo={draft.start === null}>
          {draft.start === null ? '待定' : tcShort(draft.start)}
        </span>
        <span class="arrow" aria-hidden="true">→</span>
        <span class:todo={draft.end === null}>
          {draft.end === null ? '待定' : tcShort(draft.end)}
        </span>
        {#if preview && preview.end - preview.start >= 0.2}
          <b class="dur">{formatDuration(preview.end - preview.start)}</b>
        {/if}
      </span>

      <span class="hud-sep" aria-hidden="true"></span>

      <input
        class="draft-title-input"
        type="text"
        maxlength="120"
        value={draft.title}
        oninput={onTitleInput}
        onkeydown={onTitleKeydown}
        placeholder="标题（留空自动编号）"
        aria-label="章节标题"
      />

      <div class="draft-btns">
        <MacButton
          variant="ghost"
          size="sm"
          class="hud-btn"
          disabled={chapters.saving}
          onclick={() => void addPointAtPlayhead()}
          title="在播放头插一个时刻点（M）：不中断当前草稿，拖进度条中途也能随手打点"
        >
          + 时刻点 <kbd>M</kbd>
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          class="hud-btn"
          disabled={startDisabled}
          onclick={() => setChapterDraftEdge('start', play.time)}
          title="将当前播放头设为章节入点（I）"
        >
          入点 <kbd>I</kbd>
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          class="hud-btn"
          disabled={endDisabled}
          onclick={() => setChapterDraftEdge('end', play.time)}
          title="将当前播放头设为章节出点（O）"
        >
          出点 <kbd>O</kbd>
        </MacButton>
        <MacButton
          variant="primary"
          size="sm"
          class="hud-primary"
          disabled={Boolean(draftError) || chapters.saving}
          onclick={() => void saveChapterDraft()}
          title={draftError || '保存章节（Enter）'}
        >
          保存章节 <kbd class="on-primary">↩</kbd>
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          icon
          class="hud-btn hud-close"
          onclick={() => cancelChapterDraft()}
          title="取消草稿（Esc）"
          ariaLabel="取消章节草稿"
        >
          <Icon name="close" size={11} />
        </MacButton>
      </div>
    </FloatingPill>
  </div>
{/if}

<style>
  .draft-hud-anchor {
    position: absolute;
    left: 50%;
    bottom: calc(100% + 6px);
    transform: translateX(-50%);
    z-index: 35;
    max-width: calc(100% - var(--sp-4));
    pointer-events: none;
  }
  .draft-hud-anchor :global(.draft-bar) {
    pointer-events: auto;
    max-width: 100%;
    padding: 3px var(--sp-2) 3px 10px;
    gap: 6px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .draft-hud-anchor :global(.draft-bar::-webkit-scrollbar) {
    display: none;
  }
  .draft-tag {
    flex: none;
    font-size: 11px;
    font-weight: 600;
    color: var(--hud-ink);
    white-space: nowrap;
  }
  .draft-times {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-mono);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    color: var(--hud-ink);
    white-space: nowrap;
  }
  .draft-times .todo {
    color: var(--hud-ink-2);
    opacity: 0.75;
  }
  .draft-times .arrow {
    color: var(--hud-ink-2);
  }
  .draft-times .dur {
    margin-left: 2px;
    font-weight: 600;
    color: var(--hud-ink-2);
  }
  .hud-sep {
    width: 1px;
    height: 14px;
    flex: 0 0 1px;
    background: rgba(255, 255, 255, 0.16);
  }
  .draft-title-input {
    width: 132px;
    height: 22px;
    padding: 0 7px;
    border-radius: var(--rad-pill);
    border: 1px solid rgba(255, 255, 255, 0.18);
    background: rgba(255, 255, 255, 0.1);
    color: var(--hud-ink);
    font-size: 11.5px;
    outline: none;
  }
  .draft-title-input::placeholder {
    color: var(--hud-ink-2);
    opacity: 0.72;
  }
  .draft-title-input:focus {
    border-color: var(--accent-ui);
    background: rgba(255, 255, 255, 0.16);
  }
  .draft-btns {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex: 0 0 auto;
  }
  .draft-hud-anchor :global(.hud-btn) {
    color: var(--hud-ink);
    border-radius: var(--rad-pill);
    padding: 0 6px;
  }
  .draft-hud-anchor :global(.hud-btn:hover:not(:disabled)) {
    background: rgba(255, 255, 255, 0.14);
    color: var(--hud-ink);
  }
  .draft-hud-anchor :global(.hud-primary) {
    border-radius: var(--rad-pill);
    padding: 0 9px;
  }
  .draft-hud-anchor :global(.hud-close) {
    width: 22px;
    height: 22px;
    padding: 0;
    color: var(--hud-ink-2);
  }
  kbd {
    font: inherit;
    font-size: var(--fs-label);
    margin-left: 2px;
    padding: 0 3px;
    border-radius: 3px;
    border: 1px solid rgba(255, 255, 255, 0.22);
    color: var(--hud-ink-2);
  }
  kbd.on-primary {
    border-color: rgba(255, 255, 255, 0.35);
    color: inherit;
  }
</style>
