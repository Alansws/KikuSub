'use strict';

/**
 * 长任务守卫：macOS Dock 双胶囊进度 + 防系统休眠 + 完成/失败系统通知。
 *
 * 为什么单独成模块（不是写在 `main.cjs` 里）：`main.cjs` 有 1529 行预算
 * （`tests/test_big_file_budget.py`），而这里是一整块有状态的原生交互。
 * 抽出来之后主进程只留「装一次」这一行，单测也能直接注入假的 electron。
 *
 * 三条红线：
 *
 * 1. **无窗口铁律**（`AGENTS.md` §0.5）：`enabled` 由 `WINDOW_MODE.visible` 决定，
 *    截图 / `KIKUSUB_NO_WINDOW=1` / CI 下**完全 no-op**——绝不因为「顺手设个图标」
 *    把 Dock 图标显形，让用户桌面上突然多出一个东西。
 * 2. **绝不残留脏图标**：完成 / 取消 / 失败 / 退出都要 `reset()` 回原图标。
 *    旧 bug 形态是「应用退出了，Dock 上还挂着 42%」。
 * 3. **休眠锁成对释放**：`powerSaveBlocker.start` 的 id 必须 `stop`。只 start 不 stop
 *    会让电脑永远不进睡眠——比「导出被打断」更糟。
 *
 * 设计成「一次设计，多任务复用」：payload 带 `source`（export / transcribe / proxy），
 * 首期接导出，转写与代理复用同一条通道。
 */

let electronCache = null;

/** 懒取 electron：`node --test` 里 require('electron') 拿到的是二进制路径字符串。 */
function electronDeps() {
  if (electronCache) return electronCache;
  try {
    // eslint-disable-next-line global-require
    electronCache = require('electron') || {};
  } catch {
    electronCache = {};
  }
  return electronCache;
}

/** 百分比文案：统一 1 位小数（与 HandBrake Dock 截图一致），非法值退化成 0.0%。 */
function formatDockPercent(percent) {
  const value = Number(percent);
  if (!Number.isFinite(value)) return '0.0%';
  const clamped = Math.max(0, Math.min(100, value));
  return `${clamped.toFixed(1)}%`;
}

/**
 * 剩余时间文案：`< 1 小时` 用 `M:SS`，`≥ 1 小时` 用 `H:MM`（Dock 缩到 48px 时
 * 秒数根本看不清，多一位只会把字号挤小）。未知返回 `--:--`。
 */
