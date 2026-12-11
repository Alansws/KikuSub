/**
 * 个人词库的前端状态与动作（2026-12-11 极简重构）。
 *
 * 与上一版（2026-12-09「错写 / 语块 / 专名」四段式）相比，这一版把内核边界收窄成
 * **一张词汇卡**：日语词条 + 自动罗马音 + 我的中文释义，例句与备注降到折叠附注。
 * `reading` / `wrong_forms` / `preferred_zh` / `kind` 在磁盘与接口里仍被兼容读取
 * （老数据一条不丢），但不再出现在主流程与表单里。
 *
 * 三条硬约束（执行方案 §2）：
 *
 * - 搜索口径只有后端一份（`POST /api/lexicon/search`），前端不重算排序与命中；
 * - **导出只落文件**：响应里没有词条，拿到路径后只 toast；
 * - 收录面板预填的是「最近一次非空选区的快照」——打开面板那一刻焦点已经跑到按钮上，
 *   现场读 `selectionStart` 永远是空串，所以由 `CuePane` 提前存一份（5 分钟有效）。
 *
 * 罗马音自动生成走后端 `POST /api/lexicon/romaji`（macOS 系统分词器，带汉字也能出）：
 * 纯假名的快路径先在本地算（零延迟），汉字词条 150ms 防抖后再问服务端；用户手动改过
 * 的字段永不被自动值覆盖（`romajiTouched`）。
 *
 * 为什么所有状态都在这里而不是组件里：`store.svelte.ts` 与 `ReviewView.svelte`
 * 有行数预算（红线 11），这一层一行都不加它们。
 */

import { api, type LexiconCard, type LexiconPayload } from './api';
import { isKanaOnly, kanaToRomaji } from './lexiconKana';
import { app, play, toast, translationAt } from './store.svelte';

/** 选区快照的有效期：5 分钟（执行方案 §2.4）。 */
export const SELECTION_TTL_MS = 5 * 60 * 1000;

/** 收录面板 / 编辑弹窗的字段（2026-12-11 起只有这些）。 */
export interface LexiconDraft {
  term: string;
  romaji: string;
  meaning: string;
  exampleJp: string;
  exampleZh: string;
  source: string;
  note: string;
}

export type LexiconMode = 'cue' | 'new' | 'edit';

/** 页内筛选：全部 / 待补释义 / 最近 7 天（执行方案 §3.2 的三个胶囊）。 */
export type LexiconFilter = 'all' | 'incomplete' | 'recent';
/** 排序口径：与后端 `core.lexicon.SEARCH_SORTS` 一致。 */
export type LexiconSort = 'updated_desc' | 'created_desc' | 'romaji_asc' | 'missing_meaning_first';
/** 展示模式：卡片网格 / 紧凑列表。 */
export type LexiconViewMode = 'grid' | 'list';
/** 背诵遮罩：正常 / 遮中文 / 遮日语。 */
export type LexiconMask = 'off' | 'meaning' | 'term';

function emptyDraft(): LexiconDraft {
  return {
    term: '',
    romaji: '',
    meaning: '',
    exampleJp: '',
    exampleZh: '',
    source: '',
    note: '',
  };
}

interface LexiconState {
  /** 全量卡片（≤5000，服务端不分页）。 */
  cards: LexiconCard[];
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  /** 收录 / 编辑面板。 */
  captureOpen: boolean;
  draft: LexiconDraft;
  mode: LexiconMode;
  editing: LexiconCard | null;
  /** 例句原文是否锁定（`cue` 模式锁成当前句）。 */
  exampleLocked: boolean;
  /** 自动补罗马音时用户是否手改过（改过就不再覆盖）。 */
  romajiTouched: boolean;
  /** 折叠区「例句与备注」是否展开。 */
  examplesOpen: boolean;
  /** 批量导入弹窗。 */
  importOpen: boolean;
  /** 速查浮层。 */
  lookupOpen: boolean;
  lookupQuery: string;
  lookupItems: LexiconCard[];
  lookupTotal: number;
  lookupBusy: boolean;
  /** 位置限制。 */
  maxCards: number;
  sensitive: boolean;
  exporting: boolean;
  /** 页内筛选 / 搜索 / 排序。 */
  filter: LexiconFilter;
  sort: LexiconSort;
  query: string;
  /** 来源影片筛选（空串 = 全部）。 */
  source: string;
  hits: string[] | null;
  searching: boolean;
  /** 首次进入页面后是否已经拉过全量（用于「不闪空态」）。 */
  ready: boolean;
}

