/**
 * 服务层客户端。
 *
 * 端点由主进程通过握手注入（随机端口 + 一次性 token），所以这里不能有硬编码 URL。
 * 所有请求都带 `Authorization: Bearer`；`<video src>` 与 WebSocket 因为发不了自定义头，
 * 改走 `?token=`（与 `server/security.py` 的双通道一致）。
 */

import { vocalSeparation } from './vocalSeparation.svelte';

export interface MediaInfo {
  id: string;
  name: string;
  path: string;
  size: number;
  duration: number;
  video_codec: string;
  audio_codec: string;
  video_width: number;
  video_height: number;
  video_bitrate: number;
  /** 源视频平均帧率；纯音频 / 未知时缺省或 0（前端按 30fps 兜底）。 */
  video_fps?: number;
  video_rotation?: number;
  pix_fmt?: string;
  color_space?: string;
  color_transfer?: string;
  color_primaries?: string;
  is_hdr?: boolean;
  hdr_format?: string;
  has_video: boolean;
  needs_proxy: boolean;
  proxy_reason: string;
  proxy_ready: boolean;
  /** 代理文件版本（大小 + mtime）；重新导入代理后 URL 会带上它来避开缓存。 */
  proxy_version?: string;
  /** 核对台此刻真正在播的文件绝对路径（Finder 定位用）。缺省 = 原片。 */
  monitor_path?: string;
  /** 监看来源：`external` 用户指定 / `proxy` 软件压的缓存 / `source` 原片。 */
  monitor_kind?: 'external' | 'proxy' | 'source';
}

export interface EngineInfo {
  key: string;
  label: string;
  short_label: string;
  description: string;
  desc?: string;
  languages: string[];
  purpose: string;
  hf_repo: string;
  model_dir: string;
  approx_bytes: number;
  approx_label: string;
  min_ram_gb: number;
  notes: string;
  downloadable: boolean;
  /** 推理运行时族：whisper / qwen / sherpa（服务端注册表给出）。 */
  family?: string;
  /** 能否做「另一引擎复核」（窗口直送模型，只回文本）。 */
  reviewable?: boolean;
  installed: boolean;
  size_bytes: number;
  enabled: boolean;
}

export interface AppSettings {
  enabled_engines: string[];
  /** 字幕默认导出目录；空字符串表示沿用应用输出目录。 */
  export_dir: string;
  /** 成片导出目录；空字符串表示跟随 export_dir。 */
  video_export_dir: string;
  /** 章节自动命名模板：`{num}` 中文数字 / `{n}` 阿拉伯数字，默认 `章节{num}`。 */
  chapter_name_template?: string;
  /** 插删章节时是否自动按时间顺序重排模板编号（默认 true）。 */
  chapter_auto_renumber?: boolean;
  /** 个人词库注入档位：`off`（默认）/ `polish`（只在锁轴润色时注入）。 */
  lexicon_inject?: 'off' | 'polish';
  /**
   * 单句判定模型的地址 / 模型名覆盖（空串 = 沿用全局 AI 配置）。
   *
   * 服务层早就在读写这两个字段（`core/settings.py`、`server/routes_ai.py` 的
   * `_arbitrate_target`），只是类型没跟上；词库的「AI 补全」也按同一优先级取
   * 地址与 Key，所以这里补全声明。
   */
  ai_arbitrate_base_url?: string;
  ai_arbitrate_model?: string;
}

export interface VadAsset {
  key: string;
  label: string;
  description: string;
  installed: boolean;
  model_dir: string;
  required_files: string[];
  approx_bytes: number;
  size_bytes: number;
}

export interface SettingsPayload {
  settings: AppSettings;
  engines: EngineInfo[];
  vad_assets: VadAsset[];
  paths: {
    output_dir: string;
    export_dir: string;
    video_export_dir: string;
    models_dir: string;
    presets_path: string;
    settings_path: string;
    proxy_dir: string;
    tts_cache_dir: string;
    voices_dir: string;
    tts_model_dir: string;
    log_path: string;
    log_dir: string;
  };
  runtime: {
    version: string;
    python: string;
    frozen: boolean;
    platform: string;
    machine: string;
    device: string;
  };
  ffmpeg: { path: string; version: string; ok: boolean };
}

export interface PromptTemplate {
  id: string;
  /** polish_single / polish_dual / reshape_single / reshape_dual / translate；旧模板缺省按 translate。 */
  category?: 'polish_single' | 'polish_dual' | 'reshape_single' | 'reshape_dual' | 'translate';
  name: string;
  description: string;
  content: string;
  builtin: boolean;
  updated_at: number;
}

export interface PromptLibrary {
  version: number;
  /** 翻译分类的选中项（旧字段名保留）。 */
  selected: string;
  selected_polish_single: string;
  selected_polish_dual: string;
  selected_reshape_single?: string;
  selected_reshape_dual?: string;
  templates: PromptTemplate[];
  path: string;
}

export interface ExportSourceInfo {
  width: number;
  height: number;
  duration: number;
  video_bitrate: number;
  audio_bitrate: number;
  video_codec: string;
  audio_codec: string;
  has_video: boolean;
  has_audio: boolean;
  size: number;
  container: string;
  rotation?: number;
  fps?: number;
  pix_fmt?: string;
  color_space?: string;
  color_transfer?: string;
  color_primaries?: string;
  is_hdr?: boolean;
  hdr_format?: string;
}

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
  scope_refreshed?: boolean;
  changed?: number;
  can_undo?: boolean;
  can_redo?: boolean;
  undo_label?: string;
  redo_label?: string;
}

export interface ExportPlan {
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both';
  lang: string;
  width: number;
  height: number;
  video_bitrate: number;
  audio_bitrate: number;
  duration: number;
  estimated_bytes: number;
  estimated_seconds: number;
  container: string;
  suffix: string;
  warnings: string[];
  source: ExportSourceInfo;
  style?: SubtitleStylePayload;
  /** 本次导出会写入容器的章节（`write_chapters` 关闭时为空）。 */
  chapters?: { start: number; end: number; start_ms: number; end_ms: number; title: string }[];
  /** 片段导出信息；全片时为空对象。 */
  clip?: ClipInfo;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  tonemap_hdr?: boolean;
  performance?: ExportPerformance;
  aspect_changed?: boolean;
  segments?: ClipInfo[];
  output_count?: number;
  /** 开了「按章拆分」但后端判定只能出 1 个成片（段被归一化成一段）。 */
  split_downgraded?: boolean;
  pipeline_hint?: string;
  /** 码控两态：quality = 恒定质量（体积随画面浮动）；bitrate = 平均码率。 */
  rate_control?: ExportRateControl;
  /** 统一画质刻度 0–100（高 = 好）。 */
  quality?: number;
  /** 画质模式下体积未知（`estimated_bytes === 0`），只能靠试算。 */
  bitrate_estimated?: boolean;
  /** 换算后的原生刻度：软编 RF / 硬编 CQ，供界面照实显示。 */
  crf?: number;
  vt_quality?: number;
  /** 文件名里的码控标签（cq84 / 8M）。 */
  rate_tag?: string;
}

export type ExportAspect = 'source' | '9:16' | '16:9' | '3:4' | '4:5' | '1:1';
export type ExportFitMode = 'cover' | 'blur' | 'pad';
export type ExportCodec = 'h264' | 'hevc';
export type ExportColorSpace = 'auto' | 'bt709' | 'keep';
export type ExportPerformance = 'quiet' | 'balanced' | 'max';
export type ExportRateControl = 'quality' | 'bitrate';

/** `/api/export/options` 的能力表（导出面板的选项全部来自这里，前端不硬编码）。 */
export interface ExportOptionsPayload {
  modes: { key: string; label: string; hint: string }[];
  presets: { key: string; label: string; factor: number; quality: number; hint: string }[];
  rate_controls?: { key: ExportRateControl; label: string; hint: string }[];
  quality?: {
    min: number;
    max: number;
    default: number;
    high_is_better: boolean;
    label: string;
    natives: {
      key: string;
      codec: string;
      encoder: string;
      name: string;
      range: [number, number];
      high_is_better: boolean;
    }[];
  };
  bitrate?: { min_kbps: number; max_kbps: number; default_kbps: number };
  resolutions: { key: string; label: string }[];
  aspects?: { key: string; label: string; hint: string }[];
  fit_modes?: { key: string; label: string; hint: string }[];
  codecs?: { key: string; label: string; hint: string }[];
  color_spaces?: { key: string; label: string; hint: string }[];
  performances?: { key: string; label: string; hint: string }[];
}

/** 片段范围（秒，原片时间）。`end <= 0` = 全片。 */
export interface ClipInfo {
  start: number;
  end: number;
  duration: number;
  label: string;
}

/** 烧录硬字幕的样式（只对 mode='burn' 生效）。 */
export interface SubtitleStylePayload {
  preset: string;
  font: string;
  weight: 'regular' | 'medium' | 'bold';
  size: number;
  outline: number;
  shadow: boolean;
  position: 'bottom' | 'top';
  margin: number;
  fill: string;
  outline_color: string;
  secondary_scale?: number;
  secondary_fill?: string;
}

