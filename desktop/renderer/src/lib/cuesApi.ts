/**
 * 字幕 / 章节 / 译文轨 / 双引擎复核 / 词库 / 语气词 / 质检 API（2026-12-14 从 api.ts 抽出，红线 11）。
 */
import type { ChaptersRequest, RenumberChaptersRequest, SplitChapterRequest } from './api.gen';
import type { AiProposal } from './api';
import type { CueExportOptions } from './exportTypes';

export type CuesReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export interface ChapterCoverage {
  cue_from: number | null;
  cue_to: number | null;
  cue_count: number;
  translated_count: number;
  missing_count: number;
  stale_count: number;
  translations?: Record<string, { translated: number; missing: number; stale: number }>;
  handoff_pending: number;
  qa_pending: number;
}

export interface QaGarbleItem {
  id: string;
  cue_id: string;
  cue_index: number;
  start: number;
  end: number;
  severity: 'error' | 'warn' | string;
  kind: string;
  detail?: string;
  text?: string;
}

export interface QaGarbleResponse {
  errors: QaGarbleItem[];
  warnings: QaGarbleItem[];
  exempted_count?: number;
  error_count?: number;
  warn_count?: number;
  sensitive?: boolean;
  redacted?: boolean;
  mode?: string;
  scope?: Record<string, any> | null;
}

export interface ChapterGap {
  start: number;
  end: number;
  duration: number;
  start_tc?: string;
  end_tc?: string;
  range_tc?: string;
}

export interface ActiveScopeInfo {
  kind: string;
  chapter_id?: string;
  label?: string;
  start: number;
  end: number;
  start_tc?: string;
  end_tc?: string;
  range_tc?: string;
}

/** 章节 / 时刻点标记：`end === null` 表示时刻点（结束于下一个标记或片尾）。 */
export interface ChapterMark {
  id: string;
  start: number;
  end: number | null;
  title: string;
  start_tc?: string;
  end_tc?: string | null;
  range_tc?: string;
  coverage?: ChapterCoverage;
}

export interface ChapterLeaseInfo {
  lease_id: string;
  chapter_id: string;
  chapter_title: string;
  start: number;
  end: number;
  owner?: string;
  claimed_at: number;
  last_seen_at: number;
  ttl_s: number;
  expires_at: number;
}

export interface ChaptersPayload {
  marks: ChapterMark[];
  /** 实际写进容器的区间（已排序、已衔接 / 防重叠）。 */
  chapters: {
    start: number;
    end: number;
    start_ms: number;
    end_ms: number;
    title: string;
    coverage?: ChapterCoverage;
  }[];
  count: number;
  duration: number;
  media_path: string;
  out_of_order_numbers?: boolean;
  uncovered_gaps?: ChapterGap[];
  active_scope?: ActiveScopeInfo | null;
  active_leases?: ChapterLeaseInfo[];
  scope_refreshed?: boolean;
  changed?: number;
  can_undo?: boolean;
  can_redo?: boolean;
  undo_label?: string;
  redo_label?: string;
}

export interface Cue {
  start: number;
  end: number;
  text: string;
  /**
   * 稳定身份（2026-12-08）：疑难句标记按它跟随字幕，切割 / 合并 / 编辑后不会
   * 整体错位。服务端总会回传；旧响应缺这个字段时前端只当「没有身份」处理。
   */
  id?: string;
}

/**
 * 疑难句标记：人工写下的「这句先放近似文本，之后要回听」。
 *
 * 它不是模型置信度，也不覆盖字幕文本——只是用户自己的回顾待办。`id` 是主身份，
 * 后三项是锚点快照（整表被外部替换、id 全换掉时的兜底匹配依据）。
 */
export type UncertainStatus = 'open' | 'reviewed' | 'needs_human';

export interface UncertainDiff {
  ja_before?: string;
  ja_after?: string;
  zh_before?: string;
  zh_after?: string;
  time_before?: string;
  time_after?: string;
}

export interface UncertainFlag {
  id: string;
  start: number;
  end: number;
  text: string;
  at: number;
  note?: string;
  status?: UncertainStatus;
  agent_note?: string;
  diff?: UncertainDiff | null;
}

