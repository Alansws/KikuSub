<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import type { ChapterMark } from '../../lib/api';
  import { formatClock } from '../../lib/clipRange';
  import { chapters, removeMark, seekToMark, splitChapterAtPlayhead } from '../../lib/chapters.svelte';
  import { openHandoffPanel } from '../../lib/handoff.svelte';
  import { openQaPanel } from '../../lib/qaView.svelte';
  import { app, refreshQa } from '../../lib/store.svelte';

  export interface EditingMark {
    id: string;
    title: string;
    start: string;
    end: string;
    isRange: boolean;
  }

  let {
    rangeMarks,
    rangeOrdinalMap,
    editing = $bindable<EditingMark | null>(null),
    isActiveScope,
    compactDur,
    onBeginEdit,
    onCommitEdit,
    onCancelEdit,
    onUseAsClip,
    onUseAsTranscribe,
  }: {
    rangeMarks: ChapterMark[];
    rangeOrdinalMap: Map<string, number>;
    editing?: EditingMark | null;
    isActiveScope: (mark: ChapterMark) => boolean;
    compactDur: (seconds: number) => string;
    onBeginEdit: (mark: ChapterMark) => void;
    onCommitEdit: () => void;
    onCancelEdit: () => void;
    onUseAsClip: (mark: ChapterMark) => void;
    onUseAsTranscribe: (mark: ChapterMark) => void;
  } = $props();
</script>

