/**
 * 成片导出面板的响应式状态（2026-12-14 从 store.svelte.ts 抽出，红线 11）。
 *
 * `exporter` 的写入规则不变：只有 store 本体与 layering 白名单里的 setter 模块可以
 * 直接写字段；这里只把状态形状 / 初始值与 `resetExportProgress()` 搬出来，
 * `store.svelte.ts` 原样再导出，所有组件的 `from '../lib/store.svelte'` 不变。
 */

import type {
  ExportAspect, ExportCodec, ExportColorSpace, ExportEncoderEngine, ExportFitMode,
  ExportOptionsPayload, ExportPerformance, ExportPreset, ExportPlan, ExportRateControl,
  ExportResult, ExportStyleOptions,
} from './api';
import type { ClipScope } from './clipRange';
import { readSavedExportStyle } from './exportStorage';

export const initialExportStyle = readSavedExportStyle();

export const exporter = $state({
  options: null as null | ExportOptionsPayload,
  mode: 'burn' as 'burn' | 'soft' | 'copy',
  track: 'source' as 'source' | 'target' | 'both',
  lang: 'zh-Hans',
  resolution: '1080p' as 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p',
  /** 感知画质档位（Wave 5 的 5 档；旧 small/balanced/high/ultra 由 store 归一）。 */
  preset: 'standard' as ExportPreset,
  /** 码控两态：quality = 恒定质量（默认）；bitrate = 平均码率。 */
  rateControl: 'quality' as ExportRateControl,
  /** 统一画质刻度 0–100（高 = 好）。38 = standard ≈ RF 21.5 ≈ 硬编 CQ 66。 */
  quality: 38,
  /** 平均码率（kbps）；0 = 按档位阶梯自动。 */
  bitrateKbps: 0,
  /** 编码引擎策略：auto = 智能推荐（默认）；hardware / software 强制指定。 */
  engine: 'auto' as ExportEncoderEngine,
  aspect: 'source' as ExportAspect,
  fitMode: 'cover' as ExportFitMode,
  codec: 'h264' as ExportCodec,
  colorSpace: 'auto' as ExportColorSpace,
  performance: 'balanced' as ExportPerformance,
  outDir: '',
  exportSrt: true,
  /** 有章节 / 时刻点标记时是否写进输出容器（默认开启）。 */
  writeChapters: true,
  splitByChapter: false,
  outputName: '', // 输出文件名（E5）；留空 = 默认模板
  fpsMode: 'source', // 帧率策略（E8）
  cfr: false,
  container: 'auto', // 容器（E9）：auto / mp4 / mkv
  audioTrack: 'auto', // 音轨（E9）：auto / all / none / 流序号
  audioCodec: 'auto', // 音频编码（E9）：auto / aac192 / aac128 / none
  /** 处理 / 导出范围（`end <= 0` = 全片）：润色、翻译、导出三处共用同一份。 */
  clip: { start: 0, end: 0, label: '' } as ClipScope,
  /** 烧录样式（仅 mode='burn' 生效）。 */
  style: initialExportStyle.style,
  styles: null as ExportStyleOptions | null,
  stylesLoaded: false,
  styleError: '',
  plan: null as ExportPlan | null,
  planLoading: false,
  planError: '',
  running: false,
  progress: 0,
  speed: '',
  stage: '',
  outS: 0,
  /** 进度卡的附加读数：剩余秒数与拆章批次（后端 extras 透传）。 */
  run: { etaS: null as number | null, batchIndex: 0, batchTotal: 0, batchLabel: '' },
  result: null as ExportResult | null,
  error: '',
  jobId: '',
  optionsLoaded: false,
});


export function resetExportProgress() {
  // 一行赋值（原先是四条语句）：腾出的行数给 E5 的 `outputName`，预算只许变短。
  Object.assign(exporter, { progress: 0, outS: 0, speed: '', run: { etaS: null, batchIndex: 0, batchTotal: 0, batchLabel: '' } });
}

