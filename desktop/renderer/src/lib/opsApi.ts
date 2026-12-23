/**
 * 任务 / 报告 / 交接单 / 工作区状态 / 会话模式 API（2026-12-14 从 api.ts 抽出，红线 11）。
 */
import type { ApplyRangeRequest } from './api.gen';
import type { CueSnapshot } from './cuesApi';

export type OpsReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export interface JobSnapshot {
  id: string;
  kind: string;
  slot?: 'compute' | 'io';
  status: 'queued' | 'running' | 'paused' | 'cancelling' | 'done' | 'error' | 'cancelled';
  ratio: number;
  percent: number;
  stage: string;
  error: string;
  created_at: number;
  started_at: number;
  finished_at: number;
  elapsed: number;
  eta_s?: number | null;
  progress_pct?: number;
  elapsed_s?: number;
  silent_finish?: boolean;
  project_id?: string;
  media_name?: string;
  media_path?: string;
  result: Record<string, any> | null;
}

export interface JobEvent {
  type: 'snapshot' | 'start' | 'progress' | 'done' | 'error' | 'cancelled' | 'cancelling';
  job?: JobSnapshot;
  ratio?: number;
  percent?: number;
  stage?: string;
  message?: string;
  out_s?: number;
  duration?: number;
  speed?: string;
  /** 指数平滑后的剩余秒数（后端 `_progress_reader` 算，避免剩余时间乱跳）。 */
  eta_s?: number;
  /** 浮点百分比（0–100，保留 1 位小数显示用）。 */
  progress_pct?: number;
  /** 已耗时（秒）。 */
  elapsed_s?: number;
  /** 后端实测平均倍速（平滑后）。 */
  avg_speed?: number;
  /** 拆章导出：当前第几章 / 共几章 / 章名。 */
  batch_index?: number;
  batch_total?: number;
  current_label?: string;
  note?: string;
  job_percent?: number;
}

export interface ReportSection {
  id: string;
  title: string;
  headline: string;
  note?: string;
  empty_text?: string;
  hidden?: number;
  hidden_text?: string;
  count?: number;
  truncated?: number;
  total_degraded?: number;
  disabled?: boolean;
  items: any[];
}

export type ReportReadinessStatus = 'empty' | 'ready' | 'ready_with_notes' | 'needs_fix';

export interface ReportReadiness {
  status: ReportReadinessStatus;
  headline: string;
  blocker_count: number;
  advisory_count: number;
  source_only: boolean;
}

export interface ReportMetrics {
  cue_count: number;
  char_count: number;
  speech_duration_s: number;
  media_duration_s: number;
  coverage_ratio: number | null;
  avg_cps: number;
  p95_cps: number;
  max_cps: number;
  has_alt_track: boolean;
  alt_cue_count: number;
  chapter_count: number;
  translation: {
    exists: boolean;
    lang: string;
    translated: number;
    missing: number;
    stale: number;
    completion_ratio: number;
  };
}

export interface ReportIssueItem {
  id: string;
  cue_index: number | null;
  start: number;
  end: number;
  time_text: string;
  tag: string;
  summary: string;
}

export interface ReportIssueGroup {
  id: string;
  title: string;
  count: number;
  truncated: number;
  action: string;
  items: ReportIssueItem[];
}

export interface ReportLastRun {
  version: number;
  media_identity: string;
  media_path: string;
  job_id: string;
  media_name: string;
  media_duration_s: number;
  mode: 'dual' | 'single';
  primary_engine: string;
  primary_engine_label: string;
  secondary_engine: string;
  secondary_engine_label: string;
  secondary_error: string;
  secondary_cancelled: boolean;
  elapsed_s: number;
  rtf: number | null;
  speed_x: number | null;
  cue_count_initial: number;
  alt_cue_count: number;
  ensemble_count: number;
  separate_vocals: boolean;
  separate_mode: string;
  alignment_summary: string;
  interrupted: boolean;
  time_slice_desc: string;
  out_filename: string;
  out_path: string;
  finished_at: number;
  diagnostics?: {
    params: { label: string; value: string }[];
    engine_details: Record<string, unknown>;
  };
}

export interface TimelineAlignResult {
  ok: boolean;
  changed: number;
  fixed_overlaps: number;
  fixed_gaps: number;
  skipped: number;
  cue_count: number;
  counts: Record<string, number>;
  summary: { total: number; errors: number; warnings: number };
  can_undo: boolean;
  undo_label: string;
}

