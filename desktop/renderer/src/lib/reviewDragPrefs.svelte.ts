/**
 * 核对台拖完字幕条后的选区反馈偏好（默认为开）。
 *
 * 纯界面偏好，与 `snapPrefs` 同层；不进工作区历史。
 */

import { readSelectAfterCueDrag, saveSelectAfterCueDrag } from './reviewDragPrefs';

export const reviewDragPrefs = $state({
  selectAfterDrag: readSelectAfterCueDrag(),
});

export function setSelectAfterCueDrag(enabled: boolean): void {
  reviewDragPrefs.selectAfterDrag = enabled;
  saveSelectAfterCueDrag(enabled);
}

export function toggleSelectAfterCueDrag(): void {
  setSelectAfterCueDrag(!reviewDragPrefs.selectAfterDrag);
}
