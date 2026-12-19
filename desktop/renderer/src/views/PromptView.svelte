<script lang="ts">
  import { tick } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { Badge, EmptyState, IconButton, MacButton } from '../components/ui';
  import { copyPromptTemplateForCategory } from '../lib/aiWorkspace.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    createPromptTemplate,
    deletePromptTemplate,
    loadPrompts,
    projectBackgroundKey,
    promptCategoryCount,
    promptItemsFor,
    prompts,
    promptSelectedId,
    readProjectBackground,
    resetPromptTemplate,
    savePromptTemplate,
    selectPromptTemplate,
    setActivePromptCategory,
    writeProjectBackground,
    type PromptCategory,
  } from '../lib/promptStore.svelte';
  import { app, toast } from '../lib/store.svelte';

  const CATEGORIES: {
    id: PromptCategory;
    label: string;
    icon: string;
    hint: string;
    vars: string[];
  }[] = [
    {
      id: 'translate',
      label: '双语翻译',
      icon: 'quote',
      hint: '使用 {{SRT}} / {{LANG}} / {{BACKGROUND}}；只在原文定稿后使用。',
      vars: ['{{SRT}}', '{{LANG}}', '{{BACKGROUND}}'],
    },
    {
      id: 'polish_single',
      label: '锁轴润色 · 单源',
      icon: 'pencil',
      hint: '使用 {{SRT}}；只修正识别错误，不改写风格，条数与时间轴不动。',
      vars: ['{{SRT}}', '{{RANGE_HINT}}', '{{BACKGROUND}}'],
    },
    {
      id: 'polish_dual',
      label: '锁轴润色 · 双源',
      icon: 'layers',
      hint: '使用 {{SRT_A}} / {{SRT_B}}；以 A 为骨架，参考 B 修正错听与漏字。',
      vars: ['{{SRT_A}}', '{{SRT_B}}', '{{RANGE_HINT}}', '{{BACKGROUND}}'],
    },
    {
      id: 'reshape_single',
      label: '重排润色 · 单源',
      icon: 'split',
      hint: '使用 {{SRT}}；允许改条数与时间码，输出一整份新 SRT。',
      vars: ['{{SRT}}', '{{RANGE_HINT}}', '{{BACKGROUND}}'],
    },
    {
      id: 'reshape_dual',
      label: '重排润色 · 双源',
      icon: 'merge',
      hint: '使用 {{SRT_A}} / {{SRT_B}}；以 A 为底稿，用 B 补漏，允许改条数与时间码。',
      vars: ['{{SRT_A}}', '{{SRT_B}}', '{{RANGE_HINT}}', '{{BACKGROUND}}'],
    },
  ];

  const category = $derived(prompts.activeCategory);
  let editingId = $state('');
  let draftName = $state('');
  let draftDescription = $state('');
  let draftContent = $state('');
  let saving = $state(false);
  let discardConfirming = $state(false);
  let editorEl = $state<HTMLTextAreaElement | null>(null);
  let bgExpanded = $state(false);
  let projectBg = $state('');
  let lastBgKey = '';
  let wasConnected = false;

  const activeCategory = $derived(CATEGORIES.find((item) => item.id === category) ?? CATEGORIES[0]);
  const items = $derived(promptItemsFor(category));
  const selectedId = $derived(promptSelectedId(category));
  const isNew = $derived(editingId === '__new__');

  const activeItem = $derived(
    items.find((item) => item.id === selectedId) ?? items[0] ?? null,
  );
  const editingItem = $derived(
    isNew ? null : (prompts.items.find((item) => item.id === editingId) ?? null),
  );
  const isDirty = $derived.by(() => {
    if (!editingId) return false;
    if (isNew) {
      return Boolean(
        draftName.trim() ||
          draftDescription.trim() ||
          draftContent !== (activeItem?.content || ''),
      );
    }
    if (!editingItem) return false;
    return (
      draftName !== editingItem.name ||
      draftDescription !== editingItem.description ||
      draftContent !== editingItem.content
    );
  });
  const canCopy = $derived(app.cues.length > 0);
  const activePreviewLines = $derived.by(() => {
    const raw = activeItem?.content || '';
    const lines = raw.split(/\r?\n/);
    return lines.slice(0, 8).join('\n') + (lines.length > 8 ? '\n…' : '');
  });

  $effect(() => {
    if (!app.connected) {
      wasConnected = false;
      return;
    }
    if (wasConnected) return;
    wasConnected = true;
    void loadPrompts(true);
  });

  $effect(() => {
    const mediaPath = app.media?.path || '';
    const key = projectBackgroundKey(mediaPath);
    if (key !== lastBgKey) {
      lastBgKey = key;
      projectBg = readProjectBackground(mediaPath);
    }
  });

  function onBackgroundInput(value: string) {
    projectBg = value;
    writeProjectBackground(value, app.media?.path || '');
  }

  async function startEdit(focusContent = false) {
    if (!activeItem) return;
    editingId = activeItem.id;
    draftName = activeItem.name;
    draftDescription = activeItem.description;
    draftContent = activeItem.content;
    if (focusContent) {
      await tick();
      editorEl?.focus();
    }
  }

  function startNew() {
    editingId = '__new__';
    draftName = '';
    draftDescription = '';
    draftContent = activeItem?.content || '';
  }

  function cancelEdit() {
    editingId = '';
    draftName = '';
    draftDescription = '';
    draftContent = '';
  }

  async function confirmDiscardEdit(): Promise<boolean> {
    if (!editingId || !isDirty) return true;
    if (discardConfirming) return false;
    discardConfirming = true;
    try {
      return await confirmSheet({
        title: '放弃未保存的修改？',
        message: '当前提示词模板有尚未保存的改动，继续操作会丢失这些修改。',
        confirmLabel: '放弃修改',
        destructive: true,
      });
    } finally {
      discardConfirming = false;
    }
  }

  async function handleSelectCategory(nextCategory: PromptCategory) {
    if (nextCategory === category && !editingId) return;
    if (!(await confirmDiscardEdit())) return;
    setActivePromptCategory(nextCategory);
    cancelEdit();
  }

  async function handleSelectCard(itemId: string) {
    if (itemId === selectedId && !editingId) return;
    if (!(await confirmDiscardEdit())) return;
    cancelEdit();
    void selectPromptTemplate(itemId, category);
  }

  async function handleStartNew() {
    if (!(await confirmDiscardEdit())) return;
    startNew();
  }

  function handleWindowKeydown(e: KeyboardEvent) {
    if (app.view !== 'prompts' || !editingId) return;
    if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 's') {
      e.preventDefault();
      if (!saving) void saveDraft();
      return;
    }
    if (e.key === 'Escape' && !e.isComposing && !discardConfirming) {
      e.preventDefault();
      void (async () => {
        if (await confirmDiscardEdit()) cancelEdit();
      })();
    }
  }

  async function saveDraft() {
    const name = draftName.trim();
    const content = draftContent.trim();
    if (!name || !content) {
      toast('请填写模板名称与正文内容', 'info');
      return;
    }
    saving = true;
    try {
      if (isNew) {
        const created = await createPromptTemplate(
          name,
          content,
          draftDescription.trim(),
          category,
        );
        if (created) cancelEdit();
      } else if (editingItem) {
        const ok = await savePromptTemplate(editingItem.id, {
          name,
          description: draftDescription.trim(),
          content,
        });
        if (ok) cancelEdit();
      }
    } finally {
      saving = false;
    }
  }

  async function insertVar(token: string) {
    if (!editorEl) {
      draftContent += token;
      return;
    }
    const start = editorEl.selectionStart ?? draftContent.length;
    const end = editorEl.selectionEnd ?? draftContent.length;
    draftContent = draftContent.slice(0, start) + token + draftContent.slice(end);
    await tick();
    editorEl.focus();
    editorEl.setSelectionRange(start + token.length, start + token.length);
  }

  async function copyRenderedOrRaw() {
    if (!activeItem) return;
    if (canCopy) {
      await copyPromptTemplateForCategory(activeItem.id, category);
      return;
    }
    try {
      await navigator.clipboard.writeText(activeItem.content);
      toast(`已复制模板「${activeItem.name}」全文`);
    } catch {
      toast('复制失败，请手动复制', 'error');
    }
  }

  async function handleReset() {
    if (!activeItem || !activeItem.builtin) return;
    const ok = await confirmSheet({
      title: `恢复默认模板「${activeItem.name}」？`,
      message: '将覆盖当前修改并还原为系统内置正文。',
      confirmLabel: '恢复默认',
      destructive: true,
    });
    if (ok) await resetPromptTemplate(activeItem.id);
  }

  async function handleDelete() {
    if (!activeItem || activeItem.builtin) return;
    const ok = await confirmSheet({
      title: `删除自定义模板「${activeItem.name}」？`,
      message: '删除后不可恢复。',
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deletePromptTemplate(activeItem.id);
  }

  function excerptOf(content: string): string {
    const clean = String(content || '')
      .replace(/\s+/g, ' ')
      .trim();
    return clean.length > 96 ? `${clean.slice(0, 96)}…` : clean;
  }
</script>

<svelte:window onkeydown={handleWindowKeydown} />

<div class="ph-shell">
  <aside class="ph-nav" aria-label="提示词分类">
    <div class="ph-nav-title">提示词分类</div>
    <div class="ph-nav-list" role="tablist" aria-orientation="vertical">
      {#each CATEGORIES as cat (cat.id)}
        <button
          type="button"
          role="tab"
          aria-selected={category === cat.id}
          class="ph-nav-item"
          class:active={category === cat.id}
          onclick={() => void handleSelectCategory(cat.id)}
        >
          <span class="ph-nav-left">
            <Icon name={cat.icon} size={13} />
            <span>{cat.label}</span>
          </span>
          <span class="ph-nav-count">{promptCategoryCount(cat.id)}</span>
        </button>
      {/each}
    </div>
  </aside>

  <main class="ph-main">
    <section class="ph-bg-card" aria-label="本片背景设定">
      <div class="ph-bg-head">
        <div class="ph-bg-summary">
          <strong>本片背景设定</strong>
          {#if !bgExpanded}
            <span class="ph-muted">
              {projectBg.trim()
                ? projectBg.trim().slice(0, 48) + (projectBg.trim().length > 48 ? '…' : '')
                : '未填写（可选，仅作当前工程翻译/润色参考）'}
            </span>
          {:else}
            <span class="ph-muted">仅作当前工程翻译/润色参考；个人文风偏好请使用左侧『风格校准库』</span>
          {/if}
        </div>
        <MacButton variant="ghost" size="sm" onclick={() => (bgExpanded = !bgExpanded)}>
          <span>{bgExpanded ? '收起' : '展开设定'}</span>
        </MacButton>
      </div>
      {#if bgExpanded}
        <textarea
          class="ph-bg-input"
          rows="3"
          value={projectBg}
          oninput={(e) => onBackgroundInput(e.currentTarget.value)}
          placeholder={'例如：校园师生纯爱、雨季东京、男主高中生孝雄、女主古文老师雪野（支持模板内 {{BACKGROUND}} 占位符）'}
        ></textarea>
      {/if}
    </section>

    <section class="ph-active-card" aria-label="当前生效提示词">
      <div class="ph-section-head">
        <div>
          <div class="ph-section-kicker">当前生效提示词 · {activeCategory.label}</div>
          <h2 class="ph-active-title">
            {isNew ? '新建提示词模板' : activeItem?.name || '暂无模板'}
            {#if !isNew && activeItem}
              <Badge tone={activeItem.builtin ? 'neutral' : 'info'}>
                {activeItem.builtin ? '系统预设' : '自定义'}
              </Badge>
            {/if}
          </h2>
          <p class="ph-muted">{activeItem?.description || activeCategory.hint}</p>
        </div>

        {#if !editingId && activeItem}
          <div class="ph-actions">
            <MacButton variant="secondary" size="sm" onclick={() => void startEdit()}>
              <Icon name="pencil" size={12} />
              <span>编辑模板</span>
            </MacButton>
            <MacButton variant="primary" size="sm" onclick={() => void copyRenderedOrRaw()}>
              <Icon name="copy" size={12} />
              <span>{canCopy ? '带字幕复制' : '复制全文'}</span>
            </MacButton>
            {#if activeItem.builtin}
              <MacButton variant="ghost" size="sm" onclick={() => void handleReset()}>
                <span>恢复默认</span>
              </MacButton>
            {:else}
              <MacButton variant="destructive" size="sm" onclick={() => void handleDelete()}>
                <span>删除</span>
              </MacButton>
            {/if}
          </div>
        {/if}
      </div>

      {#if editingId}
        <div class="ph-editor">
          <div class="ph-editor-fields">
            <label>
              <span>模板名称</span>
              <input type="text" bind:value={draftName} placeholder="输入模板名称" />
            </label>
            <label>
              <span>简短说明</span>
              <input type="text" bind:value={draftDescription} placeholder="说明适用场景或风格" />
            </label>
          </div>
          <div class="ph-vars">
            <span class="ph-muted">插入变量：</span>
            {#each activeCategory.vars as token (token)}
              <MacButton variant="ghost" size="sm" onclick={() => void insertVar(token)}>
                <span class="ph-mono">{token}</span>
              </MacButton>
            {/each}
          </div>
          <textarea
            bind:this={editorEl}
            class="ph-editor-textarea"
            rows="9"
            bind:value={draftContent}
            placeholder="输入提示词正文"
          ></textarea>
          <div class="ph-editor-foot">
            <MacButton variant="ghost" size="sm" onclick={cancelEdit}>
              <span>取消</span>
            </MacButton>
            <MacButton variant="primary" size="sm" disabled={saving} onclick={() => void saveDraft()}>
              <span>{saving ? '保存中…' : '保存模板'}</span>
            </MacButton>
          </div>
        </div>
      {:else if activeItem}
        <pre
          class="ph-preview"
          title="双击进入编辑"
          ondblclick={() => void startEdit(true)}
        >{activePreviewLines}</pre>
      {/if}
    </section>

    <section class="ph-plaza" aria-label="提示词广场">
      <div class="ph-plaza-head">
        <div>
          <h3 class="ph-plaza-title">提示词广场</h3>
          <span class="ph-muted">点击任意卡片即可切换「{activeCategory.label}」的当前生效模板</span>
        </div>
        <MacButton variant="primary" size="sm" onclick={() => void handleStartNew()}>
          <Icon name="plus" size={12} />
          <span>创建新提示词</span>
        </MacButton>
      </div>

      {#if !items.length}
        <EmptyState
          icon="doc"
          title="该分类下还没有提示词模板"
          hint="点击右上角「创建新提示词」新建第一条模板。"
        />
      {:else}
        <div class="ph-grid" role="listbox" aria-label="提示词模板卡片列表">
          {#each items as item (item.id)}
            <button
              type="button"
              role="option"
              aria-selected={item.id === selectedId}
              class="ph-card"
              class:active={item.id === selectedId}
              onclick={() => void handleSelectCard(item.id)}
            >
              <div class="ph-card-head">
                <strong class="ph-card-title">{item.name}</strong>
              </div>
              <p class="ph-card-excerpt">{excerptOf(item.content)}</p>
              <div class="ph-card-foot">
                <span class="ph-card-desc">{item.description || '点击设为当前生效'}</span>
                <Badge tone={item.builtin ? 'neutral' : 'info'}>
                  {item.builtin ? '系统预设' : '自定义'}
                </Badge>
              </div>
            </button>
          {/each}
        </div>
      {/if}
    </section>
  </main>
</div>

<style>
  .ph-shell {
    height: 100%;
    display: flex;
    min-height: 0;
    color: var(--ink);
  }
  .ph-nav {
    flex: 0 0 180px;
    width: 180px;
    border-right: 0.5px solid var(--line-2);
    background: var(--surface);
    padding: var(--sp-3) var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .ph-nav-title {
    padding: 0 var(--sp-2);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-3);
  }
  .ph-nav-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .ph-nav-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    width: 100%;
    height: 30px;
    padding: 0 9px;
    border: none;
    border-radius: 7px;
    background: transparent;
    color: var(--ink-2);
    font-size: var(--fs-ui);
    cursor: pointer;
    text-align: left;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .ph-nav-item:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .ph-nav-item.active {
    background: var(--sb-active-bg);
    color: var(--accent-text);
    font-weight: 600;
  }
  .ph-nav-left {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .ph-nav-count {
    font-size: var(--fs-label);
    font-family: var(--font-mono);
    color: var(--ink-3);
  }
  .ph-main {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-4) var(--sp-5);
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }
  .ph-bg-card,
  .ph-active-card {
    border: 0;
    box-shadow: var(--shadow-card);
    border-radius: var(--rad-card);
    background: var(--surface);
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .ph-bg-head,
  .ph-section-head,
  .ph-plaza-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .ph-bg-summary {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    font-size: var(--fs-sm);
  }
  .ph-bg-input,
  .ph-editor-fields input,
  .ph-editor-textarea {
    width: 100%;
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink);
    padding: var(--sp-2);
    font-size: var(--fs-sm);
    font-family: var(--font-sans);
  }
  .ph-editor-textarea {
    font-family: var(--font-mono);
    line-height: var(--lh-sm);
  }
  .ph-section-kicker {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-weight: 600;
  }
  .ph-active-title {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-heading);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .ph-muted {
    margin: 0;
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .ph-actions,
  .ph-editor-foot,
  .ph-vars {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .ph-editor-foot {
    justify-content: flex-end;
  }
  .ph-editor {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 1px solid var(--line-2);
  }
  .ph-editor-fields {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--sp-2);
  }
  .ph-editor-fields label {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .ph-mono {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
  }
  .ph-preview {
    margin: 0;
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 1px solid var(--line-2);
    color: var(--ink-2);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: var(--lh-sm);
    white-space: pre-wrap;
    overflow-x: auto;
    cursor: text;
    transition: border-color var(--dur-fast) var(--ease);
  }
  .ph-preview:hover {
    border-color: var(--line);
  }
  .ph-plaza {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .ph-plaza-title {
    margin: 0;
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .ph-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: var(--sp-3);
  }
  .ph-card {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border: 1px solid transparent;
    box-shadow: var(--shadow-card);
    border-radius: var(--rad-card);
    background: var(--surface);
    color: var(--ink);
    text-align: left;
    cursor: pointer;
    min-height: 132px;
  }
  .ph-card:hover {
    border-color: var(--ink-3);
  }
  .ph-card.active {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .ph-card-title {
    font-size: var(--fs-body);
  }
  .ph-card-excerpt {
    margin: 0;
    color: var(--ink-2);
    font-size: var(--fs-label);
    line-height: var(--lh-sm);
    display: -webkit-box;
    -webkit-line-clamp: 4;
    line-clamp: 4;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .ph-card-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-top: auto;
  }
  .ph-card-desc {
    color: var(--ink-3);
    font-size: var(--fs-label);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
