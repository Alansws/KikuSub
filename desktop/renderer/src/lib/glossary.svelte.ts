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

/**
 * 抽屉宽度（px）：与 `app.css` 的 `--glossary-w: 420px` 是同一个数。
 * 渲染层用它判断「打开抽屉会不会把字幕列挤到无法阅读」，见下面的 `openGlossary()`。
 */
export const GLOSSARY_WIDTH = 420;
/**
 * 打开抽屉时留给主舞台的**最小可用宽度**。
 *
 * 实测 1440 窗口下：侧栏 220 + 检查器 368 + 抽屉 420 = 1008，
 * 字幕列只剩 452px 且表格被压成一条——「不遮挡」变成了「挤没」。
 * 所以打开抽屉时，如果剩下的宽度不足以让核对台正常阅读，
 * 就自动收起检查器（它能用 ⧉ 一键叫回），把宽度让给抽屉。
 * 540 ≈ 画面在 16:9 下的最小可看清宽度 + 表格三列。
 */
export const MIN_STAGE_WIDTH = 540;
import {
  glossaryApi,
  type GlossaryAnchor,
  type GlossaryEntity,
  type GlossaryEntityPayload,
  type GlossaryHit,
  type GlossaryScanResponse,
} from './glossaryApi';

export type { GlossaryAnchor, GlossaryEntity, GlossaryHit, GlossaryScanResponse };

/** 抽屉里的四个分区：实体卡 / 发现 / 巡检 / 批量。 */
export type GlossaryTab = 'entities' | 'discover' | 'scan';

export const glossary = $state<{
  entries: GlossaryEntity[];
  loading: boolean;
  saving: boolean;
  open: boolean;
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
}>({
  entries: [],
  loading: false,
  saving: false,
  open: false,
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
});

/**
 * 打开抽屉并落到指定分区。
 *
 * 4 处入口（核对台顶栏 / 转写页胶囊 / 润色 & 重排顶栏 / 翻译顶栏）都只调这一个函数：
 * 「打开」这件事只有一个实现，避免某个入口忘了拉词表或落错分区。
 */
export function openGlossary(tab: GlossaryTab = 'entities'): void {
  glossary.tab = tab;
  glossary.open = true;
  // 只在核对台做这件事：抽屉开在别的页面时，检查器本来就不在布局里。
  const viewport = typeof window === 'undefined' ? 0 : window.innerWidth;
  const sidebar = sidebarPrefs.collapsed ? 52 : 220;
  const inspector = app.view === 'review' && app.inspectorOpen ? 368 : 0;
  if (viewport && viewport - sidebar - inspector - GLOSSARY_WIDTH < MIN_STAGE_WIDTH) {
    app.inspectorOpen = false;
  }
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

/**
 * 读取词表（`force=true` 绕过缓存键判断）。
 *
 * 缓存键由**本函数自己**用 `untrack` 从 `app.media?.path` 算出，调用方不再传路径：
 * 传参时代各页各传一套（空串 / 影片路径），正是闪烁的根因。调用方只需在 effect 里
 * 读自己的依赖（`glossary.open` / `app.media?.id`），再
 * `untrack(() => void loadGlossary())`。
 */
export async function loadGlossary(force = false): Promise<void> {
  const mediaPath = untrack(() => app.media?.path ?? '');
  const key = keyOf(mediaPath, untrack(() => glossary.scope));
  if (!force && untrack(() => glossary.loadedKey) === key) return;
  if (inFlight) {
    // 不强制刷新时直接搭车；强制刷新则等这一条收尾后再发自己的（结果要更新）。
    if (!force) return inFlight;
    await inFlight.catch(() => {});
  }
  glossary.loading = true;
  const run = (async () => {
    try {
      const res = await glossaryApi.list();
      glossary.entries = res.entities ?? [];
      glossary.scope = res.scope === 'media' ? 'media' : 'series';
      glossary.group = res.group || '';
      glossary.loadedKey = keyOf(mediaPath, glossary.scope);
    } catch (err) {
      toast(err instanceof Error ? err.message : '读取专名词表失败', 'error');
    } finally {
      glossary.loading = false;
    }
  })();
  inFlight = run;
  try {
    await run;
  } finally {
    if (inFlight === run) inFlight = null;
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
