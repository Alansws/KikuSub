/**
 * 服务层客户端。
 *
 * 端点由主进程通过握手注入（随机端口 + 一次性 token），所以这里不能有硬编码 URL。
 * 所有请求都带 `Authorization: Bearer`；`<video src>` 与 WebSocket 因为发不了自定义头，
 * 改走 `?token=`（与 `server/security.py` 的双通道一致）。
 */

// 请求体形状由后端 OpenAPI 生成（tools/gen/ts_types.py）；手写副本会静默漂移。
import type { ApplyStructureRequest, LocalVisionOcrRequest } from './api.gen';
export type { ApplyStructureRequest, LocalVisionOcrRequest };
export type {
  TtsVoiceInfo,
  TtsDownloadStatus,
  TtsModelVerify,
  TtsEngineInfo,
  TtsVoicesPayload,
  TtsResult,
} from './ttsApi';
// 媒体资源的形状搬进了 `mediaTypes.ts`（红线 11：`api.ts` 有行数预算）。
// 这里原样再导出，旧的 `import { MediaInfo } from './api'` 保持不变。
export type { MediaInfo } from './mediaTypes';
import type { MediaInfo } from './mediaTypes';
import { formatApiError } from './errorText';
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
  media_import_mode?: 'leave' | 'copy' | 'ask'; library_dir?: string;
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


export type { PromptLibrary, PromptTemplate } from './settingsApi';
export type {
  ActiveScopeInfo,
  AltReviewPayload,
  ChapterCoverage,
  ChapterGap,
  ChapterMark,
  ChaptersPayload,
  Cue,
  CueHistory,
  CueHistoryItem,
  CueSnapshot,
  DraftInfo,
  DualRow,
  DualScope,
  DualScopeOption,
  DualStats,
  FillerCleanResult,
  FillerHit,
  FillersPayload,
  ReviewBookmark,
  ReviewSource,
  TrackMode,
  TranslationTrack,
  TranslationsPayload,
  UncertainFlag,
  WorkspaceRestoreReport,
} from './cuesApi';
export type {
  ActiveJobTelemetry,
  ActiveLocalBatchTelemetry,
  ActiveScope,
  AgentActivity,
  AgentCategory,
  AgentTimelineEntry,
  GlossaryEntry,
  JobEvent,
  JobSnapshot,
  ReportData,
  ReportSection,
  SessionModeState,
  WorkspaceRevisions,
  WorkspaceStatus,
} from './opsApi';
import type { Cue, CueSnapshot, TrackMode, TranslationTrack, WorkspaceRestoreReport } from './cuesApi';
import type { JobEvent, JobSnapshot } from './opsApi';

// 导出成片 API 的形状（源片 / 规划 / 请求体 / 结果）搬进了 `exportApi.ts`
// （红线 11：`api.ts` 有行数预算）。这里原样再导出，旧的 import 路径保持不变。
export type {
  ClipInfo,
  ExportAspect,
  ExportCodec,
  ExportColorSpace,
  ExportEncoderEngine,
  ExportFitMode,
  ExportJobPayload,
  ExportOptionsPayload,
  ExportPerformance,
  ExportPlan,
  ExportPreset,
  ExportRateControl,
  ExportResult,
  ExportSourceInfo,
} from './exportApi';
import type {
  ClipInfo,
  ExportCodec,
  ExportColorSpace,
  ExportFitMode,
  ExportJobPayload,
  ExportOptionsPayload,
  ExportPlan,
  ExportResult,
} from './exportApi';


// 导出域的请求体形状（样式 / 字幕导出 / 成片导出）搬进了 `exportTypes.ts`
// （红线 11：`api.ts` 有行数预算）。这里原样再导出，旧的 import 路径保持不变。
export type {
  CueExportOptions,
  ExportFontOption,
  ExportStyleOptions,
  ExportStylePreset,
  SubtitleStylePayload,
} from './exportTypes';
import type { CueExportOptions, ExportStyleOptions, SubtitleStylePayload } from './exportTypes';
import { clientLogThrottle } from './logThrottle';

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


export type {
  StyleCandidate,
  StyleCandidatesPayload,
  StyleExample,
  StyleFilmMetric,
  StyleMemoryPayload,
  StylePreview,
  StyleProfile,
  StyleStats,
  StyleTermPref,
} from './styleMemoryApi';

export type { StyleReq } from './styleMemoryApi';

// ---- 个人词库（跨片，`/api/lexicon*`）-----------------------------------------

/** 一张个人词库卡（跨片知识：错写 / 语块 / 专名都能记在一张卡上）。 */
import { lexiconApi } from './lexiconApi'; import { exportControlApi, exportPresetsApi } from './exportPresetsApi';
import { styleMemoryApi } from './styleMemoryApi'; import { mediaCoverApi } from './mediaCoverApi';

import { ttsApi } from './ttsApi';
import { aiApi } from './aiApi';
import type {
  LexiconCard,
  LexiconExample,
  LexiconFamily,
  LexiconNearForm,
  LexiconPayload,
  LexiconSaveResult,
  LexiconStats,
} from './lexiconApi';

export type {
  LexiconCard,
  LexiconExample,
  LexiconNearForm,
  LexiconFamily,
  LexiconPayload,
  LexiconSaveResult,
  LexiconStats,
};

