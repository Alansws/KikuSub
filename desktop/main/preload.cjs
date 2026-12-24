/**
 * preload：contextIsolation 下唯一的桥。
 *
 * 只暴露「渲染进程必须知道但拿不到」的东西：sidecar 的端口与 token、
 * 原生文件对话框、在访达中显示、窗口标题。**不暴露任何文件系统能力**——
 * 渲染进程要读文件一律走 HTTP。
 */

const { contextBridge, ipcRenderer, webUtils } = require('electron');

const listeners = new Map(); // channel -> Map<handler, wrapped>

function on(channel, handler) {
  let byHandler = listeners.get(channel);
  if (!byHandler) {
    byHandler = new Map();
    listeners.set(channel, byHandler);
  }
  const prev = byHandler.get(handler);
  if (prev) ipcRenderer.removeListener(channel, prev);
  const wrapped = (_event, payload) => handler(payload);
  ipcRenderer.on(channel, wrapped);
  byHandler.set(handler, wrapped);
  return () => {
    const map = listeners.get(channel);
    const fn = map && map.get(handler);
    if (fn) {
      ipcRenderer.removeListener(channel, fn);
      map.delete(handler);
      if (map.size === 0) listeners.delete(channel);
    }
  };
}

contextBridge.exposeInMainWorld('kikusub', {
  // 主进程信息
  info: () => ipcRenderer.invoke('app:info'),

  // sidecar 握手：{ port, token, pid }
  // 页面可能在握手之后才挂载，所以先问一次当前值，再订阅后续变化
  getSidecar: () => ipcRenderer.invoke('sidecar:get'),
  onSidecarReady: (cb) => on('sidecar:ready', cb),
  onSidecarDown: (cb) => on('sidecar:down', cb),
  /** 用户在「内核未连接」遮罩上手点「重启内核」。 */
  restartSidecar: () => ipcRenderer.invoke('sidecar:restart'),

  // 原生对话框
  // `opts.purpose`（visual / visual-video / image）决定原生框的过滤器，见 mediaFilters.cjs。
  pickMedia: (opts) => ipcRenderer.invoke('dialog:pick-media', opts),
  pickMediaMany: () => ipcRenderer.invoke('dialog:pick-media', { multiple: true }),
  // 默认打开导出文件夹，只让用户挑字幕；设置页用 pickDirectory 选导出目录
  pickSubtitle: (defaultDir, title, exts) => ipcRenderer.invoke('dialog:pick-subtitle', defaultDir, title, exts),
  // 克隆音色的参考音频：只读路径，转换与落盘都在 Python 侧
  pickAudio: (defaultDir) => ipcRenderer.invoke('dialog:pick-audio', defaultDir),
  pickProposal: (defaultDir) => ipcRenderer.invoke('dialog:pick-proposal', defaultDir),
  /**
   * 原生保存对话框（核对台「导出音频片段」）。返回完整路径，取消为 null。
   * `filters` 形状与 Electron `dialog.showSaveDialog` 的 filters 一致。
   */
  pickSavePath: (defaultPath, filters, title) =>
    ipcRenderer.invoke('dialog:save-path', defaultPath, filters, title),

  // Agent 技能：把随包 skill 装到 ~/.agents/skills/（DSH 扫描的用户级根）
  skill: {
    status: () => ipcRenderer.invoke('skill:status'),
    install: (paths, opts) => ipcRenderer.invoke('skill:install', paths, opts),
  },

  // 外部命令行工具：把 app 内的 kikusub 软链到 ~/.local/bin
  cli: {
    status: () => ipcRenderer.invoke('cli:status'),
    install: () => ipcRenderer.invoke('cli:install'),
    uninstall: () => ipcRenderer.invoke('cli:uninstall'),
    configurePath: () => ipcRenderer.invoke('cli:configure-path'),
  },

  // 轻量级版本更新检查（只提示并跳官方 Releases，不静默覆盖）
  update: {
    check: (opts) => ipcRenderer.invoke('update:check', opts),
    openRelease: (url) => ipcRenderer.invoke('update:open-release', url),
  },

  // AI 密钥：加解密都在主进程，渲染进程只在发起请求那一刻取用
  aiKey: {
    set: (text, scope) => ipcRenderer.invoke('ai-key:set', text, scope),
    get: (scope) => ipcRenderer.invoke('ai-key:get', scope),
    clear: (scope) => ipcRenderer.invoke('ai-key:clear', scope),
    status: (scope) => ipcRenderer.invoke('ai-key:status', scope),
  },
  pickDirectory: (payload) => ipcRenderer.invoke('dialog:pick-directory', payload),

  // 剪贴板：file:// 页面里 navigator.clipboard 不一定可用，走主进程更稳
  writeClipboard: (text) => ipcRenderer.invoke('clipboard:write', text),
  // 原生渲染层截屏（无需 macOS 屏幕录制权限）
  capturePage: () => ipcRenderer.invoke('ui:capture-page'),
  // 设置页「清空全部日志」：sidecar 清 kikusub.log，主进程清 main.log
  clearMainLog: () => ipcRenderer.invoke('logs:clear-main'),

  // 文件操作（只给「在访达中显示」，不给读写）
  revealInFinder: (target) => ipcRenderer.invoke('shell:reveal', target),
  openPath: (target) => ipcRenderer.invoke('shell:open', target),
  popupContextMenu: (items) => ipcRenderer.invoke('context-menu:popup', items),

  // 窗口状态
  setTitle: (title) => ipcRenderer.send('window:set-title', title),
  // 当前媒体路径：退出清理靠它认出「当前影片的代理」（默认保留）
  setCurrentMedia: (mediaPath) => ipcRenderer.send('window:set-media', mediaPath),
  setDocumentEdited: (dirty) => ipcRenderer.send('window:set-dirty', dirty),
  // 外观偏好 → 原生 vibrancy / 红绿灯跟着明暗走；
  // 传的是偏好（auto/light/dark），主进程在 auto 时设 nativeTheme.themeSource='system'
  setAppearance: (appearance) => ipcRenderer.send('window:set-appearance', appearance),
  // 播放期间临时关闭后台节流：切去浏览器对台本时视频轨不休眠，暂停即恢复空闲省电
  setPlaybackActive: (active) => ipcRenderer.send('playback:set-active', Boolean(active)),
  setStageFullscreen: (active) => ipcRenderer.invoke('window:set-stage-fullscreen', Boolean(active)),
  onFullscreenCursorMove: (cb) => on('stage-fullscreen:cursor-move', cb),
  syncFullscreenCursor: () => ipcRenderer.send('stage-fullscreen:sync-cursor'),

  // 长任务 Dock 双胶囊进度（`desktop/main/dockProgress.cjs`）。
  // 只送「已经画好的 PNG + 两行文本」，渲染层拿不到任何原生能力；
  // 主进程在无窗口模式下整块 no-op，所以这里不必自己判断窗口模式。
  setDockProgress: (payload) => ipcRenderer.send('dock:progress', payload ?? null),
  dockBegin: (payload) => ipcRenderer.send('dock:begin', payload || {}),
  /** 终态：复位图标 + 释放防休眠锁 + （窗口不在前台时）发系统通知。 */
  dockFinish: (payload) => ipcRenderer.send('dock:finish', payload || {}),

  // 首次启动向导 / 模型目录
  getSetupState: () => ipcRenderer.invoke('setup:get'),
  completeSetup: (modelsDir) => ipcRenderer.invoke('setup:complete', modelsDir),
  pickModelsDir: () => ipcRenderer.invoke('setup:pick-models-dir'),
  setModelsDir: (modelsDir) => ipcRenderer.invoke('setup:set-models-dir', modelsDir),

  // 退出前清理：主进程发清单，渲染进程回传要保留的路径
  // 收到即回执（`quit:ack`）：主进程靠它判断「渲染层还活着、模态框挂得出来」。
  // 1500ms 没有回执就按渲染层卡死处理——跳过模态框、保留全部临时文件、直接退出，
  // 不再出现「⌘Q 被吞掉 5 分钟后反而取消退出」（2026-12-12 现场事故）。
  onQuitPrompt: (cb) =>
    on('quit:prompt', (payload) => {
      ipcRenderer.send('quit:ack');
      cb(payload);
    }),
  onQuitCancelled: (cb) => on('quit:cancelled', cb),
  onQuitFlushRenderer: (cb) => on('quit:flush-renderer', cb),
  notifyQuitFlushDone: () => ipcRenderer.send('quit:flush-renderer-done'),
  // 主进程已在退出：之后的 sidecar:down 是收尾，不是内核崩溃，别弹重启遮罩
  onQuitting: (cb) => on('app:quitting', cb),
  // 页面可能比 before-quit 晚挂载：启动时补问一次当前待确认的清理清单
  getQuitPrompt: () => ipcRenderer.invoke('quit:get'),
  confirmQuit: (keepPaths, remember) => ipcRenderer.invoke('quit:confirm', keepPaths, remember),
  getQuitPolicy: () => ipcRenderer.invoke('quit:get-policy'),
  setQuitPolicy: (policy) => ipcRenderer.invoke('quit:set-policy', policy),
  getQuitConfig: () => ipcRenderer.invoke('quit:get-config'),
  setQuitConfig: (config) => ipcRenderer.invoke('quit:set-config', config),
  revealQuitFile: (filePath) => ipcRenderer.invoke('quit:reveal', filePath),
  cancelQuit: () => ipcRenderer.invoke('quit:cancel'),

  // 菜单事件
  onMenu: (cb) => {
    const offs = [
      on('menu:undo', () => cb({ type: 'undo' })),
      on('menu:redo', () => cb({ type: 'redo' })),
      on('menu:settings', () => cb({ type: 'settings' })),
      on('menu:shortcuts', () => cb({ type: 'shortcuts' })),
      on('menu:export', () => cb({ type: 'export' })),
      on('menu:inspector', () => cb({ type: 'inspector' })),
      on('menu:sidebar', () => cb({ type: 'sidebar' })),
      on('menu:appearance', () => cb({ type: 'appearance' })),
      on('menu:save-draft', () => cb({ type: 'save-draft' })),
      on('menu:restore-draft', () => cb({ type: 'restore-draft' })),
      on('menu:import-subtitle', () => cb({ type: 'import-subtitle' })),
      on('menu:import-translation', () => cb({ type: 'import-translation' })),
      on('menu:proxy', () => cb({ type: 'proxy' })),
      on('menu:import-proxy', () => cb({ type: 'import-proxy' })),
      on('menu:clear-original', () => cb({ type: 'clear-original' })),
      on('menu:clear-translation', () => cb({ type: 'clear-translation' })),
      on('menu:history', () => cb({ type: 'history' })),
      on('menu:find', () => cb({ type: 'find' })),
      // 主进程早就发了 menu:punct，但这里一直没转 → 菜单里的「清理标点…」是死键（2026-11-25 修）
      on('menu:punct', () => cb({ type: 'punct' })),
      on('menu:play', () => cb({ type: 'play' })),
      on('menu:prev-cue', () => cb({ type: 'prev-cue' })),
      on('menu:next-cue', () => cb({ type: 'next-cue' })),
      on('menu:view', (view) => cb({ type: 'view', view })),
    ];
    return () => offs.forEach((off) => off());
  },

  // 双击文件 / 拖到 Dock
  onFileOpened: (cb) => on('file:opened', cb),

  // 拖进窗口的文件：Electron 32+ 去掉了 File.path，只能由主进程侧换算
  getPathForFile: (file) => {
    try {
      return webUtils.getPathForFile(file);
    } catch {
      return '';
    }
  },

  // 开发用：截图/联调时由主进程注入「媒体 + 字幕」，打包后恒为 null
  getDevSeed: () => ipcRenderer.invoke('dev:seed'),

});
