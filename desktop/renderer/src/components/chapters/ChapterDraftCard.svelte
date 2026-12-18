<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import type { ChapterMark } from '../../lib/api';
  import { formatClock } from '../../lib/clipRange';
  import { pendingEdge, readyError, span as draftSpan } from '../../lib/chapterDraft';
  import {
    addPointAtPlayhead,
    cancelChapterDraft,
    chapters,
    saveChapterDraft,
    setChapterDraftEdge,
    setChapterDraftTitle,
    splitChapterAtPlayhead,
  } from '../../lib/chapters.svelte';
  import { play } from '../../lib/store.svelte';
  import { formatDuration, tcShort } from '../../lib/time';

  let {
    title = $bindable(''),
    pointTitle = $bindable(''),
    composeOpen = $bindable(false),
    manualOpen = $bindable(false),
    manualStart = $bindable(''),
    manualEnd = $bindable(''),
    manualError = $bindable(''),
    hasSelection,
    splittableAtPlayhead,
    onStartIoDraft,
    onAddRange,
    onAddPoint,
    onToggleManual,
    onSubmitManual,
  }: {
    title?: string;
    pointTitle?: string;
    composeOpen?: boolean;
    manualOpen?: boolean;
    manualStart?: string;
    manualEnd?: string;
    manualError?: string;
    hasSelection: boolean;
    splittableAtPlayhead: ChapterMark | null;
    onStartIoDraft: () => void;
    onAddRange: () => void;
    onAddPoint: () => void;
    onToggleManual: () => void;
    onSubmitManual: () => Promise<void>;
  } = $props();

  const draft = $derived(chapters.draft);
  const preview = $derived(draftSpan(draft, play.time));
  const draftError = $derived(readyError(draft));
  const draftPending = $derived(draft ? pendingEdge(draft) : null);
  const isAnchoredDraft = $derived(Boolean(draft?.from));
  const shortDraft = $derived(
    Boolean(draft && draft.start !== null && draft.end !== null && draftError),
  );

  function addPointFromDraft() {
    const text = pointTitle.trim();
    pointTitle = '';
    void addPointAtPlayhead(text);
  }

  function onNewKeydown(e: KeyboardEvent) {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (hasSelection) onAddRange();
      else onStartIoDraft();
    }
  }
</script>

