/**
 * 底栏与工作区同步相关的纯逻辑工具（零 runes / 零 Svelte 依赖，`node --test` 可直接加载）。
 */
import type {
  AgentTimelineEntry,
  Cue,
  ReviewBookmark,
  ReviewSource,
  TranslationTrack,
  UncertainFlag,
} from './api';

export interface DraftSnapshotLike {
  saving: boolean;
  exists: boolean;
  saved_at: number;
  count: number;
  path: string;
}

export interface DraftStatusDisplay {
  label: string;
  title: string;
  pending: boolean;
}

function stringArraysEqual(a: readonly string[] | undefined, b: readonly string[] | undefined): boolean {
  const lhs = a ?? [];
  const rhs = b ?? [];
  if (lhs.length !== rhs.length) return false;
  for (let i = 0; i < lhs.length; i += 1) {
    if (lhs[i] !== rhs[i]) return false;
  }
  return true;
}

export function cuesEqual(a: readonly Cue[], b: readonly Cue[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (
      (a[i].id ?? '') !== (b[i].id ?? '') ||
      a[i].start !== b[i].start ||
      a[i].end !== b[i].end ||
      a[i].text !== b[i].text
    ) {
      return false;
    }
  }
  return true;
}

export interface CueMetaSnapshot {
  uncertain: readonly UncertainFlag[];
  bookmark: ReviewBookmark | null;
  reviewSource: ReviewSource | null;
}

function uncertainDiffEqual(
  a: UncertainFlag['diff'],
  b: UncertainFlag['diff'],
): boolean {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return (
    (a.ja_before ?? '') === (b.ja_before ?? '') &&
    (a.ja_after ?? '') === (b.ja_after ?? '') &&
    (a.zh_before ?? '') === (b.zh_before ?? '') &&
    (a.zh_after ?? '') === (b.zh_after ?? '') &&
    (a.time_before ?? '') === (b.time_before ?? '') &&
    (a.time_after ?? '') === (b.time_after ?? '')
  );
}

function uncertainEqual(
  a: readonly UncertainFlag[],
  b: readonly UncertainFlag[],
): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    const x = a[i];
    const y = b[i];
    if (
      x.id !== y.id ||
      x.start !== y.start ||
      x.end !== y.end ||
      x.text !== y.text ||
      x.at !== y.at ||
      (x.note ?? '') !== (y.note ?? '') ||
      (x.status ?? '') !== (y.status ?? '') ||
      (x.agent_note ?? '') !== (y.agent_note ?? '') ||
      !uncertainDiffEqual(x.diff, y.diff)
    ) {
      return false;
    }
  }
  return true;
}

function bookmarkEqual(
  a: ReviewBookmark | null | undefined,
  b: ReviewBookmark | null | undefined,
): boolean {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return (
    a.time === b.time &&
    a.cue_index === b.cue_index &&
    a.cue_start === b.cue_start &&
    a.cue_end === b.cue_end &&
    a.text === b.text &&
    a.at === b.at
  );
}

function reviewSourceEqual(
  a: ReviewSource | null | undefined,
  b: ReviewSource | null | undefined,
): boolean {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return (
    (a.kind ?? '') === (b.kind ?? '') &&
    (a.engine ?? '') === (b.engine ?? '') &&
    (a.name ?? '') === (b.name ?? '') &&
    (a.path ?? '') === (b.path ?? '') &&
    (a.job_id ?? '') === (b.job_id ?? '') &&
    (a.apply ?? '') === (b.apply ?? '')
  );
}

export function cueMetaEqual(prev: CueMetaSnapshot, next: CueMetaSnapshot): boolean {
  return (
    uncertainEqual(prev.uncertain, next.uncertain) &&
    bookmarkEqual(prev.bookmark, next.bookmark) &&
    reviewSourceEqual(prev.reviewSource, next.reviewSource)
  );
}

/**
 * 比较本地平行译文映射与服务端返回列表是否内容完全一致。
 * 用于过滤「用户自己编辑译文引发的修订号上涨」，避免误弹「外部已更新 · 刷新」。
 */
export function translationsEqual(
  localMap: Record<string, TranslationTrack>,
  incomingItems: readonly TranslationTrack[],
): boolean {
  const localLangs = Object.keys(localMap);
  if (localLangs.length !== incomingItems.length) return false;
  const seen = new Set<string>();
  for (const item of incomingItems) {
    if (seen.has(item.lang)) return false;
    seen.add(item.lang);
    const local = localMap[item.lang];
    if (!local) return false;
    if (!stringArraysEqual(local.texts, item.texts)) return false;
    if (!stringArraysEqual(local.base, item.base)) return false;
  }
  return true;
}

