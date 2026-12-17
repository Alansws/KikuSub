/**
 * 全工作流长任务 → Dock 双胶囊的统一选择器（纯 TypeScript，零 Svelte 依赖）。
 *
 * 为什么单独成模块：`store.svelte.ts` 有行数预算（红线 11），而「此刻 Dock 该显示
 * 哪个任务、百分比/ETA 从哪里来、结束后弹什么通知」完全是纯数据映射。抽出来之后：
 * - `DockProgressSync.svelte` 只负责把选中的快照画成 PNG 并推给主进程；
 * - 优先级与后台 ETA 透传（`app.job.eta_s` 优先于 `workspaceSync.activeJob`）
 *   可以用 `node --test` 直接钉死，不需要起浏览器。
 */

export type DockSource =
  | 'export'
  | 'transcribe'
  | 'dual'
  | 'proxy'
  | 'ai-polish'
  | 'ai-translate'
  | 'download'
  | 'script-align'
  | 'compare'
  | 'local-batch'
  | 'external';

export type DockTerminalStatus = 'done' | 'error' | 'cancelled';

export interface DockTaskSnapshot {
  source: DockSource;
  id: string;
  percentFloat: number;
  etaS: number | null;
  paused: boolean;
  stage?: string;
  silentFinish?: boolean;
}

export interface DockExporterInput {
  running: boolean;
  paused?: boolean;
  progress?: number;
  stage?: string;
  run?: { percentFloat?: number; etaS?: number | null };
  telemetry?: { percentFloat?: number; paused?: boolean };
}

export interface DockJobInput {
  id: string;
  kind: string;
  status: string;
  percent: number;
  progress_pct?: number;
  eta_s?: number | null;
  stage?: string;
  paused?: boolean;
  silent_finish?: boolean;
}

export interface DockAiInput {
  generating: boolean;
  kind?: string;
  progress: number;
  progressPct?: number;
  etaS?: number | null;
  stage?: string;
  jobId?: string;
}

export interface DockScriptAlignInput {
  running: boolean;
  percent: number;
  percentFloat?: number;
  etaS?: number | null;
  stage?: string;
  jobId?: string;
}

export interface DockSecondOpinionInput {
  status: string;
  ratio?: number;
  etaS?: number | null;
  stage?: string;
  jobId?: string;
}

export interface DockDownloadInput {
  key: string;
  label?: string;
  percent: number;
  etaS?: number | null;
  stage?: string;
  status: string;
}

export interface DockActiveTelemetryInput {
  id: string;
  kind?: string;
  status: string;
  percent: number;
  eta_s?: number | null;
  stage?: string;
  silent_finish?: boolean;
}

export interface DockTaskInputs {
  exporter: DockExporterInput;
  job: DockJobInput | null;
  ai: DockAiInput;
  scriptAlign: DockScriptAlignInput;
  secondOpinion: DockSecondOpinionInput;
  download: DockDownloadInput | null;
  activeLocalBatch: DockActiveTelemetryInput | null;
  activeJob: DockActiveTelemetryInput | null;
}

export interface DockCompletionContext {
  error?: string;
  body?: string;
  name?: string;
  /** 外部 CLI 任务的实际 kind（用于把通知标题说得更具体，如「转写完成」）。 */
  kind?: string;
}

export interface DockJobProgressEvent {
  percent?: number;
  job_percent?: number;
  ratio?: number;
  stage?: string;
  progress_pct?: number;
  eta_s?: number;
  job?: { eta_s?: number | null } | null;
}

/**
 * 把一条 WS `progress` 帧合并进 `app.job`（store 接线用）。
 *
 * 抽到纯模块而不是留在 `store.svelte.ts`：那个文件贴着行数预算（红线 11），
 * 字段优先级（事件顶层 → 事件 job → 旧值）也可以在这里直接单测。
 */
export function applyJobProgress<T extends DockJobInput>(job: T, ev: DockJobProgressEvent): T {
  return {
    ...job,
    percent: ev.job_percent ?? Math.round((ev.ratio ?? 0) * 100),
    progress_pct: ev.progress_pct ?? ev.percent ?? job.progress_pct,
    eta_s: ev.eta_s ?? ev.job?.eta_s ?? job.eta_s ?? null,
    stage: ev.stage || job.stage,
  } as T;
}

