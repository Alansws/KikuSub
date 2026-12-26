/**
 * 翻译风格记忆库的前端状态与动作（2026-12-11）。
 *
 * 三块闭环都收在这一层，组件只负责渲染：
 *
 * 1. **零摩擦采集**：核对台一句「记入风格校准」（`captureCurrentCue` 读 `ai_initial`
 *    与当前译文对比）、全片收割抽屉（`harvest`）；入库后立刻刷新内存与统计；
 * 2. **管理页**：三元组 / 分组 / 词偏好的增删改与预览；
 * 3. **复利蒸馏**：把当前分组的三元组打包成外部模型可读的元提示词（`distill`）。
 *
 * 为什么不写进 `store.svelte.ts`：那个文件有行数预算（红线 11），而这里只服务
 * 风格库页面与核对台的两颗按钮。`ai_initial` 从 `app.translations[lang]` 读——
 * 它是会话快照的一部分，不需要额外请求。
 */

import {
  api,
  type StyleCandidate,
  type StyleExample,
  type StyleProfile,
  type StyleStats,
  type StyleTermPref,
} from './api';
import { loadPrompts, prompts, promptSelectedId } from './promptStore.svelte';
import {
  createPromptTemplate,
  savePromptTemplate,
  selectPromptTemplate,
} from './promptStore.svelte';
import { app, play, toast, translationAt, updateTranslation } from './store.svelte';
import { isAiInitialSourceValid } from './translationBase';
import {
  buildHarvestCuratePrompt,
  formatStyleExamplesForCopy,
  idsInRange,
  partitionInheritedTermPrefs,
  normalizeForMatch,
  parseCuratedReply,
  selectAllState,
  styleListRows,
  type StyleCopyRow,
  type StyleFilterKey,
  type StyleSortKey,
} from './styleList';
// `StyleHistory` 直接从接口模块取：`api.ts` 顶在行数预算上，再导一个类型就得加行。
import type { StyleHistory } from './styleMemoryApi';

export interface StyleDraft {
  id: string;
  jp: string;
  bad_zh: string;
  good_zh: string;
  reason: string;
  terms: string;
  pinned: boolean;
  source: string;
  profile: string;
}

const EMPTY_STATS: StyleStats = {
  examples: 0,
  pinned: 0,
  term_prefs: 0,
  profiles: 1,
  films: 0,
  avg_pass_rate: 0,
  recent_pass_rates: [],
};

function emptyDraft(profile = 'default'): StyleDraft {
  return {
    id: '',
    jp: '',
    bad_zh: '',
    good_zh: '',
    reason: '',
    terms: '',
    pinned: false,
    source: '',
    profile,
  };
}

/**
 * 一条词偏好建议（本机直跑蒸馏的草稿行用）。
 *
 * `support` / `example_ids` 是可选的：本机蒸馏没有「出现 N 次」这个概念，只有
 * 后端挖矿接口（`/api/style-memory/mine`）会给。挖矿的 UI 已在 2026-12-14 移除，
 * 但接口与类型保留——本机蒸馏仍按这个形状回传草稿。
 */
export interface MineTermPref {
  jp: string;
  prefer: string;
  avoid: string[];
  support?: number;
  example_ids?: string[];
  requires_review: boolean;
}

interface StyleState {
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  profiles: StyleProfile[];
  examples: StyleExample[];
  term_prefs: StyleTermPref[];
  active: string;
  viewing: string;
  activeTab: 'examples' | 'rules';
  projectBoundProfile: string;
  projectBoundCollectionName: string;
  stats: StyleStats;
  /** 顶部三列快速录入。 */
  quick: StyleDraft;
  /** 单句「记入风格校准」确认条。 */
  captureOpen: boolean;
  capture: StyleDraft;
  /**
   * 确认条里「同时把理想译文写回当前句译文轨」是否勾选（W2-4）。
   *
   * 情形 2（没有 AI 初译 / 用户还没改过译文）时，用户填的「我的理想译文」往往
   * 就是他想让这句变成的样子——勾上之后一次 ⌘↵ 同时完成「改译文 + 入风格库」，
   * 不用来回切页复制粘贴。
   */
  captureWriteBack: boolean;
  /** 列表口径（排序 / 搜索 / 分段）。 */
  sort: StyleSortKey;
  query: string;
  filter: StyleFilterKey;
  /** 「编辑已有样本」弹窗（修复旧版只能删不能改）。 */
  editOpen: boolean;
  edit: StyleDraft;
  /** 右侧悬浮编辑/新建抽屉当前打开的样本 id（`'__new__'` 表示新建，空串表示关闭）。 */
  drawerId: string;
  /** 是否处于显式多选模式（默认关闭，点击「多选」才显示左侧勾选框与底部批量条）。 */
  selecting: boolean;
  /** 全片收割抽屉。 */
  harvestOpen: boolean;
  harvestLoading: boolean;
  harvestCandidates: StyleCandidate[];
  harvestPass: { total: number; with_ai: number; accepted: number; edited: number; pass_rate: number };
  harvestSelected: number[];
  harvestProfile: string;
  harvestMediaName: string;
  /** 批次预览（自动 API / 复制提示词之前）。 */
  previewOpen: boolean;
  previewBusy: boolean;
  previewCount: number;
  previewPinned: number;
  previewDynamic: number;
  previewTermPrefs: number;
  previewChars: number;
  previewItems: { id: string; jp: string; pinned: boolean }[];
  /** 蒸馏弹窗。 */
  distillOpen: boolean;
  distillBusy: boolean;
  distillPrompt: string;
  distillCount: number;
  /** 蒸馏时自动带入的翻译模板名（空串 = 用户自己粘的正文 / 不附模板）。 */
  distillTemplate: string;
  /** 蒸馏打包的分组（默认当前分组；可在弹窗里改）。 */
  distillProfile: string;
  /** 该分组的显示名（服务端回传；弹窗统计行与模板命名用）。 */
  distillProfileName: string;
  /** 是否把「通用默认」分组一起打包（默认关：只提炼当前分组的语感）。 */
  distillIncludeDefault: boolean;
  /** 作为 V1 基准的翻译模板 id（`__none__` = 只提炼规则、不附原模板）。 */
  distillTemplateId: string;
  /** 本次打包进去的词偏好条数（弹窗顶部统计行用）。 */
  distillTermPrefCount: number;
  /** 基准模板正文：回写时校验占位符的对照物。 */
  distillBaseContent: string;
  /** 批量分组迁移的选中集合。 */
  selectedIds: string[];
  /** ⇧ 连选的锚点（上一次普通勾选 / 连选落点的那一行 id）。 */
  lastSelectedId: string;
  /** 撤销 / 重做状态（服务端每个写接口都回，按钮禁用态只读它）。 */
  history: StyleHistory;
  movingProfile: string;
  /** 本机直跑蒸馏的草稿（S-B6）：勾中的才写进库。 */
  distillLocalBusy: boolean;
  distillPrefs: MineTermPref[];
  distillRules: string[];
  distillError: string;
  /** 批量导入弹窗。 */
  importOpen: boolean;
  importText: string;
  importing: boolean;
  exporting: boolean;
}

export const styleMemory = $state<StyleState>({
  loaded: false,
  loading: false,
  saving: false,
  profiles: [{ id: 'default', name: '通用默认', description: '', max_inject: 12, max_pinned: 5 }],
  examples: [],
  term_prefs: [],
  active: 'default',
  viewing: 'default',
  activeTab: 'examples',
  projectBoundProfile: '',
  projectBoundCollectionName: '',
  stats: { ...EMPTY_STATS },
  quick: emptyDraft(),
  captureOpen: false,
  capture: emptyDraft(),
  captureWriteBack: false,
  sort: 'updated',
  query: '',
  filter: 'all',
  editOpen: false,
  edit: emptyDraft(),
  drawerId: '',
  selecting: false,
  harvestOpen: false,
  harvestLoading: false,
  harvestCandidates: [],
  harvestPass: { total: 0, with_ai: 0, accepted: 0, edited: 0, pass_rate: 0 },
  harvestSelected: [],
  harvestProfile: 'default',
  harvestMediaName: '',
  previewOpen: false,
  previewBusy: false,
  previewCount: 0,
  previewPinned: 0,
  previewDynamic: 0,
  previewTermPrefs: 0,
  previewChars: 0,
  previewItems: [],
  distillOpen: false,
  distillBusy: false,
  distillPrompt: '',
  distillCount: 0,
  distillTemplate: '',
  distillProfile: '',
  distillProfileName: '',
  distillIncludeDefault: false,
  distillTemplateId: '',
  distillTermPrefCount: 0,
  distillBaseContent: '',
  selectedIds: [],
  lastSelectedId: '',
  history: { can_undo: false, can_redo: false, undo_label: '', redo_label: '' },
  movingProfile: '',
  distillLocalBusy: false,
  distillPrefs: [],
  distillRules: [],
  distillError: '',
  importOpen: false,
  importText: '',
  importing: false,
  exporting: false,
});

