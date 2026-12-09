<script lang="ts">
  /**
   * 「收入个人词库」（`ModalSheet`，宽 640）。
   *
   * 形态与 `FillerCleanSheet` 同一族的先例（同一个 `ModalSheet` 原语、同样宽 720 附近），
   * 但这一张是**录入表单**而不是审查列表，所以窄一档（640）：字段一列排下来，
   * 720 会显得两侧空。
   *
   * 三条来自执行方案 §2.4 的硬要求：
   *
   * 1. **例句 JP 锁定、不可改**——它是「我为什么收录这个词」的证据。ZH 可改
   *    （自动带当前句译文，没译文就留空）。
   * 2. **「保存并继续收录下一词」保留例句、清空其余字段**，焦点回到「词条」。
   *    这是拆语块的真实动作：同一句里连着录 `ぐちゅぐちゅ` 和 `言ってる`，例句不用重填。
   *    注意按钮文案**没有尾部省略号**（`test_ui_label_hygiene.py` 的全站口径：
   *    `…` 只留给「正在进行」与「内容被截断」）。
   * 3. **罗马音自动补假名由后端做**（`core.romaji_kana.to_kana`）：前端不维护第二份
   *    映射表，这里只显示服务端回来的 `reading`。
   *
   * 必须挂在 `App.svelte` 根部：`Toolbar` 有 `backdrop-filter`，会给 `position: fixed`
   * 的后代另造一个包含块，模态会被夹进 48px 标题栏（Phase 1 实测过）。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import {
    closeLexiconCapture,
    lexicon,
    openLexiconCapture,
    rememberSelection,
    saveLexiconDraft,
    type LexiconDraft,
  } from '../../lib/lexicon.svelte';
  import { app, play } from '../../lib/store.svelte';

  let termEl = $state<HTMLInputElement | null>(null);

  const kindOptions: SegmentOption[] = [
    { value: 'mishearing', label: '错听', title: '模型听错了音（kingking → ギンギン）' },
    { value: 'chunk', label: '语块', title: '固定的句式或惯用说法（気持ちよくしてあげる）' },
    { value: 'term', label: '专名', title: '人名、作品名这类专有名词（一般走本片词表）' },
  ];

  /** 当前句是个什么（面板副标题里给出来，避免用户忘了自己停在哪儿）。 */
  const cueHint = $derived.by(() => {
    const cue = app.cues[play.selected];
    if (!cue) return '当前没有选中句';
    const text = cue.text.length > 28 ? `${cue.text.slice(0, 28)}…` : cue.text;
    return `第 ${play.selected + 1} 句「${text}」`;
  });

  function setKind(value: string) {
    lexicon.draft.kind = value as LexiconDraft['kind'];
  }

  /** 选中文本预填：用户在字幕正文里划了一段，打开面板时直接换成那段。 */
  function useSelection() {
    const el = termEl;
    if (!el) return;
    const picked = el.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0).trim();
    if (!picked) return;
    lexicon.draft.term = picked;
    rememberSelection(picked);
  }

  async function save(keepOpen: boolean) {
    const saved = await saveLexiconDraft(keepOpen);
    if (!saved) return;
    if (keepOpen) {
      // 「保存并继续」之后焦点必须回到「词条」——用户是连着录的，不该再点一次输入框
      await tick();
      termEl?.focus();
    }
  }
</script>

<ModalSheet
  bind:open={lexicon.captureOpen}
  title="收入个人词库"
  subtitle={`${cueHint} · 例句固定带当前句原文，作为这次收录的证据`}
  width={640}
  onclose={closeLexiconCapture}
