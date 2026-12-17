<script lang="ts">
  import { tick } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { InfoTooltip, InlineNotice, InsetGroup, InsetRow, MacButton } from '../components/ui';
  import { copyPromptTemplateForCategory } from '../lib/aiWorkspace.svelte';
  import {
    createPromptTemplate,
    deletePromptTemplate,
    loadPrompts,
    prompts,
    promptItemsFor,
    promptSelectedId,
    resetPromptTemplate,
    savePromptTemplate,
    selectPromptTemplate,
    type PromptCategory,
  } from '../lib/promptStore.svelte';
  import { app, toast } from '../lib/store.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';

  const CATEGORIES: { id: PromptCategory; label: string; hint: string; vars: string[] }[] = [
    {
      id: 'polish_single',
      label: '单源润色',
      hint: '使用 {{SRT}}；只修正识别错误，不改写风格，条数与时间轴不动。',
      vars: ['{{SRT}}', '{{RANGE_HINT}}'],
    },
    {
      id: 'polish_dual',
      label: '双源润色',
      hint: '使用 {{SRT_A}} / {{SRT_B}}；以 A 为骨架，参考 B 修正错听与漏字。',
      vars: ['{{SRT_A}}', '{{SRT_B}}', '{{RANGE_HINT}}'],
    },
    {
      id: 'reshape_single',
      label: '断句重排·单源',
      hint: '使用 {{SRT}}；允许改条数与时间码，输出一整份新 SRT。',
      vars: ['{{SRT}}', '{{RANGE_HINT}}'],
    },
    {
      id: 'reshape_dual',
      label: '断句重排·双源',
      hint: '使用 {{SRT_A}} / {{SRT_B}}；以 A 为底稿，用 B 补漏，允许改条数与时间码。',
      vars: ['{{SRT_A}}', '{{SRT_B}}', '{{RANGE_HINT}}'],
    },
    {
      id: 'translate',
      label: '翻译',
      hint: '使用 {{SRT}} / {{LANG}}；只在原文定稿后使用。',
      vars: ['{{SRT}}', '{{LANG}}'],
    },
  ];

  let category = $state<PromptCategory>('translate');
  let viewedId = $state('');
  let editingId = $state('');
  let draftName = $state('');
  let draftDescription = $state('');
  let draftContent = $state('');
  let saving = $state(false);
  let editorEl = $state<HTMLTextAreaElement | null>(null);
  let samplePreviewOpen = $state(false);
  let wasConnected = false;

  const activeCategory = $derived(CATEGORIES.find((item) => item.id === category) ?? CATEGORIES[4]);
  const items = $derived(promptItemsFor(category));
  const selectedId = $derived(promptSelectedId(category));
  const isNew = $derived(editingId === '__new__');

  const viewedItem = $derived.by(() => {
    if (isNew) return null;
    return (
      items.find((item) => item.id === viewedId) ??
      items.find((item) => item.id === selectedId) ??
      items[0] ??
      null
    );
  });

  const editingItem = $derived(
    isNew ? null : (prompts.items.find((item) => item.id === editingId) ?? null),
  );
  const canCopy = $derived(app.cues.length > 0);
  const canCopyDual = $derived(canCopy);

  $effect(() => {
    if (!app.connected) {
      wasConnected = false;
      return;
    }
    if (wasConnected) return;
    wasConnected = true;
    void loadPrompts(true);
  });

  // 保证当前分类下始终有一个有效的预览项
  $effect(() => {
    if (isNew) return;
    if (!items.length) {
      viewedId = '';
      return;
    }
    if (!items.some((i) => i.id === viewedId)) {
      viewedId = items.find((i) => i.id === selectedId)?.id ?? items[0].id;
    }
  });

  function tokenParts(text: string): { text: string; isVar: boolean }[] {
    if (!text) return [];
    const parts: { text: string; isVar: boolean }[] = [];
    const re = /(\{\{[A-Z0-9_]+\}\})/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) {
        parts.push({ text: text.slice(last, m.index), isVar: false });
      }
      parts.push({ text: m[1], isVar: true });
      last = m.index + m[0].length;
    }
    if (last < text.length) {
      parts.push({ text: text.slice(last), isVar: false });
    }
    return parts;
  }

  function extractVars(text: string): string[] {
    const found = new Set<string>();
    const matches = text.match(/\{\{[A-Za-z0-9_]+\}\}|\{[A-Za-z0-9_]+\}/g);
    if (matches) {
      for (const m of matches) found.add(m);
    }
    return [...found];
  }

  function validateVars(text: string, allowed: readonly string[]) {
    const used = extractVars(text);
    const allowedSet = new Set(allowed);
    const invalid = used.filter((v) => !allowedSet.has(v));
    const required = allowed[0];
    const missing = required && !used.includes(required) ? [required] : [];
    return { used, invalid, missing };
  }

  function renderSamplePrompt(text: string): string {
    const sampleSrt = '1\n00:00:01,200 --> 00:00:03,400\nおはよう、今日もいい天気だね。';
    const sampleSrtB = '1\n00:00:01,200 --> 00:00:03,400\nおはよう、今日もいい天気ですね。';
    return text
      .replaceAll('{{SRT}}', sampleSrt)
      .replaceAll('{{SRT_A}}', sampleSrt)
      .replaceAll('{{SRT_B}}', sampleSrtB)
      .replaceAll('{{LANG}}', '简体中文')
      .replaceAll('{{RANGE_HINT}}', '（当前范围：第 1–50 条）');
  }

  async function beginEdit(id: string) {
    if (id === '__new__') {
      editingId = id;
      draftName = '新模板';
      draftDescription = '';
      draftContent =
        category === 'polish_dual'
          ? '你是日语影视字幕校对员。请以 A 为主稿、参考 B 修正识别错误；\n严格沿用 A 的序号与时间轴，只输出修订后的 SRT。\n{{RANGE_HINT}}\n\n【A】\n{{SRT_A}}\n\n【B】\n{{SRT_B}}'
          : category === 'polish_single'
            ? '你是日语影视字幕校对员。只修正明显的识别错误，不改写风格。\n严格保留原序号与时间戳，只输出修正后的 SRT。\n{{RANGE_HINT}}\n{{SRT}}'
            : category === 'reshape_dual'
              ? '你是影视字幕的排版师。以 A 为底稿、参考 B 补漏，重新断句；\n条数可以变，时间轴以 A 为准，只输出新的 SRT。\n{{RANGE_HINT}}\n\n【A】\n{{SRT_A}}\n\n【B】\n{{SRT_B}}'
              : category === 'reshape_single'
                ? '你是影视字幕的排版师。重新断句、合并碎句、修错听；\n条数可以变，输出新的 SRT（带时间码）。\n{{RANGE_HINT}}\n{{SRT}}'
                : '请将以下 SRT 日语字幕翻译为{{LANG}}：\n\n内容如下：\n{{SRT}}';
    } else {
      const item = prompts.items.find((entry) => entry.id === id);
      if (!item) return;
      editingId = id;
      viewedId = id;
      draftName = item.name;
      draftDescription = item.description;
      draftContent = item.content;
    }
    await tick();
    editorEl?.focus();
    editorEl?.setSelectionRange(editorEl.value.length, editorEl.value.length);
  }

  function cancelEdit() {
    editingId = '';
    saving = false;
  }

  async function saveEdit() {
    if (saving) return;
    if (!draftContent.trim()) {
      toast('模板内容不能为空', 'warn');
      return;
    }
    saving = true;
    try {
      if (isNew) {
        const created = await createPromptTemplate(
          draftName.trim() || '新模板',
          draftContent,
          draftDescription,
          category,
        );
        if (created) {
          editingId = '';
          viewedId = created;
          await selectPromptTemplate(created, category);
        }
      } else if (editingItem) {
        const ok = await savePromptTemplate(editingId, {
          name: draftName.trim() || editingItem.name,
          description: draftDescription,
          content: draftContent,
        });
        if (ok) editingId = '';
      }
    } finally {
      saving = false;
    }
  }

  async function remove(itemId: string) {
    const item = prompts.items.find((entry) => entry.id === itemId);
    if (!item || item.builtin) return;
    if (
      !(await confirmSheet({
        title: '删除模板？',
        message: `删除模板「${item.name}」？\n\n删除后不能恢复。`,
        confirmLabel: '删除',
        destructive: true,
      }))
    ) return;
    if (await deletePromptTemplate(itemId)) {
      if (editingId === itemId) editingId = '';
    }
  }

  async function reset(itemId: string) {
    const item = prompts.items.find((entry) => entry.id === itemId);
    if (!item?.builtin) return;
    if (
      !(await confirmSheet({
        title: '恢复内置文案？',
        message: `把「${item.name}」恢复为内置文案？\n\n你改过的内容会被覆盖。`,
        confirmLabel: '恢复',
        destructive: true,
      }))
    ) return;
    if (await resetPromptTemplate(itemId)) {
      if (editingId === itemId) editingId = '';
    }
  }

  async function copy(itemId: string) {
    if (!canCopy) {
      toast('当前还没有字幕；导入并转写后再复制', 'warn');
      return;
    }
    if ((category === 'polish_dual' || category === 'reshape_dual') && !canCopyDual) {
      toast('双源模板需要第二版字幕', 'warn');
      return;
    }
    await copyPromptTemplateForCategory(itemId, category);
  }

  function selectItem(cat: PromptCategory, itemId: string) {
    if (editingId && editingId !== itemId) cancelEdit();
    category = cat;
    viewedId = itemId;
  }

  function insertVar(token: string) {
    if (!editorEl) {
      draftContent += token;
      return;
    }
    const start = editorEl.selectionStart ?? draftContent.length;
    const end = editorEl.selectionEnd ?? draftContent.length;
    draftContent = draftContent.slice(0, start) + token + draftContent.slice(end);
    void tick().then(() => {
      if (!editorEl) return;
      editorEl.focus();
      const pos = start + token.length;
      editorEl.setSelectionRange(pos, pos);
    });
  }

  function onKey(e: KeyboardEvent) {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      void saveEdit();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelEdit();
    }
  }
