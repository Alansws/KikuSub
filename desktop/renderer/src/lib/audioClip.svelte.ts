/**
 * 疑难句「导出音频片段」的动作层（2026-12-08）。
 *
 * 流程固定为三步，任何一步失败都只 toast，不打断核对：
 *
 * 1. 问服务端要「夹好的范围 + 建议文件名」（`/api/audio-clip/plan`）；
 * 2. 用原生保存对话框让用户选位置（默认落在上次用过的目录 / 音乐文件夹，
 *    **绝不默认写进不可见缓存**——方案 §4 的明确要求）；
 * 3. 抽 WAV 并落盘，用一条**一次性** toast 回报文件名与时长（可点「在访达中显示」）。
 *    **不**在检查器里留常驻卡片：导出是低频动作，常驻一行会一直吃掉纵向空间。
 *
 * 用户取消对话框时什么都不发生（不发请求、不 toast）。抽取失败由服务端返回
 * 可读 detail（无音轨 / 越界 / 片段太短 / ffmpeg 失败），这里原样透出。
 */
import { api } from './api';
import type { Cue } from './api';
import { app, toast } from './store.svelte';
import { clipFileName, clipSummaryLabel } from './reviewFlags';

const LAST_DIR_KEY = 'kikusub.audioClipDir';

/** 上一次成功保存的目录（给下一次对话框做默认位置）。 */
export function lastClipDir(): string {
  try {
    return localStorage.getItem(LAST_DIR_KEY) || '';
  } catch {
    return '';
  }
}

export function rememberClipDir(fullPath: string) {
  if (!fullPath) return;
  const cut = Math.max(fullPath.lastIndexOf('/'), fullPath.lastIndexOf('\\'));
  if (cut <= 0) return;
  try {
    localStorage.setItem(LAST_DIR_KEY, fullPath.slice(0, cut));
  } catch {
    /* 隐私模式 / 配额满：少一个默认目录不影响功能 */
  }
}

/**
 * 最近一次成功导出的片段（片段卡片用它显示路径与「在访达中显示」）。
 *
 * Svelte 不允许从一个模块里 export 会被**整体重新赋值**的 `$state`（只能改它的
 * 属性），所以这里固定用一个对象、只写字段；`path` 为空即「没有片段」。
 */
export const clipResult = $state({
  path: '',
  filename: '',
  duration: 0,
  pad: 0,
  index: -1,
});

/** 清空「刚导出的片段」卡片。 */
export function resetClipResult() {
  clipResult.path = '';
  clipResult.filename = '';
}

/** 正在导出哪一句（`-1` = 空闲）。 */
export const clipBusy = $state({ index: -1 });

/**
 * 导出当前这一句（或指定的某一句）的音频片段。
 *
 * @param index 句号（0 基）；默认用当前选中句
 * @param pad   前后留白秒数；默认 0.5（与服务端默认一致）
 */
export async function exportCueAudioClip(index = -1, pad = 0.5): Promise<boolean> {
  const cueIndex = index >= 0 ? index : -1;
  const cue: Cue | undefined = app.cues[cueIndex >= 0 ? cueIndex : -1];
  if (!cue) {
    toast('先选一条字幕，再导出它的音频片段', 'warn');
    return false;
  }
  if (!app.connected) {
    toast('内核还在启动，稍后再导出片段', 'warn');
    return false;
  }
  if (!app.media) {
    toast('还没有导入媒体', 'warn');
    return false;
  }
  clipBusy.index = cueIndex;
  try {
    const plan = await api.planAudioClip({
      media_id: app.media.id,
      start: cue.start,
      end: cue.end,
      pad,
      cue_index: cueIndex,
    });
    if (!plan.has_audio) {
      toast('这部片没有音轨，抽不出音频片段', 'warn');
      return false;
    }

    const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
    if (!bridge?.pickSavePath) {
      toast('当前环境不支持原生保存对话框（请用桌面版导出片段）', 'error');
      return false;
    }
    const suggested = plan.filename || clipFileName(app.media.name, plan.index, plan.start, plan.end);
    const dir = lastClipDir();
    const picked = await bridge.pickSavePath(
      dir ? `${dir}/${suggested}` : suggested,
      [{ name: 'WAV 音频', extensions: ['wav'] }],
      '保存音频片段（无损 PCM WAV）',
    );
    if (!picked) return false;

    const result = await api.exportAudioClip({
      media_id: app.media.id,
      start: cue.start,
      end: cue.end,
      pad,
      path: picked,
      cue_index: cueIndex,
    });
    clipResult.path = result.path;
    clipResult.filename = result.filename;
    clipResult.duration = result.duration;
    clipResult.pad = result.pad;
    clipResult.index = result.index;
    rememberClipDir(result.path);
    // 成功反馈走**一次性**的 toast，不再在检查器里挂一张常驻卡片：
    // 落盘路径本来就已经由保存对话框给用户看过，再占一行纯属浪费纵向空间。
    // 「在访达中显示」放在 toast 里做一次性动作，看完就消失。
    toast(
      `已导出第 ${(result.index >= 0 ? result.index : cueIndex) + 1} 句 · ${result.filename}（${clipSummaryLabel(result.duration, result.pad)}）· 在访达中显示`,
      'info',
      { label: '在访达中显示', run: () => revealClip(result.path) },
    );
    return true;
  } catch (err) {
    toast(`导出音频片段失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    clipBusy.index = -1;
  }
}

/** 在访达里定位刚导出的片段。 */
export function revealClip(path = clipResult.path) {
  if (!path) return;
  void window.kikusub?.revealInFinder?.(path);
}
