/**
 * 专名词表 v2 的状态层（2026-12-13 · Q1-S3）。
 *
 * 三件事，全部走 `lib/glossaryApi.ts` 的薄接口，不在渲染层重算任何规则：
 *
 * 1. **实体卡**：读写沿用 v1 的 `open` 开关（既有 4 处入口不用改），
 *    但数据结构换成实体卡——`#each` 的键必须是稳定 `entity.id`，
 *    v1 用 `entry.src` 作键，改名字时会重建 DOM 丢焦点、同 `src` 还会静默覆盖。
 * 2. **冷启动发现**：`discoverAnchors()` 把 200 条压成几条锚点卡，
 *    每条自带「主稿 vs 副稿」两种写法与一键试听。
 * 3. **全片巡检 + 一步批量替换**：`scanFilm()` 出两层队列，`applyHits()`
 *    调 `/api/glossary/apply`（服务端一次 `record()`，`⌘Z` 一步全退回）。
 *
 * 为什么不写进 `store.svelte.ts`：那个文件有行数预算（红线 11），
 * 而这里只服务专名抽屉与核对台入口。
 */

import { untrack } from 'svelte';

import { app, applyCueSnapshot, loadTranslations, toast } from './store.svelte';
import { sidebarPrefs } from './sidebarPrefs.svelte';
import { applyTargets, hitCountsByEntity, hitKey } from './glossaryQueue';
import {
  GLOSSARY_WIDTH,
  MIN_STAGE_WIDTH,
  shouldCollapseInspectorForGlossary,
} from './glossaryLayout';

export { GLOSSARY_WIDTH, MIN_STAGE_WIDTH, shouldCollapseInspectorForGlossary };
import {
  glossaryApi,
  type GlobalMatchItem,
  type GlossaryAnchor,
  type GlossaryEntity,
  type GlossaryEntityPayload,
  type GlossaryExtractCandidate,
  type GlossaryHit,
  type GlossaryScanResponse,
} from './glossaryApi';

export type {
  GlobalMatchItem,
  GlossaryAnchor,
  GlossaryEntity,
  GlossaryExtractCandidate,
  GlossaryHit,
  GlossaryScanResponse,
};

/** 抽屉里的四个分区：实体卡 / 发现 / 巡检 / 批量。 */
export type GlossaryTab = 'entities' | 'discover' | 'scan';

export const glossary = $state<{
  entries: GlossaryEntity[];
  loading: boolean;
  saving: boolean;
  open: boolean;
  instantSwap: boolean;
  loadedKey: string;
  scope: 'series' | 'media';
  group: string;
  tab: GlossaryTab;
  /** 发现结果。`null` = 还没跑过（区别于「跑过但一条都没有」）。 */
  anchors: GlossaryAnchor[] | null;
  discovering: boolean;
  /** 巡检结果。 */
  scan: GlossaryScanResponse | null;
  scanning: boolean;
  applying: boolean;
  /** 待审队列里用户已确认要替换的命中（`entity_id|cue_index`）。 */
  picked: Record<string, true>;
  globalEntries: GlossaryEntity[];
  globalLoading: boolean;
  globalMatches: GlobalMatchItem[];
  extractBusy: boolean;
  extractCandidates: GlossaryExtractCandidate[];
  extractPromptText: string;
}>({
  entries: [],
  loading: false,
  saving: false,
  open: false,
  instantSwap: false,
  loadedKey: '',
  scope: 'series',
  group: '',
  tab: 'entities',
  anchors: null,
  discovering: false,
  scanning: false,
  scan: null,
  applying: false,
  picked: {},
  globalEntries: [],
  globalLoading: false,
  globalMatches: [],
  extractBusy: false,
  extractCandidates: [],
  extractPromptText: '',
});

let inspectorStashedByGlossary = false;
let instantSwapRaf = 0;

