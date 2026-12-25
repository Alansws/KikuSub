/**
 * 规范冲突检测（纯函数，零 runes）。
 *
 * 冲突优先级铁律：本片专名（硬约束） > 译法偏好（软偏好）。
 * 当「译文风格 › 译法偏好」里的日语原词命中当前工程专名表的 `canonical` 或任一 `alias` 时，
 * 只在界面给出只读提示，不拦截保存、不自动改写数据。
 */

export interface ConflictEntityLike {
  canonical: string;
  target?: string;
  aliases?: string[];
}

export interface SpecConflict {
  canonical: string;
  target: string;
  matchedBy: 'canonical' | 'alias';
}

function fold(raw: string | null | undefined): string {
  return String(raw ?? '')
    .trim()
    .replace(/\s+/g, '')
    .toLowerCase();
}

export function findGlossaryConflict(
  jp: string,
  entries: readonly ConflictEntityLike[],
): SpecConflict | null {
  const key = fold(jp);
  if (!key || !entries.length) return null;
  for (const entity of entries) {
    const canonical = String(entity.canonical ?? '').trim();
    if (canonical && fold(canonical) === key) {
      return {
        canonical,
        target: String(entity.target ?? '').trim(),
        matchedBy: 'canonical',
      };
    }
    for (const alias of entity.aliases ?? []) {
      if (fold(alias) === key) {
        return {
          canonical,
          target: String(entity.target ?? '').trim(),
          matchedBy: 'alias',
        };
      }
    }
  }
  return null;
}

export function conflictBadgeText(conflict: SpecConflict): string {
  return conflict.target
    ? `本片专名已规定 → ${conflict.target}，以专名为准`
    : '本片专名已规定正名，以专名为准';
}
