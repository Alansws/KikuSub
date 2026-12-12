/**
 * AI 润色页的两个子页签（「只改文字 / 重排断句」）的**纯逻辑**。
 *
 * 为什么单独一层：`views/AiPolishPage.svelte` 的两个子页签共用同一个视图槽
 * （`app.view` 取 `'polish' | 'reshape'`），而侧栏只有一个「AI 润色」入口。
 * 侧栏与 ⌘5 都把它当成「打开 AI 润色」，于是每次点击都落回 `'polish'`——
 * 用户在重排断句里改到一半，切去核对台看一眼，再点回来就被扔回「只改文字」，
 * 得重新点一次子页签（现场反馈 2026-12-12）。
 *
 * 这里只做三件不需要 runes 的事：键名、归一化、从注入的 storage 读。
 * 带 `$state` 的 `aiTab` 与「打开 AI 润色」的动作在 `aiTab.svelte.ts`，
 * 本文件因此可以被 `desktop/test/aiTab.test.mjs` 用 `node --test` 直接加载。
 */

export type AiTab = 'polish' | 'reshape';

/** localStorage 键。换名等于把老用户的记忆清零，所以写死在这里、不许各处分叉。 */
export const AI_TAB_KEY = 'kikusub.aiTab';

/** 默认子页签：冷启动 / 值坏掉时都落回「只改文字」（它是这一页的主线）。 */
export const DEFAULT_AI_TAB: AiTab = 'polish';

/** 任何外部值（localStorage / 旧版本 / 手改）都收敛成两个合法值之一。 */
export function normalizeAiTab(value: unknown): AiTab {
  return value === 'reshape' ? 'reshape' : DEFAULT_AI_TAB;
}

/**
 * 从注入的 storage 读一次记忆。
 *
 * `get` 而不是直接读 `localStorage`：`node --test` 里没有 localStorage，
 * 而且读失败（隐私模式 / 配额）不该让整页起不来。
 */
export function readStoredAiTab(get: (key: string) => string | null): AiTab {
  try {
    return normalizeAiTab(get(AI_TAB_KEY));
  } catch {
    return DEFAULT_AI_TAB;
  }
}

/** 侧栏高亮与快捷键路由共用：这两个视图属于同一个「AI 润色」入口。 */
export function isAiView(view: string): boolean {
  return view === 'polish' || view === 'reshape';
}