export function triggerGlossaryInstantSwap(): void {
  glossary.instantSwap = true;
  if (typeof requestAnimationFrame === 'undefined') return;
  if (instantSwapRaf) cancelAnimationFrame(instantSwapRaf);
  instantSwapRaf = requestAnimationFrame(() => {
    instantSwapRaf = requestAnimationFrame(() => {
      glossary.instantSwap = false;
      instantSwapRaf = 0;
    });
  });
}

export function clearGlossaryInspectorStash(): void {
  inspectorStashedByGlossary = false;
}

export function stashInspectorForGlossary(): void {
  if (app.inspectorOpen) {
    triggerGlossaryInstantSwap();
    inspectorStashedByGlossary = true;
    app.inspectorOpen = false;
  }
}

export function closeGlossaryOnViewChange(): void {
  if (instantSwapRaf && typeof cancelAnimationFrame !== 'undefined') {
    cancelAnimationFrame(instantSwapRaf);
    instantSwapRaf = 0;
  }
  glossary.instantSwap = false;
  glossary.open = false;
  inspectorStashedByGlossary = false;
}

/**
 * 打开抽屉并落到指定分区。
 *
 * 4 处入口（核对台顶栏 / 转写页胶囊 / 润色 & 重排顶栏 / 翻译顶栏）都只调这一个函数：
 * 「打开」这件事只有一个实现，避免某个入口忘了拉词表或落错分区。
 */
export function openGlossary(tab: GlossaryTab = 'entities'): void {
  glossary.tab = tab;
  // 只在核对台做这件事：抽屉开在别的页面时，检查器本来就不在布局里。
  const viewport = typeof window === 'undefined' ? 0 : window.innerWidth;
  if (
    app.view === 'review' &&
    app.inspectorOpen &&
    shouldCollapseInspectorForGlossary(viewport, sidebarPrefs.collapsed)
  ) {
    stashInspectorForGlossary();
  }
  glossary.open = true;
}

export function closeGlossary(): void {
  if (inspectorStashedByGlossary && app.view === 'review') {
    triggerGlossaryInstantSwap();
    app.inspectorOpen = true;
  }
  glossary.open = false;
  inspectorStashedByGlossary = false;
}

export function toggleGlossary(tab?: GlossaryTab): void {
  if (glossary.open) {
    closeGlossary();
    return;
  }
  openGlossary(tab);
}

// 队列的折叠 / 勾选 / 徽标计数都是**纯逻辑**，放在 `lib/glossaryQueue.ts`
// （`node --test` 直接加载，不必起浏览器）。这里只再导出，调用方路径不变。
export { hitKey, hitCountsByEntity, groupHitsByCue, applyTargets, scanSummaryText } from './glossaryQueue';

function keyOf(mediaPath: string, scope: string): string {
  return `${mediaPath || '__default__'}|${scope || 'series'}`;
}

/**
 * 正在飞的那一次请求（模块级）。
 *
 * 2026-12-14 T1：`GlossaryDrawer` / `ReviewGlossaryEntry` / `TranscribeView` 用
 * 空路径当缓存键（`__default__|series`），常驻挂载的 `PolishView` / `ReshapeView` /
 * `TranslateView` 用影片路径当键，两边在 `$effect` 里互相唤醒 —— 一边写
 * `loadedKey`，另一边立刻判「键不同」再拉一次，无限乒乓并狂刷 `GET /api/glossary`。
 * 所以这里有两道闸：**状态读取全部 untrack**（不让调用方 effect 被自己的写入唤醒），
 * 以及**同刻只发一条请求**（真并发也只打一次网络）。
 */
let inFlight: Promise<void> | null = null;
let inFlightPid = '';

/**
 * 读取词表（`force=true` 绕过缓存键判断）。
 *
 * 缓存键由**本函数自己**用 `untrack` 从 `app.media?.path` 算出，调用方不再传路径：
 * 传参时代各页各传一套（空串 / 影片路径），正是闪烁的根因。调用方只需在 effect 里
 * 读自己的依赖（`glossary.open` / `app.media?.id`），再
 * `untrack(() => void loadGlossary())`。
 */