/** 当前核对表的来源。kind=transcription 才能引用该次转写的报告与质检。 */
export interface ReviewSource {
  kind: 'transcription' | 'import' | 'draft' | string;
  /** 产生这一版稿的引擎 key（whisper / qwen / firered / parakeet）。 */
  engine?: string;
  name?: string;
  path?: string;
  job_id?: string;
  at?: number;
  apply?: string;
}

/**
 * 校对断点：全片唯一的一条「我精校到哪了」的水位线。
 *
 * `time` 是真正用于 seek 的准绳；`cue_index/cue_start/cue_end/text` 是当时那一句的
 * 身份快照，字幕被删改 / 切割后前端按「下标 → 时间 → 文本」就近落回。
 */
export interface ReviewBookmark {
  time: number;
  cue_index: number;
  cue_start: number;
  cue_end: number;
  text: string;
  at: number;
}

/** 服务端返回的字幕快照。`undo_label` / `redo_label` 用于按钮提示与历史列表。 */
export interface ResplitCuesBody {
  indices: number[];
  at: number;
  left_text: string;
  right_text: string;
  translations?: Record<string, [string, string]>;
}

export interface CueSnapshot {
  cues: Cue[];
  count: number;
  can_undo: boolean;
  can_redo: boolean;
  undo_label?: string;
  redo_label?: string;
  /** 下一步撤回/重做那一步的服务端记录时间（显示用）。 */
  undo_at?: number;
  redo_at?: number;
  /** 当前字幕来自本次转写、导入文件还是恢复的草稿。 */
  review_source?: ReviewSource | null;
  /** 只有撤销 / 重做 / 历史跳转才带：把导出设置与 AI 草稿一起回滚。 */
  export_ui?: Record<string, any>;
  ai_draft?: Record<string, any>;
  /**
   * 「只动了句读」的原文改动被服务端静默对齐的译文下标：`{语种: [i…]}`。
   * 前端只就地改本地 base，不重拉译文轨（避免回灌正在编辑的输入框）。
   */
  rebased?: Record<string, number[]>;
  /** 当前会话的校对断点；`null` / 缺省 = 还没设置。随历史一起回滚。 */
  bookmark?: ReviewBookmark | null;
  /** 疑难句标记（人工「待回听」）。与 cues 同一条 50 步历史。 */
  uncertain?: UncertainFlag[];
}

/** 句首语气词清理的一条命中（`/api/cues/clean-fillers`）。 */
export interface FillerHit {
  index: number;
  /** 服务端 redacted（敏感模式）时为空串，只剩 `removed` 的条数。 */
  before: string;
  after: string;
  removed: string[];
}

/**
 * 清理结果。`changed` 是**作用域内全部命中**（「命中 N 条」），
 * `applied_indices` 才是本次真正写回的（「已选 M 条」）。
 */
export interface FillerCleanResult extends Partial<CueSnapshot> {
  applied: boolean;
  dry_run: boolean;
  tier: 'safe' | 'all';
  range: { from: number; to: number };
  total: number;
  total_in_scope: number;
  changed: number[];
  applied_indices: number[];
  removed: number;
  label: string;
  hits: FillerHit[];
  samples?: FillerHit[];
  words: { extra: number; muted: number };
  sensitive: boolean;
  redacted: boolean;
  /** sensitive 模式下快照整块省略，前端据此知道别指望 `cues`。 */
  cues_omitted?: boolean;
}

/** 用户句首词表：`extra` 归安全档（没有 tier 字段）/ `muted` 优先级最高。 */
export interface FillersPayload {
  extra: string[];
  muted: string[];
  extra_count: number;
  muted_count: number;
  builtin?: { safe_count: number; sensitive_count: number };
  sensitive?: boolean;
  redacted?: boolean;
}

export interface CueHistoryItem {
  id: number;
  seq?: number;
  label: string;
  at: number;
  state: 'past' | 'current' | 'undone';
  cue_count: number;
  actor?: string;
  category?: string;
  milestone_id?: string;
  is_milestone?: boolean;
  focus_index?: number | null;
  focus_time?: number | null;
}

export interface CueHistory {
  items: CueHistoryItem[];
  cursor: number;
  cursor_seq?: number;
  limit?: number;
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
  undo_at: number;
  redo_at: number;
}

