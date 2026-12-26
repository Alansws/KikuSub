/**
 * 核对台监看画面全屏状态机（2026-12-18）。
 *
 * 优先调用原生 Fullscreen API（对 `.frame` 容器进入全屏，不卸载 `<video>`）；
 * 若原生请求失败或处于无头截图环境（`document.fullscreenElement !== el`），
 * 自动降级为 CSS 剧场全屏（`fallback = true`，`.frame.is-fullscreen` 铺满视口）。
 */

import { flushDeferredWaveformPaint } from './waveformCanvas';

export const stageFullscreen = $state({
  active: false,
  fallback: false,
  hudVisible: true,
  /** 触控板关键帧擦洗期间暂挂全屏自动显隐同步，防止控制条与光标闪烁抢镜。 */
  scrubbing: false,
  /** 退出全屏时的纯黑溶解幕：'hold'（遮住缩窗/bounds 还原/vibrancy 重建）→ 'fade'（90ms 轻快淡出）→ 'idle' */
  exitVeil: 'idle' as 'idle' | 'hold' | 'fade',
});

const HUD_IDLE_MS = 2500;
const HUD_WAKE_DISTANCE_PX = 6;
const HUD_VISIBLE_RENEW_PX = 2;
const EXIT_VEIL_FADE_MS = 90;
let hudTimer: ReturnType<typeof setTimeout> | null = null;
let veilTimer: ReturnType<typeof setTimeout> | null = null;
let transitioning = false;
let pendingDesired: boolean | null = null;
let lastTargetEl: HTMLElement | null = null;
let hudHeld = false;
let lastPointerPos: { x: number; y: number } | null = null;
let wakeAccumPx = 0;
let lastPlayingState = false;

function syncFullscreenDomFlag(active: boolean): void {
  if (typeof document === 'undefined') return;
  if (active) {
    document.documentElement.dataset.stageFullscreen = '1';
  } else {
    delete document.documentElement.dataset.stageFullscreen;
  }
}

function dismissOpenPopovers(): void {
  if (typeof document === 'undefined' || !document.body) return;
  const evt =
    typeof PointerEvent === 'function'
      ? new PointerEvent('pointerdown', { bubbles: true })
      : new MouseEvent('pointerdown', { bubbles: true });
  document.body.dispatchEvent(evt);
}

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

function resetPointerTracking(): void {
  lastPointerPos = null;
  wakeAccumPx = 0;
}

function showFullscreenHud(): void {
  const wasHidden = !stageFullscreen.hudVisible;
  stageFullscreen.hudVisible = true;
  if (wasHidden) {
    void nextFrame().then(() => {
      if (stageFullscreen.active && stageFullscreen.hudVisible && typeof window !== 'undefined') {
        window.kikusub?.syncFullscreenCursor?.();
      }
    });
  }
}

function scheduleHudAutoHide(): void {
  clearHudTimer();
  if (!stageFullscreen.active || hudHeld) return;
  hudTimer = setTimeout(() => {
    hudTimer = null;
    if (stageFullscreen.active && !hudHeld) {
      stageFullscreen.hudVisible = false;
      wakeAccumPx = 0;
    }
  }, HUD_IDLE_MS);
}

/**
 * 悬停或拖动 HUD 时锁定可见态，阻止移动事件重启 2.5s 自动隐藏计时器。
 */
export function holdFullscreenHud(): void {
  hudHeld = true;
  wakeAccumPx = 0;
  showFullscreenHud();
  clearHudTimer();
}

/**
 * 释放 HUD 悬停锁，并按当前播放状态恢复自动隐藏计时。
 */
export function releaseFullscreenHud(playing: boolean): void {
  hudHeld = false;
  pingFullscreenHud(playing);
}

/**
 * 刷新全屏 HUD 显隐：播放中静止 2.5s 后自动淡出；暂停或悬停锁定时保持常驻。
 */
export function pingFullscreenHud(playing: boolean): void {
  lastPlayingState = playing;
  if (!stageFullscreen.active) return;
  wakeAccumPx = 0;
  showFullscreenHud();
  clearHudTimer();
  if (hudHeld || !playing) return;
  scheduleHudAutoHide();
}

/**
 * 同步播放/暂停态到全屏 HUD 状态机：
 * - 暂停态：立即常驻显示控制条与光标；
 * - 播放态：若当前可见且未悬停锁定，启动 2.5s 自动隐藏倒计时（已隐藏则保持隐藏）。
 */