export async function loadGlossary(force = false): Promise<void> {
  const { getActiveProjectId } = await import('./projectState');
  const pid = getActiveProjectId();
  const mediaPath = untrack(() => app.media?.path ?? '');
  const key = keyOf(mediaPath, untrack(() => glossary.scope));
  if (!force && untrack(() => glossary.loadedKey) === key) return;
  if (inFlight) {
    // 仅在同一工程内允许非强制刷新搭车；跨工程切换时必须发新请求，避免旧工程响应被丢弃导致词表永远为空。
    if (!force && inFlightPid === pid) return inFlight;
    await inFlight.catch(() => {});
  }
  glossary.loading = true;
  const run = (async () => {
    try {
      const res = await glossaryApi.list();
      if (pid !== getActiveProjectId()) return;
      glossary.entries = res.entities ?? [];
      glossary.scope = res.scope === 'media' ? 'media' : 'series';
      glossary.group = res.group || '';
      glossary.loadedKey = keyOf(mediaPath, glossary.scope);
      if (untrack(() => app.cues.length > 0)) {
        void matchGlobalForCurrentProject();
      } else {
        glossary.globalMatches = [];
      }
    } catch (err) {
      if (pid !== getActiveProjectId()) return;
      toast(err instanceof Error ? err.message : '读取专名词表失败', 'error');
    } finally {
      if (pid === getActiveProjectId()) glossary.loading = false;
    }
  })();
  inFlight = run;
  inFlightPid = pid;
  try {
    await run;
  } finally {
    if (inFlight === run) {
      inFlight = null;
      inFlightPid = '';
    }
  }
}

/** 整表保存。`scope` 变化时会顺带把词表搬到新作用域（服务端原子落盘）。 */
export async function saveGlossaryEntries(
  next: GlossaryEntityPayload[],
  scope?: 'series' | 'media',
): Promise<boolean> {
  glossary.saving = true;
  const target = scope ?? glossary.scope;
  try {
    const res = await glossaryApi.save({
      entities: next.map((item) => ({
        id: item.id ?? '',
        kind: item.kind ?? 'person',
        canonical: item.canonical ?? '',
        reading: item.reading ?? '',
        target: item.target ?? '',
        aliases: item.aliases ?? [],
        note: item.note ?? '',
        asr_hint: item.asr_hint ?? true,
      })),
      scope: target,
    });
    glossary.entries = res.entities ?? [];
    glossary.scope = res.scope === 'media' ? 'media' : 'series';
    glossary.group = res.group || '';
    // 作用域换了，缓存键必须跟着换：否则切回本片时会拿到上一作用域的旧列表。
    glossary.loadedKey = keyOf(app.media?.path || '', glossary.scope);
    return true;
  } catch (err) {
    toast(err instanceof Error ? err.message : '保存专名词表失败', 'error');
    return false;
  } finally {
    glossary.saving = false;
  }
}

/** 新建一张空白实体卡（不改后端，等用户填完再保存）。 */
export function blankEntity(kind: GlossaryEntity['kind'] = 'person'): GlossaryEntityPayload {
  return {
    id: '',
    kind,
    canonical: '',
    reading: '',
    target: '',
    aliases: [],
    note: '',
    asr_hint: true,
  };
}

/**
 * 冷启动「发现本片人名」。**纯本地 0 token**，只读不写。
 *
 * 结果里的 `suggested` 已经是可直接保存的实体形状；用户点「建为角色」时
 * 走 `adoptAnchor()`，把主稿 / 副稿两种写法一起收进别名池。
 */
export async function discoverAnchors(): Promise<void> {
  if (glossary.discovering) return;
  glossary.discovering = true;
  try {
    const res = await glossaryApi.discover({});
    glossary.anchors = res.anchors ?? [];
    glossary.tab = 'discover';
    if (!res.anchors?.length) {
      toast('没有识别到人名锚点：可以手动添加角色', 'info');
    } else {
      toast(`发现 ${res.anchors.length} 条锚点，确认后即可全片巡检`, 'info');
    }
  } catch (err) {
    toast(err instanceof Error ? err.message : '发现人名失败', 'error');
  } finally {
    glossary.discovering = false;
  }
}

