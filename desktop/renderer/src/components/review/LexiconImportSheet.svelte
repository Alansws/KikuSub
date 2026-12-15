<script lang="ts">
  /**
   * 批量导入个人词库（`ModalSheet`，宽 720）。
   *
   * 2026-12-09 从设置页第 5 页签**整块搬出来**：那块四行高的粘贴框常驻在页面上，
   * 把「我的词条」列表挤到折线以下，而它其实一年用不了两次。搬进弹窗之后设置页
   * 顶栏只留「批量导入」与「导出」两颗按钮（契约 §3.4.31 的挂载口径：模态必须
   * 挂在 `App.svelte` 根上，不能挂在带 `backdrop-filter` 的 Toolbar 里）。
   *
   * 解析规则**只有后端一份**（`core.lexicon.parse_bulk_text` / `import_payload`）：
   * 这里只负责把两段文本原样发过去，成功后刷新全量，绝不自己 split 一遍。
   */
  import { closeLexiconImport, importLexicon, importLexiconReviewProgress, lexicon } from '../../lib/lexicon.svelte';
  import { parseReviewSyncPayload } from '../../lib/lexiconExport';
  import { toast } from '../../lib/store.svelte';
  import { MacButton, ModalSheet, SegmentedControl } from '../ui';

  let importText = $state('');
  let importing = $state(false);
  let progressInput = $state<HTMLInputElement | null>(null);
  let lastResult = $state<{ imported: number; skipped: number } | null>(null);
  /**
   * 并入 / 整表替换。**默认合并**：导入是不可撤销的跨片操作，用户贴三行新词时不
   * 该担心自己的词库被清空（2026-12-09 实测就是这么丢的）。整表替换是「恢复备份」
   * 的语义，必须显式选。
   */
  let mode = $state<'merge' | 'replace'>('merge');

  const modeChoices = [
    { value: 'merge', label: '并入现有词库', title: '把这次的内容加进去，已有的词条原样保留' },
    { value: 'replace', label: '整表替换', title: '用这次的内容覆盖整份词库（恢复备份时用）' },
  ];

  const looksJson = $derived.by(() => {
    const body = importText.trim();
    return body.startsWith('{') || body.startsWith('[');
  });

  async function doImport() {
    if (importing) return;
    importing = true;
    try {
      const result = await importLexicon(importText, mode);
      if (result) {
        lastResult = result;
        importText = '';
      }
    } finally {
      importing = false;
    }
  }

  async function onPickProgress(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || importing) return;
    importing = true;
    try {
      const parsed = parseReviewSyncPayload(await file.text());
      if (!parsed.ok) {
        toast(parsed.error, 'warn');
        return;
      }
      await importLexiconReviewProgress(parsed.records);
    } catch (err) {
      toast(`读取进度失败：${(err as Error).message}`, 'error');
    } finally {
      importing = false;
    }
  }
</script>

<ModalSheet
  bind:open={lexicon.importOpen}
  title="批量导入词库"
  subtitle="每行一条，用 Tab 分隔词条 / 罗马音 / 释义；也可以粘贴整份 JSON"
  width={720}
  onclose={closeLexiconImport}
>
  <div class="lx-import">
    <div class="lx-import-legend">
      <span class="lx-legend-item"><b>词条</b>必填</span>
      <span class="lx-legend-item"><b>罗马音</b>选填（空着保存时会自动补）</span>
      <span class="lx-legend-item"><b>释义</b>选填</span>
      <span class="lx-legend-note">同一张词条重复导入不会变成两条</span>
    </div>

    <textarea
      bind:value={importText}
      class="lx-import-box"
      rows="10"
      placeholder={'ギンギン\tgingin\t硬邦邦的\n気持ちよくしてあげる\tkimochi yoku shite ageru\t让你舒服\n\n也可以粘贴 JSON：\n[{"term": "ぐちゅぐちゅ", "romaji": "guchuguchu"}]'}
      aria-label="粘贴要导入的词库内容"
      data-lx-import
      spellcheck="false"
    ></textarea>

    <div class="lx-import-foot">
      <SegmentedControl
        options={modeChoices}
        value={mode}
        size="sm"
        ariaLabel="导入方式"
        onchange={(value) => (mode = value === 'replace' ? 'replace' : 'merge')}
      />
      <span class="lx-import-hint">
        {#if looksJson}
          识别为 JSON：卡片数组或整份词库文件都能读
        {:else if importText.trim()}
          识别为纯文本：以 # 开头的行会被跳过
        {:else}
          支持 Tab 分隔的纯文本，或整份 JSON
        {/if}
      </span>
      {#if lastResult}
        <span class="lx-import-result" data-lx-import-result>
          {mode === 'replace' ? '已整表替换' : '已并入'} {lastResult.imported} 条 · 跳过 {lastResult.skipped} 条
        </span>
      {/if}
      <input
        bind:this={progressInput}
        type="file"
        accept=".json,application/json"
        class="lx-hidden-file"
        onchange={(e) => void onPickProgress(e)}
      />
      <MacButton variant="secondary" size="sm" disabled={importing} onclick={() => progressInput?.click()}>
        同步离线 HTML 进度
      </MacButton>
      <MacButton variant="secondary" size="sm" onclick={closeLexiconImport}>关闭</MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={importing || !importText.trim()}
        onclick={() => void doImport()}
        data-lx-import-run
      >
        {importing ? '导入中…' : '导入'}
      </MacButton>
    </div>
  </div>
</ModalSheet>

<style>
  .lx-import {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-import-legend {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    flex-wrap: wrap;
    font-size: 11px;
    color: var(--ink-3);
  }
  .lx-legend-item b {
    margin-right: 3px;
    font-weight: 550;
    color: var(--ink-2);
  }
  .lx-legend-note {
    margin-left: auto;
    color: var(--ink-3);
  }
  /* 粘贴框与检查器 / 提案的输入槽同一套语义（`--input-bg` + `--well-line`）：
     等宽字体让 Tab 分隔的列对得齐，那是这类文本唯一的「结构」。 */
  .lx-import-box {
    width: 100%;
    min-width: 0;
    resize: vertical;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: 11.5px;
    line-height: 18px;
    outline: 0;
    user-select: text;
  }
  .lx-import-box:focus-visible {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .lx-import-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .lx-import-hint {
    flex: 1;
    min-width: 0;
    font-size: 11px;
    color: var(--ink-3);
  }
  .lx-import-result {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .lx-hidden-file {
    display: none;
  }
</style>
