/**
 * 全局异步确认框的纯队列（不依赖 DOM / Svelte，node --test 直接覆盖）。
 *
 * 同时只展示一个 ModalSheet：后来的请求排队，当前请求结算后立即展示下一条。
 * 结算幂等，避免 Enter 与按钮点击把同一条 Promise resolve 两次。
 */
export interface ConfirmSheetOptions {
  title?: string;
  message: string;
  confirmLabel?: string;
  destructive?: boolean;
}

export interface ConfirmSheetRequest extends ConfirmSheetOptions {
  resolve: (confirmed: boolean) => void;
  /** ask 返回的原始 Promise；不得在队列里二次包装。 */
  promise: Promise<boolean>;
}

export interface ConfirmSheetState {
  title: string;
  message: string;
  confirmLabel: string;
  destructive: boolean;
}

export const DEFAULT_CONFIRM_TITLE = '确认操作';
export const DEFAULT_CONFIRM_LABEL = '确定';

export function normalizeConfirmRequest(request: ConfirmSheetRequest): ConfirmSheetState {
  return {
    title: request.title?.trim() || DEFAULT_CONFIRM_TITLE,
    message: request.message,
    confirmLabel: request.confirmLabel?.trim() || DEFAULT_CONFIRM_LABEL,
    destructive: request.destructive === true,
  };
}

export function createConfirmSheetQueue() {
  let pending: ConfirmSheetRequest[] = [];
  let current: ConfirmSheetRequest | null = null;

  const settle = (confirmed: boolean) => {
    const request = current;
    if (!request) return false;
    current = null;
    request.resolve(confirmed);
    return true;
  };

  return {
    /** 永不 reject；用户取消与阻断关闭都结算为 false。 */
    ask(request: ConfirmSheetRequest): Promise<boolean> {
      pending.push(request);
      return request.promise;
    },
    get active(): ConfirmSheetRequest | null {
      return current;
    },
    get size(): number {
      return pending.length + (current ? 1 : 0);
    },
    /** 取出下一条；没有则返回 null。 */
    take(): ConfirmSheetRequest | null {
      if (current) return current;
      current = pending.shift() ?? null;
      return current;
    },
    confirm() {
      return settle(true);
    },
    cancel() {
      return settle(false);
    },
    /** 宿主卸载时使用：清空未展示请求，并 false 结算当前请求。 */
    settleAllCancelled(): number {
      let count = this.cancel() ? 1 : 0;
      for (const request of pending) request.resolve(false);
      count += pending.length;
      pending = [];
      return count;
    },
  };
}
