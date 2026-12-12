/**
 * 内存与模型状态的前端传输层（内存生命周期专项 Phase 0/2）。
 *
 * 为什么不直接加进 `lib/api.ts`：那个文件已经顶到红线 11 的 3214 行预算。
 * 这里只依赖它导出的 `req`（同一个 token / 会话头 / 错误翻译），没有第二套传输实现。
 *
 * 对应后端 `server/routes_memory.py` 的三条接口。
 */

import { req } from './api';

/** 一条「已加载模型」记录；`key` 是模型族，`engine` / `model` 是具体实例。 */
export interface LoadedModelRow {
  key: string;
  label: string;
  loaded: boolean;
  engine?: string;
  model?: string;
  base_url?: string;
  in_use?: boolean;
  idle_s?: number | null;
  idle_remaining_s?: number | null;
}

export interface MemoryIdlePolicy {
  asr_seconds: number;
  tts_seconds: number;
  local_llm_seconds: number;
  local_llm_auto_unload: boolean;
  auto_unload_local_llm_on_quit: boolean;
}

export interface MemorySnapshot {
  rss_mb: number;
  physical: { total_mb: number | null; available_mb: number | null };
  torch_loaded: boolean;
  loaded: LoadedModelRow[];
  loaded_count: number;
  idle: MemoryIdlePolicy;
}

export interface ReleaseMemoryResult {
  ok: boolean;
  released: {
    asr: string[];
    shared: string[];
    tts: boolean;
    local_llm: string[];
  };
  rss_before_mb: number;
  rss_after_mb: number;
  freed_mb: number;
}

export interface LocalModelUnloadResult {
  ok: boolean;
  unloaded: string[];
  already_unloaded: boolean;
  managed_only?: boolean;
  reason?: string;
  error?: string;
}

export const memoryApi = {
  /** 只读：sidecar RSS、整机内存、已加载模型清单与空闲倒计时。 */
  snapshot: () => req<MemorySnapshot>('/api/system/memory'),

  /** 一键释放全部空闲模型（含可选的本机 LM Studio 模型与 TTS）。 */
  release: (options: { include_local_llm?: boolean; include_tts?: boolean } = {}) =>
    req<ReleaseMemoryResult>('/api/system/release-memory', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  /**
   * 卸载本机 LM Studio 的模型。
   * 设置页按钮传 `managed_only: false`（卸配置里那个模型）；
   * 退出路径由主进程直接调，不走这里。
   */
  unloadLocalModel: (options: { managed_only?: boolean; model?: string } = {}) =>
    req<LocalModelUnloadResult>('/api/ai/local-model/unload', {
      method: 'POST',
      body: JSON.stringify(options),
    }),
};
