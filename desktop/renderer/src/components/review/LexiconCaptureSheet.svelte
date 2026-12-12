<script lang="ts">
  /**
   * 个人词库的收录 / 新建 / 编辑弹窗（2026-12-11 极简化）。
   *
   * 上一版为了「错听 / 语块 / 专名」三种分类塞进了分类分段、假名框、错写框、
   * 例句与备注大块输入，以及一个 25 秒才返回的「AI 补全」按钮。现在内核只剩
   * 三件事——**词条 → 罗马音 → 我的中文释义**——所以面板也只有三栏：
   *
   * - 顶部凹槽：核对台收录时铺当前句原文，可以直接划选（「选区填入」/「整句填入」）；
   * - 三栏：词条 → 罗马音（本地零延迟 / 带汉字 150ms 问系统分词器）→ 释义（选填）；
   * - 折叠区：例句与备注（核对台收录时默认勾上「顺手记下当前句」）。
   *
   * `⌘↵` 保存，`⌘⇧↵` 保存并继续收录下一词（`cue` 模式）。焦点在打开时自动落到词条。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet } from '../ui';
  import {
    autofillFromTerm,
    closeLexiconCapture,
    fetchRomaji,
    lexicon,
    localRomaji,
    markRomajiTouched,
    saveLexiconDraft,
  } from '../../lib/lexicon.svelte';
  import { app, play } from '../../lib/store.svelte';

  let termEl = $state<HTMLInputElement | null>(null);
  let quoteEl = $state<HTMLDivElement | null>(null);
  /** 原句上划中的那段文字（松手后保留，点「选区填入」才真的写进去）。 */
  let picked = $state('');
  let romajiTimer: ReturnType<typeof setTimeout> | null = null;

  const mode = $derived(lexicon.mode);
  const isEdit = $derived(mode === 'edit');
  const isCue = $derived(mode === 'cue');
  const title = $derived(isEdit ? '编辑词条' : isCue ? '收入个人词库' : '新建词条');

  const subtitle = $derived.by(() => {
    if (isEdit) return '改完直接保存 · 同一条词条不会变成两条';
    if (!isCue) return '只有词条是必填的，其余可以以后补';
    const cue = app.cues[play.selected];
    if (!cue) return '当前没有选中句 · 也可以自由录入';
    const text = cue.text.length > 24 ? `${cue.text.slice(0, 24)}…` : cue.text;
    return `第 ${play.selected + 1} 句「${text}」`;
  });

  const cueText = $derived(isCue ? (app.cues[play.selected]?.text ?? '') : '');
  const useCueExample = $derived(lexicon.draft.exampleJp.trim().length > 0);

  /** 打开时把焦点放到词条（长度 80 已预填时全选，直接覆盖重打）。 */
  $effect(() => {
    if (!lexicon.captureOpen) return;
    void tick().then(() => {
      termEl?.focus();
      termEl?.select();
    });
  });

  function onTerm(value: string) {
    lexicon.draft.term = value;
    // 纯假名本地立刻出；带汉字走 150ms 防抖后的系统分词器。
    if (lexicon.romajiTouched || lexicon.draft.romaji.trim()) return;
    const local = localRomaji(value);
    if (local) {
      lexicon.draft.romaji = local;
      return;
    }
    if (romajiTimer) clearTimeout(romajiTimer);
    const snapshot = value;
    romajiTimer = setTimeout(async () => {
      romajiTimer = null;
      if (lexicon.romajiTouched || lexicon.draft.term !== snapshot) return;
      const romaji = await fetchRomaji(snapshot);
      if (!lexicon.romajiTouched && lexicon.draft.term === snapshot) {
        lexicon.draft.romaji = romaji;
      }
    }, 150);
  }

  function onRomaji(value: string) {
    lexicon.draft.romaji = value;
    markRomajiTouched();
    autofillFromTerm();
  }

  /** 在原句上划选：取落点所在的那个引用块里的选区，别把标题也一起带上。 */
  function readSelection() {
    const host = quoteEl;
    const sel = typeof window !== 'undefined' ? window.getSelection() : null;
    if (!host || !sel || sel.rangeCount === 0 || sel.isCollapsed) {
      picked = '';
      return;
    }
    const text = String(sel.toString() ?? '').trim();
    if (!text) {
      picked = '';
      return;
    }
    const range = sel.getRangeAt(0);
    picked = host.contains(range.commonAncestorContainer) ? text.slice(0, 80) : '';
  }

  function fillFromSelection() {
    if (!picked) return;
    onTerm(picked);
    picked = '';
    termEl?.focus();
  }

  function fillWholeCue() {
    const text = cueText.trim();
    if (!text) return;
    onTerm(text.slice(0, 80));
    picked = '';
    termEl?.focus();
  }

  function onKeydown(e: KeyboardEvent) {
    if (!(e.metaKey || e.ctrlKey) || e.key !== 'Enter') return;
    e.preventDefault();
    void save(!e.shiftKey && isCue);
  }

  function close() {
    if (romajiTimer) clearTimeout(romajiTimer);
    closeLexiconCapture();
  }

  async function save(keepOpen: boolean) {
    if (romajiTimer) clearTimeout(romajiTimer);
    const saved = await saveLexiconDraft(keepOpen);
    if (!saved) return;
    await tick();
    termEl?.focus();
    termEl?.select();
  }
