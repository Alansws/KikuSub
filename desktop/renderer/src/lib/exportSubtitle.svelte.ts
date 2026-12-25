/**
 * 「导出字幕」配置的单一真源（Wave 1 · W1-1/W1-2/W1-3）。
 *
 * 旧实现里 `ExportSubtitlePanel.svelte` 自己持有一套 `format/track/lang/...`
 * 并渲染一颗「导出字幕」按钮，`ExportView.svelte` 又持有一套僵尸变量给底部 Dock
 * 用——用户在面板里选了 ASS + 双语，底栏却永远导默认的 SRT + source。
 *
 * 现在两处都读写本模块的同一份 runes 状态（沿用 `styleMemory.svelte.ts` 的
 * `$state<Interface>` 单一命名空间模式，Svelte 不允许给 import 的绑定直接赋值）：
 *   - 面板只渲染控件（不再有自己的 `$state`、不再渲染主按钮）；
 *   - 底部 Dock 的唯一主按钮调用本模块的 `runSubtitleExport()`。
 *
 * 默认值联动用纯函数 `reconcileSubtitleDefaults()`（见 exportSubtitleState.ts）：
 * 只在 `exporter.track/lang` 真的变化时跟随一次，用户手动点轨道绝不被弹回去。
 * 为什么单独成文件：`store.svelte.ts` 贴死大文件预算（红线 11），而这里的状态
 * 不属于会话历史，放进去只会让 store 更长。
 */

import { app, exportCues, exporter, toast } from './store.svelte';
import {
  initSubtitleDefaults,
  subtitleClipRequest,
  subtitleDefaultsPatch,
  subtitleSplitRequests,
  trackLabel,
  type SubtitleFormat,
  type SubtitleTrack,
} from './exportSubtitleState';
import type { ClipScope } from './clipRange';

interface SubtitleExportState {
  format: SubtitleFormat;
  track: SubtitleTrack;
  lang: string;
  keepAbsolute: boolean;
  busy: boolean;
  lastPath: string;
  /** 上一次见到的默认值（init 时就是挂载默认值，首次 effect 不误判）。 */
  seen: { track: SubtitleTrack; lang: string };
}

/** 面板配置 + 底部 Dock 共用的单一真源。 */
export const exportSubtitle = $state<SubtitleExportState>({
  format: 'SRT',
  track: 'source',
  lang: '',
  keepAbsolute: false,
  busy: false,
  lastPath: '',
  seen: initSubtitleDefaults({ track: 'source', lang: '' }),
});

/** 挂载 / 语种兜底后重新锚定默认值，避免把用户上一次的选择当成「待同步」。 */
export function anchorSubtitleDefaults(track: SubtitleTrack, lang: string): void {
  exportSubtitle.track = track;
  exportSubtitle.lang = lang;
  exportSubtitle.seen = { track, lang };
}

/** 只在成片轨/译文语种默认值真的变化时跟随一次；用户手动切换不回弹（W1-1）。 */
export function syncSubtitleDefaults(defaults: { track: SubtitleTrack; lang: string }): void {
  // **只写真的变了的字段**（2026-12-12 内存生命周期 P2 根因）：
  // `reconcileSubtitleDefaults` 每次都返回一个新的 `seen` 对象，无条件赋值会让
  // 调用方的 `$effect`（`ExportView` 里读的正是 track/lang/seen）读到「自己刚写的
  // 东西」→ 再跑一轮 → 无限自激（`effect_update_depth_exceeded`，现场渲染进程
  // 170% CPU、日志刷满 25+ MB）。判重逻辑在纯函数里，单测直接看守。
  const patch = subtitleDefaultsPatch(
    { track: exportSubtitle.track, lang: exportSubtitle.lang },
    defaults,
    exportSubtitle.seen,
  );
  if (patch.track !== undefined) exportSubtitle.track = patch.track;
  if (patch.lang !== undefined) exportSubtitle.lang = patch.lang;
  if (patch.seen !== undefined) exportSubtitle.seen = patch.seen;
}

/** 面板的轨道短标签（dock 摘要共用）。 */
export function subtitleTrackLabel(): string {
  return trackLabel(exportSubtitle.track);
}

/**
 * 底部 Dock 唯一主按钮的导出动作（W1-2/W1-3）。
 * `clip` 从调用方传入（当前 `exporter.clip`）；请求体形状由纯函数锁定。
 */
export async function runSubtitleExport(
  clip: ClipScope,
  scoped: boolean,
  hasTranslations: boolean,
  splitByChapter = false,
): Promise<void> {
  if (exportSubtitle.busy || !app.cues.length) return;
  if (exportSubtitle.track !== 'source' && !hasTranslations) {
    toast('还没有译文轨；先到「双语翻译」生成并应用一版', 'warn');
    return;
  }
  exportSubtitle.busy = true;
  try {
    const shared = {
      track: exportSubtitle.track,
      lang: exportSubtitle.track === 'source' ? '' : exportSubtitle.lang || app.trackLang,
    };
    const base = subtitleClipRequest({
      scoped,
      start: clip.start,
      end: clip.end,
      label: clip.label,
      keepAbsolute: exportSubtitle.keepAbsolute,
      segments: clip.segments,
    });
    // W1-4：多章且开了「按章拆分」时逐章调用同一后端接口，各章独立归零成文件；
    // 否则退化为单次调用（与旧版行为完全一致）。
    const requests = subtitleSplitRequests(clip.segments, splitByChapter, base);
    let firstPath = '';
    for (const req of requests) {
      const res = await exportCues(exportSubtitle.format, {
        ...shared,
        ...req,
        outDir: exporter.outDir || undefined,
      });
      if (res && !firstPath) firstPath = res.path;
    }
    if (firstPath) exportSubtitle.lastPath = firstPath;
  } finally {
    exportSubtitle.busy = false;
  }
}
