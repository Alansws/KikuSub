/**
 * 工作台模块开关的响应式状态层（纯逻辑在 `lib/modulePrefs.ts`）。
 */

import { app, setView } from './store.svelte';
import {
  MODULE_PREFS_KEY,
  readStoredModulePrefs,
  serializeModulePrefs,
  type ModulePrefs,
} from './modulePrefs';

function readNow(): ModulePrefs {
  if (typeof localStorage === 'undefined') return { lexiconEnabled: true };
  return readStoredModulePrefs((key) => localStorage.getItem(key));
}

export const modulePrefs = $state<ModulePrefs>(readNow());

function persist(): void {
  try {
    localStorage.setItem(MODULE_PREFS_KEY, serializeModulePrefs(modulePrefs));
  } catch {
    /* 隐私模式 / 配额 */
  }
}

/**
 * 开关「个人词库」学习模块。
 * 关闭时不删除本地 `lexicon.json` / `lexicon_audio/`；若当前正好停在 `lexicon` 页，
 * 自动切回 `review`（有片）或 `import`（无片）。
 */
export function setLexiconEnabled(enabled: boolean): void {
  const next = Boolean(enabled);
  if (modulePrefs.lexiconEnabled === next) return;
  modulePrefs.lexiconEnabled = next;
  persist();
  if (!next && app.view === 'lexicon') {
    setView(app.media ? 'review' : 'import');
  }
}
