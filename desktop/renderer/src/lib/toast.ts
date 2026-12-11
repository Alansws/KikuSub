/**
 * 一次性提示（toast）的状态机 —— 从 `store.svelte.ts` 抽出来（2026-12-09）。
 *
 * 为什么抽：store 有行数预算（红线 11，只许变短），而 toast 需要「可带一枚动作
 * 按钮」——为了不让检查器里挂一张常驻的「已导出 …wav」结果卡片（用户明确否掉：
 * 那是低频信息，不该长期吃掉纵向空间），成功反馈改走这条一次性提示。
 *
 * 状态仍是 `app.toast` / `app.toastKind` / `app.toastAction`（同在 store 的
 * `app` 对象里，渲染层照旧直接读），这里只放**计时**与**动作执行**这两段逻辑。
 * 零 Svelte runes：`node --test` 可以直接覆盖计时与幂等行为。
 */

/**
 * 提示文案的净化：桌面端零 emoji（旧内核的提示里带表情），并折叠多余空白。
 *
 * 从 `store.svelte.ts` 搬来（红线 11：store 只许变短）。放在这里是因为
 * 「提示长什么样」本来就属于 toast 模块，`node --test` 也能直接覆盖。
 */
const EMOJI_RE = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]/gu;

export function cleanToastText(message: string): string {
  return String(message ?? '')
    .replace(EMOJI_RE, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

/** 浏览器 / Electron 渲染层的计时器适配（测试里换成假时钟时不用改 store）。 */
export const toastSetTimer = (fn: () => void, ms: number): number => window.setTimeout(fn, ms);
export const toastClearTimer = (id: number | undefined): void => {
  if (id !== undefined) clearTimeout(id);
};

/** 带动作按钮时的停留时间：要够用户看清并点得到。 */
export const TOAST_ACTION_MS = 6000;
/** 普通提示 / 报错的停留时间。 */
export const TOAST_ERROR_MS = 6000;
export const TOAST_PLAIN_MS = 3200;

export interface ToastAction {
  label: string;
  run: () => void;
}

/** toast 的最小宿主接口：测试里换成假对象即可。 */
export interface ToastHost {
  toast: string;
  toastKind: 'info' | 'warn' | 'error';
  toastAction: ToastAction | null;
}

export interface ToastHandle {
  show(message: string, kind: 'info' | 'warn' | 'error', action?: ToastAction | null): void;
  runAction(): void;
  /** 组件卸载 / 换会话时清掉在途计时。 */
  dispose(): void;
}

/**
 * 建一个 toast 控制器。
 *
 * @param host 真正的状态宿主（生产里是 `app`）
 * @param setTimer 注入的计时器（生产里是 `window.setTimeout`，测试里用假实现）
 * @param clearTimer 注入的清除器
 * @param plain 文案清洗（去掉旧内核提示里带的 emoji / 多余空白）
 */
export function createToast(
  host: ToastHost,
  setTimer: (fn: () => void, ms: number) => number,
  clearTimer: (id: number | undefined) => void,
  plain: (message: string) => string = (m) => String(m ?? '').trim(),
): ToastHandle {
  let timer: number | undefined;

  const stop = () => {
    clearTimer(timer);
    timer = undefined;
  };

  return {
    show(message, kind, action = null) {
      host.toast = plain(message);
      host.toastKind = kind;
      host.toastAction = action;
      stop();
      const ms = action || kind === 'error' ? TOAST_ACTION_MS : TOAST_PLAIN_MS;
      timer = setTimer(() => {
        host.toast = '';
        host.toastAction = null;
        timer = undefined;
      }, ms);
    },
    runAction() {
      const action = host.toastAction;
      host.toast = '';
      host.toastAction = null;
      stop();
      try {
        action?.run();
      } catch {
        /* 动作失败不该再弹一条错误；它的失败已经由动作自己处理 */
      }
    },
    dispose: stop,
  };
}
