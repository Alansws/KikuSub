/**
 * 导出规格的**单一信息源**（2026-12 前端优化 · G1）。
 *
 * 旧代码里 `outLabel` / `dockSummary` / 监视器 `specText` / 底部规格卡各拼一份，
 * 于是同一件事在同屏出现三遍：
 *
 * - `成片监看 640×360 · 740 KB · 7s`（监视器卡片头）
 * - `输出规格 640×360 · 0.3 Mbps · H.264`（底部规格卡）
 * - `烧录硬字幕 · 原文 · 640×360 · 平台推荐 · ≈ 740 KB · 7s`（右下摘要）
 *
 * 现在全部渲染 `exportSpec()` 返回的**同一个对象**。
 *
 * 与 `lib/mediaSpec.ts` 的关系：`mediaSpec` 管**源片**（这部片子是什么），
 * 本文件管**输出**（要导出成什么样）。两者刻意分开，因为「源片 1920×1080」
 * 与「输出 640×360」是两件事，混在一起就会出现「同屏两个 1920×1080」。
 *
 * 纯函数、零 runes，可单测（`desktop/test/exportSpec.test.mjs`）。
 */

/** `ExportPlan`（`lib/api.ts`）的最小输入面。 */
export interface ExportPlanLike {
  width?: number;
  height?: number;
  video_bitrate?: number;
  estimated_bytes?: number;
  estimated_seconds?: number;
  tonemap_hdr?: boolean;
  /** 码控两态：画质优先时没有目标码率，改显示 `CQ 84`。 */
  rate_control?: 'quality' | 'bitrate';
  quality?: number;
}

export interface ExportPlanSpec {
  /** `640×360` */
  resolution: string;
  /** `0.3 Mbps` */
  bitrate: string;
  /** `H.264` / `H.265` */
  codec: string;
  /** `Rec.709`（仅 HDR 转码时）或空串。 */
  colorSpace: string;
  /** `740 KB` */
  estimatedBytes: string;
  /** `7s` */
  estimatedSeconds: string;
  /** 体积 + 耗时：`740 KB · 7s`（导出页多处要用这一对）。 */
  estimated: string;
}

/** 秒 → `7s` / `1m 20s` / `1h 15m 20s`。 */
export function secondsLabel(sec: number | undefined | null): string {
  if (!sec || sec <= 0) return '';
  const total = Math.round(sec);
  if (total < 60) return `${total}s`;
  if (total < 3600) {
    const m = Math.floor(total / 60);
    const s = total % 60;
    return s ? `${m}m ${s}s` : `${m}m`;
  }
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (s > 0) return `${h}h ${m}m ${s}s`;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

/**
 * 导出计划 → 规格对象。
 *
 * `codecKey` 是**用户当前选的编码**（`h264` / `hevc`），不是 `plan.codec`：
 * 计划是服务端算的，切页瞬间（~100ms）可能还没回来，但用户已经选了编码，
 * 界面必须立刻反映选择，不能等计划。
 */
export function exportSpec(
  plan: ExportPlanLike | null | undefined,
  codecKey: 'h264' | 'hevc' = 'h264',
  /** 采样试算出来的体积（画质优先下没有公式值，只有试算值）。 */
  estimateBytes = 0,
): ExportPlanSpec {
  const p = plan ?? {};
  const resolution = p.width && p.height ? `${p.width}×${p.height}` : '';
  // 画质优先没有「目标码率」这回事：说 CQ 值才是真话，编一个 Mbps 就是骗人。
  const bitrate =
    p.rate_control === 'quality' && p.quality
      ? `CQ ${Math.round(p.quality)}`
      : p.video_bitrate
        ? `${(p.video_bitrate / 1_000_000).toFixed(1)} Mbps`
        : '';
  const codec = codecKey === 'hevc' ? 'H.265' : 'H.264';
  const colorSpace = p.tonemap_hdr ? 'Rec.709' : '';
  const estimatedBytes = estimateBytes > 0 ? `≈ ${formatBytesValue(estimateBytes)}` : bytes(plan);
  const estimatedSeconds = secondsLabel(p.estimated_seconds);
  return {
    resolution,
    bitrate,
    codec,
    colorSpace,
    estimatedBytes,
    estimatedSeconds,
    estimated: [estimatedBytes, estimatedSeconds].filter(Boolean).join(' · '),
  };
}

function bytes(plan: ExportPlanLike | null | undefined): string {
  const n = plan?.estimated_bytes;
  if (!n || n <= 0) return '';
  return formatBytesValue(n);
}

/** 字节 → `46.5 MB`（导出页的规格卡与试算结果共用一套写法）。 */
export function formatBytesValue(n: number): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v < 10 && i > 0 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

/**
 * 「输出规格」一行：`640×360 · 0.3 Mbps · H.264`。
 *
 * `mode === 'copy'`（仅封装，不重编码）时说的是另一件事，所以单独给一句。
 */
export function exportSpecLabel(
  plan: ExportPlanLike | null | undefined,
  codecKey: 'h264' | 'hevc' = 'h264',
  mode: 'burn' | 'soft' | 'copy' = 'burn',
): string {
  if (mode === 'copy') return '不重编码 · 原始画质';
  const spec = exportSpec(plan, codecKey);
  return [spec.resolution, spec.bitrate, spec.codec, spec.colorSpace]
    .filter(Boolean)
    .join(' · ');
}
