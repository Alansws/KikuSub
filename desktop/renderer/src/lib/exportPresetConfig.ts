/**
 * 导出预设 ↔ 界面状态的映射（纯函数，`node --test` 直接覆盖）。
 *
 * 为什么需要一层映射：后端存的是 `snake_case` 的请求体字段（`fit_mode` /
 * `encoder_engine` / `rate_control`），界面用的是驼峰（`fitMode` / `engine` /
 * `rateControl`）。两边各自拼一份必然漂移——切了预设却漏掉一个字段，用户看到的是
 * 「预设没生效」而不是报错。
 *
 * 所以：**只在这一处**做双向映射，保存与套用都走它。
 */

import type { ExportPresetConfig } from './exportPresetsApi';

/** 导出面板的可预设字段（与 `exporter` 的同名字段一一对应）。 */
export interface ExportUiSnapshot {
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both' | 'none';
  lang: string;
  resolution: string;
  preset: string;
  rateControl: 'quality' | 'bitrate';
  quality: number;
  bitrateKbps: number;
  engine: 'auto' | 'hardware' | 'software';
  aspect: string;
  fitMode: 'cover' | 'blur' | 'pad';
  codec: 'h264' | 'hevc';
  colorSpace: 'auto' | 'bt709' | 'keep';
  performance: 'quiet' | 'balanced' | 'max';
  exportSrt: boolean;
  writeChapters: boolean;
  includeChapterPoints?: boolean;
  splitByChapter: boolean;
  /** S4：容器（`auto` / `mp4` / `mkv`）。 */
  container: string;
  /** S4：音轨策略（`auto` / `all` / `first` / 流序号）。 */
  audioTrack: string;
  /** S4：音频编码策略（`auto` / `aac192` / `aac128` / `none`）。 */
  audioCodec: string;
  /** S3：帧率策略（`source` / `cap_30` / `cap_24` / `30` / `60`）。 */
  fpsMode: string;
  /** S3：固定帧率。 */
  cfr: boolean;
  /** 文件名模板（`{stem}` / `{res}` …）。 */
  nameTemplate?: string;
  style?: Record<string, unknown>;
}

/** 后端字段名 → 界面字段名。 */
const BACKEND_TO_UI: Record<string, keyof ExportUiSnapshot> = {
  mode: 'mode',
  track: 'track',
  lang: 'lang',
  resolution: 'resolution',
  preset: 'preset',
  rate_control: 'rateControl',
  quality: 'quality',
  bitrate_kbps: 'bitrateKbps',
  encoder_engine: 'engine',
  aspect: 'aspect',
  fit_mode: 'fitMode',
  codec: 'codec',
  color_space: 'colorSpace',
  performance: 'performance',
  export_srt: 'exportSrt',
  write_chapters: 'writeChapters',
  include_chapter_points: 'includeChapterPoints',
  split_by_chapter: 'splitByChapter',
  container: 'container',
  audio_track: 'audioTrack',
  audio_codec: 'audioCodec',
  fps_mode: 'fpsMode',
  cfr: 'cfr',
  name_template: 'nameTemplate',
  style: 'style',
};

/**
 * 界面状态 → 一条预设配置（保存用）。
 *
 * 2026-12-14 补全 5 个字段：后端 `core/export_presets.py::CONFIG_KEYS` 早就支持
 * `container / audio_track / audio_codec / fps_mode / cfr`，前端漏映射的后果是
 * **保存/套用预设会静默丢掉容器、音轨、音频编码、帧率与 CFR**——用户以为存了
 * 「MKV + 全音轨 + 固定 30fps」，套回来却是 MP4 + 主音轨 + 源帧率。
 */
export function configFromUi(ui: ExportUiSnapshot): ExportPresetConfig {
  const config: ExportPresetConfig = {
    mode: ui.mode,
    track: ui.track,
    lang: ui.lang,
    resolution: ui.resolution as ExportPresetConfig['resolution'],
    rate_control: ui.rateControl,
    quality: ui.quality,
    bitrate_kbps: ui.bitrateKbps,
    encoder_engine: ui.engine,
    aspect: ui.aspect as ExportPresetConfig['aspect'],
    fit_mode: ui.fitMode,
    codec: ui.codec,
    color_space: ui.colorSpace,
    performance: ui.performance,
    export_srt: ui.exportSrt,
    write_chapters: ui.writeChapters,
    split_by_chapter: ui.splitByChapter,
  };
  // 只有非默认的画质档位才写进去：避免预设把「以后改默认档」也钉死。
  if (ui.preset && ui.preset !== 'standard') config.preset = ui.preset;
  if (ui.style) config.style = ui.style;
  // 非默认的容器 / 音轨 / 音频编码 / 帧率 / CFR 才落盘：默认值等于旧行为，
  // 写进去只会让预设跟着「以后改默认」一起漂。
  if (ui.container && ui.container !== 'auto') config.container = ui.container as 'mp4' | 'mkv';
  if (ui.audioTrack && ui.audioTrack !== 'auto') config.audio_track = ui.audioTrack;
  if (ui.audioCodec && ui.audioCodec !== 'auto') config.audio_codec = ui.audioCodec;
  if (ui.fpsMode && ui.fpsMode !== 'source') config.fps_mode = ui.fpsMode;
  if (ui.cfr) config.cfr = true;
  if (ui.includeChapterPoints === false) config.include_chapter_points = false;
  if (ui.nameTemplate && ui.nameTemplate.trim()) config.name_template = ui.nameTemplate;
  return config;
}