export const lexicon = $state<LexiconState>({
  cards: [],
  loaded: false,
  loading: false,
  saving: false,
  captureOpen: false,
  draft: emptyDraft(),
  mode: 'cue',
  editing: null,
  exampleLocked: false,
  romajiTouched: false,
  examplesOpen: false,
  importOpen: false,
  lookupOpen: false,
  lookupQuery: '',
  lookupItems: [],
  lookupTotal: 0,
  lookupBusy: false,
  maxCards: 5000,
  sensitive: false,
  exporting: false,
  filter: 'all',
  sort: 'updated_desc',
  query: '',
  source: '',
  hits: null,
  searching: false,
  ready: false,
});

/* ---------------------------------------------------------------- 选区快照 */

/** 最近一次非空选区（`{text, at}`）；不进 `$state`，它不该触发渲染。 */
const selection: { text: string; at: number } = { text: '', at: 0 };

export function rememberSelection(text: string, now = Date.now()) {
  const value = String(text || '').trim();
  selection.text = value;
  selection.at = value ? now : 0;
}

export function recentSelection(now = Date.now()): string {
  if (!selection.text) return '';
  if (now - selection.at > SELECTION_TTL_MS) return '';
  return selection.text;
}

export function clearRecentSelection() {
  selection.text = '';
  selection.at = 0;
}

/* ---------------------------------------------------------------- 读取 */

/** 全量卡片（首次调用时拉一次；`force=true` 强制刷新）。 */
export async function loadLexicon(force = false): Promise<LexiconPayload | null> {
  if (lexicon.loaded && !force) {
    lexicon.ready = true;
    return null;
  }
  lexicon.loading = true;
  try {
    const data = await api.lexicon();
    lexicon.cards = Array.isArray(data.cards) ? data.cards : [];
    lexicon.maxCards = Number(data.limits?.max_cards ?? 5000);
    lexicon.sensitive = Boolean(data.sensitive);
    lexicon.loaded = true;
    lexicon.ready = true;
    return data;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    lexicon.loading = false;
  }
}

