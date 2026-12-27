<script lang="ts">
  /**
   * 词卡详情阅读器（2026-12-18 A+B 混合重构）：
   * - `mode="drawer"`：网格模式右侧滑出检查器（带关闭按钮）；
   * - `mode="pane"`：列表模式常驻宽敞右栏（无关闭按钮，更舒展的笔记区）。
   * 音频重构：主按钮走清晰 TTS，有切片时旁显次级「原声」按钮，两套播放器互斥。
   * 词族重构：移除三段 `<select>`，合并为轻量「相关词」胶囊栏 + 内联搜索绑定。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, InsetGroup, MacButton } from '../ui';
  import {
    lexicon,
    closeLexiconDrawer,
    saveCardFields,
    saveCardExamples,
    linkLexiconRelated,
    openLexiconDeriveFrom,
    speakCard,
    speakLexiconText,
    cardTtsTag,
    openLexiconEdit,
    openLexiconTagManager,
    undoLexicon,
  } from '../../lib/lexicon.svelte';
  import { autoRelatedForCard } from '../../lib/lexiconFamily';
  import LexiconTagPicker from './LexiconTagPicker.svelte';
  import { filmName } from '../../lib/filmName';
  import { playExampleClip, clipActive, stopLexiconClip } from '../../lib/lexiconAudio.svelte';
  import { api } from '../../lib/api';
  import { loadAnkiPrefs } from '../../lib/ankiPrefs';
  import { app, jumpToCue, setView, stopTts, toast, tts } from '../../lib/store.svelte';
  import type { LexiconCard, LexiconExample } from '../../lib/lexiconApi';

  let {
    card = null as LexiconCard | null,
    mode = 'drawer' as 'drawer' | 'pane',
  }: { card?: LexiconCard | null; mode?: 'drawer' | 'pane' } = $props();

  let meaning = $state('');
  let note = $state('');
  let tags = $state<string[]>([]);
  let examples = $state<LexiconExample[]>([]);
  let dirtyKey = $state('');
  let editingExample = $state(-1);
  let pushingAnki = $state(false);
  let relateOpen = $state(false);
  let relateQuery = $state('');
  let relateInputEl = $state<HTMLInputElement | null>(null);
  let noteEditId = $state('');
  let noteDraft = $state('');
  let noteInputEl = $state<HTMLInputElement | null>(null);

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
  const manualRelatedSet = $derived(new Set(card?.related_ids ?? []));
  const relatedCards = $derived(card ? autoRelatedForCard(card, allCards, 12) : []);
  const relateCandidates = $derived.by(() => {
    if (!card || !relateOpen) return [];
    const q = relateQuery.trim().toLowerCase();
    return allCards
      .filter((item) => {
        if (item.id === card.id || manualRelatedSet.has(item.id)) return false;
        if (!q) return true;
        return (
          item.term.toLowerCase().includes(q) ||
          (item.romaji ?? '').toLowerCase().includes(q) ||
          (item.meaning ?? '').toLowerCase().includes(q)
        );
      })
      .slice(0, 6);
  });
  const firstClipExample = $derived(
    (card?.examples ?? []).find((ex) => Boolean(ex.audio_clip)) ?? null,
  );
  const headClipKey = $derived(card ? `lex-drawer-head-${card.id}` : '');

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
    relateOpen = false;
    relateQuery = '';
    noteEditId = '';
    noteDraft = '';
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

  function playTtsCard() {
    if (!card) return;
    stopLexiconClip();
    void speakCard(card);
  }

  function playHeadClip() {
    if (!card || !firstClipExample) return;
    stopTts();
    void playExampleClip(headClipKey, firstClipExample);
  }

  function playExampleTts(index: number, jp: string) {
    stopLexiconClip();
    void speakLexiconText(jp, `lex-drawer-ex-${index}`);
  }

  function playExampleOriginal(index: number, example: LexiconExample) {
    if (!card) return;
    stopTts();
    void playExampleClip(`lex-drawer-ex-clip-${card.id}-${index}`, example);
  }

  async function openRelateSearch() {
    relateOpen = true;
    relateQuery = '';
    await tick();
    relateInputEl?.focus();
  }

  async function bindRelated(targetId: string) {
    if (!card || !targetId) return;
    await linkLexiconRelated(card.id, targetId);
    relateQuery = '';
    relateOpen = false;
  }

  async function startNoteEdit(targetId: string, currentNote: string) {
    noteEditId = targetId;
    noteDraft = currentNote;
    await tick();
    noteInputEl?.focus();
  }

  function cancelNoteEdit() {
    noteEditId = '';
    noteDraft = '';
  }

  async function commitNote() {
    if (!card || !noteEditId) return;
    const targetId = noteEditId;
    const draft = noteDraft.trim().slice(0, 80);
    noteEditId = '';
    noteDraft = '';
    await linkLexiconRelated(card.id, targetId, false, draft);
  }

  function ttsHint(): string {
    if (!card) return '';
    const tag = cardTtsTag(card.id);
    if (tts.loading && tts.tag === tag) return '正在生成…';
    if (tts.playing && tts.tag === tag) return '再点停止';
    return '清晰朗读';
  }

  function ttsOn(): boolean {
    return Boolean(card && tts.playing && tts.tag === cardTtsTag(card.id));
  }
</script>

{#if card}
  <aside class="drawer" class:pane={mode === 'pane'} data-lex-drawer data-lex-drawer-mode={mode}>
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
        <MacButton
          size="sm"
          variant={ttsOn() ? 'primary' : 'secondary'}
          class="tts-main-btn"
          title={ttsHint()}
          data-lex-drawer-tts
          onclick={playTtsCard}
        >
          <Icon name="speaker" size={12} />
          清晰朗读
        </MacButton>
        {#if firstClipExample}
          <MacButton
            size="sm"
            variant="ghost"
            active={clipActive(headClipKey)}
            title="播放原片原声切片"
            data-lex-drawer-clip
            onclick={playHeadClip}
          >
            <Icon name="wave" size={11} />
            原声
          </MacButton>
        {/if}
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
        {#if mode === 'drawer'}
          <IconButton label="关闭详情" onclick={closeLexiconDrawer}>
            <Icon name="close" size={12} />
          </IconButton>
        {/if}
      </div>
    </header>

    <div class="drawer-body">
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
            rows={mode === 'pane' ? 6 : 4}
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
          <p class="muted ex-empty">还没有例句。点下面「+ 添加例句」补一条。</p>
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
                    {#if examplePlayable(example)}
                      <button
                        type="button"
                        class="ex-src"
                        title="跳回核对台这一句试听"
                        onclick={() => jumpToExample(example)}
                      >
                        {example.source}
                      </button>
                    {:else}
                      <span class="ex-src-muted">{example.source}</span>
                    {/if}
                  {/if}
                  <span class="example-acts">
                    <IconButton
                      label="清晰朗读例句"
                      active={tts.playing && tts.tag === `lex-drawer-ex-${index}`}
                      onclick={() => playExampleTts(index, example.jp ?? '')}
                    >
                      <Icon name="speaker" size={10} />
                    </IconButton>
                    {#if example.audio_clip}
                      {@const exClipKey = `lex-drawer-ex-clip-${card.id}-${index}`}
                      <MacButton
                        size="sm"
                        variant="ghost"
                        active={clipActive(exClipKey)}
                        title="播放原片原声切片"
                        onclick={() => playExampleOriginal(index, example)}
                      >
                        <Icon name="wave" size={10} />
                        原声
                      </MacButton>
                    {/if}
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
        <div class="ex-foot">
          <MacButton size="sm" variant="ghost" onclick={addExample}>
            <Icon name="plus" size={11} />
            <span>添加例句</span>
          </MacButton>
        </div>
      </InsetGroup>

      <InsetGroup title="相关词">
        <div class="related-block" data-lex-related-block>
          {#if relatedCards.length}
            <div class="chip-row">
              {#each relatedCards as item (item.id)}
                {@const isManual = manualRelatedSet.has(item.id)}
                {@const relNote = isManual ? (card.relation_notes?.[item.id]?.trim() ?? '') : ''}
                <span class="chip-wrap" class:auto={!isManual}>
                  <button
                    type="button"
                    class="chip-jump"
                    title={relNote
                      ? `${item.term} · ${relNote}`
                      : item.meaning?.trim()
                        ? `${item.term} · ${item.meaning.trim()}`
                        : item.term}
                    onclick={() => {
                      noteEditId = '';
                      lexicon.drawerId = item.id;
                    }}
                  >
                    {item.term}{#if relNote}<span class="chip-note">· {relNote}</span>{/if}
                  </button>
                  {#if isManual}
                    <IconButton
                      class="chip-edit"
                      size="sm"
                      label="编辑关系说明"
                      hint={relNote ? '编辑关系说明' : '添加关系说明'}
                      onclick={(e: MouseEvent) => {
                        e.stopPropagation();
                        void startNoteEdit(item.id, relNote);
                      }}
                    >
                      <Icon name="edit" size={9} />
                    </IconButton>
                    <button
                      type="button"
                      class="chip-remove"
                      aria-label="解除关联「{item.term}」"
                      title="解除关联"
                      onclick={() => void linkLexiconRelated(card.id, item.id, true)}
                    >
                      <Icon name="close" size={9} />
                    </button>
                  {/if}
                </span>
              {/each}
            </div>
          {:else}
            <p class="muted">暂无相关词</p>
          {/if}

          {#if noteEditId}
            {@const targetCard = allCards.find((c) => c.id === noteEditId)}
            <div class="note-edit-row" data-lex-rel-note-editor>
              <span class="note-edit-target">{targetCard?.term ?? ''}</span>
              <input
                bind:this={noteInputEl}
                class="relate-input note-edit-input"
                maxlength="80"
                value={noteDraft}
                placeholder="自由填写关系说明（留空清空）"
                autocomplete="off"
                oninput={(e) => (noteDraft = e.currentTarget.value)}
                onkeydown={(e) => {
                  if (e.isComposing || e.keyCode === 229) return;
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    cancelNoteEdit();
                  } else if (e.key === 'Enter') {
                    e.preventDefault();
                    void commitNote();
                  }
                }}
              />
              <MacButton size="sm" variant="primary" onclick={() => void commitNote()}>保存</MacButton>
              <MacButton size="sm" variant="ghost" onclick={cancelNoteEdit}>取消</MacButton>
            </div>
          {/if}

          {#if !relateOpen}
            <div class="related-acts">
              <MacButton size="sm" variant="ghost" data-lex-derive-new onclick={() => openLexiconDeriveFrom(card)}>
                <Icon name="plus" size={11} />
                <span>引申新卡</span>
              </MacButton>
              <MacButton size="sm" variant="ghost" data-lex-relate-open onclick={() => void openRelateSearch()}>
                <Icon name="link" size={11} />
                <span>关联词条</span>
              </MacButton>
            </div>
          {:else}
            <div class="relate-search">
              <input
                bind:this={relateInputEl}
                class="relate-input"
                value={relateQuery}
                data-lex-relate-input
                placeholder="搜词条回车绑定"
                autocomplete="off"
                spellcheck="false"
                oninput={(e) => (relateQuery = e.currentTarget.value)}
                onkeydown={(e) => {
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    relateOpen = false;
                  } else if (e.key === 'Enter' && !e.isComposing && relateCandidates.length) {
                    e.preventDefault();
                    void bindRelated(relateCandidates[0].id);
                  }
                }}
              />
              {#if relateCandidates.length}
                <div class="relate-list">
                  {#each relateCandidates as option (option.id)}
                    <button
                      type="button"
                      class="relate-opt"
                      onclick={() => void bindRelated(option.id)}
                    >
                      <span class="relate-term">{option.term}</span>
                      {#if option.meaning}
                        <span class="relate-meaning">{option.meaning}</span>
                      {/if}
                    </button>
                  {/each}
                </div>
              {/if}
            </div>
          {/if}
        </div>
      </InsetGroup>
    </div>
  </aside>
{/if}

<style>
  .drawer {
    position: absolute;
    top: var(--sp-2);
    right: var(--sp-2);
    bottom: var(--sp-2);
    z-index: 15;
    width: min(390px, 36vw);
    min-width: 320px;
    display: flex;
    flex-direction: column;
    min-height: 0;
    border-radius: var(--rad-sheet);
    border: 1px solid var(--drawer-glass-border);
    background: var(--drawer-glass-bg);
    backdrop-filter: saturate(180%) blur(24px);
    -webkit-backdrop-filter: saturate(180%) blur(24px);
    box-shadow: var(--drawer-glass-shadow);
    overflow: hidden;
  }
  .drawer.pane {
    position: static;
    inset: auto;
    z-index: auto;
    flex: 1 1 0;
    min-width: 0;
    width: auto;
    border-radius: 0;
    border: 0;
    background: var(--bg-inspector);
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    box-shadow: none;
  }
  .drawer.pane .drawer-head {
    padding: var(--sp-4) var(--sp-4) var(--sp-2);
  }
  .drawer.pane .drawer-body {
    padding: 0 var(--sp-4) var(--sp-4);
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
  .ex-empty {
    padding: var(--sp-2) var(--sp-3) 0;
  }
  .ex-foot {
    padding: 0 var(--sp-3) var(--sp-2);
  }
  .ex-src-muted {
    font-size: var(--fs-label);
    color: var(--ink-3);
    text-align: left;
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
  .related-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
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
    color: var(--accent-text);
  }
  .chip-wrap.auto {
    background: transparent;
    border: 1px dashed var(--line);
    color: var(--ink-2);
  }
  .chip-jump {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px var(--sp-2);
    color: inherit;
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .chip-note {
    color: var(--ink-2);
    font-weight: 400;
    margin-inline-start: var(--sp-1);
  }
  .chip-wrap :global(.chip-edit) {
    color: inherit;
    opacity: 0.65;
  }
  .chip-wrap :global(.chip-edit:hover) {
    opacity: 1;
    color: var(--accent-text);
  }
  .chip-remove {
    appearance: none;
    border: 0;
    background: none;
    display: inline-flex;
    align-items: center;
    padding: 0 var(--sp-1) 0 0;
    color: inherit;
    opacity: 0.65;
    cursor: default;
  }
  .chip-remove:hover {
    opacity: 1;
    color: var(--danger);
  }
  .related-acts {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-1);
  }
  .note-edit-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .note-edit-target {
    font-size: var(--fs-label);
    color: var(--ink-2);
    max-width: 72px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .note-edit-input {
    flex: 1 1 auto;
    min-width: 0;
  }
  .relate-search {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .relate-input {
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .relate-input:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .relate-list {
    display: flex;
    flex-direction: column;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--surface);
    overflow: hidden;
  }
  .relate-opt {
    appearance: none;
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    text-align: left;
    cursor: default;
  }
  .relate-opt:hover {
    background: var(--hover);
  }
  .relate-term {
    font-weight: 500;
    flex: 0 0 auto;
  }
  .relate-meaning {
    color: var(--ink-3);
    font-size: var(--fs-label);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  @media (max-width: 1080px) {
    .drawer:not(.pane) {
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
    padding: var(--sp-2) var(--sp-3);
  }
</style>
