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
  /** 退出全屏时的纯黑溶解幕：'hold'（遮住缩窗/bounds 还原/vibrancy 重建）→ 'fade'（180ms 淡出）→ 'idle' */
  exitVeil: 'idle' as 'idle' | 'hold' | 'fade',
});

const HUD_IDLE_MS = 2500;
const EXIT_VEIL_FADE_MS = 180;
let hudTimer: ReturnType<typeof setTimeout> | null = null;
let veilTimer: ReturnType<typeof setTimeout> | null = null;
let transitioning = false;

function nextFrame(): Promise<void> {
  return new Promise((r) =>
    typeof requestAnimationFrame === 'function' ? requestAnimationFrame(() => r()) : setTimeout(r, 16),
  );
}

function clearHudTimer(): void {
  if (hudTimer !== null) {
    clearTimeout(hudTimer);
    hudTimer = null;
  }
}

function clearVeilTimer(): void {
  if (veilTimer !== null) {
    clearTimeout(veilTimer);
    veilTimer = null;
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

function blurActiveControl(): void {
  if (typeof document === 'undefined') return;
  const active = document.activeElement as HTMLElement | null;
  if (active && active !== document.body && typeof active.blur === 'function') {
    active.blur();
  }
}

/**
 * 将 `.frame` 容器切入全屏；Electron 桌面环境走 Simple Fullscreen 零闪屏，否则回退 HTML5 / 剧场全屏。
 */
export async function enterStageFullscreen(el: HTMLElement | null): Promise<void> {
  if (!el || transitioning) return;
  transitioning = true;
  try {
    clearHudTimer();
    clearVeilTimer();
    stageFullscreen.exitVeil = 'idle';
    blurActiveControl();
    stageFullscreen.hudVisible = true;
    stageFullscreen.active = true;
    stageFullscreen.fallback = false;
    await nextFrame();
    await nextFrame();

    if (typeof window !== 'undefined' && typeof window.kikusub?.setStageFullscreen === 'function') {
      try {
        const res = await window.kikusub.setStageFullscreen(true);
        stageFullscreen.fallback = !res?.simple;
      } catch {
        stageFullscreen.fallback = true;
      }
      window.focus?.();
      return;
    }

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
  } finally {
    transitioning = false;
  }
}

/**
 * 退出全屏（Simple Fullscreen、原生或剧场降级态），并用纯黑溶解幕平滑过渡回工作台。
 */
export async function exitStageFullscreen(): Promise<void> {
  if (transitioning) return;
  transitioning = true;
  try {
    clearHudTimer();
    clearVeilTimer();
    blurActiveControl();
    if (typeof window !== 'undefined' && typeof window.kikusub?.setStageFullscreen === 'function') {
      // 1. 先铺满一层纯黑溶解幕（与当前全屏黑底无接缝），把缩窗、Raycast Maximize bounds 还原、
      //    vibrancy 重建与常规工作台首帧布局全部藏在黑幕后面。
      stageFullscreen.exitVeil = 'hold';
      await nextFrame();
      try {
        await window.kikusub.setStageFullscreen(false);
      } catch {
        // 忽略主进程退出异常，确保状态复位
      }
      stageFullscreen.active = false;
      stageFullscreen.fallback = false;
      stageFullscreen.hudVisible = true;
      // 2. 等常规工作台（含恢复后的 vibrancy）完整落帧后再开始 180ms 平滑淡出，
      //    消除亮色模式下 0%→100% 瞬间白闪刺眼感。
      await nextFrame();
      await nextFrame();
      stageFullscreen.exitVeil = 'fade';
      window.focus?.();
      veilTimer = setTimeout(() => {
        veilTimer = null;
        if (stageFullscreen.exitVeil === 'fade') {
          stageFullscreen.exitVeil = 'idle';
        }
      }, EXIT_VEIL_FADE_MS + 40);
      return;
    }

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
    stageFullscreen.exitVeil = 'idle';
    if (typeof window !== 'undefined') {
      window.focus?.();
    }
  } finally {
    transitioning = false;
  }
}

/**
 * 切换全屏态。
 */
export async function toggleStageFullscreen(el?: HTMLElement | null): Promise<void> {
  const target =
    el ?? (typeof document !== 'undefined' ? document.querySelector<HTMLElement>('.stage .player .frame') : null);
  if (stageFullscreen.active) {
    await exitStageFullscreen();
  } else {
    await enterStageFullscreen(target);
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
