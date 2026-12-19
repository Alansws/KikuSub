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
 * 纯假名的快路径先在本地算（零延迟），汉字词条 150ms 防抖后再问服务端。判断「该不该
 * 覆盖」的是 `lib/lexiconRomaji.ts` 的状态机（不是「用户碰过没有」，而是「这个值是不是
 * 系统写的」）——旧实现用 `romajiTouched` 一个布尔，首次自动生成就把自己锁死了。
 *
 * 为什么所有状态都在这里而不是组件里：`store.svelte.ts` 与 `ReviewView.svelte`
 * 有行数预算（红线 11），这一层一行都不加它们。
 */

import { api, type LexiconCard, type LexiconExample, type LexiconPayload } from './api';
import type { LexiconMeaningMode } from './lexiconApi';
export type { LexiconMeaningMode };
import { filmName, filmNames } from './filmName.ts';
import { isKanaOnly, kanaToRomaji } from './lexiconKana';
import { isDue } from './lexiconSrs';
import { audioPref, captureClipForCue } from './lexiconAudio.svelte';
import {
  exportSavePlan,
  type ExportFormat,
  type HtmlTheme,
} from './lexiconExport';
import {
  acceptAutoRomaji,
  applyManualRomaji,
  createRomajiState,
  duplicateMessage,
  findDuplicate,
  planRomajiForTerm,
  shouldApplyRomaji,
  type LexiconDuplicateHint,
  type RomajiState,
} from './lexiconRomaji';

/** 重词预警文案 / 0ms 重词查询（弹窗、速记条与单测共用一处实现）。 */
export { duplicateMessage, findDuplicate };
export type { LexiconDuplicateHint };
import { app, loadTtsVoices, play, speakTextTagged, stopTts, toast, translationAt, tts } from './store.svelte';

/** 选区快照的有效期：5 分钟（执行方案 §2.4）。 */
export const SELECTION_TTL_MS = 5 * 60 * 1000;

import {
  addDraftExample as addDraftExampleToDraft,
  draftToCard as draftToCardPure,
  emptyDraft,
  resolveEncounterMeaning,
  syncActiveExample as syncActiveExampleOnDraft,
  toggleCueExample as toggleCueExampleOnDraft,
  type CueExampleMeta,
  type LexiconDraft,
} from './lexiconDraft';
export type { CueExampleMeta, LexiconDraft };

/** 例句池里正在编辑的一条（供旧版单例句字段兼容）。 */
export interface LexiconExampleDraftChange {
  index: number;
  jp: string;
  zh: string;
  source: string;
}

export type LexiconMode = 'cue' | 'new' | 'edit';

/** 页内筛选（P1 升级）：全部 / 今日待复习 / 高频 ×2 / 待补释义 / 近 7 天。 */
export type LexiconFilter = 'all' | 'due' | 'repeated' | 'incomplete' | 'recent';
/** 排序口径：与后端 `core.lexicon.SEARCH_SORTS` 一致。 */
export type LexiconSort = 'updated_desc' | 'created_desc' | 'romaji_asc' | 'missing_meaning_first';
/** 展示模式：卡片网格 / 紧凑列表。 */
export type LexiconViewMode = 'grid' | 'list';
/** 背诵遮罩：正常 / 遮中文 / 遮日语。 */
export type LexiconMask = 'off' | 'meaning' | 'term';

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
  /** 这张卡是从哪一句打开的（右键哪句就记哪句，不再跟着 `play.selected` 漂）。 */
  captureIndex: number;
  /** 罗马音自动生成状态机（`lib/lexiconRomaji.ts`）：谁是自动值、用户是否接管。 */
  romaji: RomajiState;
  /** 录入期的 0ms 重词预警（命中已有卡时给横幅用）。 */
  duplicate: LexiconDuplicateHint | null;
  /** 衍生词块的母卡（`parent_id`）：收录时带上是「顺手记衍生」。 */
  parentId: string;
  /** 保存后顺手双向关联的目标词条 id（不进 LexiconDraft）。 */
  pendingRelatedId: string;
  /** 折叠区「例句与备注」是否展开。 */
  examplesOpen: boolean;
  /** 「体检」面板（近形重复 + 缺释义 + 合并候选）。 */
  healthOpen: boolean;
  healthBusy: boolean;
  healthRows: NearFormRow[];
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
  /** 标签筛选（空串 = 全部）。 */
  tag: string;
  hits: string[] | null;
  searching: boolean;
  /** 首次进入页面后是否已经拉过全量（用于「不闪空态」）。 */
  ready: boolean;
  /** P0-4：独立 50 步撤销栈状态。 */
  canUndo: boolean;
  canRedo: boolean;
  undoLabel: string;
  redoLabel: string;
  /** P1：多选模式与选中 id。 */
  selecting: boolean;
  selectedIds: string[];
  /** 全局标签管理弹窗开关（核对台收录弹窗与词库页共用）。 */
  tagManagerOpen: boolean;
  /** P1：右侧详情抽屉当前卡片 id。 */
  drawerId: string;
  /** P4：体检原声统计。 */
  audioStats: { clips: number; total_bytes: number; referenced: number; orphans: number } | null;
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
  captureIndex: -1,
  romaji: createRomajiState(),
  duplicate: null,
  parentId: '',
  pendingRelatedId: '',
  examplesOpen: false,
  healthOpen: false,
  healthBusy: false,
  healthRows: [],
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
  tag: '',
  hits: null,
  searching: false,
  ready: false,
  canUndo: false,
  canRedo: false,
  undoLabel: '',
  redoLabel: '',
  selecting: false,
  selectedIds: [],
  tagManagerOpen: false,
  drawerId: '',
  audioStats: null,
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

/** 同步撤销栈状态（每次写接口响应里都会带）。 */
export function applyLexiconHistory(history: {
  can_undo?: boolean;
  can_redo?: boolean;
  undo_label?: string;
  redo_label?: string;
} | null | undefined): void {
  if (!history) return;
  lexicon.canUndo = Boolean(history.can_undo);
  lexicon.canRedo = Boolean(history.can_redo);
  lexicon.undoLabel = String(history.undo_label ?? '');
  lexicon.redoLabel = String(history.redo_label ?? '');
}

