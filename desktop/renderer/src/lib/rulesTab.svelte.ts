/**
 * 「译制规范」子页签记忆的状态层（纯逻辑在 `lib/rulesTab.ts`）。
 *
 * 单向依赖 `store.svelte.ts`，不修改 `store.svelte.ts` 行数预算。
 */

import { app, setView } from './store.svelte';
import { RULES_TAB_KEY, normalizeRulesTab, readStoredRulesTab, type RulesTab } from './rulesTab';

function readNow(): RulesTab {
  if (typeof localStorage === 'undefined') return normalizeRulesTab(null);
  return readStoredRulesTab((key) => localStorage.getItem(key));
}

export const rulesTab = $state<{ value: RulesTab }>({ value: readNow() });

export function rememberRulesTab(value: RulesTab): void {
  if (rulesTab.value === value) return;
  rulesTab.value = value;
  try {
    localStorage.setItem(RULES_TAB_KEY, value);
  } catch {
    /* 隐私模式 / 配额：记忆失败不影响本次会话 */
  }
}

/** 打开「译制规范」：落回用户上次停的那一个子页签。 */
export function openRulesHub(): void {
  const target = rulesTab.value;
  if (app.view === target) return;
  setView(target);
}