/** 一个可用音色：系统 say 音色或克隆音色（kind 区分）。 */
export interface DraftInfo {
  exists: boolean;
  path: string;
  count: number;
  saved_at: number;
  translation_langs?: string[];
  /** `workspace` = 新的无损快照；`legacy` = 旧版 SRT 草稿；`none` = 没有。 */
  source?: 'workspace' | 'legacy' | 'none';
}

/** 恢复工作区时服务端的如实报告：对齐救回了几条、哪条轨整份拒绝了。 */
export interface WorkspaceRestoreReport {
  restored: boolean;
  cues: number;
  translations: Record<string, number>;
  aligned: Record<string, { matched: number; total: number }>;
  dropped: string[];
  source: 'workspace' | 'legacy' | 'none' | string;
  playhead?: number;
  mode?: string;
  export_ui?: Record<string, any>;
  ai_draft?: Record<string, any>;
}

export type TrackMode = 'source' | 'target' | 'both';

export interface TranslationTrack {
  lang: string;
  exists: boolean;
  count: number;
  texts: string[];
  base: string[];
  /** AI 初译快照（与 `texts` 等长；旧轨没有这个字段时为空数组）。 */
  ai_initial?: string[];
  /** AI 初译对应的日语原文快照（与 `texts` 等长；用于校验源句一致性）。 */
  ai_initial_base?: string[];
  stale: number[];
  /** 还没有译文的条数（服务端算；界面本地也算一份，见 lib/translationStatus.ts）。 */
  pending?: number;
  created_at: number;
  entry: string;
}

export interface TranslationsPayload {
  items: TranslationTrack[];
  count: number;
  cue_count: number;
}

/** 双引擎复核对齐后的一行。`kind` 对应 = / ~ / + / −。 */
export interface DualRow {
  kind: 'same' | 'diff' | 'only_a' | 'only_b';
  a_indices: number[];
  b_indices: number[];
  a_text: string;
  b_text: string;
  start: number;
  end: number;
  a_start: number | null;
  a_end: number | null;
  b_start: number | null;
  b_end: number | null;
  ratio: number;
  char_ops?: { op: 'eq' | 'del' | 'ins'; text: string }[];
  /** 两边只有标点 / 空白不同（服务端 ``ignore_punct`` 判为一致时的标记）。 */
  punct_only?: boolean;
}

export interface DualStats {
  total: number;
  same: number;
  diff: number;
  only_a: number;
  only_b: number;
  a_count: number;
  b_count: number;
  /** 被 ``ignore_punct`` 忽略的「仅标点 / 空白不同」行数（解释性统计）。 */
  punct_only: number;
  /**
   * 侧栏徽标 = **待复核的分歧区段数**（2026-12-12 改口径）。
   *
   * 不是差异行数：同一处断句漂移会在对齐里连续拉开十几行，按行数会把一处
   * 问题数成十几个。区段把首尾相接（间隔 ≤2s）的分歧并成一处，相似度 ≥0.85
   * 的近似句与一两个字的拟声不占名额。行数仍在 diff / only_a / only_b 里。
   */
  badge: number;
  /** 上面那些区段里一共多少个分歧行（解释「平均一处几行」，不参与徽标）。 */
  block_rows: number;
}

export interface DualScopeOption {
  kind: 'all' | 'range' | 'chapter';
  key: string;
  start: number;
  end: number;
  label: string;
  range_label: string;
  chapter_id: string;
  chapter_title: string;
  a_count: number;
  b_count: number;
}

/**
 * 当前对照范围（2026-11-26，多章节双引擎）。
 *
 * 用户现场：A 累积 1–3 章 636 条、B 只有第 3 章 220 条。旧口径下复核页按整片
 * 对齐，前两章全成红色「仅 A」、统计与徽标失真，整列覆盖还会把前两章丢掉。
 * 服务端现在返回**当前聚焦范围**（默认自动聚焦 B 所在章节），界面据此显示
 * 「已隐去 N 条」并把写回限制在这一段里。
 */