{#if draft}
  <div class="draft" aria-label="章节草稿">
    <div class="draft-head">
      <b>{draft.from === null ? '新建章节草稿' : '补全为区间章节'}</b>
      <MacButton
        variant="ghost"
        size="sm"
        icon
        class="iconbtn"
        onclick={() => cancelChapterDraft()}
        title="取消草稿（Esc）"
        ariaLabel="取消草稿"
      >
        <Icon name="close" size={10} />
      </MacButton>
    </div>
    <input
      class="ch-title"
      type="text"
      maxlength="120"
      value={draft.title}
      oninput={(e) => setChapterDraftTitle((e.currentTarget as HTMLInputElement).value)}
      onkeydown={(e) => {
        if (e.key === 'Enter' && !draftError) {
          e.preventDefault();
          void saveChapterDraft();
        } else if (e.key === 'Escape') {
          e.preventDefault();
          cancelChapterDraft();
        }
      }}
      placeholder="标题（留空按模板自动编号）"
    />
    <div class="draft-rows">
      <div class="draft-slot" class:todo={draft.start === null}>
        <span class="k">入点</span>
        <span class="v">{draft.start === null ? '待定' : tcShort(draft.start)}</span>
      </div>
      <span class="arrow" aria-hidden="true">→</span>
      <div class="draft-slot" class:todo={draft.end === null}>
        <span class="k">出点</span>
        <span class="v">{draft.end === null ? '待定' : tcShort(draft.end)}</span>
      </div>
    </div>
    {#if preview}
      <p class="draft-live">
        预览 {tcShort(preview.start)} → {tcShort(preview.end)} · 时长 {formatDuration(
          preview.end - preview.start,
        )}
      </p>
    {/if}
    <div class="draft-actions">
      <MacButton
        variant="secondary"
        size="sm"
        disabled={Boolean(isAnchoredDraft && draftPending && draftPending !== 'start')}
        title="把当前播放头设为入点（快捷键 I）"
        onclick={() => setChapterDraftEdge('start', play.time)}
      >
        设为入点
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        disabled={Boolean(isAnchoredDraft && draftPending && draftPending !== 'end')}
        title="把当前播放头设为出点（快捷键 O）"
        onclick={() => setChapterDraftEdge('end', play.time)}
      >
        设为出点
      </MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={Boolean(draftError) || chapters.saving}
        onclick={() => void saveChapterDraft()}
      >
        保存章节
      </MacButton>
    </div>
    {#if shortDraft}
      <p class="err">{draftError}</p>
    {/if}
    <div class="draft-point">
      <input
        class="ch-point-title"
        type="text"
        maxlength="120"
        bind:value={pointTitle}
        disabled={chapters.saving}
        placeholder="时刻点标题（留空自动命名）"
        aria-label="时刻点标题"
        onkeydown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            addPointFromDraft();
          }
        }}
      />
      <MacButton
        variant="ghost"
        size="sm"
        disabled={chapters.saving}
        onclick={addPointFromDraft}
        title="在播放头插一个时刻点（快捷键 M），草稿保持不动"
      >
        <Icon name="flag" size={10} /> 插时刻点
      </MacButton>
    </div>
  </div>
{:else if composeOpen}
  <div class="compose">
    <input
      class="ch-title"
      type="text"
      placeholder="章节标题（留空按模板自动编号）"
      bind:value={title}
      onkeydown={onNewKeydown}
      disabled={chapters.saving}
      maxlength="120"
    />
    <div class="compose-primary">
      <MacButton
        variant="secondary"
        size="sm"
        onclick={onStartIoDraft}
        disabled={chapters.saving}
        title="以当前播放头为入点启动标起止草稿（快捷键 I / O，也可随时在核对台直接按）"
      >
        <Icon name="range" size={10} /> 标起止
      </MacButton>
      <MacButton
        variant={hasSelection ? 'primary' : 'secondary'}
        size="sm"
        onclick={onAddRange}
        disabled={chapters.saving || !hasSelection}
        title={hasSelection ? '把当前波形选区直接建为区间章节' : '先在波形上框选一段'}
      >
        选区新建
      </MacButton>
      <MacButton
        variant="ghost"
        size="sm"
        active={manualOpen}
        onclick={onToggleManual}
        disabled={chapters.saving}
        title="直接输入起止时间新建章节"
      >
        手填起止
      </MacButton>
    </div>

    {#if manualOpen}
      <div class="manual-box">
        <div class="manual-row">
          <label class="manual-field">
            <span>起点</span>
            <div class="manual-input-wrap">
              <input
                class="e-time"
                type="text"
                bind:value={manualStart}
                placeholder="00:00"
                aria-label="章节起点时间"
                onkeydown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    void onSubmitManual();
                  }
                }}
              />
              <button
                type="button"
                class="iconbtn"
                title="填入当前播放头时间"
                aria-label="起点取当前播放头"
                onclick={() => (manualStart = formatClock(play.time))}
              >
                <Icon name="target" size={10} />
              </button>
            </div>
          </label>
          <label class="manual-field">
            <span>终点</span>
            <div class="manual-input-wrap">
              <input
                class="e-time"
                type="text"
                bind:value={manualEnd}
                placeholder="10:00"
                aria-label="章节终点时间"
                onkeydown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    void onSubmitManual();
                  }
                }}
              />
              <button
                type="button"
                class="iconbtn"
                title="填入当前播放头时间"
                aria-label="终点取当前播放头"
                onclick={() => (manualEnd = formatClock(play.time))}
              >
                <Icon name="target" size={10} />
              </button>
            </div>
          </label>
        </div>
        {#if manualError}
          <p class="err">{manualError}</p>
        {/if}
        <div class="manual-actions">
          <MacButton variant="secondary" size="sm" onclick={() => void onSubmitManual()} disabled={chapters.saving}>
            新建章节
          </MacButton>
          <MacButton variant="secondary" size="sm" onclick={() => (manualOpen = false)}>
            收起
          </MacButton>
        </div>
      </div>
    {/if}

    <div class="compose-sub">
      <button
        type="button"
        class="sub-link"
        onclick={onAddPoint}
        disabled={chapters.saving}
        title="在当前播放头插入一个关键时刻点（快捷键 M）"
      >
        <Icon name="flag" size={10} /> + 时刻点
      </button>
      {#if splittableAtPlayhead}
        <button
          type="button"
          class="sub-link"
          onclick={() => void splitChapterAtPlayhead(splittableAtPlayhead.id)}
          disabled={chapters.saving}
          title={`在 ${tcShort(play.time)} 将「${splittableAtPlayhead.title}」一分为二`}
        >
          <Icon name="split" size={10} /> 拆分「{splittableAtPlayhead.title}」
        </button>
      {/if}
    </div>
  </div>
{/if}

<style>
  .compose {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .ch-title {
    width: 100%;
    height: 26px;
    padding: 0 var(--sp-2);
    font-size: 12px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
  }
  .compose-primary {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }
  .compose-sub {
    display: flex;
    align-items: center;
    gap: 10px;
    padding-top: 2px;
    border-top: 1px solid var(--line);
  }
  .sub-link {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    border: 0;
    padding: 2px 0;
    background: transparent;
    color: var(--ink-3);
    font-size: 11px;
    cursor: pointer;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sub-link:hover:not(:disabled) {
    color: var(--accent-text);
  }
  .manual-box {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 6px;
    border-radius: var(--rad-control);
    border: 1px solid var(--line);
    background: color-mix(in srgb, var(--well) 55%, transparent);
  }
  .manual-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }
  .manual-field {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .manual-input-wrap {
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .manual-input-wrap .e-time {
    flex: 1;
    width: auto;
    min-width: 0;
  }
  .e-time {
    height: 24px;
    padding: 0 6px;
    font-size: 12px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .manual-actions {
    display: flex;
    gap: 6px;
  }
  .iconbtn {
    display: grid;
    place-items: center;
    width: 20px;
    height: 20px;
    border-radius: 4px;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    cursor: pointer;
    opacity: 0.78;
  }
  .iconbtn:hover {
    opacity: 1;
    background: var(--line);
    color: var(--ink);
  }
  .err {
    margin: 0;
    font-size: 11px;
    color: var(--danger);
  }
  .draft {
    border: 1px dashed var(--accent);
    border-radius: 8px;
    padding: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: 6px;
    background: color-mix(in srgb, var(--accent) 6%, transparent);
  }
  .draft-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .draft-head b {
    font-size: 12px;
  }
  .draft-rows {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .draft-slot {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 3px 6px;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: var(--canvas);
  }
  .draft-slot .k {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .draft-slot .v {
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }
  .draft-slot.todo .v {
    color: var(--ink-3);
  }
  .arrow {
    flex: none;
    font-size: 11px;
    color: var(--ink-3);
  }
  .draft-live {
    margin: 0;
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .draft-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .draft-point {
    display: flex;
    align-items: center;
    gap: 5px;
    padding-top: 5px;
    border-top: 1px dashed var(--line);
  }
  .ch-point-title {
    flex: 1 1 auto;
    min-width: 0;
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: 11.5px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
  }
  .draft-point :global(.ui-btn) {
    flex: none;
  }
</style>
