/**
 * Layer 3 · 转写、代理压制、调参与预设、报告（Package 2A）。
 */

import { api, logEvent, type JobSnapshot } from './api';
import { qaAction, refreshCues } from './cuesStore.svelte';
import { watchJob } from './jobWatcher.svelte';
import { refreshQa } from './qaStore.svelte';
import {
  app,
  engineEnabled,
  jumpToCue,
  scheduleDraftSave,
  seekTo,
  setView,
  toast,
  tuning,
} from './state/kernel.svelte';
import { vocalSeparationFields } from './transcribeDefaults';
import { optimisticTranscribeJob, rangeDoneText } from './transcribeJob';
import { dualSelectionError, type TranscribeOptions } from './transcribeOptions';
import { loadTranslations } from './translations.svelte';
import { changedParamValues, mergeParamValues, readSavedTuning } from './tuning';
import { vocalSeparation } from './vocalSeparation.svelte';

const TUNING_KEY = 'kikusub.tuning.v2';

export async function refreshMedia() {
  if (!app.media) return;
  try {
    app.media = await api.getMedia(app.media.id);
  } catch {
    /* 媒体被移走时忽略 */
  }
}

async function onTranscribeOrProxyDone(job: JobSnapshot, kind: 'transcribe' | 'proxy') {
  if (kind === 'proxy') {
    await refreshMedia();
    toast('480p 监看代理已就绪，画面已切换');
    return;
  }

  const meta = app.jobMeta;
  app.lastSavedPath = String(job.result?.out_path ?? '') || app.lastSavedPath;
  if (job.result?.alt_review) {
    const { refreshAltReview } = await import('./dualReview.svelte');
    await refreshAltReview();
    const engineLabel =
      app.config?.engines.find((e) => e.key === String(job.result?.alt_engine ?? ''))?.label ??
      String(job.result?.alt_engine ?? '第二引擎');
    toast(
      `已放进双引擎复核（${engineLabel} · ${Number(job.result?.alt_count ?? 0)} 条），核对台未改动`,
    );
    return;
  }
  await refreshCues();
  await refreshQa();
  await loadTranslations();
  scheduleDraftSave(0);

  if (job.result?.dual) {
    const { refreshAltReview: refreshAlt } = await import('./dualReview.svelte');
    await refreshAlt();
    app.report = await api.getReport(job.id).catch(() => null);
    toast(String(job.result?.summary || '双引擎完成'));
    return;
  }

  if (meta?.scope === 'range') {
    const added = Number(job.result?.added ?? 0);
    const removed = Number(job.result?.removed ?? 0);
    const total = app.cues.length;
    const target = Number(job.result?.target_index ?? -1);
    if (Number.isInteger(target) && target >= 0 && target < app.cues.length) {
      jumpToCue(target);
    } else {
      seekTo(Math.max(0, meta.start), { play: false });
    }
    if (meta.apply !== 'replace_range') {
      try {
        app.report = await api.getReport(job.id);
      } catch {
        /* 报告不是关键路径 */
      }
    }
    const fillId = app.qaFillId;
    if (fillId) {
      app.qaFillId = '';
      await qaAction({ id: fillId, action: 'mark', status: 'done', resolution: 'filled' });
    }
    toast(
      rangeDoneText({
        origin: meta.origin,
        added,
        removed,
        total,
        saved: Boolean(app.lastSavedPath),
      }),
    );
    if (meta.origin === 'transcribe') setView('review');
    return;
  }

  try {
    app.report = await api.getReport(job.id);
  } catch {
    app.report = null;
  }
  const cues = app.cues.length;
  toast(`转写完成：${cues} 条字幕${app.lastSavedPath ? '，已自动保存到导出文件夹' : ''}`);
  if (cues > 0) setView('review');
}