export interface DualScope {
  kind: 'all' | 'range' | 'chapter';
  /** `all` / `b` / `ch:<id>`：直接作为 `?scope=` 传回去。 */
  key: string;
  start: number;
  end: number;
  label: string;
  range_label: string;
  chapter_id: string;
  chapter_title: string;
  /** 这次没指定范围、由服务端智能默认选出。 */
  auto: boolean;
  /** B 只覆盖了部分时间区间（局部 / 逐章转录的产物）。 */
  partial_b: boolean;
  options: DualScopeOption[];
  /** 范围外被隐去的 A / B 条数（页头「已隐去 N 条」）。 */
  hidden_a: number;
  hidden_b: number;
  /** 整列覆盖会丢掉多少条 A（0 = 安全）。 */
  would_trim: number;
  /** 默认写回方式：`range` = 只替换这一窗口。 */
  replace_mode: 'range' | 'all';
  replace_count: number;
}

export interface AltReviewPayload {
  exists: boolean;
  engine: string;
  count: number;
  source: Record<string, any>;
  created_at: number;
  cues: Cue[];
  media_path?: string;
  params?: Record<string, unknown>;
  rows: DualRow[];
  stats: DualStats | null;
  /** 服务端这次实际用的口径（``false`` = 标点也算差异）。 */
  ignore_punct?: boolean;
  /** 当前对照范围；`exists` 为假时缺失。 */
  scope?: DualScope | null;
  /** 整份 A / B 的条数（与范围口径分开显示，避免「636 vs 220」被当成对齐错误）。 */
  total_a?: number;
  total_b?: number;
}