/** 例句出处：`{片名} {起始时间码}`（不存绝对路径——跨片迁移会失效）。 */
export function exampleSource(index = play.selected): string {
  const cue = app.cues[index];
  const name = app.media?.name ?? '';
  const stem = name.replace(/\.[^.]+$/, '');
  if (!cue) return stem;
  const total = Math.max(0, cue.start);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = Math.floor(total % 60);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${stem} ${pad(h)}:${pad(m)}:${pad(s)}`;
}

/** 整句预填进「词条」的上限：超过就不是「一个词」，而是「一句要拆的台词」。 */
export const WHOLE_CUE_TERM_LIMIT = 8;

/** 打开收录面板：预填当前句与「最近一次选区」。 */
export function openLexiconCapture(opts: { term?: string; index?: number } = {}) {
  const index = opts.index ?? play.selected;
  const cue = app.cues[index];
  const picked = (opts.term ?? recentSelection()).trim();
  const draft = emptyDraft();
  const whole = (cue?.text ?? '').trim();
  draft.term = (picked || (whole.length <= WHOLE_CUE_TERM_LIMIT ? whole : '')).slice(0, 80);
  draft.exampleJp = (cue?.text || '').slice(0, 240);
  draft.exampleZh = translationAt(index).slice(0, 240);
  draft.source = exampleSource(index);
  lexicon.draft = draft;
  lexicon.mode = 'cue';
  lexicon.editing = null;
  lexicon.exampleLocked = Boolean(cue);
  lexicon.romajiTouched = false;
  lexicon.examplesOpen = false;
  lexicon.captureOpen = true;
}

/** 「+ 新建词条」：不绑字幕，只有词条必填。 */
export function openLexiconNew() {
  lexicon.draft = emptyDraft();
  lexicon.mode = 'new';
  lexicon.editing = null;
  lexicon.exampleLocked = false;
  lexicon.romajiTouched = false;
  lexicon.examplesOpen = false;
  lexicon.captureOpen = true;
}

/** 从一张已有卡打开编辑弹窗（大页面 / 速查浮层共用）。 */
export function openLexiconEdit(card: LexiconCard | null | undefined) {
  if (!card?.id) return;
  const first = card.examples?.[0];
  lexicon.draft = {
    ...emptyDraft(),
    term: card.term ?? '',
    romaji: card.romaji ?? '',
    meaning: card.meaning ?? '',
    exampleJp: first?.jp ?? '',
    exampleZh: first?.zh ?? '',
    source: first?.source ?? '',
    note: card.note ?? '',
  };
  lexicon.mode = 'edit';
  lexicon.editing = card;
  lexicon.exampleLocked = false;
  lexicon.romajiTouched = Boolean(card.romaji);
  lexicon.examplesOpen = Boolean(first?.jp || card.note);
  lexicon.captureOpen = true;
}

/** 「保存并继续收录下一词」：保留例句与出处，清空其余字段。 */
export function prepareNextCapture() {
  const keep = lexicon.draft;
  lexicon.draft = {
    ...emptyDraft(),
    exampleJp: keep.exampleJp,
    exampleZh: keep.exampleZh,
    source: keep.source,
  };
  lexicon.romajiTouched = false;
}

export function closeLexiconCapture() {
  lexicon.captureOpen = false;
  lexicon.editing = null;
  lexicon.exampleLocked = false;
}

/* ---------------------------------------------------------------- 罗马音 */

/**
 * 本地即时补全：纯假名立刻出罗马音；带汉字先留空，等 150ms 防抖后的服务端结果。
 * 只补「空着且用户没改过」的字段。
 */
export function autofillFromTerm(): boolean {
  const draft = lexicon.draft;
  if (lexicon.romajiTouched || draft.romaji.trim()) return false;
  const term = draft.term.trim();
  // 纯假名在本地一步转完（零延迟）；带汉字的交给防抖后的服务端（requestRomaji）。
  if (!isKanaOnly(term)) return false;
  const romaji = kanaToRomaji(term);
  if (!romaji) return false;
  draft.romaji = romaji;
  return true;
}

/** 手改罗马音：之后的自动补全不再覆盖它。 */
export function markRomajiTouched(): void {
  lexicon.romajiTouched = true;
}

let romajiSeq = 0;

/**
 * 服务端补全（带汉字）：150ms 防抖由调用方做，这里只按序号丢弃过期回包。
 * `target` 默认给收录面板；空格则用本地表兜底，绝不把「算不出来」写进字段。
 */
export async function requestRomaji(term: string): Promise<string | null> {
  const value = String(term || '').trim();
  const seq = ++romajiSeq;
  const draft = lexicon.draft;
  if (!value || draft.romaji.trim() || lexicon.romajiTouched) return null;
  // 纯假名不必问服务端：本地表就是唯一实现，少一次往返。
  if (isKanaOnly(value)) {
    const local = kanaToRomaji(value.normalize('NFKC'));
    if (local) {
      draft.romaji = local;
      return local;
    }
  }
  try {
    const data = await api.lexiconRomaji(value);
    if (seq !== romajiSeq) return null;
    if (draft.term.trim() !== value || draft.romaji.trim() || lexicon.romajiTouched) return null;
    if (data.romaji) {
      draft.romaji = data.romaji;
      return data.romaji;
    }
    return null;
  } catch {
    // 读音补全是锦上添花：服务端出错就安静地留空，不打断录入。
    return null;
  }
}



/* ---------------------------------------------------------------- 保存 */

/**
 * 把草稿变成接口要的卡片形状（空字段不传：服务端会保留旧值）。
 * `id` 必须带上，否则改词条文字会新建一张卡。
 */
export function draftToCard(draft: LexiconDraft, id = ''): Partial<LexiconCard> {
  const card: Partial<LexiconCard> = { term: draft.term.trim() };
  if (id) card.id = id;
  if (draft.romaji.trim()) card.romaji = draft.romaji.trim();
  if (draft.meaning.trim()) card.meaning = draft.meaning.trim();
  if (draft.note.trim()) card.note = draft.note.trim();
  if (draft.exampleJp.trim()) {
    card.examples = [
      {
        jp: draft.exampleJp.trim().slice(0, 240),
        zh: draft.exampleZh.trim().slice(0, 240),
        source: draft.source.trim(),
      },
    ];
  } else if (id) {
    // 编辑模式清空例句 = 明确要删掉它（不传字段会被后端当成「没提这件事」而保留）。
    card.examples = [];
  }
  return card;
}

/** 保存当前草稿（`keepOpen` = 保存并继续收录下一词）。 */
export async function saveLexiconDraft(keepOpen = false): Promise<LexiconCard | null> {
  if (lexicon.saving) return null;
  const editing = lexicon.editing;
  const wasEdit = lexicon.mode === 'edit';
  const card = draftToCard(lexicon.draft, wasEdit ? (editing?.id ?? '') : '');
  if (!card.term) {
    toast('先填一个词条再保存', 'warn');
    return null;
  }
  const wasLoaded = lexicon.loaded;
  lexicon.saving = true;
  try {
    const data = await api.saveLexiconCard(card);
    const saved = data.card as LexiconCard;
    if (saved) {
      patchCard(saved);
      // 冷启动后只存了一条时，内存里可能只有这一条：悄悄拉回全量（2026-12-11 报障）。
      if (!wasLoaded) void loadLexicon(true);
    }
    if (keepOpen && !wasEdit) {
      prepareNextCapture();
      toast(`已收录「${saved?.term ?? card.term}」· 接着说下一个词`);
    } else {
      lexicon.captureOpen = false;
      lexicon.editing = null;
      toast(
        wasEdit
          ? `已更新「${saved?.term ?? card.term}」`
          : `已收录「${saved?.term ?? card.term}」（⌘Z 不涉及词库：它不属于任何一部片子的历史）`,
      );
    }
    return saved;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    lexicon.saving = false;
  }
}

/** 顶部内联速记条：只填词条时也允许直接落盘（释义可以以后补）。 */
export async function addQuickEntry(input: {
  term: string;
  romaji?: string;
  meaning?: string;
}): Promise<boolean> {
  const term = String(input.term || '').trim();
  if (!term) return false;
  if (lexicon.saving) return false;
  const card: Partial<LexiconCard> = { term };
  if (input.romaji?.trim()) card.romaji = input.romaji.trim();
  if (input.meaning?.trim()) card.meaning = input.meaning.trim();
  lexicon.saving = true;
  try {
    const data = await api.saveLexiconCard(card);
    if (data.card) patchCard(data.card as LexiconCard);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    lexicon.saving = false;
  }
}

/** 原地改释义：只发 `{id, meaning}`，后端会保留其余字段。 */
export async function saveInlineMeaning(card: LexiconCard, meaning: string): Promise<boolean> {
  const value = String(meaning || '').trim();
  try {
    const data = await api.saveLexiconCard({ id: card.id, term: card.term, meaning: value });
    if (data.card) patchCard(data.card as LexiconCard);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 把一张落盘后的卡同步进内存里的两处列表（全量 / 速查）。 */
function patchCard(saved: LexiconCard): void {
  const at = lexicon.cards.findIndex((item) => item.id === saved.id);
  if (at >= 0) lexicon.cards[at] = saved;
  else lexicon.cards = [saved, ...lexicon.cards];
  const lookupAt = lexicon.lookupItems.findIndex((item) => item.id === saved.id);
  if (lookupAt >= 0) lexicon.lookupItems[lookupAt] = { ...saved };
}

/** 删一张卡。 */
export async function deleteLexiconCard(id: string): Promise<boolean> {
  if (!id) return false;
  try {
    const data = await api.deleteLexiconCard(id);
    lexicon.cards = lexicon.cards.filter((item) => item.id !== id);
    lexicon.lookupItems = lexicon.lookupItems.filter((item) => item.id !== id);
    if (lexicon.hits) lexicon.hits = lexicon.hits.filter((hit) => hit !== id);
    toast(`已删除 1 张（剩 ${Number(data.count ?? lexicon.cards.length)} 张）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/* ---------------------------------------------------------------- 页面：搜索 / 筛选 / 统计 */

let searchSeq = 0;

export async function searchLexiconCards(query: string): Promise<void> {
  lexicon.query = query;
  const seq = ++searchSeq;
  const needle = query.trim();
  if (!needle) {
    lexicon.hits = null;
    lexicon.searching = false;
    return;
  }
  lexicon.searching = true;
  try {
    const data = await api.searchLexicon({ query: needle, limit: 500, sort: lexicon.sort });
    if (seq !== searchSeq) return;
    lexicon.hits = (data.items ?? []).map((card) => card.id);
  } catch (err) {
    if (seq === searchSeq) toast((err as Error).message, 'error');
  } finally {
    if (seq === searchSeq) lexicon.searching = false;
  }
}

export function setLexiconFilter(value: LexiconFilter): void {
  lexicon.filter = value;
}

/**
 * 按来源影片过滤（W2-7）：`""` = 不过滤。
 *
 * 用户的真实用法是「这部片记的词翻一下」——词库里 `examples[0].source` 已经是
 * `GVH-710_restored 00:29:40` 这种带影片名的形式，页头 `stats.top_sources` 也
 * 现成给了高频来源，所以这里只做本地前缀匹配，不额外请求后端。
 */
export function setLexiconSource(value: string): void {
  lexicon.source = value;
}

/** 一张卡的来源影片名（`GVH-710_restored 00:29:40` → `GVH-710_restored`）。 */
export function sourceFilm(card: LexiconCard): string {
  const raw = String(card.examples?.[0]?.source || '').trim();
  if (!raw) return '';
  // 结尾的时间码（` 00:29:40` / ` 1:02:03`）不属于影片名。
  return raw.replace(/\s+\d{1,2}:\d{2}:\d{2}$/, '').trim() || raw;
}

/** 词库里出现过的影片名（按词条数降序），给来源筛选下拉用。 */
export function lexiconSourceOptions(cards: LexiconCard[] = lexicon.cards): { source: string; count: number }[] {
  const counts: Record<string, number> = {};
  for (const card of cards) {
    const film = sourceFilm(card);
    if (film) counts[film] = (counts[film] ?? 0) + 1;
  }
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([source, count]) => ({ source, count }));
}

