/**
 * 章节 / 时刻点标记的渲染层状态（独立于两个大文件）。
 *
 * 服务端是唯一真源：每次增删改都整表提交（`POST /api/chapters`）或走原子端点
 * （`POST /api/chapters/renumber` / `split`），回来的是**已归一化**的列表 + 一步历史。这样：
 * - ⌘Z 走 `Session.history` 那条统一时间线，没有第二套撤销栈；
 * - 切换影片 / 重启后由服务端按媒体身份落盘恢复（`core/chapters.py`）；
 * - 前端不做时间排序/衔接计算，展示与导出永远同一口径；
 * - 每次提交后同步刷新 `exporter.clip`（若当前处理范围命中改名/重排的章节，不额外记历史）。
 */

import { registerHistoryChaptersCallback } from './historyStore.svelte';
import { registerProjectResetHook } from './projectLifecycle.svelte';
import {
  api,
  type ActiveScopeInfo,
  type ChapterGap,
  type ChapterMark,
  type ChaptersPayload,
} from './api';
import type { ChapterLeaseInfo } from './cuesApi';
import { CoverageGate, mergeCoverage } from './chapterCoverage';
import {
  autoChapterName,
  DEFAULT_CHAPTER_TEMPLATE,
  findUncoveredGaps,
  hasOutOfOrderNumbers,
  isAutoTitle,
  normalizeTemplate,
  renumberMarksByTime,
} from './chapterNaming';
import {
  beginDraft,
  beginFreeDraft,
  MIN_CHAPTER_SPAN,
  readyError,
  setDraftTitle,
  setEdge,
  toMarkTimes,
  type ChapterDraft,
  type DraftEdge,
} from './chapterDraft';
import { isFullClip } from './clipRange';
import { app, exporter, play, seekTo, setView, syncExportClipSilent, toast } from './store.svelte';
import { tcShort } from './time';

export const chapters = $state({
  marks: [] as ChapterMark[],
  /** 服务端算好的实际区间数（写入容器后播放器看到的段数）。 */
  layoutCount: 0,
  /** 是否存在「时间顺序与模板编号倒挂」（如 章节四 排在 章节一 前）。 */
  outOfOrderNumbers: false,
  /** 影片中尚未被区间章节覆盖的空白段（≥ 30s）。 */
  uncoveredGaps: [] as ChapterGap[],
  /** 服务端当前会话锁定的活跃作用域（Agent / CLI / 章节联动）。 */
  activeScope: null as ActiveScopeInfo | null,
  /** 并行分章模式下的活跃内存租约列表。 */
  activeLeases: [] as ChapterLeaseInfo[],
  loading: false,
  saving: false,
  error: '',
  /** 当前列表属于哪部影片：换片时用来判断要不要清空。 */
  forPath: '',
  /** 核对台当前的时间选区（由 ReviewView 同步过来）：「将选区设为章节」要用。 */
  selection: null as { start: number; end: number } | null,
  /**
   * 章节草稿：支持全局 `I` / `O` 新建章节（`from === null`）或把已有时刻点补成区间（`from !== null`）。
   *
   * 只在渲染层、不进服务端也不进历史——纯逻辑在 `lib/chapterDraft.ts`。
   */
  draft: null as ChapterDraft | null,
});

/** 区间章节数（`end !== null` 且 `end > start`）；时刻点不计入。 */
export function chapterCount(): number {
  return chapters.marks.filter((mark) => mark.end !== null && mark.end > mark.start).length;
}

/** 独立时刻点数（`end === null`）；不充作章节、不切分章节。 */
export function pointCount(): number {
  return chapters.marks.filter((mark) => mark.end === null).length;
}

/**
 * 请求序号：连续改名 / 连续删除时，较慢的旧响应不能把新列表盖回去。
 */
let loadSeq = 0;
let saveSeq = 0;

/** 新标记的短 id。不需要全局唯一，只需要在列表里可寻址。 */
function newId(): string {
  const rand = Math.random().toString(36).slice(2, 8);
  return `ch-${Date.now().toString(36)}-${rand}`;
}

