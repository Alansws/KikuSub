/**
 * 核对表「某一行的两个开关」：疑难标记与音频片段导出（2026-12-09）。
 *
 * 为什么单独一个文件：`views/ReviewView.svelte` 有 1776 行的体积预算（只许变短，
 * 见 `tests/test_big_file_budget.py` 与红线 11）。这次要给行内加两枚按钮，接线的
 * 两个函数如果写在视图里就是 +8 行；它们又都不需要视图的任何局部状态（只读 store、
 * 只发服务端请求），所以按规矩先抽到这里，视图只留两行绑定。
 *
 * 两个动作都先 `play.selected = index`：右键 / 行内按钮都可能在「不是当前行」的
 * 句子上点，而服务端标记与片段导出都按当前选中句算区间，不同步会把标记打到上一句。
 */
import { app, play } from './store.svelte';
import { toggleCurrentFlag } from './reviewFlags.svelte';
import { exportCueAudioClip } from './audioClip.svelte';

/** 切换某一行的疑难标记（人工「待回听 / 低把握」）；一次操作 = 一步 ⌘Z。 */
export function toggleRowFlag(index: number, anchor?: { x: number; y: number }): void {
  if (!app.cues[index]) return;
  play.selected = index;
  void toggleCurrentFlag(anchor);
}

/** 导出某一行的音频片段（任意一句都能导，不限疑难句）。 */
export function exportRowClip(index: number): void {
  if (!app.cues[index]) return;
  play.selected = index;
  void exportCueAudioClip(index);
}