export function syncFullscreenPlayingState(playing: boolean): void {
  if (stageFullscreen.scrubbing) return;
  lastPlayingState = playing;
  if (!stageFullscreen.active) return;
  if (!playing) {
    wakeAccumPx = 0;
    showFullscreenHud();
    clearHudTimer();
    return;
  }
  if (!hudHeld && stageFullscreen.hudVisible) {
    scheduleHudAutoHide();
  }
}

/**
 * 统一汇入 DOM `pointermove` 与主进程 OS 级光标桥接事件：
 * - 同坐标（<0.5px）自动去重；
 * - 隐藏态需累计移动 ≥ 6px 才唤醒，过滤微抖动；
 * - 可见态移动 ≥ 2px 续期自动隐藏计时。
 */
export function notifyFullscreenPointerMove(x: number, y: number, playing: boolean): void {
  lastPlayingState = playing;
  if (!stageFullscreen.active) return;
  if (!Number.isFinite(x) || !Number.isFinite(y)) return;
  if (lastPointerPos === null) {
    lastPointerPos = { x, y };
    return;
  }
  const dist = Math.hypot(x - lastPointerPos.x, y - lastPointerPos.y);
  if (dist < 0.5) return;
  lastPointerPos = { x, y };

  if (!stageFullscreen.hudVisible) {
    wakeAccumPx += dist;
    if (wakeAccumPx >= HUD_WAKE_DISTANCE_PX) {
      wakeAccumPx = 0;
      pingFullscreenHud(playing);
    }
    return;
  }
  if (dist >= HUD_VISIBLE_RENEW_PX) {
    pingFullscreenHud(playing);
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
  if (el) lastTargetEl = el;
  if (!el) return;
  if (transitioning) {
    pendingDesired = true;
    return;
  }
  transitioning = true;
  try {
    clearHudTimer();
    clearVeilTimer();
    hudHeld = false;
    resetPointerTracking();
    stageFullscreen.exitVeil = 'idle';
    syncFullscreenDomFlag(true);
    dismissOpenPopovers();
    blurActiveControl();
    stageFullscreen.hudVisible = true;
    stageFullscreen.active = true;
    stageFullscreen.fallback = false;
    stageFullscreen.scrubbing = false;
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
      pingFullscreenHud(lastPlayingState);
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
    pingFullscreenHud(lastPlayingState);
  } finally {
    transitioning = false;
    if (pendingDesired === false && stageFullscreen.active) {
      pendingDesired = null;
      void exitStageFullscreen();
    } else if (pendingDesired === true) {
      pendingDesired = null;
    }
  }
}

/**
 * 退出全屏（Simple Fullscreen、原生或剧场降级态），并用纯黑溶解幕平滑过渡回工作台。
 */
export async function exitStageFullscreen(): Promise<void> {
  if (transitioning) {
    pendingDesired = false;
    return;
  }
  transitioning = true;
  try {
    clearHudTimer();
    clearVeilTimer();
    hudHeld = false;
    resetPointerTracking();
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
      stageFullscreen.scrubbing = false;
      syncFullscreenDomFlag(false);
      // 2. 等常规工作台首帧落盘后立刻补绘波形并以 90ms 轻快淡出，既消除亮色白闪，又不留黑屏停顿感。
      await nextFrame();
      flushDeferredWaveformPaint();
      stageFullscreen.exitVeil = 'fade';
      window.focus?.();
      veilTimer = setTimeout(() => {
        veilTimer = null;
        if (stageFullscreen.exitVeil === 'fade') {
          stageFullscreen.exitVeil = 'idle';
        }
      }, EXIT_VEIL_FADE_MS + 30);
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
    stageFullscreen.scrubbing = false;
    stageFullscreen.exitVeil = 'idle';
    syncFullscreenDomFlag(false);
    flushDeferredWaveformPaint();
    if (typeof window !== 'undefined') {
      window.focus?.();
    }
  } finally {
    transitioning = false;
    if (pendingDesired === true && !stageFullscreen.active) {
      pendingDesired = null;
      const target =
        lastTargetEl ??
        (typeof document !== 'undefined' ? document.querySelector<HTMLElement>('.stage .player .frame') : null);
      if (target) void enterStageFullscreen(target);
    } else if (pendingDesired === false) {
      pendingDesired = null;
    }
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
      syncFullscreenDomFlag(true);
      return;
    }
    if (!stageFullscreen.fallback && stageFullscreen.active) {
      clearHudTimer();
      hudHeld = false;
      resetPointerTracking();
      stageFullscreen.active = false;
      stageFullscreen.hudVisible = true;
      syncFullscreenDomFlag(false);
      flushDeferredWaveformPaint();
    }
  };
  document.addEventListener('fullscreenchange', onChange);
  return () => {
    document.removeEventListener('fullscreenchange', onChange);
  };
}
