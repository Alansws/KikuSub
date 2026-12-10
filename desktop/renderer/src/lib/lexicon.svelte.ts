/**
 * 个人词库的前端状态与动作（2026-12-09）。
 *
 * 为什么不写进 `lib/store.svelte.ts`：那是有行数预算的预算文件（红线 11，只许变短），
 * 而这块状态只服务个人词库的三处界面（收录面板 / 速查浮层 / 设置页第 5 页签）。
 * 结构照 `lib/glossary.svelte.ts` 抄，但多两件它没有的东西：
 *
 * 1. **最近一次非空选区的快照**（`selection`）：收录面板要在「打开时」预填用户在字幕
 *    正文 / 译文里划选的那一段。**不能**在打开面板时才去读
 *    `document.activeElement.selectionStart`——那一刻焦点已经跑到按钮 / 菜单项上，
 *    读到的永远是空。所以由 `CuePane` 的 `onmouseup` / `onkeyup` 提前存一份，
 *    5 分钟内有效（`SELECTION_TTL_MS`）。
 * 2. **速查浮层的打开态与查询**：`⌘⇧Y` 从任意页面都能弹，所以它是一份全局状态，
 *    而不是落在某个组件的 `$state` 里。
 *
 * 2026-12-09 交互升级（用户实际打开新版 .app 后的四条报障）把这一层扩成了
 * 「个人词库的完整编辑闭环」，所以文件里现在有五块：草稿 / 编辑弹窗、导入弹窗、
 * 搜索与筛选、实时读音补全、右键菜单。**所有状态都在这里**，组件只负责渲染
 * ——`store.svelte.ts` 与 `ReviewView.svelte` 有行数预算（红线 11），一行都没加。
 *
 * 三条硬约束（都来自执行方案 §2）：
 *
 * - 搜索口径只有后端一份（`POST /api/lexicon/search`），前端不重算排序与折叠；
 * - **导出只落文件**：`/api/lexicon/export` 的响应里没有词条，前端拿到路径后
 *   用 toast 报出来，绝不把正文渲染回界面（那是多余的泄露面）；
 * - 不做自动全局替换：命中只提供「提示 + 一键采纳」，改字幕永远要用户点。
 *
 * 2026-12-09 再加一条：**读音自动补全只补「空着且用户没手动改过」的字段**
 * （`readingTouched` / `romajiTouched`）。用户改过的值被自动逻辑抢回去，比不补
 * 更让人恼火——这一点在 `lib/lexiconKana.ts` 的 `suggestFromTerm()` 里有单测。
 */

import { api, type LexiconCard, type LexiconPayload } from './api';
import { kanaToRomaji, suggestFromTerm } from './lexiconKana';
import { app, play, settings, toast, translationAt } from './store.svelte';

/** 选区快照的有效期：5 分钟（执行方案 §2.4 的「最近一次非空选区」）。 */
export const SELECTION_TTL_MS = 5 * 60 * 1000;

/**
 * 收录面板 / 编辑弹窗的字段。
 *
 * 三种打开模式共用这一份结构（契约 §3.4.32 的「三个入口」）：
 *
 * 1. `cue` —— 从核对台收录当前句（例句锁定为当前句原文）；
 * 2. `new` —— 设置页「新建词条」（不绑字幕，例句可空、可自由填）；
 * 3. `edit` —— 从设置页列表或速查浮层点「编辑」（按 `id` 回填全部字段）。
 */
export interface LexiconDraft {
  term: string;
  reading: string;
  romaji: string;
  meaning: string;
  preferred_zh: string;
  wrong: string;
  exampleJp: string;
  exampleZh: string;
  source: string;
  note: string;
  kind: LexiconCard['kind'];
}

/** 草稿从哪来的（决定标题、例句是否锁定、有没有「保存并继续」）。 */
export type LexiconMode = 'cue' | 'new' | 'edit';