/**
 * 判断底栏「质检」按钮是否处于激活高亮态。
 * 浮窗模式只看面板是否打开；停靠模式要求面板打开且处于核对台的「质检待核」页签。
 */
export function isQaButtonActive(input: {
  floating: boolean;
  open: boolean;
  inspectorOpen: boolean;
  inspectorTab: string;
  view: string;
}): boolean {
  if (input.floating) return Boolean(input.open);
  return Boolean(
    input.open && input.inspectorOpen && input.inspectorTab === 'qa' && input.view === 'review',
  );
}

/** 后台长任务胶囊点击后应跳转的工作区视图。 */
export function jobTargetView(kind: string | undefined): 'export' | 'review' | 'transcribe' {
  if (kind === 'export') return 'export';
  if (kind === 'proxy') return 'review';
  return 'transcribe';
}

/** 后台长任务胶囊的悬停提示文案。 */
export function jobActionTitle(kind: string | undefined, stage?: string): string {
  const target = jobTargetView(kind);
  const dest = target === 'export' ? '导出页' : target === 'review' ? '核对台' : '转写页';
  return `${stage || '后台任务进行中'}（点击回到${dest}）`;
}

/**
 * 格式化底栏工作草稿状态文案与提示，兜底 `saved_at <= 0` 并在条数漂移时给出提示。
 */
