/**
 * 「清理句首语气词」面板的状态与提交（2026-12-09）。
 *
 * 为什么单独一个文件：`lib/store.svelte.ts` 与 `views/ReviewView.svelte` 有行数预算
 * （红线 11，只许变短），而这块状态只服务一个功能。结构照 `punctuationPanel.svelte.ts`
 * 抄，但有一处**刻意不同**：
 *
 * **前端一行清洗规则都不写。** 预览与提交都走 `POST /api/cues/clean-fillers`
 * （`dry_run: true` 预览 / `indices` 提交）。规则只有 `core/filler_clean.py` 一份，
 * 「面板上看到的 11 条」与「真跑出来的 11 条」因此不可能漂开——这比在 TS 里再抄一遍
 * 七条边界规则可靠得多（那七条每条都对应一个实测错误，抄错一条就静默删错句子）。
 *
 * 代价是每次改选项都要一次往返。本机 sidecar 的 `plan_clean` 是纯字符串处理
 * （291 条约 3ms），往返远大于计算，所以选项变化做了 `seq` 丢弃与 120ms 合流：
 * 连续点几下分段控件只会发最后一个请求。
 */

import { api, type FillerCleanResult } from './api';
import {
  app,
  applyCueSnapshot,
  loadCueHistory,
  play,
  scheduleDraftSave,
  setView,
  toast,
} from './store.svelte';

/** 面板偏好：档位与「范围」记住，命中列表每次重算。 */
const STORAGE_KEY = 'kikusub.fillerClean.v1';

export type FillerTier = 'safe' | 'all';
/** 范围：当前条 / 跟随会话作用域 / 全片。 */
export type FillerScope = 'current' | 'scope' | 'all';

/** 一条命中（服务端回落的结构，前端只渲染不计算）。 */
export interface FillerHit {
  index: number;
  before: string;
  after: string;
  removed: string[];
}

interface Prefs {
  tier?: FillerTier;
  /** 敏感档说明是否已读（读过就不每次都展开 InfoTooltip 的强调）。 */
  scope?: FillerScope;
}

function readPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const data = JSON.parse(raw) as Record<string, unknown>;
    return {
      tier: data.tier === 'all' || data.tier === 'safe' ? data.tier : undefined,
      scope:
        data.scope === 'current' || data.scope === 'scope' || data.scope === 'all'
          ? data.scope
          : undefined,
    };
  } catch {
    // 偏好不是关键数据，读坏了就当没存过
    return {};
  }
}

const prefs = readPrefs();

interface FillerState {
  open: boolean;
  tier: FillerTier;
  scope: FillerScope;
  /** 命中列表（服务端算的）。 */
  hits: FillerHit[];
  /** 用户取消勾选的下标（默认全选）。 */
  deselected: number[];
  /** 「以后别删」展开中的那些条（多词命中时点一下展开一排小按钮）。 */
  expanded: number[];
  /** 作用域内全部命中条数 / 总条数（统计行用）。 */
  totalInScope: number;
  total: number;
  rangeLabel: string;
  /** 用户词表条数（`extra` / `muted`），面板底部显示。 */
  wordCounts: { extra: number; muted: number };
  /** 服务端 redacted（敏感模式）：这时 `hits` 里没有正文。 */
  redacted: boolean;
  loading: boolean;
  /** 有没有拿到过一次预览：没有就不显示「清理 0 条」。 */
  ready: boolean;
}

export const fillerPanel = $state<FillerState>({
  open: false,
  tier: prefs.tier ?? 'safe',
  scope: prefs.scope ?? 'scope',
  hits: [],
  deselected: [],
  expanded: [],
  totalInScope: 0,
  total: 0,
  rangeLabel: '',
  wordCounts: { extra: 0, muted: 0 },
  redacted: false,
  loading: false,
  ready: false,
});

function persist() {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ tier: fillerPanel.tier, scope: fillerPanel.scope }),
    );
  } catch {
    // 隐私模式 / 配额满了：记住偏好是锦上添花
  }
}

