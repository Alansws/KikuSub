<script lang="ts">
  /**
   * 个人词库的**通用新建 / 编辑弹窗**（`ModalSheet`，宽 640）。
   *
   * 2026-12-09 升级：原来只有「从核对台收录当前句」一种打开方式，用户在新版 .app 里
   * 的报障是「想补一条错写，只能先把整句再收一遍」——所以同一个弹窗现在有三种模式
   * （`lib/lexicon.svelte.ts` 的 `LexiconMode`）：
   *
   * 1. `cue` —— 从核对台收录当前句（例句锁定为当前句原文）；
   * 2. `new` —— 设置页「+ 新建词条」，不绑字幕，所有字段自由填；
   * 3. `edit` —— 设置页列表 / ⌘⇧Y 速查浮层点「编辑」，按 `id` 回填并 upsert。
   *
   * 四条来自用户报障的具体改法：
   *
   * - **点划取词**：`cue` 模式下当前句原文铺在最顶上的 `--well` 凹槽里，可以直接在
   *   上面拖选，松手后「选区填入词条」变可用；旁边还有「整句填入」收固定句式。
   * - **假名与罗马音并排两列等宽**：它们是同一个读音的两种写法，竖着排两行还各占一个
   *   输入框太浪费纵向空间。
   * - **按类型突出该填的那个字段**：选「错听」时 `错写` 拿强调环，选「语块」时
   *   `释义` 拿强调环；其余字段一律选填，`⌘↵` 直接保存。
   * - **去程序员黑话**：占位符里不再出现「后端 romaji_kana」「只在常规模式下进提示词」
   *   「速查与匹配都认」这类实现向说法。
   *
   * 必须挂在 `App.svelte` 根部：`Toolbar` 有 `backdrop-filter`，会给 `position: fixed`
   * 的后代另造一个包含块，模态会被夹进 48px 标题栏（Phase 1 实测过）。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import {
    autofillFromTerm,
    autofillLexiconDraft,
    closeLexiconCapture,
    lexicon,
    markReadingTouched,
    saveLexiconDraft,
    type LexiconDraft,
  } from '../../lib/lexicon.svelte';
  import { app, play } from '../../lib/store.svelte';

  let termEl = $state<HTMLInputElement | null>(null);
  let quoteEl = $state<HTMLDivElement | null>(null);
  /** 原句上划中的那段文字（松手后仍保留，点「选区填入词条」才真的写进去）。 */
  let picked = $state('');

  const kindOptions: SegmentOption[] = [
    { value: 'mishearing', label: '错听', title: '模型听错了音（kingking → ギンギン）' },
    { value: 'chunk', label: '语块', title: '固定的句式或惯用说法（気持ちよくしてあげる）' },
    { value: 'term', label: '专名', title: '人名、作品名这类专有名词（一般走本片词表）' },
  ];

  const mode = $derived(lexicon.mode);
  const isEdit = $derived(mode === 'edit');
  const isCue = $derived(mode === 'cue');

  const title = $derived(isEdit ? '编辑词条' : isCue ? '收入个人词库' : '新建词条');

  /** 副标题只说「你在哪儿、这句是什么」，不讲实现细节。 */
  const subtitle = $derived.by(() => {
    if (isEdit) return `改完直接保存 · 同一条词条不会变成两条`;
    if (!isCue) return '不绑定字幕也能记：只有词条是必填的';
    const cue = app.cues[play.selected];
    if (!cue) return '当前没有选中句 · 也可以自由录入';
    const text = cue.text.length > 24 ? `${cue.text.slice(0, 24)}…` : cue.text;
    return `第 ${play.selected + 1} 句「${text}」· 只用填词条，其余可以以后补`;
  });

  /** 该突出哪个字段（用户选了什么类型，就先让他填对应的那一栏）。 */
  const primary = $derived(lexicon.draft.kind === 'chunk' ? 'meaning' : 'wrong');

  /** 原句（`cue` 模式才显示在顶部凹槽里）。 */
  const cueText = $derived.by(() => {
    if (isCue) return app.cues[play.selected]?.text ?? '';
    return '';
  });

  /** 原句为空时「整句填入」没有意义（按钮会禁用）。 */
  const hasCue = $derived(Boolean(cueText.trim()));

  function setKind(value: string) {
    lexicon.draft.kind = value as LexiconDraft['kind'];
  }

  /** 词条变动 → 本地零延迟补读音（只补空着且没被手动改过的字段）。 */
  function onTermInput(value: string) {
    lexicon.draft.term = value;
    autofillFromTerm();
  }

  function onReadingInput(value: string) {
    lexicon.draft.reading = value;
    markReadingTouched('reading');
    // 手改了假名且罗马音还空着：顺手按假名补一次罗马音（此时它仍是「空着」的）
    if (!lexicon.draft.romaji.trim()) autofillFromTerm();
  }

  function onRomajiInput(value: string) {
    lexicon.draft.romaji = value;
    markReadingTouched('romaji');
    if (!lexicon.draft.reading.trim()) autofillFromTerm();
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
    onTermInput(picked);
    picked = '';
    termEl?.focus();
  }

  function fillWholeCue() {
    const text = cueText.trim();
    if (!text) return;
    onTermInput(text.slice(0, 80));
    picked = '';
    termEl?.focus();
  }

  async function save(keepOpen: boolean) {
    const saved = await saveLexiconDraft(keepOpen);
    if (!saved) return;
    if (keepOpen && mode === 'cue') {
      // 「保存并继续」之后焦点必须回到「词条」——用户是连着录的，不该再点一次输入框
      picked = '';
      await tick();
      termEl?.focus();
    }
  }

  /** `⌘↵` 极速保存（编辑模式下就是「改完直接存」）。 */
  function onKeydown(event: KeyboardEvent) {
    if (!(event.metaKey || event.ctrlKey) || event.key !== 'Enter') return;
    event.preventDefault();
    event.stopPropagation();
    if (lexicon.saving) return;
    void save(false);
  }
