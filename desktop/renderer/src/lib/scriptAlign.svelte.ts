/**
 * 「已有台本对齐」前端响应式状态（Phase 2）。
 *
 * 状态与动作独立成模块（不写进冻结文件 `store.svelte.ts` / `api.ts`）：
 * 1. 台本来源：文件路径（`.txt` / `.docx`）或粘贴文本 → `/api/script/parse` 规则清洗；
 * 2. 可编辑预览文本（`cleanedText`）允许人工微调后再提交；
 * 3. 对齐模型就绪状态复用现有 `qwen3_aligner` 资产（`settings.data.vad_assets`）与
 *    一键下载链路（`downloadVadAsset('qwen3_aligner')`）；
 * 4. 提交 `POST /api/script/align` 后订阅 `/ws/jobs/{id}`，进度同步进 `app.job`
 *    （底栏任务胶囊与全局取消入口照常可用），完成后刷新核对台、译文轨与质检队列并切回核对台。
 */
import { api } from './api';
import type { JobSnapshot } from './api';
import { handleBackgroundJobEvent } from './backgroundJobs.svelte';
import type { ScriptCleanPayload, ScriptParseResult } from './opsApi';
import { getActiveProjectId } from './projectApi';
import { registerProjectHydrateHook, registerProjectResetHook } from './state/kernel.svelte';
import {
  app,
  downloadVadAsset,
  loadCueHistory,
  loadSettings,
  loadTranslations,
  refreshCues,
  refreshQa,
  setView,
  settings,
  toast,
} from './store.svelte';

export const ALIGNER_ASSET_KEY = 'qwen3_aligner';

export interface ScriptAlignResultSummary {
  cue_count: number;
  unmatched: number;
  extra_speech: number;
  label?: string;
  elapsed?: number;
}

export const scriptAlign = $state({
  /** 当前导入的台本文件路径（粘贴模式为空串）。 */
  path: '',
  /** 粘贴的原始文本（用于切换清洗开关时重新清洗）。 */
  rawText: '',
  source: '' as '' | 'paste' | 'file',
  /** 清洗后的可编辑预览文本（提交时按行拆分）。 */
  cleanedText: '',
  lineCount: 0,
  stats: null as ScriptParseResult['stats'] | null,
  options: {
    strip_brackets: true,
    strip_sfx: true,
    strip_speakers: true,
    strip_separators: true,
  } as Required<ScriptCleanPayload>,
  preset: 'standard' as 'standard' | 'dlsite',
  engine: 'whisper',
  engineTouched: false,
  language: 'Japanese',
  reuseExistingCues: false,
  separateVocals: false,
  parsing: false,
  running: false,
  jobId: '',
  percent: 0,
  /** 浮点百分比（Dock 1 位小数用）与剩余秒数（未知为 null）。 */
  percentFloat: 0,
  etaS: null as number | null,
  stage: '',
  error: '',
  result: null as ScriptAlignResultSummary | null,
});

let unsubscribe: (() => void) | null = null;
let streamJobId = '';
let streamProjectId = '';

/** 当前对齐模型资产（`settings.data.vad_assets` 里 key=qwen3_aligner 的那一项）。 */
export function alignerAsset() {
  return settings.data?.vad_assets?.find((item) => item.key === ALIGNER_ASSET_KEY) ?? null;
}

/** 拉取最新模型资产状态（设置页 / 下载完成后由卡片刷新）。 */
export function refreshScriptAlignAsset(): void {
  void loadSettings(true);
}

/** 一键下载 Qwen3-ForcedAligner-0.6B（复用现有可选资产下载进度通道）。 */
export function downloadAlignerAsset(): Promise<void> {
  return downloadVadAsset(ALIGNER_ASSET_KEY);
}

function optionsPayload(): ScriptCleanPayload {
  return {
    strip_brackets: scriptAlign.options.strip_brackets,
    strip_sfx: scriptAlign.options.strip_sfx,
    strip_speakers: scriptAlign.options.strip_speakers,
    strip_separators: scriptAlign.options.strip_separators,
  };
}

async function parseSource(payload: { text?: string; path?: string }) {
  scriptAlign.parsing = true;
  scriptAlign.error = '';
  try {
    const data = await api.parseScript({ ...payload, options: optionsPayload() });
    scriptAlign.cleanedText = data.text;
    scriptAlign.lineCount = data.line_count;
    scriptAlign.stats = data.stats;
    scriptAlign.source = payload.path ? 'file' : 'paste';
    return data;
  } catch (err) {
    scriptAlign.error = (err as Error).message || '台本解析失败';
    toast(scriptAlign.error, 'error');
    return null;
  } finally {
    scriptAlign.parsing = false;
  }
}

