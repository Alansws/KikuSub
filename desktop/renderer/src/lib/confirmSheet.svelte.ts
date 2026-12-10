/**
 * 全局异步 confirmSheet —— 渲染线程不阻塞的确认入口。
 *
 * UI 宿主是 `components/ConfirmSheetHost.svelte`，由 main.ts 独立挂载；
 * store / 设置动作 / 页面都可以直接 await，不依赖 App.svelte 的视图生命周期。
 */
import {
  type ConfirmSheetOptions,
  type ConfirmSheetRequest,
  type ConfirmSheetState,
} from './confirmSheetQueue';

export interface ConfirmSheetHostController {
  show: (request: ConfirmSheetRequest) => ConfirmSheetState | null;
  confirm: () => boolean;
  cancel: () => boolean;
}

let host: ConfirmSheetHostController | null = null;

export function mountConfirmSheetHost(next: ConfirmSheetHostController) {
  host = next;
  return () => {
    if (host === next) host = null;
  };
}

export function confirmSheet(options: ConfirmSheetOptions): Promise<boolean> {
  let resolve!: (confirmed: boolean) => void;
  const promise = new Promise<boolean>((done) => {
    resolve = done;
  });
  if (!host) {
    // 宿主尚未挂载时不弹原生框，也不会静默放行破坏性动作。
    resolve(false);
    return promise;
  }
  const request: ConfirmSheetRequest = {
    title: options.title,
    message: options.message,
    confirmLabel: options.confirmLabel,
    destructive: options.destructive,
    resolve,
    promise,
  };
  if (!host.show(request)) resolve(false);
  return promise;
}
