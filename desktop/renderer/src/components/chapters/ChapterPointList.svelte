<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import type { ChapterMark } from '../../lib/api';
  import { formatClock } from '../../lib/clipRange';
  import { chapters, removeMark, seekToMark } from '../../lib/chapters.svelte';
  import type { EditingMark } from './ChapterRangeList.svelte';

  let {
    pointMarks,
    editing = $bindable<EditingMark | null>(null),
    onBeginEdit,
    onCommitEdit,
    onCancelEdit,
  }: {
    pointMarks: ChapterMark[];
    editing?: EditingMark | null;
    onBeginEdit: (mark: ChapterMark) => void;
    onCommitEdit: () => void;
    onCancelEdit: () => void;
  } = $props();
</script>

<section class="points-section" aria-label="独立时刻点">
  <header class="section-head">
    <b>时刻点</b>
    <span class="section-hint">{pointMarks.length} 个 · 独立书签，不切分章节、不写入导出容器</span>
  </header>
  <ul class="list point-list">
    {#each pointMarks as mark (mark.id)}
      <li class="item point" class:is-draft={chapters.draft?.from === mark.id}>
        {#if editing && editing.id === mark.id}
          <div class="edit">
            <input
              class="e-title"
              type="text"
              bind:value={editing.title}
              maxlength="120"
              placeholder="时刻点标题"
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
              <input class="e-time" type="text" bind:value={editing.start} title="时刻（mm:ss.mmm）" />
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
              <span class="kind" aria-hidden="true">◆</span>
              <span class="t">{mark.title || '未命名'}</span>
            </button>
            <span class="times">{formatClock(mark.start)}</span>
          </div>
          <div class="row-bottom point-ops">
            <span class="pill muted">时刻点</span>
            <div class="row-actions">
              <button
                type="button"
                class="iconbtn"
                onclick={() => onBeginEdit(mark)}
                title="改名或调整时间"
                aria-label="编辑时刻点"
              >
                <Icon name="pencil" size={11} />
              </button>
              <button
                type="button"
                class="iconbtn"
                onclick={() => void removeMark(mark.id)}
                title="删除时刻点（可 ⌘Z 撤回）"
                aria-label="删除时刻点"
              >
                <Icon name="trash" size={11} />
              </button>
            </div>
          </div>
        {/if}
      </li>
    {/each}
  </ul>
</section>

<style>
  .points-section {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .section-head {
    display: flex;
    align-items: baseline;
    gap: 6px;
    padding: 2px 2px 0;
  }
  .section-head b {
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .section-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .list {
    list-style: none;
    margin: 0;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    display: flex;
    flex-direction: column;
    gap: 0;
  }
  .item.point {
    display: flex;
    flex-direction: column;
    gap: 2px;
    border-radius: 7px;
    padding: 6px 7px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .item.point:hover {
    background: var(--hover);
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
  .kind {
    color: var(--accent);
    font-size: var(--fs-label);
    width: 12px;
    text-align: center;
    flex: none;
  }
  .t {
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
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
  .pill.muted {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 3px;
    border-radius: 4px;
    font-size: var(--fs-label);
    line-height: 17px;
    background: transparent;
    color: var(--ink-3);
  }
  .row-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin-left: auto;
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
