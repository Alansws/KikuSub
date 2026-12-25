/**
 * 工作台模块开关的**纯逻辑**（零 runes）。
 *
 * 当前管理：「个人词库」学习模块的一键静音（不删除任何本地数据）。
 */

export interface ModulePrefs {
  lexiconEnabled: boolean;
}

export const MODULE_PREFS_KEY = 'kikusub.modulePrefs.v1';

export const DEFAULT_MODULE_PREFS: ModulePrefs = {
  lexiconEnabled: true,
};

export function normalizeModulePrefs(raw: unknown): ModulePrefs {
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_MODULE_PREFS };
  const rec = raw as Record<string, unknown>;
  return {
    lexiconEnabled: typeof rec.lexiconEnabled === 'boolean' ? rec.lexiconEnabled : true,
  };
}

export function readStoredModulePrefs(get: (key: string) => string | null): ModulePrefs {
  try {
    const text = get(MODULE_PREFS_KEY);
    if (!text) return { ...DEFAULT_MODULE_PREFS };
    return normalizeModulePrefs(JSON.parse(text));
  } catch {
    return { ...DEFAULT_MODULE_PREFS };
  }
}

export function serializeModulePrefs(prefs: ModulePrefs): string {
  return JSON.stringify(normalizeModulePrefs(prefs));
}