export interface DockCompletionCopy {
  title: string;
  body: string;
}

const SOURCE_NOUN: Record<DockSource, string> = {
  export: '成片导出',
  transcribe: '转写',
  dual: '双引擎转写',
  proxy: '代理压制',
  'ai-polish': 'AI 润色',
  'ai-translate': 'AI 翻译',
  download: '模型下载',
  'script-align': '台本对齐',
  compare: '双引擎复核',
  'local-batch': '本地批处理',
  external: '后台任务',
};

const ACTIVE_JOB_STATUSES = new Set(['queued', 'running', 'paused', 'cancelling']);
const ACTIVE_BATCH_STATUSES = new Set(['running', 'cancelling']);

function finiteNumber(value: unknown, fallback: number): number {
  const num = Number(value);
  return Number.isFinite(num) ? num : fallback;
}

function clampPercent(value: unknown): number {
  return Math.min(100, Math.max(0, finiteNumber(value, 0)));
}

function normalizeEta(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const num = Number(value);
  return Number.isFinite(num) && num >= 0 ? num : null;
}

/** `app.job.kind` → Dock 来源；未知的 GUI 任务按转写处理（最接近的通用文案）。 */
export function dockSourceForJobKind(kind: string): DockSource {
  switch (kind) {
    case 'export':
      return 'export';
    case 'proxy':
      return 'proxy';
    case 'dual':
      return 'dual';
    case 'script-align':
      return 'script-align';
    case 'compare':
      return 'compare';
    default:
      return 'transcribe';
  }
}

/** 外部任务 kind → 通知文案用的来源（认不出的保持 `external`）。 */
function dockSourceForExternalKind(kind: string): DockSource {
  switch (kind) {
    case 'export':
    case 'transcribe':
    case 'dual':
    case 'proxy':
    case 'compare':
    case 'script-align':
      return kind;
    default:
      return 'external';
  }
}

/**
 * 按确定性优先级选出当前应展示在 Dock 上的任务；没有任何活跃任务时返回 `null`。
 *
 * 1. 成片导出（`exporter.running`）
 * 2. `app.job`（转写 / 双引擎 / 压制代理 / 台本对齐 / 复核），ETA 优先取事件回写的
 *    `job.eta_s`，其次才回退到轮询的 `activeJob.eta_s`（窗口在后台时轮询会暂停）
 * 3. AI 润色 / AI 翻译
 * 4. 台本强制对齐
 * 5. 双引擎复核
 * 6. 模型 / 资产下载
 * 7. 本地模型批处理（`activeLocalBatch`）
 * 8. 外部 CLI 任务兜底（`activeJob`）
 */
