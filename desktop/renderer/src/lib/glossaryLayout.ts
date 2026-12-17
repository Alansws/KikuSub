/**
 * 专名词表抽屉与核对台右侧检查器的布局互斥纯计算。
 * 两者同宽（368px）共享核对台右侧槽位，互斥切换时主舞台宽度 0px 变化、零波形重绘。
 */

export const GLOSSARY_WIDTH = 368;
export const INSPECTOR_WIDTH = 368;
export const MIN_STAGE_WIDTH = 900;

export function shouldCollapseInspectorForGlossary(
  viewportWidth: number,
  _sidebarCollapsed: boolean,
): boolean {
  return Boolean(viewportWidth && viewportWidth > 0);
}