export function formatDraftStatus(
  draft: DraftSnapshotLike,
  currentCueCount: number,
): DraftStatusDisplay {
  const baseTitle = draft.path
    ? `每步修改已自动保存，无需手动 ⌘S；按 ⌘S 可立即强制落盘（${draft.path}）`
    : '每步修改已自动保存，无需手动 ⌘S；按 ⌘S 可立即强制落盘';

  if (draft.saving) {
    return {
      label: '正在自动保存…',
      title: draft.path ? baseTitle : '正在自动保存工作区…',
      pending: false,
    };
  }
  if (!draft.exists) {
    return {
      label: '等待自动保存',
      title: '每步修改已自动保存，无需手动 ⌘S；按 ⌘S 可立即强制落盘',
      pending: true,
    };
  }

  const hasValidTime = draft.saved_at > 0 && Number.isFinite(draft.saved_at);
  const when = hasValidTime
    ? new Date(draft.saved_at * 1000).toLocaleTimeString('zh-CN', {
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    : '';
  const baseLabel = when ? `已自动保存 ${when} · ${draft.count} 条` : `已自动保存 · ${draft.count} 条`;
  const drifted = currentCueCount > 0 && draft.count !== currentCueCount;
  const label = drifted ? `${baseLabel}（当前 ${currentCueCount} 条）` : baseLabel;
  const title = drifted
    ? `${baseTitle}；当前字幕共 ${currentCueCount} 条，后台即将自动同步（或按 ⌘S 立即落盘）`
    : baseTitle;

  return {
    label,
    title,
    pending: drifted,
  };
}

function timelineEntryEqual(a: AgentTimelineEntry, b: AgentTimelineEntry): boolean {
  return (
    a.id === b.id &&
    a.at === b.at &&
    a.label === b.label &&
    a.delta === b.delta &&
    a.stage === b.stage &&
    a.category === b.category &&
    a.focus_index === b.focus_index &&
    a.focus_time === b.focus_time &&
    (a.history_seq ?? null) === (b.history_seq ?? null) &&
    (a.pre_history_seq ?? null) === (b.pre_history_seq ?? null) &&
    (a.milestone_id ?? '') === (b.milestone_id ?? '') &&
    Boolean(a.undone) === Boolean(b.undone) &&
    Boolean(a.can_rollback) === Boolean(b.can_rollback)
  );
}

function globalTimelineEntryEqual(a: AgentTimelineEntry, b: AgentTimelineEntry): boolean {
  return (
    timelineEntryEqual(a, b) &&
    (a.project_id ?? '') === (b.project_id ?? '') &&
    (a.media_name ?? '') === (b.media_name ?? '') &&
    (a.media_path ?? '') === (b.media_path ?? '')
  );
}

/**
 * 以 `incoming` 为权威快照合并多工程全局 Agent 动态流（不累加 `prev`，避免已删除/重置工程残留幽灵条目）。
 */
export function mergeGlobalAgentFeed(
  prev: AgentTimelineEntry[],
  incoming: readonly AgentTimelineEntry[] | undefined,
  cap = 100,
): AgentTimelineEntry[] {
  if (!Array.isArray(incoming)) return prev;
  if (incoming.length === 0) return prev.length === 0 ? prev : [];

  const byKey = new Map<string, AgentTimelineEntry>();
  for (const row of incoming) {
    byKey.set(`${row.project_id ?? ''}:${row.id}`, row);
  }

  const sorted = Array.from(byKey.values()).sort((a, b) => {
    const dt = (Number(a.at) || 0) - (Number(b.at) || 0);
    if (dt !== 0) return dt;
    const pa = String(a.project_id ?? '');
    const pb = String(b.project_id ?? '');
    if (pa !== pb) return pa < pb ? -1 : 1;
    return Number(a.id) - Number(b.id);
  });
  const next = sorted.length > cap ? sorted.slice(sorted.length - cap) : sorted;

  if (next.length === prev.length) {
    let same = true;
    for (let i = 0; i < next.length; i += 1) {
      if (!globalTimelineEntryEqual(next[i], prev[i])) {
        same = false;
        break;
      }
    }
    if (same) return prev;
  }
  return next;
}

export type PipelineStageKey = 'transcribe' | 'review' | 'translate' | 'qa' | 'export';

/** 将当前与历史磁盘时间线里的阶段值归一到 5 阶段步进条。 */
export function normalizePipelineStage(stage: string | null | undefined): PipelineStageKey | '' {
  switch (String(stage || '').trim().toLowerCase()) {
    case 'transcribe':
    case 'script_align':
      return 'transcribe';
    case 'review':
    case 'polish':
    case 'retry':
    case 'structure':
      return 'review';
    case 'translate':
      return 'translate';
    case 'qa':
    case 'scan':
      return 'qa';
    case 'export':
      return 'export';
    default:
      return '';
  }
}

/** 将运行中任务 kind 映射到 5 阶段步进条；非流程任务（如 proxy）返回空串。 */
export function stageForRunningTask(kind: string | null | undefined): PipelineStageKey | '' {
  switch (String(kind || '').trim().toLowerCase()) {
    case 'transcribe':
    case 'dual':
    case 'script-align':
      return 'transcribe';
    case 'local_polish':
    case 'local_arbitrate':
    case 'local_structure':
    case 'ai-polish':
    case 'compare':
      return 'review';
    case 'local_translate':
    case 'ai-translate':
      return 'translate';
    case 'local_anomaly_scan':
      return 'qa';
    case 'export':
      return 'export';
    default:
      return '';
  }
}

/**
 * 判断一条时间线是否真正触发过本机 LM Studio / 本地视觉模型（严禁用 `category === 'local_llm'`，
 * 因为 Standard 模式的 `propose polish/translate` 也会被归入 `local_llm` 分类）。
 */
export function isLocalModelTimelineEntry(entry: { label?: string | null }): boolean {
  const label = String(entry?.label || '');
  return label.includes('本地') || label.includes('视觉提取') || label.includes('视觉探测');
}

/** 过滤旧版残留的静默检查点噪音条目。 */
export function effectiveTimelineEntries(
  entries: readonly AgentTimelineEntry[],
): AgentTimelineEntry[] {
  return entries.filter((entry) => entry.category !== 'checkpoint');
}

/** 仅当存在运行中流水线任务或时间线里确实出现过流水线阶段时，才渲染 5 阶段步进条。 */
export function hasActivePipelineStage(
  entries: readonly AgentTimelineEntry[],
  activeTask: { kind?: string } | null | undefined,
): boolean {
  if (stageForRunningTask(activeTask?.kind)) return true;
  return entries.some((entry) => Boolean(normalizePipelineStage(entry.stage)));
}

/**
 * 按 id 合并 Agent 操作时间线并截断至最近 `cap` 条。
 * 内容与现有数组完全一致时直接返回原数组引用，避免滑动监视抽屉期间触发无意义响应式重绘。
 */
export function mergeAgentTimeline(
  current: AgentTimelineEntry[],
  incoming: readonly AgentTimelineEntry[] | undefined,
  cap = 500,
): AgentTimelineEntry[] {
  if (!Array.isArray(incoming) || incoming.length === 0) return current;
  const byId = new Map<number, AgentTimelineEntry>();
  for (const row of current) {
    byId.set(row.id, row);
  }
  for (const row of incoming) {
    byId.set(row.id, row);
  }
  const merged = Array.from(byId.values()).sort((a, b) => a.id - b.id);
  const next = merged.length > cap ? merged.slice(merged.length - cap) : merged;
  if (next.length === current.length) {
    let same = true;
    for (let i = 0; i < next.length; i += 1) {
      if (!timelineEntryEqual(next[i], current[i])) {
        same = false;
        break;
      }
    }
    if (same) return current;
  }
  return next;
}
