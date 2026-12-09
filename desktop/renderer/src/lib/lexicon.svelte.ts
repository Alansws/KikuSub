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
 * 三条硬约束（都来自执行方案 §2）：
 *
 * - 搜索口径只有后端一份（`POST /api/lexicon/search`），前端不重算排序与折叠；
 * - **导出只落文件**：`/api/lexicon/export` 的响应里没有词条，前端拿到路径后
 *   用 toast 报出来，绝不把正文渲染回界面（那是多余的泄露面）；
 * - 不做自动全局替换：命中只提供「提示 + 一键采纳」，改字幕永远要用户点。
 */

import { api, type LexiconCard, type LexiconPayload } from './api';
import { app, play, toast, translationAt } from './store.svelte';

/** 选区快照的有效期：5 分钟（执行方案 §2.4 的「最近一次非空选区」）。 */
export const SELECTION_TTL_MS = 5 * 60 * 1000;

/** 收录面板的默认字段（打开时按当前句与选区预填）。 */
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
  kind: LexiconCard['kind'];
}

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
    kind: 'mishearing',
  };
}

interface LexiconState {
  /** 全量卡片（≤5000，服务端不分页；**不要在 `$derived` 里对它做全表重算**）。 */
  cards: LexiconCard[];
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  /** 收录面板。 */
  captureOpen: boolean;
  draft: LexiconDraft;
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
}

export const lexicon = $state<LexiconState>({
  cards: [],
  loaded: false,
  loading: false,
  saving: false,
  captureOpen: false,
  draft: emptyDraft(),
  lookupOpen: false,
  lookupQuery: '',
  lookupItems: [],
  lookupTotal: 0,
  lookupBusy: false,
  maxCards: 5000,
  sensitive: false,
  exporting: false,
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
export function openLexiconCapture(opts: { term?: string; index?: number } = {}) {
  const index = opts.index ?? play.selected;
  const cue = app.cues[index];
  const picked = (opts.term ?? recentSelection()).trim();
  const draft = emptyDraft();
  draft.term = (picked || cue?.text || '').slice(0, 80);
  draft.exampleJp = (cue?.text || '').slice(0, 240);
  draft.exampleZh = translationAt(index).slice(0, 240);
  draft.source = exampleSource(index);
  lexicon.draft = draft;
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
}

export function closeLexiconCapture() {
  lexicon.captureOpen = false;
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

/** 把草稿变成接口要的卡片形状（空字段不传，让内核决定默认值）。 */
export function draftToCard(draft: LexiconDraft): Partial<LexiconCard> {
  const card: Partial<LexiconCard> = {
    term: draft.term.trim(),
    kind: draft.kind,
  };
  if (draft.reading.trim()) card.reading = draft.reading.trim();
  if (draft.romaji.trim()) card.romaji = draft.romaji.trim();
  if (draft.meaning.trim()) card.meaning = draft.meaning.trim();
  if (draft.preferred_zh.trim()) card.preferred_zh = draft.preferred_zh.trim();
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
  const card = draftToCard(lexicon.draft);
  if (!card.term) {
    toast('先填一个词条再保存', 'warn');
    return null;
  }
  lexicon.saving = true;
  try {
    const data = await api.saveLexiconCard(card);
    const saved = data.card as LexiconCard;
    if (saved) {
      const at = lexicon.cards.findIndex((item) => item.id === saved.id);
      if (at >= 0) lexicon.cards[at] = saved;
      else lexicon.cards = [saved, ...lexicon.cards];
      lexicon.loaded = true;
    }
    if (keepOpen) {
      prepareNextCapture();
      toast(`已收录「${saved?.term ?? card.term}」· 接着说下一个词`);
    } else {
      lexicon.captureOpen = false;
      toast(`已收录「${saved?.term ?? card.term}」（⌘Z 不涉及词库：它不属于任何一部片子的历史）`);
    }
    return saved;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    lexicon.saving = false;
  }
}

/** 删一张卡（设置页列表行尾）。 */
export async function deleteLexiconCard(id: string): Promise<boolean> {
  if (!id) return false;
  try {
    const data = await api.deleteLexiconCard(id);
    lexicon.cards = lexicon.cards.filter((item) => item.id !== id);
    lexicon.lookupItems = lexicon.lookupItems.filter((item) => item.id !== id);
    toast(`已删除 1 张（剩 ${Number(data.count ?? lexicon.cards.length)} 张）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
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
export async function importLexicon(text: string): Promise<{ imported: number; skipped: number } | null> {
  const body = String(text || '').trim();
  if (!body) {
    toast('先粘贴要导入的内容', 'warn');
    return null;
  }
  try {
    const looksJson = body.startsWith('{') || body.startsWith('[');
    const data = await api.importLexicon(
      looksJson ? { payload: JSON.parse(body) } : { text: body },
    );
    await loadLexicon(true);
    toast(`已导入 ${data.imported ?? 0} 张 · 跳过 ${data.skipped ?? 0} 张`);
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
