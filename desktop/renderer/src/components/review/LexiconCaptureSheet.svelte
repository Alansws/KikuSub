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
   *
   * 2026-12-13 三处用户报障的修法：
   * 1. **选区填入时灵时不灵**——旧实现的按钮在 `.lx-quote` 的 `onmouseup` 里，
   *    点按钮 → mousedown 清空浏览器选区 → mouseup 冒泡回来把 `picked` 置空 →
   *    click 时无事可做。现在选区监听挪到 `document` 的 `selectionchange`，只在
   *    「选区非空且落在原句段落内」时更新，点按钮绝不清空；按钮自己
   *    `onmousedown` 阻止默认行为，保住选区不闪灭。
   * 2. **快捷键写反**——旧代码 `save(!e.shiftKey && isCue)` 让 `⌘↵` 走了「保存并继续」。
   * 3. **例句错位**——例句不再读 `play.selected`，读弹窗自己记下的 `captureIndex`。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { CheckBox, IconButton, MacButton, ModalSheet } from '../ui';
  import {
    closeLexiconCapture,
    duplicateMessage,
    lexicon,
    mergeLexiconCards,
    onLexiconRomajiInput,
    onLexiconTermChange,
    openLexiconEdit,
    openLexiconTagManager,
    regenerateRomaji,
    saveLexiconDraft,
    addDraftExample,
    removeDraftExample,
    promoteDraftExample,
    selectDraftExample,
    syncActiveExample,
    toggleCueExample,
    setLexiconDraftParent,
    lexiconParentCandidates,
  } from '../../lib/lexicon.svelte';
  import { syncDuplicateMeaning } from '../../lib/lexiconDraft';
  import { clearDeriveLink, deriveLink } from '../../lib/lexiconDerive.svelte';
  import { app } from '../../lib/store.svelte';
  import { audioPref, clipActive, playExampleClip, setCaptureAudio } from '../../lib/lexiconAudio.svelte';
  import { extractBracketTags, stripBracketTags } from '../../lib/lexiconReview';
  import LexiconTagPicker from '../lexicon/LexiconTagPicker.svelte';

  let termEl = $state<HTMLInputElement | null>(null);
  /** 只绑原句**段落**本身：三击 / 拖过下沿不会把按钮文案也划进选区。 */
  let quoteEl = $state<HTMLParagraphElement | null>(null);
  /** 原句上划中的那段文字（松手后保留，点「选区填入」才真的写进去）。 */
  let picked = $state('');

  const mode = $derived(lexicon.mode);
  const isEdit = $derived(mode === 'edit');
  const isCue = $derived(mode === 'cue');
  const deriveSourceCard = $derived(
    deriveLink.sourceCardId
      ? (lexicon.cards.find((c) => c.id === deriveLink.sourceCardId) ?? null)
      : null,
  );
  const title = $derived(
    deriveSourceCard
      ? `从「${deriveSourceCard.term}」引申新卡`
      : isEdit
        ? '编辑词条'
        : isCue
          ? '收入个人词库'
          : '新建词条',
  );

  /** 弹窗自己记下的那一句（右键哪句就记哪句，绝不跟着播放头漂）。 */
  const captureIndex = $derived(lexicon.captureIndex);
  const captureCue = $derived(captureIndex >= 0 ? app.cues[captureIndex] : undefined);

  const subtitle = $derived.by(() => {
    if (isEdit) return '改完直接保存 · 同一条词条不会变成两条';
    if (!isCue) return '只有词条是必填的，其余可以以后补';
    const cue = captureCue;
    if (!cue) return '当前没有选中句 · 也可以自由录入';
    const text = cue.text.length > 24 ? `${cue.text.slice(0, 24)}…` : cue.text;
    return `第 ${captureIndex + 1} 句「${text}」`;
  });

  const cueText = $derived(isCue ? (captureCue?.text ?? '') : '');
  const useCueExample = $derived(lexicon.draft.exampleJp.trim().length > 0);
  const dupCard = $derived(
    lexicon.duplicate ? (lexicon.cards.find((item) => item.id === lexicon.duplicate?.id) ?? null) : null,
  );
  const exactDupWithMeaning = $derived(
    isCue && lexicon.duplicate?.kind === 'exact' && Boolean(dupCard?.meaning?.trim()),
  );
  const isEditTermConflict = $derived(isEdit && lexicon.duplicate?.kind === 'exact');
  const activeEx = $derived(lexicon.draft.examples[lexicon.draft.activeExampleIdx]);
  const activeExMeta = $derived(
    isEdit && lexicon.draft.examples.length
      ? `（#${lexicon.draft.activeExampleIdx + 1}${activeEx?.source ? ` · ${activeEx.source}` : ''}）`
      : '',
  );

  let seededMeaning = '';
  let lastDupKey = '';
  $effect(() => {
    if (!lexicon.captureOpen || !isCue) {
      seededMeaning = '';
      lastDupKey = '';
      return;
    }
    const dupId = exactDupWithMeaning ? (dupCard?.id ?? '') : '';
    const dupMeaning = exactDupWithMeaning ? String(dupCard?.meaning ?? '').trim() : '';
    const key = `${dupId}|${dupMeaning}`;
    if (key === lastDupKey) return;
    lastDupKey = key;
    const synced = syncDuplicateMeaning(lexicon.draft.meaning, seededMeaning, dupMeaning);
    seededMeaning = synced.seeded;
    if (synced.meaning !== lexicon.draft.meaning) {
      lexicon.draft.meaning = synced.meaning;
    }
  });

  /** 打开时把焦点放到词条（长度 80 已预填时全选，直接覆盖重打）。 */
  $effect(() => {
    if (!lexicon.captureOpen) return;
    void tick().then(() => {
      termEl?.focus();
      termEl?.select();
    });
  });

  function onTerm(value: string) {
    void onLexiconTermChange(value);
  }

  function onRomaji(value: string) {
    onLexiconRomajiInput(value);
  }

  /**
   * 选区变化：**只在真的落在原句段落内**才更新 `picked`。
   *
   * 用 `document` 的 `selectionchange` 而不是容器上的 `mouseup`：划到容器外松手
   * 也要能收到（旧实现那种情况按钮会一直是灰的）。而「点击按钮那一刻选区塌陷」
   * 不再把 `picked` 清空——点按钮就是要用上一次的选区，清掉等于自废功能。
   */
  function syncSelection() {
    const host = quoteEl;
    const sel = typeof window !== 'undefined' ? window.getSelection() : null;
    if (!host || !sel || sel.rangeCount === 0) return;
    const text = String(sel.toString() ?? '').trim();
    if (!text) return;
    const range = sel.getRangeAt(0);
    if (!host.contains(range.commonAncestorContainer)) return;
    picked = text.slice(0, 80);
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
    // 与页脚提示一致：`⌘↵` 保存，`⌘⇧↵` 保存并继续（旧实现把这两条写反了）。
    e.preventDefault();
    void save(e.shiftKey && isCue);
  }

  /** 「所属母卡（词族）」可搜索选择器：默认折叠为一行触发条，点击才展开搜索与候选。 */
  let parentQuery = $state('');
  let parentPickerOpen = $state(false);
  let parentSearchEl = $state<HTMLInputElement | null>(null);
  const parentCandidates = $derived.by(() => {
    const editingId = lexicon.editing?.id ?? '';
    const needle = parentQuery.trim().toLowerCase();
    return lexiconParentCandidates(editingId)
      .filter((card) => card.id !== lexicon.parentId)
      .filter(
        (card) =>
          !needle ||
          [card.term, card.romaji, card.meaning].some((field) =>
            String(field ?? '').toLowerCase().includes(needle),
          ),
      )
      .slice(0, 8);
  });
  const currentParent = $derived(
    lexicon.parentId ? lexicon.cards.find((card) => card.id === lexicon.parentId) ?? null : null,
  );

  /** 把释义里手写的「【拟态词】」一键转成正式标签（并从释义里去掉括号）。 */
  function adoptBracketTags() {
    const found = extractBracketTags(lexicon.draft.meaning);
    if (!found.length) return;
    lexicon.draft.tags = Array.from(new Set([...lexicon.draft.tags, ...found]));
    lexicon.draft.meaning = stripBracketTags(lexicon.draft.meaning);
  }

  /** 「查看旧卡」：关掉当前弹窗，直接打开命中的那张已有卡的编辑面板。 */
  function editDuplicate(hint: { id: string }) {
    const card = lexicon.cards.find((item) => item.id === hint.id);
    if (!card) return;
    closeLexiconCapture();
    openLexiconEdit(card);
  }

  async function mergeDuplicate(hint: { id: string }) {
    const dropId = lexicon.editing?.id ?? '';
    if (!dropId || !hint.id) return;
    const ok = await mergeLexiconCards(hint.id, dropId);
    if (ok) close();
  }

  function close() {
    parentPickerOpen = false;
    parentQuery = '';
    closeLexiconCapture();
  }

  async function openParentPicker() {
    parentPickerOpen = true;
    parentQuery = '';
    await tick();
    parentSearchEl?.focus();
  }

  function closeParentPicker() {
    parentPickerOpen = false;
    parentQuery = '';
  }

  function pickParent(id: string) {
    setLexiconDraftParent(id);
    closeParentPicker();
  }

  async function save(keepOpen: boolean) {
    const saved = await saveLexiconDraft(keepOpen);
    if (!saved) return;
    await tick();
    termEl?.focus();
    termEl?.select();
  }
