/**
 * 全局资产实时同步的纯逻辑辅助函数（零 Svelte runes / DOM 依赖，供 node --test 直接单测）。
 */

export type AssetDomain = 'lexicon' | 'style' | 'prompts' | 'glossary_global';

export type AssetVersionMap = Partial<Record<AssetDomain, string>>;

export const ASSET_DOMAINS: readonly AssetDomain[] = [
  'lexicon',
  'style',
  'prompts',
  'glossary_global',
] as const;

export function normalizeAssetDomain(raw: unknown): AssetDomain | null {
  if (typeof raw !== 'string') return null;
  const key = raw.trim();
  if ((ASSET_DOMAINS as readonly string[]).includes(key)) {
    return key as AssetDomain;
  }
  return null;
}

export function assetDomainForView(view: string): AssetDomain | null {
  switch (view) {
    case 'lexicon':
      return 'lexicon';
    case 'style':
      return 'style';
    case 'prompts':
      return 'prompts';
    case 'glossary':
      return 'glossary_global';
    default:
      return null;
  }
}

export function diffAssetVersions(
  prev: AssetVersionMap | null,
  next: AssetVersionMap,
): AssetDomain[] {
  if (prev === null) return [];
  const changed: AssetDomain[] = [];
  for (const domain of ASSET_DOMAINS) {
    const nextVal = next[domain];
    if (nextVal !== undefined && nextVal !== prev[domain]) {
      changed.push(domain);
    }
  }
  return changed;
}

export function shouldRunCooldown(lastAt: number, now: number, cooldownMs: number): boolean {
  if (cooldownMs <= 0) return true;
  if (lastAt <= 0) return true;
  return now - lastAt >= cooldownMs;
}
