/**
 * 「成片导出」API 的形状（2026-12 Wave 5 从 `api.ts` 抽出）。
 *
 * 为什么单独成文件：`api.ts` 贴着大文件预算（红线 11，只许变短），而导出域的类型
 * 互相引用密集（Plan ← SourceInfo / ClipInfo / 各种枚举），每加一个字段都要碰那个
 * 三千行的文件。这里零运行期依赖，只放纯类型；`api.ts` 原样再导出，旧 import 路径不变。
 */
import type { SubtitleStylePayload } from './exportTypes';

export interface ExportSourceInfo {
  width: number;
  height: number;
  duration: number;
  video_bitrate: number;
  audio_bitrate: number;
  video_codec: string;
  audio_codec: string;
  has_video: boolean;
  has_audio: boolean;
  size: number;
  container: string;
  rotation?: number;
  fps?: number;
  pix_fmt?: string;
  color_space?: string;
  color_transfer?: string;
  color_primaries?: string;
  is_hdr?: boolean;
  hdr_format?: string;
}
export interface ExportPlan {
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both';
  lang: string;
  width: number;
  height: number;
  video_bitrate: number;
  audio_bitrate: number;
  duration: number;
  estimated_bytes: number;
  estimated_seconds: number;
  container: string;
  suffix: string;
  warnings: string[];
  source: ExportSourceInfo;
  style?: SubtitleStylePayload;
  /** 本次导出会写入容器的章节（`write_chapters` 关闭时为空）。 */
  chapters?: { start: number; end: number; start_ms: number; end_ms: number; title: string }[];
  /** 片段导出信息；全片时为空对象。 */
  clip?: ClipInfo;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  tonemap_hdr?: boolean;
  performance?: ExportPerformance;
  aspect_changed?: boolean;
  segments?: ClipInfo[];
  output_count?: number;
  /** 开了「按章拆分」但后端判定只能出 1 个成片（段被归一化成一段）。 */
  split_downgraded?: boolean;
  pipeline_hint?: string;
  /** 码控两态：quality = 恒定质量（体积随画面浮动）；bitrate = 平均码率。 */
  rate_control?: ExportRateControl;
  /** 统一画质刻度 0–100（高 = 好）。 */
  quality?: number;
  /** 画质模式下体积未知（`estimated_bytes === 0`），只能靠试算。 */
  bitrate_estimated?: boolean;
  /** 换算后的原生刻度：软编 RF / 硬编 CQ，供界面照实显示。 */
  crf?: number;
  vt_quality?: number;
  /** 文件名里的码控标签（cq84 / 8M）。 */
  rate_tag?: string;
  /** 感知画质档位（compact / standard / high / near_lossless / archive）。 */
  quality_tier?: string;
  /** 用户请求的编码引擎（auto / hardware / software）。 */
  encoder_requested?: ExportEncoderEngine;
  /** 实际解析后的编码引擎（hardware / software；仅封装为 copy）。 */
  encoder_engine?: ExportEncoderEngine | 'copy';
  /** 界面胶囊文案：`H.265 硬编 · VT CQ 72 + 空间 AQ` / `H.264 软编 · CRF 21.5`。 */
  encoder_label?: string;
  /** 硬编是否启用了空间自适应量化（VideoToolbox `-spatial_aq 1`）。 */
  vt_spatial_aq?: boolean;
  /** HEVC 是否输出 10-bit（main10，暗部色带更干净）。 */
  ten_bit?: boolean;
  /** 原片真实视频码率（bps）；ABR 快捷档与防呆提示的参照。 */
  source_video_bitrate?: number;
  /** 当前目标码率的每像素每帧比特（bpp）。 */
  bitrate_bpp?: number;
  /** `low` = 会糊块；`high` = 高于原片白占体积；`ok` = 安全带内。 */
  bitrate_health?: 'low' | 'ok' | 'high';
  /** 按 bpp 下限推导的安全码率区间（kbps）。 */
  safe_min_kbps?: number;
  safe_max_kbps?: number;
  /** 防呆提示文案（可直接显示，空串表示无需提示）。 */
  bitrate_hint?: string;
}

