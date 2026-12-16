/**
 * 设置 / 引擎与 VAD 下载 / 日志与诊断包 / 提示词模板 API（2026-12-14 从 api.ts 抽出，红线 11）。
 */
import type { AppSettings, EngineInfo, JobSnapshot, SettingsPayload } from './api';

export type SettingsReq = <T>(path: string, init?: RequestInit) => Promise<T>;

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

export function settingsApi(req: SettingsReq) {
  return {
  // ---- 设置 / 引擎 / 诊断 ----
  getSettings: () => req<SettingsPayload>('/api/settings'),

  patchSettings: (patch: {
    enabled_engines?: string[];
    export_dir?: string;
    video_export_dir?: string;
    chapter_name_template?: string;
    chapter_auto_renumber?: boolean;
    lexicon_inject?: 'off' | 'polish';
    media_import_mode?: 'leave' | 'copy' | 'ask';
    library_dir?: string;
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

  };
}