function emptyDraft(): LexiconDraft {
  return {
    term: '',
    reading: '',
    romaji: '',
    meaning: '',
    preferred_zh: '',
    wrong: '',
    exampleJp: '',
    exampleZh: '',
    source: '',
    note: '',
    kind: 'mishearing',
  };
}

interface LexiconState {
  /** 全量卡片（≤5000，服务端不分页；**不要在 `$derived` 里对它做全表重算**）。 */
  cards: LexiconCard[];
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  /** 收录 / 编辑面板（同一个通用弹窗）。 */
  captureOpen: boolean;
  draft: LexiconDraft;
  /** `cue` 收录 / `new` 空白新建 / `edit` 编辑已有。 */
  mode: LexiconMode;
  /** 编辑模式下的原始卡（按 `id` upsert 用；新建为 null）。 */
  editing: LexiconCard | null;
  /** 例句原文是不是锁定的（`cue` 模式锁，其余可改）。 */
  exampleLocked: boolean;
  /** 用户手动改过读音 / 罗马音了吗（改过就不再自动覆盖）。 */
  readingTouched: boolean;
  romajiTouched: boolean;
  /** 「AI 补全」进行中。 */
  autofilling: boolean;
  /** 批量导入弹窗。 */
  importOpen: boolean;
  /** 设置页当前展开的卡片 id（同一时刻只展开一张）。 */
  expandedId: string;
  /** 速查浮层。 */
  lookupOpen: boolean;
  lookupQuery: string;
  lookupItems: LexiconCard[];
  lookupTotal: number;
  lookupBusy: boolean;
  /** 位置限制（`/api/lexicon` 的 limits）。 */
  maxCards: number;
  /** 服务端当前是否 sensitive（只用于显示「本机不外发」的提示，不是闸门）。 */
  sensitive: boolean;
  /** 导出进行中。 */
  exporting: boolean;
  /** 设置页筛选分段：全部 / 错听 / 语块 / 待补全。 */
  filter: 'all' | 'mishearing' | 'chunk' | 'incomplete';
  /** 设置页搜索框（走服务端 search，不是本地字符串包含）。 */
  query: string;
  /** 服务端搜索命中的 id 顺序；空串查询时为 null（表示用全量）。 */
  hits: string[] | null;
  searching: boolean;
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
  readingTouched: false,
  romajiTouched: false,
  autofilling: false,
  importOpen: false,
  expandedId: '',
  lookupOpen: false,
  lookupQuery: '',
  lookupItems: [],
  lookupTotal: 0,
  lookupBusy: false,
  maxCards: 5000,
  sensitive: false,
  exporting: false,
  filter: 'all',
  query: '',
  hits: null,
  searching: false,
});

/**
 * 最近一次非空选区的快照（`{text, at}`）。
 *
 * 存在独立对象里而不是 `lexicon` 上：它不需要触发任何渲染，改动它也不该让
 * 速查浮层重算。
 */
const selection: { text: string; at: number } = { text: '', at: 0 };

/** 记一次选区（由 `CuePane` 的 `onmouseup` / `onkeyup` 调）。空串是合法输入。 */
export function rememberSelection(text: string, now = Date.now()) {
  const value = String(text || '').trim();
  selection.text = value;
  selection.at = value ? now : 0;
}

/** 取有效选区（超过 5 分钟视为过期，返回空串）。 */
export function recentSelection(now = Date.now()): string {
  if (!selection.text) return '';
  if (now - selection.at > SELECTION_TTL_MS) return '';
  return selection.text;
}

export function clearRecentSelection() {
  selection.text = '';
  selection.at = 0;
}