</script>

<svelte:window onkeydown={onKeydown} />

<ModalSheet
  bind:open={lexicon.captureOpen}
  {title}
  {subtitle}
  width={560}
  onclose={close}
>
  <div class="lx-sheet">
    {#if isCue}
      <div class="lx-quote" bind:this={quoteEl} onmouseup={readSelection} onkeyup={readSelection}>
        <p class="lx-quote-text" role="textbox" tabindex="0" data-lex-quote>{cueText || '当前没有选中句'}</p>
        <div class="lx-quote-acts">
          <MacButton size="sm" variant="ghost" disabled={!picked} onclick={fillFromSelection}>
            选区填入
          </MacButton>
          <MacButton size="sm" variant="ghost" disabled={!cueText.trim()} onclick={fillWholeCue}>
            整句填入
          </MacButton>
          {#if picked}
            <span class="lx-picked lx-mono">{picked}</span>
          {/if}
        </div>
      </div>
    {/if}

    <div class="lx-fields">
      <label class="lx-field">
        <span class="lx-label">日语词汇 / 语块</span>
        <input
          bind:this={termEl}
          class="lx-input lx-term-input"
          data-lex-term
          value={lexicon.draft.term}
          placeholder="耳元で"
          autocomplete="off"
          spellcheck="false"
          oninput={(e) => onTerm(e.currentTarget.value)}
        />
      </label>

      <div class="lx-row">
        <label class="lx-field">
          <span class="lx-label">罗马音</span>
          <input
            class="lx-input lx-mono"
            data-lex-romaji
            value={lexicon.draft.romaji}
            placeholder="自动生成，可改"
            autocomplete="off"
            spellcheck="false"
            oninput={(e) => onRomaji(e.currentTarget.value)}
          />
        </label>
        <label class="lx-field">
          <span class="lx-label">我的中文释义（选填）</span>
          <input
            class="lx-input"
            data-lex-meaning
            value={lexicon.draft.meaning}
            placeholder="在耳边"
            autocomplete="off"
            oninput={(e) => (lexicon.draft.meaning = e.currentTarget.value)}
          />
        </label>
      </div>
    </div>

    <div class="lx-fold">
      <button
        type="button"
        class="lx-fold-toggle"
        aria-expanded={lexicon.examplesOpen}
        onclick={() => (lexicon.examplesOpen = !lexicon.examplesOpen)}
      >
        <Icon name={lexicon.examplesOpen ? 'chevron-down' : 'chevron-right'} size={10} />
        附带例句与备注（可选）
        {#if useCueExample && !lexicon.examplesOpen}
          <span class="lx-fold-hint">已带当前句</span>
        {/if}
      </button>

      {#if lexicon.examplesOpen}
        <div class="lx-fold-body">
          {#if isCue}
            <label class="lx-check">
              <!-- `useCueExample` 是**派生值**（例句原文非空即为真），不是可翻的状态：
                   取消勾选 = 清空这三栏。勾回来没有可恢复的内容，所以不提供反向动作。 -->
              <CheckBox
                checked={useCueExample}
                ariaLabel="当前句已作为参考例句，点一下清空"
                onclick={() => {
                  if (!useCueExample) return;
                  lexicon.draft.exampleJp = '';
                  lexicon.draft.exampleZh = '';
                  lexicon.draft.source = '';
                }}
              />
              顺手记下当前句作为参考例句
            </label>
          {/if}
          <label class="lx-field">
            <span class="lx-label">例句原文</span>
            <textarea
              class="lx-input lx-area"
              rows="2"
              value={lexicon.draft.exampleJp}
              readonly={lexicon.exampleLocked}
              oninput={(e) => (lexicon.draft.exampleJp = e.currentTarget.value)}
            ></textarea>
          </label>
          <label class="lx-field">
            <span class="lx-label">例句译文（选填）</span>
            <textarea
              class="lx-input lx-area"
              rows="2"
              value={lexicon.draft.exampleZh}
              oninput={(e) => (lexicon.draft.exampleZh = e.currentTarget.value)}
            ></textarea>
          </label>
          <label class="lx-field">
            <span class="lx-label">备注（选填）</span>
            <input
              class="lx-input"
              value={lexicon.draft.note}
              placeholder="读音的细微处、语境"
              oninput={(e) => (lexicon.draft.note = e.currentTarget.value)}
            />
          </label>
        </div>
      {/if}
    </div>
  </div>

  {#snippet footer()}
    <div class="lx-foot">
      <span class="lx-foot-hint">⌘↵ 保存{#if isCue} · ⌘⇧↵ 保存并继续{/if}</span>
      <div class="lx-foot-acts">
        <MacButton size="sm" variant="ghost" onclick={close}>取消</MacButton>
        <MacButton
          size="sm"
          data-lex-save
          disabled={!lexicon.draft.term.trim() || lexicon.saving}
          onclick={() => void save(false)}
        >
          保存
        </MacButton>
        {#if isCue}
          <MacButton
            variant="primary"
            size="sm"
            data-lex-save-next
            disabled={!lexicon.draft.term.trim() || lexicon.saving}
            onclick={() => void save(true)}
          >
            保存并继续
          </MacButton>
        {/if}
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .lx-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4) var(--sp-2);
  }

  .lx-quote {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 0.5px solid var(--line-2);
    user-select: text;
  }
  .lx-quote-text {
    margin: 0;
    font-family: var(--font-cue);
    font-size: 14px;
    line-height: 1.6;
    color: var(--ink-2);
  }
  .lx-quote-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin-top: 3px;
  }
  .lx-picked {
    font-size: 10.5px;
    color: var(--accent-text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .lx-fields {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .lx-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
    gap: var(--sp-2);
  }
  .lx-field {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lx-label {
    font-size: 10.5px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }
  .lx-input {
    appearance: none;
    width: 100%;
    height: 30px;
    padding: 0 9px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 12.5px;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .lx-input:hover {
    background: var(--input-bg-hover);
  }
  .lx-input:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .lx-term-input {
    font-family: var(--font-cue);
    font-size: 15px;
    height: 34px;
  }
  .lx-mono {
    font-family: var(--font-mono);
  }
  .lx-area {
    height: auto;
    min-height: 52px;
    padding: 7px 9px;
    line-height: 1.5;
    resize: vertical;
  }

  .lx-fold {
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-2);
  }
  .lx-fold-toggle {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-3);
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0;
    cursor: default;
  }
  .lx-fold-toggle:hover {
    color: var(--ink-2);
  }
  .lx-fold-hint {
    margin-left: var(--sp-1);
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 10px;
    line-height: 15px;
  }
  .lx-fold-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    margin-top: var(--sp-2);
  }
  .lx-check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-2);
    user-select: none;
  }

  .lx-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    width: 100%;
  }
  .lx-foot-hint {
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .lx-foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