/**
 * 「待补释义」连打：保存完一张后返回下一张还没写释义的卡（W2-7）。
 *
 * 用户报的痛点是「补释义要一张张点进去再点出来」——`Tab` 顺着补完是最自然的
 * 手势。没有下一张时返回 `null`，调用方安静收手。
 */
export function nextIncompleteCard(
  cards: LexiconCard[],
  currentId: string,
): LexiconCard | null {
  const start = cards.findIndex((card) => card.id === currentId);
  const ordered = start >= 0 ? [...cards.slice(start + 1), ...cards.slice(0, start)] : cards;
  return ordered.find((card) => card.id !== currentId && isIncomplete(card)) ?? null;
}

export function setLexiconSort(value: LexiconSort): void {
  lexicon.sort = value;
}

/** 当前该显示哪些卡（纯函数，给组件算 `$derived`）。 */
export function visibleLexiconCards(): LexiconCard[] {
  const base = lexicon.hits
    ? (lexicon.hits
        .map((id) => lexicon.cards.find((card) => card.id === id))
        .filter(Boolean) as LexiconCard[])
    : [...lexicon.cards];
  const scoped = lexicon.source ? base.filter((card) => sourceFilm(card) === lexicon.source) : base;
  const filtered =
    lexicon.filter === 'all'
      ? scoped
      : lexicon.filter === 'incomplete'
        ? scoped.filter(isIncomplete)
        : scoped.filter((card) => Date.now() / 1000 - Number(card.created_at || 0) <= 7 * 86400);
  if (lexicon.hits) return filtered;
  // 没有搜索时前端排序（搜索结果的顺序是后端的相关性顺序，不能重排）。
  return [...filtered].sort(sortKey(lexicon.sort));
}

