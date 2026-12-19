<script lang="ts">
  /**
   * 一张专名实体卡（角色 / 术语 / 地名）。
   *
   * 交互契约（**不许改回裸 input 那一套**）：
   * - 所有可编辑点在 `blur` / `⏎` 提交，**不做按键即时保存**（日文 IME 组合期会
   *   把半截假名当成一次保存）；
   * - 别名用 TagChip 胶囊，`×` 删除，`+ 添错词` 追加；追加走 `⏎` 或聚焦离开；
   * - 命中计数由父组件传入（`exact` / `suspect`），点它直接跳巡检分区。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, SelectControl, TagChip } from '../ui';
  import type { GlossaryEntity } from '../../lib/glossaryApi';

  let {
    entity,
    hits = { exact: 0, suspect: 0 },
    onpatch,
    onremove,
    onscanhits,
  }: {
    entity: GlossaryEntity;
    hits?: { exact: number; suspect: number };
    onpatch: (patch: Partial<GlossaryEntity>) => void;
    onremove: () => void;
    onscanhits?: () => void;
  } = $props();

  let adding = $state(false);
  let aliasDraft = $state('');
  let aliasInputEl = $state<HTMLInputElement | null>(null);

  const KIND_LABELS: Record<string, string> = {
    person: '人名',
    term: '术语',
    place: '地名',
    other: '其他',
  };

  async function startAddAlias() {
    adding = true;
    await tick();
    aliasInputEl?.focus();
  }

  function commitAlias() {
    const next = aliasDraft.trim().slice(0, 60);
    aliasDraft = '';
    adding = false;
    if (!next) return;
    if (next === entity.canonical || entity.aliases.includes(next)) return;
    onpatch({ aliases: [...entity.aliases, next] });
  }

  function removeAlias(alias: string) {
    onpatch({ aliases: entity.aliases.filter((item) => item !== alias) });
  }
</script>

<div class="ec">
  <div class="ec-head">
    <div class="ec-head-left">
      <SelectControl
        class="ec-kind"
        size="sm"
        value={entity.kind}
        ariaLabel="类型"
        options={Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label }))}
        onchange={(e) => onpatch({ kind: e.currentTarget.value as GlossaryEntity['kind'] })}
      />
      {#if entity.reading}
        <span class="ec-reading" title="读音（0-token 音近扫描的锚点）">{entity.reading}</span>
      {/if}
    </div>

    <div class="ec-head-right">
      <MacButton
        variant="ghost"
        size="sm"
        class="ec-asr"
        active={entity.asr_hint}
        ariaPressed={entity.asr_hint}
        ariaLabel="ASR 热词"
        title={entity.asr_hint ? '已作为热词注入 ASR（只送规范写法）' : '不作为 ASR 热词'}
        onclick={() => onpatch({ asr_hint: !entity.asr_hint })}
      >
        ASR
      </MacButton>
      <IconButton
        class="ec-del"
        label={`删除 ${entity.canonical || '这条'} 词条`}
        onclick={onremove}
        size="sm"
      >
        <Icon name="trash" size={11} />
      </IconButton>
    </div>
  </div>

  <div class="ec-pair">
    <input
      class="ec-canon"
      type="text"
      value={entity.canonical}
      placeholder="原文规范写法"
      aria-label="原文规范写法"
      onblur={(e) => {
        const next = e.currentTarget.value.trim();
        if (next && next !== entity.canonical) onpatch({ canonical: next });
        else e.currentTarget.value = entity.canonical;
      }}
      onkeydown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
      }}
    />

    <span class="ec-arrow" aria-hidden="true">→</span>

    <input
      class="ec-target"
      type="text"
      value={entity.target}
      placeholder="译名（可空）"
      aria-label="目标语译名"
      onblur={(e) => {
        const next = e.currentTarget.value.trim();
        if (next !== entity.target) onpatch({ target: next });
      }}
      onkeydown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
      }}
    />
  </div>

  <div class="ec-aliases">
    {#each entity.aliases as alias (alias)}
      <TagChip
        variant="surface"
        size="xs"
        label={alias}
        removable
        removeLabel={`删除别名 ${alias}`}
        onremove={() => removeAlias(alias)}
      />
    {/each}
    {#if adding}
      <input
        bind:this={aliasInputEl}
        class="ec-alias-input"
        type="text"
        bind:value={aliasDraft}
        placeholder="错词 / 异体"
        aria-label="追加别名"
        onblur={commitAlias}
        onkeydown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            commitAlias();
          } else if (e.key === 'Escape') {
            aliasDraft = '';
            adding = false;
          }
        }}
      />
    {:else}
      <MacButton
        variant="ghost"
        size="sm"
        class="ec-add-alias"
        onclick={() => void startAddAlias()}
      >
        + 添错词
      </MacButton>
    {/if}
  </div>

  <div class="ec-foot">
    <input
      class="ec-note"
      type="text"
      value={entity.note}
      placeholder="备注：角色关系 / 称呼"
      aria-label="备注"
      onblur={(e) => {
        const next = e.currentTarget.value.trim();
        if (next !== entity.note) onpatch({ note: next });
      }}
      onkeydown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
      }}
    />
    {#if hits.exact || hits.suspect}
      <MacButton
        variant="ghost"
        size="sm"
        class="ec-hits"
        title="点开巡检队列"
        onclick={() => onscanhits?.()}
      >
        精确 <b>{hits.exact}</b> · 疑似 <b>{hits.suspect}</b>
      </MacButton>
    {/if}
  </div>
</div>

<style>
  .ec {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
  }
  .ec-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
  }
  .ec-head-left,
  .ec-head-right {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .ec-head-right {
    flex: none;
  }
  .ec-head-left :global(.ec-kind) {
    flex: none;
  }
  .ec-reading {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-family: var(--font-mono);
  }
  .ec-head-right :global(.ec-asr) {
    flex: none;
    height: 20px;
    padding: 0 7px;
    border: 1px solid var(--line);
    border-radius: var(--rad-pill);
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-family: var(--font-mono);
    letter-spacing: 0.02em;
  }
  .ec-head-right :global(.ec-asr:hover:not(:disabled)) {
    border-color: var(--btn-line-hover);
    color: var(--ink);
  }
  .ec-head-right :global(.ec-asr.ui-btn-active) {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .ec-head-right :global(.ec-del) {
    width: 22px;
    height: 22px;
    color: var(--ink-3);
  }
  .ec-head-right :global(.ec-del:hover:not(:disabled)) {
    color: var(--danger);
    background: var(--danger-soft);
  }

  .ec-pair {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .ec-canon,
  .ec-target,
  .ec-note,
  .ec-alias-input {
    min-width: 0;
    width: 100%;
    border-radius: var(--rad-control);
    color: var(--ink);
    font-family: var(--font-sans);
    outline: none;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .ec-canon,
  .ec-target {
    height: 26px;
    padding: 0 var(--sp-2);
    border: 1px solid var(--line-2);
    background: var(--canvas);
    font-size: var(--fs-ui);
  }
  .ec-canon {
    font-family: var(--font-cue);
    font-weight: 600;
  }
  .ec-target {
    color: var(--ink-2);
  }
  .ec-canon:hover,
  .ec-target:hover {
    border-color: var(--line);
  }
  .ec-canon:focus,
  .ec-target:focus,
  .ec-note:focus,
  .ec-alias-input:focus {
    border-color: var(--accent-ui);
    background: var(--input-bg-focus);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .ec-arrow {
    flex: none;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }

  .ec-aliases {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .ec-aliases :global(.ec-add-alias) {
    height: 20px;
    padding: 0 7px;
    border-radius: var(--rad-pill);
    border: 1px dashed var(--line);
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .ec-aliases :global(.ec-add-alias:hover:not(:disabled)) {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .ec-alias-input {
    width: 108px;
    height: 22px;
    padding: 0 6px;
    border: 1px solid var(--accent-line);
    background: var(--input-bg-focus);
    font-size: var(--fs-label);
  }

  .ec-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
    min-width: 0;
  }
  .ec-note {
    flex: 1 1 auto;
    height: 22px;
    padding: 0 6px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .ec-note:hover {
    border-color: var(--line-2);
    background: var(--canvas);
  }
  .ec-foot :global(.ec-hits) {
    flex: none;
    height: 20px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .ec-foot :global(.ec-hits b) {
    color: var(--ink-2);
    font-weight: 600;
  }
  .ec-foot :global(.ec-hits:hover b) {
    color: var(--accent-text);
  }
</style>