/** 把一条发现锚点建成实体卡（已存在的同 canonical 会被合并别名）。 */
export async function adoptAnchor(anchor: GlossaryAnchor): Promise<void> {
  const suggested = anchor.suggested || {};
  const canonical = String(suggested.canonical || anchor.text || '').trim();
  if (!canonical) return;
  const existing = glossary.entries.find((item) => item.canonical === canonical);
  if (existing) {
    // 同名实体已存在：只把新发现的写法并进别名池，不新增第二张卡。
    const merged = [...existing.aliases];
    for (const alias of suggested.aliases ?? []) {
      if (alias && alias !== canonical && !merged.includes(alias)) merged.push(alias);
    }
    const next = glossary.entries.map((item) =>
      item.id === existing.id
        ? { ...item, aliases: merged, reading: item.reading || suggested.reading || '' }
        : item,
    );
    const ok = await saveGlossaryEntries(next);
    if (ok) toast(`已更新「${canonical}」的别名（共 ${merged.length} 个）`);
    return;
  }
  const next: GlossaryEntityPayload[] = [
    ...glossary.entries,
    {
      id: '',
      kind: (suggested.kind as GlossaryEntity['kind']) || 'person',
      canonical,
      reading: String(suggested.reading || anchor.reading || ''),
      target: '',
      aliases: (suggested.aliases ?? []).filter((alias) => alias && alias !== canonical),
      note: anchor.reason,
      asr_hint: true,
    },
  ];
  const ok = await saveGlossaryEntries(next);
  if (ok) toast(`已建为角色「${canonical}」，接着填译名即可`);
}

/** 全片巡检（纯本地，只读）。 */
export async function scanFilm(entityIds: string[] = []): Promise<void> {
  if (glossary.scanning) return;
  glossary.scanning = true;
  try {
    const res = await glossaryApi.scan({ entity_ids: entityIds });
    glossary.scan = res;
    glossary.picked = {};
    glossary.tab = 'scan';
    const total = res.summary?.candidates ?? 0;
    toast(
      total
        ? `巡检完成：确定命中 ${res.summary.exact} 处 · 疑似 ${res.summary.phonetic} 处待听审`
        : '巡检完成：全片没有可疑命中',
      'info',
    );
  } catch (err) {
    toast(err instanceof Error ? err.message : '全片巡检失败', 'error');
  } finally {
    glossary.scanning = false;
  }
}

/** 勾选 / 取消一条待审命中。 */
export function togglePick(hit: { entity_id: string; cue_index: number }): void {
  const key = hitKey(hit);
  if (glossary.picked[key]) delete glossary.picked[key];
  else glossary.picked[key] = true;
}

/**
 * 执行批量替换。
 *
 * - `mode="exact"`：把全部确定命中一次改完（Tier 1，可以放心全自动）；
 * - `mode="picked"`：只改用户在待审队列里勾选并听过的那些句（Tier 2）。
 *
 * 两条都走同一个端点和同一条历史：服务端只 `record()` 一次，`⌘Z` 一步全退回。
 */
export async function applyHits(mode: 'exact' | 'picked' = 'exact'): Promise<void> {
  if (glossary.applying) return;
  const hits: GlossaryHit[] = mode === 'exact'
    ? (glossary.scan?.exact ?? [])
    : (glossary.scan?.phonetic ?? []).filter((hit) => glossary.picked[hitKey(hit)]);
  if (!hits.length) {
    toast(mode === 'exact' ? '没有确定命中可替换' : '先勾选要替换的待审项', 'info');
    return;
  }
  const { cueIndices: indices, entityIds } = applyTargets(hits, glossary.picked, mode);
  glossary.applying = true;
  try {
    const res = await glossaryApi.apply({
      entity_ids: entityIds,
      cue_indices: indices,
      replace_targets: true,
      label: mode === 'exact' ? '专名统一（确定命中）' : '专名统一（逐条确认）',
    });
    if (!res.ok) {
      toast(res.detail || '没有可替换的内容', 'info');
      return;
    }
    // 快照与译文都要回灌：否则本地 base 与后端脱钩，下一句「原文已改」会错位。
    applyCueSnapshot(res as never);
    await loadTranslations();
    toast(
      `已统一 ${res.replaced_source} 处原文` +
        (res.replaced_target ? ` · ${res.replaced_target} 处译文` : '') +
        '（⌘Z 可一步退回）',
    );
    // 替换完重扫一次：命中数立刻归零，用户能看见「真的改完了」。
    await scanFilm(entityIds);
  } catch (err) {
    toast(err instanceof Error ? err.message : '批量替换失败', 'error');
  } finally {
    glossary.applying = false;
  }
}

