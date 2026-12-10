/**
 * 时间轴体检「忽略此条」的纯函数存储逻辑（零运行时依赖，`node --test` 可直接测试）。
 *
 * 语义：忽略属于视图偏好（类似质检已核对），按媒体指纹落盘在 `localStorage`，
 * 不污染 50 步字幕历史栈；支持随时按媒体查看已忽略项并恢复。
 */

export const TIMELINE_DISMISS_STORAGE_KEY = 'kikusub.timelineQaDismiss.v1';
const MAX_MEDIA_ENTRIES = 60;
const MAX_IDS_PER_MEDIA = 500;

export type DismissStore = Record<string, string[]>;

export function parseDismissStore(raw: string | null | undefined): DismissStore {
  if (!raw) return {};
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const out: DismissStore = {};
    for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
      if (!k || !Array.isArray(v)) continue;
      const clean = [
        ...new Set(v.filter((item): item is string => typeof item === 'string' && item.length > 0)),
      ].slice(-MAX_IDS_PER_MEDIA);
      if (clean.length) out[k] = clean;
    }
    return out;
  } catch {
    return {};
  }
}

export function serializeDismissStore(store: DismissStore): string {
  const entries = Object.entries(store).filter(([k, v]) => k && Array.isArray(v) && v.length > 0);
  const trimmed = entries.slice(-MAX_MEDIA_ENTRIES);
  return JSON.stringify(Object.fromEntries(trimmed));
}

export function addDismissedId(
  store: DismissStore,
  mediaKey: string,
  issueId: string,
): DismissStore {
  if (!mediaKey || !issueId) return store;
  const prev = store[mediaKey] ?? [];
  if (prev.includes(issueId)) return store;
  const nextIds = [...prev, issueId].slice(-MAX_IDS_PER_MEDIA);
  return { ...store, [mediaKey]: nextIds };
}

export function removeDismissedId(
  store: DismissStore,
  mediaKey: string,
  issueId: string,
): DismissStore {
  if (!mediaKey || !issueId) return store;
  const prev = store[mediaKey];
  if (!prev || !prev.includes(issueId)) return store;
  const nextIds = prev.filter((id) => id !== issueId);
  const copy = { ...store };
  if (nextIds.length) copy[mediaKey] = nextIds;
  else delete copy[mediaKey];
  return copy;
}

export function clearMediaDismissed(store: DismissStore, mediaKey: string): DismissStore {
  if (!mediaKey || !(mediaKey in store)) return store;
  const copy = { ...store };
  delete copy[mediaKey];
  return copy;
}
