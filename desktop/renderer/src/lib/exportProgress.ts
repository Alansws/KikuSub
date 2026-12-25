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

/**
 * HandBrake 级遥测（2026-12-13 E1）。
 *
 * 与 `run` 分开是有意的：`run` 的形状被 11 条既有单测和 store 的 `Object.assign`
 * 钉死，扩展它会破坏 `deepEqual` 断言。这里整块是**新字段**，store 不用改一行
 * （`Object.assign` 会把 `telemetry` 一起写进 `exporter`），组件经
 * `telemetryOf(exporter)` 读默认值。
 */
export interface ExportTelemetry {
  /** 0–100 浮点（2 位小数）：界面显示 90.9%，悬停气泡显示 90.97%。 */
  percentFloat: number;
  /** 实时编码帧率（ffmpeg 报的瞬时值）。 */
  fps: number;
  /** 平均帧率 = 已编帧数 / 有效耗时（已扣暂停）。 */
  avgFps: number;
  /** 实时倍速（`4.78x` → 4.78）。 */
  speedX: number;
  /** 已写入字节数。 */
  writtenBytes: number;
  bitrateKbps: number;
  /** 已编秒数 / 已耗时 / 目标总时长。 */
  outS: number;
  elapsedS: number;
  totalS: number;
  /** 正在写的输出文件名（任务条行 1 的「任务名」）。 */
  targetName: string;
  phaseIndex: number;
  phaseTotal: number;
  phaseLabel: string;
  paused: boolean;
}

export interface ExportProgressFields {
  /** 0–100，单调不减（调用方负责与旧值取 max）。 */
  percent: number;
  stage: string;
  outS: number;
  speed: string;
  run: ExportRunInfo;
  /** E1 遥测；旧调用方不传时由 `telemetryOf` 给默认值。 */
  telemetry?: ExportTelemetry;
}

export interface ExportProgressEvent {
  type?: string;
  ratio?: number;
  percent?: number;
  job_percent?: number;
  stage?: string;
  out_s?: number;
  total_s?: number;
  speed?: string;
  eta_s?: number;
  avg_speed?: number;
  batch_index?: number;
  batch_total?: number;
  current_label?: string;
  // E1：FFmpeg 原生读数（后端 `core/export_progress.py` 透传）
  progress_pct?: number;
  fps?: number;
  avg_fps?: number;
  speed_x?: number;
  total_size?: number;
  bitrate_kbps?: number;
  frame?: number;
  elapsed_s?: number;
  target_name?: string;
  phase_index?: number;
  phase_total?: number;
  phase_label?: string;
  paused?: boolean;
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
  const telemetry = applyTelemetry(previous.telemetry, ev, percent);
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
    telemetry,
  };
}

const EMPTY_TELEMETRY: ExportTelemetry = {
  percentFloat: 0,
  fps: 0,
  avgFps: 0,
  speedX: 0,
  writtenBytes: 0,
  bitrateKbps: 0,
  outS: 0,
  elapsedS: 0,
  totalS: 0,
  targetName: '',
  phaseIndex: 0,
  phaseTotal: 0,
  phaseLabel: '',
  paused: false,
};

/** 返回一份全新的归零遥测快照（新建导出 / 重置面板 / 内核断开时清空上一轮读数）。 */
export function emptyTelemetry(): ExportTelemetry {
  return { ...EMPTY_TELEMETRY };
}

/**
 * 把 `exporter` 上的遥测读成确定形状（store 不用为它加字段）。
 *
 * 入参是 `unknown`：`exporter` 的类型来自它的字面量初始化，里面没有 `telemetry`
 * （那是 `applyProgressEvent` 运行时补上的键）。用宽类型读，避免「弱类型」误报，
 * 也让这个函数对任何状态对象都能安全调用。
 */
export function telemetryOf(state: unknown): ExportTelemetry {
  const telemetry = (state as { telemetry?: ExportTelemetry } | null | undefined)?.telemetry;
  return telemetry ?? EMPTY_TELEMETRY;
}

function positive(value: unknown): number {
  const num = Number(value);
  return Number.isFinite(num) && num > 0 ? num : 0;
}

/**
 * 一条事件 → 新遥测。缺省字段保留上一次的值（FFmpeg 不是每一行都吐全部键），
 * 百分比取单调不减的浮点值，避免界面回退。
 */
export function applyTelemetry(
  previous: ExportTelemetry | undefined,
  ev: ExportProgressEvent,
  percent: number,
): ExportTelemetry {
  const prev = previous ?? EMPTY_TELEMETRY;
  const pct = Number(ev.progress_pct);
  const percentFloat = Math.max(
    prev.percentFloat,
    Number.isFinite(pct) && pct > 0 ? Math.min(100, pct) : percent,
  );
  const outS = typeof ev.out_s === 'number' ? ev.out_s : prev.outS;
  const target = String(ev.target_name || '').trim();
  return {
    percentFloat,
    fps: positive(ev.fps) || prev.fps,
    avgFps: positive(ev.avg_fps) || prev.avgFps,
    speedX: positive(ev.speed_x) || prev.speedX,
    writtenBytes: positive(ev.total_size) || prev.writtenBytes,
    bitrateKbps: positive(ev.bitrate_kbps) || prev.bitrateKbps,
    outS,
    elapsedS: positive(ev.elapsed_s) || prev.elapsedS,
    totalS: positive(ev.total_s) || prev.totalS,
    targetName: target || prev.targetName,
    phaseIndex: positive(ev.phase_index) || prev.phaseIndex,
    phaseTotal: positive(ev.phase_total) || prev.phaseTotal,
    phaseLabel: String(ev.phase_label || prev.phaseLabel || ''),
    paused: typeof ev.paused === 'boolean' ? ev.paused : prev.paused,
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
  /** done 时整块替换的遥测（浮点百分比同步到 100）。 */
  telemetry?: ExportTelemetry;
  /** done 时整块替换的 ETA 读数。 */
  run?: ExportRunInfo;
}

export function terminalPatch(
  ev: ExportProgressEvent & { message?: string; job?: { result?: unknown } },
  previous?: { telemetry?: ExportTelemetry; run?: ExportRunInfo },
): ExportTerminalPatch | null {
  if (ev.type === 'done') {
    // 只置 `progress: 100` 是不够的：界面与 Dock 徽标读的是 `telemetry.percentFloat`
    // 与 `run.etaS`，两者不刷新就会永远停在「98.1% / 0:00」。
    return {
      running: false,
      progress: 100,
      error: '',
      result: ev.job?.result ?? null,
      telemetry: { ...(previous?.telemetry ?? EMPTY_TELEMETRY), percentFloat: 100, paused: false },
      run: { ...(previous?.run ?? { etaS: 0, batchIndex: 0, batchTotal: 0, batchLabel: '' }), etaS: 0 },
    };
  }
  if (ev.type === 'error') return { running: false, error: ev.message || '导出失败' };
  if (ev.type === 'cancelled') return { running: false, error: '', stage: '已取消' };
  return null;
}
