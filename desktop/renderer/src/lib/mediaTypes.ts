/**
 * 媒体资源的形状（从 `api.ts` 抽出，2026-12-12 · C4）。
 *
 * 为什么搬出来：`api.ts` 有大文件预算（红线 11），而「监看画面」重设计要往
 * `MediaInfo` 上加五个字段、还要给 `attachProxy` 加 `fit`。按 `lib/exportApi.ts`
 * 的既有先例先抽类型，`api.ts` 原样再导出，旧的 `import { MediaInfo } from './api'`
 * 全部保持不变。
 *
 * 纯类型模块：没有运行时导出，`node --test` 与 `tsc` 都不会为它生成代码。
 */

export interface MediaInfo {
  id: string;
  name: string;
  path: string;
  size: number;
  duration: number;
  video_codec: string;
  audio_codec: string;
  video_width: number;
  video_height: number;
  video_bitrate: number;
  /** 源视频平均帧率；纯音频 / 未知时缺省或 0（前端按 30fps 兜底）。 */
  video_fps?: number;
  video_rotation?: number;
  pix_fmt?: string;
  color_space?: string;
  color_transfer?: string;
  color_primaries?: string;
  is_hdr?: boolean;
  hdr_format?: string;
  has_video: boolean;
  needs_proxy: boolean;
  proxy_reason: string;
  /**
   * `?proxy=1` **有内容可读**（语义已扩展：封面图也算）。
   * 所以「能不能播视频」必须同时看 `monitor_visual`——见 `lib/videoFallback.ts`。
   */
  proxy_ready: boolean;
  /** 监看画面版本（大小 + mtime）；换文件后 URL 会带上它来避开缓存。 */
  proxy_version?: string;
  /** 核对台此刻真正在播的文件绝对路径（Finder 定位用）。缺省 = 原片。 */
  monitor_path?: string;
  /** 监看来源：`external` 用户指定 / `proxy` 软件压的缓存 / `source` 原片。 */
  monitor_kind?: 'external' | 'proxy' | 'source';
  /** 舞台上是 `<video>` 还是一张封面图。 */
  monitor_visual?: 'video' | 'image';
  /** 封面图的摆放方式：`contain` 不裁切（默认）/ `cover` 铺满。 */
  monitor_fit?: 'contain' | 'cover';
  /**
   * 封面图的**显示**尺寸（已按 EXIF 方向校正）。只在 `monitor_visual === 'image'`
   * 时有值：核对台的画框要按原图比例铺满（D3），导出规划也要用它算偶化尺寸。
   * 为 0 时前端退回 `<img>` 的 `naturalWidth/naturalHeight`。
   */
  cover_width?: number;
  cover_height?: number;
  /** 人话版来源名：原始画面 / 480p 代理 / 自选视频 / 封面图 / 纯音频。 */
  monitor_label?: string;
  /** 磁盘上是否有 480p 缓存代理（即使当前挂着封面图也能看到）。 */
  cached_proxy_ready?: boolean;
  /** 缓存代理字节数（无则 0），供面板显示「已就绪 · 86 MB」。 */
  cached_proxy_size?: number;
}