export interface ExportStylePreset {
  key: string;
  label: string;
  hint: string;
  style: SubtitleStylePayload;
}

export interface ExportFontOption {
  key: string;
  label: string;
  hint: string;
  available: boolean;
  weights: { key: string; label: string }[];
}

export interface ExportStyleOptions {
  presets: ExportStylePreset[];
  fonts: ExportFontOption[];
  default: SubtitleStylePayload;
  weights: { key: string; label: string }[];
  ranges: {
    size: [number, number];
    outline: [number, number];
    margin: [number, number];
    secondary_scale?: [number, number];
  };
  fonts_ok: boolean;
  font_error: string;
}

/** 独立字幕导出的选项（成片导出与字幕导出共用同一套片段/多段口径）。 */
export interface CueExportOptions {
  track?: 'source' | 'target' | 'both';
  lang?: string;
  clipStart?: number;
  clipEnd?: number;
  clipLabel?: string;
  /** 多选章节：多段窗口（服务端按累计偏移重排）。 */
  segments?: { start: number; end: number; label?: string; chapterId?: string }[];
  /** 片段导出时保留原片绝对时间轴（不归零）。 */
  keepAbsolute?: boolean;
  style?: SubtitleStylePayload;
}

export interface ExportJobPayload {
  media_id: string;
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both';
  lang?: string;
  resolution: 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p';
  preset: 'small' | 'balanced' | 'high' | 'ultra';
  /** 码控两态；`quality` 时 `preset` 只当快捷档，真正生效的是 `quality`。 */
  rate_control?: ExportRateControl;
  /** 统一画质刻度 0–100（高 = 好）。 */
  quality?: number;
  /** 平均码率（kbps）；0 = 按档位阶梯自动。 */
  bitrate_kbps?: number;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  performance?: ExportPerformance;
  export_srt?: boolean;
  /** 把章节 / 时刻点标记写进容器（默认开启）。 */
  write_chapters?: boolean;
  /** 片段导出（0 / 0 = 全片）：只导出这一段，字幕与章节平移到 0 起。 */
  clip_start?: number;
  clip_end?: number;
  /** 片段标签（章节标题）；空值由服务端按时间范围生成。 */
  clip_label?: string;
  segments?: { start: number; end: number; label?: string; chapter_id?: string }[];
  split_by_chapter?: boolean;
  out_dir?: string;
  style?: SubtitleStylePayload;
}

export interface ExportResult {
  path: string;
  name: string;
  size: number;
  elapsed: number;
  width: number;
  height: number;
  video_bitrate: number;
  audio_bitrate: number;
  duration: number;
  mode: string;
  track: string;
  lang: string;
  resolution: string;
  actual_resolution: string;
  preset: string;
  rate_control?: ExportRateControl;
  quality?: number;
  crf?: number;
  vt_quality?: number;
  container: string;
  subtitle_count: number;
  skipped: number;
  srt_path?: string;
  /** 片段导出信息；全片时为空对象。 */
  clip?: ClipInfo;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  tonemap_hdr?: boolean;
  performance?: ExportPerformance;
  outputs?: ExportResult[];
}