/** 从本地 `.txt` / `.docx` 读取并规则清洗。 */
export async function loadScriptFromPath(path: string) {
  const trimmed = String(path || '').trim();
  if (!trimmed) return null;
  scriptAlign.path = trimmed;
  scriptAlign.rawText = '';
  return parseSource({ path: trimmed });
}

/** 从粘贴文本规则清洗。 */
export async function loadScriptFromText(text: string) {
  const raw = String(text || '');
  if (!raw.trim()) {
    toast('请先粘贴台本内容', 'warn');
    return null;
  }
  scriptAlign.rawText = raw;
  scriptAlign.path = '';
  return parseSource({ text: raw });
}

/** 清洗开关变化后按原始来源重新清洗（覆盖预览框，手工编辑会被重算）。 */
export async function repreviewScript() {
  if (scriptAlign.source === 'file' && scriptAlign.path) {
    return parseSource({ path: scriptAlign.path });
  }
  if (scriptAlign.rawText.trim()) {
    return parseSource({ text: scriptAlign.rawText });
  }
  return null;
}

/** 清空台本与预览（保留规范 / 引擎等偏好）。 */
export function resetScriptAlign(): void {
  scriptAlign.path = '';
  scriptAlign.rawText = '';
  scriptAlign.source = '';
  scriptAlign.cleanedText = '';
  scriptAlign.lineCount = 0;
  scriptAlign.stats = null;
  scriptAlign.error = '';
  scriptAlign.result = null;
  scriptAlign.percent = 0;
  scriptAlign.percentFloat = 0;
  scriptAlign.etaS = null;
  scriptAlign.stage = '';
}

registerProjectResetHook(() => {
  resetScriptAlign();
  scriptAlign.running = false;
  scriptAlign.jobId = '';
});
registerProjectHydrateHook(() => {
  if (streamJobId && streamProjectId && streamProjectId === getActiveProjectId()) {
    scriptAlign.running = true;
    scriptAlign.jobId = streamJobId;
  }
});

/** 当前预览文本的非空行（保留 1 基原始行号，供服务端精确定位 QA）。 */
export function scriptAlignLineItems(): Array<{ line_no: number; text: string }> {
  const out: Array<{ line_no: number; text: string }> = [];
  const raw = scriptAlign.cleanedText.split(/\r?\n/);
  for (let i = 0; i < raw.length; i += 1) {
    const text = raw[i].trim();
    if (text) out.push({ line_no: i + 1, text });
  }
  return out;
}

/** 当前预览文本的非空行（向后兼容旧调用方）。 */
export function scriptAlignLines(): string[] {
  return scriptAlignLineItems().map((item) => item.text);
}

export function cancelScriptAlign(): void {
  const id = scriptAlign.jobId || '';
  if (!id) return;
  void api.cancelJob(id).catch((err) => {
    toast((err as Error).message || '取消失败', 'error');
  });
}

async function onScriptAlignDone(job: JobSnapshot): Promise<void> {
  const jobProjectId = job.project_id || '';
  if (jobProjectId && getActiveProjectId() && getActiveProjectId() !== jobProjectId) return;
  scriptAlign.running = false;
  scriptAlign.percent = 100;
  scriptAlign.percentFloat = 100;
  scriptAlign.etaS = null;
  scriptAlign.stage = '台本强制对齐完成';
  const res = job.result || {};
  const summary: ScriptAlignResultSummary = {
    cue_count: Number(res.cue_count ?? 0),
    unmatched: Number(res.unmatched ?? 0),
    extra_speech: Number(res.extra_speech ?? 0),
    label: String(res.label ?? ''),
    elapsed: Number(res.elapsed ?? job.elapsed ?? 0),
  };
  scriptAlign.result = summary;
  try {
    await refreshCues();
    await loadTranslations({ keepPref: true });
    await refreshQa();
    void loadCueHistory();
  } catch {
    /* 刷新失败不挡结果提示：用户可手动切到核对台 */
  }
  if (jobProjectId && getActiveProjectId() && getActiveProjectId() !== jobProjectId) return;
  const anomalies = summary.unmatched + summary.extra_speech;
  const extra = anomalies > 0 ? `，${anomalies} 项异常已进入质检队列` : '';
  toast(`台本强制对齐完成：${summary.cue_count} 条字幕${extra}`);
  if (summary.cue_count > 0) setView('review');
}