/**
 * 当前分组下的样例——**严格等于**当前分组（2026-12-14 / T2）。
 *
 * 旧实现写死 `row.profile === active || row.profile === 'default'`：新建一个空分组，
 * 列表里立刻出现全部 `default` 条目，而且它们的 `id` 与 default 里那几条**完全相同**
 * ——在新分组里删一条，删掉的是 default 里的原数据。用户看到的是「新建的分组继承了
 * 默认库」，删一条还连坐两边。
 *
 * 需要看「通用默认 + 本分组」时不该改这里，而是把条目**真的**移进这个分组
 * （批量条「移到分组」），或者给分组打开 `inherit_default`（召回侧的口径）。
 */
export function activeExamples(): StyleExample[] {
  return styleMemory.examples.filter((row) => row.profile === styleMemory.viewing);
}

/**
 * 页面真正渲染的那一批：当前分组 → 分段 → 搜索 → 排序。
 *
 * 排序默认按 `updated_at` 降序（W2-3）：刚加的永远在最上面。旧实现直接按磁盘
 * 顺序渲染，新条目落在列表最后一行，用户以为「没加进去」又点了一次。
 */
export function visibleStyleExamples(): StyleExample[] {
  return styleListRows(activeExamples(), {
    filter: styleMemory.filter,
    query: styleMemory.query,
    sort: styleMemory.sort,
  });
}

export function setStyleSort(sort: StyleSortKey): void {
  styleMemory.sort = sort;
}

export function setStyleFilter(filter: StyleFilterKey): void {
  styleMemory.filter = filter;
}

export function setStyleQuery(query: string): void {
  styleMemory.query = query;
}

export function activeTermPrefs(): StyleTermPref[] {
  return styleMemory.term_prefs.filter((row) => row.profile === styleMemory.viewing);
}

export function activeProfileName(): string {
  return styleMemory.profiles.find((row) => row.id === styleMemory.viewing)?.name ?? '通用默认';
}

export function setStyleTab(tab: 'examples' | 'rules'): void {
  if (styleMemory.activeTab === tab) return;
  styleMemory.activeTab = tab;
  if (tab === 'rules') {
    closeStyleDrawer();
    if (styleMemory.selecting) toggleStyleSelecting(false);
  }
}

export function viewingProfile(): StyleProfile | undefined {
  return styleMemory.profiles.find((row) => row.id === styleMemory.viewing);
}

export function inheritedTermPrefs(): StyleTermPref[] {
  if (styleMemory.viewing === 'default' || !viewingProfile()?.inherit_default) return [];
  return styleMemory.term_prefs.filter((row) => row.profile === 'default');
}

export function effectiveInheritedTermPrefs(): StyleTermPref[] {
  return partitionInheritedTermPrefs(activeTermPrefs(), inheritedTermPrefs()).active;
}

export function overriddenInheritedTermPrefs(): StyleTermPref[] {
  return partitionInheritedTermPrefs(activeTermPrefs(), inheritedTermPrefs()).overridden;
}

export function inheritedBannedZh(): string[] {
  if (styleMemory.viewing === 'default' || !viewingProfile()?.inherit_default) return [];
  return (styleMemory.profiles.find((row) => row.id === 'default')?.banned_zh ?? []).filter((w) => !(viewingProfile()?.banned_zh ?? []).includes(w));
}

function applyPayload(data: {
  profiles?: StyleProfile[];
  examples?: StyleExample[];
  term_prefs?: StyleTermPref[];
  active_profile?: string;
  stats?: StyleStats;
  history?: StyleHistory;
}) {
  if (data.profiles) styleMemory.profiles = data.profiles;
  if (data.examples) styleMemory.examples = data.examples;
  if (data.term_prefs) styleMemory.term_prefs = data.term_prefs;
  if (data.active_profile) styleMemory.active = data.active_profile;
  if (!styleMemory.profiles.some((row) => row.id === styleMemory.viewing)) {
    styleMemory.viewing = styleMemory.active || 'default';
  }
  if (data.stats) styleMemory.stats = data.stats;
  if (data.history) styleMemory.history = data.history;
}

export async function loadStyleMemory(force = false): Promise<void> {
  if (styleMemory.loaded && !force) return;
  styleMemory.loading = true;
  try {
    const wasLoaded = styleMemory.loaded;
    const data = await api.styleMemory();
    styleMemory.profiles = data.profiles;
    styleMemory.examples = data.examples;
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.active = data.active_profile || 'default';
    styleMemory.projectBoundProfile = data.project_bound_profile || '';
    styleMemory.projectBoundCollectionName = data.project_bound_collection_name || '';
    if (!wasLoaded || !data.profiles.some((row) => row.id === styleMemory.viewing)) {
      styleMemory.viewing = data.active_profile || 'default';
    }
    styleMemory.stats = data.stats;
    styleMemory.history = data.history ?? styleMemory.history;
    styleMemory.loaded = true;
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    styleMemory.loading = false;
  }
}

export function setViewingStyleProfile(id: string): void {
  if (!id) return;
  styleMemory.viewing = id;
  // 选中集合是按「上一个分组的可见列表」勾出来的：切组后必须清空，
  // 否则批量删除 / 移动会作用到已经看不见的样本上（T2/T4）。
  styleMemory.selectedIds = [];
  styleMemory.lastSelectedId = '';
  styleMemory.drawerId = '';
  styleMemory.selecting = false;
}

export function setActiveStyleProfile(id: string): void {
  if (!id) return;
  const previous = styleMemory.active;
  if (previous === id) return;
  styleMemory.active = id;
  void api
    .setActiveStyleProfile(id)
    .then(() => {
      toast(`已将「${profileNameOf(id)}」设为默认生效分组`);
    })
    .catch((err) => {
      styleMemory.active = previous;
      toast((err as Error).message, 'error');
    });
}