export async function startProxyJob(mediaId?: string, notify = true) {
  const id = mediaId || app.media?.id || '';
  if (!id) {
    if (notify) toast('请先导入媒体', 'warn');
    return false;
  }
  if (!mediaId && app.media?.monitor_kind === 'proxy') {
    if (notify) toast('当前媒体已经有代理，无需再压', 'warn');
    return false;
  }
  if (!mediaId && app.media && !app.media.has_video) {
    if (notify) toast('纯音频不需要压制代理：画面可以用封面图', 'warn');
    return false;
  }
  if (app.job && (app.job.status === 'running' || app.job.status === 'queued')) {
    if (notify) toast('已有任务在运行，等它结束或先打断', 'warn');
    return false;
  }
  try {
    const job = await api.createProxyJob(id);
    if (notify) toast('正在后台压制 480p 监看代理…');
    watchJob(job, 'proxy', { onDone: (j) => onTranscribeOrProxyDone(j, 'proxy') });
    return true;
  } catch (err) {
    if (notify) toast(`压制代理失败：${(err as Error).message}`, 'error');
    return false;
  }
}

export async function startTranscribe(
  opts: TranscribeOptions,
  parseTime: (s: string) => number | null,
) {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  if (!engineEnabled(opts.engine)) {
    toast('这个引擎已停用：到「设置 → 引擎与模型」里重新启用', 'warn');
    return;
  }
  const dualEngine = String(opts.dualEngine || '').trim();
  const dualError = dualSelectionError(opts.engine, dualEngine, engineEnabled);
  if (dualError) {
    toast(dualError, 'warn');
    return;
  }
  const start = parseTime(opts.startText);
  const end = parseTime(opts.endText);
  if (start !== null && end !== null && end <= start) {
    toast('结束时间必须大于起始时间', 'warn');
    return;
  }
  const duration = app.media.duration || 0;
  const coversFull = (start === null || start <= 0.001) && (end === null || end >= duration - 0.5);
  const isRange = !coversFull;
  const apply = opts.apply ?? (isRange ? 'replace_range' : 'replace');

  app.jobKind = 'transcribe';
  app.jobMeta = {
    scope: isRange ? 'range' : 'full',
    apply,
    origin: 'transcribe',
    start: start ?? 0,
    end: end ?? app.media.duration,
    label: isRange ? `${start ?? 0}s – ${end ?? '片尾'}` : '整片',
  };
  app.job = optimisticTranscribeJob('正在启动内核…');
  logEvent('info', 'transcribe-start', `${opts.engine} | ${isRange ? 'range' : 'full'} | ${apply}`, {
    start,
    end,
    output_format: opts.outputFormat,
    absolute_timeline: opts.absoluteTimeline,
    params: { ...(tuning.values[opts.engine] ?? {}) },
  });

  try {
    const job = await api.createTranscribeJob({
      ...vocalSeparationFields(vocalSeparation),
      media_id: app.media.id,
      kind: dualEngine ? 'dual' : 'transcribe',
      engine: opts.engine,
      secondary_engine: dualEngine || undefined,
      secondary_params: dualEngine ? (tuning.values[dualEngine] ?? {}) : undefined,
      output_format: opts.outputFormat,
      start,
      end,
      keep_absolute_timeline: opts.absoluteTimeline,
      apply,
      alt_review: !dualEngine && Boolean(opts.altReview),
      params: tuning.values[opts.engine] ?? {},
    });
    watchJob(job, 'transcribe', { onDone: (j) => onTranscribeOrProxyDone(j, 'transcribe') });
  } catch (err) {
    app.job = null;
    app.jobMeta = null;
    toast((err as Error).message, 'error');
  }
}

