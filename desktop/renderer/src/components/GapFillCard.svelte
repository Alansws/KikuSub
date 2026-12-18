<script lang="ts">
  /**
   * 高级补译检查 Sheet（K-3 起不再在翻译页顶部占一条横幅；由「处理范围 → 仅待译与过期 → 高级：逐条检查补译内容」或检查器打开）。
   */
  import Icon from './Icon.svelte';
  import { MacButton, ModalSheet, ToggleSwitch } from './ui';
  import { app, exporter } from '../lib/store.svelte';
  import {
    applyGapFill,
    closeGapFill,
    copyGapPrompt,
    gapCountsNow,
    gapFill,
    gapListNow,
    gapScopeLabel,
    parseGapReply,
    setGapIncludeStale,
    toggleGapAccepted,
    updateGapItem,
  } from '../lib/gapFill.svelte';

  const activeLang = $derived(gapFill.lang || app.trackLang);
  const counts = $derived(gapCountsNow(activeLang));
  const scopeLabel = $derived(gapScopeLabel());
  const hasTrack = $derived(Boolean(app.translations[activeLang]));
  const canShow = $derived(hasTrack && gapFill.open);
  const wanted = $derived(gapListNow(activeLang).length);
  const accepted = $derived(
    gapFill.items.filter((item) => item.accepted && item.after.trim()),
  );
  const untouched = $derived(Math.max(0, app.cues.length - accepted.length));
  const busy = $derived(Boolean(gapFill.stage));

  /**
   * 换了语种 / 处理范围 / 译文轨被删：上一批的条号与 `before` 已经不对应当前上下文，
   * 直接收起。留着它在界面上是「看着是这一章，点应用却写进上一章」的坑。
   */
  let seenContext = '';
  $effect(() => {
    const context = `${app.trackLang}|${exporter.clip.start}|${exporter.clip.end}|${exporter.clip.label}`;
    if (!seenContext) {
      seenContext = context;
      return;
    }
    if (context === seenContext) return;
    seenContext = context;
    if (gapFill.open) closeGapFill();
  });
</script>

