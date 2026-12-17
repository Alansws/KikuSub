/**
 * 模态层守卫：**有没有一个「盖住界面」的浮层正开着**（2026-12-11 · Wave 3）。
 *
 * 为什么需要：`App.svelte` 的 `onKey` 是 window 级的，而各弹窗（风格校准确认条、
 * 全片收割、词库收录、确认框、AI 多轮对话…）都把内容渲染在自己的子树里。
 * 于是弹窗打开时按 `Space` 会穿透到背景核对台开始播放，按 `Delete` 会删掉
 * 背后选中的字幕，按 `⌘1..9` 会偷偷把页面换掉——用户看到的是「弹窗还开着，
 * 底下的东西自己变了」。
 *
 * 旧实现只在 `onKey` 里挡了 `shortcuts.open` 一个，其余全靠各组件自己
 * `stopPropagation`，漏一个就是一个静默数据事故。
 *
 * 口径：
 * - **只列「盖住整屏」的层**。浮层里的小气泡（词库速查 `lookupOpen`、
 *   工具提示、下拉菜单）不算：它们不接管键盘，用户还要在里面打字。
 * - 判定是**读状态**，不改任何状态：守卫只决定「这一次按键要不要往下传」。
 * - `.ui-sheet-backdrop` 兜底：`ModalSheet` 是统一的弹窗外壳（含全局
 *   `ConfirmSheetHost`），凡是用它渲染的都算模态——即使某个调用方忘了在自己的
 *   状态里登记。这是 fail-safe 方向：宁可多挡一次按键，也不让 `Delete`
 *   落到背景字幕上。
 */

import { arbitration } from './arbitration.svelte';
import { commandPalette } from './commandPalette.svelte';
import { fillerPanel } from './fillerClean.svelte';
import { lexicon } from './lexicon.svelte';
import { shortcuts } from './shortcuts.svelte';
import { styleMemory } from './styleMemory.svelte';

/**
 * 当前挡住键盘的浮层名；没有时返回空串。
 *
 * `extra` 给调用方补它自己知道的条件（`App.svelte` 的退出清理面板
 * `quitFiles.length > 0` 就是这种：那个面板由 App 自己渲染）。
 */
export function blockingModalReason(extra = false): string {
  if (extra) return '退出清理';
  if (commandPalette.open) return '命令面板';
  if (shortcuts.open) return '键盘快捷键';
  if (styleMemory.captureOpen) return '记入风格库';
  if (styleMemory.editOpen) return '编辑风格样本';
  if (styleMemory.harvestOpen) return '全片收割';
  if (styleMemory.distillOpen) return '提炼风格规则';
  if (styleMemory.previewOpen) return '示范预览';
  if (styleMemory.importOpen) return '批量导入风格样本';
  if (lexicon.captureOpen) return '收录词条';
  if (lexicon.importOpen) return '批量导入词库';
  if (arbitration.dialogOpen) return 'AI 多轮对话';
  // 「清理句首语气词」是 ModalSheet；「清理标点」是**非模态**锚定浮层
  // （`PunctCleanPanel` 自己用捕获阶段拦 Enter），刻意不在这里挡——否则
  // 浮层开着时 ⌘Z / ⌘1 / Space 会全部失效，而它本来只该抢 Enter。
  if (fillerPanel.open) return '清理句首语气词';
  if (typeof document !== 'undefined' && document.querySelector('.ui-sheet-backdrop')) {
    return '弹窗';
  }
  return '';
}

export function hasBlockingModalOpen(extra = false): boolean {
  return Boolean(blockingModalReason(extra));
}
