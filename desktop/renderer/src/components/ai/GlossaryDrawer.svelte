<script lang="ts">
  /**
   * 本片专名词表抽屉 / 弹窗（润色 / 重排 / 翻译三页共用）。
   *
   * 修改即时落盘，提示词复制与自动 API 任务会自动带入这批词条。
   */
  import Icon from '../Icon.svelte';
  import { portal } from '../../lib/portal';
  import type { GlossaryEntry } from '../../lib/api';
  import { glossary, parseBulkGlossary, saveGlossaryEntries } from '../../lib/glossary.svelte';

  let draftSrc = $state('');
  let draftDst = $state('');
  let draftNote = $state('');
  let bulkOpen = $state(false);
  let bulkText = $state('');

  function close() {
    glossary.open = false;
  }

  async function addEntry() {
    const src = draftSrc.trim();
    const dst = draftDst.trim();
    const note = draftNote.trim();
    if (!src || !dst) return;
    const next = glossary.entries.filter((e) => e.src !== src);
    next.push({ src, dst, note });
    const ok = await saveGlossaryEntries(next);
    if (ok) {
      draftSrc = '';
      draftDst = '';
      draftNote = '';
    }
  }

  async function updateEntry(index: number, patch: Partial<GlossaryEntry>) {
    const current = glossary.entries[index];
    if (!current) return;
    const merged: GlossaryEntry = {
      src: (patch.src ?? current.src).trim(),
      dst: (patch.dst ?? current.dst).trim(),
      note: (patch.note ?? current.note).trim(),
    };
    if (!merged.src || !merged.dst) return;
    if (
      merged.src === current.src &&
      merged.dst === current.dst &&
      merged.note === current.note
    ) {
      return;
    }
    const next = glossary.entries.map((e, i) => (i === index ? merged : e));
    await saveGlossaryEntries(next);
  }

  async function removeEntry(index: number) {
    const next = glossary.entries.filter((_, i) => i !== index);
    await saveGlossaryEntries(next);
  }

  async function importBulk() {
    const parsed = parseBulkGlossary(bulkText);
    if (!parsed.length) return;
    const map = new Map<string, GlossaryEntry>();
    for (const item of glossary.entries) map.set(item.src, item);
    for (const item of parsed) map.set(item.src, item);
    const ok = await saveGlossaryEntries([...map.values()]);
    if (ok) {
      bulkText = '';
      bulkOpen = false;
    }
  }

  async function clearAll() {
    if (!glossary.entries.length) return;
    await saveGlossaryEntries([]);
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key === 'Escape' && glossary.open) close();
  }}
/>

