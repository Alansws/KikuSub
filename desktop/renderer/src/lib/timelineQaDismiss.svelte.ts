/**
 * 时间轴体检「忽略此条」的响应式状态包装（持久化至 localStorage，不污染字幕历史栈）。
 */
import {
  TIMELINE_DISMISS_STORAGE_KEY,
  addDismissedId,
  clearMediaDismissed,
  parseDismissStore,
  removeDismissedId,
  serializeDismissStore,
  type DismissStore,
} from './timelineQaDismiss';

function loadStore(): DismissStore {
  if (typeof localStorage === 'undefined') return {};
  try {
    return parseDismissStore(localStorage.getItem(TIMELINE_DISMISS_STORAGE_KEY));
  } catch {
    return {};
  }
}

function saveStore(store: DismissStore): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(TIMELINE_DISMISS_STORAGE_KEY, serializeDismissStore(store));
  } catch {
    /* 隐私模式 / 配额满忽略 */
  }
}

export const timelineQaDismiss = $state<{ store: DismissStore }>({
  store: loadStore(),
});

export function mediaDismissKey(media?: { path?: string; id?: string } | null): string {
  return String(media?.path || media?.id || '');
}

export function dismissedSetFor(mediaKey: string): ReadonlySet<string> {
  if (!mediaKey) return new Set();
  return new Set(timelineQaDismiss.store[mediaKey] ?? []);
}

export function isTimelineIssueDismissed(mediaKey: string, issueId: string): boolean {
  if (!mediaKey || !issueId) return false;
  return (timelineQaDismiss.store[mediaKey] ?? []).includes(issueId);
}

export function dismissTimelineIssue(mediaKey: string, issueId: string): void {
  if (!mediaKey || !issueId) return;
  timelineQaDismiss.store = addDismissedId(timelineQaDismiss.store, mediaKey, issueId);
  saveStore(timelineQaDismiss.store);
}

export function restoreTimelineIssue(mediaKey: string, issueId: string): void {
  if (!mediaKey || !issueId) return;
  timelineQaDismiss.store = removeDismissedId(timelineQaDismiss.store, mediaKey, issueId);
  saveStore(timelineQaDismiss.store);
}

export function restoreAllTimelineIssues(mediaKey: string): void {
  if (!mediaKey) return;
  timelineQaDismiss.store = clearMediaDismissed(timelineQaDismiss.store, mediaKey);
  saveStore(timelineQaDismiss.store);
}