</script>

<ModalSheet
  bind:open={lexicon.captureOpen}
  {title}
  {subtitle}
  width={660}
  onclose={closeLexiconCapture}
>
  <div class="lx-form" onkeydown={onKeydown} role="presentation">
    {#if isCue && cueText}
      <!--
        点划取词：当前句铺在 `--well` 凹槽里（Light / Dark 下 `well < surface` 都成立，
        所以它是「下沉的凹槽」而不是浮起来的卡片）。正文可选中，松手就能一键填入。
      -->
      <div class="lx-quote-well" data-lx-quote-well>
        <div class="lx-quote-head">
          <span class="lx-quote-tag">当前句</span>
          <span class="lx-quote-hint">在句子上拖选，松手后可填入词条</span>
        </div>
        <div
          class="lx-quote-body"
          bind:this={quoteEl}
          role="textbox"
          tabindex="-1"
          aria-label="当前句原文，可划选取词"
          data-lx-quote
          onmouseup={readSelection}
          onkeyup={readSelection}>{cueText}</div
        >
        <div class="lx-quote-actions">
          {#if picked}
            <span class="lx-picked" title={picked}>已选「{picked.length > 12 ? `${picked.slice(0, 12)}…` : picked}」</span>
          {:else}
            <span class="lx-picked lx-picked-empty">还没划选</span>
          {/if}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={!picked}
            onclick={fillFromSelection}
            data-lx-fill-selection
          >
            选区填入词条
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            disabled={!hasCue}
            title="把整句当成固定句式收进来"
            onclick={fillWholeCue}
            data-lx-fill-whole
          >
            整句填入
          </MacButton>
        </div>
      </div>
    {/if}

    <div class="lx-row">
      <span class="lx-label">词条</span>
      <div class="lx-field lx-field-strong">
        <input
          bind:this={termEl}
          value={lexicon.draft.term}
          placeholder="要记的词或整句（如 ギンギン / 気持ちよくしてあげる）"
          aria-label="词条"
          data-lx-term
          spellcheck="false"
          oninput={(e) => onTermInput((e.currentTarget as HTMLInputElement).value)}
        />
      </div>
      <div class="lx-kinds">
        <SegmentedControl
          options={kindOptions}
          value={lexicon.draft.kind}
          size="sm"
          ariaLabel="词条类型"
          onchange={setKind}
        />
      </div>
    </div>

    <!-- 假名与罗马音是同一个读音的两种写法：并排两列，别各占一整行。 -->
    <div class="lx-pair">
      <div class="lx-row lx-row-compact">
        <span class="lx-label">假名</span>
        <div class="lx-field">
          <input
            value={lexicon.draft.reading}
            placeholder="自动补，可改"
            aria-label="假名"
            data-lx-reading
            spellcheck="false"
            oninput={(e) => onReadingInput((e.currentTarget as HTMLInputElement).value)}
          />
        </div>
      </div>
      <div class="lx-row lx-row-compact">
        <span class="lx-label">罗马音</span>
        <div class="lx-field">
          <input
            value={lexicon.draft.romaji}
            placeholder="自动补，可改"
            aria-label="罗马音"
            data-lx-romaji
            spellcheck="false"
            oninput={(e) => onRomajiInput((e.currentTarget as HTMLInputElement).value)}
          />
        </div>
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">释义</span>
      <div class="lx-field" class:lx-emphasis={primary === 'meaning'}>
        <input
          bind:value={lexicon.draft.meaning}
          placeholder={lexicon.draft.kind === 'chunk' ? '这个说法是什么意思' : '简短中文释义'}
          aria-label="释义"
          data-lx-meaning
          spellcheck="false"
        />
      </div>
      <div class="lx-ai">
        <MacButton
          variant="ghost"
          size="sm"
          disabled={lexicon.autofilling || !lexicon.draft.term.trim()}
          title="让本机模型猜读音与释义，只填空着的字段，填完自己核对"
          onclick={() => void autofillLexiconDraft()}
          data-lx-autofill
        >
          {lexicon.autofilling ? '补全中…' : 'AI 补全'}
        </MacButton>
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">错写</span>
      <div class="lx-field" class:lx-emphasis={primary === 'wrong'}>
        <input
          bind:value={lexicon.draft.wrong}
          placeholder={lexicon.draft.kind === 'mishearing' ? '模型听成的那串，逗号分隔' : '听错过的写法，逗号分隔'}
          aria-label="错写形态"
          data-lx-wrong
          spellcheck="false"
        />
      </div>
      <div class="lx-grow"></div>
    </div>

    <div class="lx-row">
      <span class="lx-label">例句</span>
      <div class="lx-examples">
        <div class="lx-quote" class:locked={lexicon.exampleLocked} data-lx-example-jp>
          <span class="lx-quote-tag">原文</span>
          {#if lexicon.exampleLocked}
            <span class="lx-quote-text">{lexicon.draft.exampleJp || '（当前句为空）'}</span>
            <span class="lx-lock" title="例句是这次收录的证据，不跟着改"><Icon name="lock" size={10} />锁定</span>
          {:else}
            <input
              bind:value={lexicon.draft.exampleJp}
              placeholder="出现过这句话时可以留一句，也可以空着"
              aria-label="例句原文"
              data-lx-example-jp-input
              spellcheck="false"
            />
          {/if}
        </div>
        <div class="lx-quote">
          <span class="lx-quote-tag">译文</span>
          <input
            bind:value={lexicon.draft.exampleZh}
            placeholder="可留空"
            aria-label="例句译文"
            data-lx-example-zh
            spellcheck="false"
          />
        </div>
        <div class="lx-source">
          <span class="lx-quote-tag">出处</span>
          <input
            bind:value={lexicon.draft.source}
            placeholder="片名 + 时间，方便以后回找"
            aria-label="例句出处"
            data-lx-source
            spellcheck="false"
          />
        </div>
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">备注</span>
      <div class="lx-field">
        <input
          bind:value={lexicon.draft.note}
          placeholder="给自己看的提醒（可留空）"
          aria-label="备注"
          data-lx-note
          spellcheck="false"
        />
      </div>
      <div class="lx-grow"></div>
    </div>
  </div>

  {#snippet footer()}
    <div class="lx-foot">
      <span class="lx-foot-hint">{isEdit ? '⌘↵ 直接保存' : '词库跨片保存，不进 ⌘Z 历史'}</span>
      <MacButton variant="secondary" size="sm" onclick={closeLexiconCapture}>取消</MacButton>
      {#if isCue && !isEdit}
        <MacButton
          variant="secondary"
          size="sm"
          disabled={lexicon.saving}
          title="保存后保留这句例句，清空其余字段，接着记同一句里的下一个词"
          onclick={() => void save(true)}
          data-lx-save-next
        >
          保存并继续收录
        </MacButton>
      {/if}
      <MacButton
        variant="primary"
        size="sm"
        disabled={lexicon.saving}
        onclick={() => void save(false)}
        data-lx-save
      >
        {lexicon.saving ? '保存中…' : isEdit ? '保存修改' : '保存'}
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .lx-form {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }

  /* ---- 顶部原句凹槽（点划取词） ---- */
  .lx-quote-well {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--well);
    min-width: 0;
  }
  .lx-quote-head {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .lx-quote-hint {
    margin-left: auto;
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .lx-quote-body {
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    font-family: var(--font-cue);
    font-size: 15px;
    line-height: 23px;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
    cursor: text;
  }
  .lx-quote-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .lx-picked {
    flex: 1;
    min-width: 0;
    font-size: 11px;
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .lx-picked-empty {
    color: var(--ink-3);
  }

  /* ---- 表单行 ---- */
  .lx-row {
    display: grid;
    grid-template-columns: 48px minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-row-compact {
    grid-template-columns: 48px minmax(0, 1fr);
  }
  .lx-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .lx-pair {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-field {
    min-width: 0;
    height: var(--ctl-h);
    display: flex;
    align-items: center;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    transition: border-color var(--dur-fast) var(--ease);
  }
  .lx-field:focus-within {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  /* 「该先填这里」：类型选错听时突岀错写、选语块时突出释义（只用 accent 描边，不加底色，
     否则同一个弹窗里会出现两块抢眼的色块）。 */
  .lx-emphasis {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .lx-field-strong {
    background: var(--surface);
  }
  .lx-field input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-control);
    color: var(--ink);
    user-select: text;
  }
  .lx-kinds {
    grid-column: 2 / -1;
    min-width: 0;
    justify-self: start;
  }
  .lx-grow {
    min-width: 0;
  }
  .lx-ai {
    display: flex;
    align-items: center;
  }

  /* ---- 例句区 ---- */
  .lx-examples {
    grid-column: 2 / -1;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--well);
    min-width: 0;
  }
  .lx-quote {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 3px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
  }
  .lx-quote.locked {
    background: var(--well-hover);
    box-shadow: none;
  }
  .lx-quote-tag {
    flex: 0 0 auto;
    font-size: 10.5px;
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .lx-quote-text {
    flex: 1;
    min-width: 0;
    font-family: var(--font-cue);
    font-size: 13px;
    line-height: 19px;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-word;
  }
  .lx-lock {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .lx-quote input,
  .lx-source input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: 0;
    background: transparent;
    font: inherit;
    font-family: var(--font-cue);
    font-size: 13px;
    color: var(--ink);
    user-select: text;
  }
  .lx-source {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 2px var(--sp-2) 0;
  }
  .lx-source input {
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .lx-foot {
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .lx-foot-hint {
    flex: 1;
    font-size: 11px;
    color: var(--ink-3);
  }
</style>
