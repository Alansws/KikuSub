/**
 * 全局命令面板（⇧⌘P）开关状态。
 * 独立放在小文件里，供 modalGuard / App / CommandPaletteHost 共享而无循环依赖。
 */
export const commandPalette = $state({
  open: false,
});
