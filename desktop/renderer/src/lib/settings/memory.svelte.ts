/**
 * 「内存与模型状态」（内存生命周期专项 Phase 2，设置 → 运行环境 → 本机总览）。
 *
 * 后端两条接口（`server/routes_memory.py`）：
 * - `GET  /api/system/memory`        只读诊断，**不加载任何模型**；
 * - `POST /api/system/release-memory` 一键释放全部空闲模型，返回释放前后 RSS。
 *
 * 为什么不塞进 `lib/api.ts`：那个文件顶在红线 11 的行数预算上（3210/3214），
 * 而这里只需要 `req()` 一个函数。状态与格式化放一起，设置页只负责渲染。
 */
import { req } from '../api';

export interface LoadedModelRow {
  key: string;
  label: string;
  loaded: boolean;
  engine?: string;
  model?: string;
  in_use?: boolean;
  idle_s?: number | null;
  idle_remaining_s?: number | null;
}

export interface SystemMemory {
  rss_mb: number;
  physical: { total_mb: number | null; available_mb: number | null };
  torch_loaded: boolean;
  loaded: LoadedModelRow[];
  loaded_count: number;
  idle: {
    asr_seconds: number;
    tts_seconds: number;
    local_llm_seconds: number;
    local_llm_auto_unload: boolean;
    auto_unload_local_llm_on_quit?: boolean;
  };
}

export interface ReleaseResult {
  ok: boolean;
  released: { asr: string[]; shared: string[]; tts: boolean; local_llm: string[] };
  rss_before_mb: number;
  rss_after_mb: number;
  freed_mb: number;
}

export const memoryState = $state({
  data: null as SystemMemory | null,
  loading: false,
  releasing: false,
  error: '',
});

/** 拉一次状态；失败只记在 `error` 上，设置页照常显示其它行。 */
export async function refreshMemory(): Promise<void> {
  if (memoryState.loading) return;
  memoryState.loading = true;
  try {
    memoryState.data = await req<SystemMemory>('/api/system/memory');
    memoryState.error = '';
  } catch (err) {
    memoryState.error = (err as Error).message;
  } finally {
    memoryState.loading = false;
  }
}

/** 一键释放；返回释放结果（失败返回 null，调用方据此提示）。 */
export async function releaseMemory(): Promise<ReleaseResult | null> {  if (memoryState.releasing) return null;
  memoryState.releasing = true;
  try {
    const result = await req<ReleaseResult>('/api/system/release-memory', {
      method: 'POST',
      body: JSON.stringify({ include_local_llm: true, include_tts: true }),
    });
    await refreshMemory();
    return result;
  } catch (err) {
    memoryState.error = (err as Error).message;
    return null;
  } finally {
    memoryState.releasing = false;
  }
}

/** 已载入模型的简短标签（`Whisper · LM Studio`），没有就给「当前无常驻模型」。 */
export function loadedBadges(data: SystemMemory | null): string[] {
  if (!data) return [];
  return data.loaded
    .filter((row) => row.loaded)
    .map((row) => row.label || row.engine || row.key)
    .slice(0, 4);
}

/** `1.2 GB` / `380 MB`。设置页只显示一位小数，避免 1834.7 MB 这种噪声。 */
export function formatMb(mb: number | null | undefined): string {
  const value = Number(mb ?? 0);
  if (!Number.isFinite(value) || value <= 0) return '—';
  if (value >= 1024) return `${(value / 1024).toFixed(1)} GB`;
  return `${Math.round(value)} MB`;
}

/** 一行摘要：`sidecar 380 MB · 已载入 Whisper · LM Studio`。 */
export function memorySummary(data: SystemMemory | null): string {
  if (!data) return '读取中…';
  const badges = loadedBadges(data);
  const head = `sidecar ${formatMb(data.rss_mb)}`;
  return badges.length ? `${head} · 已载入 ${badges.join(' · ')}` : `${head} · 当前无常驻模型`;
}

/**
 * 主动预热推理内核（`POST /api/system/warmup`，幂等）。
 *
 * 用途：内核改成按需预热后，`device` 在第一次跑片之前只是**零开销预估**。
 * 设置页的「检测加速」按钮点一下就能拿到精确值（`mps` / `cpu`），
 * 同时把首次转写那 7 秒提前付掉。返回是否真的启动了预热。
 */
export async function warmupKernel(): Promise<boolean> {
  try {
    const result = await req<{ ok: boolean; started: boolean; device: string }>(
      '/api/system/warmup',
      { method: 'POST' },
    );
    return Boolean(result.started);
  } catch {
    return false;
  }
}
