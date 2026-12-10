<script lang="ts">
  /**
   * 「章节命名」设置项：InsetGroup + InsetRow + MacButton。
   */
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import { app, updateSettings } from '../../../lib/store.svelte';
  import {
    DEFAULT_CHAPTER_TEMPLATE,
    formatChapterName,
    normalizeTemplate,
  } from '../../../lib/chapterNaming';

  const saved = $derived(
    normalizeTemplate(app.settings?.chapter_name_template ?? DEFAULT_CHAPTER_TEMPLATE),
  );
  const autoRenumber = $derived(app.settings?.chapter_auto_renumber !== false);
  let draft = $state<string | null>(null);
  let busy = $state(false);
  let toggling = $state(false);

  async function toggleAutoRenumber() {
    if (toggling) return;
    toggling = true;
    try {
      await updateSettings({ chapter_auto_renumber: !autoRenumber });
    } finally {
      toggling = false;
    }
  }

  $effect(() => {
    if (draft === null) draft = saved;
  });

  const current = $derived(draft ?? saved);
  const preview = $derived(formatChapterName(current, 3));
  const dirty = $derived(normalizeTemplate(current) !== saved);

  async function save() {
    busy = true;
    try {
      await updateSettings({ chapter_name_template: current });
    } finally {
      busy = false;
    }
  }

  function reset() {
    draft = DEFAULT_CHAPTER_TEMPLATE;
  }
</script>

<InsetGroup>
  <InsetRow
    label="章节名称模板"
    sublabel={`第三段预览：「${preview}」`}
    info={'{num} 是中文序号、{n} 是阿拉伯数字；自己起过名字的章节不会被改。'}
  >
    <input
      class="name-input"
      type="text"
      maxlength="40"
      aria-label="章节名称模板"
      bind:value={draft}
      onkeydown={(e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          void save();
        }
      }}
    />
    <MacButton variant="secondary" size="sm" onclick={save} disabled={busy || !dirty}>
      {busy ? '保存中…' : '保存'}
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      onclick={reset}
      disabled={busy || current === DEFAULT_CHAPTER_TEMPLATE}
    >
      恢复默认
    </MacButton>
  </InsetRow>
  <InsetRow
    label="插删章节时自动按时间顺序重排模板编号"
    sublabel="仅重排命中模板的自动名称（如章节一、章节二），自己起的名字永不改动，且可一步 ⌘Z 撤回"
  >
    <button
      type="button"
      class="switch"
      class:on={autoRenumber}
      role="switch"
      aria-checked={autoRenumber}
      aria-label="插删章节时自动按时间顺序重排模板编号"
      disabled={toggling}
      onclick={toggleAutoRenumber}
    >
      <span class="knob"></span>
    </button>
  </InsetRow>
</InsetGroup>

<style>
  .name-input {
    flex: 0 1 160px;
    min-width: 110px;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
    font-size: 12px;
    outline: none;
  }
  .name-input:focus {
    background: var(--well-focus);
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
</style>
