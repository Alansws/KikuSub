/**
 * 核对台「拖完字幕条后自动弹出选区工具条」偏好的纯读写函数。
 *
 * 零 Svelte runes 依赖，供 `node --test` 直接加载测试。
 */

export const SELECT_AFTER_CUE_DRAG_KEY = 'kikusub.selectAfterCueDrag';

interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

/** 读取偏好：默认开启，仅当存储值为 `'0'` 时关闭。 */
export function readSelectAfterCueDrag(storage?: StorageLike | null): boolean {
  const store = storage ?? (typeof localStorage === 'undefined' ? null : localStorage);
  if (!store) return true;
  try {
    return store.getItem(SELECT_AFTER_CUE_DRAG_KEY) !== '0';
  } catch {
    return true;
  }
}

/** 写入偏好（隐私模式/配额满时静默忽略，不影响当次使用）。 */
export function saveSelectAfterCueDrag(enabled: boolean, storage?: StorageLike | null): void {
  const store = storage ?? (typeof localStorage === 'undefined' ? null : localStorage);
  if (!store) return;
  try {
    store.setItem(SELECT_AFTER_CUE_DRAG_KEY, enabled ? '1' : '0');
  } catch {
    /* ignore */
  }
}
