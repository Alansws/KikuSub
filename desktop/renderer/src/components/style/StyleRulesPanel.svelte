<script lang="ts">
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { Badge, EmptyState, IconButton, MacButton, TagChip } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import { glossary } from '../../lib/glossary.svelte';
  import { conflictBadgeText, findGlossaryConflict } from '../../lib/specConflict';
  import { foldJpKey } from '../../lib/styleList';
  import {
    activeTermPrefs,
    effectiveInheritedTermPrefs,
    inheritedBannedZh,
    overriddenInheritedTermPrefs,
    removeStyleTermPref,
    saveProfileBannedZh,
    saveStyleTermPref,
    setStyleQuery,
    setViewingStyleProfile,
    styleMemory,
    viewingProfile,
  } from '../../lib/styleMemory.svelte';
  import type { StyleTermPref } from '../../lib/api';

  let { query = '' }: { query?: string } = $props();

  let bannedInput = $state('');
  let bannedSaving = $state(false);

  let addFormOpen = $state(false);
  let editingId = $state('');
  let overrideHint = $state('');
  let formJp = $state('');
  let formPrefer = $state('');
  let formAvoid = $state('');
  let formSaving = $state(false);
  let preferInputEl = $state<HTMLInputElement | null>(null);

  const profile = $derived(viewingProfile());
  const ownBanned = $derived(profile?.banned_zh ?? []);
  const inheritedBanned = $derived(inheritedBannedZh());

  const ownPrefs = $derived(activeTermPrefs());
  const effectiveInherited = $derived(effectiveInheritedTermPrefs());
  const overriddenInherited = $derived(overriddenInheritedTermPrefs());
  const showOverrideHint = $derived(
    Boolean(overrideHint) && foldJpKey(formJp) === foldJpKey(overrideHint),
  );

  const needle = $derived(query.trim().toLowerCase());

  function matchesQuery(row: StyleTermPref, q: string): boolean {
    if (!q) return true;
    if (row.jp.toLowerCase().includes(q)) return true;
    if (row.prefer.toLowerCase().includes(q)) return true;
    return (row.avoid || []).some((word) => word.toLowerCase().includes(q));
  }

  const ownFiltered = $derived(ownPrefs.filter((row) => matchesQuery(row, needle)));
  const inheritedActiveFiltered = $derived(
    effectiveInherited.filter((row) => matchesQuery(row, needle)),
  );
  const inheritedOverriddenFiltered = $derived(
    overriddenInherited.filter((row) => matchesQuery(row, needle)),
  );

  $effect(() => {
    void styleMemory.viewing;
    addFormOpen = false;
    editingId = '';
    overrideHint = '';
    bannedInput = '';
  });

  async function addBannedWords(): Promise<void> {
    if (bannedSaving) return;
    const raw = bannedInput.trim();
    if (!raw || !profile) return;
    const parts = raw
      .split(/[,，、]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!parts.length) return;
    bannedSaving = true;
    try {
      const ok = await saveProfileBannedZh(profile.id, [...ownBanned, ...parts]);
      if (ok) bannedInput = '';
    } finally {
      bannedSaving = false;
    }
  }

  async function removeBannedWord(word: string): Promise<void> {
    if (bannedSaving || !profile) return;
    bannedSaving = true;
    try {
      await saveProfileBannedZh(
        profile.id,
        ownBanned.filter((item) => item !== word),
      );
    } finally {
      bannedSaving = false;
    }
  }

  function openAddForm(): void {
    editingId = '';
    overrideHint = '';
    formJp = '';
    formPrefer = '';
    formAvoid = '';
    addFormOpen = true;
  }

  function openEditForm(row: StyleTermPref): void {
    addFormOpen = false;
    overrideHint = '';
    editingId = row.id;
    formJp = row.jp;
    formPrefer = row.prefer;
    formAvoid = (row.avoid || []).join('，');
  }

  function openOverrideForm(row: StyleTermPref): void {
    editingId = '';
    addFormOpen = true;
    formJp = row.jp;
    formPrefer = row.prefer;
    formAvoid = (row.avoid || []).join('，');
    overrideHint = row.jp;
    void tick().then(() => {
      preferInputEl?.focus();
      preferInputEl?.select();
    });
  }

  function cancelForm(): void {
    addFormOpen = false;
    editingId = '';
    overrideHint = '';
    formJp = '';
    formPrefer = '';
    formAvoid = '';
  }

  async function submitForm(): Promise<void> {
    if (formSaving) return;
    formSaving = true;
    try {
      const ok = await saveStyleTermPref({
        id: editingId || undefined,
        profile: styleMemory.viewing,
        jp: formJp,
        prefer: formPrefer,
        avoid: formAvoid,
      });
      if (ok) cancelForm();
    } finally {
      formSaving = false;
    }
  }

  async function deleteRule(row: StyleTermPref): Promise<void> {
    const ok = await confirmSheet({
      title: `删除术语规则「${row.jp}」？`,
      message: '删除后不再参与译文术语约束。',
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) {
      if (editingId === row.id) cancelForm();
      await removeStyleTermPref(row.id);
    }
  }

  function handleFormKeydown(e: KeyboardEvent): void {
    if (e.isComposing) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      e.stopPropagation();
      void submitForm();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      cancelForm();
    }
  }

  function handleBannedKeydown(e: KeyboardEvent): void {
    if (e.isComposing) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      e.stopPropagation();
      void addBannedWords();
    }
  }