export interface ParamSpec {
  key: string;
  label: string;
  engine: string;
  kind: 'bool' | 'float' | 'int' | 'enum';
  default: number | boolean | string;
  choices?: string[] | null;
  /** 枚举值的友好文案（值 → 展示）；缺省时直接用值。 */
  choice_labels?: Record<string, string> | null;
  group: string;
  tier?: 'basic' | 'advanced';
  min: number | null;
  max: number | null;
  step: number | null;
  help: string;
  is_config: boolean;
  /** 只对某个兄弟枚举值生效（如句首提前仅 Silero）；空/缺省 = 都生效。 */
  backend_only?: string | null;
  /** 按兄弟枚举值给出的校准提示（如 WhisperSeg 推荐阈值 0.35）。 */
  backend_notes?: Record<string, string> | null;
  /** 按兄弟枚举值给出的推荐数值；用于一键「采用推荐值」。 */
  backend_recommended?: Record<string, number> | null;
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
export interface UncertainFlag {
  id: string;
  start: number;
  end: number;
  text: string;
  at: number;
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

// ---- 翻译风格记忆库 --------------------------------------------------------

export interface StyleExample {
  id: string;
  profile: string;
  jp: string;
  bad_zh: string;
  good_zh: string;
  reason: string;
  terms: string[];
  pinned: boolean;
  source: string;
  used_count: number;
  created_at: number;
  updated_at: number;
}

export interface StyleProfile {
  id: string;
  name: string;
  description: string;
  max_inject: number;
  max_pinned: number;
}

export interface StyleTermPref {
  id: string;
  profile: string;
  jp: string;
  prefer: string;
  avoid: string[];
  updated_at: number;
}

export interface StyleFilmMetric {
  media_key: string;
  media_name: string;
  profile: string;
  total_cues: number;
  ai_accepted_as_is: number;
  human_edited: number;
  pass_rate: number;
  recorded_at: number;
}

export interface StyleStats {
  examples: number;
  pinned: number;
  term_prefs: number;
  profiles: number;
  films: number;
  avg_pass_rate: number;
  recent_pass_rates: { media_name: string; pass_rate: number; recorded_at: number }[];
}

export interface StyleMemoryPayload {
  version: number;
  active_profile: string;
  profiles: StyleProfile[];
  examples: StyleExample[];
  term_prefs: StyleTermPref[];
  film_metrics: StyleFilmMetric[];
  stats: StyleStats;
  sensitive: boolean;
}

export interface StyleCandidate {
  index: number;
  jp: string;
  bad_zh: string;
  good_zh: string;
  score: number;
}

export interface StyleCandidatesPayload {
  lang: string;
  candidates: StyleCandidate[];
  total: number;
  with_ai: number;
  accepted: number;
  edited: number;
  pass_rate: number;
  media_key: string;
  media_name: string;
}

export interface StylePreview {
  profile: string;
  count: number;
  pinned: number;
  dynamic: number;
  term_prefs: number;
  chars: number;
  items: { id: string; jp: string; pinned: boolean }[];
}

// ---- 个人词库（跨片，`/api/lexicon*`）-----------------------------------------

/** 一张个人词库卡（跨片知识：错写 / 语块 / 专名都能记在一张卡上）。 */
export interface LexiconCard {
  id: string;
  /** 正确写法。 */
  term: string;
  /** 假名；空时由后端用罗马音自动补。 */
  reading: string;
  romaji: string;
  meaning: string;
  /** 惯用译法（「提示」不是「法条」，与本片词表的 dst 不是一回事）。 */
  preferred_zh: string;
  /** 错写形态数组；匹配时每一项都做假名折叠。 */
  wrong_forms: string[];
  kind: 'mishearing' | 'chunk' | 'term';
  tags: string[];
  examples: { jp: string; zh: string; source: string }[];
  note: string;
  created_at: number;
  updated_at: number;
  /** 速查 / 匹配命中次数（只在内存累加，随下一次真实写盘合并）。 */
  hits: number;
}

/** 词库统计（页头统计条与 `GET /api/lexicon` 共用一份口径）。 */
export interface LexiconStats {
  total: number;
  with_meaning: number;
  missing_meaning: number;
  added_7d: number;
  added_30d: number;
  sources_count: number;
  top_sources: { source: string; count: number }[];
}

export interface LexiconPayload {
  cards: LexiconCard[];
  count: number;
  stats?: LexiconStats;
  fillers: { extra: string[]; muted: string[] };
  limits: { max_cards: number; max_prompt_hits: number; min_match_len: number };
  sensitive: boolean;
  redacted: boolean;
}

/** `/api/lexicon/match` 的一项：命中项带「实际命中的形态」与「本批出现几次」。 */
export interface LexiconMatchItem {
  id: string;
  term: string;
  matched: string;
  kind: LexiconCard['kind'];
  count: number;
  /** sensitive 模式下服务端会去掉这个字段。 */
  preferred_zh?: string;
}

/** 历史时间线上的一步。past=可点回去；current=当前状态；undone=可重做。 */
export interface CueHistoryItem {
  id: number;
  label: string;
  at: number;
  state: 'past' | 'current' | 'undone';
  cue_count: number;
}

export interface CueHistory {
  items: CueHistoryItem[];
  cursor: number;
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
  undo_at: number;
  redo_at: number;
}

/** 一个可用音色：系统 say 音色或克隆音色（kind 区分）。 */
export interface TtsVoiceInfo {
  id: string;
  name: string;
  engine: 'mac_say' | 'omnivoice' | string;
  kind: 'system' | 'clone' | string;
  locale: string;
  sample: string;
  duration: number;
  ref_text: string;
  created_at: number;
  source: Record<string, unknown>;
}

/** 兼容旧命名（Inspector/store 都从 TtsVoiceInfo 走）。 */
export interface TtsDownloadStatus {
  status: 'idle' | 'running' | 'done' | 'error' | string;
  percent: number;
  stage: string;
  error: string;
  bytes: number;
  total: number;
  installed: boolean;
  missing?: string[];
  model_dir: string;
  repo: string;
}

export interface TtsModelVerify {
  installed: boolean;
  missing: string[];
  model_dir: string;
  repo: string;
  bytes: number;
  package_installed?: boolean;
}

export interface TtsEngineInfo {
  key: string;
  label: string;
  repo: string;
  model_dir: string;
  approx_label: string;
  min_ram_gb: number;
  downloadable: boolean;
  package_installed: boolean;
  installed: boolean;
  loaded: boolean;
  device: string;
  steps: number;
  error: string;
  max_chars: number;
  download: TtsDownloadStatus;
}

export interface TtsVoicesPayload {
  available: boolean;
  platform: string;
  max_chars: number;
  say_max_chars: number;
  default: string;
  default_name: string;
  /** 克隆音色资产目录（outputs/voices）。 */
  voices_dir: string;
  system: TtsVoiceInfo[];
  custom: TtsVoiceInfo[];
  voices: TtsVoiceInfo[];
  speeds: number[];
  engine: TtsEngineInfo;
  say: { available: boolean; default: string; platform: string };
}

export interface TtsResult {
  filename: string;
  voice_id: string;
  voice_name: string;
  engine: string;
  cached: boolean;
  duration: number;
  elapsed: number;
}

/** 核对工作草稿（临时全量保存）的落盘状态。 */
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
}

/** AI 提案里的一条：只有序号与文本，**没有时间码**（见开发文档 D-1）。 */
export interface AiProposalItem {
  i: number;
  before?: string;
  after: string;
  note?: string;
}

/** 翻译时间轴对齐的一行状态（`i` 是全片 1 基序号）。 */
export interface AiAlignmentRow {
  i: number;
  /** ok = 正常对齐；merged = 合并覆盖；missing = 没匹配到译文。 */
  state: 'ok' | 'merged' | 'missing';
  text?: string;
  /** 起止任一端与原文的最大偏差（秒）；> 0.5 高亮。 */
  drift?: number;
  label?: string;
  /** 被并入哪一条（全片序号）；只有「被合并覆盖」的槽位有值。 */
  merged_into?: number | null;
  /** 这一条译文覆盖到哪一条（全片序号）；只有合并的主条目有值。 */
  merged_to?: number | null;
}

/** 翻译提案的时间轴对齐摘要：界面高亮与计数都用它。 */
export interface AiAlignment {
  from: number;
  to: number;
  /** 粘贴内容实际解析到的条数（可与原批不同）。 */
  pasted?: number;
  rows: AiAlignmentRow[];
  counts: {
    ok: number;
    merged: number;
    missing: number;
    drift: number;
    out_of_range: number;
  };
  warnings: string[];
}

/** AI 提案（`proposal.json`）。in-app 与外部 skill 产出的是同一份结构。 */
export interface AiProposal {
  version: number;
  kind: 'polish' | 'translate';
  src_lang: string;
  dst_lang?: string;
  source: {
    path: string;
    count: number;
    digest: string;
    /** 双源润色额外绑定第二版；单源提案没有这两个字段（向后兼容）。 */
    count_b?: number;
    digest_b?: string;
    /** 片段提案：作用范围（全片 1 基、含两端），i 仍是全片序号。 */
    range?: { from: number; to: number; count: number };
  };
  model?: string;
  entry?: string;
  created_at?: number;
  chunks?: number;
  glossary?: { src: string; dst: string }[];
  /** 翻译手动通道的时间轴对齐结果（严格模式关闭且条数不同时才有）。 */
  alignment?: AiAlignment;
  items: AiProposalItem[];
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

export interface AiConfig {
  enabled: boolean;
  base_url: string;
  model: string;
  chunk_cues: number;
  translate_chunk_cues: number;
  context_cues: number;
  /** 单句判定模型覆盖；空串 = 该字段跟随全局。 */
  arbitrate_base_url: string;
  arbitrate_model: string;
  /** 本地 LM Studio 的上下文档位；只有点「加载 / 重载」时生效。 */
  local_context: number;
  /** 两版不一致时自动触发一次单句判定。 */
  auto_arbitrate: boolean;
  /** 当前地址是否本机/局域网：本地模型可以不带 Key。 */
  key_optional: boolean;
  arbitrate_key_optional: boolean;
  /** 判定目标是否本机 loopback（设置页据此探测 LM Studio）。 */
  arbitrate_loopback: boolean;
  /** 密钥不归服务层管；服务端只声明"由渲染进程持有" */
  key_held_by: string;
}

export interface LocalModelStatus {
  available: boolean;
  reason?: string;
  error?: string;
  loopback?: boolean;
  model?: string;
  loaded?: boolean;
  context_length?: number | null;
  max_context_length?: number | null;
}

export interface LocalModelLoadResult {
  ok: boolean;
  reloaded: boolean;
  model: string;
  context_length: number;
  load_time_seconds?: number | null;
}

export interface AiArbitrationHistoryItem {
  role: 'user' | 'assistant';
  text: string;
}

export interface AiArbitrationRequest {
  text_a: string;
  text_b: string;
  before: string[];
  after: string[];
  lang: string;
  /** 听音线索（空耳 / 罗马音 / 描述）；不是时间轴，也不是音频。 */
  hint?: string;
  /** 最近几轮追问；core 会再按轮数与字符预算裁剪。 */
  history?: AiArbitrationHistoryItem[];
}

export interface AiArbitrationResult {
  text: string;
  note: string;
  model: string;
  elapsed_ms: number;
}

/** 单句补译（只读草稿，采纳才落轨）。 */
export interface AiTranslateCueResult {
  text: string;
  note: string;
  lang: string;
  model: string;
  elapsed_ms: number;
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
  /** 侧栏徽标只统计 ~（文本不同）条数；`ignore_punct` 下已排除仅标点差异。 */
  badge: number;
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

export interface AiProposalPayload {
  path: string;
  proposal: AiProposal;
  ok: boolean;
  errors: string[];
  warnings: string[];
  digest_match: boolean;
  source_count: number;
  current_count: number;
  total_count?: number;
  range?: { from: number; to: number } | null;
}

/** 结构建议（Phase 1）：外部模型只给 ops，本地绑定 digest/revision。 */
export interface StructureOpView {
  id: number;
  op: 'merge' | 'retime' | 'replace_text' | 'insert' | 'delete';
  reason: string;
  conflict: string[];
  before: string;
  after: string;
  text: string;
  old_start: number | null;
  old_end: number | null;
  new_start: number | null;
  new_end: number | null;
  index_label: string;
  from_index: number | null;
  to_index: number | null;
  after_index: number | null;
}

export interface StructureSummary {
  input_count: number;
  output_count: number;
  total_ops: number;
  conflicts: number;
  counts: Record<string, number>;
}

export interface StructurePayload {
  exists: boolean;
  path: string;
  revision: string;
  source: { path?: string; count: number; digest: string };
  current_count: number;
  digest_match: boolean;
  ops: StructureOpView[];
  warnings: string[];
  summary: StructureSummary;
}

export interface StructureApplyPayload extends CueSnapshot {
  changed: number;
  applied: number;
  output_count: number;
}

/** 断句重排（整份换稿）：一条行内提示，`index` 是新稿里的 1-based 行号。 */
export interface ReshapeIssue {
  index: number;
  kind: 'overlap' | 'out_of_order' | 'too_long' | 'too_short' | 'out_of_range' | 'empty_text';
  label: string;
}

export interface ReshapeNote {
  text: string;
  level: 'plain' | 'warn';
}

export interface ReshapeDiagnostics {
  count: number;
  count_before: number;
  chars: number;
  span: { start: number; end: number };
  issues: ReshapeIssue[];
  totals: Record<string, number>;
  identical: boolean;
}

/** 解析粘贴 SRT 的结果：整份新稿 + 体检 + 覆盖区间 + 源指纹。 */
export interface ReshapeDraft {
  format: 'srt';
  cues: Cue[];
  diagnostics: ReshapeDiagnostics;
  notes: ReshapeNote[];
  digest: string;
  range: { from: number; to: number; start: number; end: number; full: boolean };
}

export interface ReshapeReplaceInfo {
  from: number;
  to: number;
  replaced: number;
  inserted: number;
  count: number;
  count_before: number;
  changed: boolean;
  dropped_translations: string[];
  /** 局部重排后跟着平移的译文轨（范围外头部 / 尾部保持对齐）。 */
  shifted_translations?: string[];
}

export interface ReshapeApplyPayload extends CueSnapshot {
  replace: ReshapeReplaceInfo;
}

export interface ReshapePromptPayload {
  prompt: string;
  count: number;
  total: number;
  chars: number;
  mode: 'single' | 'dual';
  from: number;
  to: number;
  alt_count: number;
  template_id: string;
  template_name: string;
  category: string;
}

export interface JobSnapshot {
  id: string;
  kind: string;
  status: 'queued' | 'running' | 'cancelling' | 'done' | 'error' | 'cancelled';
  ratio: number;
  percent: number;
  stage: string;
  error: string;
  created_at: number;
  started_at: number;
  finished_at: number;
  elapsed: number;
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

export interface ReportData {
  /** 报告对应的转写任务；与 review_source.job_id 比对，避免拿旧报告配新字幕。 */
  job_id?: string;
  media_id?: string;
  out_filename?: string;
  out_path?: string;
  overview: { label: string; value: string }[];
  params: { label: string; value: string }[];
  quality: {
    headline: string;
    coverage?: number;
    low_confidence?: number;
    missed: number;
    hidden_missed: number;
    dropped: number;
    suspect: number;
    /** 纯喘息/笑声/拟声：已从字幕移除，但进了质检队列（P0）。 */
    nonverbal?: number;
    degraded: number;
    has_findings: boolean;
    qwen_limited: boolean;
    /** whisper / qwen / sherpa：决定对齐文案用「逐字对齐」还是「token 时间戳」。 */
    engine_family?: string;
  };
  sections: ReportSection[];
  raw_text: string;
}

let BASE = '';
let TOKEN = '';

/**
 * 会话 id：由客户端生成并持久化。
 *
 * 不能用 cookie —— 渲染进程是 file:// 源，对 127.0.0.1 的请求是跨源，
 * 浏览器默认不带 cookie，会话会每次新建（写入的字幕下次就读不到）。
 */
const SID = (() => {
  const key = 'kikusub.sid';
  let value = localStorage.getItem(key);
  if (!value) {
    value = crypto.randomUUID().replace(/-/g, '');
    localStorage.setItem(key, value);
  }
  return value;
})();

export function setEndpoint(port: number, token: string) {
  BASE = `http://127.0.0.1:${port}`;
  TOKEN = token;
  // 启动早期（BASE 还没注入）的客户端事件先排队，握手后一次补发
  const queued = pendingLogs.splice(0, pendingLogs.length);
  for (const entry of queued) void sendClientLog(entry);
}

let pendingLogs: ClientLogEntry[] = [];
let logBudget = 30;
let logBudgetReset = Date.now() + 60_000;

interface ClientLogEntry {
  level: 'debug' | 'info' | 'warn' | 'error';
  event: string;
  message: string;
  detail?: unknown;
}

async function sendClientLog(entry: ClientLogEntry): Promise<void> {
  if (!BASE || !TOKEN) return;
  try {
    await fetch(`${BASE}/api/log`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${TOKEN}`,
        'X-Kikusub-Session': SID,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        level: entry.level,
        event: entry.event,
        message: entry.message.slice(0, 3800),
        detail:
          entry.detail === undefined
            ? null
            : typeof entry.detail === 'string'
              ? entry.detail.slice(0, 7000)
              : JSON.stringify(entry.detail).slice(0, 7000),
      }),
    });
  } catch {
    /* 日志失败绝不能反过来影响主流程 */
  }
}

/**
 * 把渲染进程的事件写进 sidecar 的 kikusub.log。
 *
 * 这是「用户报问题 → 日志能定位」的核心：以前渲染层的异常只存在于 DevTools，
 * 关掉窗口就没了。现在 API 失败、未捕获异常、关键操作都会落盘。
 */
export function logEvent(
  level: ClientLogEntry['level'],
  event: string,
  message: string,
  detail?: unknown,
): void {
  if (Date.now() > logBudgetReset) {
    logBudget = 30;
    logBudgetReset = Date.now() + 60_000;
  }
  if (logBudget <= 0) return;
  logBudget -= 1;
  const entry = { level, event, message, detail };
  if (!BASE) {
    if (pendingLogs.length < 30) pendingLogs.push(entry);
    return;
  }
  void sendClientLog(entry);
}

if (typeof window !== 'undefined') {
  window.addEventListener('error', (e) => {
    logEvent('error', 'uncaught', e.message || 'unknown error', e.error?.stack);
  });
  window.addEventListener('unhandledrejection', (e) => {
    const reason = e.reason as { message?: string; stack?: string } | undefined;
    logEvent('error', 'unhandled-rejection', String(reason?.message ?? reason), reason?.stack);
  });
}

/**
 * 媒体流地址。
 *
 * `proxy=true` 时走 480p 监看代理——Chromium 解不开 MKV / HEVC，
 * 原片直接喂给 `<video>` 只会黑屏。
 */
export function mediaUrl(mediaId: string, proxy = false, version = '') {
  const q = new URLSearchParams({ token: TOKEN });
  if (proxy) {
    q.set('proxy', '1');
    // 重新导入代理后文件内容变了但路径没变；带上版本号让 <video> 真正换源。
    if (version) q.set('v', version);
  }
  return `${BASE}/media/${mediaId}?${q}`;
}

/** 最近打开列表的封面：后端按需生成、按路径+mtime 缓存。 */
export function mediaThumbUrl(path: string, version = '') {
  const q = new URLSearchParams({ token: TOKEN, path });
  if (version) q.set('v', version);
  return `${BASE}/api/media/thumb?${q}`;
}

/** TTS 音频地址：`<audio>` 同样发不了 Authorization 头，走 `?token=`。 */
export function ttsAudioUrl(filename: string) {
  const q = new URLSearchParams({ token: TOKEN });
  return `${BASE}/media/tts/${encodeURIComponent(filename)}?${q}`;
}

/**
 * 音频急救候选地址。
 *
 * 服务端给的是 `/media/rescue/<token>.wav`（形如 `/media/rescue/3f9a2c1d.wav`），
 * 这里补上 BASE 与 `?token=`——`<audio>` 与 `<video>` 同一套 `?token=` 鉴权
 * （浏览器内核发不了自定义头）。已经是绝对地址时原样返回，方便测试注入。
 */
export function rescueAudioUrl(url: string) {
  const raw = String(url || '').trim();
  if (!raw) return '';
  if (/^https?:|^data:/.test(raw)) return raw;
  const q = new URLSearchParams({ token: TOKEN });
  return `${BASE}${raw}${raw.includes('?') ? '&' : '?'}${q}`;
}

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** 服务端稳定错误码（如 `JOB_BUSY`）。旧接口没有这个字段，为空串。 */
    readonly code = '',
    /** 可操作建议（服务端给的 `hint`）。 */
    readonly hint = '',
    readonly retryable = false,
    readonly requestId = '',
  ) {
    super(message);
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${TOKEN}`,
    'X-Kikusub-Session': SID,
    ...((init.headers as Record<string, string>) || {}),
  };
  if (init.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';

  let resp: Response;
  try {
    resp = await fetch(BASE + path, { ...init, headers });
  } catch (err) {
    logEvent('error', 'api-network', `${init.method || 'GET'} ${path}`, String(err));
    throw new ApiError(`无法连接本地服务：${(err as Error).message}`, 0);
  }
  const reqId = resp.headers.get('X-Request-Id') || '';
  const text = await resp.text();

  // 服务端理论上只回 JSON，但代理/框架层的错误可能是纯文本
  // （比如 `Internal Server Error`）。直接 JSON.parse 会炸成
  // 「Unexpected token 'I'」，对用户毫无信息量。
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!resp.ok) {
    const detail =
      (data && typeof data.detail === 'string' && data.detail) ||
      (data && typeof data.message === 'string' && data.message) ||
      text.trim().slice(0, 300) ||
      `${resp.status} ${resp.statusText}`;
    // 4xx 里 401/404 可能是正常探测，仍然记 info；5xx 记 error
    logEvent(
      resp.status >= 500 ? 'error' : 'warn',
      'api-failed',
      `${init.method || 'GET'} ${path} -> ${resp.status}`,
      reqId ? `req=${reqId} code=${data?.code || '-'} detail=${detail}` : detail,
    );
    // 5xx 把请求 id 带进给用户看的错误里，报障时可以拿它精确定位日志
    const shown = resp.status >= 500 && reqId ? `${detail}（请求 ${reqId}）` : detail;
    throw new ApiError(
      shown,
      resp.status,
      typeof data?.code === 'string' ? data.code : '',
      typeof data?.hint === 'string' ? data.hint : '',
      data?.retryable === true,
      typeof data?.request_id === 'string' ? data.request_id : reqId,
    );
  }
  if (data === null) {
    throw new ApiError(`服务返回了非 JSON 内容：${text.slice(0, 200)}`, resp.status);
  }
  return data as T;
}

export interface LocalVisionOcrSegment {
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  text_kind: 'title_card' | 'notice' | 'hardsub' | 'sign' | 'none';
  language: string;
  char_count: number;
  line_count: number;
  confidence: number;
  applied?: boolean;
  cue_index?: number | null;
  text?: string;
  lines?: string[];
}

export interface LocalVisionOcrRequest {
  start: number;
  end: number;
  apply?: boolean;
  prefix?: string;
  max_vlm_calls?: number;
  max_edge?: number;
  step_s?: number;
  resolve_handoff?: boolean;
  handoff_id?: string;
  ensure_context?: boolean;
}

export interface LocalVisionOcrResponse {
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  mode: string;
  thumbnails_sampled: number;
  candidates_detected: number;
  candidates_checked: number;
  vlm_calls: number;
  skipped_collisions: number;
  found: number;
  inserted: number;
  applied: boolean;
  handoff_resolved: number;
  handoff_resolved_ids: string[];
  segments: LocalVisionOcrSegment[];
  sensitive: boolean;
  redacted: boolean;
  model: string;
  trace_html: string;
  elapsed_ms: number;
  cue_count: number;
}

export const api = {
  health: () => req<{ ok: boolean; version: string }>('/api/health'),

  config: () =>
    req<{
      version: string;
      device: string;
      models_dir: string;
      output_dir: string;
      export_dir: string;
      video_export_dir?: string;
      settings_path?: string;
      formats: string[];
      engines: EngineInfo[];
      settings?: AppSettings;
    }>('/api/config'),

  // ---- 媒体 ----
  importMedia: (path: string) =>
    req<MediaInfo>('/api/media', { method: 'POST', body: JSON.stringify({ path }) }),

  getMedia: (id: string) => req<MediaInfo>(`/api/media/${id}`),

  /** 指定核对台监看画面放哪个文件（代理 / 原片 / 任意本地视频），只记指针。 */
  attachProxy: (mediaId: string, path: string) =>
    req<MediaInfo>(`/api/media/${mediaId}/proxy`, {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  /** 丢掉「监看覆盖」，回到缓存代理 / 原片。只删指针，不碰任何视频文件。 */
  detachProxy: (mediaId: string) =>
    req<MediaInfo>(`/api/media/${mediaId}/proxy`, { method: 'DELETE' }),

  listMedia: () => req<{ items: MediaInfo[] }>('/api/media'),

  getRecentStatus: (paths: string[]) =>
    req<{
      items: Record<
        string,
        {
          exists: boolean;
          draft_count: number;
          draft_saved_at: number;
          translation_langs: string[];
          alt_exists: boolean;
          chapter_count: number;
        }
      >;
    }>('/api/media/recent-status', {
      method: 'POST',
      body: JSON.stringify({ paths }),
    }),

  relinkMedia: (oldPath: string, newPath: string) =>
    req<{ ok: boolean; old_path: string; new_path: string; migrated: string[] }>(
      '/api/media/relink',
      {
        method: 'POST',
        body: JSON.stringify({ old_path: oldPath, new_path: newPath }),
      },
    ),

  peaks: (
    id: string,
    opts: {
      bins?: number;
      lod?: 'overview' | 'mid' | 'fine' | 'ultra';
      from?: number;
      to?: number;
    },
  ) => {
    const q = new URLSearchParams();
    if (opts.lod) q.set('lod', opts.lod);
    if (opts.bins) q.set('bins', String(opts.bins));
    if (opts.from !== undefined) q.set('from', String(opts.from));
    if (opts.to !== undefined) q.set('to', String(opts.to));
    return req<{ id: string; bins: number; duration: number; peaks: number[] }>(
      `/api/media/${id}/peaks?${q}`,
    );
  },

  // ---- 参数 ----
  getParams: () =>
    req<{
      engines: {
        key: string;
        groups: { group: string; params: ParamSpec[] }[];
        defaults: Record<string, number | boolean | string>;
      }[];
    }>('/api/params'),

  // ---- 预设 ----
  listPresets: (engine?: string) => {
    const q = engine ? `?engine=${encodeURIComponent(engine)}` : '';
    return req<{ items: { name: string; engine: string | null }[]; load_error: string }>(
      `/api/presets${q}`,
    );
  },

  getPreset: (name: string, engine: string) =>
    req<{ name: string; engine: string | null; values: Record<string, number | boolean | string> }>(
      `/api/presets/${encodeURIComponent(name)}?engine=${encodeURIComponent(engine)}`,
    ),

  savePreset: (name: string, engine: string, values: Record<string, unknown>) =>
    req<{ name: string; created: boolean }>('/api/presets', {
      method: 'POST',
      body: JSON.stringify({ name, engine, values }),
    }),

  deletePreset: (name: string) =>
    req<{ deleted: string }>(`/api/presets/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  // ---- 会话 ----
  bindSession: (mediaId: string) =>
    req<{ id: string; media: MediaInfo; workspace?: WorkspaceRestoreReport }>(
      '/api/session/bind',
      {
        method: 'POST',
        body: JSON.stringify({ media_id: mediaId }),
      },
    ),

  /**
   * 退出第二阶段 Flush：主进程在 `before-quit` 里阻塞等它回 200。
   *
   * 这是 K-1 的握手点——没有它，⌘Q 会把最后 900ms 防抖里的改动直接蒸发。
   */
  flushSession: (reason = 'quit', stop = false) =>
    req<{ ok: boolean; cues: number; translations: string[]; path: string }>(
      '/api/session/flush',
      { method: 'POST', body: JSON.stringify({ reason, stop }) },
    ),

  /** 记录显示轨道与播放头（属于工作区状态，不进历史）。 */
  setTrackPref: (body: { track_pref?: { track: string; lang: string }; playhead?: number }) =>
    req<{ track_pref: { track: string; lang: string }; playhead: number }>(
      '/api/session/track-pref',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  session: () =>
    req<{
      id: string;
      media: MediaInfo | null;
      cue_count: number;
      latest_cue_count: number;
      can_undo: boolean;
      can_redo: boolean;
    }>('/api/session'),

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
    req<JobSnapshot>('/api/jobs', {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        // 全局勾选对整片与区间都生效：整片由服务端按 0..总时长分离。
        separate_vocals: payload.separate_vocals ?? (vocalSeparation.enabled || undefined),
        // 默认只给 VAD 用分离人声；高级档才把分离人声送去识别。
        separate_mode: payload.separate_mode ?? vocalSeparation.mode,
      }),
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
  applyRange: (body: { start: number; end: number; cues: Cue[]; label?: string }) =>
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

  /** 订阅任务进度。返回一个解绑函数。 */
  streamJob(id: string, onEvent: (ev: JobEvent) => void, onClose?: () => void) {
    const ws = new WebSocket(`${BASE.replace('http', 'ws')}/ws/jobs/${id}?token=${encodeURIComponent(TOKEN)}`);
    ws.onmessage = (msg) => {
      try {
        onEvent(JSON.parse(msg.data));
      } catch {
        /* 忽略坏帧 */
      }
    };
    ws.onclose = () => onClose?.();
    return () => {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
    };
  },

  // ---- 字幕 ----
  getCues: () => req<CueSnapshot>('/api/cues'),

  getChapters: () => req<ChaptersPayload>('/api/chapters'),

  /** 整表保存章节（一步历史）。label 决定历史面板里显示「做了什么」。 */
  saveChapters: (body: { marks: ChapterMark[]; label: string; auto_renumber?: boolean }) =>
    req<ChaptersPayload>('/api/chapters', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 按时间顺序重排章节模板编号（单步历史）。 */
  renumberChapters: (body: { only_auto?: boolean; template?: string } = {}) =>
    req<ChaptersPayload>('/api/chapters/renumber', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /** 在指定时间点拆分一条区间章节（单步历史）。 */
  splitChapter: (body: { target: string; at: number; auto_renumber?: boolean }) =>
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

  getUncertain: () =>
    req<{ uncertain: UncertainFlag[]; count: number }>('/api/cues/uncertain'),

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

  // ---- 报告 / 质检 ----
  // ---- 设置 / 引擎 / 诊断 ----
  getSettings: () => req<SettingsPayload>('/api/settings'),

  patchSettings: (patch: {
    enabled_engines?: string[];
    export_dir?: string;
    video_export_dir?: string;
    chapter_name_template?: string;
    chapter_auto_renumber?: boolean;
    lexicon_inject?: 'off' | 'polish';
  }) =>
    req<SettingsPayload>('/api/settings', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  downloadEngine: (key: string) =>
    req<JobSnapshot>(`/api/engines/${encodeURIComponent(key)}/download`, { method: 'POST' }),

  downloadVadAsset: (key: string) =>
    req<JobSnapshot>(`/api/vad/assets/${encodeURIComponent(key)}/download`, {
      method: 'POST',
    }),

  diagnostics: (lines = 200) =>
    req<{
      generated_at: number;
      runtime: SettingsPayload['runtime'];
      paths: SettingsPayload['paths'];
      ffmpeg: SettingsPayload['ffmpeg'];
      settings: AppSettings;
      engines: EngineInfo[];
      log_path: string;
      log_exists: boolean;
      log_bytes: number;
      log_tail: string;
      recent_problems: string[];
    }>(`/api/diagnostics?lines=${lines}`),

  diagnosticsLog: (lines = 300) =>
    req<{ path: string; exists: boolean; lines: number; text: string }>(
      `/api/diagnostics/log?lines=${lines}`,
    ),

  cleanLogs: () =>
    req<{ removed: number; freed: number; total_bytes: number; kept: number; log_dir: string }>(
      '/api/diagnostics/log/clean',
      { method: 'POST' },
    ),

  /** 清空全部日志（轮转活动日志 + 删除所有备份），设置页用。 */
  clearAllLogs: () =>
    req<{
      removed: number;
      freed: number;
      total_bytes: number;
      kept: number;
      log_dir: string;
      rotated: number;
    }>('/api/diagnostics/log/clear', { method: 'POST' }),

  /** 一键诊断包：打一个 zip 落盘，返回路径后由 UI 调 `revealInFinder`。 */
  exportDiagBundle: (opts?: { sensitive?: boolean; include_logs?: boolean }) =>
    req<{
      ok: boolean;
      path: string;
      name: string;
      bytes: number;
      entries: number;
      redactions: { paths: number; secrets: number; values: number };
      truncated: string[];
    }>('/api/diagnostics/bundle', {
      method: 'POST',
      body: JSON.stringify({ sensitive: false, include_logs: true, ...opts }),
    }),

  listDiagBundles: () =>
    req<{
      dir: string;
      keep: number;
      bundles: { name: string; bytes: number; mtime: number }[];
    }>('/api/diagnostics/bundle'),

  deleteDiagBundle: (name: string) =>
    req<{ ok: boolean; removed: string }>(
      `/api/diagnostics/bundle/${encodeURIComponent(name)}`,
      { method: 'DELETE' },
    ),

  // ---- 提示词模板 ----
  getPrompts: () => req<PromptLibrary>('/api/prompts'),

  createPrompt: (body: {
    name: string;
    description?: string;
    content: string;
    category?:
      | 'polish_single'
      | 'polish_dual'
      | 'reshape_single'
      | 'reshape_dual'
      | 'translate';
  }) =>
    req<PromptLibrary & { created: string }>('/api/prompts', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  updatePrompt: (
    id: string,
    body: { name?: string; description?: string; content?: string },
  ) =>
    req<PromptLibrary>(`/api/prompts/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  selectPrompt: (id: string, category = '') =>
    req<PromptLibrary>(
      `/api/prompts/${encodeURIComponent(id)}/select${category ? `?category=${encodeURIComponent(category)}` : ''}`,
      { method: 'POST' },
    ),

  deletePrompt: (id: string) =>
    req<PromptLibrary>(`/api/prompts/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  resetPrompt: (id: string) =>
    req<PromptLibrary>(`/api/prompts/${encodeURIComponent(id)}/reset`, { method: 'POST' }),

  // ---- 成片导出 ----
  exportOptions: () =>
    req<ExportOptionsPayload>('/api/export/options'),

  exportStyles: () => req<ExportStyleOptions>('/api/export/styles'),

  /** 样式预览是 PNG，不能走 req()（它按 JSON 解析）。 */
  exportStylePreview: async (
    body: {
      media_id?: string;
      at?: number;
      text?: string;
      width?: number;
      height?: number;
      fit_mode?: ExportFitMode;
      color_space?: ExportColorSpace;
      zoom?: boolean;
      track?: 'source' | 'target' | 'both';
      lang?: string;
      style: SubtitleStylePayload;
    },
    signal?: AbortSignal,
  ): Promise<Blob> => {
    const resp = await fetch(`${BASE}/api/export/style-preview`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${TOKEN}`,
        'X-Kikusub-Session': SID,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
      signal,
    });
    if (!resp.ok) {
      let detail = `${resp.status} ${resp.statusText}`;
      let code = '';
      let hint = '';
      try {
        const data = await resp.json();
        if (data && typeof data.detail === 'string') detail = data.detail;
        if (data && typeof data.code === 'string') code = data.code;
        if (data && typeof data.hint === 'string') hint = data.hint;
      } catch {
        /* 非 JSON 错误体 */
      }
      logEvent(
        resp.status >= 500 ? 'error' : 'warn',
        'api-failed',
        `POST /api/export/style-preview -> ${resp.status}`,
        detail,
      );
      throw new ApiError(detail, resp.status, code, hint);
    }
    return resp.blob();
  },

  exportPlan: (body: ExportJobPayload) =>
    req<{ plan: ExportPlan; out_dir: string; fonts_ok: boolean }>('/api/export/plan', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  createExport: (body: ExportJobPayload) =>
    req<JobSnapshot>('/api/export', { method: 'POST', body: JSON.stringify(body) }),

  /** 采样试编估算体积：恒定质量下没有公式，只能真编几段样片外推。 */
  exportEstimate: (body: ExportJobPayload) =>
    req<{
      estimate: { bytes: number; sampled_seconds: number; method: 'sample' | 'bitrate' | 'failed' };
      duration: number;
      audio_bitrate: number;
      rate_tag: string;
    }>('/api/export/estimate', { method: 'POST', body: JSON.stringify(body) }),

  getReport: (jobId?: string) =>
    req<ReportData & { job_id: string; media_id: string; out_filename: string; out_path: string }>(
      `/api/report${jobId ? `?job_id=${jobId}` : ''}`,
    ),

  getQa: () => req<Record<string, any>>('/api/qa'),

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

  localVisionOcr: (body: LocalVisionOcrRequest) =>
    req<LocalVisionOcrResponse>('/api/ai/local-vision/ocr', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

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

  /** 「一键复制提示词」：服务端用同一份 cues_to_srt 组好整段提示词 */
  getAiPrompt: (
    kind: 'translate' | 'polish' = 'translate',
    lang = 'zh-Hans',
    templateId = '',
    opts: {
      mode?: 'single' | 'dual';
      from?: number;
      to?: number;
      rangeFrom?: number;
      rangeTo?: number;
      /** 补译批次：只复制这些全片 1 基条号（逗号拼接后发给服务端）。 */
      indices?: number[];
      /** 翻译风格校准分组（空串 = 不注入）。 */
      styleProfile?: string;
    } = {},
  ) => {
    const q = new URLSearchParams({ kind, lang });
    if (templateId) q.set('template_id', templateId);
    if (opts.mode) q.set('mode', opts.mode);
    if (opts.from !== undefined) q.set('from_index', String(opts.from));
    if (opts.to !== undefined) q.set('to_index', String(opts.to));
    if (opts.rangeFrom !== undefined) q.set('range_from', String(opts.rangeFrom));
    if (opts.rangeTo !== undefined) q.set('range_to', String(opts.rangeTo));
    if (opts.indices?.length) q.set('indices', opts.indices.join(','));
    if (opts.styleProfile) q.set('style_profile', opts.styleProfile);
    return req<{
      prompt: string;
      count: number;
      total?: number;
      lang: string;
      chars: number;
      mode?: 'single' | 'dual';
      from?: number;
      to?: number;
      range_from?: number;
      range_to?: number;
      category?: string;
      template_id: string;
      template_name: string;
      /** 补译批次才有：本次只处理这些全片条号。 */
      indices?: number[];
      sparse?: boolean;
      /** 复制时的源指纹；回填时带回，原文改过就 409。 */
      digest?: string;
      /** 本次真带上的风格校准条数 / 分组。 */
      style_count?: number;
      style_profile?: string;
    }>(`/api/ai/prompt?${q}`);
  },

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

  /** 删除磁盘上的提案文件（「丢弃」用；只清界面不算丢弃） */
  deleteAiProposal: (kind: 'polish' | 'translate' = 'polish', lang = '') => {
    const q = new URLSearchParams({ kind });
    if (lang) q.set('lang', lang);
    return req<{ removed: boolean; path: string }>(`/api/ai/proposal?${q}`, { method: 'DELETE' });
  },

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

  /** 补译回复解析：只解析，不落盘、不改字幕；按序号落位、条数严格 1:1。 */
  gapFromSrt: (body: { indices: number[]; text: string; digest?: string }) =>
    req<{
      items: { i: number; before: string; after: string }[];
      indices: number[];
      count: number;
      digest: string;
      warnings: string[];
    }>('/api/ai/gap-from-srt', { method: 'POST', body: JSON.stringify(body) }),

  /** 把粘贴回来的 SRT 解析成提案（只解析，不落盘、不改字幕） */
  aiFromSrt: (body: {
    kind: 'translate' | 'polish';
    lang: string;
    text: string;
    from_index?: number;
    to_index?: number;
    range_from?: number;
    range_to?: number;
    mode?: 'single' | 'dual';
    /** 翻译：false = 允许条数不同，按时间轴区间交集对齐（默认页面行为）。 */
    strict_count?: boolean;
    /** 解析时是否自动折叠口语单条内多余硬换行（默认 true）。 */
    flatten_newlines?: boolean;
  }) =>
    req<{
      proposal: AiProposal;
      warnings: string[];
      count: number;
      mode?: 'single' | 'dual';
      from?: number;
      to?: number;
      range_from?: number;
      range_to?: number;
      expected?: number;
      alignment?: AiAlignment | null;
    }>('/api/ai/from-srt', {
      method: 'POST',
      body: JSON.stringify(body),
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

  // ---- 本机 TTS（系统 say / OmniVoice 克隆）--------------------------------
  ttsVoices: () => req<TtsVoicesPayload>('/api/tts/voices'),

  ttsStatus: () => req<TtsEngineInfo>('/api/tts/status'),

  synthesizeTts: (body: { text: string; voice_id?: string; speed?: number }) =>
    req<TtsResult>('/api/tts/synthesize', { method: 'POST', body: JSON.stringify(body) }),

  /** 从视频指定区间切一句参考音频，建立克隆音色。 */
  extractTtsVoice: (body: {
    media_id?: string;
    path?: string;
    start: number;
    end: number;
    name: string;
    text?: string;
    pad?: number;
  }) =>
    req<TtsVoiceInfo>('/api/tts/voices/extract-from-media', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  uploadTtsVoice: (body: { path: string; name: string; ref_text?: string }) =>
    req<TtsVoiceInfo>('/api/tts/voices/upload', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  renameTtsVoice: (voiceId: string, name: string) =>
    req<TtsVoiceInfo>(`/api/tts/voices/${encodeURIComponent(voiceId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),

  updateTtsRefText: (voiceId: string, refText: string) =>
    req<TtsVoiceInfo>(`/api/tts/voices/${encodeURIComponent(voiceId)}/ref-text`, {
      method: 'PUT',
      body: JSON.stringify({ ref_text: refText }),
    }),

  deleteTtsVoice: (voiceId: string) =>
    req<{ ok: boolean }>(`/api/tts/voices/${encodeURIComponent(voiceId)}`, {
      method: 'DELETE',
    }),

  downloadTtsModel: () =>
    req<TtsDownloadStatus>('/api/tts/model/download', { method: 'POST' }),

  ttsModelStatus: () => req<TtsDownloadStatus>('/api/tts/model/status'),

  /** 只读校验 OmniVoice 权重，不弹下载、不占任务槽。 */
  verifyTtsModel: () => req<TtsModelVerify>('/api/tts/model/verify'),

  // ---- AI 配置与生成 -------------------------------------------------------
  getAiConfig: () => req<AiConfig>('/api/ai/config'),

  patchAiConfig: (patch: Partial<{
    enabled: boolean;
    base_url: string;
    model: string;
    chunk_cues: number;
    translate_chunk_cues: number;
    context_cues: number;
    arbitrate_base_url: string;
    arbitrate_model: string;
    local_context: number;
    auto_arbitrate: boolean;
  }>) => req<AiConfig>('/api/ai/config', { method: 'PATCH', body: JSON.stringify(patch) }),

  localModelStatus: () => req<LocalModelStatus>('/api/ai/local-model/status'),

  loadLocalModel: (context: number) =>
    req<LocalModelLoadResult>('/api/ai/local-model/load', {
      method: 'POST',
      body: JSON.stringify({ context }),
    }),

  arbitrateAi: (
    payload: AiArbitrationRequest,
    opts: {
      globalKey: string;
      arbitrateKey?: string;
      useArbitrate: boolean;
      signal?: AbortSignal;
    },
  ) =>
    req<AiArbitrationResult>('/api/ai/arbitrate', {
      method: 'POST',
      body: JSON.stringify(payload),
      headers: {
        'X-AI-Key': opts.globalKey,
        ...(opts.useArbitrate ? { 'X-AI-Arbitrate-Key': opts.arbitrateKey || '' } : {}),
      },
      signal: opts.signal,
    }),

  /** 让单句判定模型把第 index 条原文翻成 lang；不写轨、不进历史。 */
  translateCue: (
    payload: { index: number; lang?: string },
    opts: { globalKey: string; arbitrateKey?: string; useArbitrate: boolean; signal?: AbortSignal },
  ) =>
    req<AiTranslateCueResult>('/api/ai/translate-cue', {
      method: 'POST',
      body: JSON.stringify(payload),
      headers: {
        'X-AI-Key': opts.globalKey,
        ...(opts.useArbitrate ? { 'X-AI-Arbitrate-Key': opts.arbitrateKey || '' } : {}),
      },
      signal: opts.signal,
    }),

  testAi: (payload: { base_url: string; model: string }, key: string) =>
    req<{ ok: boolean; latency_ms: number; model: string; host: string }>('/api/ai/test', {
      method: 'POST',
      body: JSON.stringify(payload),
      // 只在这一跳带上 key；它不落盘、不进日志
      headers: { 'X-AI-Key': key },
    }),

  createAiJob: (
    payload: {
      kind?: 'polish' | 'translate';
      base_url: string;
      model: string;
      chunk_cues: number;
      context_cues: number;
      lang: string;
      dst_lang?: string;
      mode?: 'single' | 'dual';
      /** 处理范围（1 基、含两端）：只生成这一段的提案。 */
      from_index?: number;
      to_index?: number;
      /** 补译范围：仅翻译指定全片 1 基条号。 */
      indices?: number[];
      /** 翻译风格校准分组（只对 translate 生效；空串 = 关闭）。 */
      style_profile?: string;
    },
    key: string,
  ) =>
    req<JobSnapshot>('/api/ai/jobs', {
      method: 'POST',
      body: JSON.stringify(payload),
      headers: { 'X-AI-Key': key },
    }),

  // ---- AI 提案（M1：读取 / 另存 / 应用）------------------------------------
  getAiProposal: (kind: 'polish' | 'translate' = 'polish', lang = '') => {
    const q = new URLSearchParams({ kind });
    if (lang) q.set('lang', lang);
    return req<AiProposalPayload>(`/api/ai/proposal?${q}`);
  },

  saveAiProposal: (proposal: AiProposal, kind: 'polish' | 'translate' = 'polish', lang = '') =>
    req<{ path: string; count: number; warnings: string[] }>('/api/ai/proposal', {
      method: 'POST',
      body: JSON.stringify({ kind, lang, proposal }),
    }),

  importAiProposal: (path: string, kind: 'polish' | 'translate' = 'polish', lang = '') =>
    req<{ path: string; from: string; count: number; warnings: string[] }>('/api/ai/proposal/import', {
      method: 'POST',
      body: JSON.stringify({ path, kind, lang }),
    }),

  applyAiProposal: (payload: {
    kind?: 'polish' | 'translate';
    lang?: string;
    accept?: number[] | null;
    edits?: Record<number, string>;
    proposal?: AiProposal;
  }) =>
    req<{
      cues: Cue[];
      count: number;
      can_undo: boolean;
      can_redo: boolean;
      changed: number;
      warnings: string[];
    }>('/api/ai/apply', { method: 'POST', body: JSON.stringify(payload) }),


  // ---- 结构建议（Phase 1：合并 / 改时间 / 改文字 / 新增 / 删除）------------
  getStructure: () => req<StructurePayload>('/api/ai/structure'),

  parseStructure: (text: string) =>
    req<StructurePayload>('/api/ai/structure/from-json', {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),

  applyStructure: (payload: { accept: number[]; revision: string }) =>
    req<StructureApplyPayload>('/api/ai/structure/apply', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deleteStructure: () =>
    req<{ removed: boolean; path: string }>('/api/ai/structure', { method: 'DELETE' }),

  getStructurePrompt: (mode: 'single' | 'dual' = 'single') =>
    req<{ prompt: string; count: number; chars: number; mode: string; alt_count: number }>(
      `/api/ai/structure/prompt?mode=${mode}`,
    ),

  // ---- 断句重排（整份换稿：条数与时间码都可变）----------------------------
  getReshapePrompt: (
    mode: 'single' | 'dual',
    from = 1,
    to: number | null = null,
    templateId = '',
  ) => {
    const query = new URLSearchParams({
      mode,
      from_index: String(from),
    });
    if (to !== null) query.set('to_index', String(to));
    if (templateId) query.set('template_id', templateId);
    return req<ReshapePromptPayload>(`/api/ai/reshape/prompt?${query.toString()}`);
  },

  parseReshape: (text: string, from: number, to: number | null, flattenNewlines = true) =>
    req<ReshapeDraft & { flattened_newlines?: number }>('/api/ai/reshape/from-text', {
      method: 'POST',
      body: JSON.stringify({
        text,
        from_index: from,
        to_index: to,
        flatten_newlines: flattenNewlines,
      }),
    }),

  applyReshape: (payload: {
    cues: Cue[];
    from_index: number;
    to_index: number | null;
    digest: string;
    label?: string;
  }) =>
    req<ReshapeApplyPayload>('/api/ai/reshape/apply', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  /** 四类提案文件的存在性/版本（2 秒轮询用；只 stat，不拉正文）。 */
  proposalStatus: () =>
    req<{
      media_stem: string;
      revision: string;
      items: {
        kind: 'polish' | 'translate' | 'structure' | 'reshape';
        lang: string;
        path: string;
        name: string;
        mtime: number;
        mtime_ns: number;
        size: number;
      }[];
    }>('/api/proposals/status'),

  /** 外部 agent 落盘的断句重排提案（只读预览；应用仍走 /apply）。 */
  getReshapeProposal: () =>
    req<{
      path: string;
      stale: boolean;
      source: Record<string, any>;
      cues: Cue[];
      text: string;
      diagnostics: Record<string, any>;
      notes: string[];
      range: { from: number; to: number; total: number };
    }>('/api/ai/reshape/proposal'),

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

  saveGlossary: (entries: { src: string; dst: string; note?: string }[]) =>
    req<{
      entries: { src: string; dst: string; note: string }[];
      count: number;
      media_path: string;
    }>('/api/glossary', {
      method: 'POST',
      body: JSON.stringify({ entries }),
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

  // ---- 个人词库 -------------------------------------------------------------
  /** 全量卡片（≤5000，不分页）+ 句首词表两段 + 位置上限。 */
  lexicon: () => req<LexiconPayload>('/api/lexicon'),

  /** 新增或按 `id` / 同 `term` 更新一张卡（`reading` 空时后端用罗马音自动补）。 */
  saveLexiconCard: (card: Partial<LexiconCard>) =>
    req<{ ok: boolean; card: LexiconCard; count: number }>('/api/lexicon/cards', {
      method: 'POST',
      body: JSON.stringify({ card }),
    }),

  /** 批量 upsert（走一次读写；返回张数，不回卡片）。 */
  saveLexiconCards: (cards: Partial<LexiconCard>[]) =>
    req<{ ok: boolean; count: number; written: number }>('/api/lexicon/cards', {
      method: 'POST',
      body: JSON.stringify({ cards }),
    }),

  deleteLexiconCard: (id: string) =>
    req<{ ok: boolean; deleted: string; count: number }>(
      `/api/lexicon/cards/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),

  /**
   * 导入：`payload`（JSON 数组 / `{cards}`）或 `text`（Tab 分隔纯文本）。
   *
   * `mode` 两档：`merge`（界面默认，并入现有词库）/ `replace`（整表替换，恢复备份）。
   */
  importLexicon: (body: {
    payload?: unknown;
    text?: string;
    mode?: 'merge' | 'replace';
  }) =>
    req<{ imported: number; skipped: number; count: number; mode: string }>('/api/lexicon/import', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  /**
   * 导出到**文件**：响应里只有路径 / 条数 / 字节数，没有词条正文。
   * `out` 必须是绝对路径（原生保存对话框给的那个）。
   */
  exportLexicon: (body: { format: 'json' | 'csv' | 'md'; out: string }) => {
    const params = new URLSearchParams({ format: body.format, out: body.out });
    return req<{
      path: string;
      format: string;
      count: number;
      bytes: number;
      sensitive: boolean;
      redacted: boolean;
    }>(`/api/lexicon/export?${params.toString()}`);
  },

  /** 人用的搜索（多字段子串、长尾）：规则只在 `core/lexicon.py`。 */
  searchLexicon: (body: {
    query: string;
    kind?: string;
    tags?: string[];
    limit?: number;
    sort?: 'updated_desc' | 'created_desc' | 'romaji_asc' | 'missing_meaning_first';
  }) =>
    req<{ items: LexiconCard[]; total: number; query: string; sort?: string }>(
      '/api/lexicon/search',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  /** 词条 → 罗马音（纯本地、无状态、不写盘；带汉字走 macOS 系统分词器）。 */
  lexiconRomaji: (term: string) =>
    req<{ term: string; romaji: string; source: string }>('/api/lexicon/romaji', {
      method: 'POST',
      body: JSON.stringify({ term }),
    }),

  /** 一键补齐历史词条的空白罗马音（只补空字段）。 */
  lexiconBackfillRomaji: () =>
    req<{ ok: boolean; updated: number; total: number; missing: number }>(
      '/api/lexicon/backfill-romaji',
      { method: 'POST' },
    ),

  /**
   * AI 补全：给一个词条，回建议的读音 / 罗马音 / 释义（**只回建议，不落盘**）。
   *
   * 三条口径：①敏感模式下服务端只许发往本机回环地址，云端会被 422 `remote_blocked`
   * 挡在发请求之前；②失败回 `{code, message}` 的结构化 detail，界面按 `code` 给
   * 文案；③返回里的 `saved` 恒为 false —— 填进表单等用户核对。
   */
  autofillLexicon: (body: { term: string; example_jp?: string; kind?: string; key?: string }) =>
    req<{
      ok: boolean;
      reading: string;
      romaji: string;
      meaning: string;
      term: string;
      sensitive: boolean;
      saved: boolean;
    }>('/api/lexicon/autofill', {
      method: 'POST',
      body: JSON.stringify({ term: body.term, example_jp: body.example_jp ?? '', kind: body.kind ?? 'mishearing' }),
      headers: body.key ? { 'X-AI-Key': body.key } : {},
    }),

  /** 按当前批次字幕预匹配（只认 `term` 与 `wrong_forms`）。 */
  matchLexicon: (body: { texts: string[]; limit?: number }) =>
    req<{ items: LexiconMatchItem[]; count: number; total: number; sensitive?: boolean }>(
      '/api/lexicon/match',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  // ---- 翻译风格记忆库（对比三元组 / 词偏好 / 通过率）----------------------
  styleMemory: () => req<StyleMemoryPayload>('/api/style-memory'),

  saveStyleExample: (card: Partial<StyleExample>) =>
    req<{ ok: boolean; example: StyleExample | null; stats: StyleStats }>(
      '/api/style-memory/examples',
      { method: 'POST', body: JSON.stringify({ card }) },
    ),

  deleteStyleExample: (id: string) =>
    req<{ ok: boolean; deleted: string; stats: StyleStats }>(
      `/api/style-memory/examples/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),

  pinStyleExample: (id: string, pinned: boolean) =>
    req<{ ok: boolean; stats: StyleStats; count: number }>(
      `/api/style-memory/examples/${encodeURIComponent(id)}/pin`,
      { method: 'POST', body: JSON.stringify({ pinned }) },
    ),

  importStyleTriplets: (body: { text?: string; rows?: Record<string, unknown>[]; profile?: string }) =>
    req<{ imported: number; skipped: number; count: number; stats: StyleStats }>(
      '/api/style-memory/import',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  saveStyleProfile: (body: {
    id?: string;
    name: string;
    description?: string;
    max_inject?: number;
    max_pinned?: number;
  }) =>
    req<{ ok: boolean; profiles: StyleProfile[]; stats: StyleStats }>(
      '/api/style-memory/profiles',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  deleteStyleProfile: (id: string) =>
    req<{ ok: boolean; profiles: StyleProfile[]; stats: StyleStats }>(
      `/api/style-memory/profiles/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),

  saveStyleTermPref: (body: { id?: string; profile?: string; jp: string; prefer: string; avoid?: string[] }) =>
    req<{ ok: boolean; term_prefs: StyleTermPref[]; stats: StyleStats }>(
      '/api/style-memory/term-prefs',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  deleteStyleTermPref: (id: string) =>
    req<{ ok: boolean; term_prefs: StyleTermPref[]; stats: StyleStats }>(
      `/api/style-memory/term-prefs/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),

  styleCandidates: (lang?: string) =>
    req<StyleCandidatesPayload>(
      `/api/style-memory/candidates${lang ? `?lang=${encodeURIComponent(lang)}` : ''}`,
    ),

  stylePreviewMatch: (body: { profile?: string; from_index?: number; to_index?: number }) =>
    req<{ preview: StylePreview; block: string }>('/api/style-memory/preview-match', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  styleDistillPrompt: (body: { profile?: string; base_prompt?: string }) =>
    req<{ prompt: string; count: number; profile: string }>('/api/style-memory/distill-prompt', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  styleFilmMetrics: (body: {
    media_key?: string;
    media_name?: string;
    profile?: string;
    total_cues: number;
    ai_accepted_as_is: number;
  }) =>
    req<{ ok: boolean; stats: StyleStats }>('/api/style-memory/film-metrics', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  exportStyleMemory: (body: { format: 'json' | 'tsv' | 'md'; out: string }) => {
    const params = new URLSearchParams({ format: body.format, out: body.out });
    return req<{ path: string; format: string; count: number; bytes: number }>(
      `/api/style-memory/export?${params.toString()}`,
    );
  },

  // ---- 工作区实时同步与安全模式 ---------------------------------------------
  workspaceStatus: (opts?: { timelineLimit?: number; timelineSince?: number | null }) => {
    const params = new URLSearchParams();
    if (opts?.timelineLimit) params.set('timeline_limit', String(opts.timelineLimit));
    if (opts?.timelineSince != null && opts.timelineSince > 0) {
      params.set('timeline_since', String(opts.timelineSince));
    }
    const qs = params.toString();
    return req<WorkspaceStatus>(`/api/workspace/status${qs ? `?${qs}` : ''}`);
  },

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
};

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
  media_id: string | null;
  workspace_revision: number;
  revisions: WorkspaceRevisions;
  cue_count: number;
  alt_cue_count?: number;
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
  mode: 'standard' | 'sensitive';
  sensitive: boolean;
  active_job: ActiveJobTelemetry | null;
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

export { ApiError };