</script>

<div class="split-root">
  <!-- 左侧 Master 源列表 -->
  <aside class="master" aria-label="提示词模板分类与列表">
    <div class="master-head">
      <div class="master-titles">
        <h1 class="master-title">提示词库</h1>
        <span class="cue-count">{prompts.items.length} 个模板</span>
      </div>
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => beginEdit('__new__')}
        disabled={Boolean(editingId)}
        title="新建提示词模板"
      >
        <Icon name="plus" size={11} />新建
      </MacButton>
    </div>

    <div class="master-scroll">
      {#each CATEGORIES as cat (cat.id)}
        {@const catItems = promptItemsFor(cat.id)}
        {@const catSelected = promptSelectedId(cat.id)}
        <div class="cat-group">
          <div class="cat-head" class:active={category === cat.id}>
            <button
              type="button"
              class="cat-btn"
              onclick={() => {
                if (editingId) cancelEdit();
                category = cat.id;
              }}
            >
              <span class="cat-label">{cat.label}</span>
              <span class="cat-count">{catItems.length}</span>
            </button>
            <InfoTooltip text={cat.hint} placement="right" />
          </div>

          <div class="tpl-list">
            {#each catItems as item (item.id)}
              {@const isViewed = !isNew && category === cat.id && viewedItem?.id === item.id}
              {@const isActive = item.id === catSelected}
              <button
                type="button"
                class="tpl-item"
                class:viewed={isViewed}
                onclick={() => selectItem(cat.id, item.id)}
              >
                <div class="tpl-top">
                  <span class="tpl-name">{item.name}</span>
                  {#if isActive}
                    <span class="badge active">使用中</span>
                  {:else if item.builtin}
                    <span class="badge">内置</span>
                  {/if}
                </div>
                <div class="tpl-sub" class:placeholder={!item.description}>
                  {item.description || '未填写说明'}
                </div>
              </button>
            {/each}

            {#if isNew && category === cat.id}
              <div class="tpl-item viewed">
                <div class="tpl-top">
                  <span class="tpl-name">{draftName || '新模板'}</span>
                  <span class="badge active">未保存</span>
                </div>
                <div class="tpl-sub placeholder">尚未保存</div>
              </div>
            {/if}
          </div>
        </div>
      {/each}
    </div>
  </aside>

  <!-- 右侧 Detail 详情与编辑器 -->
  <section class="detail" aria-label="模板详情">
    {#if prompts.error}
      <InlineNotice tone="danger" class="err-bar">
        <span>{prompts.error}</span>
      </InlineNotice>
    {/if}

    {#if isNew || editingItem}
      <header class="detail-bar">
        <div class="detail-titles">
          <span class="detail-cat">{activeCategory.label}</span>
          <span class="detail-sep" aria-hidden="true">/</span>
          <h2 class="detail-name">{isNew ? '新建模板' : draftName || editingItem?.name}</h2>
          <span class="badge">编辑中</span>
        </div>
        <div class="detail-ops">
          <MacButton variant="ghost" size="sm" onclick={cancelEdit}>取消</MacButton>
          <MacButton variant="primary" size="sm" onclick={saveEdit} disabled={saving}>
            {saving ? '保存中…' : '保存模板'}
          </MacButton>
        </div>
      </header>

      <div class="detail-scroll">
        <div class="detail-col">
          <InsetGroup title="模板信息">
            <InsetRow label="名称">
              <input
                class="meta-input"
                bind:value={draftName}
                maxlength="60"
                spellcheck="false"
                placeholder="输入模板名称"
              />
            </InsetRow>
            <InsetRow label="说明">
              <input
                class="meta-input"
                bind:value={draftDescription}
                maxlength="200"
                spellcheck="false"
                placeholder="一句话说明这个模板的用途"
              />
            </InsetRow>
          </InsetGroup>

          <div class="editor-card">
            <div class="editor-toolbar">
              <span class="et-label">插入变量</span>
              <div class="var-actions">
                {#each activeCategory.vars as v (v)}
                  <button type="button" class="var-btn" onclick={() => insertVar(v)}>
                    {v}
                  </button>
                {/each}
              </div>
              <span class="et-chars">{draftContent.length.toLocaleString()} 字符</span>
            </div>
            <textarea
              class="editor-ta"
              bind:this={editorEl}
              bind:value={draftContent}
              spellcheck="false"
              onkeydown={onKey}
            ></textarea>
            <div class="editor-foot">
              <span>快捷键：⌘↵ 保存 · Esc 取消；未含字幕变量时复制会自动追加到末尾。</span>
              {#each [validateVars(draftContent, activeCategory.vars)] as check}
                {#if check.invalid.length || check.missing.length}
                  <div class="var-pills">
                    {#each check.missing as m (m)}
                      <span class="var-pill invalid" title="缺少该分类必需的占位变量">缺少 {m}</span>
                    {/each}
                    {#each check.invalid as u (u)}
                      <span class="var-pill invalid" title="未识别的变量名">未知 {u}</span>
                    {/each}
                  </div>
                {/if}
              {/each}
            </div>
          </div>
        </div>
      </div>
    {:else if prompts.loading && !prompts.items.length}
      <div class="detail-empty">正在读取提示词模板…</div>
    {:else if !viewedItem}
      <div class="detail-empty">
        <Icon name="doc" size={24} />
        <div class="de-title">该分类还没有提示词模板</div>
        <MacButton variant="primary" size="md" onclick={() => beginEdit('__new__')}>
          <Icon name="plus" size={12} />新建模板
        </MacButton>
      </div>
    {:else}
      {@const isCurrent = viewedItem.id === selectedId}
      {@const varCheck = validateVars(viewedItem.content, activeCategory.vars)}
      {@const usedVars = varCheck.used}
      <header class="detail-bar">
        <div class="detail-titles">
          <span class="detail-cat">{activeCategory.label}</span>
          <span class="detail-sep" aria-hidden="true">/</span>
          <h2 class="detail-name">{viewedItem.name}</h2>
          {#if isCurrent}
            <span class="badge active">使用中</span>
          {:else if viewedItem.builtin}
            <span class="badge">内置</span>
          {/if}
        </div>
        <div class="detail-ops">
          {#if !isCurrent}
            <MacButton
              variant="secondary"
              size="sm"
              onclick={() => void selectPromptTemplate(viewedItem.id, category)}
            >
              设为当前
            </MacButton>
          {/if}
          <MacButton
            variant="secondary"
            size="sm"
            onclick={() => beginEdit(viewedItem.id)}
          >
            <Icon name="pencil" size={11} />编辑
          </MacButton>
          {#if viewedItem.builtin}
            <MacButton
              variant="ghost"
              size="sm"
              onclick={() => void reset(viewedItem.id)}
            >
              恢复内置
            </MacButton>
          {:else}
            <MacButton
              variant="destructive"
              size="sm"
              onclick={() => void remove(viewedItem.id)}
            >
              删除
            </MacButton>
          {/if}
          <MacButton
            variant="primary"
            size="sm"
            onclick={() => void copy(viewedItem.id)}
            disabled={!canCopy}
            title={canCopy ? '把当前字幕填进这个模板并复制' : '导入并转写字幕后才能复制'}
          >
            <Icon name="copy" size={11} />复制提示词
          </MacButton>
        </div>
      </header>

      <div class="detail-scroll">
        <div class="detail-col">
          <InsetGroup>
            <InsetRow label="用途说明">
              <span class="row-val">{viewedItem.description || '未填写说明'}</span>
            </InsetRow>
            {#if usedVars.length || varCheck.missing.length}
              <InsetRow label="占位变量" info="复制时自动替换为当前字幕内容与目标语种">
                <div class="var-pills">
                  {#each usedVars as v (v)}
                    {@const bad = varCheck.invalid.includes(v)}
                    <span class="var-pill" class:invalid={bad} title={bad ? '未知变量：不会被自动替换' : undefined}>
                      {v}
                    </span>
                  {/each}
                  {#each varCheck.missing as m (m)}
                    <span class="var-pill invalid" title="缺少必需变量">缺少 {m}</span>
                  {/each}
                </div>
              </InsetRow>
            {/if}
          </InsetGroup>

          <div class="prompt-card" role="region" aria-label="提示词正文预览">
            <div class="prompt-head">
              <span>Prompt 正文</span>
              <div class="prompt-head-right">
                <MacButton
                  variant="ghost"
                  size="sm"
                  onclick={() => (samplePreviewOpen = !samplePreviewOpen)}
                >
                  <Icon name={samplePreviewOpen ? 'chevron-down' : 'chevron-right'} size={10} />
                  带入样例预览
                </MacButton>
                <span class="prompt-meta">{viewedItem.content.length.toLocaleString()} 字符</span>
              </div>
            </div>
            {#if samplePreviewOpen}
              <pre class="sample-preview">{renderSamplePrompt(viewedItem.content)}</pre>
            {/if}
            <div class="prompt-body">
              {#if viewedItem.content}
                {#each tokenParts(viewedItem.content) as part, idx (idx)}
                  {#if part.isVar}
                    <span class="var-pill inline">{part.text}</span>
                  {:else}
                    <span>{part.text}</span>
                  {/if}
                {/each}
              {:else}
                <span class="muted">（空模板）</span>
              {/if}
            </div>
          </div>
        </div>
      </div>
    {/if}
  </section>
</div>

<style>
  .split-root {
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    background: var(--canvas);
    overflow: hidden;
  }

  /* 左侧 Master 列表 */
  .master {
    width: 264px;
    flex: 0 0 264px;
    border-right: 0.5px solid var(--line);
    background: var(--bg-inspector);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .master-head {
    flex: 0 0 46px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 0 var(--sp-3);
    border-bottom: 0.5px solid var(--line-2);
  }
  .master-titles {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  .master-title {
    margin: 0;
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .cue-count {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .master-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }

  .cat-group {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .cat-head {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 2px var(--sp-2);
  }
  .cat-btn {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 0;
    color: var(--ink-3);
    cursor: default;
  }
  .cat-head.active .cat-btn {
    color: var(--ink-2);
  }
  .cat-label {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.02em;
  }
  .cat-count {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    opacity: 0.8;
  }

  .tpl-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  /* 列表项固定两行等高：名称一行 + 说明一行（缺失时占位），切换分类时列表不跳动。 */
  .tpl-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    height: 50px;
    padding: 7px 10px;
    border-radius: var(--rad-control);
    text-align: left;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 2px;
    cursor: default;
    overflow: hidden;
    transition: background var(--dur-fast) var(--ease);
  }
  .tpl-item:hover {
    background: var(--fill);
  }
  .tpl-item.viewed {
    background: var(--accent-soft);
  }

  .tpl-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    min-width: 0;
  }
  .tpl-name {
    font-size: 12.5px;
    font-weight: 550;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tpl-sub {
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tpl-sub.placeholder {
    opacity: 0.55;
  }

  .badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    line-height: 16px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .badge.active {
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 550;
  }

  /* 右侧 Detail */
  .detail {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--canvas);
  }
  .err-bar {
    align-items: center;
    border-radius: 0;
    padding: var(--sp-2) var(--sp-5);
    font-size: 12px;
  }

  .detail-bar {
    flex: 0 0 46px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 0 var(--sp-5);
    border-bottom: 0.5px solid var(--line-2);
    background: var(--canvas);
  }
  .detail-titles {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .detail-cat {
    font-size: 12px;
    color: var(--ink-3);
    white-space: nowrap;
  }
  .detail-sep {
    font-size: 12px;
    color: var(--ink-3);
    opacity: 0.6;
  }
  .detail-name {
    margin: 0;
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .detail-ops {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }

  .detail-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-5) var(--sp-6) var(--sp-10);
  }
  .detail-col {
    max-width: 780px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }

  .row-val {
    font-size: var(--fs-ui);
    color: var(--ink-2);
    text-align: right;
  }
  .row-val.mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }

  .var-pill.invalid {
    background: var(--danger-soft);
    color: var(--danger);
    border: 0.5px solid var(--danger);
  }
  .prompt-head-right {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .sample-preview {
    margin: 0;
    padding: var(--sp-3) var(--sp-4);
    background: var(--well);
    border-bottom: 0.5px solid var(--line-2);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    line-height: 1.55;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-word;
  }

  .var-pills {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .var-pill {
    display: inline-flex;
    align-items: center;
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-xs);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 550;
  }
  .var-pill.inline {
    margin: 0 2px;
    vertical-align: baseline;
  }

  .prompt-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .prompt-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-2) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .prompt-meta {
    font-family: var(--font-mono);
    font-weight: 400;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .prompt-body {
    padding: var(--sp-4);
    font-family: var(--font-mono);
    font-size: 12.5px;
    line-height: 1.7;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
  }
  .muted {
    color: var(--ink-3);
  }

  /* 编辑器 */
  .meta-input {
    width: min(420px, 100%);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
  }
  .meta-input:focus {
    outline: none;
    border-color: var(--accent);
    background: var(--raise);
  }

  .editor-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }
  .editor-toolbar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    padding: var(--sp-2) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
  }
  .et-label {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .var-actions {
    display: flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
  }
  .var-btn {
    appearance: none;
    border: 0;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 550;
    padding: 2px 7px;
    border-radius: var(--rad-xs);
    cursor: default;
  }
  .var-btn:hover {
    filter: brightness(0.95);
  }
  .et-chars {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .editor-ta {
    width: 100%;
    min-height: 360px;
    padding: var(--sp-4);
    border: 0;
    background: transparent;
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: 12.5px;
    line-height: 1.65;
    resize: vertical;
    box-sizing: border-box;
  }
  .editor-ta:focus {
    outline: none;
  }
  .editor-foot {
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-size: 11px;
    color: var(--ink-3);
  }

  .detail-empty {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-3);
    color: var(--ink-3);
    font-size: 13px;
  }
  .de-title {
    color: var(--ink-2);
    font-weight: 550;
  }
</style>
