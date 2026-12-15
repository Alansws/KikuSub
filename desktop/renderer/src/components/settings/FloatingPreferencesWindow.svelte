<script lang="ts">
  /**
   * 独立悬空、可自由拖动的 macOS 偏好设置浮动窗口（860×600）。
   *
   * 保持单 Electron BrowserWindow 架构以兼容全部无窗口回归脚本，
   * 浮于当前工作区上方且无全屏遮罩阻挡，可拖到一侧边看边调参数。
   */
  import { onDestroy, untrack } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import SettingsView from '../../views/SettingsView.svelte';
  import { portal } from '../../lib/portal';
  import { clampFloatBox, parseFloatBox, type FloatBox, type FloatBoxOptions } from '../../lib/floatBox';
  import { closeSettings, settingsNav } from '../../lib/settings/nav.svelte';

  // v2：默认尺寸从 720×620 放大到 860×600；旧位置/尺寸不沿用，避免首次打开仍是小窗。
  const STORAGE_KEY = 'kikusub.prefsWindow.v2';
  // minW 从 540 提到 600（2026-12-09）：设置页那时加了第 5 个页签「个人词库」，
  // 540 下任何 5 项组合都会挤（现状 4 页签在 540 也已经差 4px，属于既有隐患，
  // 顺手收口）。600 下前两项缩成「引擎」「外观」后余 4.6px，720（默认）余 22.6px。
  // 更窄的情况由 `.set-nav` 的 `overflow-x: auto` 兜底。详见执行方案 §2.4。
  const BOX_OPTIONS: FloatBoxOptions = {
    margin: 16,
    minW: 600,
    minH: 440,
    preferredW: 860,
    preferredH: 600,
  };

  function viewport() {
    if (typeof window === 'undefined') return { w: 1440, h: 900 };
    return { w: window.innerWidth, h: window.innerHeight };
  }

  function centeredBox(): FloatBox {
    const vp = viewport();
    const w = Math.min(860, Math.max(600, vp.w - 32));
    const h = Math.min(600, Math.max(440, vp.h - 64));
    return clampFloatBox(
      {
        x: Math.round((vp.w - w) / 2),
        // 下限 56：避开主顶栏 48px（--topbar-h）的 -webkit-app-region: drag 命中带。
        y: Math.round(Math.max(56, (vp.h - h) / 2)),
        w,
        h,
      },
      vp,
      BOX_OPTIONS,
    );
  }

  function loadBox(): FloatBox {
    if (typeof localStorage === 'undefined') return centeredBox();
    return parseFloatBox(localStorage.getItem(STORAGE_KEY), viewport(), BOX_OPTIONS) ?? centeredBox();
  }

  let winEl = $state<HTMLElement | null>(null);
  let box = $state<FloatBox>(loadBox());
  let dragState = $state<{ sx: number; sy: number; x: number; y: number } | null>(null);
  let resizeState = $state<{ sx: number; sy: number; w: number; h: number } | null>(null);

  const dragging = $derived(Boolean(dragState));
  const resizing = $derived(Boolean(resizeState));
  const winStyle = $derived(`left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px;`);

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(box));
    } catch {
      /* ignore */
    }
  }

  function resetCenter() {
    box = centeredBox();
    persist();
  }

  let activeCleanup: (() => void) | null = null;

  function startPointerTrack(kind: 'drag' | 'resize', sx: number, sy: number) {
    activeCleanup?.();
    if (kind === 'drag') {
      dragState = { sx, sy, x: box.x, y: box.y };
    } else {
      resizeState = { sx, sy, w: box.w, h: box.h };
    }
    const move = (e: PointerEvent) => {
      const cur = untrack(() => box);
      const vp = viewport();
      if (dragState) {
        box = clampFloatBox(
          {
            ...cur,
            x: dragState.x + e.clientX - dragState.sx,
            y: dragState.y + e.clientY - dragState.sy,
          },
          vp,
          BOX_OPTIONS,
        );
      } else if (resizeState) {
        box = clampFloatBox(
          {
            ...cur,
            w: resizeState.w + e.clientX - resizeState.sx,
            h: resizeState.h + e.clientY - resizeState.sy,
          },
          vp,
          BOX_OPTIONS,
        );
      }
    };
    const up = () => {
      activeCleanup?.();
      activeCleanup = null;
      dragState = null;
      resizeState = null;
      persist();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    activeCleanup = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
  }

  onDestroy(() => {
    activeCleanup?.();
    activeCleanup = null;
  });

  function onTitlePointerDown(e: PointerEvent) {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button')) return;
    e.preventDefault();
    startPointerTrack('drag', e.clientX, e.clientY);
  }

  function onTitleDblClick(e: MouseEvent) {
    if ((e.target as HTMLElement | null)?.closest('button')) return;
    resetCenter();
  }

  function onResizePointerDown(e: PointerEvent) {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    startPointerTrack('resize', e.clientX, e.clientY);
  }

  $effect(() => {
    if (!settingsNav.open) return;
    box = clampFloatBox(untrack(() => box), viewport(), BOX_OPTIONS);
    const onResize = () => {
      box = clampFloatBox(box, viewport(), BOX_OPTIONS);
      persist();
    };
    // 捕获阶段监听：点浮窗外空白即收起；排除内部弹出层与设置开关按钮
    // （否则 pointerdown 关窗后，同一手势的 click 又把设置打开，形成闪关竞态）。
    const onOutsidePointerDown = (e: PointerEvent) => {
      if (e.button !== 0) return;
      const target = e.target as Node | null;
      if (!target || winEl?.contains(target)) return;
      if (
        target instanceof Element &&
        target.closest(
          '.ui-pop, .ui-tip, .ui-sheet-backdrop, .tts-modal-root, .vd, .vd-backdrop, [data-settings-toggle]',
        )
      ) {
        return;
      }
      closeSettings();
    };
    window.addEventListener('resize', onResize);
    window.addEventListener('pointerdown', onOutsidePointerDown, true);
    return () => {
      window.removeEventListener('resize', onResize);
      window.removeEventListener('pointerdown', onOutsidePointerDown, true);
    };
  });
</script>

{#if settingsNav.open}
  <section
    bind:this={winEl}
    use:portal
    class="pref-window"
    class:dragging
    class:resizing
    style={winStyle}
    role="dialog"
    aria-label="偏好设置"
    aria-modal="false"
  >
    <header
      class="pref-titlebar"
      role="group"
      aria-label="偏好设置标题栏，按住可拖动"
      title="按住标题栏拖动窗口；双击居中归位"
      onpointerdown={onTitlePointerDown}
      ondblclick={onTitleDblClick}
    >
      <div class="pref-title-left">
        <span class="pref-ico"><Icon name="gear" size={14} /></span>
        <span class="pref-title">偏好设置</span>
      </div>
      <MacButton
        variant="ghost"
        size="md"
        icon
        class="pref-close"
        onclick={closeSettings}
        title="关闭偏好设置（Esc）"
        ariaLabel="关闭偏好设置"
      >
        <Icon name="close" size={13} />
      </MacButton>
    </header>

    <div class="pref-body">
      <SettingsView />
    </div>

    <footer class="pref-foot">
      <span class="pref-about">KikuSub · 本地优先的日语字幕工作台。所有音视频与模型都在本机处理，不上传。</span>
    </footer>

    <div
      class="pref-resize"
      role="separator"
      aria-label="拖动调整偏好设置窗口大小"
      title="拖动调整大小"
      onpointerdown={onResizePointerDown}
    ></div>
  </section>
{/if}

<style>
  .pref-window {
    position: fixed;
    z-index: 120;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    border-radius: var(--rad-sheet);
    border: 1px solid var(--line);
    background: var(--canvas);
    box-shadow:
      0 24px 64px rgba(0, 0, 0, 0.28),
      0 4px 16px rgba(0, 0, 0, 0.12);
    animation: prefWinIn 160ms var(--ease) both;
    -webkit-app-region: no-drag;
  }
  .pref-window.dragging,
  .pref-window.resizing {
    user-select: none;
  }

  @keyframes prefWinIn {
    from {
      opacity: 0;
      transform: translateY(6px) scale(0.985);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }

  .pref-titlebar {
    flex: 0 0 44px;
    height: 44px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 var(--sp-3) 0 var(--sp-4);
    background: var(--bg-toolbar);
    backdrop-filter: saturate(180%) blur(20px);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    border-bottom: 0.5px solid var(--line);
    cursor: grab;
    touch-action: none;
    user-select: none;
    -webkit-app-region: no-drag;
  }
  .pref-titlebar :global(button) {
    -webkit-app-region: no-drag;
  }
  .pref-window.dragging .pref-titlebar {
    cursor: grabbing;
  }

  .pref-title-left {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .pref-ico {
    width: 22px;
    height: 22px;
    border-radius: 6px;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-ui);
    flex: 0 0 auto;
  }
  .pref-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
    letter-spacing: -0.005em;
  }

  .pref-body {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .pref-foot {
    flex: 0 0 36px;
    display: flex;
    align-items: center;
    justify-content: flex-start;
    gap: var(--sp-4);
    padding: 0 var(--sp-4);
    border-top: 0.5px solid var(--line);
    background: var(--canvas);
  }
  .pref-about {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .pref-resize {
    position: absolute;
    right: 0;
    bottom: 0;
    width: 18px;
    height: 18px;
    cursor: nwse-resize;
    touch-action: none;
    background:
      linear-gradient(135deg, transparent 0 46%, var(--line) 46% 54%, transparent 54% 100%),
      linear-gradient(135deg, transparent 0 66%, var(--line-2) 66% 74%, transparent 74% 100%);
  }
</style>