function subscribeScriptAlign(job: JobSnapshot): void {
  unsubscribe?.();
  unsubscribe = null;
  const jobId = job.id;
  const jobProjectId = job.project_id || getActiveProjectId();
  let unsub: () => void = () => {};
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    unsub();
    if (streamJobId === jobId) {
      unsubscribe = null;
      streamJobId = '';
      streamProjectId = '';
    }
  };
  streamJobId = jobId;
  streamProjectId = jobProjectId;
  unsub = api.streamJob(
    jobId,
    (ev) => {
      const isActive = !jobProjectId || getActiveProjectId() === jobProjectId;
      if (!isActive) {
        handleBackgroundJobEvent(ev, {
          id: jobId,
          projectId: jobProjectId,
          kind: 'script-align',
          kindLabel: '台本对齐',
          mediaName: job.media_name || '',
          mediaPath: job.media_path || '',
          slot: 'compute',
          onTerminal: close,
        });
        return;
      }
      if (ev.job) app.job = ev.job;
      if (ev.type === 'snapshot' && ev.job) {
        scriptAlign.percent = ev.job.percent;
        if (ev.job.stage) scriptAlign.stage = ev.job.stage;
      }
      if (ev.type === 'progress') {
        scriptAlign.percent = ev.percent ?? Math.round((ev.ratio ?? 0) * 100);
        scriptAlign.percentFloat = ev.progress_pct ?? ev.percent ?? scriptAlign.percent;
        scriptAlign.etaS = typeof ev.eta_s === 'number' ? ev.eta_s : null;
        if (ev.stage) scriptAlign.stage = ev.stage;
      }
      if (ev.type === 'done' && ev.job) {
        close();
        void onScriptAlignDone(ev.job);
        return;
      }
      if (ev.type === 'error') {
        scriptAlign.running = false;
        scriptAlign.etaS = null;
        scriptAlign.error = ev.message || '台本对齐失败';
        scriptAlign.stage = '';
        toast(scriptAlign.error, 'error');
        close();
      }
      if (ev.type === 'cancelled') {
        scriptAlign.running = false;
        scriptAlign.etaS = null;
        scriptAlign.stage = '';
        toast('台本对齐已取消', 'warn');
        close();
      }
    },
    () => {
      if (streamJobId === jobId) {
        unsubscribe = null;
        streamJobId = '';
        streamProjectId = '';
      }
    },
  );
  unsubscribe = unsub;
}

/** 提交台本强制对齐任务。 */
export async function submitScriptAlign(): Promise<void> {
  if (scriptAlign.running || scriptAlign.parsing) return;
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  const lines = scriptAlignLineItems();
  if (!lines.length) {
    toast('台本为空：请先导入或粘贴至少一行台词', 'warn');
    return;
  }
  const asset = alignerAsset();
  if (!asset?.installed) {
    toast('Qwen3-ForcedAligner-0.6B 尚未就绪，请先下载对齐模型', 'warn');
    return;
  }
  scriptAlign.error = '';
  scriptAlign.result = null;
  scriptAlign.running = true;
  scriptAlign.percent = 0;
  scriptAlign.percentFloat = 0;
  scriptAlign.etaS = null;
  scriptAlign.stage = '正在提交台本对齐…';
  const submitPid = getActiveProjectId();
  try {
    const job = await api.startScriptAlign({
      media_id: app.media.id,
      lines,
      preset: scriptAlign.preset,
      engine: scriptAlign.engine,
      language: scriptAlign.language,
      reuse_existing_cues: scriptAlign.reuseExistingCues,
      separate_vocals: scriptAlign.separateVocals,
    });
    if (submitPid && getActiveProjectId() !== submitPid) {
      subscribeScriptAlign(job);
      return;
    }
    scriptAlign.jobId = job.id;
    app.job = job;
    subscribeScriptAlign(job);
  } catch (err) {
    if (submitPid && getActiveProjectId() !== submitPid) return;
    scriptAlign.running = false;
    scriptAlign.stage = '';
    scriptAlign.error = (err as Error).message || '提交台本对齐失败';
    toast(scriptAlign.error, 'error');
  }
}
