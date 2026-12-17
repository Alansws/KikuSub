/**
 * 收录/编辑弹窗的草稿与例句池纯逻辑（`node --test` 直接加载，不依赖 Svelte runes）。
 *
 * 2026-12-16 审计修复：
 * - `syncActiveExample` 允许清空日文（P2-2），不再早退导致旧例句复活；
 * - `addDraftExample` 先同步当前行再追加空白行并切换索引（P2-1）；
 * - `toggleCueExample` 同步维护 `exampleJp/Zh/source` 与 `examples[0]`（P1-4）。
 */

import type { LexiconCard, LexiconExample } from './api';
import type { LexiconMeaningMode } from './lexiconApi';

export interface LexiconDraft {
  term: string;
  romaji: string;
  meaning: string;
  exampleJp: string;
  exampleZh: string;
  source: string;
  note: string;
  tags: string[];
  examples: LexiconExample[];
  meaningMode: LexiconMeaningMode;
  activeExampleIdx: number;
}

export interface CueExampleMeta {
  jp: string;
  zh: string;
  source: string;
  cue_start?: number;
  cue_end?: number;
  seen_at?: number;
}

export function emptyDraft(): LexiconDraft {
  return {
    term: '',
    romaji: '',
    meaning: '',
    exampleJp: '',
    exampleZh: '',
    source: '',
    note: '',
    tags: [],
    examples: [],
    meaningMode: 'append',
    activeExampleIdx: 0,
  };
}

/** 把当前例句输入框无条件写回 `examples[activeExampleIdx]`（保留扩展时间戳字段）。 */
export function syncActiveExample(draft: LexiconDraft): void {
  const jp = draft.exampleJp.trim();
  const zh = draft.exampleZh.trim();
  const source = draft.source.trim();
  if (!draft.examples.length) {
    if (!jp) return;
    draft.examples = [{ jp, zh, source }];
    draft.activeExampleIdx = 0;
    return;
  }
  const idx = Math.max(0, Math.min(draft.activeExampleIdx, draft.examples.length - 1));
  draft.activeExampleIdx = idx;
  draft.examples[idx] = {
    ...draft.examples[idx],
    jp,
    zh,
    source,
  };
}

/** 新增一条空白例句：先保住当前正在编辑的行，再追加空白项并切过去。 */
export function addDraftExample(draft: LexiconDraft): void {
  if (draft.examples.length > 0 && draft.activeExampleIdx >= 0 && draft.activeExampleIdx < draft.examples.length) {
    syncActiveExample(draft);
  } else if (!draft.examples.length && draft.exampleJp.trim()) {
    draft.examples = [
      {
        jp: draft.exampleJp.trim(),
        zh: draft.exampleZh.trim(),
        source: draft.source.trim(),
      },
    ];
  }
  draft.examples = [...draft.examples, { jp: '', zh: '', source: '' }];
  draft.activeExampleIdx = draft.examples.length - 1;
  draft.exampleJp = '';
  draft.exampleZh = '';
  draft.source = '';
}

/** `cue` 模式勾选/取消勾选「记下当前句作为参考例句」，同步维护 `examples` 与输入框。 */
export function toggleCueExample(
  draft: LexiconDraft,
  checked: boolean,
  cueMeta?: CueExampleMeta,
): void {
  if (!checked) {
    draft.exampleJp = '';
    draft.exampleZh = '';
    draft.source = '';
    draft.examples = [];
    draft.activeExampleIdx = 0;
    return;
  }
  const jp = (cueMeta?.jp ?? '').slice(0, 240);
  const zh = (cueMeta?.zh ?? '').slice(0, 240);
  const source = cueMeta?.source ?? '';
  draft.exampleJp = jp;
  draft.exampleZh = zh;
  draft.source = source;
  draft.activeExampleIdx = 0;
  if (jp.trim()) {
    draft.examples = [
      {
        jp: jp.trim().slice(0, 240),
        zh: zh.trim().slice(0, 240),
        source: source.trim(),
        ...(cueMeta?.cue_start !== undefined ? { cue_start: cueMeta.cue_start } : {}),
        ...(cueMeta?.cue_end !== undefined ? { cue_end: cueMeta.cue_end } : {}),
        ...(cueMeta?.seen_at !== undefined ? { seen_at: cueMeta.seen_at } : {}),
      },
    ];
  } else {
    draft.examples = [];
  }
}

/** 把草稿变成接口要的卡片形状（空字段不传：服务端会保留旧值）。 */
export function draftToCard(
  draft: LexiconDraft,
  id = '',
  parentId = '',
): Partial<LexiconCard> {
  const card: Partial<LexiconCard> = { term: draft.term.trim() };
  if (id) card.id = id;
  if (draft.romaji.trim()) card.romaji = draft.romaji.trim();
  if (draft.meaning.trim()) card.meaning = draft.meaning.trim();
  if (draft.note.trim()) card.note = draft.note.trim();
  if (draft.tags.length) card.tags = [...draft.tags];
  if (parentId) card.parent_id = parentId;
  else if (id) card.parent_id = '';
  const rows = (draft.examples ?? []).filter((item) => String(item?.jp ?? '').trim());
  if (rows.length) {
    card.examples = rows.map((item) => ({
      ...item,
      jp: String(item.jp ?? '').trim().slice(0, 240),
      zh: String(item.zh ?? '').trim().slice(0, 240),
      source: String(item.source ?? '').trim(),
    }));
  } else if (draft.exampleJp.trim() && !draft.examples.length) {
    card.examples = [
      {
        jp: draft.exampleJp.trim().slice(0, 240),
        zh: draft.exampleZh.trim().slice(0, 240),
        source: draft.source.trim(),
      },
    ];
  } else if (id) {
    card.examples = [];
  }
  return card;
}

/** 重复词命中时同步预填旧释义，切到新词且未手改时自动清空防止串义。 */
export function syncDuplicateMeaning(
  draftMeaning: string,
  seededMeaning: string,
  nextExistingMeaning: string,
): { meaning: string; seeded: string } {
  const canOverwrite = !draftMeaning.trim() || draftMeaning === seededMeaning;
  if (!canOverwrite) {
    return { meaning: draftMeaning, seeded: seededMeaning };
  }
  return { meaning: nextExistingMeaning, seeded: nextExistingMeaning };
}

/** 根据最终输入与旧释义的差异，自动推导后端兼容的 `meaning_mode`。 */
export function resolveEncounterMeaning(
  draftMeaning: string,
  existingMeaning: string,
): { meaning?: string; meaning_mode: LexiconMeaningMode } {
  const next = draftMeaning.trim();
  const prev = existingMeaning.trim();
  if (!next || next === prev) {
    return { meaning_mode: 'keep' };
  }
  return { meaning: next, meaning_mode: 'replace' };
}
