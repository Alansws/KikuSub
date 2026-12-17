<script lang="ts">
  /**
   * 右侧词卡详情抽屉（P1-2）：--bg-inspector 基底 + --surface 分组卡（360–400px），
   * 五个区块：头部（词条 / 罗马音 / TTS / 掌握度）、释义与笔记、标签、
   * 完整遇见例句时间线（增改删 / 设主例句 / 朗读 / 跳回核对台）、词族与关联。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, InsetGroup, MacButton, SelectControl } from '../ui';
  import {
    lexicon,
    closeLexiconDrawer,
    saveCardFields,
    saveCardExamples,
    linkLexiconParent,
    linkLexiconRelated,
    speakCard,
    speakLexiconText,
    cardTtsTag,
    openLexiconEdit,
    captureDerivedFrom,
    openLexiconTagManager,
    undoLexicon,
  } from '../../lib/lexicon.svelte';
  import LexiconTagPicker from './LexiconTagPicker.svelte';
  import { filmName } from '../../lib/filmName';
  import { formatNextReviewLabel } from '../../lib/lexiconReview';
  import { playExampleClip, clipActive } from '../../lib/lexiconAudio.svelte';
  import { api } from '../../lib/api';
  import { loadAnkiPrefs } from '../../lib/ankiPrefs';
  import { app, jumpToCue, setView, toast, tts } from '../../lib/store.svelte';
  import type { LexiconCard, LexiconExample } from '../../lib/lexiconApi';

  let {
    card = null as LexiconCard | null,
  }: { card?: LexiconCard | null } = $props();

  let meaning = $state('');
  let note = $state('');
  let tags = $state<string[]>([]);
  let examples = $state<LexiconExample[]>([]);
  let dirtyKey = $state('');
  let parentPick = $state('');
  let relatedPick = $state('');
  let editingExample = $state(-1);
  let pushingAnki = $state(false);

  async function pushSingleToAnki() {
    if (!card || pushingAnki) return;
    pushingAnki = true;
    const prefs = loadAnkiPrefs();
    try {
      const res = await api.ankiPush({
        card_ids: [card.id],
        deck_name: prefs.deckName,
        model_name: prefs.modelName,
        allow_duplicate: prefs.allowDuplicate,
      });
      if ((res.added ?? 0) > 0) {
        toast(`已推送「${card.term}」到 Anki（${prefs.deckName}）`);
      } else if ((res.skipped ?? 0) > 0) {
        toast(`「${card.term}」已在 Anki 牌组中`, 'info');
      } else {
        toast(res.failed?.[0]?.error || '推送到 Anki 失败', 'warn');
      }
    } catch (err) {
      toast((err as Error).message || '无法连接本机 Anki', 'warn');
    } finally {
      pushingAnki = false;
    }
  }

  const currentSource = $derived((app.media?.name ?? '').replace(/\.[^.]+$/, ''));
  const allCards = $derived(lexicon.cards);
  const children = $derived(allCards.filter((item) => item.parent_id === card?.id));
  const parent = $derived(card?.parent_id ? allCards.find((item) => item.id === card.parent_id) : null);
  const related = $derived(
    (card?.related_ids ?? [])
      .map((id) => allCards.find((item) => item.id === id))
      .filter((item): item is LexiconCard => Boolean(item)),
  );
  const candidateParents = $derived(
    allCards.filter((item) => item.id !== card?.id && !(item.parent_id === card?.id)),
  );
  const candidateRelated = $derived(
    allCards.filter((item) => item.id !== card?.id && !(card?.related_ids ?? []).includes(item.id)),
  );

  const key = $derived(card ? `${card.id}|${card.updated_at}` : '');
  $effect(() => {
    if (!card) return;
    if (dirtyKey === key) return;
    dirtyKey = key;
    meaning = card.meaning ?? '';
    note = card.note ?? '';
    tags = [...(card.tags ?? [])];
    examples = (card.examples ?? []).map((item) => ({ ...item }));
    editingExample = -1;
  });

  async function saveContent() {
    if (!card) return;
    await saveCardFields(card, {
      meaning: meaning.trim(),
      note: note.trim(),
      tags,
    });
  }

  async function applyTags(next: string[]) {
    tags = next;
    if (card) await saveCardFields(card, { tags });
  }

  async function commitExamples() {
    if (!card) return;
    await saveCardExamples(card, examples.filter((item) => item.jp.trim()));
  }

  function addExample() {
    examples = [...examples, { jp: '', zh: '', source: '' }];
    editingExample = examples.length - 1;
  }

  async function removeExample(index: number) {
    examples = examples.filter((_, at) => at !== index);
    if (editingExample === index) editingExample = -1;
    await commitExamples();
  }

  async function promoteExample(index: number) {
    if (index <= 0) return;
    const rows = examples.slice();
    const [picked] = rows.splice(index, 1);
    rows.unshift(picked);
    examples = rows;
    await commitExamples();
  }

  async function updateExample(index: number, patch: Partial<LexiconExample>) {
    examples = examples.map((item, at) => (at === index ? { ...item, ...patch } : item));
  }

  function examplePlayable(example: LexiconExample): boolean {
    return Boolean(currentSource) && filmName(example.source) === filmName(currentSource);
  }

  function jumpToExample(example: LexiconExample) {
    if (!examplePlayable(example)) return;
    const cueStart = Number(example.cue_start ?? NaN);
    let at = -1;
    if (Number.isFinite(cueStart) && cueStart >= 0) {
      at = app.cues.findIndex((cue) => cue.start <= cueStart && cueStart < cue.end);
      if (at < 0) {
        at = app.cues.findIndex((cue) => Math.abs(cue.start - cueStart) < 0.75);
      }
    }
    if (at < 0) {
      const match = /(\d{1,2}):(\d{2}):(\d{2})\s*$/.exec(example.source ?? '');
      if (match) {
        const seconds = Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]);
        at = app.cues.findIndex((cue) => cue.start <= seconds && seconds < cue.end);
      }
    }
    if (at < 0) return;
    setView('review');
    jumpToCue(at);
  }

  async function changeParent() {
    if (!card || !parentPick) return;
    await linkLexiconParent(card.id, parentPick);
    parentPick = '';
  }

  async function addRelated() {
    if (!card || !relatedPick) return;
    await linkLexiconRelated(card.id, relatedPick);
    relatedPick = '';
  }

  function ttsHint(): string {
    if (!card) return '';
    const tag = cardTtsTag(card.id);
    if (tts.loading && tts.tag === tag) return '正在生成…';
    if (tts.playing && tts.tag === tag) return '再点停止';
    return '朗读词条';
  }

  function ttsOn(): boolean {
    return Boolean(card && tts.playing && tts.tag === cardTtsTag(card.id));
  }

  function masteredLabel(value: number): string {
    return ['未掌握', '初识', '熟悉', '熟练'][Math.max(0, Math.min(3, Number(value) || 0))] ?? '未掌握';
  }
</script>

{#if card}
  <aside class="drawer" data-lex-drawer>
    <header class="drawer-head">
      <div class="drawer-term">
        <h2>{card.term}</h2>
        <MacButton
          size="sm"
          variant="link"
          title="点击重算或手改罗马音"
          onclick={() => openLexiconEdit(card)}
        >
          <span class="mono">{card.romaji?.trim() || '—'}</span>
        </MacButton>
      </div>
      <div class="head-actions">
        <IconButton
          label="朗读词条"
          hint={ttsHint()}
          active={ttsOn()}
          onclick={() => void speakCard(card)}
        >
          <Icon name="speaker" size={12} />
        </IconButton>
        <MacButton
          size="sm"
          variant="ghost"
          disabled={pushingAnki}
          title="推送到本机 Anki"
          data-lex-drawer-anki
          onclick={() => void pushSingleToAnki()}
        >
          {pushingAnki ? '推送中' : '推 Anki'}
        </MacButton>
        <IconButton label="关闭详情" onclick={closeLexiconDrawer}>
          <Icon name="close" size={12} />
        </IconButton>
      </div>
    </header>

    <div class="drawer-body">
      <section class="mastery-row">
        <span class="mastery" title="掌握度 {card.mastery ?? 0}/3">
          {#each [0, 1, 2] as level}
            <i class:on={Number(card.mastery ?? 0) > level}></i>
          {/each}
        </span>
        <span class="muted">{masteredLabel(Number(card.mastery ?? 0))}</span>
        <span class="muted">
          下次复习：{formatNextReviewLabel(card.next_review_at)}
        </span>
        {#if (card.encounters ?? 1) >= 2}
          <span class="muted">遇见 {card.encounters} 次</span>
        {/if}
      </section>

      <InsetGroup title="释义与笔记">
        <div class="drawer-field">
          <span class="field-label">中文释义</span>
          <textarea
            class="field-area"
            rows="2"
            value={meaning}
            data-lex-drawer-meaning
            oninput={(e) => (meaning = e.currentTarget.value)}
            onblur={() => void saveContent()}
          ></textarea>
        </div>
        <div class="drawer-field">
          <span class="field-label">深度笔记</span>
          <textarea
            class="field-area"
            rows="4"
            value={note}
            data-lex-drawer-note
            oninput={(e) => (note = e.currentTarget.value)}
            onblur={() => void saveContent()}
          ></textarea>
        </div>
      </InsetGroup>

      <InsetGroup title="标签">
        <div class="drawer-tags">
          <LexiconTagPicker
            selected={tags}
            showInlineUndo={false}
            onManageTags={openLexiconTagManager}
            onchange={(next) => void applyTags(next)}
            onRemove={({ tag }) =>
              toast(`已移除标签「${tag}」`, 'info', {
                label: '撤回',
                run: () => void undoLexicon(),
              })}
          />
        </div>
      </InsetGroup>

      <InsetGroup title={`遇见例句（${examples.length}）`}>
        {#if !examples.length}
          <p class="muted">还没有例句。点下面「+ 添加例句」补一条。</p>
        {/if}
        <div class="examples">
          {#each examples as example, index (index)}
            <div class="example-row" data-lex-example-row>
              {#if editingExample === index}
                <textarea
                  class="field-area"
                  rows="2"
                  value={example.jp}
                  placeholder="日语原文"
                  oninput={(e) => void updateExample(index, { jp: e.currentTarget.value })}
                ></textarea>
                <input
                  value={example.zh}
                  placeholder="中文译文"
                  oninput={(e) => void updateExample(index, { zh: e.currentTarget.value })}
                />
                <input
                  value={example.source}
                  placeholder="出处：片名 00:12:34"
                  oninput={(e) => void updateExample(index, { source: e.currentTarget.value })}
                />
                <div class="example-acts">
                  {#if index > 0}
                    <MacButton size="sm" variant="ghost" title="设为首条主例句" onclick={() => void promoteExample(index)}>
                      设为主例句
                    </MacButton>
                  {/if}
                  <MacButton size="sm" variant="ghost" onclick={() => void removeExample(index)}>
                    删除
                  </MacButton>
                  <MacButton
                    size="sm"
                    variant="primary"
                    onclick={() => {
                      editingExample = -1;
                      void commitExamples();
                    }}
                  >
                    完成
                  </MacButton>
                </div>
              {:else}
                <p class="ex-jp">{example.jp}</p>
                {#if example.zh}<p class="ex-zh">{example.zh}</p>{/if}
                <div class="example-meta">
                  {#if example.source}
                    <button
                      type="button"
                      class="ex-src"
                      disabled={!examplePlayable(example)}
                      title={examplePlayable(example)
                        ? '跳回核对台这一句试听'
                        : '这条例句属于另一部片，只能在核对台打开它时跳转'}
                      onclick={() => jumpToExample(example)}
                    >
                      {example.source}
                    </button>
                  {/if}
                  <span class="example-acts">
                    <IconButton
                      label={example.audio_clip ? '播放原片原声' : '朗读这条例句'}
                      active={clipActive(`lex-drawer-ex-${index}`)}
                      onclick={() =>
                        void playExampleClip(`lex-drawer-ex-${index}`, example, () =>
                          speakLexiconText(example.jp ?? '', `lex-drawer-ex-${index}`),
                        )}
                    >
                      <Icon name="speaker" size={10} />
                    </IconButton>
                    {#if index > 0}
                      <IconButton label="设为首条主例句" onclick={() => void promoteExample(index)}>
                        <Icon name="star" size={10} />
                      </IconButton>
                    {/if}
                    <IconButton label="编辑例句" onclick={() => (editingExample = index)}>
                      <Icon name="pencil" size={10} />
                    </IconButton>
                    <IconButton label="删除例句" onclick={() => void removeExample(index)}>
                      <Icon name="trash" size={10} />
                    </IconButton>
                  </span>
                </div>
              {/if}
            </div>
          {/each}
        </div>
        <MacButton size="sm" variant="ghost" onclick={addExample}>
          + 添加例句
        </MacButton>
      </InsetGroup>

      <InsetGroup title="词族与关联">
        <div class="family-block">
          <span class="field-label">母卡</span>
          {#if parent}
            <div class="chip-row">
              <MacButton size="sm" variant="ghost" onclick={() => (lexicon.drawerId = parent.id)}>
                {parent.term}
              </MacButton>
              <MacButton size="sm" variant="ghost" onclick={() => void linkLexiconParent(card.id, '')}>
                解绑
              </MacButton>
            </div>
          {:else}
            <p class="muted">暂无母卡</p>
          {/if}
          <div class="pick-row">
            <SelectControl
              size="sm"
              value={parentPick}
              ariaLabel="选择母卡"
              onchange={(e) => (parentPick = e.currentTarget.value)}
            >
              <option value="">选择母卡</option>
              {#each candidateParents as option (option.id)}
                <option value={option.id}>{option.term}</option>
              {/each}
            </SelectControl>
            <MacButton size="sm" disabled={!parentPick} onclick={() => void changeParent()}>
              {parent ? '更换' : '设为母卡'}
            </MacButton>
          </div>
        </div>

        <div class="family-block">
          <span class="field-label">衍生词（{children.length}）</span>
          {#if children.length}
            <div class="chip-row">
              {#each children as child (child.id)}
                <MacButton size="sm" variant="ghost" onclick={() => (lexicon.drawerId = child.id)}>
                  {child.term}
                </MacButton>
              {/each}
            </div>
          {:else}
            <p class="muted">还没有衍生词</p>
          {/if}
          <MacButton size="sm" variant="ghost" onclick={() => captureDerivedFrom(card)}>
            + 添衍生
          </MacButton>
        </div>

        <div class="family-block">
          <span class="field-label">横向关联</span>
          {#if related.length}
            <div class="chip-row">
              {#each related as item (item.id)}
                <span class="chip-wrap">
                  <MacButton size="sm" variant="ghost" onclick={() => (lexicon.drawerId = item.id)}>
                    {item.term}
                  </MacButton>
                  <IconButton
                    label="移除与「{item.term}」的关联"
                    hint="移除关联"
                    small
                    onclick={() => void linkLexiconRelated(card.id, item.id, true)}
                  >
                    <Icon name="close" size={9} />
                  </IconButton>
                </span>
              {/each}
            </div>
          {:else}
            <p class="muted">暂无关联词</p>
          {/if}
          <div class="pick-row">
            <SelectControl
              size="sm"
              value={relatedPick}
              ariaLabel="搜索添加关联词"
              onchange={(e) => (relatedPick = e.currentTarget.value)}
            >
              <option value="">搜索添加关联词</option>
              {#each candidateRelated as option (option.id)}
                <option value={option.id}>{option.term}</option>
              {/each}
            </SelectControl>
            <MacButton size="sm" disabled={!relatedPick} onclick={() => void addRelated()}>
              添加关联
            </MacButton>
          </div>
        </div>
      </InsetGroup>
    </div>
  </aside>
{/if}

<style>
  .drawer {
    flex: 0 0 auto;
    width: min(380px, 34vw);
    min-width: 320px;
    display: flex;
    flex-direction: column;
    min-height: 0;
    /* 抽屉是检查器列，不是浮在页面上的第二张卡：去掉圆角与卡片阴影，只留左发丝线。 */
    border-left: 0.5px solid var(--line);
    background: var(--bg-inspector);
    overflow: hidden;
  }
  .drawer-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-3) var(--sp-2);
  }
  .drawer-term {
    min-width: 0;
  }
  .drawer-term h2 {
    margin: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-role, 22px);
    font-weight: 650;
    line-height: 1.25;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .romaji-btn {
    appearance: none;
    display: block;
    margin-top: var(--sp-1);
    padding: 0;
    border: 0;
    background: none;
    font: inherit;
    font-size: var(--fs-mono);
    color: var(--ink-3);
    text-align: left;
    cursor: default;
  }
  .romaji-btn:hover {
    color: var(--accent-text);
  }
  .head-actions {
    display: inline-flex;
    gap: 2px;
    flex: 0 0 auto;
  }
  .drawer-body {
    flex: 1;
    min-height: 0;
    overflow: auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: 0 var(--sp-3) var(--sp-3);
  }
  .drawer-body > :global(*) {
    flex-shrink: 0;
  }
  .mastery-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .mastery {
    display: inline-flex;
    gap: 3px;
  }
  .mastery i {
    width: 6px;
    height: 6px;
    border-radius: var(--rad-pill);
    background: var(--line);
  }
  .mastery i.on {
    background: var(--accent);
  }
  .muted {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .drawer-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3);
  }
  .drawer-field + .drawer-field {
    border-top: 0.5px solid var(--separator-soft);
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
    line-height: 1.5;
    resize: vertical;
    outline: none;
    min-height: 46px;
    flex: 0 0 auto;
  }
  .field-area:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .tag-row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3) 0;
  }
  .tag {
    appearance: none;
    border: 0;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .tag.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .quick-tags .tag {
    background: transparent;
    border: 0.5px dashed var(--line);
  }
  .tag-add {
    padding: var(--sp-2) var(--sp-3) var(--sp-3);
  }
  .tag-add input {
    width: 100%;
    box-sizing: border-box;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .examples {
    display: flex;
    flex-direction: column;
    gap: 0;
    padding: var(--sp-1) var(--sp-3);
  }
  /* 例句行不再套灰底小卡：白卡内只留发丝线分隔，避免「白卡套白卡再套灰框」。 */
  .example-row {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) 0;
  }
  .example-row + .example-row {
    border-top: 0.5px solid var(--separator-soft);
  }
  .example-row input {
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .ex-jp {
    margin: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    color: var(--ink);
    line-height: 1.5;
  }
  .ex-zh {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .example-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .ex-src {
    appearance: none;
    border: 0;
    padding: 0;
    background: none;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--accent-text);
    cursor: default;
    text-align: left;
  }
  .ex-src:disabled {
    color: var(--ink-3);
    cursor: default;
  }
  .example-acts {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    margin-left: auto;
  }
  .drawer-body > :global(.ui-group:last-child) {
    margin-bottom: var(--sp-2);
  }
  .family-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3);
  }
  .family-block + .family-block {
    border-top: 0.5px solid var(--separator-soft);
  }
  .chip-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-1);
  }
  .chip-wrap {
    display: inline-flex;
    align-items: center;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
  }
  .chip {
    appearance: none;
    border: 0;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .chip-wrap .chip {
    background: transparent;
    color: var(--accent-text);
  }
  .chip-remove {
    appearance: none;
    border: 0;
    background: none;
    padding: 0 var(--sp-1) 0 0;
    color: var(--accent-text);
    font: inherit;
    cursor: default;
  }
  .pick-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  @media (max-width: 1080px) {
    .drawer {
      position: absolute;
      top: var(--sp-3);
      right: var(--sp-3);
      bottom: var(--sp-3);
      width: min(360px, calc(100% - var(--sp-6)));
      z-index: 15;
      box-shadow: var(--shadow-pop);
    }
  }
  .drawer-tags {
    padding: var(--sp-1) 0;
  }
</style>
