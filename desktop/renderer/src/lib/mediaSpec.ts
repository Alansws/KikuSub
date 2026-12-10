/**
 * 媒体规格的**单一信息源**（2026-12 前端优化 · G1）。
 *
 * ## 为什么要有这个文件
 *
 * 同一部片的规格在旧代码里被**算了三遍、拼了六遍**，而且格式还不一样：
 *
 * | 旧落点 | 旧拼法 |
 * | --- | --- |
 * | `Toolbar.svelte` | `时长 · codec · 29.970 fps` |
 * | `StatusBar.svelte` | `1920×1080 · H264 · 29.970 fps` |
 * | `ExportView.svelte`（源片胶囊） | `1920×1080 横屏 · 30fps`（`Math.round`！） |
 * | `ExportView.svelte`（`outLabel`） | `1920×1080 · 6.9 Mbps · H.264` |
 * | `ExportView.svelte`（`dockSummary`） | 又拼一次 `1920×1080` |
 * | `ExportView.svelte`（监视器 `specText`） | 又拼一次 `1920×1080 · 12GB · 82:51` |
 *
 * 于是同屏出现两个不同的帧率（`30fps` 与 `29.970 fps`），用户会以为是两回事。
 *
 * ## 口径
 *
 * - **帧率只有一个格式**：`29.970 fps`（`toFixed(3)`）。**禁止 `Math.round`**。
 * - **编码名统一成 `H.264` / `H.265`**（源片探测出来的是 `h264` / `hevc`）。
 * - **分辨率统一成 `1920×1080`**（乘号 `×`，不是 `x`）。
 * - **时长统一成 `mm:ss`**（超过一小时用 `h:mm:ss`）。
 *
 * 这个文件是**纯函数、零 runes**，所以可以单测（`desktop/test/mediaSpec.test.mjs`），
 * 也不受 Svelte 编译期约束。
 */

/** 媒体规格的最小输入面。`MediaInfo`（`lib/api.ts`）满足这个形状。 */
export interface MediaSpecLike {
  video_width?: number;
  video_height?: number;
  video_codec?: string;
  video_fps?: number;
  duration?: number;
  size?: number;
}

export interface MediaSpec {
  /** `1920×1080`；宽度或高度缺省时为空串。 */
  resolution: string;
  /** `横屏` / `竖屏` / `方形`；宽高都缺省时为空串。 */
  orientation: string;
  /** `H.264` / `H.265` / 空串。 */
  codec: string;
  /** `29.970 fps`；帧率缺省或 ≤0 时为空串。**唯一格式，禁止 round。** */
  fpsLabel: string;
  /** `82:51`；时长缺省时为空串。 */
  duration: string;
  /** `12 GB`；体积缺省时为空串。 */
  size: string;
}

/** 源片编码名 → 展示名。`h264`/`avc1` → `H.264`，`hevc` → `H.265`。 */
const CODEC_LABELS: Record<string, string> = {
  h264: 'H.264',
  avc: 'H.264',
  avc1: 'H.264',
  x264: 'H.264',
  hevc: 'H.265',
  h265: 'H.265',
  hevc1: 'H.265',
  vp9: 'VP9',
  av1: 'AV1',
  mpeg4: 'MPEG-4',
};

function codecLabel(raw: string | undefined | null): string {
  const key = String(raw ?? '').trim().toLowerCase();
  if (!key) return '';
  return CODEC_LABELS[key] ?? raw!.trim();
}

/** 字节 → `12 GB`。与 `lib/time.ts` 的 `formatBytes` 同口径。 */
export function bytesLabel(n: number | undefined | null): string {
  if (!n || n <= 0) return '';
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
 * 时长 → `mm:ss`（不足一小时）或 `h:mm:ss`。
 *
 * 与 `lib/time.ts` 的 `formatDuration` **刻意不同**：那里给的是状态条用的短格式
 * （不足一分钟时是 `30s`），而这里是人读的完整片长，且小时进位用 `h:mm:ss`。
 */
export function durationLabel(sec: number | undefined | null): string {
  if (!sec || sec <= 0) return '';
  const total = Math.round(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** 宽高 → 方向。宽高都缺省时返回空串（不是猜「横屏」）。 */
export function orientationLabel(width?: number, height?: number): string {
  if (!width || !height) return '';
  if (height > width) return '竖屏';
  if (width > height) return '横屏';
  return '方形';
}

/**
 * 媒体规格的唯一派生入口。
 *
 * 缺省字段一律给**空串**而不是 `'—'`：调用方决定是「不渲染」还是「渲染占位」，
 * 免得这里硬塞一个占位符、又被别处再拼一遍。
 */
export function mediaSpec(media: MediaSpecLike | null | undefined): MediaSpec {
  const m = media ?? {};
  const width = m.video_width ?? 0;
  const height = m.video_height ?? 0;
  const fps = m.video_fps ?? 0;
  return {
    resolution: width && height ? `${width}×${height}` : '',
    orientation: orientationLabel(width, height),
    codec: codecLabel(m.video_codec),
    fpsLabel: fps > 0 ? `${fps.toFixed(3)} fps` : '',
    duration: durationLabel(m.duration),
    size: bytesLabel(m.size),
  };
}

/**
 * 片名悬停气泡用的一行摘要：`1920×1080 · H.264 · 29.970 fps · 82:51`。
 *
 * 这是规格在**全站唯一**的常驻出口（底栏那份已按决策 #1 删除）。
 */
export function mediaSpecLine(media: MediaSpecLike | null | undefined): string {
  const spec = mediaSpec(media);
  return [spec.resolution, spec.codec, spec.fpsLabel, spec.duration]
    .filter(Boolean)
    .join(' · ');
}