export function selectActiveDockTask(inputs: DockTaskInputs): DockTaskSnapshot | null {
  const { exporter, job, ai, scriptAlign, secondOpinion, download, activeLocalBatch, activeJob } =
    inputs;

  // 1. 成片导出
  if (exporter.running) {
    return {
      source: 'export',
      id: 'export',
      percentFloat: clampPercent(exporter.run?.percentFloat ?? exporter.telemetry?.percentFloat ?? exporter.progress),
      etaS: normalizeEta(exporter.run?.etaS),
      paused: Boolean(exporter.paused ?? exporter.telemetry?.paused ?? false),
      stage: exporter.stage || '',
    };
  }

  // 2. app.job（GUI 转写 / 双引擎 / 代理 / 台本对齐 / 复核）
  if (job && ACTIVE_JOB_STATUSES.has(job.status)) {
    const source = dockSourceForJobKind(job.kind);
    const live = activeJob && activeJob.id === job.id ? activeJob : null;
    if (source === 'script-align' && scriptAlign.running) {
      // 台本对齐的进度/ETA 由 `scriptAlign` 状态机从 WS progress 帧实时更新，
      // `app.job` 只有 start/done 快照（没有 progress_pct/eta_s），这里以它为准。
      const pct = finiteNumber(scriptAlign.percentFloat, 0);
      return {
        source,
        id: job.id,
        percentFloat: clampPercent(pct > 0 ? pct : scriptAlign.percent),
        etaS: normalizeEta(scriptAlign.etaS ?? live?.eta_s ?? job.eta_s),
        paused: false,
        stage: scriptAlign.stage || job.stage || live?.stage || '',
      };
    }
    const eta = job.eta_s !== null && job.eta_s !== undefined ? job.eta_s : live?.eta_s;
    return {
      source,
      id: job.id,
      percentFloat: clampPercent(job.progress_pct ?? job.percent),
      etaS: normalizeEta(eta),
      paused: job.status === 'paused' || Boolean(job.paused),
      stage: job.stage || live?.stage || '',
      silentFinish: Boolean(job.silent_finish ?? live?.silent_finish),
    };
  }

  // 3. AI 润色 / AI 翻译
  if (ai.generating) {
    const source: DockSource = ai.kind === 'translate' ? 'ai-translate' : 'ai-polish';
    const pct = finiteNumber(ai.progressPct, 0);
    return {
      source,
      id: source,
      percentFloat: clampPercent(pct > 0 ? pct : ai.progress),
      etaS: normalizeEta(ai.etaS),
      paused: false,
      stage: ai.stage || '',
    };
  }

  // 4. 已有台本强制对齐
  if (scriptAlign.running) {
    const pct = finiteNumber(scriptAlign.percentFloat, 0);
    return {
      source: 'script-align',
      id: 'script-align',
      percentFloat: clampPercent(pct > 0 ? pct : scriptAlign.percent),
      etaS: normalizeEta(scriptAlign.etaS),
      paused: false,
      stage: scriptAlign.stage || '',
    };
  }

  // 5. 双引擎复核
  if (secondOpinion.status === 'running') {
    return {
      source: 'compare',
      id: 'compare',
      percentFloat: clampPercent(finiteNumber(secondOpinion.ratio, 0) * 100),
      etaS: normalizeEta(secondOpinion.etaS),
      paused: false,
      stage: secondOpinion.stage || '',
      silentFinish: true,
    };
  }

  // 6. 模型 / 资产下载
  if (download && download.status === 'running') {
    return {
      source: 'download',
      id: `download:${download.key}`,
      percentFloat: clampPercent(download.percent),
      etaS: normalizeEta(download.etaS),
      paused: false,
      stage: download.stage || '',
    };
  }

  // 7. 本地模型批处理
  if (activeLocalBatch && ACTIVE_BATCH_STATUSES.has(activeLocalBatch.status)) {
    return {
      source: 'local-batch',
      id: activeLocalBatch.id || 'local-batch',
      percentFloat: clampPercent(activeLocalBatch.percent),
      etaS: normalizeEta(activeLocalBatch.eta_s),
      paused: false,
      stage: activeLocalBatch.stage || '',
    };
  }

  // 8. 外部 CLI 任务兜底（排除已经结束的同一个 GUI 任务，避免轮询滞后导致重复显示）
  if (activeJob && activeJob.id !== job?.id && ACTIVE_JOB_STATUSES.has(activeJob.status)) {
    return {
      source: 'external',
      id: activeJob.id || 'external',
      percentFloat: clampPercent(activeJob.percent),
      etaS: normalizeEta(activeJob.eta_s),
      paused: activeJob.status === 'paused',
      stage: activeJob.stage || '',
      silentFinish: Boolean(activeJob.silent_finish),
    };
  }

  return null;
}

/** 任务终态 → 系统通知文案（标题按来源区分；错误/取消也有清晰前缀）。 */
export function dockCompletionMessage(
  source: DockSource,
  status: DockTerminalStatus,
  context: DockCompletionContext = {},
): DockCompletionCopy {
  const resolved =
    source === 'external' && context.kind ? dockSourceForExternalKind(context.kind) : source;
  const noun = SOURCE_NOUN[resolved] || SOURCE_NOUN.external;
  const title =
    status === 'done' ? `${noun}完成` : status === 'error' ? `${noun}失败` : `${noun}已取消`;
  const body =
    status === 'error'
      ? context.error || context.body || ''
      : status === 'done'
        ? context.body || context.name || ''
        : '';
  return { title, body };
}