</script>

<svelte:window onkeydown={onKeydown} onmouseup={syncSelection} />
<svelte:document onselectionchange={syncSelection} />

<ModalSheet
  bind:open={lexicon.captureOpen}
  {title}
  {subtitle}
  width={560}
  onclose={close}
>
  <div class="lx-sheet">
    {#if isCue}
      <div class="lx-quote">
        <p class="lx-quote-text" bind:this={quoteEl} role="textbox" tabindex="0" data-lex-quote>{cueText || '当前没有选中句'}</p>
        <div class="lx-quote-acts">
          <!-- `onmousedown` 阻止默认行为：否则按下按钮的瞬间浏览器就清空选区，
               随后 `click` 里的 `picked` 已经是空的（旧实现「时灵时不灵」的真因）。 -->
          <MacButton
            size="sm"
            variant="ghost"
            disabled={!picked}
            onmousedown={(e: MouseEvent) => e.preventDefault()}
            onclick={fillFromSelection}
          >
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

    {#if deriveSourceCard}
      <div class="lx-derive-bar" data-lex-derive-bar>
        <div class="lx-derive-head">
          <span class="lx-derive-src">
            引申自 <strong>{deriveSourceCard.term}</strong>
            {#if deriveSourceCard.meaning?.trim()}
              <span class="lx-derive-meaning">· {deriveSourceCard.meaning.trim()}</span>
            {/if}
          </span>
          <MacButton size="sm" variant="ghost" onclick={() => clearDeriveLink()}>
            取消引申
          </MacButton>
        </div>
        <input
          class="lx-input"
          maxlength="80"
          data-lex-derive-note
          placeholder={`自由填写与「${deriveSourceCard.term}」的关系（选填，可留空）`}
          autocomplete="off"
          bind:value={deriveLink.relationNote}
        />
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

      {#if lexicon.duplicate}
        {@const hint = lexicon.duplicate}
        <div class="lx-dup" class:near={hint.kind === 'near'}>
          <Icon name="info" size={11} />
          <span class="lx-dup-text">
            {#if isEditTermConflict}
              词库中已存在「{hint.term}」，不能直接重命名为重复词条
            {:else if hint.kind === 'near'}
              词库已有相似词「{hint.term}」{dupCard?.meaning?.trim() ? `（${dupCard.meaning.trim()}）` : ''}
            {:else}
              {duplicateMessage(hint, lexicon.draft.term)}
            {/if}
          </span>
          <div class="lx-dup-acts">
            {#if isEditTermConflict}
              <MacButton size="sm" variant="ghost" onclick={() => void mergeDuplicate(hint)}>
                合并到已有卡片
              </MacButton>
            {:else if hint.kind === 'exact'}
              <MacButton size="sm" variant="ghost" onclick={() => editDuplicate(hint)}>
                查看旧卡
              </MacButton>
            {:else}
              <label class="lx-dup-link">
                <CheckBox
                  checked={lexicon.pendingRelatedId === hint.id}
                  ariaLabel="保存后顺手关联"
                  onclick={() =>
                    (lexicon.pendingRelatedId = lexicon.pendingRelatedId === hint.id ? '' : hint.id)}
                />
                <span>保存后顺手关联</span>
              </label>
              <MacButton size="sm" variant="ghost" onclick={() => editDuplicate(hint)}>
                查看
              </MacButton>
            {/if}
          </div>
        </div>
      {/if}

      {#if lexicon.mode !== 'edit' && lexicon.duplicate?.kind === 'exact' && dupCard}
        <details class="lx-existing" open data-lex-existing-preview>
          <summary>
            已有旧释义 + 已有 {dupCard.examples?.length ?? 0} 条例句
          </summary>
          <p class="lx-existing-meaning">{dupCard.meaning?.trim() || '（旧卡还没有释义）'}</p>
          {#if dupCard.examples?.length}
            <div class="lx-existing-list">
              {#each dupCard.examples as example, index (index)}
                <div class="lx-existing-item">
                  <div class="lx-existing-head">
                    <span class="lx-ex-idx">#{index + 1}</span>
                    <span class="lx-existing-ex">{example.jp}</span>
                    {#if example.audio_clip}
                      {@const clipId = `lex-cap-existing-${dupCard.id}-${index}`}
                      <IconButton
                        label="播放原片原声"
                        size="sm"
                        active={clipActive(clipId)}
                        onclick={() => void playExampleClip(clipId, example)}
                      >
                        <Icon name={clipActive(clipId) ? 'stop' : 'speaker'} size={11} />
                      </IconButton>
                    {/if}
                  </div>
                  {#if example.zh}
                    <p class="lx-existing-zh">{example.zh}</p>
                  {/if}
                  {#if example.source}
                    <p class="lx-existing-src">{example.source}</p>
                  {/if}
                </div>
              {/each}
            </div>
          {/if}
        </details>
      {/if}

      <div class="lx-row">
        <label class="lx-field">
          <span class="lx-label">罗马音</span>
          <div class="lx-romaji">
            <input
              class="lx-input lx-mono"
              data-lex-romaji
              value={lexicon.draft.romaji}
              placeholder="自动生成，可改"
              autocomplete="off"
              spellcheck="false"
              oninput={(e) => onRomaji(e.currentTarget.value)}
            />
            <IconButton
              label="重新生成罗马音"
              hint="按当前词条重算"
              size="sm"
              class="lx-regen"
              onclick={() => void regenerateRomaji()}
            >
              <Icon name="refresh" size={11} />
            </IconButton>
          </div>
        </label>
        <label class="lx-field">
          <span class="lx-label">我的中文释义（选填）</span>
          <input
            class="lx-input"
            data-lex-meaning
            value={lexicon.draft.meaning}
            placeholder="输入中文释义（选填）"
            autocomplete="off"
            oninput={(e) => (lexicon.draft.meaning = e.currentTarget.value)}
          />
          {#if exactDupWithMeaning}
            {@const prevMeaning = String(dupCard?.meaning ?? '').trim()}
            {@const curMeaning = lexicon.draft.meaning.trim()}
            <span class="lx-meaning-hint">
              {#if !curMeaning}
                留空保存将保留原旧释义
              {:else if curMeaning === prevMeaning}
                已载入旧释义，可直接修改或用「；」追加义项
              {:else}
                保存后将更新旧释义（⌘Z 可撤回）
              {/if}
            </span>
          {/if}
        </label>
      </div>

      <div class="lx-field">
        <span class="lx-label">标签（选填）</span>
        <LexiconTagPicker
          selected={lexicon.draft.tags}
          placeholder="输入自定义标签回车，或点已有标签"
          onManageTags={openLexiconTagManager}
          onchange={(next) => (lexicon.draft.tags = next)}
        />
        {#if extractBracketTags(lexicon.draft.meaning).length}
          <p class="lx-tag-hint">
            释义里写着「{extractBracketTags(lexicon.draft.meaning).join('」「')}」——
            <button
              type="button"
              class="lx-tag-link"
              onclick={() => adoptBracketTags()}
            >
              一键转成标签
            </button>
          </p>
        {/if}
      </div>

    </div>

    {#if isEdit}
      <div class="lx-examples" data-lex-edit-examples>
        <div class="lx-examples-head">
          <span class="lx-label">
            例句（{lexicon.draft.examples.length}）{#if lexicon.draft.examples.length > 1}<span class="lx-examples-tip"> · 点选切换编辑</span>{/if}
          </span>
          <MacButton size="sm" variant="ghost" class="lx-add-ex" onclick={addDraftExample}>
            <Icon name="plus" size={11} />
            <span>添加例句</span>
          </MacButton>
        </div>

        {#if lexicon.draft.examples.length >= 1}
          <div class="lx-example-list">
            {#each lexicon.draft.examples as example, index (index)}
              <div
                class="lx-example-row"
                class:active={index === lexicon.draft.activeExampleIdx}
                role="button"
                tabindex="0"
                onclick={() => selectDraftExample(index)}
                onkeydown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    selectDraftExample(index);
                  }
                }}
              >
                <div class="lx-example-main">
                  <div class="lx-example-text">
                    <span class="lx-ex-idx">#{index + 1}</span>
                    {#if index === 0}<span class="lx-primary">主例句</span>{/if}
                    <span class="lx-example-jp">{example.jp || '（空例句）'}</span>
                  </div>
                  {#if example.zh || example.source}
                    <div class="lx-example-sub">
                      {#if example.zh}<span>{example.zh}</span>{/if}
                      {#if example.source}<span class="lx-example-src">{example.source}</span>{/if}
                    </div>
                  {/if}
                </div>
                <span class="lx-example-acts" onclick={(e) => e.stopPropagation()}>
                  {#if example.audio_clip}
                    {@const clipId = `lex-cap-edit-${lexicon.editing?.id ?? 'draft'}-${index}`}
                    <IconButton
                      label="播放原片原声"
                      size="sm"
                      active={clipActive(clipId)}
                      onclick={() => void playExampleClip(clipId, example)}
                    >
                      <Icon name={clipActive(clipId) ? 'stop' : 'speaker'} size={11} />
                    </IconButton>
                  {/if}
                  {#if index > 0}
                    <MacButton size="sm" variant="ghost" title="设为首条主例句" onclick={() => promoteDraftExample(index)}>设为主</MacButton>
                  {/if}
                  <MacButton size="sm" variant="ghost" class="lx-ex-del" title="删除这条例句" onclick={() => removeDraftExample(index)}>删除</MacButton>
                </span>
              </div>
            {/each}
          </div>

          <div class="lx-example-editor">
            <label class="lx-field">
              <span class="lx-label">例句原文{activeExMeta}</span>
              <textarea
                class="lx-input lx-area"
                rows="2"
                value={lexicon.draft.exampleJp}
                readonly={lexicon.exampleLocked}
                oninput={(e) => {
                  lexicon.draft.exampleJp = e.currentTarget.value;
                  if (lexicon.draft.examples.length > 0) syncActiveExample();
                }}
              ></textarea>
            </label>
            <label class="lx-field">
              <span class="lx-label">例句译文{activeExMeta || '（选填）'}</span>
              <textarea
                class="lx-input lx-area"
                rows="2"
                value={lexicon.draft.exampleZh}
                oninput={(e) => {
                  lexicon.draft.exampleZh = e.currentTarget.value;
                  if (lexicon.draft.examples.length > 0) syncActiveExample();
                }}
              ></textarea>
            </label>
          </div>
        {:else}
          <p class="lx-examples-empty">暂无例句，点右上角「+ 添加例句」补充</p>
        {/if}
      </div>
    {/if}

    <div class="lx-fold">
      <button
        type="button"
        class="lx-fold-toggle"
        aria-expanded={lexicon.examplesOpen}
        onclick={() => (lexicon.examplesOpen = !lexicon.examplesOpen)}
      >
        <Icon name={lexicon.examplesOpen ? 'chevron-down' : 'chevron-right'} size={10} />
        {isEdit ? '备注与关联词（可选）' : '附带例句与备注（可选）'}
        {#if !lexicon.examplesOpen}
          {#if isEdit && (lexicon.draft.note.trim() || currentParent)}
            <span class="lx-fold-hint">
              {lexicon.draft.note.trim() && currentParent
                ? '已填备注 · 已关联'
                : lexicon.draft.note.trim()
                  ? '已填备注'
                  : '已关联'}
            </span>
          {:else if !isEdit && useCueExample}
            <span class="lx-fold-hint">已带当前句</span>
          {/if}
        {/if}
      </button>

      {#if lexicon.examplesOpen}
        <div class="lx-fold-body">
          {#if !isEdit}
            {#if isCue}
              <label class="lx-check">
                <!-- `useCueExample` 是**派生值**（例句原文非空即为真），不是可翻的状态：
                     取消勾选 = 清空这三栏。勾回来没有可恢复的内容，所以不提供反向动作。 -->
                <CheckBox
                  checked={useCueExample}
                  ariaLabel="当前句已作为参考例句，点一下清空"
                  onclick={() => {
                    if (!useCueExample) return;
                    toggleCueExample(false);
                  }}
                />
                记下当前句作为参考例句
              </label>
            {/if}
            {#if isCue && app.media}
              <label class="lx-check" data-lex-capture-audio>
                <CheckBox
                  checked={audioPref.capture}
                  ariaLabel="保存本句原声切片"
                  onclick={() => setCaptureAudio(!audioPref.capture)}
                />
                保存本句原声切片（2–8 秒 Opus，仅本地）
              </label>
            {/if}
            <label class="lx-field">
              <span class="lx-label">例句原文{activeExMeta}</span>
              <textarea
                class="lx-input lx-area"
                rows="2"
                value={lexicon.draft.exampleJp}
                readonly={lexicon.exampleLocked}
                oninput={(e) => {
                  lexicon.draft.exampleJp = e.currentTarget.value;
                  if (lexicon.draft.examples.length > 0) syncActiveExample();
                }}
              ></textarea>
            </label>
            <label class="lx-field">
              <span class="lx-label">例句译文{activeExMeta || '（选填）'}</span>
              <textarea
                class="lx-input lx-area"
                rows="2"
                value={lexicon.draft.exampleZh}
                oninput={(e) => {
                  lexicon.draft.exampleZh = e.currentTarget.value;
                  if (lexicon.draft.examples.length > 0) syncActiveExample();
                }}
              ></textarea>
            </label>
          {/if}
          <label class="lx-field">
            <span class="lx-label">备注（选填）</span>
            <input
              class="lx-input"
              value={lexicon.draft.note}
              placeholder="读音的细微处、语境"
              oninput={(e) => (lexicon.draft.note = e.currentTarget.value)}
            />
          </label>
          <div class="lx-field lx-parent-field" data-lex-parent-field>
            <span class="lx-label">关联已有词（选填）</span>
            {#if currentParent}
              <div class="lx-parent-chip">
                <Icon name="corner-down-right" size={10} />
                <span class="lx-parent-term">{currentParent.term}</span>
                {#if currentParent.meaning}
                  <span class="lx-parent-meaning">{currentParent.meaning}</span>
                {/if}
                <button
                  type="button"
                  class="lx-parent-unbind"
                  title="解除关联"
                  data-lex-parent-clear
                  onclick={() => {
                    setLexiconDraftParent('');
                    closeParentPicker();
                  }}
                >
                  解绑
                </button>
              </div>
            {/if}
            {#if !parentPickerOpen}
              <button
                type="button"
                class="lx-parent-trigger"
                data-lex-parent-trigger
                aria-expanded="false"
                title="点击搜索并选择关联词"
                onclick={() => void openParentPicker()}
              >
                <span>{currentParent ? '更换关联词' : '选择关联词'}</span>
                <Icon name="chevron-down" size={10} />
              </button>
            {:else}
              <div class="lx-parent-picker">
                <input
                  bind:this={parentSearchEl}
                  class="lx-input"
                  value={parentQuery}
                  data-lex-parent-search
                  placeholder="搜索词条（留空则不关联）"
                  autocomplete="off"
                  oninput={(e) => (parentQuery = e.currentTarget.value)}
                  onkeydown={(e) => {
                    if (e.key === 'Escape') {
                      e.preventDefault();
                      closeParentPicker();
                    } else if (e.key === 'Enter' && !e.isComposing && parentCandidates.length) {
                      e.preventDefault();
                      pickParent(parentCandidates[0].id);
                    }
                  }}
                />
                <div class="lx-parent-list">
                  {#each parentCandidates as option (option.id)}
                    <button
                      type="button"
                      class="lx-parent-option"
                      data-lex-parent-option={option.id}
                      onclick={() => pickParent(option.id)}
                    >
                      <span class="lx-parent-term">{option.term}</span>
                      {#if option.meaning}
                        <span class="lx-parent-meaning">{option.meaning}</span>
                      {/if}
                    </button>
                  {/each}
                  {#if !parentCandidates.length}
                    <span class="lx-parent-empty">没有匹配的词条</span>
                  {/if}
                  <button type="button" class="lx-parent-option lx-parent-cancel" onclick={closeParentPicker}>
                    取消选择
                  </button>
                </div>
              </div>
            {/if}
          </div>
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
          variant={isCue ? 'ghost' : 'primary'}
          size="sm"
          data-lex-save
          disabled={!lexicon.draft.term.trim() || lexicon.saving || isEditTermConflict}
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
  .lx-existing {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
    font-size: var(--fs-sm);
  }
  .lx-existing summary {
    color: var(--accent-text);
    cursor: default;
  }
  .lx-existing-meaning {
    margin: var(--sp-2) 0 0;
    color: var(--ink);
  }
  .lx-existing-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    margin-top: var(--sp-2);
  }
  .lx-existing-item {
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--raise);
  }
  .lx-existing-head {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .lx-ex-idx {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    flex: none;
  }
  .lx-existing-ex {
    flex: 1 1 auto;
    min-width: 0;
    font-family: var(--font-cue);
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .lx-existing-zh {
    margin: 2px 0 0;
    font-size: var(--fs-label);
    color: var(--ink-2);
    overflow-wrap: anywhere;
  }
  .lx-existing-src {
    margin: 2px 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-examples {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
  }
  .lx-examples-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .lx-examples-tip {
    color: var(--ink-3);
    opacity: 0.85;
  }
  .lx-examples-head :global(.lx-add-ex) {
    flex: none;
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: var(--fs-label);
  }
  .lx-example-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    max-height: 156px;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .lx-examples-empty {
    margin: 0;
    padding: var(--sp-1) 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-example-editor {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .lx-example-row {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid transparent;
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .lx-example-row:hover {
    background: var(--raise);
    border-color: var(--line-2);
  }
  .lx-example-row.active {
    background: var(--accent-soft);
    border-color: var(--accent-line);
  }
  .lx-example-main {
    flex: 1 1 auto;
    min-width: 0;
  }
  .lx-example-text {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    font-size: var(--fs-sm);
    line-height: 1.45;
    color: var(--ink);
  }
  .lx-example-jp {
    flex: 1 1 auto;
    min-width: 0;
    font-family: var(--font-cue);
    overflow-wrap: anywhere;
  }
  .lx-example-sub {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1) var(--sp-2);
    margin-top: 3px;
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .lx-example-src {
    color: var(--ink-3);
  }
  .lx-meaning-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    line-height: 1.4;
  }
  .lx-primary {
    flex: none;
    white-space: nowrap;
    display: inline-flex;
    align-items: center;
    height: 16px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    border: 0.5px solid var(--accent-line);
    color: var(--accent-text);
    font-size: var(--fs-label);
    font-weight: 500;
    line-height: 1;
  }
  .lx-example-acts {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex: 0 0 auto;
  }
  .lx-example-acts :global(.lx-ex-del:hover:not(:disabled)) {
    color: var(--danger);
    background: var(--danger-soft);
  }

  .lx-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: 0;
  }

  .lx-quote {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
    border-left: 2px solid var(--rule);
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
    font-size: var(--fs-label);
    color: var(--accent-text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .lx-derive-bar {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    border: 0.5px solid var(--line-2);
  }
  .lx-derive-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-derive-src {
    font-size: var(--fs-label);
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .lx-derive-meaning {
    color: var(--ink-2);
  }

  /* 重词预警条：柔和横幅，不用警示红——「又遇见一次」是好事，不是错误。 */
  .lx-dup {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    border: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--ink-2);
  }
  .lx-dup.near {
    background: var(--warn-soft);
    border: 0.5px solid var(--line-2);
  }
  .lx-dup-text {
    flex: 1 1 auto;
    min-width: 0;
  }
  .lx-dup-acts {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .lx-dup-link {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-2);
    white-space: nowrap;
    cursor: default;
  }

  /* 所属母卡（词族）选择器。 */
  .lx-parent-field {
    position: relative;
  }
  .lx-parent-chip {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 4px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-sm);
    min-width: 0;
  }
  .lx-parent-term {
    font-family: var(--font-cue);
    font-weight: 600;
    white-space: nowrap;
  }
  .lx-parent-meaning {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .lx-parent-unbind {
    appearance: none;
    margin-left: auto;
    border: 0;
    padding: 0 var(--sp-1);
    background: transparent;
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
    flex: none;
  }
  .lx-parent-unbind:hover {
    text-decoration: underline;
  }
  .lx-parent-trigger {
    appearance: none;
    width: 100%;
    height: 30px;
    padding: 0 9px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink-2);
    font: inherit;
    font-size: 12.5px;
    cursor: default;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease);
  }
  .lx-parent-trigger:hover {
    background: var(--input-bg-hover);
    border-color: var(--accent-line);
    color: var(--ink);
  }
  .lx-parent-picker {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .lx-parent-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--surface);
    max-height: 132px;
    overflow: auto;
  }
  .lx-parent-cancel {
    color: var(--ink-3);
  }
  .lx-parent-option {
    appearance: none;
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-height: 26px;
    padding: 2px var(--sp-2);
    border: 0;
    border-radius: var(--rad-xs);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    text-align: left;
    cursor: default;
  }
  .lx-parent-option:hover {
    background: var(--fill);
  }
  .lx-parent-empty {
    padding: 2px var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-parent {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-parent-link {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    font: inherit;
    font-size: 11px;
    color: var(--accent-text);
    cursor: default;
    text-decoration: underline dotted;
  }

  /* 快捷标签胶囊：极轻，点一下加/去。 */
  .lx-tags {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .lx-tag {
    appearance: none;
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-pill);
    background: transparent;
    padding: 1px var(--sp-2);
    font: inherit;
    font-size: var(--fs-label);
    color: var(--ink-3);
    cursor: default;
  }
  .lx-tag:hover {
    background: var(--canvas);
    color: var(--ink-2);
  }
  .lx-tag.on {
    background: var(--accent-soft);
    border-color: transparent;
    color: var(--accent-text);
  }
  .lx-tag-hint {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-tag-link {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--accent-text);
    cursor: default;
    text-decoration: underline dotted;
  }

  .lx-fields {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  /* 罗马音框 + 「↻ 重新生成」：按钮贴在框右内侧，不额外占一行高度。 */
  .lx-romaji {
    position: relative;
    display: flex;
    align-items: center;
  }
  .lx-romaji .lx-input {
    padding-right: 28px;
  }
  .lx-romaji :global(.lx-regen) {
    position: absolute;
    right: 2px;
  }
  .lx-row {
    display: grid;
    /* 罗马音（含空格与长词）比释义更需要宽度。 */
    grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .lx-field {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lx-label {
    font-size: var(--fs-label);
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
    font-size: var(--fs-label);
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
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .lx-foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
