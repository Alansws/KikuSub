/**
 * 导出进度事件的归一化（纯函数，从 `store.svelte.ts` 抽出）。
 *
 * 那个文件有行数预算（只许变短），而「一条 job 事件该更新哪些字段」完全是
 * 数据映射、与 runes 无关。抽出来之后：
 *   - store 只保留 `exporter.xxx = next.xxx` 的接线；
 *   - 这里可以用 `node --test` 直接覆盖「ETA 缺失」「单文件 vs 拆章」等分支。
 *
 * 后端在 `on_progress` 的 `extras` 里透传 `eta_s` / `avg_speed` /
 * `batch_index` / `batch_total` / `current_label`（见 `core/video_export.py`
 * 的 `_progress_reader` 与 `run_export_batch`），这里只做防御性读取。
 */

/** 进度卡的附加读数（与 `exporter.run` 同形，整块替换保持响应式）。 */
export interface ExportRunInfo {
  /** 剩余秒数；后端没给或给负数时为 null。 */
  etaS: number | null;
  /** 拆章导出：当前第几章（1 基）；单文件为 0。 */
  batchIndex: number;
  batchTotal: number;
  batchLabel: string;
}

export interface ExportProgressFields {
  /** 0–100，单调不减（调用方负责与旧值取 max）。 */
  percent: number;
  stage: string;
  outS: number;
  speed: string;
  run: ExportRunInfo;
}

export interface ExportProgressEvent {
  type?: string;
  ratio?: number;
  percent?: number;
  job_percent?: number;
  stage?: string;
  out_s?: number;
  speed?: string;
  eta_s?: number;
  avg_speed?: number;
  batch_index?: number;
  batch_total?: number;
  current_label?: string;
}

/** 事件的百分比：优先 `job_percent`，其次 `percent`，最后用 `ratio` 折算。 */
export function progressPercent(ev: ExportProgressEvent): number {
  const raw =
    ev.job_percent ?? ev.percent ?? Math.round((ev.ratio ?? 0) * 100);
  const value = Number(raw);
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

/**
 * 一条进度事件 → 该写回 `exporter` 的字段。
 *
 * `previous` 用来做两件事：百分比单调不减（ffmpeg 偶尔会回退一行）、以及
 * 拆章事件之间保留上一章的名字（后端只在带 `batch_index` 时给 `current_label`）。
 */
export function applyProgressEvent(
  previous: ExportProgressFields,
  ev: ExportProgressEvent,
): ExportProgressFields {
  const percent = Math.max(previous.percent, progressPercent(ev));
  const hasBatch = typeof ev.batch_index === 'number' && ev.batch_index > 0;
  const eta = Number(ev.eta_s);
  const prev = previous.run;
  return {
    percent,
    stage: ev.stage ? String(ev.stage) : previous.stage,
    outS: typeof ev.out_s === 'number' ? ev.out_s : previous.outS,
    speed: ev.speed ? String(ev.speed) : previous.speed,
    // 整块换新对象：`$state` 的深层代理对「改单个字段」与「换对象」行为不同，
    // 统一换对象最省心，也避免拆章事件之间残留上一章的标签。
    run: {
      etaS: Number.isFinite(eta) && eta >= 0 ? eta : null,
      batchIndex: hasBatch ? Number(ev.batch_index) : prev.batchIndex,
      batchTotal: hasBatch
        ? typeof ev.batch_total === 'number'
          ? ev.batch_total
          : prev.batchTotal
        : prev.batchTotal,
      batchLabel: hasBatch ? String(ev.current_label || '') : prev.batchLabel,
    },
  };
}

/** 进度卡的 ETA 文案；未知时返回空串（调用方据此不渲染那一段）。 */
export function etaLabel(etaS: number | null): string {
  if (etaS === null || !Number.isFinite(etaS) || etaS <= 0) return '';
  const total = Math.round(etaS);
  const m = Math.floor(total / 60);
  const s = total % 60;
  if (m >= 60) {
    const h = Math.floor(m / 60);
    return `预计还剩 ${h} 小时 ${m % 60} 分`;
  }
  if (m > 0) return `预计还剩 ${m} 分 ${String(s).padStart(2, '0')} 秒`;
  return `预计还剩 ${s} 秒`;
}

/** 拆章进度文案；单文件返回空串。 */
export function batchLabel(index: number, total: number, label = ''): string {
  if (!(total > 1) || !(index > 0)) return '';
  const head = `第 ${index} / ${total} 章`;
  return label ? `${head} · ${label}` : head;
}

/** 该事件是否意味着导出进入终态（done / error / cancelled）。 */
export function isTerminalEvent(ev: ExportProgressEvent): boolean {
  return ev.type === 'done' || ev.type === 'error' || ev.type === 'cancelled';
}

/** 终态收尾：`done` / `error` / `cancelled` 各自该把 exporter 改成什么样。 */
export interface ExportTerminalPatch {
  running: boolean;
  error?: string;
  stage?: string;
  /** done 时置 100。 */
  progress?: number;
  /** done 时写入的结果对象。 */
  result?: unknown;
}

export function terminalPatch(
  ev: ExportProgressEvent & { message?: string; job?: { result?: unknown } },
): ExportTerminalPatch | null {
  if (ev.type === 'done') {
    return { running: false, progress: 100, error: '', result: ev.job?.result ?? null };
  }
  if (ev.type === 'error') return { running: false, error: ev.message || '导出失败' };
  if (ev.type === 'cancelled') return { running: false, error: '', stage: '已取消' };
  return null;
}