export interface ReportData {
  version?: number;
  job_id?: string;
  interrupted?: boolean;
  media_id?: string;
  media_name?: string;
  review_source?: string;
  sensitive?: boolean;
  out_filename?: string;
  out_path?: string;
  readiness?: ReportReadiness;
  metrics?: ReportMetrics;
  blockers?: ReportIssueGroup[];
  advisories?: ReportIssueGroup[];
  last_run?: ReportLastRun | null;
  diagnostics?: {
    params: { label: string; value: string }[];
    engine_details: Record<string, unknown>;
  };
  overview?: { label: string; value: string }[];
  params?: { label: string; value: string }[];
  quality?: {
    headline: string;
    blocker_count?: number;
    advisory_count?: number;
    coverage?: number;
    low_confidence?: number;
    missed?: number;
    hidden_missed?: number;
    dropped?: number;
    suspect?: number;
    nonverbal?: number;
    degraded?: number;
    has_findings?: boolean;
    qwen_limited?: boolean;
    engine_family?: string;
  };
  sections?: ReportSection[];
  raw_text: string;
}

export interface WorkspaceRevisions {
  workspace: number;
  cues: number;
  translations: number;
  qa: number;
  chapters: number;
  glossary: number;
  alt: number;
}

export type AgentCategory =
  | 'transcribe'
  | 'scan'
  | 'retry'
  | 'qa'
  | 'local_llm'
  | 'edit'
  | 'export'
  | 'checkpoint';

export interface AgentActivity {
  id?: number;
  source: string;
  category?: AgentCategory;
  label: string;
  stage?: string;
  scope_label?: string;
  delta?: string;
  at: number;
  focus_index: number | null;
  focus_time: number | null;
}

export interface AgentTimelineEntry {
  id: number;
  at: number;
  source: string;
  category: AgentCategory;
  label: string;
  stage: string;
  scope_label: string;
  delta: string;
  focus_index: number | null;
  focus_time: number | null;
  history_seq?: number | null;
  pre_history_seq?: number | null;
  milestone_id?: string;
  undone?: boolean;
  can_rollback?: boolean;
  project_id?: string;
  media_name?: string;
  media_path?: string;
}

export interface GlobalAgentFeed {
  active_project_id: string;
  entries: AgentTimelineEntry[];
  active_jobs: Array<Record<string, any>>;
  project_count: number;
}

export interface ActiveScope {
  kind: 'chapter' | 'range' | 'indices';
  source?: string;
  chapter_id: string;
  label: string;
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  cue_from?: number | null;
  cue_to?: number | null;
  cue_count?: number;
}

export interface ActiveJobTelemetry {
  id: string;
  kind: string;
  slot?: 'compute' | 'io';
  status: string;
  percent: number;
  stage: string;
  elapsed_s?: number;
  eta_s?: number | null;
  rate_label?: string;
  scope_label?: string;
  model?: string;
  context_length?: number | null;
  cancelable?: boolean;
  silent_finish?: boolean;
}

export interface ActiveLocalBatchTelemetry extends ActiveJobTelemetry {
  started_at?: number;
  done_batches?: number;
  total_batches?: number;
  current_range?: string;
  total_items?: number;
  done_items?: number;
  changed_so_far?: number;
  split_recoveries?: number;
  last_batch_s?: number | null;
  avg_batch_s?: number | null;
  trace_html?: string;
}

export interface WorkspaceStatus {
  session_id: string;
  project_id?: string;
  active_project_id?: string;
  media_id: string | null;
  workspace_revision: number;
  workspace_saved_at?: number;
  revisions: WorkspaceRevisions;
  cue_count: number;
  alt_cue_count?: number;
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
  history_cursor?: number;
  history_seq?: number;
  history_limit?: number;
  milestone_count?: number;
  mode: 'standard' | 'sensitive';
  sensitive: boolean;
  active_job: ActiveJobTelemetry | null;
  active_jobs?: ActiveJobTelemetry[];
  background_jobs?: Array<Record<string, any>>;
  active_local_batch?: ActiveLocalBatchTelemetry | null;
  active_scope?: ActiveScope | null;
  agent_activity: AgentActivity | null;
  agent_timeline?: AgentTimelineEntry[];
  trace_html?: string;
}

export interface SessionModeState {
  mode: 'standard' | 'sensitive';
  sensitive: boolean;
  remembered: boolean;
  media_path: string;
  workspace_revision: number;
}

