/**
 * 「译制规范」工作区（本片专名 / 译文风格 / 提示词模板）的**纯逻辑**。
 *
 * 与 `lib/aiTab.ts` 同构：三个子视图仍保留各自的路由 key（`glossary` / `style` / `prompts`），
 * 侧栏只展示一个「译制规范」（⌘0）入口，并记住用户上次停在哪一个子页签。
 *
 * 老用户首次升级时若还没有 `kikusub.rulesTab`，但存在 `kikusub.styleProfile`，
 * 说明其此前用过「风格校准库（⌘0）」，自动回落 `'style'` 以不断肌肉记忆；
 * 否则默认落 `'glossary'`（本片专名）。
 */

export type RulesTab = 'glossary' | 'style' | 'prompts';

export const RULES_TAB_KEY = 'kikusub.rulesTab';
export const STYLE_PROFILE_KEY = 'kikusub.styleProfile';
export const DEFAULT_RULES_TAB: RulesTab = 'glossary';

export function isRulesView(view: string): view is RulesTab {
  return view === 'glossary' || view === 'style' || view === 'prompts';
}

export function normalizeRulesTab(value: unknown): RulesTab {
  if (value === 'glossary' || value === 'style' || value === 'prompts') return value;
  return DEFAULT_RULES_TAB;
}

/**
 * 从注入的 storage 同步读取上次停的子页签。
 * `get` 可注入，方便 `node --test` 单测，且异常不阻断启动。
 */
export function readStoredRulesTab(get: (key: string) => string | null): RulesTab {
  try {
    const raw = get(RULES_TAB_KEY);
    if (raw === 'glossary' || raw === 'style' || raw === 'prompts') {
      return raw;
    }
    if (get(STYLE_PROFILE_KEY) != null) {
      return 'style';
    }
    return DEFAULT_RULES_TAB;
  } catch {
    return DEFAULT_RULES_TAB;
  }
}