export function cuesApi(req: CuesReq) {
  return {
  // ---- 字幕 ----
  getCues: () => req<CueSnapshot>('/api/cues'),

  getChapters: () => req<ChaptersPayload>('/api/chapters'),

  /** 整表保存章节（一步历史）。label 决定历史面板里显示「做了什么」。 */
  saveChapters: (body: ChaptersRequest) =>
    req<ChaptersPayload>('/api/chapters', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 按时间顺序重排章节模板编号（单步历史）。 */
  renumberChapters: (body: RenumberChaptersRequest = {}) =>
    req<ChaptersPayload>('/api/chapters/renumber', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 在指定时间点拆分一条区间章节（单步历史）。 */
  splitChapter: (body: SplitChapterRequest) =>
    req<ChaptersPayload>('/api/chapters/split', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 按路径导入 SRT / VTT，整表替换核对基线（支持双语自动拆分与草稿伴生译文）。 */
  importCues: (path: string) =>
    req<
      CueSnapshot & {
        source: string;
        translations?: string[];
        bilingual_imported?: boolean;
        translation_lang?: string;
      }
    >('/api/cues/import', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  /** 整表替换；`label` 会作为这一步历史在撤销列表里显示。 */
  replaceCues: (cues: Cue[], label?: string) =>
    req<CueSnapshot>('/api/cues', {
      method: 'POST',
      body: JSON.stringify({ cues, label: label ?? '' }),
    }),

  /** 清空原文字幕（连同无法再对齐的译文轨，一次历史）。 */
  clearCues: () => req<CueSnapshot>('/api/cues/clear', { method: 'POST' }),

  /** `label` 写进统一历史（复核页「采用 B 句」用它，⌘Z 提示才说得清）。 */
  patchCue: (index: number, patch: Partial<Cue>, label = '') =>
    req<CueSnapshot>(`/api/cues/${index}`, {
      method: 'PATCH',
      body: JSON.stringify({ ...patch, label }),
    }),

  deleteCue: (index: number) =>
    req<CueSnapshot & { removed: number }>(`/api/cues/${index}`, { method: 'DELETE' }),

  /** 批量删除（底部轨道 ⌘ 多选）：一次历史，译文轨同步。 */
  deleteCues: (indices: number[]) =>
    req<CueSnapshot & { removed: number }>('/api/cues/delete', {
      method: 'POST',
      body: JSON.stringify({ indices }),
    }),

  /** 在指定下标插入一条（右键「添加字幕」/空字幕补录 / 粘贴字幕）。 */
  insertCue: (
    index: number,
    cue: Cue & {
      label?: string;
      /** lang -> 该语种译文与生成时的原文快照；只写当前会话已有的轨。 */
      translations?: Record<string, { text: string; base: string }>;
    },
  ) =>
    req<CueSnapshot & { index: number }>(`/api/cues/${index}/insert`, {
      method: 'POST',
      body: JSON.stringify({ index, ...cue }),
    }),

  /** 在音频时间轴上切割一条字幕；两段都保留完整原文。 */
  splitCue: (index: number, at: number) =>
    req<CueSnapshot & { index: number; new_index: number }>(`/api/cues/${index}/split`, {
      method: 'POST',
      body: JSON.stringify({ at }),
    }),

  /** 合并连续多条字幕（双语时译文一起拼），一次历史。 */
  mergeCues: (indices: number[]) =>
    req<CueSnapshot & { index: number }>('/api/cues/merge', {
      method: 'POST',
      body: JSON.stringify({ indices }),
    }),

  resplitCues: (body: ResplitCuesBody) =>
    req<CueSnapshot & { index: number }>('/api/cues/resplit', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  undo: () => req<CueSnapshot & { undone?: string }>('/api/cues/undo', { method: 'POST' }),

  redo: () => req<CueSnapshot & { redone?: string }>('/api/cues/redo', { method: 'POST' }),

  /** 50 步可回溯历史（字幕 / 译文 / 质检 / 导出设置 / AI 草稿共用）。 */
  getCueHistory: () => req<CueHistory>('/api/cues/history'),

  // ---- 校对断点（进度书签）----
  /** 标记 / 推进断点：服务端记一步统一历史，⌘Z 可退回上一处。 */
  setBookmark: (bookmark: Omit<ReviewBookmark, 'at'> & { at?: number; label?: string }) =>
    req<CueSnapshot>('/api/bookmark', {
      method: 'POST',
      body: JSON.stringify(bookmark),
    }),

  /** 清除断点（同样进历史，可 ⌘Z 撤回）。 */
  clearBookmark: () => req<CueSnapshot>('/api/bookmark', { method: 'DELETE' }),

  // ---- 疑难句标记（人工「待回听 / 低把握」）----
  /** 切换某一句的标记（`on` 省略 = 切换）；一次操作 = 一步 ⌘Z。 */
  toggleUncertain: (body: { index?: number; cue_id?: string; on?: boolean; label?: string }) =>
    req<CueSnapshot & { flagged: boolean; index: number }>('/api/cues/uncertain', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 按 id 整组替换标记（「清除全部」/ 批量标记）。 */
  setUncertain: (body: { cue_ids: string[]; label?: string }) =>
    req<CueSnapshot & { count: number }>('/api/cues/uncertain', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  /** 原子批量标记、取消标记或统一备注疑难句（整批占 1 步 ⌘Z）。 */
  batchUncertain: (body: {
    cue_ids: string[];
    on?: boolean;
    note?: string;
    status?: UncertainStatus;
    label?: string;
  }) =>
    req<CueSnapshot & { updated: number; flagged: boolean; cue_ids: string[]; count: number }>(
      '/api/cues/uncertain/batch',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  getUncertain: () =>
    req<{ uncertain: UncertainFlag[]; count: number }>('/api/cues/uncertain'),

  /** 局部更新疑难句备注或状态（一次操作 = 一步 ⌘Z）。 */
  patchUncertain: (
    cueId: string,
    body: { note?: string; status?: UncertainStatus; agent_note?: string; label?: string },
  ) =>
    req<CueSnapshot & { uncertain: UncertainFlag[] }>(
      `/api/cues/uncertain/${encodeURIComponent(cueId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(body),
      },
    ),

  /** 一键验收所有已复核（reviewed）疑难句。 */
  acceptReviewedUncertain: () =>
    req<CueSnapshot & { removed: number; remaining: number }>(
      '/api/cues/uncertain/accept-reviewed',
      {
        method: 'POST',
        body: '{}',
      },
    ),

  // ---- 音频片段导出 ----
  /** 只算不抽：拿夹好的范围与建议文件名，给原生保存对话框填默认值。 */
  planAudioClip: (body: {
    media_id?: string;
    start: number;
    end: number;
    pad?: number;
    cue_index?: number;
  }) =>
    req<{
      start: number;
      end: number;
      duration: number;
      pad: number;
      media_duration: number;
      has_audio: boolean;
      filename: string;
      index: number;
    }>('/api/audio-clip/plan', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 抽 WAV 片段并落盘（`path` 来自原生保存对话框）。 */
  exportAudioClip: (body: {
    media_id?: string;
    start: number;
    end: number;
    pad?: number;
    path?: string;
    target_dir?: string;
    filename?: string;
    cue_index?: number;
    overwrite?: boolean;
  }) =>
    req<{
      path: string;
      filename: string;
      size: number;
      start: number;
      end: number;
      duration: number;
      pad: number;
      index: number;
      media_name: string;
    }>('/api/audio-clip', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /**
   * 导出一条「音频急救」候选（复制候选 WAV，不重编码）。
   *
   * 与 `exportAudioClip` 分开：那条是「按字幕区间现抽一段」，这条是「把已经
   * 生成好、刚才试听过的那个文件原样交出」。`path` 同样来自原生保存对话框。
   */
  exportRescueAudio: (body: {
    token: string;
    path?: string;
    target_dir?: string;
    filename?: string;
    media_name?: string;
    label?: string;
    overwrite?: boolean;
  }) =>
    req<{
      path: string;
      filename: string;
      size: number;
      token: string;
    }>('/api/rescue/export', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 双语「全部替换」：原文 + 译文一次提交，只压一步历史。 */
  replaceAll: (body: {
    label?: string;
    cues?: Cue[];
    lang?: string;
    texts?: string[];
  }) =>
    req<CueSnapshot>('/api/cues/replace-all', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 渲染层本地状态的一次历史提交（导出设置 / AI diff 草稿）。 */
  historyCheckpoint: (body: {
    label: string;
    export_ui?: Record<string, any>;
    ai_draft?: Record<string, any>;
    coalesce?: string;
    record?: boolean;
  }) =>
    req<CueSnapshot>('/api/history/checkpoint', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  jumpCueHistory: (index: number) =>
    req<CueSnapshot & { label: string; index: number }>('/api/cues/history/jump', {
      method: 'POST',
      body: JSON.stringify({ index }),
    }),

  exportCues: (
    format: 'SRT' | 'ASS' | 'VTT' | 'TXT',
    opts: CueExportOptions = {},
  ) =>
    req<{
      path: string;
      name: string;
      requested_name: string;
      /** 同名文件已有不同内容时，服务端自动改名为 `… (2).srt`。 */
      renamed: boolean;
      text: string;
      format: string;
      count: number;
      track: string;
      lang: string;
      clip: string | null;
      skipped: number;
    }>('/api/cues/export', {
      method: 'POST',
      body: JSON.stringify({
        format,
        track: opts.track ?? 'source',
        lang: opts.lang ?? '',
        clip_start: opts.clipStart ?? 0,
        clip_end: opts.clipEnd ?? 0,
        clip_label: opts.clipLabel ?? '',
        ...(opts.segments?.length
          ? {
              segments: opts.segments.map((seg) => ({
                start: seg.start,
                end: seg.end,
                label: seg.label ?? '',
                chapter_id: seg.chapterId,
              })),
            }
          : {}),
        ...(opts.keepAbsolute ? { keep_absolute_timeline: true } : {}),
        ...(opts.style ? { style: opts.style } : {}),
        ...(opts.outDir ? { out_dir: opts.outDir } : {}),
      }),
    }),

  /** 工作草稿：核对精修期间的全量暂存，不碰导出文件夹里的交付文件。 */
  getDraft: () => req<DraftInfo>('/api/cues/draft'),

  saveDraft: () => req<DraftInfo>('/api/cues/draft', { method: 'POST' }),

  restoreDraft: () =>
    req<
      CueSnapshot & {
        source: string;
        translations?: string[];
        workspace?: WorkspaceRestoreReport;
      }
    >('/api/cues/draft/restore', {
      method: 'POST',
    }),

  getQa: () => req<Record<string, any>>('/api/qa?mode=v2'),

  getQaGarble: () => req<QaGarbleResponse>('/api/qa/garble?all_scopes=1'),

  dismissQaGarble: (body: { cue_ids?: string[]; cue_indices?: number[]; reset?: boolean }) =>
    req<{ ok: boolean; dismissed_count: number; reset: boolean }>('/api/qa/garble/dismiss', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // ---- 双引擎复核（第二版）-----------------------------------------------
  /**
   * 第二版摘要 / 差异行。
   *
   * `ignorePunct` 默认开：只有标点 / 空白不同的行由服务端判为一致，
   * 不计入 `~ 文本不同` 与侧栏徽标（`core.dual_review.build_review`）。
   *
   * `scope`（2026-11-26）：`auto`（默认）= 服务端智能聚焦 B 所在章节 / 区间，
   * `all` = 全片，`ch:<id>` = 某段区间章节。对齐、统计与徽标都只算这个范围。
   */
  getAltReview: (diff = false, ignorePunct = true, scope = 'auto') => {
    const q = new URLSearchParams();
    if (diff) q.set('diff', '1');
    q.set('ignore_punct', ignorePunct ? '1' : '0');
    if (scope) q.set('scope', scope);
    return req<AltReviewPayload>(`/api/alt-review?${q}`);
  },

  deleteAltReview: () => req<{ removed: boolean; exists: boolean }>('/api/alt-review', { method: 'DELETE' }),

  /** 把工作流里已经做好的另一版字幕直接导入第二列（与转写产出的 B 版同构）。 */
  importAltReview: (path: string) =>
    req<{
      exists: boolean;
      engine: string;
      count: number;
      source: Record<string, any>;
      created_at: number;
      warning: string;
    }>('/api/alt-review/import', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  /**
   * 用第二版写回核对台。
   *
   * - `mode: 'range'`（界面默认）+ `start` / `end`：只换这一窗口内的 A，
   *   窗口外一条不动（「绝不允许误操作清空第 1、2 章」）；
   * - `mode: 'all'`：整列覆盖。B 只覆盖了局部时服务端会 409，
   *   需要 `confirmTrim` 才放行。
   */
  replacePrimaryWithAlt: (
    clearAlt = true,
    opts: { mode?: 'range' | 'all'; start?: number; end?: number; confirmTrim?: boolean } = {},
  ) =>
    req<
      CueSnapshot & {
        replaced: number;
        removed?: number;
        mode?: 'range' | 'all';
        alt_cleared: boolean;
      }
    >('/api/alt-review/replace-primary', {
      method: 'POST',
      body: JSON.stringify({
        clear_alt: clearAlt,
        mode: opts.mode ?? 'all',
        ...(opts.start === undefined ? {} : { start: opts.start }),
        ...(opts.end === undefined ? {} : { end: opts.end }),
        ...(opts.confirmTrim ? { confirm_trim: true } : {}),
      }),
    }),

  /** 整轨替换译文文本（查找替换 - 全部替换）：条数必须与当前轨道一致。 */
  replaceTranslationTexts: (lang: string, texts: string[]) =>
    req<TranslationTrack>(`/api/translations/${encodeURIComponent(lang)}/replace`, {
      method: 'POST',
      body: JSON.stringify({ texts }),
    }),

  /** 改某一条译文（核对台「译文 / 双语」模式下直接编辑） */
  patchTranslation: (lang: string, index: number, text: string) =>
    req<TranslationTrack>(`/api/translations/${encodeURIComponent(lang)}/${index}`, {
      method: 'PATCH',
      body: JSON.stringify({ text }),
    }),

  // ---- 译文平行轨 -----------------------------------------------------------
  getTranslations: () => req<TranslationsPayload>('/api/translations'),

  applyTranslation: (body: {
    lang: string;
    texts?: string[];
    proposal?: AiProposal;
    /** 逐条采纳的全片 1 基序号；缺省 = 全采纳。 */
    accept?: number[];
  }) =>
    req<
      TranslationTrack & {
        partial?: boolean;
        applied?: number;
        changed?: number;
        kept_empty?: number;
        range?: { from: number; to: number };
      }
    >('/api/translations', { method: 'POST', body: JSON.stringify(body) }),

  /**
   * 补译回填：只写显式列出的下标，其余条目原样保留（服务端硬保证）。
   * `before` 是复制时的原文；复制之后原文改过就 409，什么都不写。
   */
  applyGap: (body: {
    lang: string;
    items: { i: number; before: string; after: string }[];
  }) =>
    req<
      TranslationTrack & {
        gap?: boolean;
        applied?: number;
        kept?: number;
        changed?: number;
      }
    >('/api/translations/gap', { method: 'POST', body: JSON.stringify(body) }),

  /** 按路径导入译文 SRT / VTT；按时间对齐到当前原文时间轴。 */
  importTranslation: (path: string, lang: string) =>
    req<TranslationTrack & { path: string }>('/api/translations/import', {
      method: 'POST',
      body: JSON.stringify({ path, lang }),
    }),

  undoTranslation: (lang: string) =>
    req<TranslationTrack & { undone: boolean }>('/api/translations/undo', {
      method: 'POST',
      body: JSON.stringify({ lang }),
    }),

  deleteTranslation: (lang: string) =>
    req<{ lang: string; removed: boolean; count: number }>(
      `/api/translations/${encodeURIComponent(lang)}`,
      { method: 'DELETE' },
    ),

  qaAction: (cmd: { id: string; action: string; status?: string; resolution?: string }) =>
    req<{
      ok: boolean;
      message: string;
      warning: string;
      cues_changed: boolean;
      focus: { index: number; start: string; end: string; text: string } | null;
      cues: Cue[];
      can_undo: boolean;
      can_redo: boolean;
      review_source?: ReviewSource | null;
      qa: Record<string, any>;
    }>('/api/qa/action', { method: 'POST', body: JSON.stringify(cmd) }),

  // ---- 项目专名词表 ---------------------------------------------------------
  glossary: () =>
    req<{
      entries: { src: string; dst: string; note: string }[];
      count: number;
      media_path: string;
    }>('/api/glossary'),

  // 专名巡检 / 发现（2026-12-13 Q1-S3）：形状与实现在 `lib/glossaryApi.ts`，
  // 这里只做薄转发，保住 `api.ts` 的行数预算（红线 11）。
  glossaryScan: (body: Record<string, unknown>) =>
    req<Record<string, unknown>>('/api/glossary/scan', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  /**
   * 保存专名词表。**两种形状都收**（2026-12-13 Q1-S3）：
   * v2 实体卡 `{ entities, scope }`，或 v1 条目数组 `[{src, dst}]`。
   * 形状不同、落点相同——服务端折成实体卡再落盘，所以这里不做任何转换。
   */
  saveGlossary: (
    body:
      | { src: string; dst: string; note?: string }[]
      | { entities: unknown[]; scope?: string },
  ) =>
    req<{
      entities: { id: string; canonical: string; aliases: string[] }[];
      entries: { src: string; dst: string; note: string }[];
      count: number;
      scope: string;
      media_path: string;
    }>('/api/glossary', {
      method: 'POST',
      body: JSON.stringify(Array.isArray(body) ? { entries: body } : body),
    }),

  // ---- 句首语气词清理与用户词表 ---------------------------------------------
  /**
   * 句首语气词清理：`dry_run: true` 预览，`indices` 只提交勾选的子集。
   *
   * 规则全在 `core/filler_clean.py`，前端不写第二份（预览与提交因此不可能漂开）。
   */
  cleanFillers: (body: {
    chapter?: string;
    start?: number;
    end?: number;
    from_index?: number;
    to_index?: number;
    all_scopes?: boolean;
    tier?: 'safe' | 'all';
    /** 不传 = 作用域内全量；传空数组 = 一条都不选。 */
    indices?: number[];
    dry_run?: boolean;
    label?: string;
  }) =>
    req<FillerCleanResult>('/api/cues/clean-fillers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  fillers: () => req<FillersPayload>('/api/fillers'),

  /** 只传要改的那一段（另一端保持不动）。 */
  saveFillers: (body: { extra?: string[]; muted?: string[] }) =>
    req<FillersPayload>('/api/fillers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  autoSplitChapters: (body: {
    start?: number;
    end?: number | null;
    parts?: number | null;
    chunk_min?: number;
    prefix?: string;
    dry_run?: boolean;
  }) =>
    req<{
      dry_run: boolean;
      parts: number;
      degraded: boolean;
      chapters: { title: string; start: number; end: number; range_tc: string; cue_count: number; duration_s: number }[];
      prompts: string[];
    }>('/api/chapters/auto-split', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  };
}
