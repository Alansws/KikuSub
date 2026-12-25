<script lang="ts">
  /**
   * 「本片设定」折叠卡（从 PromptView 迁入 GlossaryView › 当前工程顶部）。
   * 底层仍读写 `kikusub.promptBg.*`（复用 `promptStore.svelte.ts`），老工程零丢失。
   */
  import { MacButton } from '../ui';
  import {
    projectBackgroundKey,
    readProjectBackground,
    writeProjectBackground,
  } from '../../lib/promptStore.svelte';
  import { app } from '../../lib/store.svelte';

  let { expanded = $bindable(false) }: { expanded?: boolean } = $props();

  let projectBg = $state('');
  let lastBgKey = '';

  $effect(() => {
    const mediaPath = app.media?.path || '';
    const key = projectBackgroundKey(mediaPath);
    if (key !== lastBgKey) {
      lastBgKey = key;
      projectBg = readProjectBackground(mediaPath);
    }
  });

  function onInput(value: string) {
    projectBg = value;
    writeProjectBackground(value, app.media?.path || '');
  }
</script>

{#if app.media}
  <section class="ps-card" aria-label="本片设定" data-project-setting>
    <div class="ps-head">
      <div class="ps-summary">
        <strong>本片设定</strong>
        {#if !expanded}
          <span class="ps-muted">
            {projectBg.trim()
              ? projectBg.trim().slice(0, 48) + (projectBg.trim().length > 48 ? '…' : '')
              : '未填写（可选，供润色与翻译参考）'}
          </span>
        {:else}
          <span class="ps-muted">按媒体路径绑定，支持模板内 &#123;&#123;BACKGROUND&#125;&#125; 占位符；跨片口味请录在「译文风格」</span>
        {/if}
      </div>
      <MacButton variant="ghost" size="sm" onclick={() => (expanded = !expanded)}>
        <span>{expanded ? '收起' : '展开设定'}</span>
      </MacButton>
    </div>
    {#if expanded}
      <textarea
        class="ps-input"
        rows="3"
        value={projectBg}
        oninput={(e) => onInput(e.currentTarget.value)}
        placeholder={'例如：校园师生纯爱、雨季东京、男主高中生孝雄、女主古文老师雪野（支持模板内 {{BACKGROUND}} 占位符）'}
      ></textarea>
    {/if}
  </section>
{/if}

<style>
  .ps-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    padding: var(--sp-2) var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .ps-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .ps-summary {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .ps-summary strong {
    flex: 0 0 auto;
    font-weight: 600;
  }
  .ps-muted {
    color: var(--ink-3);
    font-size: var(--fs-label);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ps-input {
    width: 100%;
    box-sizing: border-box;
    resize: vertical;
    min-height: 60px;
    padding: var(--sp-2);
    border-radius: var(--rad-input);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: var(--fs-sm);
    line-height: 1.5;
  }
  .ps-input:focus {
    outline: none;
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
</style>