/** 撤销词库上一步操作（词库页 ⌘Z 走这里，不碰字幕历史）。 */
export async function undoLexicon(): Promise<void> {
  try {
    const data = await api.undoLexicon();
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(data.ok ? `已撤回：${data.label || '词库操作'}` : '没有可撤回的词库操作', data.ok ? 'info' : 'warn');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 重做词库上一步被撤回的操作。 */
export async function redoLexicon(): Promise<void> {
  try {
    const data = await api.redoLexicon();
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(data.ok ? `已重做：${data.label || '词库操作'}` : '没有可重做的词库操作', data.ok ? 'info' : 'warn');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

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
    if (data.history) applyLexiconHistory(data.history);
    return data;
  } catch (err) {
    const apiErr = err as { status?: number; message?: string };
    if (apiErr?.status === 409) {
      let msg = '词库中已存在同名词条，请先合并或修改词条名';
      try {
        const parsed = JSON.parse(String(apiErr.message || ''));
        if (parsed?.detail?.code === 'term_conflict' && parsed?.detail?.message) {
          msg = `${parsed.detail.message}，不能直接重命名为重复词条`;
        }
      } catch {
        // ignore non-JSON body
      }
      toast(msg, 'warn');
      void loadLexicon(true);
      return null;
    }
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
export function openLexiconCapture(opts: { term?: string; index?: number; parentId?: string } = {}) {
  lexicon.lookupOpen = false;
  // 从核对台直接打开收录弹窗时，词库可能还没拉过：补一次，母卡选择器才有候选。
  if (!lexicon.loaded) void loadLexicon();
  const index = opts.index ?? play.selected;
  // 2026-12-13：显式记住「这张卡属于哪一句」。旧实现只存一个临时参数，组件又去读
  // `play.selected`，于是右键第 87 句、面板显示第 87 句、保存的却是第 12 句的例句。
  const cue = app.cues[index];
  const picked = (opts.term ?? recentSelection()).trim();
  const draft = emptyDraft();
  const whole = (cue?.text ?? '').trim();
  draft.term = (picked || (whole.length <= WHOLE_CUE_TERM_LIMIT ? whole : '')).slice(0, 80);
  draft.exampleJp = (cue?.text || '').slice(0, 240);
  draft.exampleZh = translationAt(index).slice(0, 240);
  draft.source = exampleSource(index);
  const cueRow = app.cues[index];
  if (draft.exampleJp.trim()) {
    draft.examples = [
      {
        jp: draft.exampleJp.slice(0, 240),
        zh: draft.exampleZh.slice(0, 240),
        source: draft.source,
        cue_start: cueRow ? Math.max(0, Number(cueRow.start) || 0) : undefined,
        cue_end: cueRow ? Math.max(0, Number(cueRow.end) || 0) : undefined,
        seen_at: Math.floor(Date.now() / 1000),
      },
    ];
  }
  lexicon.draft = draft;
  lexicon.mode = 'cue';
  lexicon.editing = null;
  lexicon.captureIndex = index;
  lexicon.parentId = String(opts.parentId || '');
  // 弹窗生命周期入口统一重置顺手关联目标，防止连续收词串台。
  lexicon.pendingRelatedId = '';
  lexicon.exampleLocked = Boolean(cue);
  lexicon.romaji = createRomajiState();
  lexicon.duplicate = null;
  lexicon.examplesOpen = false;
  lexicon.captureOpen = true;
  // 预填了词条但罗马音空着：打开就算一次（旧实现要等用户再敲一个键）。
  void primeRomaji();
}

/** 「+ 新建词条」：不绑字幕，只有词条必填。 */
export function openLexiconNew() {
  lexicon.lookupOpen = false;
  lexicon.draft = emptyDraft();
  lexicon.mode = 'new';
  lexicon.editing = null;
  lexicon.parentId = '';
  lexicon.pendingRelatedId = '';
  lexicon.captureIndex = -1;
  lexicon.exampleLocked = false;
  lexicon.romaji = createRomajiState();
  lexicon.duplicate = null;
  lexicon.examplesOpen = false;
  lexicon.captureOpen = true;
}

/** 打开弹窗时预填了词条却没读音：立刻补一次（预填常来自「整句填入」）。 */
export async function primeRomaji(): Promise<void> {
  const term = lexicon.draft.term.trim();
  if (!term || lexicon.draft.romaji.trim()) return;
  await onLexiconTermChange(term);
}

/** 从一张已有卡打开编辑弹窗（大页面 / 速查浮层共用）。 */
export function openLexiconEdit(card: LexiconCard | null | undefined) {
  if (!card?.id) return;
  lexicon.lookupOpen = false;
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
    tags: [...(card.tags ?? [])],
    // P0-1：深拷贝完整例句数组（含 cue_start/audio_clip 等扩展字段）。
    examples: (card.examples ?? []).map((item) => ({ ...item })),
  };
  lexicon.mode = 'edit';
  lexicon.editing = card;
  lexicon.captureIndex = -1;
  lexicon.parentId = String(card.parent_id || '');
  lexicon.pendingRelatedId = '';
  lexicon.exampleLocked = false;
  // 编辑时把「现有罗马音」登记成自动值：用户改词条仍会重算，但不等于他手写过。
  lexicon.romaji = createRomajiState();
  acceptAutoRomaji(lexicon.romaji, card.romaji ?? '');
  lexicon.duplicate = findDuplicate(lexicon.cards, card.term ?? '', card.id);
  lexicon.examplesOpen = Boolean(first?.jp || card.note);
  lexicon.captureOpen = true;
}

/** 「保存并继续收录下一词」：保留例句与出处（含 cue 时间戳），清空其余字段。 */
export function prepareNextCapture() {
  const keep = lexicon.draft;
  const firstEx = keep.examples?.[0];
  const hasExample = Boolean(keep.exampleJp.trim());
  lexicon.draft = {
    ...emptyDraft(),
    exampleJp: keep.exampleJp,
    exampleZh: keep.exampleZh,
    source: keep.source,
    examples: hasExample
      ? [
          {
            jp: keep.exampleJp.trim().slice(0, 240),
            zh: keep.exampleZh.trim().slice(0, 240),
            source: keep.source.trim(),
            ...(firstEx?.cue_start !== undefined ? { cue_start: firstEx.cue_start } : {}),
            ...(firstEx?.cue_end !== undefined ? { cue_end: firstEx.cue_end } : {}),
            ...(firstEx?.seen_at !== undefined ? { seen_at: firstEx.seen_at } : {}),
          },
        ]
      : [],
  };
  lexicon.romaji = createRomajiState();
  lexicon.duplicate = null;
  lexicon.pendingRelatedId = '';
}

export function closeLexiconCapture() {
  lexicon.captureOpen = false;
  lexicon.editing = null;
  lexicon.exampleLocked = false;
  lexicon.captureIndex = -1;
  lexicon.parentId = '';
  lexicon.pendingRelatedId = '';
  lexicon.duplicate = null;
}

/* ---------------------------------------------------------------- 多例句草稿（P0-1） */

/** 选中编辑弹窗里的某一条例句，并将其字段同步到输入框。 */
export function selectDraftExample(index: number): void {
  const rows = lexicon.draft.examples;
  if (index < 0 || index >= rows.length) return;
  lexicon.draft.activeExampleIdx = index;
  const picked = rows[index];
  lexicon.draft.exampleJp = picked?.jp ?? '';
  lexicon.draft.exampleZh = picked?.zh ?? '';
  lexicon.draft.source = picked?.source ?? '';
}

/** 把当前例句输入框写回 `examples[activeExampleIdx]`。 */
export function syncActiveExample(): void {
  syncActiveExampleOnDraft(lexicon.draft);
}

/** `cue` 模式勾选/取消勾选参考例句，同步维护 `examples` 与输入框。 */
export function toggleCueExample(checked: boolean, cueMeta?: CueExampleMeta): void {
  toggleCueExampleOnDraft(lexicon.draft, checked, cueMeta);
}

/** 把旧式单例句字段同步进当前例句（兼容旧弹窗的输入）。 */
export function syncDraftPrimaryExample(): void {
  syncActiveExample();
}

/** 编辑弹窗里增 / 改 / 删 / 设主例句的草稿动作（保存前只改内存，不落盘）。 */
export function addDraftExample(): void {
  addDraftExampleToDraft(lexicon.draft);
  lexicon.examplesOpen = true;
}

export function removeDraftExample(index: number): void {
  const rows = lexicon.draft.examples.slice();
  if (index < 0 || index >= rows.length) return;
  rows.splice(index, 1);
  lexicon.draft.examples = rows;
  const nextIdx = rows.length ? Math.min(index, rows.length - 1) : 0;
  lexicon.draft.activeExampleIdx = nextIdx;
  const cur = rows[nextIdx];
  lexicon.draft.exampleJp = cur?.jp ?? '';
  lexicon.draft.exampleZh = cur?.zh ?? '';
  lexicon.draft.source = cur?.source ?? '';
}

export function promoteDraftExample(index: number): void {
  const rows = lexicon.draft.examples.slice();
  if (index <= 0 || index >= rows.length) return;
  const [picked] = rows.splice(index, 1);
  rows.unshift(picked);
  lexicon.draft.examples = rows;
  lexicon.draft.activeExampleIdx = 0;
  lexicon.draft.exampleJp = picked.jp;
  lexicon.draft.exampleZh = picked.zh;
  lexicon.draft.source = picked.source;
}

export function updateDraftExample(index: number, patch: Partial<LexiconExample>): void {
  const rows = lexicon.draft.examples.slice();
  if (index < 0 || index >= rows.length) return;
  rows[index] = { ...rows[index], ...patch };
  lexicon.draft.examples = rows;
  if (index === lexicon.draft.activeExampleIdx) {
    lexicon.draft.exampleJp = rows[index].jp ?? '';
    lexicon.draft.exampleZh = rows[index].zh ?? '';
    lexicon.draft.source = rows[index].source ?? '';
  }
}

/* ---------------------------------------------------------------- 罗马音 */

let romajiTimer: ReturnType<typeof setTimeout> | null = null;

/**
 * **词条变化的唯一入口**（收录面板与编辑弹窗都走它）。
 *
 * 状态机在 `lib/lexiconRomaji.ts`：判断的是「当前值是不是系统写的」，而不是
 * 「用户有没有碰过」。于是删词重打、改词、手动清空都能正确重算，而用户手写的
 * `karada（不读shintai）` 仍然永远不会被覆盖。
 */
export async function onLexiconTermChange(term: string): Promise<void> {
  const value = String(term || '');
  lexicon.draft.term = value;
  lexicon.duplicate = findDuplicate(
    lexicon.cards,
    value,
    lexicon.mode === 'edit' ? (lexicon.editing?.id ?? '') : '',
  );
  const plan = planRomajiForTerm(
    lexicon.romaji,
    value,
    lexicon.draft.romaji,
    isKanaOnly(value.trim()),
  );
  if (!plan.compute) return;
  if (romajiTimer) clearTimeout(romajiTimer);
  if (plan.debounce <= 0) {
    await applyRomaji(value, plan.seq);
    return;
  }
  romajiTimer = setTimeout(() => {
    romajiTimer = null;
    void applyRomaji(value, plan.seq);
  }, plan.debounce);
}

/** 真正去算一次读音并写入（本地纯假名 0ms，带汉字问系统分词器）。 */
async function applyRomaji(term: string, seq: number): Promise<void> {
  const value = String(term || '').trim();
  if (!value) return;
  let romaji = '';
  if (isKanaOnly(value)) romaji = kanaToRomaji(value.normalize('NFKC'));
  if (!romaji) romaji = await fetchRomaji(value);
  if (!romaji) return;
  if (!shouldApplyRomaji(lexicon.romaji, seq, value, lexicon.draft.term, lexicon.draft.romaji)) {
    return;
  }
  lexicon.draft.romaji = romaji;
  acceptAutoRomaji(lexicon.romaji, romaji);
}

/** 用户手改罗马音：只有改成**别的非空值**才交出控制权；清空等于交还系统。 */
export function onLexiconRomajiInput(value: string): void {
  lexicon.draft.romaji = value;
  applyManualRomaji(lexicon.romaji, value);
}

/** 兼容旧名（外部脚本 / 旧组件可能还在调）：现在等价于「用户手改了一次」。 */
export function markRomajiTouched(): void {
  applyManualRomaji(lexicon.romaji, lexicon.draft.romaji);
}

/** 「↻ 重新生成」：无视当前是否手写，强制按词条重算一次。 */
export async function regenerateRomaji(): Promise<void> {
  lexicon.romaji.manual = false;
  lexicon.romaji.lastAuto = '';
  lexicon.draft.romaji = '';
  await onLexiconTermChange(lexicon.draft.term);
}

/** 旧接口：只补纯假名的本地读音（保留给页面顶部速记条）。 */
export function autofillFromTerm(): boolean {
  const draft = lexicon.draft;
  const plan = planRomajiForTerm(lexicon.romaji, draft.term, draft.romaji, true);
  if (!plan.compute) return false;
  const term = draft.term.trim();
  if (!isKanaOnly(term)) return false;
  const romaji = kanaToRomaji(term);
  if (!romaji) return false;
  draft.romaji = romaji;
  acceptAutoRomaji(lexicon.romaji, romaji);
  return true;
}

/**
 * 服务端补全（带汉字）：按序号丢弃过期回包。
 * 收敛在 :func:`applyRomaji` 里，这里保留旧签名（外部调用点还在）。
 */
export async function requestRomaji(term: string): Promise<string | null> {
  const value = String(term || '').trim();
  if (!value) return null;
  const before = lexicon.draft.romaji;
  await onLexiconTermChange(value);
  const after = lexicon.draft.romaji;
  return after !== before ? after : null;
}

/* ---------------------------------------------------------------- 保存 */

/**
 * 把草稿变成接口要的卡片形状（空字段不传：服务端会保留旧值）。
 * `id` 必须带上，否则改词条文字会新建一张卡。
 */
export function draftToCard(draft: LexiconDraft, id = ''): Partial<LexiconCard> {
  return draftToCardPure(draft, id, lexicon.parentId);
}

/**
 * 保存后的一句话反馈（新建 / 编辑 / **再次遇见** 三种口径分开说）。
 *
 * 用户实测的痛点：`ゆっくり` 第二次收录时界面只回一句「已收录」，看不出
 * 「又遇见了一次、老例句还在」——于是不敢再收，怕覆盖。
 */
export function saveBanner(
  action: string,
  term: string,
  encounters?: number,
  addedExamples?: number,
): string {
  if (action === 'encountered') {
    const times = Math.max(2, Number(encounters ?? 2));
    const tail = addedExamples ? ' · 已追加本句例句' : ' · 老例句保留';
    return `再次遇见「${term}」（第 ${times} 次）${tail}`;
  }
  return `已收录「${term}」`;
}

/** 保存当前草稿（`keepOpen` = 保存并继续收录下一词）。 */
export async function saveLexiconDraft(keepOpen = false): Promise<LexiconCard | null> {
  if (lexicon.saving) return null;
  const editing = lexicon.editing;
  const wasEdit = lexicon.mode === 'edit';
  if (wasEdit && lexicon.duplicate?.kind === 'exact') {
    toast(`词库中已存在「${lexicon.duplicate.term}」，不能直接重命名为重复词条`, 'warn');
    return null;
  }
  if (wasEdit || lexicon.draft.examples.length > 0) syncActiveExample();
  const card: Partial<LexiconCard> & { meaning_mode?: LexiconMeaningMode } = draftToCard(
    lexicon.draft,
    wasEdit ? (editing?.id ?? '') : '',
  );
  if (lexicon.mode === 'cue' && lexicon.duplicate?.kind === 'exact') {
    const existing = lexicon.cards.find((item) => item.id === lexicon.duplicate?.id);
    const existingMeaning = String(existing?.meaning ?? '').trim();
    if (existingMeaning) {
      const resolved = resolveEncounterMeaning(lexicon.draft.meaning, existingMeaning);
      card.meaning_mode = resolved.meaning_mode;
      if (resolved.meaning !== undefined) card.meaning = resolved.meaning;
      else delete card.meaning;
    } else {
      // 旧卡原本没有释义：用户这次新填了就直接写入
      card.meaning_mode = 'replace';
    }
  }
  if (!card.term) {
    toast('先填一个词条再保存', 'warn');
    return null;
  }
  const wasLoaded = lexicon.loaded;
  lexicon.saving = true;
  try {
    const cue = lexicon.mode === 'cue' ? app.cues[lexicon.captureIndex] : undefined;
    const wantClip =
      Boolean(cue) &&
      audioPref.capture &&
      !wasEdit &&
      Boolean(card.examples?.length) &&
      Number.isFinite(Number(cue?.start)) &&
      Number.isFinite(Number(cue?.end));
    let audioClip = '';
    if (wantClip && cue) {
      try {
        audioClip = await captureClipForCue(
          lexicon.duplicate?.id ?? '',
          Number(cue.start),
          Number(cue.end),
        );
        if (audioClip && card.examples?.[0]) card.examples[0] = { ...card.examples[0], audio_clip: audioClip };
      } catch {
        // 原声是加分项：裁剪失败（无音轨 / ffmpeg 不可用）不打断收录。
      }
    }
    const data = await api.saveLexiconCard(card);
    applyLexiconHistory((data as { history?: any }).history);
    const saved = data.card as LexiconCard;
    if (saved) {
      patchCard(saved);
      // 冷启动后只存了一条时，内存里可能只有这一条：悄悄拉回全量（2026-12-11 报障）。
      if (!wasLoaded) void loadLexicon(true);
      const pendingRel = lexicon.pendingRelatedId;
      lexicon.pendingRelatedId = '';
      if (pendingRel && pendingRel !== saved.id) {
        try {
          await linkLexiconRelated(saved.id, pendingRel);
        } catch {
          // 顺手关联失败不影响已保存词条
        }
      }
    }
    const action = saved?.action ?? (wasEdit ? 'updated' : 'created');
    const label = saved?.term ?? card.term;
    if (keepOpen && !wasEdit) {
      prepareNextCapture();
      toast(`${saveBanner(action, label, saved?.encounters, saved?.added_examples)} · 接着说下一个词`);
    } else {
      lexicon.captureOpen = false;
      lexicon.editing = null;
      toast(
        wasEdit
          ? `已更新「${label}」`
          : `${saveBanner(action, label, saved?.encounters, saved?.added_examples)}（⌘Z 可撤回）`,
      );
    }
    return saved;
  } catch (err) {
    const apiErr = err as { status?: number; message?: string };
    if (apiErr?.status === 409) {
      let msg = '词库中已存在同名词条，请先合并或修改词条名';
      try {
        const parsed = JSON.parse(String(apiErr.message || ''));
        if (parsed?.detail?.code === 'term_conflict' && parsed?.detail?.message) {
          msg = `${parsed.detail.message}，不能直接重命名为重复词条`;
        }
      } catch {
        // ignore non-JSON body
      }
      toast(msg, 'warn');
      void loadLexicon(true);
      return null;
    }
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

/** 供复习台 / 抽屉等组件同步单卡（单卡评分后乐观更新，不全量重载）。 */
export function patchLexiconCard(saved: LexiconCard): void {
  patchCard(saved);
}

/** 朗读任意一段日语文本（例句 / 挖空），与卡 TTS 同一路由。 */
export async function speakLexiconText(text: string, tag: string): Promise<void> {
  const value = String(text ?? '').trim();
  if (!value) return;
  if (tts.tag === tag && (tts.playing || tts.loading)) {
    stopTts();
    return;
  }
  if (!tts.loaded) await loadTtsVoices();
  await speakTextTagged(value, tag);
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
    applyLexiconHistory((data as { history?: any }).history);
    lexicon.cards = lexicon.cards.filter((item) => item.id !== id);
    lexicon.selectedIds = lexicon.selectedIds.filter((hit) => hit !== id);
    if (lexicon.drawerId === id) lexicon.drawerId = '';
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

/* ---------------------------------------------------------------- 体检 */

/** 跑一次体检：找出近形重复候选（纯本地比对，不联网）。 */
export async function runLexiconHealth(): Promise<void> {
  lexicon.healthOpen = true;
  lexicon.healthBusy = true;
  try {
    const [data, audio] = await Promise.all([
      api.lexiconNearForms({ limit: 40 }),
      api.lexiconAudioStats().catch(() => null),
    ]);
    lexicon.healthRows = data.items;
    lexicon.audioStats = audio ? {
      clips: audio.clips,
      total_bytes: audio.total_bytes,
      referenced: audio.referenced,
      orphans: audio.orphans,
    } : null;
  } catch (err) {
    toast((err as Error).message, 'error');
    lexicon.healthRows = [];
  } finally {
    lexicon.healthBusy = false;
  }
}

export async function sweepLexiconOrphanAudio(): Promise<void> {
  try {
    const res = await api.sweepLexiconAudio();
    lexicon.audioStats = {
      clips: res.clips,
      total_bytes: res.total_bytes,
      referenced: res.referenced,
      orphans: res.orphans,
    };
    toast(res.removed ? `已清理 ${res.removed} 个孤儿原声切片` : '没有待清理的孤儿原声切片');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export function closeLexiconHealth(): void {
  lexicon.healthOpen = false;
}

/**
 * 合并两个词条：保留 `keepId` 那张，把另一张的例句与遇见次数叠加过去。
 *
 * 「保留较长 / 标准的那条」由用户选（界面给两个按钮），这里只执行。
 * 合并是**有损**的，所以前端必须先走 `confirmSheet`。
 */
export async function mergeLexiconCards(
  keepId: string,
  dropId: string,
): Promise<boolean> {
  const keep = lexicon.cards.find((item) => item.id === keepId);
  const drop = lexicon.cards.find((item) => item.id === dropId);
  if (!keep || !drop) return false;
  try {
    const data = await api.mergeLexicon(keep.id, drop.id);
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    if (lexicon.drawerId === drop.id) lexicon.drawerId = keep.id;
    toast(`已把「${drop.term}」并进「${keep.term}」（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 把两张卡设为「关联词」（不改内容，只建立横向关系）。 */
export async function relateLexiconCards(aId: string, bId: string): Promise<boolean> {
  const a = lexicon.cards.find((item) => item.id === aId);
  const b = lexicon.cards.find((item) => item.id === bId);
  if (!a || !b) return false;
  try {
    const data = await api.lexiconFamilyLink({ action: 'related', a_id: a.id, b_id: b.id });
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(`已把「${a.term}」与「${b.term}」设为关联词（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 一条近形重复候选（旧体检 / 词族提示共用）。 */
export interface NearFormRow {
  left_id: string;
  left_term: string;
  right_id: string;
  right_term: string;
  similarity: number;
  prefix: boolean;
}

/* ---------------------------------------------------------------- 复习兼容接口 */

/** 兼容旧调用：打开沉浸式复习台（旧弹窗已在下线）。 */
export function openLexiconReview(scope: 'all' | 'repeated' | 'family' = 'all'): void {
  lexicon.drawerId = '';
  void import('./lexiconReviewStore.svelte').then((mod) => mod.openReviewStage(scope === 'repeated' ? 'repeated' : 'due'));
}

/**
 * 一张卡的 TTS 播放标识（`lex:<id>`）。
 *
 * 与 `lib/store.svelte.ts` 的 `tts.tag` 配套：`speakTextTagged()` 用 `index=-2`
 * 表示「这段文字不属于字幕表」，靠 `tag` 区分是谁在播。导出成函数，是为了让
 * `LexiconView` 判断「这张卡在播吗」时不必自己拼字符串（拼错就永远不亮）。
 */
export function cardTtsTag(id: string): string {
  return `lex:${id}`;
}

/**
 * 朗读一张卡的词条——**与核对台同一套 TTS**（2026-12-14 T3）。
 *
 * 旧实现走 `lexiconReview.ts:speakJapanese()`（浏览器原生 `speechSynthesis`）：
 * 音色生硬、无视用户在核对台选的克隆音色（OmniVoice）与语速 `tts.speed`，
 * 同一个词在两处听起来像两个人念的。现在统一走 `store` 的
 * `loadTtsVoices()` + `speakTextTagged()`，再点同一张卡即停。
 */
export async function speakCard(card: LexiconCard | null | undefined): Promise<void> {
  if (!card?.term) return;
  const tag = cardTtsTag(card.id);
  // 正在播 / 正在生成这一张：再点一次是「停」，不是「重播」。
  if (tts.tag === tag && (tts.playing || tts.loading)) {
    stopTts();
    return;
  }
  // 没进过核对台时音色列表是空的，`speakText` 会误报「还没有可用音色」——
  // 先补齐音色表，再交给它按当前默认音色（系统语音或克隆音色）朗读。
  if (!tts.loaded) await loadTtsVoices();
  await speakTextTagged(card.term, tag);
}

/* ---------------------------------------------------------------- 词族（衍生词块） */

/** `parent_id → 子卡 id 列表`（按 `updated_at` 降序），给「衍生 N」角标用。 */
export function familyIndex(cards: LexiconCard[] = lexicon.cards): Record<string, string[]> {
  const index: Record<string, { stamp: number; id: string }[]> = {};
  for (const card of cards) {
    const parent = String(card.parent_id ?? '').trim();
    if (!parent) continue;
    (index[parent] ??= []).push({ stamp: Number(card.updated_at || 0), id: card.id });
  }
  const out: Record<string, string[]> = {};
  for (const [key, rows] of Object.entries(index)) {
    out[key] = rows.sort((a, b) => b.stamp - a.stamp).map((row) => row.id);
  }
  return out;
}

/**
 * 按词族归组后的行序列（`byFamily` 视图用）：母卡在前、衍生卡紧随其后。
 *
 * 没有 `parent_id` 的卡按原顺序单独成行；`parent_id` 指向的母卡不在当前
 * 视图里（被筛掉了）时，衍生卡也自己成行——绝不会因为筛选而"消失"。
 */
export function segmentFamily(
  rows: LexiconCard[],
  byFamily: boolean,
): { card: LexiconCard; depth: number; parentTerm: string }[] {
  if (!byFamily) return rows.map((card) => ({ card, depth: 0, parentTerm: '' }));
  const byId = new Map(rows.map((card) => [card.id, card]));
  const children: Record<string, LexiconCard[]> = {};
  const roots: LexiconCard[] = [];
  for (const card of rows) {
    const parent = String(card.parent_id ?? '').trim();
    if (parent && byId.has(parent) && parent !== card.id) {
      (children[parent] ??= []).push(card);
    } else {
      roots.push(card);
    }
  }
  const out: { card: LexiconCard; depth: number; parentTerm: string }[] = [];
  const walk = (card: LexiconCard, depth: number, parentTerm: string) => {
    // 深度上限 4：防「A 衍生自 B、B 又衍生自 A」的脏数据把渲染拖成环。
    if (depth > 4) return;
    out.push({ card, depth, parentTerm });
    for (const child of children[card.id] ?? []) walk(child, depth + 1, card.term);
  };
  for (const card of roots) walk(card, 0, '');
  return out;
}

/** 一张卡有没有衍生子卡（角标 `衍生 N`）。 */
export function hasFamily(card: LexiconCard, index: Record<string, string[]>): boolean {
  return Boolean(index[card.id]?.length);
}

/** 打开「+ 添衍生词块」：预填母卡关系，例句不继承（衍生语块通常来自另一句）。 */
export function captureDerivedFrom(card: LexiconCard): void {
  if (!card?.id) return;
  openLexiconCapture({ parentId: card.id, term: '' });
  lexicon.draft.exampleJp = '';
  lexicon.draft.exampleZh = '';
  lexicon.draft.source = '';
  lexicon.exampleLocked = false;
  lexicon.examplesOpen = false;
}

/** 新建 / 编辑弹窗里选择「所属母卡（词族）」；空串 = 不归属 / 解绑。 */
export function setLexiconDraftParent(parentId: string): void {
  lexicon.parentId = String(parentId || '');
}

/** 词族母卡候选：排除自己与自己的后代（防成环）。 */
export function lexiconParentCandidates(cardId = ''): LexiconCard[] {
  if (!cardId) return lexicon.cards;
  const blocked = new Set<string>([cardId]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const card of lexicon.cards) {
      const parent = String(card.parent_id ?? '').trim();
      if (parent && blocked.has(parent) && !blocked.has(card.id)) {
        blocked.add(card.id);
        grew = true;
      }
    }
  }
  return lexicon.cards.filter((card) => !blocked.has(card.id));
}

/** 一键忽略当前全部潜在词族建议（单次落盘 + 一步撤销）。 */
export async function ignoreAllFamilySuggestions(): Promise<boolean> {
  try {
    const data = await api.lexiconFamilyIgnoreAll();
    applyLexiconHistory(data.history);
    toast(`已忽略全部 ${Number(data.ignored ?? 0)} 条潜在词族建议（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 标签重命名 / 合并（目标已存在即自动合并去重）。 */
export async function renameLexiconTag(oldTag: string, newTag: string): Promise<boolean> {
  const from = String(oldTag || '').trim();
  const to = String(newTag || '').trim();
  if (!from || !to) {
    toast('标签不能为空', 'warn');
    return false;
  }
  if (from === to) return false;
  try {
    const data = await api.renameLexiconTag(from, to);
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    if (lexicon.tag === from) lexicon.tag = to;
    const n = Number(data.count ?? 0);
    if (n > 0) {
      toast(`已把标签「${from}」重命名为「${to}」（影响 ${n} 张）`, 'info', {
        label: '撤回',
        run: () => void undoLexicon(),
      });
    } else {
      toast(`没有词条使用标签「${from}」`);
    }
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export function openLexiconTagManager(): void {
  lexicon.tagManagerOpen = true;
}

/** 全局删除标签（从所有卡上移除）。 */
export async function deleteLexiconTag(tag: string): Promise<boolean> {
  const value = String(tag || '').trim();
  if (!value) return false;
  try {
    const data = await api.deleteLexiconTag(value);
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    if (lexicon.tag === value) lexicon.tag = '';
    toast(`已删除标签「${value}」（影响 ${Number(data.count ?? 0)} 张）`, 'info', {
      label: '撤回',
      run: () => void undoLexicon(),
    });
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 新建词族：创建母卡，并可选顺手创建第一张衍生子卡。 */
export async function createLexiconFamily(input: {
  term: string;
  romaji?: string;
  meaning?: string;
  childTerm?: string;
}): Promise<LexiconCard | null> {
  const term = String(input.term || '').trim();
  if (!term) {
    toast('先填母卡词条', 'warn');
    return null;
  }
  try {
    const parentRes = await api.saveLexiconCard({
      term,
      ...(input.romaji?.trim() ? { romaji: input.romaji.trim() } : {}),
      ...(input.meaning?.trim() ? { meaning: input.meaning.trim() } : {}),
    });
    applyLexiconHistory((parentRes as { history?: any }).history);
    const parent = parentRes.card as LexiconCard;
    if (parent) patchCard(parent);
    const childTerm = String(input.childTerm || '').trim();
    if (parent && childTerm) {
      const childRes = await api.saveLexiconCard({ term: childTerm, parent_id: parent.id });
      applyLexiconHistory((childRes as { history?: any }).history);
      if (childRes.card) patchCard(childRes.card as LexiconCard);
    }
    await loadLexicon(true);
    toast(childTerm ? `已新建词族「${term}」与子卡「${childTerm}」` : `已新建词族母卡「${term}」，可继续添子卡`);
    return parent;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  }
}

/** 一张卡的来源影片名（`GVH-710_restored 00:29:40` → `GVH-710_restored`）。 */
export function sourceFilm(card: LexiconCard): string {
  // 口径只有 `lib/filmName.ts` 一处（与后端 `core.lexicon_ops.film_name` 同一张正则表）。
  // 旧实现只看 `examples[0]`、只剥 HH:MM:SS、不剥 `.mp4`，于是同一部片裂成多个来源。
  for (const example of card.examples ?? []) {
    const name = filmName(example?.source);
    if (name) return name;
  }
  return '';
}

/** 一张卡涉及的全部影片名（去重）：一张卡可能跨两部片，筛选时任一部命中即可。 */
export function cardFilms(card: LexiconCard): string[] {
  return filmNames((card.examples ?? []).map((example) => example?.source));
}

/** 词库里出现过的影片名（按词条数降序），给来源筛选下拉用。 */
export function lexiconSourceOptions(cards: LexiconCard[] = lexicon.cards): { source: string; count: number }[] {
  const counts: Record<string, number> = {};
  for (const card of cards) {
    for (const film of cardFilms(card)) counts[film] = (counts[film] ?? 0) + 1;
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

export function setLexiconTag(value: string): void {
  lexicon.tag = value;
}

/** 词库里出现过的标签（按词条数降序），给标签筛选下拉用。 */
export function lexiconTagOptions(cards: LexiconCard[] = lexicon.cards): { tag: string; count: number }[] {
  const counts: Record<string, number> = {};
  for (const card of cards) {
    for (const tag of card.tags ?? []) {
      const value = String(tag ?? '').trim();
      if (value) counts[value] = (counts[value] ?? 0) + 1;
    }
  }
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([tag, count]) => ({ tag, count }));
}

/** 今日到期数（三视角「复习」徽标用）。 */
export function dueCardCount(cards: LexiconCard[] = lexicon.cards): number {
  const now = Date.now() / 1000;
  return cards.filter((card) => isDue(card, now)).length;
}

/* ---------------------------------------------------------------- 多选 / 详情抽屉（P1） */

export function toggleSelecting(): void {
  lexicon.selecting = !lexicon.selecting;
  if (!lexicon.selecting) lexicon.selectedIds = [];
}

export function toggleSelectCard(id: string, ordered?: string[], event?: Pick<MouseEvent, 'shiftKey'>): void {
  const current = lexicon.selectedIds;
  if (event?.shiftKey && current.length && ordered?.length) {
    const anchor = current[current.length - 1];
    const from = ordered.indexOf(anchor);
    const to = ordered.indexOf(id);
    if (from >= 0 && to >= 0) {
      const [start, end] = from <= to ? [from, to] : [to, from];
      lexicon.selectedIds = Array.from(new Set([...current, ...ordered.slice(start, end + 1)]));
      return;
    }
  }
  lexicon.selectedIds = current.includes(id)
    ? current.filter((hit) => hit !== id)
    : [...current, id];
}

export function selectAllVisible(ids: string[]): void {
  const allSelected = ids.length > 0 && ids.every((id) => lexicon.selectedIds.includes(id));
  lexicon.selectedIds = allSelected ? [] : [...ids];
}

export function clearSelection(): void {
  lexicon.selectedIds = [];
}

export function openLexiconDrawer(id: string): void {
  lexicon.drawerId = id;
}

export function closeLexiconDrawer(): void {
  lexicon.drawerId = '';
}

export function toggleLexiconDrawer(id: string): void {
  lexicon.drawerId = lexicon.drawerId === id ? '' : id;
}

/** 保存从详情抽屉 / 编辑处返回的单卡（共享内存内同步）。 */
export function syncCard(card: LexiconCard): void {
  patchCard(card);
}

/** 详情抽屉：保存词条字段（释义 / 笔记 / 罗马音 / 标签）。 */
export async function saveCardFields(
  card: LexiconCard,
  patch: Partial<LexiconCard>,
): Promise<LexiconCard | null> {
  try {
    const data = await api.saveLexiconCard({ ...patch, id: card.id, term: patch.term ?? card.term });
    applyLexiconHistory((data as { history?: any }).history);
    patchCard(data.card);
    return data.card;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  }
}

/** 设置 / 解绑母卡（P2）：child 挂到 parent，空 parent 解绑。 */
export async function linkLexiconParent(childId: string, parentId: string): Promise<boolean> {
  try {
    const data = await api.lexiconFamilyLink({ action: parentId ? 'parent' : 'unparent', a_id: childId, b_id: parentId });
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(parentId ? '已设置词族母卡（⌘Z 可撤回）' : '已解绑母卡（⌘Z 可撤回）');
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 横向关联词：双向维护 related_ids，remove=true 解绑。 */
export async function linkLexiconRelated(aId: string, bId: string, remove = false): Promise<boolean> {
  try {
    const data = await api.lexiconFamilyLink({ action: remove ? 'unrelate' : 'related', a_id: aId, b_id: bId });
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(remove ? '已移除横向关联（⌘Z 可撤回）' : '已建立横向关联（⌘Z 可撤回）');
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 忽略一条词族建议。 */
export async function ignoreFamilySuggestion(leftId: string, rightId: string): Promise<boolean> {
  try {
    const data = await api.lexiconFamilyIgnore(leftId, rightId);
    applyLexiconHistory(data.history);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 恢复一条母卡关系（撤销用：linkLexiconParent 的空 parent）。 */

/** 保存一张卡的全部例句数组（详情抽屉时间线用）。 */
export async function saveCardExamples(card: LexiconCard, examples: LexiconExample[]): Promise<boolean> {
  try {
    const data = await api.saveLexiconCard({ id: card.id, term: card.term, examples });
    applyLexiconHistory((data as { history?: any }).history);
    patchCard(data.card);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 批量删除（一次写盘、一步撤销）。 */
export async function batchDeleteLexicon(ids: string[]): Promise<boolean> {
  if (!ids.length) return false;
  try {
    const data = await api.batchDeleteLexicon(ids);
    applyLexiconHistory(data.history);
    const gone = new Set(ids);
    lexicon.cards = lexicon.cards.filter((card) => !gone.has(card.id));
    lexicon.selectedIds = lexicon.selectedIds.filter((id) => !gone.has(id));
    if (gone.has(lexicon.drawerId)) lexicon.drawerId = '';
    toast(`已删除 ${ids.length} 张（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 批量打标签（加 / 去，一次写盘、一步撤销）。 */
export async function batchTagLexicon(
  ids: string[],
  add: string[] = [],
  remove: string[] = [],
): Promise<boolean> {
  if (!ids.length || (!add.length && !remove.length)) return false;
  try {
    const data = await api.batchTagLexicon({ ids, add_tags: add, remove_tags: remove });
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(`已更新 ${data.count ?? ids.length} 张的标签（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 批量设为词族（挂到指定母卡）。 */
export async function batchGroupLexicon(parentId: string, childIds: string[]): Promise<boolean> {
  if (!parentId || !childIds.length) return false;
  try {
    const data = await api.lexiconFamilyLink({ action: 'batch', parent_id: parentId, child_ids: childIds });
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(`已把 ${childIds.length} 个词条挂进词族（⌘Z 可撤回）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 括号标签批量转正（一键清理『【...】』）。 */
export async function migrateBracketTags(): Promise<boolean> {
  try {
    const data = await api.migrateBracketTags();
    applyLexiconHistory(data.history);
    await loadLexicon(true);
    toast(data.count ? `已转正 ${data.count} 条词的括号标签（⌘Z 可撤回）` : '没有需要转正的括号标签');
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export interface ExportSubsetResult {
  path: string;
  format: ExportFormat;
  count: number;
  bytes: number;
  audio_count: number;
  audio_missing: number;
  theme: string;
}

/** 导出当前已选 / 指定子集到文件（正文只落磁盘 0600，绝不出 HTTP）。 */
export async function exportLexiconSubset(opts: {
  ids: string[] | null;
  format?: ExportFormat;
  html_theme?: HtmlTheme;
  embed_audio?: boolean;
}): Promise<ExportSubsetResult | null> {
  if (lexicon.exporting) return null;
  const format = opts.format ?? 'html';
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return null;
  }
  const plan = exportSavePlan(format);
  const suggested = lastExportDir ? `${lastExportDir}/${plan.defaultName}` : plan.defaultName;
  const picked = await bridge.pickSavePath(suggested, plan.filters, '导出个人词库');
  if (!picked) return null;
  lexicon.exporting = true;
  try {
    const data = await api.exportLexiconPost({
      format,
      out: picked,
      card_ids: opts.ids,
      html_theme: opts.html_theme,
      embed_audio: opts.embed_audio,
    });
    const path = String(data.path || picked);
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    if (cut > 0) lastExportDir = path.slice(0, cut);
    const count = Number(data.count ?? 0);
    if (format === 'html') {
      toast(
        `已导出 ${count} 张交互式 HTML 复习包`,
        'info',
        { label: '在默认浏览器打开', run: () => void window.kikusub?.openPath?.(path) },
      );
    } else {
      toast(
        `已导出 ${count} 张词库（${path}）`,
        'info',
        { label: '在访达中显示', run: () => void window.kikusub?.revealInFinder?.(path) },
      );
    }
    return {
      path,
      format,
      count,
      bytes: Number(data.bytes ?? 0),
      audio_count: Number(data.audio_count ?? 0),
      audio_missing: Number(data.audio_missing ?? 0),
      theme: String(data.theme ?? ''),
    };
  } catch (err) {
    toast(`导出失败：${(err as Error).message}`, 'error');
    return null;
  } finally {
    lexicon.exporting = false;
  }
}

/** 同步离线 HTML 导出的复习进度（幂等、防旧进度倒灌、单次写盘可撤回）。 */
export async function importLexiconReviewProgress(
  records: Record<string, unknown>[],
): Promise<{ matched: number; updated: number; skipped: number } | null> {
  try {
    const data = await api.importLexiconProgress({ records });
    applyLexiconHistory(data.history);
    if (data.updated > 0) await loadLexicon(true);
    toast(
      data.updated > 0
        ? `已同步离线复习进度：更新 ${data.updated} 张（匹配 ${data.matched} 张，⌘Z 可撤回）`
        : `已是最新复习进度（匹配 ${data.matched} 张，未产生覆盖）`,
    );
    return {
      matched: Number(data.matched ?? 0),
      updated: Number(data.updated ?? 0),
      skipped: Number(data.skipped ?? 0),
    };
  } catch (err) {
    toast(`同步复习进度失败：${(err as Error).message}`, 'error');
    return null;
  }
}

/** 当前该显示哪些卡（纯函数，给组件算 `$derived`）。 */
export function visibleLexiconCards(): LexiconCard[] {
  const base = lexicon.hits
    ? (lexicon.hits
        .map((id) => lexicon.cards.find((card) => card.id === id))
        .filter(Boolean) as LexiconCard[])
    : [...lexicon.cards];
  const now = Date.now() / 1000;
  const scoped = base.filter(
    (card) =>
      (!lexicon.source || cardFilms(card).includes(lexicon.source)) &&
      (!lexicon.tag || (card.tags ?? []).includes(lexicon.tag)),
  );
  const filtered =
    lexicon.filter === 'all'
      ? scoped
      : lexicon.filter === 'due'
        ? scoped.filter((card) => isDue(card, now))
        : lexicon.filter === 'repeated'
          ? scoped.filter((card) => Number(card.encounters ?? 1) >= 2)
          : lexicon.filter === 'incomplete'
            ? scoped.filter(isIncomplete)
            : scoped.filter((card) => now - Number(card.created_at || 0) <= 7 * 86400);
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
    // 一部片一张票：同一张卡在同一部片里出现 3 次，不该把「来源片数」撑成 3。
    // 口径与 `core.lexicon_ops.lexicon_stats` 的 `seen` 集合一致。
    for (const film of cardFilms(card)) sources[film] = (sources[film] ?? 0) + 1;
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
  lexicon.lookupOpen = false;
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
  if (lexicon.captureOpen || lexicon.importOpen) return;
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
