<script lang="ts">
  /**
   * 全幅沉浸式 SRS 复习台（P3-2）：开场速览条（范围 / 题型 / 配额 / 语音）+
   * 翻面展开式语境闪卡 + 4 档带间隔预览评分 + 本轮错题回流 + E 原地修词 + Z 撤回 + 战报。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl, type SegmentOption } from '../ui';
  import {
    lexicon,
    speakLexiconText,
    speakCard,
    cardTtsTag,
    dueCardCount,
  } from '../../lib/lexicon.svelte';
  import {
    reviewStage,
    reviewCurrentCard,
    loadReviewQueue,
    flipReview,
    gradeReview,
    undoReviewGrade,
    openReviewInlineEdit,
    saveReviewInlineEdit,
    closeReviewInlineEdit,
    retryWrongCards,
    dueForecast,
    reviewProgressLabel,
    closeReviewStage,
    type ReviewQuestionType,
    type ReviewScope,
  } from '../../lib/lexiconReviewStore.svelte';
  import { highlightTermParts, clozeParts, resolveQuestionType } from '../../lib/lexiconQuestion';
  import { filmName } from '../../lib/filmName';
  import { playExampleClip, clipActive } from '../../lib/lexiconAudio.svelte';
  import { app, tts } from '../../lib/store.svelte';

  const scopeOptions: SegmentOption[] = [
    { value: 'due', label: '今日到期', title: '按 next_review_at 到期' },
    { value: 'repeated', label: '高频 ×2', title: '遇见 ≥2 次的词' },
    { value: 'unmastered', label: '待掌握', title: '掌握度 < 3' },
    { value: 'all', label: '全部', title: '不限到期' },
  ];
  const typeOptions: SegmentOption[] = [
    { value: 'recognize', label: '认读', title: '日 → 中' },
    { value: 'recall', label: '回忆', title: '中 → 日' },
    { value: 'listening', label: '听音', title: '听音辨词' },
    { value: 'cloze', label: '挖空', title: '例句挖空' },
  ];
  const limitOptions: SegmentOption[] = [
    { value: '10', label: '10' },
    { value: '20', label: '20' },
    { value: '30', label: '30' },
    { value: '50', label: '50' },
    { value: '0', label: '全部' },
  ];

  let editing = $state(false);
  let meaningDraft = $state('');
  let settingsOpen = $state(false);

  const card = $derived(reviewCurrentCard());
  const scopeLabel = $derived(
    scopeOptions.find((option) => option.value === reviewStage.scope)?.label ?? '今日到期',
  );
  const typeLabel = $derived(
    typeOptions.find((option) => option.value === reviewStage.questionType)?.label ?? '认读',
  );
  const limitLabel = $derived(
    reviewStage.limit ? `${reviewStage.limit} 张` : '全部',
  );
  const type = $derived(
    card
      ? resolveQuestionType(reviewStage.questionType as ReviewQuestionType, card, true)
      : 'recognize',
  );
  const due = $derived(dueCardCount());
  const forecast = $derived(dueForecast());
  const firstExample = $derived(card?.examples?.[0] ?? null);
  const clozeExample = $derived(
    card
      ? (card.examples ?? []).find((example) =>
          highlightTermParts(example.jp ?? '', card.term ?? '').some((part) => part.hit),
        ) ?? card.examples?.[0] ?? null
      : null,
  );
  const preview = $derived(
    card
      ? reviewStage.previews[card.id] ?? { 1: '本轮重测', 2: '1 天', 3: '3 天', 4: '4 天' }
      : { 1: '本轮重测', 2: '1 天', 3: '3 天', 4: '4 天' },
  );

  function setScope(value: string) {
    reviewStage.scope = value as ReviewScope;
    void loadReviewQueue();
  }

  function setLimit(value: string) {
    reviewStage.limit = Number(value) || 0;
    void loadReviewQueue();
  }

  function exampleParts(jp: string) {
    return highlightTermParts(jp, card?.term ?? '');
  }

  function speakExample(example: { jp?: string; audio_clip?: string }, tag: string) {
    void playExampleClip(tag, example, () => speakLexiconText(example.jp ?? '', tag));
  }

  function examplePlayable(source: string): boolean {
    const current = (app.media?.name ?? '').replace(/\.[^.]+$/, '');
    return Boolean(current) && filmName(source) === filmName(current);
  }

  function speakListeningCard() {
    if (!card) return;
    if (firstExample?.audio_clip) {
      void playExampleClip('lex-listen', firstExample, () => speakCard(card));
    } else {
      void speakCard(card);
    }
  }

  let lastSpokenKey = '';
  $effect(() => {
    if (!reviewStage.open || reviewStage.finished || reviewStage.flipped || !card) return;
    if (type !== 'listening' || !reviewStage.autoSpeak) return;
    const key = `${card.id}:${reviewStage.index}`;
    if (lastSpokenKey === key) return;
    lastSpokenKey = key;
    speakListeningCard();
  });

  function onKey(e: KeyboardEvent) {
    if (!reviewStage.open) return;
    const target = e.target as HTMLElement | null;
    if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
    if (editing) return;
    if (e.key === ' ' || e.key === 'Spacebar') {
      e.preventDefault();
      flipReview();
      return;
    }
    if (reviewStage.finished) return;
    if (e.key === 'z' || e.key === 'Z') {
      e.preventDefault();
      void undoReviewGrade();
      return;
    }
    if (e.key === 'r' && !e.shiftKey) {
      e.preventDefault();
      if (type === 'listening') speakListeningCard();
      else if (card) void speakCard(card);
      return;
    }
    if (e.key === 'R' && e.shiftKey) {
      e.preventDefault();
      if (firstExample) speakExample(firstExample, 'lex-ex-first');
      return;
    }
    if (!reviewStage.flipped) return;
    if (e.key === '1' || e.key === '2' || e.key === '3' || e.key === '4') {
      e.preventDefault();
      void gradeReview(Number(e.key) as 1 | 2 | 3 | 4);
      return;
    }
    if (e.key === 'e' || e.key === 'E') {
      e.preventDefault();
      editing = true;
      meaningDraft = card?.meaning ?? '';
      void openReviewInlineEdit();
    }
  }
</script>

<svelte:window onkeydown={onKey} />

{#if reviewStage.open}
  <section class="stage" data-lex-review-stage>
    <header class="stage-head">
      <div class="head-title">
        <h2>沉浸复习</h2>
        <span class="muted">{reviewStage.finished ? '本轮完成' : reviewProgressLabel()}</span>
        {#if reviewStage.wrongIds.length && reviewStage.finished}
          <span class="warn-change">错词 {reviewStage.wrongIds.length}</span>
        {/if}
        {#if !reviewStage.finished}
          <span class="config-summary" data-lex-review-summary>{scopeLabel} · {typeLabel} · {limitLabel}</span>
        {/if}
      </div>
      <div class="head-actions">
        {#if !reviewStage.finished}
          <PopoverControl
            bind:open={settingsOpen}
            align="right"
            width={420}
            ariaLabel="复习设置"
            panelClass="review-config-pop"
          >
            {#snippet trigger({ open: isOpen, toggle })}
              <MacButton
                size="sm"
                variant="secondary"
                active={isOpen}
                ariaExpanded={isOpen}
                ariaHaspopup="dialog"
                data-lex-review-settings-trigger
                title="范围 / 题型 / 配额 / 罗马音与自动朗读"
                onclick={toggle}
              >
                <Icon name="sliders" size={11} />
                设置
                <Icon name="chevron-down" size={10} />
              </MacButton>
            {/snippet}
            {#snippet children()}
              <div class="review-config" data-lex-review-settings>
                <div class="rc-row">
                  <span class="rc-k">范围</span>
                  <SegmentedControl options={scopeOptions} value={reviewStage.scope} size="sm" ariaLabel="复习范围" onchange={setScope} />
                </div>
                <div class="rc-row">
                  <span class="rc-k">题型</span>
                  <SegmentedControl
                    options={typeOptions}
                    value={reviewStage.questionType}
                    size="sm"
                    ariaLabel="复习题型"
                    onchange={(value) => (reviewStage.questionType = value as ReviewQuestionType)}
                  />
                </div>
                <div class="rc-row">
                  <span class="rc-k">配额</span>
                  <SegmentedControl
                    options={limitOptions}
                    value={String(reviewStage.limit)}
                    size="sm"
                    ariaLabel="每日上限"
                    onchange={setLimit}
                  />
                </div>
                <div class="rc-toggles">
                  <MacButton
                    size="sm"
                    variant="ghost"
                    active={reviewStage.showRomaji}
                    ariaPressed={reviewStage.showRomaji}
                    onclick={() => (reviewStage.showRomaji = !reviewStage.showRomaji)}
                  >
                    罗马音
                  </MacButton>
                  <MacButton
                    size="sm"
                    variant="ghost"
                    active={reviewStage.autoSpeak}
                    ariaPressed={reviewStage.autoSpeak}
                    onclick={() => (reviewStage.autoSpeak = !reviewStage.autoSpeak)}
                  >
                    自动朗读
                  </MacButton>
                  <span class="muted">今日到期 {due} 张</span>
                </div>
              </div>
            {/snippet}
          </PopoverControl>
        {/if}
        {#if reviewStage.undoStack.length && !reviewStage.finished}
          <MacButton size="sm" variant="ghost" title="Z 撤回上一张评分" onclick={() => void undoReviewGrade()}>
            <Icon name="undo" size={11} /> 撤回
          </MacButton>
        {/if}
        <MacButton size="sm" variant="ghost" title="退出复习回到词库" onclick={closeReviewStage}>
          结束
        </MacButton>
      </div>
    </header>

    {#if reviewStage.finished}
      <div class="report" data-lex-review-report>
        <div class="report-grid">
          <div class="metric">
            <span class="metric-value">{reviewStage.answered}</span>
            <span class="metric-label">本轮完成</span>
          </div>
          <div class="metric">
            <span class="metric-value">
              {reviewStage.answered ? Math.round((reviewStage.firstPass / reviewStage.answered) * 100) : 0}%
            </span>
            <span class="metric-label">一次通过率</span>
          </div>
          <div class="metric">
            <span class="metric-value">{reviewStage.wrongIds.length}</span>
            <span class="metric-label">错题</span>
          </div>
        </div>

        <div class="dist" aria-label="各档分布">
          {#each [1, 2, 3, 4] as level}
            {@const grade = level as 1 | 2 | 3 | 4}
            <div class="dist-row">
              <span class="dist-label">{grade} · {['没记住', '模糊', '记住了', '秒懂'][grade - 1]}</span>
              <span class="dist-bar">
                <i style:width={`${reviewStage.answered ? (reviewStage.distribution[grade] / reviewStage.answered) * 100 : 0}%`}></i>
              </span>
              <span class="dist-count mono">{reviewStage.distribution[grade]}</span>
            </div>
          {/each}
        </div>

        {#if reviewStage.wrongIds.length}
          <div class="wrong-list">
            <h3>错题清单（{reviewStage.wrongIds.length}）</h3>
            <div class="wrong-pills">
              {#each reviewStage.wrongIds as id (id)}
                {@const row = lexicon.cards.find((item) => item.id === id)}
                {#if row}
                  <MacButton size="sm" variant="ghost" onclick={() => (lexicon.drawerId = row.id)}>
                    {row.term}
                  </MacButton>
                {/if}
              {/each}
            </div>
          </div>
        {/if}

        <div class="report-actions">
          {#if reviewStage.wrongIds.length}
            <MacButton variant="primary" onclick={() => void retryWrongCards()}>
              只重刷这 {reviewStage.wrongIds.length} 个错词
            </MacButton>
          {/if}
          <MacButton variant="ghost" onclick={() => void loadReviewQueue()}>
            再来一轮
          </MacButton>
          <span class="muted">明日到期预报：{forecast.tomorrow} 张（24h 内共 {forecast.count} 张）</span>
        </div>
      </div>
    {:else}
      {#if reviewStage.loading}
        <div class="stage-empty">正在构建今日队列…</div>
      {:else if !card}
        <div class="stage-empty">
          这个范围里没有到期的词条。
          <MacButton size="sm" onclick={() => void loadReviewQueue()}>重新扫描</MacButton>
        </div>
      {:else}
        <article class="flashcard" data-lex-flash>
          {#if !reviewStage.flipped}
            <div class="front">
              {#if type === 'cloze'}
                <div class="cloze-line">
                  {#if clozeExample}
                    {#each clozeParts(clozeExample.jp ?? '', card.term ?? '') as part, index (index)}
                      <span class:blank={part.hit}>{part.text}</span>
                    {/each}
                  {:else}
                    <span class="term-text">{card.term}</span>
                  {/if}
                </div>
                {#if reviewStage.showRomaji && card.romaji}
                  <span class="romaji mono">{card.romaji}</span>
                {/if}
              {:else if type === 'recall'}
                <span class="meaning-front">{card.meaning?.trim() || '（这张还没写释义）'}</span>
                {#if firstExample}
                  <p class="hint-example">
                    {#each clozeParts(firstExample.jp ?? '', card.term ?? '') as part, index (index)}
                      <span class:blank={part.hit}>{part.text}</span>
                    {/each}
                  </p>
                {/if}
              {:else if type === 'listening'}
                <div class="listen-wave" aria-hidden="true">
                  {#each Array(9) as _, i (i)}
                    <i style:height={`${12 + ((i * 7) % 26)}px`}></i>
                  {/each}
                </div>
                <MacButton size="sm" onclick={speakListeningCard}>
                  <Icon name="speaker" size={14} /> 重听（R）
                </MacButton>
                <p class="hint-only">只凭发音回忆这个词的写法与意思</p>
              {:else}
                <span class="term-text">{card.term}</span>
                {#if reviewStage.showRomaji && card.romaji}
                  <span class="romaji mono">{card.romaji}</span>
                {/if}
                {#if firstExample?.jp}
                  <p class="hint-example">{firstExample.jp}</p>
                {/if}
              {/if}
            </div>
          {:else}
            <div class="reveal">
              <div class="answer-head">
                <h3 class="term-text">{card.term}</h3>
                {#if reviewStage.showRomaji && card.romaji}
                  <span class="romaji mono">{card.romaji}</span>
                {/if}
              </div>
              <p class="answer-meaning">{card.meaning?.trim() || '（这张还没写释义）'}</p>
              {#if card.note?.trim()}
                <p class="answer-note">{card.note}</p>
              {/if}
              {#if card.examples?.length}
                <div class="answer-examples">
                  {#each card.examples as example, index (index)}
                    <div class="answer-example">
                      <p class="ex-jp">
                        {#each exampleParts(example.jp ?? '') as part, partIndex (partIndex)}
                          <span class:target={part.hit}>{part.text}</span>
                        {/each}
                      </p>
                      {#if example.zh}<p class="ex-zh">{example.zh}</p>{/if}
                      <div class="ex-foot">
                        {#if example.source}<span class="ex-source mono">{example.source}</span>{/if}
                        <span class="ex-acts">
                          <MacButton
                            size="sm"
                            variant="ghost"
                            active={clipActive(`lex-ex-${index}`)}
                            title={example.audio_clip ? '播放原片原声' : '朗读这条例句'}
                            onclick={() => speakExample(example, `lex-ex-${index}`)}
                          >
                            <Icon name="speaker" size={10} /> {example.audio_clip ? '原声' : '朗读'}
                          </MacButton>
                        </span>
                      </div>
                    </div>
                  {/each}
                </div>
              {/if}
              {#if card.tags?.length}
                <div class="answer-tags">
                  {#each card.tags as tag, tagIndex (tagIndex)}<span class="tag-pill">{tag}</span>{/each}
                </div>
              {/if}
            </div>
          {/if}

          <div class="card-actions">
            {#if !reviewStage.flipped}
              <MacButton variant="primary" size="lg" data-lex-flash-flip onclick={() => flipReview()}>
                看答案 <kbd>Space</kbd>
              </MacButton>
            {:else}
              <div class="grades" role="group" aria-label="4 档评分">
                {#each [1, 2, 3, 4] as level}
                  {@const grade = level as 1 | 2 | 3 | 4}
                  <button
                    type="button"
                    class="grade grade-{grade}"
                    data-lex-grade={grade}
                    disabled={reviewStage.busy}
                    onclick={() => void gradeReview(grade)}
                  >
                    <span class="grade-num">{grade}</span>
                    <span class="grade-label">{['没记住', '模糊', '记住了', '秒懂'][grade - 1]}</span>
                    <span class="grade-interval mono">{preview[grade]}</span>
                  </button>
                {/each}
              </div>
            {/if}
          </div>
        </article>

        {#if editing}
          <div class="inline-edit" data-lex-review-inline-edit>
            <span class="field-label">原地修词 · {card.term}</span>
            <textarea
              class="field-area"
              rows="2"
              value={meaningDraft}
              placeholder="中文释义"
              oninput={(e) => (meaningDraft = e.currentTarget.value)}
            ></textarea>
            <div class="inline-actions">
              <MacButton size="sm" variant="ghost" onclick={() => { editing = false; closeReviewInlineEdit(); }}>
                取消
              </MacButton>
              <MacButton
                size="sm"
                variant="primary"
                onclick={() => {
                  reviewStage.editMeaning = meaningDraft;
                  editing = false;
                  void saveReviewInlineEdit();
                }}
              >
                保存并继续
              </MacButton>
            </div>
          </div>
        {/if}

        <footer class="stage-foot">
          <span class="muted">Space 翻面 · 1–4 评分 · Z 撤回 · E 修词 · R 重听</span>
          <span class="muted">队列 {reviewStage.order.length} 张 · 已答 {reviewStage.answered}</span>
        </footer>
      {/if}
    {/if}
  </section>
{/if}

<style>
  .stage {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border-radius: var(--rad-panel);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: auto;
  }
  .stage-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .head-title {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .head-title h2 {
    margin: 0;
    font-size: var(--fs-heading);
    font-weight: 650;
    color: var(--ink);
  }
  .head-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .muted {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .warn-change {
    font-size: var(--fs-label);
    color: var(--danger);
  }
    .config-summary {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .review-config {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-1);
  }
  .rc-row {
    display: grid;
    grid-template-columns: 40px minmax(0, 1fr);
    align-items: center;
    gap: var(--sp-2);
  }
  .rc-row :global(.ui-seg) {
    width: 100%;
  }
  .rc-row :global(.ui-seg-item) {
    flex: 1 1 0;
    min-width: 0;
  }
  .rc-k {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .rc-toggles {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .rc-toggles .muted {
    margin-left: auto;
  }
  .stage-empty {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-3);
    color: var(--ink-3);
    font-size: var(--fs-ui);
    min-height: 200px;
  }
  .flashcard {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-4);
    border-radius: var(--rad-card);
    background: var(--canvas);
    box-shadow: var(--shadow-card);
    overflow: auto;
  }
  .front {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-3);
    text-align: center;
    padding: var(--sp-4) 0;
  }
  .term-text {
    font-family: var(--font-cue);
    font-size: var(--fs-hero);
    font-weight: 650;
    line-height: 1.3;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .romaji {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .meaning-front {
    font-size: var(--fs-heading);
    color: var(--ink);
    line-height: 1.5;
  }
  .hint-example {
    margin: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    color: var(--ink-3);
    line-height: 1.5;
    max-width: 560px;
  }
  .hint-only {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .cloze-line {
    font-family: var(--font-cue);
    font-size: var(--fs-display);
    line-height: 1.6;
    color: var(--ink);
    text-align: left;
    max-width: 640px;
  }
  .blank {
    display: inline-block;
    min-width: 76px;
    color: var(--accent-text);
    border-bottom: 2px solid var(--accent-ring-color);
    letter-spacing: 0.06em;
  }
  .listen-wave {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    height: 38px;
  }
  .listen-wave i {
    width: 3px;
    border-radius: var(--rad-pill);
    background: var(--accent);
  }
  .replay {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-control);
    padding: var(--sp-2) var(--sp-3);
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: default;
  }
  .reveal {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .answer-head {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .answer-head .term-text {
    font-size: var(--fs-display);
  }
  .answer-meaning {
    margin: 0;
    font-size: var(--fs-heading);
    color: var(--ink);
    line-height: 1.5;
  }
  .answer-note {
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    white-space: pre-wrap;
    line-height: 1.55;
  }
  .answer-examples {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .answer-example {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .ex-jp {
    margin: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    line-height: 1.65;
    color: var(--ink);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .ex-jp .target {
    color: var(--accent-text);
    font-weight: 650;
    background: var(--accent-soft);
    border-radius: var(--rad-xs);
    padding: 0 1px;
  }
  .ex-zh {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .ex-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }
  .ex-source {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .ex-acts {
    display: inline-flex;
    gap: var(--sp-1);
    margin-left: auto;
  }
  .ex-btn {
    appearance: none;
    border: 0;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .ex-btn:disabled {
    color: var(--ink-3);
    opacity: 0.6;
  }
  .answer-tags {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .tag-pill {
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .card-actions {
    display: flex;
    justify-content: center;
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--separator-soft);
  }
  .card-actions kbd {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    opacity: 0.7;
    margin-left: var(--sp-1);
  }
    /* 4E：放大 4 档评分按钮并按「红 / 橙 / 绿 / 蓝」语义着色。 */
  .grades {
    display: grid;
    grid-template-columns: repeat(4, minmax(132px, 1fr));
    gap: var(--sp-3);
    width: 100%;
    max-width: 820px;
  }
  .grade {
    appearance: none;
    --g: var(--accent-text);
    --g-soft: var(--accent-soft);
    border: 1px solid color-mix(in srgb, var(--g) 30%, transparent);
    border-radius: var(--rad-card);
    background: var(--g-soft);
    padding: var(--sp-3) var(--sp-3);
    min-height: 78px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    font: inherit;
    color: var(--ink);
    cursor: default;
    transition: border-color var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .grade-1 {
    --g: var(--danger);
    --g-soft: var(--danger-soft);
  }
  .grade-2 {
    --g: var(--warn);
    --g-soft: var(--warn-soft);
  }
  .grade-3 {
    --g: var(--success);
    --g-soft: var(--success-soft);
  }
  .grade-4 {
    --g: var(--accent-text);
    --g-soft: var(--accent-soft);
  }
  .grade:hover:not(:disabled) {
    border-color: var(--g);
    background: color-mix(in srgb, var(--g-soft) 72%, var(--surface));
  }
  .grade:active:not(:disabled) {
    transform: translateY(0.5px);
  }
  .grade:disabled {
    opacity: 0.55;
  }
  .grade-num {
    font-size: 20px;
    line-height: 22px;
    font-weight: 700;
    color: var(--g);
    font-variant-numeric: tabular-nums;
  }
  .grade-label {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .grade-interval {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .inline-edit {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--well);
  }
  .field-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .field-area {
    width: 100%;
    box-sizing: border-box;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-ui);
    resize: vertical;
    outline: none;
  }
  .inline-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
  }
  .stage-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .report {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
    padding: var(--sp-4);
    border-radius: var(--rad-card);
    background: var(--canvas);
  }
  .report-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-3);
  }
  .metric {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--surface);
  }
  .metric-value {
    font-size: var(--fs-hero);
    font-weight: 650;
    color: var(--ink);
  }
  .metric-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .dist {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .dist-row {
    display: grid;
    grid-template-columns: 120px 1fr 32px;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .dist-bar {
    height: 8px;
    border-radius: var(--rad-pill);
    background: var(--well);
    overflow: hidden;
  }
  .dist-bar i {
    display: block;
    height: 100%;
    border-radius: var(--rad-pill);
    background: var(--accent);
  }
  .wrong-list h3 {
    margin: 0 0 var(--sp-2);
    font-size: var(--fs-ui);
    color: var(--ink);
  }
  .wrong-pills {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .wrong-pill {
    appearance: none;
    border: 0;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--danger-soft);
    color: var(--danger);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: default;
  }
  .report-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  @media (max-width: 900px) {
    .grades {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
</style>
