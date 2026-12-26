/**
 * store → AI 工作区的单向桥。
 *
 * `cuesStore` / `projectLifecycle` 在应用快照 / 导出设置 checkpoint 时需要读写 AI diff 草稿，
 * 但 AI 状态住在 `aiWorkspace.svelte.ts`（1,681L），后者又依赖 store。
 * 保留这个 13 行零依赖桥可避免核对台冷启动急切加载 `aiWorkspace.svelte.ts`。
 */
export const aiBridge = {
  applyDraft: (_raw: Record<string, unknown> | null | undefined): void => {},
  currentDraft: (): Record<string, unknown> => ({}),
  reset: (): void => {},
};