function sortKey(sort: LexiconSort): (a: LexiconCard, b: LexiconCard) => number {
  if (sort === 'created_desc') return (a, b) => Number(b.created_at) - Number(a.created_at);
  if (sort === 'romaji_asc') {
    return (a, b) => {
      const left = a.romaji?.trim() ?? '';
      const right = b.romaji?.trim() ?? '';
      if (!left || !right) return Number(Boolean(!left)) - Number(Boolean(!right));
      return left.localeCompare(right, 'en');
    };
  }
  if (sort === 'missing_meaning_first') {
    return (a, b) =>
      Number(Boolean(a.meaning?.trim())) - Number(Boolean(b.meaning?.trim())) ||
      Number(b.updated_at) - Number(a.updated_at);
  }
  return (a, b) => Number(b.updated_at) - Number(a.updated_at);
}

/** 一张卡是否「待补释义」。 */
export function isIncomplete(card: LexiconCard): boolean {
  return !String(card.meaning ?? '').trim();
}

export interface LexiconStats {
  total: number;
  with_meaning: number;
  missing_meaning: number;
  added_7d: number;
  added_30d: number;
  sources_count: number;
  top_sources: { source: string; count: number }[];
}

/** 与 `core.lexicon.lexicon_stats` 同口径的本地版（编辑完立刻刷新页头数字）。 */
export function lexiconStats(cards: LexiconCard[] = lexicon.cards, now = Date.now() / 1000): LexiconStats {
  const sources: Record<string, number> = {};
  let withMeaning = 0;
  let added7d = 0;
  let added30d = 0;
  for (const card of cards) {
    if (String(card.meaning ?? '').trim()) withMeaning += 1;
    const created = Number(card.created_at || 0);
    if (created && now - created <= 7 * 86400) added7d += 1;
    if (created && now - created <= 30 * 86400) added30d += 1;
    for (const example of card.examples ?? []) {
      const source = String(example.source || '').trim();
      if (source) sources[source] = (sources[source] ?? 0) + 1;
    }
  }
  const top = Object.entries(sources)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 5)
    .map(([source, count]) => ({ source, count }));
  return {
    total: cards.length,
    with_meaning: withMeaning,
    missing_meaning: cards.length - withMeaning,
    added_7d: added7d,
    added_30d: added30d,
    sources_count: Object.keys(sources).length,
    top_sources: top,
  };
}

