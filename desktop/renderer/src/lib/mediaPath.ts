/**
 * 媒体路径的纯判断（2026-11-24 从 `store.svelte.ts` 抽出）。
 *
 * 只有一行逻辑，但 store 有行数预算（红线 11，只许变短）：加设置浮层时用掉了几行，
 * 把这类纯函数搬出来比把代码压成一行更干净。
 */

const SUBTITLE_EXTS = ['.srt', '.vtt', '.ass', '.ssa'];

/**
 * 核对台此刻**真正在放**的那个媒体文件（代理 / 自选视频 / 原片）。
 *
 * 「监看代理」胶囊的 Finder 定位读它：在放代理就定位代理，在放原片或用户
 * 自选的视频就定位那个文件。服务端 `monitor_path` 是唯一真源，缺省才退回原片。
 */
export function monitorFilePath(
  media: { path?: string; monitor_path?: string } | null | undefined,
): string {
  if (!media) return '';
  return String(media.monitor_path || media.path || '');
}

/** 这个路径是不是字幕文件（大小写无关）。 */
export function isSubtitlePath(path: string): boolean {
  const lower = String(path || '').toLowerCase();
  return SUBTITLE_EXTS.some((ext) => lower.endsWith(ext));
}

/** 成片导出的默认目录：视频导出目录 → 字幕导出目录 → 运行数据目录（逐级回退）。 */
export function pickVideoExportDir(config: {
  video_export_dir?: string;
  export_dir?: string;
  output_dir?: string;
} | null | undefined): string {
  return config?.video_export_dir || config?.export_dir || config?.output_dir || '';
}

/**
 * 文件所在目录（macOS 用 `/`，Windows 兼容 `\`）；没有分隔符或只有根时返回空串。
 */
export function mediaParentDir(path: string | null | undefined): string {
  const raw = String(path || '');
  const index = Math.max(raw.lastIndexOf('/'), raw.lastIndexOf('\\'));
  return index > 0 ? raw.slice(0, index) : '';
}

/**
 * 「导入字幕」文件对话框的起始目录（2026-12-13 · D5）。
 *
 * 导出目录 → 当前媒体所在目录 → 运行数据目录。旧实现在前两者都为空时直接 toast
 * 拦截、不弹对话框；可主进程 `pickSubtitle()` 本来就带 `baseDir()` 兜底，
 * 于是用户「明明可以选文件」却被挡住了——这层拦截是纯粹的动线断裂。
 */
export function pickSubtitleStartDir(
  config: { export_dir?: string; output_dir?: string } | null | undefined,
  mediaPath: string | null | undefined,
): string {
  return config?.export_dir || mediaParentDir(mediaPath) || config?.output_dir || '';
}