>
  <div class="lx-form">
    <div class="lx-row">
      <span class="lx-label">词条</span>
      <div class="lx-field">
        <input
          bind:this={termEl}
          bind:value={lexicon.draft.term}
          placeholder="要收录的词或语块（如 ギンギン）"
          aria-label="词条"
          data-lx-term
          spellcheck="false"
          onmouseup={useSelection}
        />
      </div>
      <div class="lx-kinds">
        <SegmentedControl
          options={kindOptions}
          value={lexicon.draft.kind}
          size="sm"
          ariaLabel="卡片类型"
          onchange={setKind}
        />
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">假名</span>
      <div class="lx-field">
        <input
          bind:value={lexicon.draft.reading}
          placeholder="留空则由罗马音自动补（后端 romaji_kana）"
          aria-label="假名"
          data-lx-reading
          spellcheck="false"
        />
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">罗马音</span>
      <div class="lx-field">
        <input
          bind:value={lexicon.draft.romaji}
          placeholder="如 gingin / guchuguchu"
          aria-label="罗马音"
          data-lx-romaji
          spellcheck="false"
        />
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">释义</span>
      <div class="lx-field">
        <input
          bind:value={lexicon.draft.meaning}
          placeholder="中文释义（只在常规模式下进提示词）"
          aria-label="释义"
          data-lx-meaning
          spellcheck="false"
        />
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">错写</span>
      <div class="lx-field">
        <input
          bind:value={lexicon.draft.wrong}
          placeholder="逗号分隔，如 kingking, キンキン（速查与匹配都认）"
          aria-label="错写形态"
          data-lx-wrong
          spellcheck="false"
        />
      </div>
    </div>

    <div class="lx-row">
      <span class="lx-label">例句</span>
      <div class="lx-examples">
        <!-- 原文锁定：它是这次收录的证据，改了就不是「我当时听到的那句」了 -->
        <div class="lx-quote locked" data-lx-example-jp>
          <span class="lx-quote-tag">原文</span>
          <span class="lx-quote-text">{lexicon.draft.exampleJp || '（当前句为空）'}</span>
          <span class="lx-lock" title="例句原文锁定：它是这次收录的证据"><Icon name="lock" size={10} />锁定</span>
        </div>
        <div class="lx-quote">
          <span class="lx-quote-tag">译文</span>
          <input
            bind:value={lexicon.draft.exampleZh}
            placeholder="可改；没译文就留空"
            aria-label="例句译文"
            data-lx-example-zh
            spellcheck="false"
          />
        </div>
        <div class="lx-source">
          <span class="lx-source-label">出处</span>
          <input
            bind:value={lexicon.draft.source}
            placeholder="片名 + 时间码（不存绝对路径）"
            aria-label="例句出处"
            data-lx-source
            spellcheck="false"
          />
        </div>
      </div>
    </div>
  </div>

  {#snippet footer()}
    <div class="lx-foot">
      <span class="lx-foot-hint">词库跨片保存，不进 ⌘Z 历史</span>
      <MacButton variant="secondary" size="sm" onclick={closeLexiconCapture}>取消</MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        disabled={lexicon.saving}
        title="保存后保留当前句例句，清空其余字段，接着录同一句里的下一个词（⌘↵）"
        onclick={() => void save(true)}
        data-lx-save-next
      >
        保存并继续收录
      </MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={lexicon.saving}
        onclick={() => void save(false)}
        data-lx-save
      >
        {lexicon.saving ? '保存中…' : '保存'}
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
  .lx-row {
    display: grid;
    grid-template-columns: 52px minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
  }
  /* 输入槽：`--input-bg` + `--well-line` 描边，与全站 `.field` 同一套语义
     （近白 / 近炭的微调底色 + 聚焦时 accent 环），不新造颜色。 */
  .lx-field {
    min-width: 0;
    height: var(--ctl-h);
    display: flex;
    align-items: center;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
  }
  .lx-field:focus-within {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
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
  }
  /* 例句区铺在一层 `--well` 凹槽里：Light / Dark 下 `well < surface` 都成立，
     两张引用卡浮在凹槽上，景深方向在四套色板里一致（与 FillerCleanSheet 的命中
     列表同一条理由）。 */
  .lx-examples {
    grid-column: 2 / -1;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--well);
    min-width: 0;
  }
  .lx-quote {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 4px var(--sp-2);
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
  .lx-source-label {
    flex: 0 0 auto;
    font-size: 10.5px;
    color: var(--ink-3);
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