/** 自动换算「有 N 条罗马音空着」并一键补齐。 */
export async function backfillRomaji(): Promise<void> {
  try {
    const data = await api.lexiconBackfillRomaji();
    await loadLexicon(true);
    toast(
      data.updated
        ? `已补齐 ${data.updated} 条罗马音${data.missing ? ` · 还有 ${data.missing} 条需要手填` : ''}`
        : '没有需要补齐的罗马音',
      data.missing ? 'warn' : 'info',
    );
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/* ---------------------------------------------------------------- 导入 / 导出 / 复制 */

export function openLexiconImport(): void {
  lexicon.importOpen = true;
}

export function closeLexiconImport(): void {
  lexicon.importOpen = false;
}

export async function copyLexiconTerm(card: LexiconCard | null | undefined): Promise<void> {
  const text = String(card?.term ?? '').trim();
  if (!text) return;
  try {
    if (window.kikusub?.writeClipboard) {
      const ok = await window.kikusub.writeClipboard(text);
      if (ok === false) throw new Error('剪贴板写入失败');
    } else if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
    } else {
      throw new Error('当前环境没有剪贴板');
    }
    toast(`已复制「${text}」`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 导入：Tab 文本 `词条<TAB>罗马音<TAB>释义`，或整份 JSON。 */
export async function importLexicon(
  text: string,
  mode: 'merge' | 'replace' = 'merge',
): Promise<{ imported: number; skipped: number } | null> {
  const body = String(text || '').trim();
  if (!body) {
    toast('先粘贴要导入的内容', 'warn');
    return null;
  }
  try {
    const looksJson = body.startsWith('{') || body.startsWith('[');
    const data = await api.importLexicon(
      looksJson ? { payload: JSON.parse(body), mode } : { text: body, mode },
    );
    await loadLexicon(true);
    toast(
      mode === 'replace'
        ? `已整表替换为 ${data.count ?? 0} 张（导入 ${data.imported ?? 0} 张）`
        : `已并入 ${data.imported ?? 0} 张 · 跳过 ${data.skipped ?? 0} 张`,
    );
    return { imported: Number(data.imported ?? 0), skipped: Number(data.skipped ?? 0) };
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, 'error');
    return null;
  }
}

let lastExportDir = '';

/** 导出：原生保存对话框拿绝对路径 → 服务端写文件 → 只回路径与条数。 */
export async function exportLexicon(format: 'json' | 'csv' | 'md' = 'json'): Promise<string | null> {
  if (lexicon.exporting) return null;
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return null;
  }
  const suggested = lastExportDir ? `${lastExportDir}/lexicon.${format}` : `lexicon.${format}`;
  const label = format === 'csv' ? 'CSV 表格' : format === 'md' ? 'Markdown 表格' : 'JSON 词库';
  const picked = await bridge.pickSavePath(suggested, [{ name: label, extensions: [format] }], '导出个人词库');
  if (!picked) return null;
  lexicon.exporting = true;
  try {
    const data = await api.exportLexicon({ format, out: picked });
    const path = String(data.path || picked);
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    if (cut > 0) lastExportDir = path.slice(0, cut);
    toast(
      `已导出 ${Number(data.count ?? 0)} 张词库（${path}）· 在访达中显示`,
      'info',
      { label: '在访达中显示', run: () => void window.kikusub?.revealInFinder?.(path) },
    );
    return path;
  } catch (err) {
    toast(`导出失败：${(err as Error).message}`, 'error');
    return null;
  } finally {
    lexicon.exporting = false;
  }
}

/* ---------------------------------------------------------------- 速查浮层 */

/** 速查：走服务端的唯一搜索实现。 */
export async function searchLexicon(query: string): Promise<void> {
  lexicon.lookupQuery = query;
  lexicon.lookupBusy = true;
  try {
    const data = await api.searchLexicon({ query, limit: 40, sort: 'updated_desc' });
    if (lexicon.lookupQuery !== query) return;
    lexicon.lookupItems = Array.isArray(data.items) ? data.items : [];
    lexicon.lookupTotal = Number(data.total ?? data.items?.length ?? 0);
  } catch (err) {
    if (lexicon.lookupQuery === query) toast((err as Error).message, 'error');
  } finally {
    if (lexicon.lookupQuery === query) lexicon.lookupBusy = false;
  }
}

export function openLexiconLookup() {
  lexicon.lookupOpen = true;
  if (!lexicon.loaded) void loadLexicon();
  if (!lexicon.lookupQuery && !lexicon.lookupItems.length) void searchLexicon('');
}

export function closeLexiconLookup() {
  lexicon.lookupOpen = false;
}

/** 从速查浮层跳到收录面板：沿用当前句的例句。 */
export function captureFromLookup(term = '') {
  lexicon.lookupOpen = false;
  openLexiconCapture({ term });
}

/** 词条旁的读音标签（假名 · 罗马音；老数据可能有假名，新数据只有罗马音）。 */
export function readingLabel(card: LexiconCard): string {
  const reading = String(card.reading || '').trim();
  const romaji = String(card.romaji || '').trim();
  if (reading && romaji && reading !== romaji) return `${reading} · ${romaji}`;
  return reading || romaji;
}

/** 兼容导出：老组件不再展示错写，但外部脚本仍可能引用。 */
export function wrongFormsLabel(card: LexiconCard): string {
  return (card.wrong_forms ?? []).join(' / ');
}

/* ---------------------------------------------------------------- 内联速记的本地读音 */

/** 纯假名的零延迟读音（带汉字返回空串：交给 `fetchRomaji` 防抖问服务端）。 */
export function localRomaji(term: string): string {
  const text = String(term || '').trim();
  if (!text || !isKanaOnly(text)) return '';
  return kanaToRomaji(text);
}

/** 服务端读音（带汉字走 macOS 系统分词器）；失败返回空串，绝不抛给输入框。 */
export async function fetchRomaji(term: string): Promise<string> {
  const text = String(term || '').trim();
  if (!text) return '';
  try {
    const data = await api.lexiconRomaji(text);
    return data.romaji || '';
  } catch {
    return '';
  }
}
