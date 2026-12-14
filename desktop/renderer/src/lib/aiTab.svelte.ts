/**
 * 「AI 润色」子页签记忆的**状态层**（纯逻辑在 `lib/aiTab.ts`）。
 *
 * 侧栏只有一个「AI 润色」入口，但它背后是两个视图（`polish` / `reshape`）。
 * 这个模块只做两件事：记住用户最后一次停在哪一页；让侧栏 / ⌘5 落回那一页。
 *
 * 为什么不写进 `store.svelte.ts`：那个文件有行数预算（红线 11），而这里只服务
 * 侧栏、⌘5 与 `AiPolishPage` 三处。反向依赖是单向的（本模块 import store，
 * store 不 import 本模块），不会成环。
 */

import { app, setView } from './store.svelte';
import { AI_TAB_KEY, normalizeAiTab, readStoredAiTab, type AiTab } from './aiTab';

function readNow(): AiTab {
  if (typeof localStorage === 'undefined') return normalizeAiTab(null);
  return readStoredAiTab((key) => localStorage.getItem(key));
}

/** 用户最后一次停在哪一页；冷启动从 localStorage 恢复。 */
export const aiTab = $state<{ value: AiTab }>({ value: readNow() });

/** 子页签切换时调一次（`AiPolishPage` 与 ⌘6 共用）。 */
export function rememberAiTab(value: AiTab): void {
  aiTab.value = value;
  try {
    localStorage.setItem(AI_TAB_KEY, value);
  } catch {
    /* 隐私模式 / 配额：记忆失败不影响本次会话 */
  }
}

/**
 * 「打开 AI 润色」= 回到用户上次停的那一页。
 *
 * 已经在目标页时直接返回：`setView()` 对同页自指也是 `return`，但那会让 MRU
 * 记一次「假切换」的念头落空——干脆在这里挡掉，语义更清楚（点侧栏 = 不重挂）。
 */
export function openAiPolish(): void {
  const target = aiTab.value;
  if (app.view === target) return;
  setView(target);
}