<ul class="list" aria-label="章节列表">
  {#each rangeMarks as mark (mark.id)}
    {@const active = isActiveScope(mark)}
    {@const ord = rangeOrdinalMap.get(mark.id)}
    {@const cov = mark.coverage}
    {@const trackCov = cov?.translations?.[app.trackLang]}
    {@const translated = trackCov ? trackCov.translated : (cov?.translated_count ?? 0)}
    {@const missing = trackCov ? trackCov.missing : (cov?.missing_count ?? 0)}
    {@const stale = trackCov ? trackCov.stale : (cov?.stale_count ?? 0)}
    <li
      class="item"
      class:active-scope={active}
      class:is-draft={chapters.draft?.from === mark.id}
    >
      {#if editing && editing.id === mark.id}
        <div class="edit">
          <input
            class="e-title"
            type="text"
            bind:value={editing.title}
            maxlength="120"
            placeholder="标题"
            onkeydown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                onCommitEdit();
              } else if (e.key === 'Escape') {
                onCancelEdit();
              }
            }}
          />
          <div class="e-times">
            <input class="e-time" type="text" bind:value={editing.start} title="起点（mm:ss.mmm）" />
            <span>→</span>
            <input
              class="e-time"
              type="text"
              bind:value={editing.end}
              title="终点（mm:ss.mmm）"
              placeholder="终点"
            />
          </div>
          <div class="e-actions">
            <MacButton variant="primary" size="sm" onclick={onCommitEdit}>保存</MacButton>
            <MacButton variant="ghost" size="sm" onclick={onCancelEdit}>取消</MacButton>
          </div>
        </div>
      {:else}
        <div class="row-top">
          <button
            class="jump"
            onclick={() => seekToMark(mark.id)}
            title={`跳到 ${formatClock(mark.start)}`}
          >
            {#if ord}
              <span class="ord">#{ord}</span>
            {/if}
            <span class="t">{mark.title || '未命名'}</span>
            {#if chapters.activeLeases.some((l) => l.chapter_id === mark.id)}
              <span class="lease-lock" title="Agent 并行锁定中">
                <Icon name="lock" size={11} />
              </span>
            {/if}
            {#if active}
              <span class="active-dot" title="当前活跃处理范围 / Agent 作用域"></span>
            {/if}
          </button>
          <span class="times">
            {#if mark.end !== null}
              {formatClock(mark.start)}→{formatClock(mark.end)} · {compactDur(
                mark.end - mark.start,
              )}
            {/if}
          </span>
        </div>

        <div class="row-bottom">
          <div class="pills">
            {#if cov}
              <span class="pill neutral" title={cov.cue_count ? `字幕 #${cov.cue_from}–#${cov.cue_to}` : '该章节暂无字幕'}>
                {cov.cue_count} 句
              </span>
              {#if cov.cue_count > 0}
                {#if translated === cov.cue_count && stale === 0}
                  <span class="pill ok">已译 {translated}/{cov.cue_count}</span>
                {:else if translated > 0}
                  <span class="pill accent">已译 {translated}/{cov.cue_count}</span>
                {:else}
                  <span class="pill muted">待译 {missing}</span>
                {/if}
                {#if stale > 0}
                  <span class="pill warn">过期 {stale}</span>
                {/if}
              {/if}
              {#if cov.handoff_pending > 0}
                <button
                  type="button"
                  class="pill handoff"
                  onclick={() => openHandoffPanel(mark.id)}
                  title="点击跳转到人耳交接面板并筛选此章节"
                >
                  人耳 {cov.handoff_pending}
                </button>
              {/if}
              {#if cov.qa_pending > 0}
                <button
                  type="button"
                  class="pill qa-link"
                  onclick={() => {
                    openQaPanel('listen', mark.id);
                    void refreshQa();
                  }}
                  title="点击跳转到听写补漏并筛选此章节"
                >
                  质检 {cov.qa_pending}
                </button>
              {/if}
            {/if}
          </div>

          <div class="row-actions">
            <button
              type="button"
              class="scope-btn"
              class:on={active}
              onclick={() => onUseAsClip(mark)}
              title="设为处理范围：润色 / 翻译 / 导出通用这一段"
            >
              {active ? '当前范围' : '设为范围'}
            </button>
            <button
              type="button"
              class="iconbtn"
              onclick={() => onUseAsTranscribe(mark)}
              title="发送到转写页只转写这一章"
              aria-label="局部转写此章"
            >
              <Icon name="range" size={11} />
            </button>
            <button
              type="button"
              class="iconbtn"
              onclick={() => void splitChapterAtPlayhead(mark.id)}
              title="在当前播放头处拆分这一章"
              aria-label="拆分章节"
            >
              <Icon name="split" size={11} />
            </button>
            <button
              type="button"
              class="iconbtn"
              onclick={() => onBeginEdit(mark)}
              title="改名或调整起止时间"
              aria-label="编辑章节"
            >
              <Icon name="pencil" size={11} />
            </button>
            <button
              type="button"
              class="iconbtn"
              onclick={() => void removeMark(mark.id)}
              title="删除此章（可 ⌘Z 撤回）"
              aria-label="删除章节"
            >
              <Icon name="trash" size={11} />
            </button>
          </div>
        </div>
      {/if}
    </li>
  {/each}
</ul>

<style>
  .list {
    list-style: none;
    margin: 0;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .item {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    border-radius: 7px;
    padding: 6px 7px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .item:hover {
    background: var(--hover);
  }
  .item.active-scope {
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }
  .item.is-draft {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
  }
  .row-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    min-width: 0;
  }
  .jump {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 5px;
    background: transparent;
    border: 0;
    padding: 0;
    text-align: left;
    color: var(--ink);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
  }
  .ord {
    flex: none;
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    padding: 0 var(--sp-1);
    height: 15px;
    line-height: 15px;
    border-radius: 4px;
    background: var(--well);
    color: var(--ink-2);
  }
  .item.active-scope .ord {
    background: var(--accent);
    color: var(--on-accent);
  }
  .t {
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
  .lease-lock {
    flex: none;
    display: inline-flex;
    align-items: center;
    color: var(--warn);
  }
  .active-dot {
    flex: none;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
  }
  .times {
    flex: none;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .row-bottom {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    flex-wrap: wrap;
  }
  .pills {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
    min-width: 0;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 5px;
    border-radius: 4px;
    font-size: var(--fs-label);
    line-height: 17px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    border: 0;
  }
  .pill.neutral {
    background: var(--well);
    color: var(--ink-2);
  }
  .pill.muted {
    background: transparent;
    color: var(--ink-3);
    padding: 0 3px;
  }
  .pill.ok {
    background: var(--success-soft);
    color: var(--success);
    font-weight: 500;
  }
  .pill.accent {
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 500;
  }
  .pill.warn {
    background: var(--warn-soft);
    color: var(--warn);
    font-weight: 500;
  }
  .pill.handoff {
    background: var(--warn-soft);
    color: var(--warn);
    font-weight: 600;
    cursor: pointer;
    border: 1px solid color-mix(in srgb, var(--warn) 30%, transparent);
  }
  .pill.handoff:hover {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
  }
  .pill.qa-link {
    background: var(--fill);
    color: var(--ink-2);
    font-weight: 600;
    cursor: pointer;
    border: 1px solid var(--line);
  }
  .pill.qa-link:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }
  .row-actions {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    margin-left: auto;
  }
  .scope-btn {
    height: 20px;
    padding: 0 6px;
    border-radius: 4px;
    border: 1px solid var(--btn-line);
    background: var(--raise);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
  }
  .scope-btn:hover {
    border-color: var(--accent-line);
    color: var(--accent-text);
  }
  .scope-btn.on {
    border-color: var(--accent-line);
    background: var(--accent);
    color: var(--on-accent);
  }
  .iconbtn {
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: var(--rad-control);
    border: 0;
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    opacity: 0.78;
  }
  .item:hover .iconbtn,
  .item:focus-within .iconbtn,
  .iconbtn:hover {
    opacity: 1;
  }
  .iconbtn:hover {
    background: var(--line);
    color: var(--ink);
  }
  .edit {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: 2px 0;
  }
  .e-title,
  .e-time {
    height: 24px;
    padding: 0 6px;
    font-size: 12px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
  }
  .e-title {
    width: 100%;
  }
  .e-times {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: 11px;
    color: var(--ink-3);
  }
  .e-time {
    width: 84px;
    font-variant-numeric: tabular-nums;
  }
  .e-actions {
    display: flex;
    gap: 6px;
  }
</style>