{#if glossary.open}
  <button
    class="gl-backdrop"
    type="button"
    use:portal
    aria-label="关闭专名词表"
    onclick={close}
  ></button>
  <section
    class="gl-dialog"
    use:portal
    role="dialog"
    aria-modal="true"
    aria-label="本片专名词表"
  >
    <header class="gl-head">
      <div class="gl-head-copy">
        <h2 class="gl-title">本片专名词表</h2>
        <p class="gl-sub">
          按当前影片自动保存；复制提示词与自动 API 都会自动带入（润色 / 重排 / 翻译通用）。
        </p>
      </div>
      <button class="gl-close" type="button" onclick={close} aria-label="关闭">
        <Icon name="close" size={14} />
      </button>
    </header>

    <div class="gl-add">
      <input
        class="gl-input"
        type="text"
        placeholder="原文（如：千尋 / きおう）"
        bind:value={draftSrc}
        onkeydown={(e) => {
          if (e.key === 'Enter') void addEntry();
        }}
      />
      <span class="gl-arrow" aria-hidden="true">→</span>
      <input
        class="gl-input"
        type="text"
        placeholder="指定写法或译法（如：千寻 / 気圧）"
        bind:value={draftDst}
        onkeydown={(e) => {
          if (e.key === 'Enter') void addEntry();
        }}
      />
      <input
        class="gl-input note"
        type="text"
        placeholder="备注（可选）"
        bind:value={draftNote}
        onkeydown={(e) => {
          if (e.key === 'Enter') void addEntry();
        }}
      />
      <button
        class="btn primary sm"
        type="button"
        disabled={glossary.saving || !draftSrc.trim() || !draftDst.trim()}
        onclick={() => void addEntry()}
      >
        添加
      </button>
      <button
        class="btn soft sm"
        type="button"
        onclick={() => (bulkOpen = !bulkOpen)}
      >
        {bulkOpen ? '收起批量' : '批量导入'}
      </button>
    </div>

    {#if bulkOpen}
      <div class="gl-bulk">
        <textarea
          class="gl-bulk-box"
          rows="4"
          bind:value={bulkText}
          spellcheck="false"
          placeholder={'每行一条，支持 原词=译法 或 原词 -> 译法\n千尋 -> 千寻 | 主角\nハク = 白龙'}
        ></textarea>
        <div class="gl-bulk-foot">
          <span class="gl-hint">支持 -> / → / = / : / Tab 分隔，可用 | 备注</span>
          <button
            class="btn primary sm"
            type="button"
            disabled={glossary.saving || !bulkText.trim()}
            onclick={() => void importBulk()}
          >
            导入词条
          </button>
        </div>
      </div>
    {/if}

    <div class="gl-list">
      {#if !glossary.entries.length}
        <div class="gl-empty">
          还没有词条。添加角色名、地名或固定译法后，生成提示词和自动翻译都会统一按它执行。
        </div>
      {:else}
        {#each glossary.entries as entry, idx (entry.src)}
          <div class="gl-row">
            <input
              class="gl-cell"
              type="text"
              value={entry.src}
              aria-label="原文词条"
              onblur={(e) => void updateEntry(idx, { src: e.currentTarget.value })}
            />
            <span class="gl-arrow" aria-hidden="true">→</span>
            <input
              class="gl-cell"
              type="text"
              value={entry.dst}
              aria-label="目标译法"
              onblur={(e) => void updateEntry(idx, { dst: e.currentTarget.value })}
            />
            <input
              class="gl-cell note"
              type="text"
              value={entry.note}
              placeholder="备注"
              aria-label="词条备注"
              onblur={(e) => void updateEntry(idx, { note: e.currentTarget.value })}
            />
            <button
              class="gl-del"
              type="button"
              title="删除词条"
              aria-label={`删除 ${entry.src}`}
              onclick={() => void removeEntry(idx)}
            >
              <Icon name="trash" size={12} />
            </button>
          </div>
        {/each}
      {/if}
    </div>

    <footer class="gl-foot">
      <span class="gl-count">
        共 <b>{glossary.entries.length}</b> 条{glossary.saving ? ' · 保存中…' : ''}
      </span>
      <div class="gl-foot-actions">
        {#if glossary.entries.length}
          <button
            class="btn ghost sm danger"
            type="button"
            disabled={glossary.saving}
            onclick={() => void clearAll()}
          >
            清空词表
          </button>
        {/if}
        <button class="btn soft sm" type="button" onclick={close}>完成</button>
      </div>
    </footer>
  </section>
{/if}

<style>
  .gl-backdrop {
    position: fixed;
    inset: 0;
    z-index: 80;
    border: 0;
    padding: 0;
    margin: 0;
    background: var(--scrim);
  }
  .gl-dialog {
    position: fixed;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    z-index: 81;
    width: min(680px, calc(100vw - 48px));
    max-height: min(560px, calc(100vh - 64px));
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-5);
    border-radius: var(--rad-panel);
    background: var(--paper);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
  }
  .gl-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .gl-head-copy {
    min-width: 0;
  }
  .gl-title {
    margin: 0;
    font-size: var(--fs-heading);
    line-height: var(--lh-heading);
    font-weight: 600;
    color: var(--text);
  }
  .gl-sub {
    margin: 2px 0 0;
    font-size: 12px;
    color: var(--text-2);
  }
  .gl-close {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--text-3);
    width: 26px;
    height: 26px;
    border-radius: var(--rad-control);
    display: grid;
    place-items: center;
    cursor: default;
  }
  .gl-close:hover {
    background: var(--fill);
    color: var(--text);
  }

  .gl-add {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .gl-input,
  .gl-cell {
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--text);
    font: inherit;
    font-size: 12.5px;
    min-width: 0;
    flex: 1 1 130px;
  }
  .gl-input.note,
  .gl-cell.note {
    flex: 0.7 1 90px;
  }
  .gl-input:focus,
  .gl-cell:focus {
    outline: 2px solid var(--accent-ring);
    outline-offset: -1px;
    background: var(--well-focus);
  }
  .gl-arrow {
    color: var(--text-3);
    font-size: 12px;
    flex: 0 0 auto;
  }

  .gl-bulk {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--well);
    border: 1px solid var(--line);
  }
  .gl-bulk-box {
    width: 100%;
    resize: vertical;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--canvas);
    color: var(--text);
    font: inherit;
    font-family: var(--font-mono);
    font-size: 12px;
    padding: var(--sp-2);
  }
  .gl-bulk-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .gl-hint {
    font-size: var(--fs-label);
    color: var(--text-3);
  }

  .gl-list {
    flex: 1;
    min-height: 140px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding-right: 2px;
  }
  .gl-empty {
    padding: var(--sp-6) var(--sp-4);
    text-align: center;
    border-radius: var(--rad-card);
    background: var(--well);
    color: var(--text-3);
    font-size: 12.5px;
  }
  .gl-row {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .gl-del {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--text-3);
    width: 26px;
    height: 26px;
    border-radius: var(--rad-control);
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    cursor: default;
  }
  .gl-del:hover {
    background: var(--danger-soft);
    color: var(--danger);
  }

  .gl-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding-top: var(--sp-2);
    border-top: 1px solid var(--line);
  }
  .gl-count {
    font-size: 12px;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .gl-foot-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