/** 把一条巡检命中的错词**记为该实体的别名**（Tier 3 兜底：人工听出来的各种错法）。 */
export async function rememberHitAsAlias(hit: GlossaryHit): Promise<void> {
  const entity = glossary.entries.find((item) => item.id === hit.entity_id);
  if (!entity) return;
  const span = String(hit.span || '').trim();
  if (!span || span === entity.canonical || entity.aliases.includes(span)) {
    toast('这条写法已经在别名池里了', 'info');
    return;
  }
  const next = glossary.entries.map((item) =>
    item.id === entity.id ? { ...item, aliases: [...item.aliases, span] } : item,
  );
  const ok = await saveGlossaryEntries(next);
  if (ok) toast(`已把「${span}」记入「${entity.canonical}」的别名池`);
}

/** 丢弃某一层巡检结果（用户看完了）。 */
export function clearScan(): void {
  glossary.scan = null;
  glossary.picked = {};
}

// --------------------------------------------------------------------------- 我的总库 & 0-token 匹配

export async function loadGlobalGlossary(): Promise<void> {
  glossary.globalLoading = true;
  try {
    const res = await glossaryApi.listGlobal();
    glossary.globalEntries = res.entities ?? [];
  } catch (err) {
    toast(err instanceof Error ? err.message : '读取我的总库失败', 'error');
  } finally {
    glossary.globalLoading = false;
  }
}

export async function saveGlobalEntries(next: GlossaryEntityPayload[]): Promise<boolean> {
  glossary.globalLoading = true;
  try {
    const res = await glossaryApi.saveGlobal(next, false);
    glossary.globalEntries = res.entities ?? [];
    return true;
  } catch (err) {
    toast(err instanceof Error ? err.message : '保存我的总库失败', 'error');
    return false;
  } finally {
    glossary.globalLoading = false;
  }
}

export async function seedStarterGlobal(): Promise<void> {
  glossary.globalLoading = true;
  try {
    const res = await glossaryApi.saveGlobal([], true);
    glossary.globalEntries = res.entities ?? [];
    toast(`已导入常用日语人名（总库共 ${glossary.globalEntries.length} 条）`);
  } catch (err) {
    toast(err instanceof Error ? err.message : '导入常用日语人名失败', 'error');
  } finally {
    glossary.globalLoading = false;
  }
}

export async function promoteEntityToGlobal(entity: GlossaryEntityPayload): Promise<void> {
  try {
    const res = await glossaryApi.promoteToGlobal([entity]);
    glossary.globalEntries = res.entities ?? [];
    toast(
      res.added
        ? `已将「${entity.canonical}」存到我的总库`
        : `已更新总库中的「${entity.canonical}」`,
    );
  } catch (err) {
    toast(err instanceof Error ? err.message : '存到总库失败', 'error');
  }
}

export async function matchGlobalForCurrentProject(): Promise<void> {
  const { getActiveProjectId } = await import('./projectState');
  const pid = getActiveProjectId();
  try {
    const res = await glossaryApi.matchGlobal();
    if (pid !== getActiveProjectId()) return;
    glossary.globalMatches = res.matches ?? [];
  } catch {
    // 静默失败，不打断主流程
  }
}