function formatDockEta(etaS) {
  // 注意 `Number(null) === 0`：未知必须是 `--:--`，不能显示成「还剩 0:00」。
  if (etaS === null || etaS === undefined || etaS === '') return '--:--';
  const value = Number(etaS);
  if (!Number.isFinite(value) || value < 0) return '--:--';
  const total = Math.round(value);
  if (total >= 3600) {
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    return `${hours}:${String(minutes).padStart(2, '0')}`;
  }
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

/**
 * 任务终态是否值得弹系统通知：只在「窗口不在前台」时弹，用户正看着界面就不打扰。
 */
function shouldNotify({ focused = false, status = '' } = {}) {
  if (focused) return false;
  return status === 'done' || status === 'error';
}

/**
 * 默认底图候选（按顺序尝试）。打包版 `build/` **不进 bundle**——`desktop/package.json`
 * 的 `build.files` 只带 `main/**` 与 `renderer/dist/**`，`build/pack/KikuSub.app/
 * Contents/Resources/` 里只有 `icon.icns`。只认 `build/icon.png` 会让 `loadBase()`
 * 返回 null，`reset()` 静默跳过，Dock 图标永远停在最后一张进度图（2026-12-14 实测）。
 */
function defaultIconPaths() {
  const path = require('node:path');
  const resources = process.resourcesPath || '';
  return [
    path.join(__dirname, '..', 'build', 'icon.png'),
    resources ? path.join(resources, 'icon.icns') : '',
    resources ? path.join(resources, 'build', 'icon.png') : '',
  ].filter(Boolean);
}

/**
 * @param {{
 *   enabled?: boolean,
 *   iconPath?: string,
 *   iconPaths?: string[],
 *   isDev?: boolean,
 *   deps?: Record<string, any>,
 *   log?: (line: string) => void,
 * }} options
 */
function createDockProgress(options = {}) {
  const deps = options.deps || electronDeps();
  const log = typeof options.log === 'function' ? options.log : () => {};
  const enabled = Boolean(options.enabled);
  const candidates = (Array.isArray(options.iconPaths) ? options.iconPaths : [options.iconPath])
    .map((item) => String(item || ''))
    .filter(Boolean);
  const iconPaths = candidates.length > 0 ? candidates : defaultIconPaths();
  const isDev = Boolean(options.isDev);
  const windowRef =
    typeof options.windowRef === 'function' ? options.windowRef : () => null;

  let baseImage = null;
  let baseDataUrl = '';
  let lastSignature = '';
  let blockerId = null;
  /** 无窗口 / 非 macOS 下也统计调用次数：单测靠它证明「一次都没碰 Dock」。 */
  const stats = { setIcon: 0, bounce: 0, notify: 0, blockerStart: 0, blockerStop: 0 };

  function dock() {
    return deps.app && deps.app.dock ? deps.app.dock : null;
  }

  function canTouch() {
    return enabled && Boolean(dock());
  }

  /** 底图只读一次：256×256 PNG 约 15–25KB，重读没有意义。 */
  function loadBase() {
    if (baseImage) return baseImage;
    const nativeImage = deps.nativeImage;
    if (!nativeImage || iconPaths.length === 0) return null;
    try {
      const fs = require('node:fs');
      for (const candidate of iconPaths) {
        if (!fs.existsSync(candidate)) continue;
        const image = nativeImage.createFromPath(candidate);
        if (!image || image.isEmpty()) continue;
        baseImage = image;
        baseDataUrl = image.toDataURL();
        return baseImage;
      }
      log(`[dock] 底图候选都不存在：${iconPaths.join(' / ')}`);
    } catch (err) {
      log(`[dock] 读取底图失败 ${err && err.message ? err.message : err}`);
    }
    baseImage = null;
    return baseImage;
  }

  /** 渲染层随 `dock:begin` / `dock:progress` 发来的底图：底图文件全缺时的二道兜底。 */
  function cacheBase(payload) {
    if (baseImage || !payload || !payload.basePngDataUrl) return;
    const nativeImage = deps.nativeImage;
    if (!nativeImage) return;
    try {
      const image = nativeImage.createFromDataURL(String(payload.basePngDataUrl));
      if (image && !image.isEmpty()) {
        baseImage = image;
        baseDataUrl = image.toDataURL();
      }
    } catch (err) {
      log(`[dock] 缓存底图失败 ${err && err.message ? err.message : err}`);
    }
  }

  function setIcon(image) {
    const target = dock();
    if (!canTouch() || !target || !image) return false;
    try {
      target.setIcon(image);
      stats.setIcon += 1;
      return true;
    } catch (err) {
      log(`[dock] setIcon 失败 ${err && err.message ? err.message : err}`);
      return false;
    }
  }

  /**
   * 清掉自定义 Dock 覆盖（macOS 回落到 bundle Info.plist 的原图标）。
   * 空 `NativeImage` 传给 `setIcon` 等价于 `setApplicationIconImage:nil`——
   * 这是底图缺失时**唯一**能保证「图标不残留」的兜底，绝不允许静默跳过。
   */
  function clearIcon() {
    const target = dock();
    if (!canTouch() || !target) return false;
    try {
      const nativeImage = deps.nativeImage;
      const blank = nativeImage && nativeImage.createEmpty ? nativeImage.createEmpty() : null;
      target.setIcon(blank);
      stats.setIcon += 1;
      return true;
    } catch (err) {
      log(`[dock] 清空覆盖图标失败 ${err && err.message ? err.message : err}`);
      return false;
    }
  }

  /** 开发模式把 Dock 从 Electron 默认图标换成应用图标（打包版走 Info.plist）。 */
  function applyBaseIcon() {
    if (!canTouch()) return false;
    if (!isDev) return false;
    const base = loadBase();
    if (!base) return false;
    return setIcon(base);
  }

  function reset() {
    lastSignature = '';
    if (!canTouch()) return;
    const base = loadBase();
    if (base && setIcon(base)) return;
    clearIcon();
  }

  /**
   * 渲染层推来的进度：`{ pngDataUrl, percentText, etaText, state, source }`。
   * `null` / 空 payload = 清零（终态由 `finish()` 负责，这条只是兜底）。
   * 文本签名去重：同样的数字不重复 setIcon（IPC 与原生调用都很便宜，但没必要）。
   */
  function set(payload) {
    if (!payload || !payload.pngDataUrl) {
      reset();
      return false;
    }
    cacheBase(payload);
    const signature = `${payload.percentText || ''}|${payload.etaText || ''}|${payload.state || ''}`;
    if (signature === lastSignature) return false;
    const nativeImage = deps.nativeImage;
    if (!canTouch() || !nativeImage) return false;
    let image = null;
    try {
      image = nativeImage.createFromDataURL(String(payload.pngDataUrl));
    } catch (err) {
      log(`[dock] 解析进度图失败 ${err && err.message ? err.message : err}`);
      return false;
    }
    if (!image || image.isEmpty()) return false;
    if (!setIcon(image)) return false;
    lastSignature = signature;
    return true;
  }

  /** 开始防休眠：只防「应用/系统挂起」，**不阻止显示器息屏**（省电、不亮屏扰民）。 */
  function begin(payload) {
    if (!canTouch()) return null;
    cacheBase(payload);
    const blocker = deps.powerSaveBlocker;
    if (!blocker || blockerId !== null) return blockerId;
    try {
      blockerId = blocker.start('prevent-app-suspension');
      stats.blockerStart += 1;
      return blockerId;
    } catch (err) {
      log(`[guard] 防休眠启动失败 ${err && err.message ? err.message : err}`);
      return null;
    }
  }

  function releaseBlocker() {
    const blocker = deps.powerSaveBlocker;
    if (!blocker || blockerId === null) {
      blockerId = null;
      return;
    }
    try {
      if (blocker.isStarted(blockerId)) blocker.stop(blockerId);
      stats.blockerStop += 1;
    } catch (err) {
      log(`[guard] 防休眠释放失败 ${err && err.message ? err.message : err}`);
    }
    blockerId = null;
  }

  function focused() {
    try {
      return Boolean(windowRef && windowRef() && windowRef().isFocused());
    } catch {
      return false;
    }
  }

  /** 完成后轻弹一次 Dock（只在窗口不在前台时——前台弹跳是纯打扰）。 */
  function bounce() {
    const target = dock();
    if (!canTouch() || !target || typeof target.bounce !== 'function') return false;
    if (focused()) return false;
    try {
      target.bounce('informational');
      stats.bounce += 1;
      return true;
    } catch (err) {
      log(`[dock] 弹跳失败 ${err && err.message ? err.message : err}`);
      return false;
    }
  }

  /**
   * 原生系统通知。点击后把窗口带到前台并定位产物（`shell.showItemInFolder`）。
   * 窗口在前台时不发——用户就在看界面，系统横幅只是噪音。
   */
  function notify({ title = '', body = '', targetPath = '', status = 'done' } = {}) {
    if (!canTouch()) return false;
    if (!shouldNotify({ focused: focused(), status })) return false;
    const Notification = deps.Notification;
    if (!Notification || typeof Notification.isSupported !== 'function' || !Notification.isSupported()) {
      return false;
    }
    try {
      const note = new Notification({ title: String(title || 'KikuSub'), body: String(body || '') });
      note.on('click', () => {
        try {
          if (windowRef && windowRef()) {
            const win = windowRef();
            if (win.isMinimized()) win.restore();
            win.show();
            win.focus();
          }
          if (targetPath && deps.shell && typeof deps.shell.showItemInFolder === 'function') {
            deps.shell.showItemInFolder(String(targetPath));
          }
        } catch (err) {
          log(`[notify] 点击处理失败 ${err && err.message ? err.message : err}`);
        }
      });
      note.show();
      stats.notify += 1;
      return true;
    } catch (err) {
      log(`[notify] 发送失败 ${err && err.message ? err.message : err}`);
      return false;
    }
  }

  /** 终态收尾：复位图标 + 释放休眠锁 + （窗口不在前台时）弹通知。 */
  function finish({ status = 'done', title = '', body = '', targetPath = '', silent = false } = {}) {
    reset();
    releaseBlocker();
    // `silent`：图标与休眠锁必须复位，但通知/弹跳去重（同一个结果被重复收尾时）。
    if (silent) return false;
    if (status === 'done') bounce();
    return notify({ title, body, targetPath, status });
  }

  /** 退出 / 关闭窗口：强制复位，绝不留脏图标或常驻休眠锁。 */
  function dispose() {
    reset();
    releaseBlocker();
  }

  return {
    set,
    reset,
    begin,
    finish,
    dispose,
    notify,
    bounce,
    applyBaseIcon,
    isEnabled: () => enabled,
    stats,
    _debug: () => ({ blockerId, lastSignature, hasBase: Boolean(baseImage), baseDataUrl }),
  };
}

/**
 * 装进主进程：注册 IPC 通道 + 在开发模式换上应用图标。
 *
 * 通道只有三条，且都只做「显示」这一件事——渲染层拿不到任何文件系统能力：
 *   - `dock:progress`  { pngDataUrl, percentText, etaText, state, source } | null
 *   - `dock:begin`     长任务开始（防休眠）
 *   - `dock:finish`    { status, title, body, targetPath }
 *
 * @param {{
 *   ipcMain: any,
 *   getWindow: () => any,
 *   enabled: boolean,
 *   iconPath?: string,
 *   isDev?: boolean,
 *   deps?: Record<string, any>,
 *   log?: (line: string) => void,
 * }} config
 */
function install(config = {}) {
  const instance = createDockProgress({
    enabled: config.enabled,
    iconPath: config.iconPath,
    iconPaths: config.iconPaths,
    isDev: config.isDev,
    deps: config.deps,
    log: config.log,
    // 窗口会被销毁重建（activate），所以传 getter 而不是实例：
    // 绑死实例会让「重开窗口后不再弹跳」。
    windowRef: config.getWindow,
  });
  const ipcMain = config.ipcMain;
  if (ipcMain && typeof ipcMain.on === 'function') {
    ipcMain.on('dock:progress', (_event, payload) => instance.set(payload));
    ipcMain.on('dock:begin', (_event, payload) => instance.begin(payload));
    ipcMain.on('dock:finish', (_event, payload) => instance.finish(payload || {}));
  }
  // 开发模式：Dock 默认是 Electron 图标，换成应用图标（打包版走 Info.plist）。
  instance.applyBaseIcon();
  // 退出复位挂在模块内部：主进程不必持有实例，也就不会忘了解锁 / 忘复位图标。
  const app = (config.deps || electronDeps()).app;
  if (app && typeof app.on === 'function') app.on('will-quit', () => instance.dispose());
  return instance;
}

module.exports = {
  createDockProgress,
  install,
  defaultIconPaths,
  formatDockPercent,
  formatDockEta,
  shouldNotify,
};
