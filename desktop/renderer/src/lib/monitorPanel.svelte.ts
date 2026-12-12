/**
 * 「监看画面」面板的开关状态（2026-12-12 · 问题三 B）。
 *
 * 为什么用模块级 `$state` 而不是某个组件的局部状态：这个面板有**三个**打开入口——
 * 标题栏「⋯」菜单、原生菜单栏「文件 → 字幕与代理 → 监看画面…」、以及核对台纯音频
 * 占位层里的「选择封面图」。三处分散在不同组件里，只有共享一份状态才不会各开一份。
 *
 * 面板本身挂在 `App.svelte` 根上（和 `FillerCleanSheet` / `LexiconCaptureSheet` 同一条
 * 挂载口径）：`Toolbar` 有 `backdrop-filter`，会给 `position: fixed` 的后代另造包含块，
 * 浮层会被夹进 48px 标题栏。
 */

export const monitorPanel = $state({
  open: false,
  /** 打开时高亮哪一段（`cover` = 直接从「选择封面图」进来）。 */
  focus: '' as '' | 'cover',
});

export function openMonitorPanel(focus: '' | 'cover' = ''): void {
  monitorPanel.focus = focus;
  monitorPanel.open = true;
}

export function closeMonitorPanel(): void {
  monitorPanel.open = false;
  monitorPanel.focus = '';
}