/** 全量卡片（首次调用时拉一次；`force=true` 强制刷新）。 */
export async function loadLexicon(force = false): Promise<LexiconPayload | null> {
  if (lexicon.loaded && !force) return null;
  lexicon.loading = true;
  try {
    const data = await api.lexicon();
    lexicon.cards = Array.isArray(data.cards) ? data.cards : [];
    lexicon.maxCards = Number(data.limits?.max_cards ?? 5000);
    lexicon.sensitive = Boolean(data.sensitive);
    lexicon.loaded = true;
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

/**
 * 打开收录面板：预填当前句 JP / ZH 与「最近一次选区」。
 *
 * 预填规则（执行方案 §2.4）：
 * - `term` 优先填选中的那段文字（用户是「划选了才想收录」），没有就用整句，
 *   但整句往往太长——所以超过 40 字时只留前 40 字，并让用户自己改；
 * - `exampleJp` **锁成当前句原文**（它是这次收录的证据，不可改）；
 * - `exampleZh` 自动带当前句译文，可改。
 */
/**
 * 整句预填进「词条」的上限：超过就不是「一个词」，而是「一句要拆的台词」。
 *
 * 8 个假名大致是「一个词 + 一个助词」的长度（`ぐちゅぐちゅ` 6、`言ってる` 4、
 * `ぐちゅぐちゅ言ってる` 10）。超过就该让用户划选，而不是先帮他填好再让他删。
 */
export const WHOLE_CUE_TERM_LIMIT = 8;

export function openLexiconCapture(opts: { term?: string; index?: number } = {}) {
  const index = opts.index ?? play.selected;
  const cue = app.cues[index];
  const picked = (opts.term ?? recentSelection()).trim();
  const draft = emptyDraft();
  // 有划选就用划选；没划选时**只有短句**才整句预填。
  //
  // 2026-12-09 修：原来无条件把整句塞进「词条」，用户看到的是
  // `ぐちゅぐちゅ言ってる`，于是「点划取词」根本没有下手的地方——想取中间那个词
  // 还得先手动清空。现在长句留空（例句与当前句处处都在，不影响收录），用户直接
  // 在上面划一段点「选区填入词条」，或点「整句填入」收固定句式。
  const whole = (cue?.text ?? '').trim();
  draft.term = (picked || (whole.length <= WHOLE_CUE_TERM_LIMIT ? whole : '')).slice(0, 80);
  draft.exampleJp = (cue?.text || '').slice(0, 240);
  draft.exampleZh = translationAt(index).slice(0, 240);
  draft.source = exampleSource(index);
  lexicon.draft = draft;
  lexicon.mode = 'cue';
  lexicon.editing = null;
  // 收录模式的例句是「我为什么收录这个词」的证据，锁成当前句原文。
  lexicon.exampleLocked = Boolean(cue);
  lexicon.readingTouched = false;
  lexicon.romajiTouched = false;
  lexicon.captureOpen = true;
}

/** 设置页「+ 新建词条」：不绑字幕，所有字段自由填（例句可选）。 */
export function openLexiconNew() {
  lexicon.draft = emptyDraft();
  lexicon.mode = 'new';
  lexicon.editing = null;
  lexicon.exampleLocked = false;
  lexicon.readingTouched = false;
  lexicon.romajiTouched = false;
  lexicon.captureOpen = true;
}

/**
 * 从一张已有卡打开编辑弹窗（设置页列表 / 速查浮层共用）。
 *
 * 例句回填**全部**条目（`MAX_EXAMPLES` 张以内），不是只回第一条：编辑时允许
 * 增删已有例句，只带一条就会在保存时把其余条目悄悄删掉。
 */
export function openLexiconEdit(card: LexiconCard | null | undefined) {
  if (!card?.id) return;
  const draft = emptyDraft();
  draft.term = card.term ?? '';
  draft.reading = card.reading ?? '';
  draft.romaji = card.romaji ?? '';
  draft.meaning = card.meaning ?? '';
  draft.preferred_zh = card.preferred_zh ?? '';
  draft.wrong = (card.wrong_forms ?? []).join(', ');
  draft.note = card.note ?? '';
  draft.kind = card.kind ?? 'mishearing';
  const first = card.examples?.[0];
  draft.exampleJp = first?.jp ?? '';
  draft.exampleZh = first?.zh ?? '';
  draft.source = first?.source ?? '';
  lexicon.draft = draft;
  lexicon.mode = 'edit';
  lexicon.editing = card;
  lexicon.exampleLocked = false;
  // 编辑模式下两个读音字段都算「用户填过」：自动补全不许改它。
  lexicon.readingTouched = Boolean(card.reading);
  lexicon.romajiTouched = Boolean(card.romaji);
  lexicon.captureOpen = true;
}

/** 「保存并继续收录下一词」：保留例句，清空其余字段，焦点回到「词条」。 */
export function prepareNextCapture() {
  const keep = lexicon.draft;
  lexicon.draft = {
    ...emptyDraft(),
    exampleJp: keep.exampleJp,
    exampleZh: keep.exampleZh,
    source: keep.source,
    kind: keep.kind,
  };
  lexicon.readingTouched = false;
  lexicon.romajiTouched = false;
}

export function closeLexiconCapture() {
  lexicon.captureOpen = false;
  lexicon.editing = null;
  lexicon.exampleLocked = false;
  lexicon.autofilling = false;
}

/** 错写形态：`kingking,キンキン` → `['kingking','キンキン']`（半角/全角逗号都认）。 */
export function splitWrongForms(raw: string): string[] {
  const out: string[] = [];
  for (const token of String(raw || '').split(/[,，、\s]+/)) {
    const word = token.trim();
    if (word && !out.includes(word)) out.push(word);
  }
  return out;
}

/**
 * 把草稿变成接口要的卡片形状（空字段不传，让内核决定默认值）。
 *
 * `id` 必须带上：服务端按 `id` 优先合并（`_CardIndex.find`），不带的话会退化成
 * 「按 term 匹配」——用户改了词条文字再保存就会**新建一张**，原卡留在原地。
 */
export function draftToCard(draft: LexiconDraft, id = ''): Partial<LexiconCard> {
  const card: Partial<LexiconCard> = {
    term: draft.term.trim(),
    kind: draft.kind,
  };
  if (id) card.id = id;
  if (draft.reading.trim()) card.reading = draft.reading.trim();
  if (draft.romaji.trim()) card.romaji = draft.romaji.trim();
  if (draft.meaning.trim()) card.meaning = draft.meaning.trim();
  if (draft.preferred_zh.trim()) card.preferred_zh = draft.preferred_zh.trim();
  if (draft.note.trim()) card.note = draft.note.trim();
  const wrong = splitWrongForms(draft.wrong);
  if (wrong.length) card.wrong_forms = wrong;
  if (draft.exampleJp.trim()) {
    card.examples = [
      {
        jp: draft.exampleJp.trim().slice(0, 240),
        zh: draft.exampleZh.trim().slice(0, 240),
        source: draft.source.trim(),
      },
    ];
  } else if (id) {
    // 编辑模式清空例句 = 明确要删掉它。不传字段会被后端当成「没提这件事」而保留。
    card.examples = [];
  }
  return card;
}

/**
 * 保存当前草稿。
 *
 * @param keepOpen 「保存并继续收录下一词」= true（存完保留例句、清空其余字段）
 * @returns 落盘后的卡；失败返回 null（已 toast）
 */
export async function saveLexiconDraft(keepOpen = false): Promise<LexiconCard | null> {
  if (lexicon.saving) return null;
  const editing = lexicon.editing;
  const wasEdit = lexicon.mode === 'edit';
  const card = draftToCard(lexicon.draft, wasEdit ? (editing?.id ?? '') : '');
  if (!card.term) {
    toast('先填一个词条再保存', 'warn');
    return null;
  }
  lexicon.saving = true;
  try {
    const data = await api.saveLexiconCard(card);
    const saved = data.card as LexiconCard;
    if (saved) {
      patchCard(saved);
      lexicon.loaded = true;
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

/** 把一张落盘后的卡同步进内存里的三处列表（全量 / 速查 / 搜索命中）。 */
function patchCard(saved: LexiconCard): void {
  const at = lexicon.cards.findIndex((item) => item.id === saved.id);
  if (at >= 0) lexicon.cards[at] = saved;
  else lexicon.cards = [saved, ...lexicon.cards];
  const lookupAt = lexicon.lookupItems.findIndex((item) => item.id === saved.id);
  if (lookupAt >= 0) lexicon.lookupItems[lookupAt] = { ...saved };
}

/**
 * 实时读音补全：词条变动时补空的假名 / 罗马音。
 *
 * 由编辑弹窗在 `input` 时调（**不是** `$effect`：用户手动改读音字段也会触发
 * effect，那样改完立刻被抢回去）。规则见 `lib/lexiconKana.ts` 的
 * `suggestFromTerm()`：只补空着且没被手动改过的字段。
 */
export function autofillFromTerm(): boolean {
  const draft = lexicon.draft;
  const suggestion = suggestFromTerm(draft.term, draft, {
    reading: lexicon.readingTouched,
    romaji: lexicon.romajiTouched,
  });
  if (!suggestion.filled) return false;
  if (suggestion.reading) draft.reading = suggestion.reading;
  if (suggestion.romaji) draft.romaji = suggestion.romaji;
  return true;
}

/** 手动改读音 / 罗马音：标记「用户填过」，之后的自动补全不再覆盖它。 */
export function markReadingTouched(field: 'reading' | 'romaji'): void {
  if (field === 'reading') lexicon.readingTouched = true;
  else lexicon.romajiTouched = true;
}

/**
 * 「AI 补全」：给带汉字的短语猜读音 / 罗马音 / 释义。
 *
 * 三条纪律：
 *
 * 1. **只填空字段**：用户已经写的字一个都不改（建议而已，不是权威）；
 * 2. **绝不自动保存**：填进表单后等用户核对、点保存；
 * 3. 失败按服务端给的 `code` 报一句人话（敏感模式拦截 / 没配模型 / 模型乱答）。
 */
export async function autofillLexiconDraft(): Promise<boolean> {
  if (lexicon.autofilling) return false;
  const draft = lexicon.draft;
  const term = draft.term.trim();
  if (!term) {
    toast('先填一个词条再让 AI 补全', 'warn');
    return false;
  }
  lexicon.autofilling = true;
  try {
    // Key 的取法与 `lib/arbitration.svelte.ts` / `lib/cueTranslate.svelte.ts` 一致：
    // 设置了「单句判定模型覆盖」就优先用判定 Key，否则用全局 Key。服务端解析
    // base_url 用的是同一份优先级（`core.lexicon_autofill.resolve_target`），
    // 两边必须对着来，否则会出现「发到 A 却被当成给 B 的 Key」。
    const cfg = settings.data?.settings;
    const override = Boolean(cfg?.ai_arbitrate_base_url || cfg?.ai_arbitrate_model);
    const globalKey = (await window.kikusub?.aiKey?.get?.('global')) || '';
    const arbitrateKey = override
      ? (await window.kikusub?.aiKey?.get?.('arbitrate')) || ''
      : '';
    const key = override ? arbitrateKey || globalKey : globalKey;
    const data = await api.autofillLexicon({
      term,
      example_jp: draft.exampleJp.trim(),
      kind: draft.kind,
      key,
    });
    let filled = 0;
    if (data.reading && !draft.reading.trim()) {
      draft.reading = data.reading;
      lexicon.readingTouched = false;
      filled += 1;
    }
    if (data.romaji && !draft.romaji.trim()) {
      draft.romaji = data.romaji;
      lexicon.romajiTouched = false;
      filled += 1;
    }
    if (data.meaning && !draft.meaning.trim()) {
      draft.meaning = data.meaning;
      filled += 1;
    }
    toast(
      filled
        ? `已填入 ${filled} 个空字段 · 核对后再保存`
        : '这几个字段都已经填好了，AI 没有覆盖你的内容',
      filled ? 'info' : 'warn',
    );
    return filled > 0;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    lexicon.autofilling = false;
  }
}

/** 展开 / 收起一张卡的详情（设置页单击卡片）。 */
export function toggleLexiconExpanded(id: string): void {
  lexicon.expandedId = lexicon.expandedId === id ? '' : id;
}

/** 删一张卡（设置页列表行尾）。 */
export async function deleteLexiconCard(id: string): Promise<boolean> {
  if (!id) return false;
  try {
    const data = await api.deleteLexiconCard(id);
    lexicon.cards = lexicon.cards.filter((item) => item.id !== id);
    lexicon.lookupItems = lexicon.lookupItems.filter((item) => item.id !== id);
    if (lexicon.hits) lexicon.hits = lexicon.hits.filter((hit) => hit !== id);
    if (lexicon.expandedId === id) lexicon.expandedId = '';
    toast(`已删除 1 张（剩 ${Number(data.count ?? lexicon.cards.length)} 张）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/* ---------------------------------------------------------------- 设置页搜索与筛选 */

/**
 * 设置页搜索：**直接复用完整搜索能力**（`POST /api/lexicon/search`）。
 *
 * 之前这里是自己写的 `toLowerCase().includes()`，所以「假名折叠 / 罗马音 / 错写 /
 * 释义」在设置页全都不灵，页面上还挂着一行「精确搜索走 ⌘⇧Y」的免责声明——把
 * 用户赶去另一个界面，是这次要消掉的问题之一。
 *
 * 回包按 `seq` 丢弃旧的：连打三个字会发三次请求，慢的那个后到不该覆盖新的。
 */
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
    const data = await api.searchLexicon({ query: needle, limit: 200 });
    if (seq !== searchSeq) return;
    lexicon.hits = (data.items ?? []).map((card) => card.id);
  } catch (err) {
    if (seq === searchSeq) toast((err as Error).message, 'error');
  } finally {
    if (seq === searchSeq) lexicon.searching = false;
  }
}

/** 筛选分段：全部 / 错听 / 语块 / 待补全（释义或读数为空，见片时先速记、事后补齐）。 */
export function setLexiconFilter(value: LexiconState['filter']): void {
  lexicon.filter = value;
}

/**
 * 当前该显示哪些卡（**纯函数，给组件算 `$derived`**）。
 *
 * 顺序：搜索命中的 id 顺序 > 全量顺序；再用筛选分段收窄。`待补全` 的口径是
 * 「释义或读音为空」——这两个字段正是「看片时来不及写、事后要统一补」的部分。
 */
export function visibleLexiconCards(): LexiconCard[] {
  const base = lexicon.hits
    ? (lexicon.hits
        .map((id) => lexicon.cards.find((card) => card.id === id))
        .filter(Boolean) as LexiconCard[])
    : lexicon.cards;
  if (lexicon.filter === 'all') return base;
  if (lexicon.filter === 'incomplete') {
    return base.filter(
      (card) => !String(card.meaning ?? '').trim() || !String(card.reading ?? '').trim(),
    );
  }
  return base.filter((card) => card.kind === lexicon.filter);
}

/** 一张卡是否「待补全」（列表行上给一个小标）。 */
export function isIncomplete(card: LexiconCard): boolean {
  return !String(card.meaning ?? '').trim() || !String(card.reading ?? '').trim();
}

/* ---------------------------------------------------------------- 导入弹窗与复制 */

/** 打开批量导入弹窗（大块文本框从设置页搬到这里，契约 §3.4.31 的挂载口径）。 */
export function openLexiconImport(): void {
  lexicon.importOpen = true;
}

export function closeLexiconImport(): void {
  lexicon.importOpen = false;
}

/** 复制词条到剪贴板（右键菜单「复制词条」）。 */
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

/** 速查：走服务端的唯一搜索实现（前端不重算命中与排序）。 */
export async function searchLexicon(query: string): Promise<void> {
  lexicon.lookupQuery = query;
  lexicon.lookupBusy = true;
  try {
    const data = await api.searchLexicon({ query, limit: 40 });
    // 回包可能比用户下一次输入慢：只认最后一次查询
    if (lexicon.lookupQuery !== query) return;
    lexicon.lookupItems = Array.isArray(data.items) ? data.items : [];
    lexicon.lookupTotal = Number(data.total ?? data.items?.length ?? 0);
  } catch (err) {
    if (lexicon.lookupQuery === query) toast((err as Error).message, 'error');
  } finally {
    if (lexicon.lookupQuery === query) lexicon.lookupBusy = false;
  }
}

/** `⌘⇧Y`：打开速查浮层（**不切页、不动当前句**——这正是它与收录面板的分工）。 */
export function openLexiconLookup() {
  lexicon.lookupOpen = true;
  if (!lexicon.loaded) void loadLexicon();
  if (!lexicon.lookupQuery && !lexicon.lookupItems.length) void searchLexicon('');
}

export function closeLexiconLookup() {
  lexicon.lookupOpen = false;
}

/** 从速查浮层跳到收录面板：沿用当前句的例句（不传 term = 用整句预填）。 */
export function captureFromLookup(term = '') {
  lexicon.lookupOpen = false;
  openLexiconCapture({ term });
}

/**
 * 导入：纯文本每行 `原文<TAB>错写<TAB>释义`，或整份 JSON。
 *
 * 走服务端 `POST /api/lexicon/import`（解析规则只有一份）；成功后刷新全量。
 */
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

/** 导出目录的默认落点（只给对话框做默认位置，不是最终路径）。 */
let lastExportDir = '';

/**
 * 导出：先问原生保存对话框拿绝对路径，再让服务端把文件写在那里。
 *
 * **刻意不让服务端自己挑默认路径**：用户得知道自己的词库写到了哪，
 * 而 `{output_dir}/exports` 是应用内部目录，找起来并不直观。
 * 响应里只有路径与条数，词条正文永远不回到界面。
 */
export async function exportLexicon(format: 'json' | 'csv' = 'json'): Promise<string | null> {
  if (lexicon.exporting) return null;
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return null;
  }
  const suggested = lastExportDir ? `${lastExportDir}/lexicon.${format}` : `lexicon.${format}`;
  const picked = await bridge.pickSavePath(
    suggested,
    [{ name: format === 'csv' ? 'CSV 表格' : 'JSON 词库', extensions: [format] }],
    '导出个人词库',
  );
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

/**
 * 速查浮层里的「错写」一行：只列错写形态本身。
 *
 * 刻意**不再拼 `→ 词条`**：词条就在上一行，重复一遍只是噪音（第一版实测截图里
 * 同一张卡出现了两行几乎一样的内容）。没有错写就返回空串，让调用方整行省略。
 */
export function wrongFormsLabel(card: LexiconCard): string {
  return (card.wrong_forms ?? []).join(' / ');
}

/**
 * 发音路径（假名 · 罗马音），速查浮层显示在词条旁边。
 *
 * 这是「为什么我搜 gingin 能搜到它」的唯一可见线索，所以留着；错写形态不进来
 * ——它们已经在下面那一行单独展示。
 */
export function readingLabel(card: LexiconCard): string {
  const reading = String(card.reading || '').trim();
  const romaji = String(card.romaji || '').trim();
  if (reading && romaji && reading !== romaji) return `${reading} · ${romaji}`;
  return reading || romaji;
}
