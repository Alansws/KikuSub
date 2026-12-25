/**
 * 自定义导出预设的 API 形状与方法（2026-12-13 E4）。
 *
 * 与 `styleMemoryApi.ts` / `lexiconApi.ts` 同构：`req` 由 `api.ts` 注入，
 * 本模块零运行时依赖、可被 `node --test` 直接加载；`api.ts` 只做一行展开
 * （它顶在大文件预算上）。
 */

export type PresetReq = <T>(path: string, init?: RequestInit) => Promise<T>;

/** 一条预设记住的配置（后端 `core/export_presets.py::CONFIG_KEYS` 的镜像）。 */
export interface ExportPresetConfig {
  mode?: 'burn' | 'soft' | 'copy';
  track?: 'source' | 'target' | 'both' | 'none';
  lang?: string;
  resolution?: 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p';
  /** 感知画质档位（compact / standard / high / near_lossless / archive）。 */
  preset?: string;
  aspect?: 'source' | '9:16' | '16:9' | '3:4' | '4:5' | '1:1';
  fit_mode?: 'cover' | 'blur' | 'pad';
  codec?: 'h264' | 'hevc';
  encoder_engine?: 'auto' | 'hardware' | 'software';
  rate_control?: 'quality' | 'bitrate';
  quality?: number;
  bitrate_kbps?: number;
  color_space?: 'auto' | 'bt709' | 'keep';
  performance?: 'quiet' | 'balanced' | 'max';
  export_srt?: boolean;
  write_chapters?: boolean;
  include_chapter_points?: boolean;
  split_by_chapter?: boolean;
  /** S4：容器显式选择（`mp4` / `mkv`）。 */
  container?: 'mp4' | 'mkv';
  /** S4：音轨策略（`all` / `first` / 流序号）。 */
  audio_track?: string;
  /** S4：音频编码策略（`auto` / `aac192` / `aac128` / `none`）。 */
  audio_codec?: string;
  /** S3：帧率策略（`source` / `cap_30` / `cap_24` / `30` / `60`）。 */
  fps_mode?: string;
  /** S3：固定帧率。 */
  cfr?: boolean;
  /** 文件名模板（`{stem}` / `{res}` …）。 */
  filename_template?: string;
  style?: Record<string, unknown>;
}

export interface ExportPreset {
  id: string;
  name: string;
  note: string;
  /** 出厂预设：不可删、不可改写，只能「另存为新预设」。 */
  builtin: boolean;
  config: ExportPresetConfig;
}

export interface ExportPresetList {
  presets: ExportPreset[];
  load_error?: string;
}

export interface PresetSaveBody {
  id?: string;
  name: string;
  note?: string;
  config: ExportPresetConfig;
}

export function exportPresetsApi(req: PresetReq) {
  return {
    exportPresets: () => req<ExportPresetList>('/api/export/presets'),
    saveExportPreset: (body: PresetSaveBody) =>
      req<{ preset: ExportPreset; presets: ExportPreset[] }>('/api/export/presets', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    deleteExportPreset: (id: string) =>
      req<{ presets: ExportPreset[] }>(`/api/export/presets/${encodeURIComponent(id)}`, {
        method: 'DELETE',
      }),
  };
}

/**
 * 任务的暂停 / 恢复（E7）。与预设共用 `req` 注入，`api.ts` 一行展开。
 *
 * 暂停只对「编码中的成片导出」成立：转写的暂停点在批次边界，硬冻进程会丢已解码
 * 的音频块，所以后端对别的任务返回 409（`JOB_NOT_PAUSABLE`）。
 */
export function exportControlApi(req: PresetReq) {
  return {
    pauseJob: (id: string) => req<{ paused: boolean }>(`/api/jobs/${id}/pause`, { method: 'POST' }),
    resumeJob: (id: string) => req<{ paused: boolean }>(`/api/jobs/${id}/resume`, { method: 'POST' }),
  };
}