export type ExportAspect = 'source' | '9:16' | '16:9' | '3:4' | '4:5' | '1:1';
export type ExportFitMode = 'cover' | 'blur' | 'pad';
export type ExportCodec = 'h264' | 'hevc';
export type ExportColorSpace = 'auto' | 'bt709' | 'keep';
export type ExportPerformance = 'quiet' | 'balanced' | 'max';
export type ExportRateControl = 'quality' | 'bitrate';
/** 感知画质档位（Wave 5 的 5 档；旧 small/balanced/high/ultra 由服务端平滑映射）。 */
export type ExportPreset = 'compact' | 'standard' | 'high' | 'near_lossless' | 'archive';
/** 编码引擎：auto = 智能推荐；hardware = 强制 VideoToolbox；software = 强制软编。 */
export type ExportEncoderEngine = 'auto' | 'hardware' | 'software';

/** `/api/export/options` 的能力表（导出面板的选项全部来自这里，前端不硬编码）。 */
export interface ExportOptionsPayload {
  modes: { key: string; label: string; hint: string }[];
  presets: { key: ExportPreset; label: string; factor: number; quality: number; hint: string }[];
  /** 旧档位 key → 新档位（历史快照 / CLI 仍可发旧 key）。 */
  legacy_presets?: Record<string, ExportPreset>;
  rate_controls?: { key: ExportRateControl; label: string; hint: string }[];
  encoder_engines?: { key: ExportEncoderEngine; label: string; hint: string }[];
  quality?: {
    min: number;
    max: number;
    safe_min?: number;
    safe_max?: number;
    default: number;
    native_band?: Record<string, { min: number; max: number; name: string }>;
    high_is_better: boolean;
    label: string;
    natives: {
      key: string;
      codec: string;
      encoder: string;
      name: string;
      range: [number, number];
      high_is_better: boolean;
    }[];
  };
  bitrate?: { min_kbps: number; max_kbps: number; default_kbps: number };
  resolutions: { key: string; label: string }[];
  aspects?: { key: string; label: string; hint: string }[];
  fit_modes?: { key: string; label: string; hint: string }[];
  codecs?: { key: string; label: string; hint: string }[];
  color_spaces?: { key: string; label: string; hint: string }[];
  performances?: { key: string; label: string; hint: string }[];
}

/** 片段范围（秒，原片时间）。`end <= 0` = 全片。 */
export interface ClipInfo {
  start: number;
  end: number;
  duration: number;
  label: string;
}

export interface ExportJobPayload {
  media_id: string;
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both';
  lang?: string;
  resolution: 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p';
  preset: ExportPreset | 'small' | 'balanced' | 'ultra';
  /** 编码引擎策略（默认 auto）。 */
  encoder_engine?: ExportEncoderEngine;
  /** 码控两态；`quality` 时 `preset` 只当快捷档，真正生效的是 `quality`。 */
  rate_control?: ExportRateControl;
  /** 统一画质刻度 0–100（高 = 好）。 */
  quality?: number;
  /** 平均码率（kbps）；0 = 按档位阶梯自动。 */
  bitrate_kbps?: number;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  performance?: ExportPerformance;
  export_srt?: boolean;
  /** 把章节 / 时刻点标记写进容器（默认开启）。 */
  write_chapters?: boolean;
  /** 片段导出（0 / 0 = 全片）：只导出这一段，字幕与章节平移到 0 起。 */
  clip_start?: number;
  clip_end?: number;
  /** 片段标签（章节标题）；空值由服务端按时间范围生成。 */
  clip_label?: string;
  segments?: { start: number; end: number; label?: string; chapter_id?: string }[];
  split_by_chapter?: boolean;
  out_dir?: string;
  style?: SubtitleStylePayload;
}

export interface ExportResult {
  path: string;
  name: string;
  size: number;
  elapsed: number;
  width: number;
  height: number;
  video_bitrate: number;
  audio_bitrate: number;
  duration: number;
  mode: string;
  track: string;
  lang: string;
  resolution: string;
  actual_resolution: string;
  preset: string;
  rate_control?: ExportRateControl;
  quality?: number;
  crf?: number;
  vt_quality?: number;
  container: string;
  subtitle_count: number;
  skipped: number;
  srt_path?: string;
  /** 片段导出信息；全片时为空对象。 */
  clip?: ClipInfo;
  aspect?: ExportAspect;
  fit_mode?: ExportFitMode;
  codec?: ExportCodec;
  color_space?: ExportColorSpace;
  tonemap_hdr?: boolean;
  performance?: ExportPerformance;
  outputs?: ExportResult[];
}