function toCard(draft: StyleDraft): Partial<StyleExample> {
  const terms = String(draft.terms || '')
    .split(/[,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  const card: Partial<StyleExample> = {
    jp: draft.jp.trim(),
    bad_zh: draft.bad_zh.trim(),
    good_zh: draft.good_zh.trim(),
    reason: draft.reason.trim(),
    terms,
    pinned: draft.pinned,
    source: draft.source.trim(),
    profile: draft.profile || styleMemory.viewing,
  };
  if (draft.id) card.id = draft.id;
  return card;
}

/** 入库一条的结果：`null` = 失败（已 toast），否则带「新建 / 更新」。 */
export interface StyleSaveResult {
  example: StyleExample;
  action: 'created' | 'updated';
}

/**
 * 入库一条（同内容 / 同 id 走 upsert，不会变成两条）。
 *
 * 2026-12-11（W2-1）：返回值必须能区分「新建」与「更新」。旧实现只回
 * `StyleExample | null`，而接口在反查失败时回 `example: null`，于是
 * `submitStyleQuick()` 静默 `return false`——输入框不清空、无 toast、列表不刷新，
 * 用户以为没加上，反复点击在磁盘上留下 4 条重复。现在任何失败都会 toast，
 * 成功一定回一个非空 example + action。
 */
export async function saveStyleEntry(draft: StyleDraft): Promise<StyleSaveResult | null> {
  if (!draft.jp.trim() || !draft.good_zh.trim()) {
    toast('原文与「我的理想译文」都不能空着', 'warn');
    return null;
  }
  styleMemory.saving = true;
  try {
    const data = await api.saveStyleExample(toCard(draft));
    if (data.stats) styleMemory.stats = data.stats;
    if (!data.example) {
      // 后端回 200 但没给出写入的行：宁可显式报错，也不许静默。
      toast('收录没有回执（可能被同内容条目吞掉），请刷新后重试', 'error');
      return null;
    }
    const saved = data.example;
    const at = styleMemory.examples.findIndex((row) => row.id === saved.id);
    if (at >= 0) styleMemory.examples[at] = saved;
    else styleMemory.examples = [saved, ...styleMemory.examples];
    return { example: saved, action: data.action === 'updated' ? 'updated' : 'created' };
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    styleMemory.saving = false;
  }
}

/* ---------------------------------------------------------------- 顶部快速录入 */

export async function submitStyleQuick(): Promise<boolean> {
  const saved = await saveStyleEntry(styleMemory.quick);
  if (!saved) return false;
  styleMemory.quick = emptyDraft(styleMemory.viewing);
  toast(saved.action === 'updated' ? '已更新已有样本' : '已收录 1 条对比样本');
  return true;
}

/* ---------------------------------------------------------------- 编辑已有样本 */

/** 把一条已有样本装进编辑草稿（`terms` 是逗号串，与顶部快速录入同形）。 */
function fillEditDraft(row: StyleExample): void {
  styleMemory.edit = {
    id: row.id,
    jp: row.jp,
    bad_zh: row.bad_zh ?? '',
    good_zh: row.good_zh ?? '',
    reason: row.reason ?? '',
    terms: (row.terms || []).join(', '),
    pinned: Boolean(row.pinned),
    source: row.source ?? '',
    profile: row.profile || styleMemory.viewing,
  };
}

export function openStyleEdit(row: StyleExample): void {
  fillEditDraft(row);
  styleMemory.editOpen = true;
}

export function closeStyleEdit(): void {
  styleMemory.editOpen = false;
}

/** 打开右侧悬浮编辑抽屉（同时退出多选态避免与底部批量条冲突）。 */
export function openStyleDrawer(row: StyleExample): void {
  fillEditDraft(row);
  styleMemory.drawerId = row.id;
  if (styleMemory.selecting) toggleStyleSelecting(false);
}

/** 打开右侧悬浮新建抽屉。 */
export function openStyleNew(): void {
  styleMemory.edit = emptyDraft(styleMemory.viewing);
  styleMemory.drawerId = '__new__';
  if (styleMemory.selecting) toggleStyleSelecting(false);
}

export function closeStyleDrawer(): void {
  styleMemory.drawerId = '';
}

/** 显式切换多选模式；开启时关闭抽屉，关闭时清空选中。 */
export function toggleStyleSelecting(next?: boolean): void {
  const target = next === undefined ? !styleMemory.selecting : next;
  styleMemory.selecting = target;
  if (target) closeStyleDrawer();
  else clearStyleSelect();
}

/** 保存编辑（兼容右侧抽屉新建/编辑与旧弹窗路径）。 */
export async function saveStyleEdit(): Promise<boolean> {
  const wasDrawer = Boolean(styleMemory.drawerId);
  const saved = await saveStyleEntry(styleMemory.edit);
  if (!saved) return false;
  styleMemory.editOpen = false;
  if (wasDrawer) {
    if (saved.example.profile === styleMemory.viewing) openStyleDrawer(saved.example);
    else closeStyleDrawer();
  }
  toast(saved.action === 'updated' ? '已更新这条样本' : '已收录 1 条对比样本');
  return true;
}

/** 复制一条样本的「原文 / 反例 / 理想」三行，粘给外部模型或笔记。 */
export async function copyStyleEntry(row: StyleExample): Promise<void> {
  const text = [row.jp, row.bad_zh, row.good_zh].filter((line) => String(line || '').trim()).join('\n');
  try {
    if (window.kikusub?.writeClipboard) await window.kikusub.writeClipboard(text);
    else await navigator.clipboard.writeText(text);
    toast('已复制这条对照');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/**
 * 把一批样本写成「原文；AI 初译；理想译文」并放到剪贴板（2026-12-14 / T3）。
 *
 * 格式与后端 `parse_triplet_text()` 严格互逆（实现见 `lib/styleList.ts`），
 * 所以「复制出去 → 外部 AI 挑几条 → 粘回『粘贴导入』」是一个闭环，
 * 中间不需要手工清洗。
 */
export async function copyStyleRows(rows: StyleCopyRow[], okText: string): Promise<void> {
  const text = formatStyleExamplesForCopy(rows);
  if (!text) {
    toast('没有可复制的内容（原文与理想译文都不能空着）', 'warn');
    return;
  }
  try {
    if (window.kikusub?.writeClipboard) await window.kikusub.writeClipboard(text);
    else await navigator.clipboard.writeText(text);
    toast(okText);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 复制当前可见列表（筛选 / 搜索之后看到的那一批）。 */
export async function copyVisibleExamples(): Promise<void> {
  const rows = visibleStyleExamples();
  await copyStyleRows(rows, `已复制当前列表 ${rows.length} 条`);
}

export async function deleteStyleEntry(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleExample(id);
    styleMemory.examples = styleMemory.examples.filter((row) => row.id !== id);
    if (data.stats) styleMemory.stats = data.stats;
    if (
      styleMemory.drawerId &&
      styleMemory.drawerId !== '__new__' &&
      !styleMemory.examples.some((row) => row.id === styleMemory.drawerId)
    ) {
      closeStyleDrawer();
    }
    toast('已删除 1 条样本');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function toggleStylePinned(example: StyleExample): Promise<void> {
  try {
    const data = await api.pinStyleExample(example.id, !example.pinned);
    example.pinned = !example.pinned;
    if (styleMemory.drawerId === example.id) {
      styleMemory.edit.pinned = example.pinned;
    }
    if (data.stats) styleMemory.stats = data.stats;
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/* ---------------------------------------------------------------- 分组 / 词偏好 */

/**
 * 新建分组。
 *
 * 单飞锁：`StyleMemoryView` 里回车与失焦会各调一次（回车后输入框被卸载 → `blur`），
 * 没有锁就会并发两个 `POST`，后端即便按名字去重也白做一次写盘 + 备份。
 */
let profileSaving = false;

async function createStyleProfileItem(
  name: string,
  activate = false,
  inheritDefault?: boolean,
): Promise<StyleProfile | null> {
  const value = String(name || '').trim();
  if (!value) return null;
  if (profileSaving) return null;
  profileSaving = true;
  try {
    const body: Parameters<typeof api.saveStyleProfile>[0] = { name: value, activate };
    if (inheritDefault !== undefined) body.inherit_default = Boolean(inheritDefault);
    const data = await api.saveStyleProfile(body);
    styleMemory.profiles = data.profiles;
    styleMemory.stats = data.stats;
    if (data.history) styleMemory.history = data.history;
    // 以服务端回传的那一条为准：同名分组被幂等复用时它不在末尾，
    // 老实现取 `profiles[length - 1]` 会把 active 指到一个不是刚建的分组上。
    const created = data.profile ?? data.profiles[data.profiles.length - 1] ?? null;
    if (created && activate) {
      styleMemory.active = data.active_profile || created.id;
      styleMemory.selectedIds = [];
      styleMemory.lastSelectedId = '';
    }
    return created;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    profileSaving = false;
  }
}

export async function createStyleProfile(
  name: string,
  inheritDefault?: boolean,
): Promise<boolean> {
  const created = await createStyleProfileItem(name, false, inheritDefault);
  if (!created) return false;
  styleMemory.viewing = created.id;
  styleMemory.selectedIds = [];
  styleMemory.lastSelectedId = '';
  return true;
}

/** 单句收录弹窗行内 `+ 新建分组`：新建后立即成为本次与后续单句收录的目标分组。 */
export async function createCaptureProfile(name: string): Promise<boolean> {
  const created = await createStyleProfileItem(name, false);
  if (!created) return false;
  styleMemory.capture.profile = created.id;
  toast(`已新建分组「${created.name}」，本次与后续单句收录将默认进这里`);
  return true;
}

export async function updateStyleProfile(
  id: string,
  patch: { name?: string; inheritDefault?: boolean },
): Promise<boolean> {
  if (!id || id === 'default') return false;
  const current = styleMemory.profiles.find((row) => row.id === id);
  if (!current) return false;
  const nextName = patch.name !== undefined ? String(patch.name).trim() : current.name;
  if (!nextName) return false;
  const nextInherit =
    patch.inheritDefault !== undefined
      ? Boolean(patch.inheritDefault)
      : Boolean(current.inherit_default);
  const nameChanged = nextName !== current.name;
  const inheritChanged = nextInherit !== Boolean(current.inherit_default);
  if (!nameChanged && !inheritChanged) return false;
  if (nameChanged) {
    const targetNorm = normalizeForMatch(nextName);
    if (
      styleMemory.profiles.some(
        (row) => row.id !== id && normalizeForMatch(row.name) === targetNorm,
      )
    ) {
      toast('已有同名分组', 'warn');
      return false;
    }
  }
  if (profileSaving) return false;
  profileSaving = true;
  try {
    const data = await api.saveStyleProfile({
      id,
      name: nextName,
      description: current.description,
      max_inject: current.max_inject,
      max_pinned: current.max_pinned,
      inherit_default: nextInherit,
    });
    styleMemory.profiles = data.profiles;
    if (data.stats) styleMemory.stats = data.stats;
    if (data.history) styleMemory.history = data.history;
    if (nameChanged && inheritChanged) {
      toast(`已保存分组「${nextName}」设置`);
    } else if (nameChanged) {
      toast(`已重命名为「${nextName}」`);
    } else {
      toast(nextInherit ? '已开启继承「通用默认」规则' : '已关闭继承「通用默认」规则');
    }
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    profileSaving = false;
  }
}

export async function renameStyleProfile(id: string, name: string): Promise<boolean> {
  return updateStyleProfile(id, { name });
}

export async function removeStyleProfile(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleProfile(id);
    styleMemory.profiles = data.profiles;
    styleMemory.examples = styleMemory.examples.map((row) =>
      row.profile === id ? { ...row, profile: 'default' } : row,
    );
    styleMemory.term_prefs = styleMemory.term_prefs.map((row) =>
      row.profile === id ? { ...row, profile: 'default' } : row,
    );
    if (styleMemory.active === id) styleMemory.active = 'default';
    if (styleMemory.viewing === id) styleMemory.viewing = 'default';
    styleMemory.stats = data.stats;
    closeStyleDrawer();
    styleMemory.selecting = false;
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 词偏好：`jp → prefer（不用：avoid…）`。 */
export async function saveStyleTermPref(input: {
  id?: string;
  profile?: string;
  jp: string;
  prefer: string;
  avoid?: string;
}): Promise<boolean> {
  if (!input.jp.trim() || !input.prefer.trim()) {
    toast('词与偏好译法都不能空着', 'warn');
    return false;
  }
  try {
    const data = await api.saveStyleTermPref({
      id: input.id,
      jp: input.jp.trim(),
      prefer: input.prefer.trim(),
      avoid: (input.avoid || '')
        .split(/[,，、/]+/)
        .map((item) => item.trim())
        .filter(Boolean),
      profile: input.profile || styleMemory.viewing,
    });
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.stats = data.stats;
    if (data.history) styleMemory.history = data.history;
    toast(input.id ? '已更新术语规则' : '已新增术语规则');
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function removeStyleTermPref(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleTermPref(id);
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.stats = data.stats;
    if (data.history) styleMemory.history = data.history;
    toast('已删除 1 条术语规则');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function saveProfileBannedZh(
  profileId: string,
  bannedZh: string[],
): Promise<boolean> {
  const profile = styleMemory.profiles.find((row) => row.id === profileId);
  if (!profile) return false;
  const seen = new Set<string>();
  const cleaned: string[] = [];
  for (const raw of bannedZh) {
    const word = String(raw || '').trim();
    if (!word || seen.has(word)) continue;
    seen.add(word);
    cleaned.push(word);
    if (cleaned.length >= 60) break;
  }
  const prev = profile.banned_zh ?? [];
  if (prev.length === cleaned.length && prev.every((item, idx) => item === cleaned[idx])) {
    return false;
  }
  try {
    const data = await api.saveStyleProfile({
      id: profile.id,
      name: profile.name,
      description: profile.description,
      max_inject: profile.max_inject,
      max_pinned: profile.max_pinned,
      inherit_default: profile.inherit_default,
      banned_zh: cleaned,
    });
    styleMemory.profiles = data.profiles;
    if (data.stats) styleMemory.stats = data.stats;
    if (data.history) styleMemory.history = data.history;
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/* ---------------------------------------------------------------- 单句采集 */

/** 某条当前译文对应的 AI 初译（没有轨 / 旧轨 / 原文已实质变更时为空串）。 */
export function aiInitialAt(index: number): string {
  const track = app.translations?.[app.trackLang];
  if (!track) return '';
  const list = track.ai_initial || [];
  const ai = String(list[index] ?? '');
  if (!ai) return '';
  const aiBase = track.ai_initial_base?.[index];
  if (!isAiInitialSourceValid(aiBase, app.cues[index]?.text ?? '')) {
    return '';
  }
  return ai;
}

/** 这一句是否「改过 AI 初译」：有 AI 初译且与当前译文不同（决定按钮是否高亮）。 */
export function hasStyleDiff(index: number): boolean {
  const ai = aiInitialAt(index).trim();
  if (!ai) return false;
  return ai !== String(translationAt(index) || '').trim();
}

/**
 * 核对台「记入风格校准」的智能预填（W2-4）。
 *
 * 旧实现只在 `hasStyleDiff()` 为真时露出按钮，而 `GVH-710` 的 390 条 `ai_initial`
 * 全为空（老工程迁移 / 双语 SRT 导入没写）——按钮整片隐身，用户只能来回切页手工
 * 复制粘贴。现在只要这句有原文就能点，预填分两种情形：
 *
 * 1. 有 AI 初译且被改过：`bad = AI 初译`、`good = 当前译文`，三列齐备，⌘↵ 一秒收下；
 * 2. 没有 AI 初译 / 还没改过译文：`bad = 当前译文`（当前机翻直接当反例）、
 *    `good = ""` 并把焦点交给「我的理想译文」；同时默认勾上「写回当前句译文轨」，
 *    让「先改译文再入库」与「边入库边改译文」变成同一个动作。
 */
export function openStyleCapture(index = play.selected): void {
  const cue = app.cues[index];
  if (!cue) {
    toast('当前没有选中句', 'warn');
    return;
  }
  const jp = String(cue.text || '').slice(0, 240);
  const ai = aiInitialAt(index).trim().slice(0, 240);
  const current = String(translationAt(index) || '').trim().slice(0, 240);
  const withDiff = Boolean(ai) && ai !== current;
  styleMemory.capture = {
    ...emptyDraft(styleMemory.active || 'default'),
    jp,
    bad_zh: withDiff ? ai : current,
    good_zh: withDiff ? current : '',
    source: `${app.media?.name ?? ''} ${cueIndexLabel(index)}`.trim(),
  };
  // 情形 1 三列已齐，不需要写回（当前译文就是理想译文）；情形 2 才需要。
  styleMemory.captureWriteBack = !withDiff;
  styleMemory.captureOpen = true;
  if (!styleMemory.loaded) {
    const before = styleMemory.active || 'default';
    void loadStyleMemory().then(() => {
      // 仅在用户尚未手动切换弹窗目标分组时，同步服务端持久化的 active_profile
      if (styleMemory.captureOpen && styleMemory.capture.profile === before) {
        styleMemory.capture.profile = styleMemory.active || 'default';
      }
    });
  }
}

function cueIndexLabel(index: number): string {
  const cue = app.cues[index];
  if (!cue) return '';
  const total = Math.max(0, cue.start);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = Math.floor(total % 60);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
}

export async function saveStyleCapture(): Promise<boolean> {
  const index = play.selected;
  const saved = await saveStyleEntry(styleMemory.capture);
  if (!saved) return false;
  // 勾了「写回当前句译文轨」：一次 ⌘↵ 同时改译文 + 入库（W2-4 情形 2）。
  if (styleMemory.captureWriteBack) {
    const good = styleMemory.capture.good_zh.trim();
    if (good && good !== String(translationAt(index) || '').trim()) {
      await updateTranslation(index, good);
    }
  }
  styleMemory.captureOpen = false;
  const target = saved.example.profile || styleMemory.capture.profile || 'default';
  styleMemory.capture.profile = target;
  if (saved.action === 'updated') toast('已更新已有样本');
  else if (target === 'default') toast('已记入风格库');
  else toast(`已记入「${profileNameOf(target)}」`);
  return true;
}

/* ---------------------------------------------------------------- 全片收割 */

/**
 * 打开收割抽屉（2026-12-14 / T3 重做）。
 *
 * 三条与旧实现的差别：
 *
 * 1. **候选按目标分组去重**（`profile`），不是全库——新分组里收割与 default
 *    相同的一句不该被当成「已入库」直接消失；
 * 2. **全量**（`maxItems = 0`）：旧实现固定 60 条，400 句的片子永远收不全；
 * 3. **默认全选**（旧实现只勾前 15 条，用户以为「收割完了」，实际只收了 15 条）。
 */
export async function openStyleHarvest(profile = ''): Promise<void> {
  styleMemory.harvestOpen = true;
  styleMemory.harvestProfile = profile || styleMemory.active || 'default';
  await reloadStyleHarvest();
}

/** 按当前目标分组重拉候选（切分组 / 新建分组 / 入库后都走它）。 */
export async function reloadStyleHarvest(): Promise<void> {
  styleMemory.harvestLoading = true;
  try {
    const data = await api.styleCandidates(app.trackLang, styleMemory.harvestProfile, 0);
    styleMemory.harvestCandidates = data.candidates;
    styleMemory.harvestPass = {
      total: data.total,
      with_ai: data.with_ai,
      accepted: data.accepted,
      edited: data.edited,
      pass_rate: data.pass_rate,
    };
    styleMemory.harvestSelected = data.candidates.map((row) => row.index);
    styleMemory.harvestMediaName = data.media_name || '';
  } catch (err) {
    toast((err as Error).message, 'error');
    styleMemory.harvestCandidates = [];
    styleMemory.harvestSelected = [];
  } finally {
    styleMemory.harvestLoading = false;
  }
}

export function closeStyleHarvest(): void {
  styleMemory.harvestOpen = false;
}

/** 换目标分组：候选要按新分组重新算「哪些已经入库了」。 */
export async function setHarvestProfile(id: string): Promise<void> {
  const next = String(id || '').trim();
  if (!next || next === styleMemory.harvestProfile) return;
  styleMemory.harvestProfile = next;
  await reloadStyleHarvest();
}

/**
 * 在收割抽屉里直接新建一个空分组并切过去（「这部片单独一个语感」的入口）。
 *
 * 不新建分组的话，用户得先关掉抽屉、去顶栏建组、再回来收割——那条路径上
 * 90% 的人会把样本收进 `default`，之后再想拆开就要靠批量迁移。
 */
export async function createHarvestProfile(name: string): Promise<boolean> {
  const value = String(name || '').trim();
  if (!value) return false;
  try {
    const data = await api.saveStyleProfile({ name: value });
    styleMemory.profiles = data.profiles;
    const created = data.profile ?? data.profiles[data.profiles.length - 1];
    if (!created) return false;
    styleMemory.harvestProfile = created.id;
    await reloadStyleHarvest();
    toast(`已新建分组「${created.name}」，收割会直接收进这里`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export function toggleHarvestIndex(index: number): void {
  styleMemory.harvestSelected = styleMemory.harvestSelected.includes(index)
    ? styleMemory.harvestSelected.filter((item) => item !== index)
    : [...styleMemory.harvestSelected, index];
}

/** 全选 / 取消全选（抽屉顶部那颗按钮；默认已经是全选）。 */
export function selectAllHarvest(all: boolean): void {
  styleMemory.harvestSelected = all ? styleMemory.harvestCandidates.map((row) => row.index) : [];
}

function harvestRows(): StyleCopyRow[] {
  return styleMemory.harvestCandidates.filter((row) =>
    styleMemory.harvestSelected.includes(row.index),
  );
}

/**
 * 批量入库选中句 + 记本片通过率：**一次请求 = 一次写盘 = 一步撤销**。
 *
 * 旧实现 `for (const row of chosen) await saveStyleEntry(...)`：收 40 条就是 40 次
 * 写盘、40 次 `.bak` 滚动，用户按一次 ⌘Z 只撤回一条。现在整批走
 * `POST /api/style-memory/import`（服务端一次 `_mutate`）。
 */
export async function saveStyleHarvest(): Promise<number> {
  const chosen = harvestRows();
  if (!chosen.length) {
    toast('先勾选要收录的句子', 'warn');
    return 0;
  }
  styleMemory.saving = true;
  try {
    const data = await api.importStyleTriplets({
      profile: styleMemory.harvestProfile,
      rows: chosen.map((row) => ({
        jp: row.jp,
        bad_zh: row.bad_zh,
        good_zh: row.good_zh,
        source: styleMemory.harvestMediaName || '',
      })),
    });
    try {
      await api.styleFilmMetrics({
        profile: styleMemory.harvestProfile,
        total_cues: styleMemory.harvestPass.with_ai,
        ai_accepted_as_is: styleMemory.harvestPass.accepted,
      });
    } catch {
      /* 通过率是附加指标：写失败不拦住已入库的样本 */
    }
    await loadStyleMemory(true);
    // 收割完直接停在这个分组：用户接下来要置顶 / 改备注 / 提炼规则。
    setViewingStyleProfile(styleMemory.harvestProfile);
    styleMemory.harvestOpen = false;
    const skipped = data.skipped ? ` · 跳过 ${data.skipped} 条重复` : '';
    toast(
      `已沉淀 ${data.imported} 条对比样本${skipped} · 本片初译通过率 ${Math.round(
        styleMemory.harvestPass.pass_rate * 100,
      )}%`,
    );
    return data.imported;
  } catch (err) {
    toast(`收割失败：${(err as Error).message}`, 'error');
    return 0;
  } finally {
    styleMemory.saving = false;
  }
}

/** 把勾中的候选复制成「原文；AI 初译；理想译文」，交给外部 AI 精选。 */
export async function copyHarvestSelected(): Promise<void> {
  const rows = harvestRows();
  if (!rows.length) {
    toast('先勾选要复制的句子', 'warn');
    return;
  }
  await copyStyleRows(rows, `已复制 ${rows.length} 条（原文；AI 初译；我的理想译文）`);
}

/** 复制给外部 AI 精选：自动附带当前目标分组已有样本作为风格参考示例。 */
export async function copyHarvestCuratePrompt(): Promise<void> {
  const rows = harvestRows();
  if (!rows.length) {
    toast('先勾选要精选的句子', 'warn');
    return;
  }
  if (!styleMemory.loaded) await loadStyleMemory();
  const anchors = styleMemory.examples
    .filter((row) => row.profile === styleMemory.harvestProfile)
    .sort(
      (a, b) =>
        Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) ||
        Number(b.updated_at || 0) - Number(a.updated_at || 0),
    )
    .slice(0, 12);
  const prompt = buildHarvestCuratePrompt(rows, anchors, {
    profileName: profileNameOf(styleMemory.harvestProfile),
    mediaName: styleMemory.harvestMediaName,
  });
  try {
    if (window.kikusub?.writeClipboard) await window.kikusub.writeClipboard(prompt);
    else await navigator.clipboard.writeText(prompt);
    toast(
      anchors.length > 0
        ? `已复制精选指令与 ${anchors.length} 条参考示例，直接发给外部 AI 即可`
        : `已复制 ${rows.length} 条精选指令，直接发给外部 AI 即可`,
    );
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 同窗粘回外部 AI 精选结果并一键原子入库。 */
export async function importHarvestCurated(rawText: string): Promise<number> {
  const rows = parseCuratedReply(rawText, styleMemory.harvestMediaName);
  if (!rows.length) {
    toast('没有识别到可入库的样本，请确认格式为「原文；AI 初译；理想译文」', 'warn');
    return 0;
  }
  styleMemory.saving = true;
  try {
    const data = await api.importStyleTriplets({
      profile: styleMemory.harvestProfile,
      rows,
    });
    if (styleMemory.harvestPass.with_ai > 0) {
      try {
        await api.styleFilmMetrics({
          profile: styleMemory.harvestProfile,
          total_cues: styleMemory.harvestPass.with_ai,
          ai_accepted_as_is: styleMemory.harvestPass.accepted,
        });
      } catch {
        /* 通过率是附加指标：写失败不拦住已入库的样本 */
      }
    }
    await loadStyleMemory(true);
    setViewingStyleProfile(styleMemory.harvestProfile);
    styleMemory.harvestOpen = false;
    if (data.imported === 0 && data.skipped > 0) {
      toast('这几条已在分组中，已跳过');
    } else {
      const skipped = data.skipped ? `（跳过 ${data.skipped} 条重复）` : '';
      toast(`已入库 ${data.imported} 条精选样本${skipped}`);
    }
    return data.imported;
  } catch (err) {
    toast(`导入精选失败：${(err as Error).message}`, 'error');
    return 0;
  } finally {
    styleMemory.saving = false;
  }
}

/* ---------------------------------------------------------------- 批次预览 / 蒸馏 / 导入导出 */

/** 预览「这一批会带哪几条」（不推进 used_count）。 */
export async function previewStyleBatch(from = 1, to = 0): Promise<void> {
  styleMemory.previewBusy = true;
  try {
    const data = await api.stylePreviewMatch({
      profile: styleMemory.active,
      from_index: from,
      to_index: to || app.cues.length,
    });
    styleMemory.previewCount = data.preview.count;
    styleMemory.previewPinned = data.preview.pinned;
    styleMemory.previewDynamic = data.preview.dynamic;
    styleMemory.previewTermPrefs = data.preview.term_prefs;
    styleMemory.previewChars = data.preview.chars;
    styleMemory.previewItems = data.preview.items;
    styleMemory.previewOpen = true;
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    styleMemory.previewBusy = false;
  }
}

/** 「只提炼规则、不附原模板」在下拉里的哨兵值（模板 id 不会长这样）。 */
export const DISTILL_NO_TEMPLATE = '__none__';

/**
 * 打开「提炼风格规则」弹窗。
 *
 * 2026-12-14 改成「先读模板库，再按当前配置请求」：弹窗顶部有分组 / 模板两个下拉，
 * 都要有真实选项可选，所以 `loadPrompts()` 必须**在请求之前**完成——否则首次打开
 * 时下拉是空的，用户会以为「没有模板」。
 *
 * `basePrompt` 仍保留（历史调用点会传用户手粘的正文）：传了就以它为准，
 * 但模板下拉依然显示当前选中项，回写时才选得中。
 */
export async function openStyleDistill(basePrompt = '', templateId = ''): Promise<void> {
  styleMemory.distillOpen = true;
  styleMemory.distillBusy = true;
  styleMemory.distillProfile = styleMemory.viewing || 'default';
  styleMemory.distillIncludeDefault = false;
  styleMemory.distillBaseContent = '';
  // 先读模板库再定「基准模板」：`promptSelectedId()` 在库还没加载时返回空串，
  // 那样首次打开会默认成「不附原模板」——正好丢掉蒸馏最有价值的那一半。
  await loadPrompts();
  styleMemory.distillTemplateId =
    templateId || promptSelectedId('translate') || DISTILL_NO_TEMPLATE;
  await reloadStyleDistill(basePrompt);
}

/**
 * 按当前配置重新打包提示词（弹窗里改任一项都会调它）。
 *
 * 空 `basePrompt` + `distillTemplateId === __none__` 时后端不加载基准模板，
 * 提示词变成「只输出可追加的规则正文」那一支——这正是「不想动现有模板」的用法。
 */
export async function reloadStyleDistill(basePrompt = ''): Promise<void> {
  const pid = styleMemory.distillProfile || styleMemory.viewing || 'default';
  const attachBase = styleMemory.distillTemplateId !== DISTILL_NO_TEMPLATE;
  styleMemory.distillBusy = true;
  try {
    await loadPrompts();
    const data = await api.styleDistillPrompt({
      profile: pid,
      base_prompt: basePrompt,
      template_id: attachBase ? styleMemory.distillTemplateId : '',
      include_default: styleMemory.distillIncludeDefault,
      include_base_prompt: attachBase,
    });
    styleMemory.distillPrompt = data.prompt;
    styleMemory.distillCount = data.count;
    styleMemory.distillTermPrefCount = Number(data.term_pref_count ?? 0);
    styleMemory.distillProfileName = String(data.profile_name || pid);
    styleMemory.distillTemplate = String(data.template_name || '');
    // 占位符校验的对照物：拿用户真正要覆盖的那一版模板正文。
    const template =
      prompts.items.find((item) => item.id === (data.template_id || styleMemory.distillTemplateId)) ??
      null;
    styleMemory.distillBaseContent = attachBase
      ? (template?.content ?? '')
      : '';
  } catch (err) {
    toast((err as Error).message, 'error');
    styleMemory.distillPrompt = '';
  } finally {
    styleMemory.distillBusy = false;
  }
}

export async function copyStyleDistill(): Promise<void> {
  const text = styleMemory.distillPrompt.trim();
  if (!text) return;
  try {
    if (window.kikusub?.writeClipboard) await window.kikusub.writeClipboard(text);
    else await navigator.clipboard.writeText(text);
    toast('已复制蒸馏提示词 · 粘给外部模型即可');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/* ---------------------------------------------------------------- 蒸馏回写（2026-12-14） */

/**
 * 把外部 AI 交回的正文**另存为一版新的翻译模板并启用**。
 *
 * 这是闭环的落点：老实现到此为止，用户得关弹窗、进「提示词库」、自己建模板、
 * 再肉眼核对占位符——中间任何一步漏掉，翻译就静默产出 0 条字幕。
 */
export async function saveDistilledAsTemplate(name: string, content: string): Promise<boolean> {
  const title = String(name || '').trim();
  const body = String(content || '').trim();
  if (!title || !body) return false;
  const created = await createPromptTemplate(title, body, '由风格库蒸馏生成', 'translate');
  if (!created) return false;
  await selectPromptTemplate(created, 'translate');
  toast(`已新建并启用翻译模板「${title}」`);
  return true;
}

/** 直接覆盖「作为基准的那一版」自定义模板并启用（内置模板不许改，由弹窗禁用）。 */
export async function updateDistilledTemplate(id: string, content: string): Promise<boolean> {
  const body = String(content || '').trim();
  if (!id || !body) return false;
  const ok = await savePromptTemplate(id, { content: body });
  if (!ok) return false;
  await selectPromptTemplate(id, 'translate');
  const name = prompts.items.find((item) => item.id === id)?.name ?? id;
  toast(`已更新并启用翻译模板「${name}」`);
  return true;
}

/* ---------------------------------------------------------------- 批量分组迁移 */

export function toggleStyleSelect(id: string): void {
  styleMemory.selectedIds = styleMemory.selectedIds.includes(id)
    ? styleMemory.selectedIds.filter((item) => item !== id)
    : [...styleMemory.selectedIds, id];
  styleMemory.lastSelectedId = id;
}

/**
 * ⇧ 连选：从上次勾选的那一行到这一行，把**可见项**整段勾上 / 取消（2026-12-14 / T4）。
 *
 * 区间按当前可见列表算（筛选 / 搜索之后的顺序），与文件系统的语义一致；
 * 具体计算在 `lib/styleList.ts::idsInRange`（有单测）。
 */
export function selectStyleRange(id: string): void {
  const ids = visibleStyleExamples().map((row) => row.id);
  const select = !styleMemory.selectedIds.includes(id);
  styleMemory.selectedIds = idsInRange(
    ids,
    styleMemory.lastSelectedId || id,
    id,
    select,
    styleMemory.selectedIds,
  );
  styleMemory.lastSelectedId = id;
}

/** 表头全选 / 取消全选（只作用于当前可见列表，不会把筛选外的样本勾进来）。 */
export function toggleStyleSelectAll(): void {
  const ids = visibleStyleExamples().map((row) => row.id);
  const next = new Set(styleMemory.selectedIds);
  if (selectAllState(ids, styleMemory.selectedIds) === 'all') {
    for (const id of ids) next.delete(id);
  } else {
    for (const id of ids) next.add(id);
  }
  styleMemory.selectedIds = [...next];
}

export function clearStyleSelect(): void {
  styleMemory.selectedIds = [];
  styleMemory.lastSelectedId = '';
}

function selectedIdList(): string[] {
  return [...styleMemory.selectedIds];
}

function profileNameOf(id: string): string {
  return styleMemory.profiles.find((row) => row.id === id)?.name ?? id;
}

/**
 * 把选中的样本批量移到指定分组（10 秒拆清 52 条的那种操作）。
 *
 * 2026-12-14（T4）：toast 里打印分组**显示名**。旧实现打的是 `profile === 'default'
 * ? '通用默认' : profile`，而 `profile` 是 `pf_xxxx` 这样的 id——用户看到
 * 「已把 12 条移到「pf_1a2b3c4d」」，不知道移去了哪。
 */
export async function transferExamples(
  ids: string[],
  profile: string,
  mode: 'move' | 'copy' = 'move',
): Promise<boolean> {
  if (!ids.length) {
    toast(mode === 'copy' ? '先勾选要复制的样本' : '先勾选要移动的样本', 'warn');
    return false;
  }
  try {
    const data = await api.batchMoveStyle({ ids, profile, mode });
    const chosen = new Set(ids);
    if (styleMemory.selectedIds.some((id) => chosen.has(id))) {
      styleMemory.selectedIds = styleMemory.selectedIds.filter((id) => !chosen.has(id));
      if (!styleMemory.selectedIds.length) styleMemory.lastSelectedId = '';
    }
    if (
      mode === 'move' &&
      profile !== styleMemory.viewing &&
      ids.includes(styleMemory.drawerId)
    ) {
      closeStyleDrawer();
    }
    await loadStyleMemory(true);
    const name = profileNameOf(profile);
    const skipped = data.skipped ?? 0;
    if (mode === 'copy') {
      const copied = data.copied ?? 0;
      const skipNote = skipped > 0 ? `（${skipped} 条目标已有，已跳过）` : '';
      if (copied > 0) toast(`已复制 ${copied} 条到「${name}」${skipNote}（原分组已保留）`);
      else if (skipped > 0) toast(`「${name}」里都已有相同样本，无需重复复制`);
    } else {
      const moved = data.moved ?? 0;
      const skipNote = skipped > 0 ? `（${skipped} 条目标已有，已去重）` : '';
      if (moved > 0) toast(`已移动 ${moved} 条到「${name}」${skipNote}（原分组已移除，⌘Z 可撤回）`);
      else if (skipped > 0) toast(`目标分组「${name}」已有相同样本，已从当前分组去重移除 ${skipped} 条`);
    }
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/**
 * 把选中的样本批量移到 / 复制到指定分组（10 秒拆清 52 条的那种操作）。
 *
 * 2026-12-14（T4）：toast 里打印分组**显示名**。旧实现打的是 `profile === 'default'
 * ? '通用默认' : profile`，而 `profile` 是 `pf_xxxx` 这样的 id——用户看到
 * 「已把 12 条移到「pf_1a2b3c4d」」，不知道移去了哪。
 */
export async function moveSelectedExamples(
  profile: string,
  mode: 'move' | 'copy' = 'move',
): Promise<boolean> {
  return transferExamples(selectedIdList(), profile, mode);
}

/** 在移动/复制弹层里行内新建分组并立刻把选中的样本移入 / 复制进去（不切走当前视图）。 */
export async function createProfileAndTransfer(
  ids: string[],
  name: string,
  mode: 'move' | 'copy' = 'move',
): Promise<boolean> {
  const value = String(name || '').trim();
  if (!value) {
    toast('先填新分组名', 'warn');
    return false;
  }
  const created = await createStyleProfileItem(value, false);
  if (!created) return false;
  return transferExamples(ids, created.id, mode);
}

/** 复制已选（三列文本，交给外部 AI 或笔记）。 */
export async function copySelectedExamples(): Promise<void> {
  const chosen = styleMemory.examples.filter((row) => styleMemory.selectedIds.includes(row.id));
  if (!chosen.length) {
    toast('先勾选要复制的样本', 'warn');
    return;
  }
  await copyStyleRows(chosen, `已复制 ${chosen.length} 条（原文；AI 初译；我的理想译文）`);
}

/** 批量置顶 / 取消置顶（一次写盘 = 一步撤销）。 */
export async function pinSelectedExamples(pinned: boolean): Promise<boolean> {
  const ids = selectedIdList();
  if (!ids.length) {
    toast('先勾选要操作的样本', 'warn');
    return false;
  }
  try {
    const data = await api.batchPinStyle({ ids, pinned });
    await loadStyleMemory(true);
    toast(`${pinned ? '已置顶' : '已取消置顶'} ${data.count} 条样本`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 批量删除（确认由调用方做；服务端一次写盘 = 一步撤销）。 */
export async function deleteSelectedExamples(): Promise<boolean> {
  const ids = selectedIdList();
  if (!ids.length) {
    toast('先勾选要删除的样本', 'warn');
    return false;
  }
  try {
    const data = await api.batchDeleteStyle({ ids });
    styleMemory.selectedIds = [];
    await loadStyleMemory(true);
    if (
      styleMemory.drawerId &&
      styleMemory.drawerId !== '__new__' &&
      !styleMemory.examples.some((row) => row.id === styleMemory.drawerId)
    ) {
      closeStyleDrawer();
    }
    toast(`已删除 ${data.deleted} 条样本（⌘Z 可撤销）`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/* ---------------------------------------------------------------- 撤销 / 重做 */

/**
 * 撤销一步风格库写操作（2026-12-14 / T5）。
 *
 * 服务端回整份 store，这里**整份替换**：不做字段级反向操作，也就不会漏掉
 * 「删分组时样本归到 default」这种连带效果。撤销后清空选中集合——那些 id
 * 可能已经不存在了，留着会让批量条对着空气操作。
 */
export async function undoStyleMemory(): Promise<boolean> {
  try {
    const data = await api.undoStyleMemory();
    applyPayload(data);
    styleMemory.selectedIds = [];
    closeStyleDrawer();
    styleMemory.selecting = false;
    toast(`已撤销：${data.undone || '上一步操作'}`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function redoStyleMemory(): Promise<boolean> {
  try {
    const data = await api.redoStyleMemory();
    applyPayload(data);
    styleMemory.selectedIds = [];
    closeStyleDrawer();
    styleMemory.selecting = false;
    toast(`已重做：${data.redone || '下一步操作'}`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 按来源影片筛出样本（实现在纯模块 `lib/styleList.ts`，可被 node --test 直接加载）。 */
export { styleSources } from './styleList';

/**
 * 本机直跑蒸馏：让本地模型直接给出词偏好与规则草稿（不落盘）。
 *
 * sensitive 模式下服务端会在**发请求之前**拒绝远端地址；失败时只给一句人话。
 */
export async function runStyleDistillLocal(): Promise<void> {
  styleMemory.distillLocalBusy = true;
  styleMemory.distillError = '';
  try {
    const data = await api.styleDistillLocal({ profile: styleMemory.viewing });
    styleMemory.distillPrefs = data.term_prefs;
    styleMemory.distillRules = data.rules;
  } catch (err) {
    const detail = (err as Error).message;
    styleMemory.distillError = detail;
    styleMemory.distillPrefs = [];
    styleMemory.distillRules = [];
  } finally {
    styleMemory.distillLocalBusy = false;
  }
}

/** 把勾中的词偏好草稿写进库（走既有 `/term-prefs` 接口）。 */
export async function saveDistilledPrefs(): Promise<number> {
  let saved = 0;
  for (const row of styleMemory.distillPrefs) {
    const data = await api.saveStyleTermPref({
      profile: styleMemory.viewing || 'default',
      jp: row.jp,
      prefer: row.prefer,
      avoid: row.avoid,
    });
    if (data) saved += 1;
  }
  if (saved) {
    styleMemory.distillPrefs = [];
    await loadStyleMemory(true);
    toast(`已写入 ${saved} 条词偏好 · 之后翻译会按它对齐`);
  }
  return saved;
}

/* ---------------------------------------------------------------- 改原文联动提醒 */

/**
 * 风格库里存着这句原文吗？（改原文后提醒同步用）
 *
 * 用户实测：`ごくごく` 被 ASR 听错后收了进风格库，后来在核对台把它改成
 * `ガクガク`，风格库里那条**仍然留着错听文本**——它会继续作为 Few-Shot 喂给模型，
 * 教模型「这么译是对的」。所以改完原文要提醒一句。
 */
export function findStyleByJp(jp: string, profile = ''): StyleExample[] {
  const needle = normalizeForMatch(jp);
  if (!needle) return [];
  const scope = profile || styleMemory.active;
  return styleMemory.examples.filter(
    (row) =>
      String(row.profile || 'default') === scope &&
      normalizeForMatch(row.jp) === needle,
  );
}

/**
 * 改完原文后调用：找出同一句旧文本的风格样本，返回需要提醒的条数。
 *
 * 只**提醒**，不自动改——自动改会覆盖用户当初写下的对照（那可能正是他想保留的
 * 「当时 AI 怎么翻的」）。用户点了才走 `/examples` 更新。
 */
export async function syncStyleAfterSourceEdit(
  oldJp: string,
  newJp: string,
): Promise<number> {
  const stale = findStyleByJp(oldJp);
  if (!stale.length || !newJp.trim()) return 0;
  const ids = stale.map((row) => row.id).filter(Boolean);
  if (!ids.length) return 0;
  try {
    // 同步的是**原文**：译文是用户自己的终稿，不该被这次改动作动。
    for (const id of ids) {
      const row = styleMemory.examples.find((item) => item.id === id);
      if (!row) continue;
      await api.saveStyleExample({ id, jp: newJp.trim() });
    }
    await loadStyleMemory(true);
    toast(`已同步 ${ids.length} 条风格样本的原文（旧文本已过时）`);
    return ids.length;
  } catch (err) {
    toast((err as Error).message, 'error');
    return 0;
  }
}

/* ---------------------------------------------------------------- 通过率快照 */

/**
 * 记下「本片的初译通过率」——复利看板的数据来源。
 *
 * 现状：只有「全片收割 → 批量入库」才写 `film_metrics`，走单句采集的用户
 * 永远是 `0%`，看板看着像没积累。改成：**导出字幕 / 切走影片 / 打开风格库页**
 * 时自动记一次（轻量、不打扰：没有 AI 初译就不记）。
 */
export async function recordCurrentPassRate(): Promise<boolean> {
  const track = app.translations?.[app.trackLang];
  const list = track?.ai_initial || [];
  const texts = track?.texts || [];
  let withAi = 0;
  let accepted = 0;
  for (let index = 0; index < list.length; index += 1) {
    const ai = aiInitialAt(index).trim();
    if (!ai) continue;
    withAi += 1;
    const now = String(texts[index] ?? '').trim();
    if (now === ai) accepted += 1;
  }
  if (!withAi) return false; // 没有 AI 初译就没有通过率可言
  try {
    await api.styleFilmMetrics({
      profile: styleMemory.active || 'default',
      total_cues: withAi,
      ai_accepted_as_is: accepted,
    });
    await loadStyleMemory(true);
    return true;
  } catch {
    // 通过率是附加指标：写失败不打断用户正在做的事。
    return false;
  }
}

export function openStyleImport(): void {
  styleMemory.importOpen = true;
}

export function closeStyleImport(): void {
  styleMemory.importOpen = false;
}

export async function importStyleTriplets(): Promise<void> {
  const body = styleMemory.importText.trim();
  if (!body) {
    toast('先粘贴要导入的内容', 'warn');
    return;
  }
  styleMemory.importing = true;
  try {
    const data = await api.importStyleTriplets({ text: body, profile: styleMemory.viewing });
    await loadStyleMemory(true);
    styleMemory.importText = '';
    styleMemory.importOpen = false;
    toast(`已并入 ${data.imported} 条 · 跳过 ${data.skipped} 条`);
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, 'error');
  } finally {
    styleMemory.importing = false;
  }
}

let lastExportDir = '';

export async function exportStyleMemory(format: 'json' | 'tsv' | 'md'): Promise<void> {
  if (styleMemory.exporting) return;
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return;
  }
  const label = format === 'tsv' ? 'TSV 表格' : format === 'md' ? 'Markdown 表格' : 'JSON 备份';
  const suggested = lastExportDir
    ? `${lastExportDir}/translation-style.${format}`
    : `translation-style.${format}`;
  const picked = await bridge.pickSavePath(suggested, [{ name: label, extensions: [format] }], '导出翻译风格库');
  if (!picked) return;
  styleMemory.exporting = true;
  try {
    const data = await api.exportStyleMemory({ format, out: picked });
    const path = data.path || picked;
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    if (cut > 0) lastExportDir = path.slice(0, cut);
    toast(`已导出 ${data.count} 条风格样本（${path}）`, 'info', {
      label: '在访达中显示',
      run: () => void window.kikusub?.revealInFinder?.(path),
    });
  } catch (err) {
    toast(`导出失败：${(err as Error).message}`, 'error');
  } finally {
    styleMemory.exporting = false;
  }
}


/* ---------------------------------------------------------------- 翻译页的分组选择 */

const PROFILE_KEY = 'kikusub.styleProfile';

/** 「用户主动关掉」的哨兵值：与「从没设置过」区分开（S-B2 的全部理由）。 */
export const STYLE_OFF = 'off';

/**
 * 上次选择的风格分组。翻译页与复制提示词共用这一份。
 *
 * 三态，别再合并成两态（2026-12-13 / S-B2）：
 * - `''`：从没设置过 → **库里有样本时自动跟随 active_profile**；
 * - `'off'`：用户显式关掉了 → 一直关着，绝不偷偷打开；
 * - 其它：用户选定的分组 id。
 *
 * 旧实现只有 `''` 与分组 id 两态，于是「从没设置过」与「主动关闭」混在一起，
 * 而默认值是 `''` → 翻译页显示「风格校准：关闭」，用户攒了 52 条样本一次都没生效。
 */
export const styleProfileChoice = $state({
  value: (() => {
    try {
      return localStorage.getItem(PROFILE_KEY) ?? '';
    } catch {
      return '';
    }
  })(),
});

/**
 * 真正要用的分组：把三态收敛成「这次翻译带不带风格块」。
 *
 * @param exampleCount 库里现有样本条数（0 时永远返回空串——没有样本就没必要开）
 * @param activeProfile 后端给的当前分组 id
 */
export function resolveStyleProfile(exampleCount: number, activeProfile = 'default'): string {
  const choice = String(styleProfileChoice.value || '').trim();
  if (choice === STYLE_OFF) return '';
  if (choice) return choice;
  return exampleCount > 0 ? (activeProfile || 'default') : '';
}

/** 显式关闭：存哨兵值，下次启动仍然是关。 */
export function turnOffStyleProfile(): void {
  setStyleProfileChoice(STYLE_OFF);
}

export function setStyleProfileChoice(id: string): void {
  styleProfileChoice.value = id;
  try {
    localStorage.setItem(PROFILE_KEY, id);
  } catch {
    /* 隐私模式写不进去：这次会话仍然生效 */
  }
}

/** 当前翻译输出要用的分组（空串 = 关闭）。 */
export function currentStyleProfile(): string {
  return resolveStyleProfile(
    styleMemory.examples.length,
    String(styleMemory.active || 'default'),
  );
}
