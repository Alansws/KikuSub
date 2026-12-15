<script lang="ts">
  /**
   * 一张专名实体卡（角色 / 术语 / 地名）。
   *
   * 这一行是「一眼看清」的全部信息密度，从 2026-12-13（Q1）v1 的裸 `<input>` 三连
   * 升级而来：旧版没有列头、没有别名 Tag、没有片内命中数、`#each` 还拿 `src` 当
   * key（改名字会重建 DOM 丢焦点、同 `src` 静默覆盖）。
   *
   * 交互契约（**不许改回裸 input 那一套**）：
   * - 所有可编辑点在 `blur` / `⏎` 提交，**不做按键即时保存**（日文 IME 组合期会
   *   把半截假名当成一次保存）；
   * - 别名用 Tag Chips，`×` 删除，`+` 追加；追加走 `⏎` 或聚焦离开；
   * - 命中计数由父组件传入（`exact` / `suspect`），点它直接跳巡检分区。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, SelectControl } from '../ui';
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

  const KIND_LABELS: Record<string, string> = {
    person: '人名',
    term: '术语',
    place: '地名',
    other: '其他',
  };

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
  <div class="ec-line">
    <SelectControl
      class="ec-kind"
      size="sm"
      value={entity.kind}
      ariaLabel="类型"
      options={Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label }))}
      onchange={(e) => onpatch({ kind: e.currentTarget.value as GlossaryEntity['kind'] })}
    />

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

    {#if entity.reading}
      <span class="ec-reading" title="读音（0-token 音近扫描的锚点）">{entity.reading}</span>
    {/if}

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

    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="ec-asr"
      active={entity.asr_hint}
      ariaPressed={entity.asr_hint}
      ariaLabel="ASR 热词"
      title={entity.asr_hint ? '已作为热词注入 ASR（只送规范写法）' : '不作为 ASR 热词'}
      onclick={() => onpatch({ asr_hint: !entity.asr_hint })}
    >
      ASR
    </MacButton>

    <IconButton label={`删除 ${entity.canonical || '这条'} 词条`} onclick={onremove} size="sm">
      <Icon name="trash" size={11} />
    </IconButton>
  </div>

  <div class="ec-line aliases">
    {#each entity.aliases as alias (alias)}
      <span class="ec-tag">
        <span class="ec-tag-text">{alias}</span>
        <IconButton
          class="ec-tag-x"
          label={`删除别名 ${alias}`}
          size="sm"
          onclick={() => removeAlias(alias)}
        >
          <Icon name="close" size={8} />
        </IconButton>
      </span>
    {/each}
    {#if adding}
      <input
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
      <MacButton variant="ghost" size="sm" class="ec-tag add" onclick={() => (adding = true)}>
        + 添错词
      </MacButton>
    {/if}
  </div>

  <div class="ec-line foot">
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
        片内命中：精确 <b>{hits.exact}</b> 处 · 疑似 <b>{hits.suspect}</b> 处
      </MacButton>
    {/if}
  </div>
</div>

<style>
  .ec {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
  }
  .ec-line {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .ec-line.aliases {
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .ec-line.foot {
    gap: var(--sp-2);
  }
  .ec-kind {
    flex: none;
    height: 22px;
    padding: 0 var(--sp-1);
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--surface);
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .ec-canon,
  .ec-target,
  .ec-note,
  .ec-alias-input {
    min-width: 0;
    height: 24px;
    padding: 0 6px;
    border: 1px solid transparent;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink);
    font-size: var(--fs-ui);
  }
  .ec-canon {
    flex: 1 1 96px;
    font-weight: 600;
  }
  .ec-target {
    flex: 1 1 76px;
    color: var(--ink-2);
  }
  .ec-note {
    flex: 1 1 auto;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .ec-canon:hover,
  .ec-target:hover,
  .ec-note:hover,
  .ec-alias-input:hover {
    border-color: var(--line-2);
  }
  .ec-canon:focus,
  .ec-target:focus,
  .ec-note:focus,
  .ec-alias-input:focus {
    outline: none;
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }
  .ec-arrow {
    flex: none;
    color: var(--ink-3);
    font-size: var(--fs-mono);
  }
  .ec-reading {
    flex: none;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--line-2);
    color: var(--ink-2);
    font-size: var(--fs-mono);
    font-family: var(--font-mono);
  }
  .ec-asr {
    flex: none;
    height: 20px;
    padding: 0 6px;
    border: 1px solid var(--line);
    border-radius: var(--rad-pill);
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-family: var(--font-mono);
    letter-spacing: 0.02em;
    cursor: pointer;
  }
  .ec-asr.on {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .ec-tag {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    max-width: 100%;
    padding: 1px var(--sp-1) 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--line-2);
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .ec-tag-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ec-tag-x {
    border: 0;
    padding: 0 2px;
    background: transparent;
    color: var(--ink-3);
    font-size: 11px;
    line-height: 1;
    cursor: pointer;
  }
  .ec-tag-x:hover {
    color: var(--danger);
  }
  .ec-tag.add {
    border: 1px dashed var(--line);
    background: transparent;
    color: var(--ink-3);
    cursor: pointer;
  }
  .ec-tag.add:hover {
    border-color: var(--accent-line);
    color: var(--accent-text);
  }
  .ec-alias-input {
    width: 92px;
    height: 20px;
    padding: 0 var(--sp-1);
    border: 1px solid var(--accent-line);
    font-size: var(--fs-label);
  }
  .ec-hits {
    flex: none;
    border: 0;
    padding: 0;
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
    cursor: pointer;
    font-variant-numeric: tabular-nums;
  }
  .ec-hits b {
    color: var(--ink-2);
    font-weight: 600;
  }
  .ec-hits:hover b {
    color: var(--accent-text);
  }
</style>