</script>

<div class="rules-panel" data-sty-rules-panel>
  <section class="card banned-card" aria-label="全局禁词">
    <div class="card-head">
      <div class="card-title-wrap">
        <h2>全局禁词</h2>
        <span class="card-sub">翻译与质检时严禁出现在译文中</span>
      </div>
      <span class="card-count">
        本组 {ownBanned.length}{#if inheritedBanned.length} · 继承 {inheritedBanned.length}{/if}
      </span>
    </div>

    {#if ownBanned.length || inheritedBanned.length}
      <div class="chip-wrap">
        {#each ownBanned as word (word)}
          <TagChip
            variant="tag"
            size="sm"
            removable={true}
            removeLabel={`移除禁词 ${word}`}
            label={word}
            onremove={() => void removeBannedWord(word)}
          />
        {/each}
        {#each inheritedBanned as word (`inh-${word}`)}
          <TagChip
            variant="surface"
            size="sm"
            removable={false}
            label={word}
            count="继承"
            class="inherited-chip"
            title="继承自通用默认，点击编辑"
            onclick={() => setViewingStyleProfile('default')}
          />
        {/each}
      </div>
    {:else}
      <div class="banned-empty">暂无禁词，可在下方输入框添加</div>
    {/if}

    <div class="banned-add">
      <input
        class="field-input"
        type="text"
        bind:value={bannedInput}
        data-sty-banned-input
        placeholder="输入禁词，支持逗号或顿号分隔多个，回车添加"
        autocomplete="off"
        spellcheck="false"
        onkeydown={handleBannedKeydown}
      />
      <MacButton
        size="sm"
        variant="secondary"
        data-sty-banned-add
        disabled={!bannedInput.trim() || bannedSaving}
        onclick={() => void addBannedWords()}
      >
        添加
      </MacButton>
    </div>
  </section>

  <section class="card terms-card" aria-label="译法偏好">
    <div class="card-head">
      <div class="card-title-wrap">
        <h2>译法偏好</h2>
        <span class="card-sub">
          仅控制译文用词偏好，不改日语原文；人名、地名与作品设定请录在「本片专名」 · 本组 {ownPrefs.length} 条{#if effectiveInherited.length || overriddenInherited.length} · 继承通用默认生效 {effectiveInherited.length} 条{#if overriddenInherited.length}（另有 {overriddenInherited.length} 条已由本组覆写）{/if}{/if}
        </span>
      </div>
      <MacButton
        size="sm"
        variant="primary"
        data-sty-rule-add
        onclick={openAddForm}
      >
        <Icon name="plus" size={11} />
        新增规则
      </MacButton>
    </div>

    {#if addFormOpen}
      <div class="rule-form" data-sty-rule-form>
        <input
          class="field-input"
          type="text"
          bind:value={formJp}
          data-sty-rule-jp
          placeholder="日语原词"
          autocomplete="off"
          spellcheck="false"
          onkeydown={handleFormKeydown}
        />
        <span class="arrow" aria-hidden="true">→</span>
        <input
          class="field-input"
          type="text"
          bind:this={preferInputEl}
          bind:value={formPrefer}
          data-sty-rule-prefer
          placeholder="推荐译法"
          autocomplete="off"
          spellcheck="false"
          onkeydown={handleFormKeydown}
        />
        <input
          class="field-input avoid-input"
          type="text"
          bind:value={formAvoid}
          data-sty-rule-avoid
          placeholder="避开词（选填，逗号分隔）"
          autocomplete="off"
          spellcheck="false"
          onkeydown={handleFormKeydown}
        />
        <div class="form-acts">
          <MacButton
            size="sm"
            variant="secondary"
            onclick={cancelForm}
          >
            取消
          </MacButton>
          <MacButton
            size="sm"
            variant="primary"
            data-sty-rule-save
            disabled={!formJp.trim() || !formPrefer.trim() || formSaving}
            onclick={() => void submitForm()}
          >
            保存
          </MacButton>
        </div>
        {#if showOverrideHint}
          <div class="override-hint">将在当前分组新建覆写规则，不影响通用默认</div>
        {/if}
      </div>
    {/if}

    <div class="rules-scroll">
      {#if !ownFiltered.length && !inheritedActiveFiltered.length && !inheritedOverriddenFiltered.length}
        <EmptyState
          size="panel"
          icon={needle ? 'search' : 'list'}
          title={needle ? '没有匹配的译法偏好' : '当前分组暂无译法偏好'}
          text={needle ? '试试清空搜索词，或新增一条译法偏好' : '点击右上角「新增规则」添加日语原词与推荐译法'}
        >
          {#snippet actions()}
            {#if needle}
              <MacButton size="sm" variant="secondary" onclick={() => setStyleQuery('')}>
                清空搜索
              </MacButton>
            {:else}
              <MacButton size="sm" variant="secondary" onclick={openAddForm}>
                新增规则
              </MacButton>
            {/if}
          {/snippet}
        </EmptyState>
      {:else}
        {#if ownFiltered.length}
          <div class="rule-list" data-sty-own-rules>
            {#each ownFiltered as row (row.id)}
              {#if editingId === row.id}
                <div class="rule-form inline-edit-form" data-sty-rule-inline-form>
                  <input
                    class="field-input"
                    type="text"
                    bind:value={formJp}
                    data-sty-rule-jp
                    placeholder="日语原词"
                    autocomplete="off"
                    spellcheck="false"
                    onkeydown={handleFormKeydown}
                  />
                  <span class="arrow" aria-hidden="true">→</span>
                  <input
                    class="field-input"
                    type="text"
                    bind:value={formPrefer}
                    data-sty-rule-prefer
                    placeholder="推荐译法"
                    autocomplete="off"
                    spellcheck="false"
                    onkeydown={handleFormKeydown}
                  />
                  <input
                    class="field-input avoid-input"
                    type="text"
                    bind:value={formAvoid}
                    data-sty-rule-avoid
                    placeholder="避开词（选填，逗号分隔）"
                    autocomplete="off"
                    spellcheck="false"
                    onkeydown={handleFormKeydown}
                  />
                  <div class="form-acts">
                    <MacButton
                      size="sm"
                      variant="secondary"
                      onclick={cancelForm}
                    >
                      取消
                    </MacButton>
                    <MacButton
                      size="sm"
                      variant="primary"
                      data-sty-rule-save
                      disabled={!formJp.trim() || !formPrefer.trim() || formSaving}
                      onclick={() => void submitForm()}
                    >
                      保存
                    </MacButton>
                  </div>
                </div>
              {:else}
                {@const conflict = findGlossaryConflict(row.jp, glossary.entries)}
                <div class="rule-row">
                  <div class="col-jp">{row.jp}</div>
                  <div class="col-prefer">
                    <span class="arrow" aria-hidden="true">→</span>
                    <span>{row.prefer}</span>
                  </div>
                  <div class="col-avoid">
                    {#if row.avoid?.length}
                      <span class="avoid-pill">避开：{row.avoid.join('、')}</span>
                    {/if}
                    {#if conflict}
                      <Badge tone="info">{conflictBadgeText(conflict)}</Badge>
                    {/if}
                  </div>
                  <div class="row-acts">
                    <IconButton
                      size="sm"
                      label="编辑规则"
                      data-sty-rule-edit={row.id}
                      onclick={() => openEditForm(row)}
                    >
                      <Icon name="pencil" size={13} />
                    </IconButton>
                    <IconButton
                      size="sm"
                      class="rule-del-btn"
                      label="删除规则"
                      data-sty-rule-del={row.id}
                      onclick={() => void deleteRule(row)}
                    >
                      <Icon name="trash" size={13} />
                    </IconButton>
                  </div>
                </div>
              {/if}
            {/each}
          </div>
        {/if}

        {#if inheritedActiveFiltered.length || inheritedOverriddenFiltered.length}
          <div class="inherited-head">
            <span>
              继承自「通用默认」· 生效 {inheritedActiveFiltered.length} 条{#if inheritedOverriddenFiltered.length} · 已由本组覆写 {inheritedOverriddenFiltered.length} 条{/if}
            </span>
            <MacButton
              size="sm"
              variant="link"
              data-sty-goto-default
              onclick={() => setViewingStyleProfile('default')}
            >
              <span>前往通用默认编辑</span>
              <Icon name="arrow-right" size={11} />
            </MacButton>
          </div>
          <div class="rule-list inherited-list" data-sty-inherited-rules>
            {#each inheritedActiveFiltered as row (row.id)}
              <div class="rule-row inherited">
                <div class="col-jp">{row.jp}</div>
                <div class="col-prefer">
                  <span class="arrow" aria-hidden="true">→</span>
                  <span>{row.prefer}</span>
                </div>
                <div class="col-avoid">
                  {#if row.avoid?.length}
                    <span class="avoid-pill">避开：{row.avoid.join('、')}</span>
                  {/if}
                </div>
                <div class="row-badge">
                  <Badge tone="neutral">继承</Badge>
                  <MacButton
                    size="sm"
                    variant="ghost"
                    data-sty-rule-override={row.id}
                    onclick={() => openOverrideForm(row)}
                  >
                    本组覆写
                  </MacButton>
                </div>
              </div>
            {/each}
            {#each inheritedOverriddenFiltered as row (row.id)}
              <div class="rule-row inherited overridden">
                <div class="col-jp">{row.jp}</div>
                <div class="col-prefer">
                  <span class="arrow" aria-hidden="true">→</span>
                  <span>{row.prefer}</span>
                </div>
                <div class="col-avoid">
                  {#if row.avoid?.length}
                    <span class="avoid-pill">避开：{row.avoid.join('、')}</span>
                  {/if}
                </div>
                <div class="row-badge">
                  <Badge tone="neutral">已由本组覆写</Badge>
                </div>
              </div>
            {/each}
          </div>
        {/if}
      {/if}
    </div>
  </section>
</div>

<style>
  .rules-panel {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .terms-card {
    flex: 1;
    min-height: 0;
  }
  .card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .card-title-wrap {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .card-head h2 {
    margin: 0;
    font-size: var(--fs-section, 13px);
    font-weight: 600;
    color: var(--ink);
  }
  .card-sub {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .card-count {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .chip-wrap {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .chip-wrap :global(.inherited-chip) {
    border-style: dashed;
    opacity: 0.85;
  }
  .banned-empty {
    font-size: var(--fs-sm);
    color: var(--ink-muted);
    padding: 2px 0;
  }
  .banned-add {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin-top: 2px;
  }
  .field-input {
    flex: 1 1 0;
    min-width: 0;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    outline: none;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .field-input:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .rule-form {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    flex-wrap: wrap;
  }
  .avoid-input {
    flex: 1.2 1 160px;
  }
  .form-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .arrow {
    color: var(--ink-3);
    font-size: 12px;
    flex: 0 0 auto;
  }
  .rules-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .rule-list {
    display: flex;
    flex-direction: column;
  }
  .rule-row {
    display: grid;
    grid-template-columns: minmax(140px, 1.1fr) minmax(160px, 1.2fr) minmax(120px, 1.2fr) auto;
    align-items: center;
    gap: var(--sp-3);
    min-height: 36px;
    padding: 4px var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
    border-radius: 6px;
    transition: background var(--dur-fast) var(--ease);
  }
  .rule-row:last-child {
    border-bottom: 0;
  }
  .rule-row:hover {
    background: var(--fill);
  }
  .rule-row.inherited {
    opacity: 0.86;
  }
  .rule-row.inherited.overridden {
    opacity: 0.55;
  }
  .rule-row.inherited.overridden .col-jp,
  .rule-row.inherited.overridden .col-prefer {
    text-decoration: line-through;
    color: var(--ink-3);
  }
  .inline-edit-form {
    margin: 2px 0;
  }
  .override-hint {
    flex-basis: 100%;
    font-size: var(--fs-label);
    color: var(--accent-ui);
  }
  .col-jp {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
    word-break: break-word;
  }
  .col-prefer {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    color: var(--ink-2);
    word-break: break-word;
  }
  .col-avoid {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1);
    min-width: 0;
  }
  .avoid-pill {
    display: inline-flex;
    align-items: center;
    padding: 1px 7px;
    border-radius: var(--rad-pill);
    background: var(--danger-soft);
    color: var(--danger);
    font-size: var(--fs-label);
    line-height: 18px;
  }
  .row-acts {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    opacity: 0.55;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .rule-row:hover .row-acts,
  .rule-row:focus-within .row-acts {
    opacity: 1;
  }
  .row-acts :global(.rule-del-btn:hover) {
    color: var(--danger);
    background: var(--danger-soft);
  }
  .row-badge {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    gap: 6px;
    white-space: nowrap;
  }
  .inherited-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-2) var(--sp-2) 2px;
    margin-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