/** `/api/lexicon/match` 的一项：命中项带「实际命中的形态」与「本批出现几次」。 */
export type { LexiconMatchItem } from './lexiconApi';


import { cuesApi } from './cuesApi';
import { opsApi } from './opsApi';
import { settingsApi } from './settingsApi';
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

export function wsUrl(path: string): string { return `${BASE.replace(/^http/, 'ws')}${path}?token=${encodeURIComponent(TOKEN)}`; }
export function setEndpoint(port: number, token: string) {
  BASE = `http://127.0.0.1:${port}`;
  TOKEN = token;
  // 启动早期（BASE 还没注入）的客户端事件先排队，握手后一次补发
  const queued = pendingLogs.splice(0, pendingLogs.length);
  for (const entry of queued) void sendClientLog(entry);
}

let pendingLogs: ClientLogEntry[] = [];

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
  // 指纹退避 + 全局预算（lib/logThrottle.ts）：死循环每帧调这里一次，没有闸门就是 25+ MB 日志。
  const verdict = clientLogThrottle.admit(level, event, message);
  if (!verdict.emit) return;
  const entry: ClientLogEntry = { level, event, message, detail: verdict.suppressed ? { suppressedDuplicates: verdict.suppressed, detail } : detail };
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

/** TTS / 词库原声地址：`<audio>` 发不了 Authorization 头，走 `?token=`。 */
export function ttsAudioUrl(filename: string) { const q = new URLSearchParams({ token: TOKEN }); return `${BASE}/media/tts/${encodeURIComponent(filename)}?${q}`; }
export function lexiconAudioUrl(filename: string) { const q = new URLSearchParams({ token: TOKEN }); return `${BASE}/api/lexicon/audio/${encodeURIComponent(filename)}?${q}`; }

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

export async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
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
      formatApiError(data?.detail) ||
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

// 画面文字提取类型在 visionOcrTypes.ts（红线 11：api.ts 有行数预算）。
export type { LocalVisionOcrSegment, LocalVisionOcrResponse } from './visionOcrTypes';
import type { LocalVisionOcrResponse } from './visionOcrTypes';

export const api = {
  // 风格记忆库与个人词库的方法整块在各自的 `lib/*Api.ts`（红线 11：本文件顶在预算上）。
  ...styleMemoryApi(req),
  ...lexiconApi(req), ...exportPresetsApi(req), ...exportControlApi(req), ...mediaCoverApi(req),
  ...ttsApi(req),
  ...aiApi(req),
  ...cuesApi(req),
  ...opsApi(req),
  ...settingsApi(req),

  health: () => req<{ ok: boolean; version: string }>('/api/health'),

  config: () =>
    req<{
      version: string;
      device: string; total_ram_gb?: number;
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

  /**
   * 指定核对台监看画面放哪个文件（代理 / 原片 / 自选视频 / 封面图），只记指针。
   * `fit` 只对封面图有意义：切换 [适应 | 铺满] 时用同一份 path 再调一次即可。
   */
  attachProxy: (mediaId: string, path: string, fit?: 'contain' | 'cover') =>
    req<MediaInfo>(`/api/media/${mediaId}/proxy`, {
      method: 'POST',
      body: JSON.stringify(fit ? { path, fit } : { path }),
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
    req<{ id: string; media: MediaInfo; workspace?: WorkspaceRestoreReport; export_ui?: Record<string, any>; playhead?: number }>(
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


  /** 订阅任务进度。返回一个解绑函数。 */
  streamJob(id: string, onEvent: (ev: JobEvent) => void, onClose?: () => void) {
    const ws = new WebSocket(wsUrl(`/ws/jobs/${id}`));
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
        const parsed = formatApiError(data?.detail);
        if (parsed) detail = parsed;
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

  localVisionOcr: (body: LocalVisionOcrRequest, signal?: AbortSignal) =>
    req<LocalVisionOcrResponse>('/api/ai/local-vision/ocr', {
      method: 'POST',
      body: JSON.stringify(body),
      ...(signal ? { signal } : {}),
    }),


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
      /** 本片背景设定（可选，注入 {{BACKGROUND}}）。 */
      background?: string;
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
    if (opts.background?.trim()) q.set('background', opts.background.trim());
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

  /** 删除磁盘上的提案文件（「丢弃」用；只清界面不算丢弃） */
  deleteAiProposal: (kind: 'polish' | 'translate' = 'polish', lang = '') => {
    const q = new URLSearchParams({ kind });
    if (lang) q.set('lang', lang);
    return req<{ removed: boolean; path: string }>(`/api/ai/proposal?${q}`, { method: 'DELETE' });
  },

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

  /** 重置工程进度或彻底删除该工程在输出目录中的派生文件（绝不删原媒体）。 */
  purgeProject: (body: {
    media_path?: string;
    mode: 'reset' | 'delete';
    delete_exports?: boolean;
  }) =>
    req<{
      ok: boolean;
      mode: 'reset' | 'delete';
      media_path: string;
      delete_exports: boolean;
      removed: number;
      freed: number;
      removed_by_group: Record<string, number>;
      removed_files: string[];
      errors: string[];
      affected_sessions: number;
    }>('/api/projects/purge', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
};

export { ApiError };
