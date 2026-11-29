<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet } from '../ui';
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

<ModalSheet
  bind:open={glossary.open}
  title="本片专名词表"
  subtitle="按当前影片自动保存；复制提示词与自动 API 都会自动带入（润色 / 重排 / 翻译通用）。"
  width={680}
>
  <div class="gl-body">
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
      <MacButton
        variant="primary"
        size="sm"
        disabled={glossary.saving || !draftSrc.trim() || !draftDst.trim()}
        onclick={() => void addEntry()}
      >
        添加
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => (bulkOpen = !bulkOpen)}
      >
        {bulkOpen ? '收起批量' : '批量导入'}
      </MacButton>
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
          <MacButton
            variant="primary"
            size="sm"
            disabled={glossary.saving || !bulkText.trim()}
            onclick={() => void importBulk()}
          >
            导入词条
          </MacButton>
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
  </div>

  {#snippet footer()}
    <div class="gl-foot">
      <span class="gl-count">
        共 <b>{glossary.entries.length}</b> 条{glossary.saving ? ' · 保存中…' : ''}
      </span>
      <div class="gl-foot-actions">
        {#if glossary.entries.length}
          <MacButton
            variant="destructive"
            size="sm"
            disabled={glossary.saving}
            onclick={() => void clearAll()}
          >
            清空词表
          </MacButton>
        {/if}
        <MacButton variant="secondary" size="sm" onclick={close}>完成</MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .gl-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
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
    color: var(--ink);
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
    color: var(--ink-3);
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
    border: 0.5px solid var(--line-2);
  }
  .gl-bulk-box {
    width: 100%;
    resize: vertical;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--surface);
    color: var(--ink);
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
    color: var(--ink-3);
  }

  .gl-list {
    min-height: 140px;
    max-height: 300px;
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
    color: var(--ink-3);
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
    color: var(--ink-3);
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
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .gl-count {
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .gl-foot-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