function currentPath(): string {
  return app.media?.path ?? '';
}

/** 章节自动命名模板（设置页可改；读不到时用默认「章节{num}」）。 */
function nameTemplate(): string {
  return normalizeTemplate(app.settings?.chapter_name_template ?? DEFAULT_CHAPTER_TEMPLATE);
}

/** 插删章节时是否自动按时间顺序重排模板编号（已确认默认开启）。 */
export function autoRenumberEnabled(): boolean {
  return app.settings?.chapter_auto_renumber !== false;
}

/** 按当前模板给候选区间起名（序号只数区间章节，按起点排序）。 */
function autoName(candidate: { id?: string; start: number; end: number | null }): string {
  return autoChapterName(nameTemplate(), chapters.marks, candidate);
}

function maybeAutoRenumber(marks: ChapterMark[], active = autoRenumberEnabled()): ChapterMark[] {
  if (!active) return marks;
  return renumberMarksByTime(marks, nameTemplate(), { onlyAuto: true });
}

function timecode(seconds: number): string {
  const total = Math.max(0, seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = Math.floor(total % 60);
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${String(h).padStart(2, '0')}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** 在改名 / 重排 / 改时之前先找出当前 `exporter.clip` 绑定的章节 ID，便于提交后精准同步。 */
function currentClipChapterId(marks: readonly ChapterMark[]): string {
  const clip = exporter.clip;
  if (isFullClip(clip)) return '';
  if (clip.chapterId) return clip.chapterId;
  const hit = marks.find(
    (mark) =>
      mark.end !== null &&
      Math.abs(mark.start - clip.start) < 0.05 &&
      Math.abs(mark.end - clip.end) < 0.05,
  );
  return hit?.id ?? '';
}

/** 章节落盘后同步刷新 `exporter.clip` 的标题与边界（不额外制造无意义历史步）。 */
function syncExporterClip(marks: readonly ChapterMark[], matchedId = ''): void {
  const clip = exporter.clip;
  if (isFullClip(clip)) return;
  // 多章选择（`segments`）是**另一套状态**：它的边界是由几个章节拼出来的，
  // 不是任何单个章节的区间。这里一旦按单章改写，`segments` 会被抹掉，
  // 弹层勾选立刻失效（2026-12 实测：勾第 2 章后 `segments` 消失，只剩单段）。
  // 多段时只按 ID 同步标题，边界与段列表原样保留。
  if (clip.segments?.length) {
    if (!matchedId) return;
    const picked = marks.find((item) => item.id === matchedId && item.end !== null);
    if (!picked) return;
    const title = (picked.title || '').trim();
    const segments = clip.segments.map((seg) =>
      seg.chapterId === matchedId && title ? { ...seg, label: title } : seg,
    );
    // 只有标题真的变了才静默同步：无条件写 exporter.clip 会触发导出页 / 同步副作用，
    // 在「设为范围」+ 章节重排的链路上曾把前端打进刷新循环（2026-12-16 Stage 5 实测）。
    if (segments.every((seg, i) => seg.label === clip.segments![i].label)) return;
    syncExportClipSilent({ ...clip, segments });
    return;
  }
  const targetId = matchedId || clip.chapterId || '';
  let mark = targetId ? marks.find((item) => item.id === targetId && item.end !== null) : undefined;
  if (!mark) {
    mark = marks.find(
      (item) =>
        item.end !== null &&
        Math.abs(item.start - clip.start) < 0.05 &&
        Math.abs(item.end - clip.end) < 0.05,
    );
  }
  if (!mark || mark.end === null) return;
  const nextLabel = (mark.title || '').trim() || clip.label;
  const changed =
    clip.label !== nextLabel ||
    clip.chapterId !== mark.id ||
    Math.abs(clip.start - mark.start) > 1e-3 ||
    Math.abs(clip.end - mark.end) > 1e-3;
  if (!changed) return;
  syncExportClipSilent({
    start: mark.start,
    end: mark.end,
    label: nextLabel,
    chapterId: mark.id,
  });
}

function applyPayload(data: ChaptersPayload, path: string, prevClipId = ''): void {
  const marks = data.marks ?? [];
  chapters.marks = marks;
  chapters.layoutCount = data.chapters?.length ?? 0;
  chapters.outOfOrderNumbers =
    data.out_of_order_numbers ?? hasOutOfOrderNumbers(marks, nameTemplate());
  chapters.uncoveredGaps =
    data.uncovered_gaps ??
    findUncoveredGaps(marks, data.duration || play.duration || app.media?.duration || 0);
  chapters.activeScope = data.active_scope ?? null;
  chapters.activeLeases = data.active_leases ?? [];
  chapters.forPath = path;
  // 时刻点草稿指向的标记已经不在了（别的窗口删掉 / 撤销掉）：草稿一起作废；新建自由草稿（from=null）保留
  if (chapters.draft?.from && !marks.some((mark) => mark.id === chapters.draft?.from)) {
    chapters.draft = null;
  }
  syncExporterClip(marks, prevClipId);
}

/** 读服务端标记；换片后旧列表必须先清空，避免把上一部的章节画到新片上。 */
export async function loadChapters(force = false): Promise<void> {
  const path = currentPath();
  if (!path || !app.connected) {
    chapters.marks = [];
    chapters.layoutCount = 0;
    chapters.outOfOrderNumbers = false;
    chapters.uncoveredGaps = [];
    chapters.activeScope = null;
    chapters.activeLeases = [];
    chapters.forPath = path;
    return;
  }
  if (!force && chapters.forPath === path && chapters.loading) return;
  const seq = ++loadSeq;
  chapters.loading = true;
  chapters.error = '';
  try {
    const data = await api.getChapters();
    if (currentPath() !== path || seq !== loadSeq) return;
    applyPayload(data, path);
  } catch (err) {
    chapters.error = (err as Error).message;
    chapters.marks = [];
    chapters.layoutCount = 0;
    chapters.outOfOrderNumbers = false;
    chapters.uncoveredGaps = [];
  } finally {
    chapters.loading = false;
    // 加载期间被闸门挡下的覆盖率请求在这里补一次（典型：首屏 loadChapters 还没回来，
    // workspaceSync 的首轮同步已经想刷覆盖率）。
    flushCoverageIfDirty();
  }
}

/**
 * 覆盖率刷新的请求序号（与 `loadSeq` 分开：整表加载的迟到响应不该被它影响，反之亦然）。
 */
let coverageSeq = 0;

/**
 * 忙（`loading` / `saving`）期间收到的覆盖率刷新请求排在这里，忙完补一次。
 * 逻辑本身在 `chapterCoverage.ts::CoverageGate`（纯函数，可 `node --test`）。
 */
const coverageGate = new CoverageGate();

/**
 * 「当前片章节还没加载过 → 自动整表加载一次」的去重键。
 *
 * 只自动拉一次是必须的：`loadChapters` 失败时不会写 `forPath`，若每次补刷都再拉一遍，
 * 「补刷 → 加载 → 补刷」就成环了。
 */
let coverageAutoLoadFor = '';

/** 忙完了补刷一次（`loadChapters` / `persist` / `renumber` / `split` 的 `finally` 调用）。 */
function flushCoverageIfDirty(): void {
  if (coverageGate.release() === 'run') void refreshChapterCoverage();
}

/**
 * 只刷新章节覆盖率（`cue_count` / 已译 / 过期 / 人耳 / 质检），**不整表替换**。
 *
 * 触发时机：字幕 / 译文 / 质检任一推进而章节表本身没动——典型场景就是 Agent 分章转录，
 * 后端落库只 `bump("cues")`，`chapters_rev` 不动，于是徽标一直显示「0 句」。
 *
 * 四条纪律：
 * - 只合 `coverage` 与 `activeScope`：用户正拖端点 / 正改标题时界面不能弹回去；
 * - 与整表加载 / 整表提交互斥（`loading` / `saving` 闸门），避免两份响应互相覆盖；
 * - 被闸门挡下的请求**不丢**，排进 `coverageGate`，等 `finally` 补一次（2026-12-14）；
 * - 失败**静默**：`loadChapters` 的 catch 会清空面板，这里绝不能走同一条路
 *   （一次网络抖动就把用户的章节列表清掉，比句数晚两秒更新糟得多）。
 */
export async function refreshChapterCoverage(): Promise<void> {
  const path = currentPath();
  if (!path || !app.connected) return;
  if (coverageGate.request(chapters.loading || chapters.saving) === 'queued') return;
  // 当前片章节还没加载过（`forPath` 不匹配）：这里只做增量合并，整表交给 `loadChapters`。
  if (chapters.forPath !== path) {
    if (coverageAutoLoadFor !== path) {
      coverageAutoLoadFor = path;
      void loadChapters(true);
    }
    return;
  }
  coverageAutoLoadFor = '';
  const seq = ++coverageSeq;
  const loadMark = loadSeq;
  try {
    const data = await api.getChapters();
    // 换片、整表重载、或又有一次更新的覆盖率请求：这份响应已经过期，直接丢掉。
    if (currentPath() !== path || seq !== coverageSeq || loadSeq !== loadMark) return;
    const next = mergeCoverage(chapters.marks, data.marks);
    if (next !== chapters.marks) chapters.marks = next;
    if (data.active_scope !== undefined) chapters.activeScope = data.active_scope ?? null;
    if (data.active_leases !== undefined) chapters.activeLeases = data.active_leases ?? [];
  } catch {
    /* 静默：见上 */
  }
}

/**
 * 整表保存（一步历史）。
 *
 * 乐观更新：先把新列表放到界面上（输入标题时不会卡），失败再回滚成服务端版本。
 */
async function persist(next: ChapterMark[], label: string): Promise<boolean> {
  const previous = chapters.marks;
  const prevClipId = currentClipChapterId(previous);
  const path = currentPath();
  const seq = ++saveSeq;
  chapters.marks = next;
  chapters.outOfOrderNumbers = hasOutOfOrderNumbers(next, nameTemplate());
  chapters.saving = true;
  chapters.error = '';
  try {
    const data = await api.saveChapters({ marks: next, label });
    if (currentPath() !== path || seq !== saveSeq) return false;
    applyPayload(data, path, prevClipId);
    return true;
  } catch (err) {
    if (seq === saveSeq) {
      chapters.marks = previous;
      chapters.outOfOrderNumbers = hasOutOfOrderNumbers(previous, nameTemplate());
    }
    chapters.error = (err as Error).message;
    toast(`章节标记保存失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    chapters.saving = false;
    // 保存期间（新建章节 / 改端点）收到的覆盖率请求不能丢：补一次。
    flushCoverageIfDirty();
  }
}

/**
 * 在播放头插一个时刻点（标题为空时给一个可改的默认名）。
 *
 * 返回是否落库成功：调用方（面板 / 浮动草稿条 / 快捷键 `M`）据此决定要不要清空输入框。
 * **不动 `chapters.draft`**——草稿（`I` / `O` 标起止进行中）与时刻点是两件事，
 * 底层 `applyPayload()` 本来就会保留 `draft`，插点不该把用户标了一半的章节丢掉。
 */
export async function addPointAtPlayhead(title = ''): Promise<boolean> {
  const start = Math.max(0, Math.min(play.time, play.duration || play.time));
  const mark: ChapterMark = {
    id: newId(),
    start: Math.round(start * 1000) / 1000,
    end: null,
    title: (title || '').trim() || `时刻点 ${timecode(start)}`,
  };
  const ok = await persist([...chapters.marks, mark], `新建时刻点「${mark.title}」`);
  if (ok) toast(`已插时刻点「${mark.title}」（${timecode(start)}）`);
  return ok;
}

/** 直接按起止时间（秒）新建一条区间章节（单步历史，遵循自动重排偏好）。 */
export async function addChapterByTimes(
  rawStart: number,
  rawEnd: number,
  title = '',
): Promise<boolean> {
  const duration = play.duration || app.media?.duration || 0;
  let start = Math.max(0, rawStart);
  let end = Math.max(0, rawEnd);
  if (end < start) [start, end] = [end, start];
  if (duration > 0) {
    start = Math.min(start, duration);
    end = Math.min(end, duration);
  }
  start = Math.round(start * 1000) / 1000;
  end = Math.round(end * 1000) / 1000;
  if (end - start < MIN_CHAPTER_SPAN) {
    toast('章节时长太短（至少 0.2 秒）', 'warn');
    return false;
  }
  const id = newId();
  const mark: ChapterMark = {
    id,
    start,
    end,
    title: (title || '').trim() || autoName({ id, start, end }),
  };
  const next = maybeAutoRenumber([...chapters.marks, mark]);
  const finalMark = next.find((item) => item.id === id) ?? mark;
  return await persist(next, `新建章节「${finalMark.title}」`);
}

/** 把当前时间选区设为一个章节区间。 */
export async function addRangeChapter(
  selection: { start: number; end: number } | null,
  title = '',
): Promise<void> {
  if (!selection || selection.end - selection.start < MIN_CHAPTER_SPAN) {
    toast('先框选一段波形，或直接按 I / O 标记章节起止', 'warn');
    return;
  }
  await addChapterByTimes(selection.start, selection.end, title);
}

/**
 * 一键把未覆盖空白段填入新建章节草稿（两端已就绪，可直接按 Enter 保存或按 I/O 微调边界）。
 */
export function addChapterFromGap(gap: { start: number; end: number }): void {
  const start = Math.round(Math.max(0, gap.start) * 1000) / 1000;
  const end = Math.round(Math.max(start + MIN_CHAPTER_SPAN, gap.end) * 1000) / 1000;
  chapters.draft = { from: null, title: '', start, end };
  seekTo(Math.min(start, play.duration || start));
  toast(
    `已填入空白段 ${timecode(start)} → ${timecode(end)}：按 Enter 立即保存，或用 I / O 微调边界`,
  );
}

/** 按时间顺序一键重排章节编号（调用服务端原子端点，单步可撤回并同步 active_scope）。 */
export async function renumberChapters(onlyAuto = true): Promise<boolean> {
  const path = currentPath();
  if (!path || !app.connected) return false;
  const prevClipId = currentClipChapterId(chapters.marks);
  chapters.saving = true;
  chapters.error = '';
  try {
    const data = await api.renumberChapters({ only_auto: onlyAuto });
    if (currentPath() !== path) return false;
    applyPayload(data, path, prevClipId);
    const changed = Number(data.changed ?? 0);
    if (changed > 0) {
      toast(`已按时间重排章节编号（更新 ${changed} 章，可 ⌘Z 撤回）`);
    } else {
      toast('章节编号已按时间有序，无需重排');
    }
    return true;
  } catch (err) {
    chapters.error = (err as Error).message;
    toast(`重排章节编号失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    chapters.saving = false;
    flushCoverageIfDirty();
  }
}

/** 在当前播放头位置将指定区间章节一分为二（单步可撤回）。 */
export async function splitChapterAtPlayhead(id: string): Promise<boolean> {
  const target = chapters.marks.find((mark) => mark.id === id);
  if (!target || target.end === null) {
    toast('只能拆分有起止时间的区间章节', 'warn');
    return false;
  }
  const at = Math.round(play.time * 1000) / 1000;
  if (at - target.start < MIN_CHAPTER_SPAN || target.end - at < MIN_CHAPTER_SPAN) {
    toast(
      `请先把播放头移到「${target.title || '该章节'}」内部（${timecode(target.start)}–${timecode(target.end)}）再拆分`,
      'warn',
    );
    return false;
  }
  const path = currentPath();
  const prevClipId = currentClipChapterId(chapters.marks);
  chapters.saving = true;
  chapters.error = '';
  try {
    const data = await api.splitChapter({
      target: id,
      at,
      auto_renumber: autoRenumberEnabled(),
    });
    if (currentPath() !== path) return false;
    applyPayload(data, path, prevClipId);
    toast(`已在 ${timecode(at)} 拆分「${target.title || '章节'}」（可 ⌘Z 撤回）`);
    return true;
  } catch (err) {
    chapters.error = (err as Error).message;
    toast(`拆分章节失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    chapters.saving = false;
    flushCoverageIfDirty();
  }
}

/** 改标题 / 起止时间。`end === null` 表示改回时刻点。 */
export async function updateMark(
  id: string,
  patch: Partial<Pick<ChapterMark, 'start' | 'end' | 'title'>>,
  label = '',
): Promise<void> {
  const target = chapters.marks.find((mark) => mark.id === id);
  if (!target) return;
  const next = chapters.marks.map((mark) => (mark.id === id ? { ...mark, ...patch } : mark));
  const action = label || (patch.title !== undefined ? '重命名章节' : '调整章节时间');
  await persist(next, `${action}「${(patch.title ?? target.title) || '未命名'}」`);
}

/** 删除一条（删除区间章节时遵循自动重排偏好，单步历史）。 */
export async function removeMark(id: string): Promise<void> {
  const target = chapters.marks.find((mark) => mark.id === id);
  if (!target) return;
  if (chapters.draft?.from === id) chapters.draft = null;
  const remaining = chapters.marks.filter((mark) => mark.id !== id);
  const next = target.end !== null ? maybeAutoRenumber(remaining) : remaining;
  await persist(next, `删除章节「${target.title || '未命名'}」`);
}

/** 点标记跳转（不自动播放：与核对台单击跳转同一口径）。 */
export function seekToMark(id: string): void {
  const target = chapters.marks.find((mark) => mark.id === id);
  if (!target) return;
  seekTo(Math.min(target.start, play.duration || target.start));
}

/**
 * 把区间章节填进转写页的两个时间输入框并切过去。
 */
export function useChapterAsTranscribe(mark: {
  id: string;
  start: number;
  end: number | null;
  title: string;
}): void {
  if (mark.end === null) return;
  app.slice = {
    start: tcShort(mark.start),
    end: tcShort(mark.end),
    nonce: (app.slice?.nonce ?? 0) + 1,
    origin: 'chapter',
    label: mark.title,
  };
  setView('transcribe');
  toast(`已把「${mark.title || '未命名'}」填进转写页的时间区间，可直接局部转写`);
}

/** 供导出页判断「存在标记时默认开启」。 */
export function hasChapters(): boolean {
  return chapters.marks.length > 0;
}

export function clearChaptersState(): void {
  chapters.marks = [];
  chapters.layoutCount = 0;
  chapters.outOfOrderNumbers = false;
  chapters.uncoveredGaps = [];
  chapters.activeScope = null;
  chapters.activeLeases = [];
  chapters.forPath = '';
  chapters.selection = null;
  chapters.draft = null;
  // 上一部片攒下的覆盖率请求不该刷到新片上。
  coverageGate.reset();
  coverageAutoLoadFor = '';
}

// ---------------------------------------------------------------- 章节草稿

/**
 * 从一条时刻点开草稿。
 */
export function beginChapterDraft(id: string, edge: DraftEdge): void {
  const mark = chapters.marks.find((item) => item.id === id);
  if (!mark) return;
  if (mark.end !== null) {
    toast('这条已经是区间章节，直接在列表里编辑起止时间', 'warn');
    return;
  }
  chapters.draft = beginDraft({ id: mark.id, title: mark.title, time: mark.start, edge });
  const at = timecode(mark.start);
  toast(
    edge === 'end'
      ? `已把 ${at} 记作章末：定位到起点后按 I`
      : `已把 ${at} 记作章首：定位到终点后按 O`,
  );
}

/** 从面板「用 I/O 标起止」按钮开启自由建章草稿（以当前播放头作为入点）。 */
export function startFreeChapterDraft(title = ''): void {
  if (!app.media) {
    toast('请先打开媒体文件', 'warn');
    return;
  }
  const t = play.time;
  chapters.draft = beginFreeDraft({
    edge: 'start',
    time: t,
    duration: play.duration || app.media?.duration || 0,
    title,
  });
  toast(`已设章节入点 ${timecode(t)}：移到终点按 O，再按 Enter 保存`);
}

/** 修改当前草稿里的可选标题。 */
export function setChapterDraftTitle(title: string): void {
  if (!chapters.draft) return;
  chapters.draft = setDraftTitle(chapters.draft, title);
}

/**
 * 剪辑级全局 `I` / `O` 落点（核对台随时可按）：
 *
 * - 无草稿时自动开启一份自由新建章节草稿（`from: null`）并落位入点或出点；
 * - 已有草稿时落另一端或微调已定端点；两端都齐后即可按 `Enter` 一步保存。
 */
export function setChapterDraftEdge(edge: DraftEdge, time: number): void {
  if (!app.media) {
    toast('请先打开媒体文件', 'warn');
    return;
  }
  const duration = play.duration || app.media?.duration || 0;
  const draft = chapters.draft;
  if (!draft) {
    const fresh = beginFreeDraft({ edge, time, duration });
    chapters.draft = fresh;
    const at = timecode((edge === 'start' ? fresh.start : fresh.end) ?? time);
    toast(
      edge === 'start'
        ? `已设章节入点 ${at}：移动播放头按 O 设出点`
        : `已设章节出点 ${at}：移动播放头按 I 设入点`,
    );
    return;
  }
  const next = setEdge(draft, edge, time, duration);
  if (next.error) {
    toast(next.error, 'warn');
    return;
  }
  chapters.draft = next.draft;
}

/** 两端齐了就落库：新建章节或按 id 原地把时刻点升级成区间；一步历史，⌘Z 可退。 */
export async function saveChapterDraft(): Promise<boolean> {
  const draft = chapters.draft;
  const error = readyError(draft);
  if (!draft || error) {
    toast(error || '章节还差一端', 'warn');
    return false;
  }
  const times = toMarkTimes(draft);
  if (!times) {
    toast('章节太短（至少 0.2 秒）', 'warn');
    return false;
  }

  if (draft.from === null) {
    const id = newId();
    const rawTitle = draft.title.trim();
    const initialTitle = rawTitle || autoName({ id, start: times.start, end: times.end });
    const added: ChapterMark = { id, start: times.start, end: times.end, title: initialTitle };
    const next = maybeAutoRenumber([...chapters.marks, added]);
    const finalMark = next.find((item) => item.id === id) ?? added;
    chapters.draft = null;
    const ok = await persist(next, `新建章节「${finalMark.title}」`);
    if (ok) {
      toast(`已新建章节：${finalMark.title}（${timecode(times.start)} → ${timecode(times.end)}）`);
    }
    return ok;
  }

  const target = chapters.marks.find((mark) => mark.id === draft.from);
  if (!target) {
    chapters.draft = null;
    toast('原标记已经不存在了', 'warn');
    return false;
  }
  const editedTitle = draft.title.trim();
  const useEdited = Boolean(editedTitle && editedTitle !== target.title.trim());
  const renamed = useEdited
    ? editedTitle
    : isAutoTitle(target.title, nameTemplate())
      ? autoName({ id: target.id, start: times.start, end: times.end })
      : target.title;
  const updated = chapters.marks.map((mark) =>
    mark.id === draft.from ? { ...mark, start: times.start, end: times.end, title: renamed } : mark,
  );
  const next = maybeAutoRenumber(updated);
  const finalMark = next.find((item) => item.id === draft.from);
  const finalTitle = finalMark?.title || renamed;
  chapters.draft = null;
  const ok = await persist(next, `补全章节「${finalTitle || '未命名'}」`);
  if (ok) {
    toast(`章节已补全：${finalTitle}（${timecode(times.start)} → ${timecode(times.end)}）`);
  }
  return ok;
}

/** 取消草稿（Esc / 草稿条上的取消）。返回是否真的取消了一份草稿。 */
export function cancelChapterDraft(): boolean {
  if (!chapters.draft) return false;
  chapters.draft = null;
  return true;
}

registerProjectResetHook(clearChaptersState);
registerHistoryChaptersCallback(() => loadChapters(true));
