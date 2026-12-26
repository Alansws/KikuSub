<script lang="ts">
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ScanQueuePanel from '../components/glossary/ScanQueuePanel.svelte';
  import ProjectSettingCard from '../components/glossary/ProjectSettingCard.svelte';
  import {
    Badge,
    CheckBox,
    EmptyState,
    IconButton,
    MacButton,
    SegmentedControl,
    SelectControl,
  } from '../components/ui';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    adoptExtractedCandidates,
    adoptGlobalMatches,
    applyHits,
    blankEntity,
    clearScan,
    generateExtractPrompt,
    glossary,
    loadGlobalGlossary,
    loadGlossary,
    parseManualExtract,
    promoteEntityToGlobal,
    rememberHitAsAlias,
    runApiExtract,
    saveGlobalEntries,
    saveGlossaryEntries,
    scanFilm,
    seedStarterGlobal,
    togglePick,
    type GlossaryEntity,
    type GlossaryHit,
  } from '../lib/glossary.svelte';
  import type { GlossaryEntityPayload, GlossaryExtractCandidate } from '../lib/glossaryApi';
  import { app, jumpToCue, toast } from '../lib/store.svelte';

  type LibraryTab = 'project' | 'global';
  type ExtractMode = 'api' | 'manual';

  let activeTab = $state<LibraryTab>('project');
  let settingExpanded = $state(false);
  let search = $state('');
  let showExtract = $state(false);
  let showScan = $state(false);
  let extractMode = $state<ExtractMode>('api');
  let manualReply = $state('');
  let pickedCandidates = $state<Record<string, boolean>>({});
  let editingId = $state('');
  let draft = $state<GlossaryEntityPayload | null>(null);
  let draftAliasesText = $state('');

  const KIND_LABELS: Record<GlossaryEntity['kind'], string> = {
    person: '人名',
    place: '地名',
    term: '设定',
    other: '其他',
  };

  onMount(() => {
    void loadGlossary();
    void loadGlobalGlossary();
  });

  const tabOptions = $derived([
    { value: 'project', label: '当前工程', badge: glossary.entries.length },
    { value: 'global', label: '我的总库', badge: glossary.globalEntries.length },
  ]);

  const activeList = $derived(
    activeTab === 'project' ? glossary.entries : glossary.globalEntries,
  );

  const filteredList = $derived.by(() => {
    const q = search.trim().toLowerCase();
    if (!q) return activeList;
    return activeList.filter((item) => {
      const hay = [
        item.canonical,
        item.reading,
        item.target,
        item.note,
        ...(item.aliases ?? []),
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  });

  const selectedCandidates = $derived(
    glossary.extractCandidates.filter((c) => pickedCandidates[c.canonical]),
  );

  $effect(() => {
    const list = glossary.extractCandidates;
    const next: Record<string, boolean> = {};
    for (const item of list) {
      next[item.canonical] = !item.already_exists;
    }
    pickedCandidates = next;
  });

  async function switchScope(value: string) {
    if (value === glossary.scope) return;
    const ok = await saveGlossaryEntries(
      glossary.entries.map((item) => ({ ...item })),
      value === 'media' ? 'media' : 'series',
    );
    if (ok) {
      toast(
        value === 'media'
          ? '已收窄为「仅本片」：别的音轨不再共享这份词表'
          : '已扩大为「本系列」：同目录下的其它音轨 / 分集共享这份词表',
      );
    }
  }

  function startEdit(entity: GlossaryEntity) {
    editingId = entity.id;
    draft = { ...entity, aliases: [...entity.aliases] };
    draftAliasesText = entity.aliases.join('、');
  }

  function startNew() {
    editingId = '__new__';
    draft = blankEntity('person');
    draftAliasesText = '';
  }

  function cancelEdit() {
    editingId = '';
    draft = null;
    draftAliasesText = '';
  }

  async function saveDraft() {
    if (!draft) return;
    const canonical = String(draft.canonical || '').trim();
    if (!canonical) {
      toast('请填写原文正名', 'info');
      return;
    }
    const aliases = draftAliasesText
      .split(/[,，、/|]+/)
      .map((s) => s.trim())
      .filter((s) => s && s !== canonical);
    const nextEntity: GlossaryEntityPayload = {
      ...draft,
      canonical,
      reading: String(draft.reading || '').trim(),
      target: String(draft.target || '').trim(),
      note: String(draft.note || '').trim(),
      aliases: Array.from(new Set(aliases)),
    };
    const base = activeTab === 'project' ? glossary.entries : glossary.globalEntries;
    const nextList =
      editingId === '__new__'
        ? [...base, nextEntity]
        : base.map((item) => (item.id === editingId ? nextEntity : item));
    const ok =
      activeTab === 'project'
        ? await saveGlossaryEntries(nextList)
        : await saveGlobalEntries(nextList);
    if (ok) {
      cancelEdit();
      toast('已保存专名词条');
    }
  }

  async function removeEntity(entity: GlossaryEntity) {
    const ok = await confirmSheet({
      title: `删除「${entity.canonical}」？`,
      message:
        activeTab === 'project'
          ? '只从当前工程词表移除，不影响已改过的字幕。'
          : '只从我的总库移除，不影响已引入各工程的词表。',
      confirmLabel: '删除',
      destructive: true,
    });
    if (!ok) return;
    if (activeTab === 'project') {
      await saveGlossaryEntries(glossary.entries.filter((item) => item.id !== entity.id));
    } else {
      await saveGlobalEntries(glossary.globalEntries.filter((item) => item.id !== entity.id));
    }
  }

  async function copyExtractPrompt() {
    const text = await generateExtractPrompt();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast('已复制提取提示词，可直接粘贴给网页端大模型');
    } catch {
      toast('提示词已生成，请手动全选复制', 'info');
    }
  }

  function toggleAllCandidates(checked: boolean) {
    const next: Record<string, boolean> = {};
    for (const item of glossary.extractCandidates) {
      next[item.canonical] = checked;
    }
    pickedCandidates = next;
  }

  function auditionHit(hit: GlossaryHit) {
    jumpToCue(Math.max(0, hit.cue_index - 1), { seek: true });
  }
</script>

<div class="glv-page">
  <header class="glv-head">
    <div class="glv-head-left">
      <SegmentedControl
        options={tabOptions}
        value={activeTab}
        size="sm"
        onchange={(v) => {
          activeTab = v as LibraryTab;
          cancelEdit();
        }}
      />
      {#if activeTab === 'project'}
        <SelectControl
          size="sm"
          value={glossary.scope}
          ariaLabel="词表作用范围"
          onchange={(e) => void switchScope(e.currentTarget.value)}
        >
          <option value="series">本系列目录</option>
          <option value="media">仅本片</option>
        </SelectControl>
      {/if}
    </div>

    <div class="glv-head-right">
      <label class="glv-search">
        <Icon name="search" size={12} />
        <input
          type="search"
          bind:value={search}
          placeholder="搜索正名 / 读音 / 译名 / 别名"
          aria-label="搜索专名词条"
        />
      </label>

      {#if activeTab === 'project'}
        <MacButton
          variant="secondary"
          active={showExtract}
          size="sm"
          onclick={() => (showExtract = !showExtract)}
        >
          <Icon name="sparkle" size={12} />
          <span>AI 提取专名</span>
        </MacButton>
        <MacButton
          variant="secondary"
          active={showScan}
          size="sm"
          onclick={() => {
            showScan = !showScan;
            if (showScan && !glossary.scan && app.cues.length) {
              void scanFilm();
            }
          }}
        >
          <Icon name="search" size={12} />
          <span>全片巡检</span>
        </MacButton>
        <MacButton variant={draft || showExtract ? 'secondary' : 'primary'} size="sm" onclick={startNew}>
          <Icon name="plus" size={12} />
          <span>新建专名</span>
        </MacButton>
      {:else}
        <MacButton
          variant="secondary"
          size="sm"
          disabled={glossary.globalLoading}
          onclick={() => void seedStarterGlobal()}
        >
          <Icon name="plus" size={12} />
          <span>导入常用日语人名</span>
        </MacButton>
        <MacButton variant={draft ? 'secondary' : 'primary'} size="sm" onclick={startNew}>
          <Icon name="plus" size={12} />
          <span>新建总库词条</span>
        </MacButton>
      {/if}
    </div>
  </header>

  <div class="glv-body">
    {#if activeTab === 'project'}
      <ProjectSettingCard bind:expanded={settingExpanded} />
    {/if}
    {#if activeTab === 'project' && glossary.globalMatches.length > 0}
      <section class="glv-banner" aria-label="总库熟人名匹配提示">
        <div class="glv-banner-text">
          <strong>从「我的总库」匹配到 {glossary.globalMatches.length} 个熟人名（0-token）</strong>
          <span class="glv-banner-preview">
            {glossary.globalMatches
              .slice(0, 5)
              .map((m) => `${m.entity.canonical}${m.entity.target ? `→${m.entity.target}` : ''} (${m.hit_count}次)`)
              .join(' · ')}
          </span>
        </div>
        <MacButton
          variant="secondary"
          size="sm"
          disabled={glossary.saving}
          onclick={() =>
            void adoptGlobalMatches(glossary.globalMatches.map((m) => m.entity))}
        >
          <span>一键引入本工程（{glossary.globalMatches.length} 条）</span>
        </MacButton>
      </section>
    {/if}

    {#if activeTab === 'project' && showExtract}
      <section class="glv-panel" aria-label="双模式 AI 专名提取">
        <div class="glv-panel-head">
          <div class="glv-panel-title">
            <Icon name="sparkle" size={13} />
            <span>AI 专名提取</span>
            <SegmentedControl
              options={[
                { value: 'api', label: '自动 API' },
                { value: 'manual', label: '外部手动' },
              ]}
              value={extractMode}
              size="sm"
              onchange={(v) => (extractMode = v as ExtractMode)}
            />
          </div>
          <IconButton label="收起提取面板" size="sm" onclick={() => (showExtract = false)}>
            <Icon name="close" size={12} />
          </IconButton>
        </div>

        {#if extractMode === 'api'}
          <div class="glv-extract-row">
            <span class="glv-muted">
              调用设置中配置的 OpenAI 兼容接口提取当前台词专名（长片自动分块归并）。
            </span>
            <MacButton
              variant="primary"
              size="sm"
              disabled={glossary.extractBusy || !app.cues.length}
              onclick={() => void runApiExtract()}
            >
              <span>{glossary.extractBusy ? '提取中…' : '开始自动提取'}</span>
            </MacButton>
          </div>
        {:else}
          <div class="glv-manual-grid">
            <div class="glv-manual-step">
              <span class="glv-muted">① 复制提示词给网页端大模型（ChatGPT / Claude / Gemini）</span>
              <MacButton
                variant="secondary"
                size="sm"
                disabled={glossary.extractBusy || !app.cues.length}
                onclick={() => void copyExtractPrompt()}
              >
                <Icon name="copy" size={12} />
                <span>复制提取提示词</span>
              </MacButton>
            </div>
            <div class="glv-manual-paste">
              <textarea
                rows="4"
                bind:value={manualReply}
                placeholder="② 将大模型返回的 JSON 数组、Markdown 表格或「原名 -> 译名」粘贴到这里"
              ></textarea>
              <div class="glv-manual-actions">
                <MacButton
                  variant="primary"
                  size="sm"
                  disabled={glossary.extractBusy || !manualReply.trim()}
                  onclick={() => void parseManualExtract(manualReply)}
                >
                  <span>解析候选</span>
                </MacButton>
              </div>
            </div>
          </div>
        {/if}

        {#if glossary.extractCandidates.length > 0}
          <div class="glv-candidates">
            <div class="glv-cand-bar">
              <span class="glv-muted">
                共 {glossary.extractCandidates.length} 条候选，已选 {selectedCandidates.length} 条
              </span>
              <div class="glv-cand-actions">
                <MacButton variant="ghost" size="sm" onclick={() => toggleAllCandidates(true)}>
                  <span>全选</span>
                </MacButton>
                <MacButton variant="ghost" size="sm" onclick={() => toggleAllCandidates(false)}>
                  <span>全不选</span>
                </MacButton>
                <MacButton
                  variant="primary"
                  size="sm"
                  disabled={!selectedCandidates.length || glossary.saving}
                  onclick={() => void adoptExtractedCandidates(selectedCandidates)}
                >
                  <span>加入当前工程（{selectedCandidates.length} 条）</span>
                </MacButton>
              </div>
            </div>
            <div class="glv-cand-list">
              {#each glossary.extractCandidates as cand (cand.canonical)}
                <div class="glv-cand-item">
                  <CheckBox
                    checked={Boolean(pickedCandidates[cand.canonical])}
                    onchange={(v: boolean) => (pickedCandidates[cand.canonical] = v)}
                    ariaLabel={`选择 ${cand.canonical}`}
                  />
                  <div class="glv-cand-main">
                    <div class="glv-cand-top">
                      <strong>{cand.canonical}</strong>
                      {#if cand.reading}<span class="glv-mono">{cand.reading}</span>{/if}
                      {#if cand.target}<span>→ {cand.target}</span>{/if}
                      <Badge>{KIND_LABELS[cand.kind] ?? cand.kind}</Badge>
                      {#if cand.already_exists}<Badge tone="info">已存在</Badge>{/if}
                    </div>
                    {#if cand.aliases.length || cand.note}
                      <div class="glv-cand-sub">
                        {#if cand.aliases.length}别名：{cand.aliases.join('、')}{/if}
                        {#if cand.aliases.length && cand.note} · {/if}
                        {#if cand.note}{cand.note}{/if}
                      </div>
                    {/if}
                  </div>
                </div>
              {/each}
            </div>
          </div>
        {/if}
      </section>
    {/if}

    {#if activeTab === 'project' && showScan}
      <section class="glv-panel" aria-label="零噪音全片巡检">
        <div class="glv-panel-head">
          <span class="glv-panel-title">
            <Icon name="search" size={13} />
            <span>全片巡检（exact 别名 + 严格同音 + 双引擎正名交叉）</span>
          </span>
          <IconButton label="收起巡检面板" size="sm" onclick={() => (showScan = false)}>
            <Icon name="close" size={12} />
          </IconButton>
        </div>
        <ScanQueuePanel
          scan={glossary.scan}
          busy={glossary.scanning}
          applying={glossary.applying}
          picked={glossary.picked}
          onscan={() => void scanFilm()}
          onaudition={auditionHit}
          ontogglepick={togglePick}
          onapply={(mode) => void applyHits(mode)}
          onremember={(hit) => void rememberHitAsAlias(hit)}
          onclear={clearScan}
        />
      </section>
    {/if}

    {#if draft}
      <section class="glv-panel glv-editor" aria-label="编辑专名词条">
        <div class="glv-editor-grid">
          <label>
            <span>类型</span>
            <SelectControl
              size="sm"
              value={draft.kind}
              onchange={(e) => {
                if (draft) draft.kind = e.currentTarget.value as GlossaryEntity['kind'];
              }}
            >
              <option value="person">人名</option>
              <option value="place">地名</option>
              <option value="term">术语</option>
              <option value="other">其他</option>
            </SelectControl>
          </label>
          <label>
            <span>原文正名 *</span>
            <input type="text" bind:value={draft.canonical} placeholder="例如：雪野 / カンナ" />
          </label>
          <label>
            <span>读音（假名/罗马音）</span>
            <input type="text" bind:value={draft.reading} placeholder="例如：ゆきの / yukino" />
          </label>
          <label>
            <span>中文译名</span>
            <input type="text" bind:value={draft.target} placeholder="例如：雪野" />
          </label>
          <label class="glv-span-2">
            <span>ASR 常见错写别名（顿号或逗号分隔）</span>
            <input type="text" bind:value={draftAliasesText} placeholder="例如：雪乃、由乃、由岐野" />
          </label>
          <label class="glv-span-2">
            <span>备注</span>
            <input type="text" bind:value={draft.note} placeholder="人物关系或术语说明" />
          </label>
        </div>
        <div class="glv-editor-actions">
          <MacButton variant="secondary" size="sm" onclick={cancelEdit}>
            <span>取消</span>
          </MacButton>
          <MacButton variant="primary" size="sm" onclick={() => void saveDraft()}>
            <span>保存词条</span>
          </MacButton>
        </div>
      </section>
    {/if}

    {#if !filteredList.length}
      <EmptyState
        icon="layers"
        title={activeTab === 'project' ? '当前工程还没有专名词条' : '我的总库还是空的'}
        hint={activeTab === 'project'
          ? '可点击右上角「AI 提取专名」或「新建专名」；若总库有熟人名会在打开工程时自动提示引入。'
          : '可点击「导入常用日语人名」一键填充高频姓氏，或在当前工程将角色「存到总库」。'}
      />
    {:else}
      <div class="glv-table" role="table" aria-label="本片专名">
        <div class="glv-tr glv-th" role="row">
          <span role="columnheader">正名 / 读音</span>
          <span role="columnheader">译名</span>
          <span role="columnheader">错写别名</span>
          <span role="columnheader">备注与操作</span>
        </div>
        {#each filteredList as entity (entity.id)}
          <div class="glv-tr" role="row">
            <div class="glv-col-main" role="cell">
              <div class="glv-name-line">
                <strong>{entity.canonical}</strong>
                <Badge>{KIND_LABELS[entity.kind] ?? entity.kind}</Badge>
              </div>
              {#if entity.reading}
                <span class="glv-mono">{entity.reading}</span>
              {/if}
            </div>
            <div class="glv-col-target" role="cell">
              {entity.target || '—'}
            </div>
            <div class="glv-col-aliases" role="cell">
              {#if entity.aliases?.length}
                {entity.aliases.join('、')}
              {:else}
                <span class="glv-muted">—</span>
              {/if}
            </div>
            <div class="glv-col-ops" role="cell">
              <span class="glv-note">{entity.note || ''}</span>
              <div class="glv-row-btns">
                {#if activeTab === 'project'}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    onclick={() => void promoteEntityToGlobal(entity)}
                    title="将此词条沉淀到我的总库"
                  >
                    <span>存到总库</span>
                  </MacButton>
                {:else}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    onclick={() => void adoptGlobalMatches([entity])}
                    title="引入到当前工程"
                  >
                    <span>引入本工程</span>
                  </MacButton>
                {/if}
                <IconButton label={`编辑 ${entity.canonical}`} size="sm" onclick={() => startEdit(entity)}>
                  <Icon name="pencil" size={12} />
                </IconButton>
                <IconButton label={`删除 ${entity.canonical}`} size="sm" onclick={() => void removeEntity(entity)}>
                  <Icon name="trash" size={12} />
                </IconButton>
              </div>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>

<style>
  .glv-page {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
    color: var(--ink);
  }
  .glv-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-5);
    border-bottom: 1px solid var(--line-2);
    flex-wrap: wrap;
  }
  .glv-head-left,
  .glv-head-right {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .glv-subhint,
  .glv-muted {
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .glv-search {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-1) var(--sp-2);
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink-2);
  }
  .glv-search input {
    border: none;
    background: transparent;
    color: var(--ink);
    font-size: var(--fs-sm);
    width: 190px;
    outline: none;
  }
  .glv-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-4) var(--sp-5);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .glv-banner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border: 1px solid var(--accent);
    border-radius: var(--rad-card);
    background: var(--accent-soft);
  }
  .glv-banner-text {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: var(--fs-sm);
  }
  .glv-banner-preview {
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .glv-panel {
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .glv-panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .glv-panel-title {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .glv-extract-row,
  .glv-manual-step {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .glv-manual-grid {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .glv-manual-paste {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .glv-manual-paste textarea,
  .glv-editor-grid input {
    width: 100%;
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink);
    padding: var(--sp-2);
    font-size: var(--fs-sm);
    font-family: var(--font-sans);
  }
  .glv-manual-actions,
  .glv-editor-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
  }
  .glv-candidates {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    border-top: 1px solid var(--line-2);
    padding-top: var(--sp-2);
  }
  .glv-cand-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .glv-cand-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .glv-cand-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    max-height: 260px;
    overflow-y: auto;
  }
  .glv-cand-item {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border: 1px solid var(--line-2);
    border-radius: var(--rad-control);
  }
  .glv-cand-main {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: var(--fs-sm);
  }
  .glv-cand-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .glv-cand-sub {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .glv-editor-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--sp-2);
  }
  .glv-editor-grid label {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .glv-span-2 {
    grid-column: span 2;
  }
  .glv-table {
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    overflow: hidden;
  }
  .glv-tr {
    display: grid;
    grid-template-columns: 1.2fr 0.9fr 1.2fr 1.7fr;
    gap: var(--sp-3);
    align-items: center;
    padding: var(--sp-2) var(--sp-3);
    border-bottom: 1px solid var(--line-2);
    font-size: var(--fs-sm);
  }
  .glv-tr:last-child {
    border-bottom: none;
  }
  .glv-th {
    background: var(--canvas);
    border-bottom: 0.5px solid var(--line-2);
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .glv-col-main {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .glv-name-line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .glv-mono {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .glv-col-ops {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
  }
  .glv-note {
    color: var(--ink-3);
    font-size: var(--fs-label);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .glv-row-btns {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: none;
  }
</style>