/** 一条预设配置 → 可写回界面的补丁（套用用）。只含存在的键。 */
export function uiPatchFromConfig(config: ExportPresetConfig | null | undefined): Partial<ExportUiSnapshot> {
  const patch: Record<string, unknown> = {};
  if (!config) return patch as Partial<ExportUiSnapshot>;
  for (const [backend, uiKey] of Object.entries(BACKEND_TO_UI)) {
    const value = (config as Record<string, unknown>)[backend];
    // `false` 是合法值（`cfr: false` 表示「不强制固定帧率」），不能按空值丢掉。
    if (value === undefined || value === null || value === '') continue;
    patch[uiKey] = value;
  }
  if (
    patch.nameTemplate === undefined &&
    typeof config.filename_template === 'string' &&
    config.filename_template
  ) {
    patch.nameTemplate = config.filename_template;
  }
  return patch as Partial<ExportUiSnapshot>;
}

/**
 * 当前界面配置是否仍与某条预设一致（脏态判定）。
 *
 * 只比预设里**真的写了**的字段：预设没提的字段保持用户当前值属于正常行为
 * （见 `applyExportPreset` 的 `Object.assign`），不能因此判成「已修改」。
 * 数值比较带 0.5 的容差——滑杆回写会有 `41.999999` 这种浮点尾巴。
 */
export function matchesPreset(
  snapshot: Partial<ExportUiSnapshot> | null | undefined,
  config: ExportPresetConfig | null | undefined,
): boolean {
  if (!snapshot || !config) return false;
  const patch = uiPatchFromConfig(config);
  const keys = Object.keys(patch) as (keyof ExportUiSnapshot)[];
  if (keys.length === 0) return false;
  for (const key of keys) {
    const want = patch[key] as unknown;
    const got = snapshot[key] as unknown;
    if (typeof want === 'number' && typeof got === 'number') {
      if (Math.abs(want - got) > 0.5) return false;
      continue;
    }
    if (typeof want === 'boolean' || typeof got === 'boolean') {
      if (Boolean(want) !== Boolean(got)) return false;
      continue;
    }
    if (String(want) !== String(got ?? '')) return false;
  }
  return true;
}

const MODE_LABEL: Record<string, string> = {
  burn: '硬字幕',
  soft: '软字幕',
  copy: '仅封装',
};

const CODEC_LABEL: Record<string, string> = { h264: 'H.264', hevc: 'H.265' };

/** 预设摘要：`1080p · H.265 · 硬字幕 · 画质 42`（右栏一行读得下）。 */
export function presetSummary(config: ExportPresetConfig | null | undefined): string {
  if (!config) return '';
  const parts: string[] = [];
  const res = config.resolution === 'source' ? '原画' : String(config.resolution || '').replace('2160p', '4K').replace('1440p', '2K');
  if (res) parts.push(res);
  if (config.codec && config.mode !== 'copy') parts.push(CODEC_LABEL[config.codec] ?? config.codec);
  if (config.mode) parts.push(MODE_LABEL[config.mode] ?? config.mode);
  if (config.mode !== 'copy') {
    if (config.rate_control === 'bitrate' && config.bitrate_kbps) {
      parts.push(`${Math.round(config.bitrate_kbps / 1000)} Mbps`);
    } else if (typeof config.quality === 'number') {
      parts.push(`画质 ${Math.round(config.quality)}`);
    }
  }
  // 非默认容器（MKV）与帧率策略给个短标识：它们决定成片能不能被目标平台直接吃下，
  // 藏在「画幅与编码」里用户看不到，摘要这一行是唯一能提醒的地方。
  if (config.container === 'mkv') parts.push('MKV');
  if (config.fps_mode && config.fps_mode !== 'source') {
    const fps = config.fps_mode.replace('cap_', '≤');
    parts.push(config.cfr ? `${fps}fps 固定` : `${fps}fps`);
  }
  if (config.audio_track && config.audio_track !== 'auto') {
    parts.push(config.audio_track === 'all' ? '全音轨' : `音轨 ${config.audio_track}`);
  }
  return parts.filter(Boolean).join(' · ');
}

/** 预设名与备注拼成的 `title`（悬停看全）。 */
export function presetTitle(preset: { name: string; note?: string; builtin?: boolean }): string {
  const head = preset.builtin ? `${preset.name}（出厂预设）` : preset.name;
  return preset.note ? `${head}\n${preset.note}` : head;
}
