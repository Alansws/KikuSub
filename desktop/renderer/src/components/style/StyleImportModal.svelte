<script lang="ts">
  import { MacButton, ModalSheet } from '../ui';
  import { closeStyleImport, importStyleTriplets, styleMemory } from '../../lib/styleMemory.svelte';

  const activeProfileName = $derived(
    styleMemory.profiles.find((row) => row.id === styleMemory.viewing)?.name ?? '',
  );
</script>

<ModalSheet
  bind:open={styleMemory.importOpen}
  title="批量导入风格样本"
  subtitle="每行一条：原文；AI 初译；我的理想译文（分号 / Tab / 竖线都认，两列表示没有 AI 初译）"
  width={760}
  onclose={closeStyleImport}
>
  <div class="import">
    <textarea
      class="import-box mono"
      rows="9"
      bind:value={styleMemory.importText}
      data-sty-import-box
      placeholder={'我慢汁出ちゃってるなの？；先走汁都流出来啦？；前列腺液都流出来了？\n焦らされて怒ってるでしょ；被吊着胃口不爽了吧；被我们这样挑逗，受不了吧'}
    ></textarea>
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="import-hint">导入到当前分组「{activeProfileName}」· 重复内容会自动跳过</span>
      <div class="foot-acts">
        <MacButton size="sm" variant="ghost" onclick={closeStyleImport}>取消</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          disabled={!styleMemory.importText.trim() || styleMemory.importing}
          onclick={() => void importStyleTriplets()}
        >
          {styleMemory.importing ? '导入中…' : '导入'}
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .import {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: 0;
  }
  .import-box {
    width: 100%;
    resize: vertical;
    padding: 7px 9px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 12px;
    line-height: 1.6;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .import-box:hover {
    background: var(--input-bg-hover);
  }
  .import-box:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .mono {
    font-family: var(--font-mono);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-3);
  }
  .import-hint {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