/** 请求序号：只认最后一次回包，避免连点分段控件时旧结果覆盖新结果。 */
let seq = 0;
let inflight: Promise<void> | null = null;
let pendingTimer: ReturnType<typeof setTimeout> | null = null;

function scopeBody(): Record<string, unknown> {
  if (fillerPanel.scope === 'all') return { all_scopes: true };
  if (fillerPanel.scope === 'current') {
    // 「当前条」= 核对台当前选中的那一条（0 基 → 接口的 1 基条号区间）
    const index = Number.isInteger(play.selected) ? play.selected : -1;
    if (index >= 0 && index < app.cues.length) {
      return { from_index: index + 1, to_index: index + 1 };
    }
    return { all_scopes: true };
  }
  // 「处理范围」= 跟随会话 active_scope；没有作用域时服务端自动回落到全片
  return {};
}

function applyPreview(data: FillerCleanResult) {
  const rawHits = Array.isArray(data.hits) ? data.hits : [];
  const hits: FillerHit[] = rawHits
    .filter((item) => typeof item.index === 'number')
    .map((item) => ({
      index: Number(item.index),
      before: String(item.before ?? ''),
      after: String(item.after ?? ''),
      removed: Array.isArray(item.removed) ? item.removed.map((w) => String(w)) : [],
    }));
  // 敏感模式回的是 {index, removed_count}，没有正文 —— 面板只显示条号。
  fillerPanel.hits = hits;
  fillerPanel.redacted = Boolean(data.redacted);
  fillerPanel.totalInScope = Number(data.total_in_scope ?? 0);
  fillerPanel.total = Number(data.total ?? 0);
  const range = data.range ?? {};
  fillerPanel.rangeLabel =
    Number(range.from) && Number(range.to) ? `${range.from}–${range.to}` : '';
  const words = data.words ?? {};
  fillerPanel.wordCounts = { extra: Number(words.extra ?? 0), muted: Number(words.muted ?? 0) };
  // 命中集合变了：之前取消勾选的条号里，已经不再命中的直接丢掉（否则「已选」数会虚高）
  const hitSet = new Set(hits.map((hit) => hit.index));
  fillerPanel.deselected = fillerPanel.deselected.filter((index) => hitSet.has(index));
  fillerPanel.expanded = fillerPanel.expanded.filter((index) => hitSet.has(index));
  fillerPanel.ready = true;
}

/** 拉一次预览（服务端算，前端不计算）。失败只 toast，不清空已有结果。 */
export async function refreshFillerPreview(): Promise<void> {
  const mySeq = ++seq;
  fillerPanel.loading = true;
  try {
    const data = await api.cleanFillers({
      ...scopeBody(),
      tier: fillerPanel.tier,
      dry_run: true,
    });
    if (mySeq !== seq) return; // 更新的请求已经在路上，丢弃这份
    applyPreview(data);
  } catch (err) {
    if (mySeq === seq) toast((err as Error).message, 'error');
  } finally {
    if (mySeq === seq) fillerPanel.loading = false;
  }
}

/**
 * 选项变了：120ms 内多次改动只发最后一次。连点分段控件（安全档 → 全档 → 安全档）
 * 不会打三次请求，也不会让旧回包把新选项的统计盖掉。
 */
function schedulePreview(delay = 120) {
  if (pendingTimer) clearTimeout(pendingTimer);
  pendingTimer = setTimeout(() => {
    pendingTimer = null;
    inflight = refreshFillerPreview();
    void inflight;
  }, delay);
}

export function setFillerTier(tier: FillerTier) {
  if (fillerPanel.tier === tier) return;
  fillerPanel.tier = tier;
  persist();
  schedulePreview();
}

export function setFillerScope(scope: FillerScope) {
  if (fillerPanel.scope === scope) return;
  fillerPanel.scope = scope;
  persist();
  schedulePreview();
}