export async function adoptGlobalMatches(entities: GlossaryEntityPayload[]): Promise<boolean> {
  if (!entities.length) return false;
  const existing = new Set(glossary.entries.map((e) => e.canonical));
  const toAdd = entities.filter((e) => e.canonical && !existing.has(e.canonical));
  if (!toAdd.length) {
    glossary.globalMatches = [];
    return true;
  }
  const ok = await saveGlossaryEntries([...glossary.entries, ...toAdd]);
  if (ok) {
    const adoptedSet = new Set(toAdd.map((e) => e.canonical));
    glossary.globalMatches = glossary.globalMatches.filter(
      (m) => !adoptedSet.has(m.entity.canonical),
    );
    toast(`已从我的总库引入 ${toAdd.length} 条到当前工程`);
  }
  return ok;
}

// --------------------------------------------------------------------------- 双模式 AI 专名提取

export async function generateExtractPrompt(): Promise<string> {
  glossary.extractBusy = true;
  try {
    const res = await glossaryApi.buildExtractPrompt();
    glossary.extractPromptText = res.prompt || '';
    return glossary.extractPromptText;
  } catch (err) {
    toast(err instanceof Error ? err.message : '生成提取提示词失败', 'error');
    return '';
  } finally {
    glossary.extractBusy = false;
  }
}

export async function parseManualExtract(raw: string): Promise<void> {
  glossary.extractBusy = true;
  try {
    const res = await glossaryApi.parseExtractReply(raw);
    glossary.extractCandidates = res.candidates ?? [];
    if (!glossary.extractCandidates.length) {
      toast('未能从粘贴内容中识别出专名，请检查格式', 'info');
    } else {
      toast(`已解析出 ${glossary.extractCandidates.length} 条专名候选`);
    }
  } catch (err) {
    toast(err instanceof Error ? err.message : '解析外部回复失败', 'error');
  } finally {
    glossary.extractBusy = false;
  }
}

export async function runApiExtract(): Promise<void> {
  if (glossary.extractBusy) return;
  glossary.extractBusy = true;
  try {
    const key = (await window.kikusub?.aiKey?.get?.('global')) || '';
    const res = await glossaryApi.extractViaApi(key);
    glossary.extractCandidates = res.candidates ?? [];
    if (!glossary.extractCandidates.length) {
      toast('当前台词未提取到新的专名', 'info');
    } else {
      toast(`AI 提取完成：共 ${glossary.extractCandidates.length} 条候选`);
    }
  } catch (err) {
    toast(
      err instanceof Error ? err.message : '自动提取失败，可切换为外部手动模式',
      'error',
    );
  } finally {
    glossary.extractBusy = false;
  }
}

export async function adoptExtractedCandidates(
  selected: GlossaryExtractCandidate[],
): Promise<boolean> {
  if (!selected.length) return false;
  const byCanonical = new Map<string, GlossaryEntityPayload>(
    glossary.entries.map((e) => [e.canonical, { ...e, aliases: [...e.aliases] }]),
  );
  let added = 0;
  let updated = 0;
  for (const cand of selected) {
    const key = String(cand.canonical || '').trim();
    if (!key) continue;
    const prev = byCanonical.get(key);
    if (prev) {
      const mergedAliases = Array.from(
        new Set([...(prev.aliases ?? []), ...(cand.aliases ?? [])]),
      ).filter((a) => a && a !== key);
      byCanonical.set(key, {
        ...prev,
        reading: prev.reading || cand.reading || '',
        target: prev.target || cand.target || '',
        note: prev.note || cand.note || '',
        aliases: mergedAliases,
      });
      updated += 1;
    } else {
      byCanonical.set(key, {
        id: '',
        kind: cand.kind || 'person',
        canonical: key,
        reading: cand.reading || '',
        target: cand.target || '',
        aliases: (cand.aliases ?? []).filter((a) => a && a !== key),
        note: cand.note || '',
        asr_hint: true,
      });
      added += 1;
    }
  }
  const ok = await saveGlossaryEntries(Array.from(byCanonical.values()));
  if (ok) {
    glossary.extractCandidates = [];
    toast(`已加入当前工程：新增 ${added} 条${updated ? `，合并 ${updated} 条` : ''}`);
  }
  return ok;
}