{#if canShow}
  <ModalSheet
    bind:open={gapFill.open}
    title="补译待译"
    subtitle={`${scopeLabel} · 已译 ${counts.translated} / ${counts.total}${counts.pending ? ` · 待译 ${counts.pending} 条` : ''}`}
    width={720}
    onclose={closeGapFill}
  >
    <div class="gap-sheet">
      <div class="gap-hint">
        复制出去的是按<b>全片条号</b>编号的这 {gapFill.indices.length || wanted} 条；回填时按条号落位，
        只写这些条目，其余 {counts.translated} 条已有译文原样保留。
      </div>

      <div class="gap-row">
        {#if counts.stale}
          <ToggleSwitch
            size="sm"
            checked={gapFill.includeStale}
            ariaLabel="同时补原文已改的条目"
            onclick={() => setGapIncludeStale(!gapFill.includeStale)}
          />
          <span class="gap-row-label">
            同时补「原文已改」的 {counts.stale} 条（会覆盖这些条的现有译文）
          </span>
        {/if}
        <div class="aiw-spacer"></div>
        <MacButton
          variant="secondary"
          size="sm"
          disabled={!wanted || busy}
          onclick={() => void copyGapPrompt({ lang: activeLang, openAdvanced: true })}
          title="只复制当前范围里的待译条目"
        >
          {gapFill.stage === 'copying' ? '准备中…' : `复制待译（${wanted}）`}
        </MacButton>
        <button
          class="link"
          onclick={() => (gapFill.pasteOpen = !gapFill.pasteOpen)}
          disabled={busy || !gapFill.indices.length}
          title={gapFill.indices.length ? '粘贴外部模型返回的 SRT' : '先点「复制待译」'}
        >
          {gapFill.pasteOpen ? '收起粘贴框' : '粘贴结果'}
        </button>
      </div>

      {#if gapFill.error}
        <div class="gap-note err"><Icon name="warn" size={11} /><span>{gapFill.error}</span></div>
      {/if}
      {#if gapFill.warnings.length}
        <div class="gap-note warn">
          <Icon name="warn" size={11} /><span>{gapFill.warnings.join('；')}</span>
        </div>
      {/if}

      {#if gapFill.pasteOpen}
        <div class="gap-paste">
          <textarea
            class="gap-box"
            bind:value={gapFill.pasteText}
            spellcheck="false"
            aria-label="粘贴外部模型返回的补译 SRT"
            placeholder={'2\n00:00:01,000 --> 00:00:02,000\n今天下雨了\n\n4\n…'}
          ></textarea>
          <div class="gap-paste-foot">
            <span class="gap-note-text">
              条数必须与复制出去的一致（{gapFill.indices.length} 条）；序号不同也能按顺序对位。
            </span>
            <MacButton
              variant="primary"
              size="sm"
              disabled={busy || !gapFill.pasteText.trim()}
              onclick={() => void parseGapReply()}
            >
              {gapFill.stage === 'parsing' ? '解析中…' : '解析并回填'}
            </MacButton>
          </div>
        </div>
      {/if}

      {#if gapFill.items.length}
        <div class="gap-list" role="table" aria-label="补译条目">
          <div class="gap-list-head" role="row">
            <span></span>
            <span>条号</span>
            <span>原文（只读）</span>
            <span>新译文（可改）</span>
          </div>
          {#each gapFill.items as item (item.i)}
            <div class="gap-item" class:off={!item.accepted} role="row">
              <button
                class="pin"
                class:on={item.accepted}
                aria-pressed={item.accepted}
                aria-label={item.accepted ? '取消写入这一条' : '写入这一条'}
                title={item.accepted ? '取消写入这一条' : '写入这一条'}
                onclick={() => toggleGapAccepted(item.i)}
              >
                <Icon name="check" size={10} />
              </button>
              <span class="gap-idx" title={`全片第 ${item.i} 条`}>#{item.i}</span>
              <span class="gap-before">{item.before}</span>
              <div class="gap-after">
                <input
                  class="gap-input"
                  value={item.after}
                  spellcheck="false"
                  oninput={(e) => updateGapItem(item.i, e.currentTarget.value)}
                />
              </div>
            </div>
          {/each}
        </div>
      {:else if !gapFill.pasteOpen}
        <div class="gap-empty">
          点「复制待译」把这几条拿去外部模型；回来点「粘贴补译」把回复贴回来。
        </div>
      {/if}
    </div>

    {#snippet footer()}
      <span class="gap-note-text">
        将写入 <b>{accepted.length}</b> 条；其余 <b>{untouched}</b> 条（含本批未勾选的）
        一个字节都不动。⌘Z 一步撤回本批。
      </span>
      <div class="aiw-spacer"></div>
      <MacButton variant="ghost" size="sm" onclick={closeGapFill}>取消</MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={!accepted.length || busy}
        onclick={() => void applyGapFill()}
      >
        {gapFill.stage === 'applying' ? '应用中…' : `应用补译（${accepted.length} 条）`}
      </MacButton>
    {/snippet}
  </ModalSheet>
{/if}
<style>
  /* P8-1：内联展开改成 Sheet 之后，这里只留 Sheet 内部的容器。 */
  .gap-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  /* 摘要条里 ToggleSwitch 与它的说明文字并排。 */
  .gap-row-label {
    font-size: 12px;
    color: var(--ink-2);
    line-height: 16px;
  }
  .gap-hint,
  .gap-note-text {
    color: var(--ink-2);
    line-height: 1.6;
  }
  .gap-hint b {
    color: var(--ink);
    font-weight: 600;
  }
  .gap-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .link {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    color: var(--accent);
    font: inherit;
    cursor: default;
  }
  .link:disabled {
    color: var(--ink-3);
  }
  .gap-note {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: 6px;
    line-height: 1.55;
  }
  .gap-note.err {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .gap-note.warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .gap-paste {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .gap-box {
    width: 100%;
    min-height: 110px;
    max-height: 34vh;
    resize: vertical;
    font-family: var(--font-mono);
    font-size: 12px;
    line-height: 1.5;
    padding: var(--sp-2) 10px;
    border-radius: var(--rad-card);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    outline: none;
  }
  .gap-box:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .gap-paste-foot .gap-note-text {
    flex: 1;
    min-width: 0;
  }
  .gap-list {
    display: flex;
    flex-direction: column;
    max-height: 42vh;
    overflow: auto;
    border: 1px solid var(--well-line);
    border-radius: 6px;
    background: var(--surface);
  }
  .gap-list-head,
  .gap-item {
    display: grid;
    grid-template-columns: 24px 54px minmax(0, 1fr) minmax(0, 1.2fr);
    gap: var(--sp-2);
    align-items: center;
    padding: var(--sp-1) var(--sp-2);
  }
  .gap-list-head {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--bg-inspector);
    color: var(--ink-3);
    font-size: 11px;
    border-bottom: 1px solid var(--separator);
  }
  .gap-item {
    border-bottom: 1px solid var(--separator-soft);
  }
  .gap-item.off {
    opacity: 0.45;
  }
  .gap-idx {
    color: var(--ink-3);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .gap-before {
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    font-family: var(--font-cue);
  }
  .gap-input {
    width: 100%;
    min-width: 0;
    font: inherit;
    font-family: var(--font-cue);
    padding: 3px 5px;
    border-radius: 4px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink);
    outline: none;
  }
  .gap-input:hover {
    border-color: var(--separator);
  }
  .gap-input:focus {
    border-color: var(--accent);
    background: var(--input-bg-focus);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .pin {
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid var(--separator);
    background: transparent;
    color: var(--ink-3);
    display: grid;
    place-items: center;
    cursor: default;
  }
  .pin.on {
    border-color: transparent;
    background: var(--accent);
    color: var(--on-accent);
  }
  .gap-empty {
    color: var(--ink-3);
  }
</style>