/** 勾 / 取消一条。默认全选，所以「取消」记成 `deselected`。 */
export function toggleFillerHit(index: number) {
  const at = fillerPanel.deselected.indexOf(index);
  if (at >= 0) fillerPanel.deselected.splice(at, 1);
  else fillerPanel.deselected.push(index);
}

export function setAllFillerHits(selected: boolean) {
  fillerPanel.deselected = selected ? [] : fillerPanel.hits.map((hit) => hit.index);
}

export function toggleFillerExpanded(index: number) {
  const at = fillerPanel.expanded.indexOf(index);
  if (at >= 0) fillerPanel.expanded.splice(at, 1);
  else fillerPanel.expanded.push(index);
}

/** 当前勾选的命中（提交时只发这些下标）。 */
export function selectedFillerHits(): FillerHit[] {
  const skip = new Set(fillerPanel.deselected);
  return fillerPanel.hits.filter((hit) => !skip.has(hit.index));
}

/** 本次会剥掉多少个词（统计行第二个数字）。 */
export function selectedFillerWordCount(): number {
  return selectedFillerHits().reduce((sum, hit) => sum + hit.removed.length, 0);
}

/**
 * 「以后别删这个词」：写进 `lexicon.json` 的 `muted`，然后**立刻用 dry_run 重算整表**。
 *
 * 为什么不本地把这行过滤掉：用户可能连着加第二个词，本地过滤之后第二次重算的
 * 命中集合会与后端不一致（比如 `ん、ふぅ…はぁ…ん、だす` 加掉一个词之后整条消失）。
 * 一次请求换一份和后端一致的结果，值得。
 */
export async function muteFillerWord(word: string): Promise<boolean> {
  const term = String(word || '').trim();
  if (!term) return false;
  try {
    const current = await api.fillers();
    const muted = Array.from(new Set([...current.muted, term]));
    // 加掉一个词之后，它在 `extra` 里的那条也该撤掉：留着会让面板继续把它显示成可删。
    const extra = current.extra.filter((item) => item !== term);
    await api.saveFillers({ extra, muted });
    await refreshFillerPreview();
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 打开面板：不在核对台就先切过去（与 ⌘F / ⌘⇧L 的行为一致）。 */
export function openFillerPanel() {
  if (app.view !== 'review') setView('review');
  fillerPanel.open = true;
  fillerPanel.ready = false;
  void refreshFillerPreview();
}

export function closeFillerPanel() {
  fillerPanel.open = false;
  if (pendingTimer) {
    clearTimeout(pendingTimer);
    pendingTimer = null;
  }
}

/**
 * 提交：只把**勾选的**下标发给服务端，服务端一次 `replace_review` = 一步历史。
 *
 * 请求体刻意不带 `cues`：改文本的规则在服务端，客户端不该有第二份，`cue.id` 的
 * 搬运也就在服务端构造 `SubtitleCue` 时完成（BUG-1 的那条纪律在 `routes_filler.py`
 * 里落地）。这里若改成走 `replace-all`，必须补 `cuesWithIds(...)`，否则清一次就丢标记。
 */
export async function applyFillerClean(): Promise<number> {
  if (fillerPanel.loading) return 0;
  const selected = selectedFillerHits();
  if (!selected.length) {
    toast('没有勾选任何一条');
    return 0;
  }
  const indices = selected.map((hit) => hit.index);
  fillerPanel.loading = true;
  try {
    const data = await api.cleanFillers({
      ...scopeBody(),
      tier: fillerPanel.tier,
      indices,
    });
    applyCueSnapshot(data as never);
    scheduleDraftSave();
    void loadCueHistory();
    fillerPanel.open = false;
    const count = Number(data.applied_indices?.length ?? indices.length);
    const words = selectedFillerWordCount();
    toast(`已清理 ${count} 条的句首语气词（${words} 个词，⌘Z 可一步撤回）`);
    return count;
  } catch (err) {
    toast((err as Error).message, 'error');
    return 0;
  } finally {
    fillerPanel.loading = false;
  }
}
