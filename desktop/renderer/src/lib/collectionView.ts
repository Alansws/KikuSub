/**
 * 作品集视图纯函数（零 runes、零 `.svelte.ts` 导入）。
 */

import type { CollectionItem } from './collectionApi';

export function normalizePathNfc(path: string): string {
  return String(path || '').normalize('NFC');
}

export function collectCollectionMediaPaths(collections: readonly CollectionItem[]): Set<string> {
  const out = new Set<string>();
  for (const col of collections) {
    for (const member of col.members ?? []) {
      const norm = normalizePathNfc(member.media_path);
      if (norm) out.add(norm);
    }
  }
  return out;
}

export function filterLooseRecents<T extends { path: string }>(
  recents: readonly T[],
  collections: readonly CollectionItem[],
): T[] {
  const inCollection = collectCollectionMediaPaths(collections);
  if (!inCollection.size) return [...recents];
  return recents.filter((item) => !inCollection.has(normalizePathNfc(item.path)));
}

export function mergeProbePaths(
  recents: readonly { path: string }[],
  collections: readonly CollectionItem[],
): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  const push = (raw: string) => {
    const trimmed = String(raw || '').trim();
    if (!trimmed) return;
    const norm = normalizePathNfc(trimmed);
    if (seen.has(norm)) return;
    seen.add(norm);
    out.push(trimmed);
  };
  for (const r of recents) push(r.path);
  for (const col of collections) {
    for (const m of col.members ?? []) {
      push(m.media_path);
    }
  }
  return out;
}

export function filterCollections(
  collections: readonly CollectionItem[],
  query: string,
): CollectionItem[] {
  const q = normalizePathNfc(query).trim().toLowerCase();
  if (!q) return [...collections];
  return collections.filter((col) => {
    const headerHay = normalizePathNfc(
      `${col.name} ${col.root_dir} ${col.style_profile_name} ${col.notes}`,
    ).toLowerCase();
    if (headerHay.includes(q)) return true;
    return (col.members ?? []).some((m) =>
      normalizePathNfc(`${m.name} ${m.media_path}`).toLowerCase().includes(q),
    );
  });
}

export function defaultExpandedCollectionIds(
  collections: readonly CollectionItem[],
  currentMediaPath: string,
): Record<string, boolean> {
  const cur = normalizePathNfc(currentMediaPath);
  const out: Record<string, boolean> = {};
  if (!cur) return out;
  for (const col of collections) {
    if ((col.members ?? []).some((m) => normalizePathNfc(m.media_path) === cur)) {
      out[col.collection_id] = true;
    }
  }
  return out;
}

export function formatCollectionSummary(col: CollectionItem): string {
  const total = col.track_count ?? col.members?.length ?? 0;
  const parts = [`${total} 轨`];
  if (col.transcribed_count > 0) {
    parts.push(`${col.transcribed_count}/${total} 已转写`);
  }
  if (col.translated_count > 0) {
    parts.push(`${col.translated_count}/${total} 已译`);
  }
  if (col.transcribed_count === 0 && col.translated_count === 0) {
    parts.push('未开始');
  }
  return parts.join(' · ');
}
