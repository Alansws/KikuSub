/**
 * 核对台监看画面全屏状态机（2026-12-18）。
 *
 * 优先调用原生 Fullscreen API（对 `.frame` 容器进入全屏，不卸载 `<video>`）；
 * 若原生请求失败或处于无头截图环境（`document.fullscreenElement !== el`），
 * 自动降级为 CSS 剧场全屏（`fallback = true`，`.frame.is-fullscreen` 铺满视口）。
 */

export const stageFullscreen = $state({
  active: false,
  fallback: false,
  hudVisible: true,
});

const HUD_IDLE_MS = 2500;
let hudTimer: ReturnType<typeof setTimeout> | null = null;

function clearHudTimer(): void {
  if (hudTimer !== null) {
    clearTimeout(hudTimer);
    hudTimer = null;
  }
}

/**
 * 刷新全屏 HUD 显隐：播放中静止 2.5s 后自动淡出；暂停时保持常驻。
 */
export function pingFullscreenHud(playing: boolean): void {
  if (!stageFullscreen.active) return;
  stageFullscreen.hudVisible = true;
  clearHudTimer();
  if (playing) {
    hudTimer = setTimeout(() => {
      hudTimer = null;
      if (stageFullscreen.active) {
        stageFullscreen.hudVisible = false;
      }
    }, HUD_IDLE_MS);
  }
}

/**
 * 将 `.frame` 容器切入全屏；原生不可用时无缝降级为剧场全屏。
 */
export async function enterStageFullscreen(el: HTMLElement | null): Promise<void> {
  if (!el) return;
  stageFullscreen.hudVisible = true;
  clearHudTimer();

  let nativeOk = false;
  if (typeof el.requestFullscreen === 'function') {
    try {
      await el.requestFullscreen();
      nativeOk = document.fullscreenElement === el;
    } catch {
      nativeOk = false;
    }
  }

  stageFullscreen.fallback = !nativeOk;
  stageFullscreen.active = true;
}

/**
 * 退出全屏（原生或剧场降级态），并清理 HUD 自动隐藏计时器。
 */
export async function exitStageFullscreen(): Promise<void> {
  clearHudTimer();
  if (typeof document !== 'undefined' && document.fullscreenElement) {
    try {
      await document.exitFullscreen();
    } catch {
      // 忽略原生退出异常，确保状态复位
    }
  }
  stageFullscreen.active = false;
  stageFullscreen.fallback = false;
  stageFullscreen.hudVisible = true;
}

/**
 * 切换全屏态。
 */
export async function toggleStageFullscreen(el: HTMLElement | null): Promise<void> {
  if (stageFullscreen.active) {
    await exitStageFullscreen();
  } else {
    await enterStageFullscreen(el);
  }
}

/**
 * 监听原生 `fullscreenchange`，保证用户通过系统手势或原生 Esc 退出后状态同步复位。
 */
export function bindFullscreenSync(el: HTMLElement | null): () => void {
  if (typeof document === 'undefined' || !el) return () => {};
  const onChange = () => {
    if (document.fullscreenElement === el) {
      stageFullscreen.fallback = false;
      stageFullscreen.active = true;
      return;
    }
    if (!stageFullscreen.fallback && stageFullscreen.active) {
      clearHudTimer();
      stageFullscreen.active = false;
      stageFullscreen.hudVisible = true;
    }
  };
  document.addEventListener('fullscreenchange', onChange);
  return () => {
    document.removeEventListener('fullscreenchange', onChange);
  };
}