export interface GlossaryEntry {
  src: string;
  dst: string;
  note: string;
}

export interface ScriptCleanPayload {
  strip_brackets?: boolean;
  strip_sfx?: boolean;
  strip_speakers?: boolean;
  strip_separators?: boolean;
}

export interface ScriptParseStats {
  total_lines: number;
  kept_lines: number;
  removed_lines: number;
  stripped_brackets: number;
  removed_annotations: number;
  removed_sfx: number;
  removed_separators: number;
  removed_speakers: number;
}

export interface ScriptParseResult {
  text: string;
  line_count: number;
  lines: Array<{ line_no: number; text: string }>;
  stats: ScriptParseStats;
  source: string;
}

export interface ScriptAlignStartPayload {
  media_id: string;
  lines?: Array<string | { line_no: number; text: string }>;
  text?: string;
  preset?: 'standard' | 'dlsite';
  engine?: string;
  language?: string;
  reuse_existing_cues?: boolean;
  separate_vocals?: boolean;
  max_chunk_s?: number;
}

export function opsApi(req: OpsReq) {
  return {
  // ---- 任务 ----
  createTranscribeJob: (payload: {
    media_id: string;
    kind?: 'transcribe' | 'dual';
    engine: string;
    secondary_engine?: string;
    secondary_params?: Record<string, unknown>;
    output_format?: string;
    save_beside?: boolean;
    start?: number | null;
    end?: number | null;
    keep_absolute_timeline?: boolean;
    apply?: 'replace' | 'append' | 'replace_range';
    alt_review?: boolean;
    separate_vocals?: boolean;
    separate_mode?: 'vad_only' | 'to_asr';
    params?: Record<string, unknown>;
    /** 音频急救：只有 `apply='dry_run'` + 选区时服务端才认（见 createRescueJob）。 */
    audio_rescue?: boolean;
  }) =>
    // 人声分离的两项默认值由调用方（store）补齐，见 lib/transcribeDefaults.ts：
    // 传输层不该读界面偏好，否则「这次为什么跑了分离」从调用栈看不出来。
    req<JobSnapshot>('/api/jobs', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  /**
   * 音频急救（阶段 A）：只为选区**生成候选**，绝不写字幕。
   *
   * 语义就是现有的 `dry_run`（只读试探、不改会话状态），只是多带
   * `audio_rescue=true`。候选音频由 `/media/rescue/<token>` 提供试听。
   */
  createRescueJob: (payload: {
    media_id: string;
    engine: string;
    start: number;
    end: number;
    params?: Record<string, unknown>;
  }) =>
    req<JobSnapshot>('/api/jobs', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        kind: 'transcribe',
        apply: 'dry_run',
        audio_rescue: true,
      }),
    }),

  /**
   * 音频急救（阶段 B）：把一条候选的**全部字幕**写进 `[start, end]`，一步历史。
   *
   * 服务端复用 `merge_replace_range()`：只替换真正被区间覆盖的旧句、邻句自动避让，
   * 区间外的字幕一条不动。
   */
  applyRange: (body: ApplyRangeRequest) =>
    req<
      CueSnapshot & {
        applied: string;
        label: string;
        start: number;
        end: number | null;
        inserted: number;
        removed: number;
        target_index: number | null;
      }
    >('/api/cues/apply-range', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 用另一个引擎把若干字幕窗口各听一遍；服务端只回文本、不落盘。 */
  createCompareJob: (payload: {
    media_id: string;
    engine: string;
    ranges: Array<{
      index: number;
      start: number;
      end: number;
      prev_end?: number;
      next_start?: number;
    }>;
    params?: Record<string, unknown>;
  }) => req<JobSnapshot>('/api/jobs', { method: 'POST', body: JSON.stringify({ ...payload, kind: 'compare' }) }),

  createProxyJob: (mediaId: string) =>
    req<JobSnapshot>('/api/jobs', {
      method: 'POST',
      body: JSON.stringify({ media_id: mediaId, kind: 'proxy' }),
    }),

  getJob: (id: string) => req<JobSnapshot>(`/api/jobs/${id}`),

  cancelJob: (id: string) => req<{ cancelled: boolean }>(`/api/jobs/${id}`, { method: 'DELETE' }),

  getReport: (jobId?: string) =>
    req<ReportData & { job_id: string; media_id: string; out_filename: string; out_path: string }>(
      `/api/report${jobId ? `?job_id=${jobId}` : ''}`,
    ),

  alignTimeline: (opts?: { preset?: 'standard' | 'dlsite'; all_scopes?: boolean; label?: string }) =>
    req<TimelineAlignResult>('/api/qa/timeline/align', {
      method: 'POST',
      body: JSON.stringify(opts ?? { preset: 'dlsite' }),
    }),

  getHandoffs: (status: 'all' | 'pending' | 'resolved' = 'all') =>
    req<{
      items: Array<{
        id: string;
        start: number;
        end: number;
        start_tc: string;
        end_tc: string;
        range_tc: string;
        range_tc_precise: string;
        dur: number;
        reason: string;
        tried_attempts: Array<{ summary?: string; [k: string]: any }>;
        raw_dbfs: number | null;
        vocals_dbfs: number | null;
        status: 'pending' | 'resolved';
        resolution: string;
        created_at: number;
        updated_at: number;
        chapter_id?: string;
        chapter_title?: string;
        between_cues?: {
          prev?: { i: number; end: number; end_tc: string } | null;
          next?: { i: number; start: number; start_tc: string } | null;
          label?: string;
        };
      }>;
      total: number;
      total_all?: number;
      shown: number;
      pending: number;
      pending_all?: number;
      resolved: number;
      resolved_all?: number;
      media_path: string;
      path: string;
    }>(`/api/handoff?status=${encodeURIComponent(status)}&all_scopes=1`),

  patchHandoff: (
    id: string,
    body: { status?: 'pending' | 'resolved'; resolution?: string; reason?: string },
  ) =>
    req<{
      item: Record<string, any>;
      items: Array<Record<string, any>>;
      total: number;
      pending: number;
      resolved: number;
    }>(`/api/handoff/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  deleteHandoff: (id: string) =>
    req<{
      removed: boolean;
      id: string;
      items: Array<Record<string, any>>;
      total: number;
      pending: number;
      resolved: number;
    }>(`/api/handoff/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  clearHandoffs: (onlyResolved = true) =>
    req<{
      removed: number;
      only_resolved: boolean;
      items: Array<Record<string, any>>;
      total: number;
      pending: number;
      resolved: number;
    }>(`/api/handoff?only_resolved=${onlyResolved ? '1' : '0'}`, { method: 'DELETE' }),

  createHandoffsBatch: (
    items: Array<{
      start: number;
      end: number;
      reason?: string;
      tried_attempts?: Array<string | Record<string, any>>;
      raw_dbfs?: number | null;
      vocals_dbfs?: number | null;
    }>,
  ) =>
    req<{ added: number; items: Array<Record<string, any>>; total: number; pending: number; resolved: number }>(
      '/api/handoff/batch',
      { method: 'POST', body: JSON.stringify({ items }) },
    ),

  workspaceStatus: (opts?: { timelineLimit?: number; timelineSince?: number | null }) => {
    const params = new URLSearchParams();
    if (opts?.timelineLimit) params.set('timeline_limit', String(opts.timelineLimit));
    if (opts?.timelineSince != null && opts.timelineSince > 0) {
      params.set('timeline_since', String(opts.timelineSince));
    }
    const qs = params.toString();
    return req<WorkspaceStatus>(`/api/workspace/status${qs ? `?${qs}` : ''}`);
  },

  globalAgentFeed: (limit = 80) =>
    req<GlobalAgentFeed>(`/api/workspace/agent-feed?limit=${Math.max(1, Math.min(120, limit))}`),

  cancelLocalBatch: () =>
    req<{
      cancelled: boolean;
      reason?: string;
      id?: string;
      kind?: string;
      stage?: string;
      done_batches?: number;
      total_batches?: number;
      elapsed_s?: number;
    }>('/api/ai/local-batch/cancel', { method: 'POST' }),

  getSessionMode: () => req<SessionModeState>('/api/session/mode'),

  setSessionMode: (mode: 'standard' | 'sensitive', remember = true) =>
    req<SessionModeState>('/api/session/mode', {
      method: 'POST',
      body: JSON.stringify({ mode, remember }),
    }),

  // ---- 已有台本强制对齐（Phase 2） ----
  parseScript: (payload: { text?: string; path?: string; options?: ScriptCleanPayload }) =>
    req<ScriptParseResult>('/api/script/parse', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  startScriptAlign: (payload: ScriptAlignStartPayload) =>
    req<JobSnapshot>('/api/script/align', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  };
}