export async function transcribeRange(args: {
  start: number;
  end: number;
  engine: string;
  label?: string;
  padStart?: number;
  padEnd?: number;
  clampStart?: number;
  clampEnd?: number;
  apply?: 'replace_range' | 'append';
}) {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  const duration = app.media.duration || 0;
  const startFloor = Math.max(0, Number(args.clampStart ?? 0));
  const endCeil = args.clampEnd != null ? Number(args.clampEnd) : (duration || args.end);
  const start = Math.max(startFloor, args.start - (args.padStart ?? 0.12));
  const end = Math.min(endCeil, args.end + (args.padEnd ?? 0.25));
  if (end - start < 0.2) {
    toast('选区太短，至少需要 0.2 秒', 'warn');
    return;
  }
  if (!engineEnabled(args.engine)) {
    toast('这个引擎已停用：到「设置 → 引擎与模型」里重新启用', 'warn');
    return;
  }
  const apply = args.apply ?? 'replace_range';
  app.jobKind = 'transcribe';
  app.jobMeta = {
    scope: 'range',
    apply,
    origin: 'review',
    start,
    end,
    label: args.label ?? `${start.toFixed(2)}s – ${end.toFixed(2)}s`,
  };
  app.job = optimisticTranscribeJob('正在识别选区…');
  logEvent('info', 'transcribe-range', `${args.engine} | ${start.toFixed(2)}-${end.toFixed(2)} | ${apply}`, {
    label: args.label,
    params: { ...(tuning.values[args.engine] ?? {}) },
  });

  try {
    const job = await api.createTranscribeJob({
      ...vocalSeparationFields(vocalSeparation),
      media_id: app.media.id,
      engine: args.engine,
      start,
      end,
      keep_absolute_timeline: true,
      apply,
      params: tuning.values[args.engine] ?? {},
    });
    watchJob(job, 'transcribe', { onDone: (j) => onTranscribeOrProxyDone(j, 'transcribe') });
  } catch (err) {
    app.job = null;
    app.jobMeta = null;
    toast((err as Error).message, 'error');
  }
}

export async function loadReport(opts: { silent?: boolean } = {}) {
  try {
    app.report = await api.getReport();
  } catch (err) {
    if (!opts.silent) toast((err as Error).message, 'warn');
  }
}

export async function loadTuning() {
  tuning.loading = true;
  try {
    const schema = await api.getParams();
    tuning.schema = schema.engines;
    tuning.values = mergeParamValues(schema.engines, readSavedTuning(TUNING_KEY));
    await refreshPresets();
  } catch (err) {
    toast(`加载参数失败：${(err as Error).message}`, 'error');
  } finally {
    tuning.loading = false;
  }
}

export function setParam(engine: string, key: string, value: number | boolean | string) {
  if (!tuning.values[engine]) tuning.values[engine] = {};
  tuning.values[engine][key] = value;
  tuning.activePreset = tuning.activePresetEngine = '';
  persistTuning();
}

export function resetParams(engine: string) {
  const entry = tuning.schema?.find((e) => e.key === engine);
  if (!entry) return;
  tuning.values[engine] = { ...entry.defaults };
  tuning.activePreset = tuning.activePresetEngine = '';
  persistTuning();
}

function persistTuning() {
  try {
    localStorage.setItem(
      TUNING_KEY,
      JSON.stringify(changedParamValues(tuning.values, tuning.schema ?? [])),
    );
  } catch {
    /* 隐私模式下写不了，忽略 */
  }
}

export async function refreshPresets(engine?: string) {
  try {
    const data = await api.listPresets(engine);
    tuning.presets = data.items;
    if (data.load_error) toast(`预设文件读取异常：${data.load_error}`, 'warn');
  } catch {
    tuning.presets = [];
  }
}

export async function applyPreset(name: string, engine: string): Promise<boolean> {
  if (!name || !engine) return false;
  try {
    const preset = await api.getPreset(name, engine);
    if (preset.engine !== engine) throw new Error(`预设「${name}」不属于当前引擎`);
    tuning.values[engine] = { ...preset.values };
    tuning.activePreset = tuning.activePresetEngine = name;
    persistTuning();
    toast(`已载入预设「${name}」`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function savePresetAs(name: string, engine: string) {
  const trimmed = name.trim();
  if (!trimmed) {
    toast('请先填写预设名称', 'warn');
    return;
  }
  try {
    const values = tuning.values[engine] || {};
    await api.savePreset(trimmed, engine, values);
    tuning.activePreset = trimmed;
    tuning.activePresetEngine = engine;
    await refreshPresets();
    toast(`已保存预设「${trimmed}」`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function deletePreset(name: string) {
  if (!name) return;
  try {
    await api.deletePreset(name);
    if (tuning.activePreset === name) tuning.activePreset = tuning.activePresetEngine = '';
    await refreshPresets();
    toast(`已删除预设「${name}」`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}
