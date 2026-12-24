/** preload 通过 contextBridge 暴露的桥。渲染进程只能看到这些。 */
export interface SidecarHandshake {
  port: number;
  token: string;
  pid: number;
  version?: string;
}

export interface SetupState {
  firstRun: boolean;
  modelsDir: string;
  defaultModelsDir: string;
  dataDir: string;
  preferencesPath: string;
  ffmpeg: string;
  appVersion: string;
}

export interface UpdateCheckResult {
  ok: boolean;
  status: 'update' | 'latest' | 'error';
  currentVersion: string;
  latestVersion: string;
  releaseUrl: string;
  releaseName: string;
  publishedAt: string;
  summary: string;
  error?: string;
  checkedAt?: number;
}

export interface CleanupFile {
  path: string;
  name: string;
  kind: 'fragment' | 'proxy';
  /** 分组键（与 `kind` 同值，面板按它分组）。 */
  group?: 'fragment' | 'proxy';
  size: number;
  mtime: number;
  /** 属于哪部片（从文件名推断；猜不出是空串）。 */
  mediaStem?: string;
  /** 能否重建（代理恒为真；碎片字幕看是否已被工程字幕取代）。 */
  regenerable?: boolean;
  /** 碎片字幕：同 stem 已有非空工程快照 / 暂存草稿。 */
  superseded?: boolean;
  /** 是否属于当前打开的那部片。 */
  current?: boolean;
  /** 代理压制崩溃残留半成品（≥1h）。 */
  orphanPart?: boolean;
  /** 主进程按策略表算出的默认值（面板据此预勾选）。 */
  defaultKeep?: boolean;
}

/** 退出面板的分组汇总（主进程算，渲染层只展示）。 */
export interface CleanupSummary {
  count: number;
  bytes: number;
  keepCount: number;
  keepBytes: number;
  deleteCount: number;
  deleteBytes: number;
  groups: {
    kind: 'fragment' | 'proxy';
    label: string;
    note: string;
    count: number;
    bytes: number;
    defaultKeepCount: number;
    defaultKeepBytes: number;
    regenerable: boolean;
  }[];
}

/** 退出前清理策略：`ask` 每次询问 / `auto-default` 按推荐 / `auto-keep` 全留 / `auto-delete` 全删。 */
export type QuitCleanupPolicy = 'ask' | 'auto-default' | 'auto-keep' | 'auto-delete';
export type QuitCleanupMode = 'ask' | 'auto' | 'never';
export type FragmentCleanupRule = 'superseded' | 'all' | 'keep';
export type ProxyCleanupRule = 'non-current' | 'all' | 'keep';

export interface QuitCleanupConfig {
  mode: QuitCleanupMode;
  fragments: FragmentCleanupRule;
  proxies: ProxyCleanupRule;
  skipPromptWhenNothingToClean: boolean;
}

export interface QuitActiveJobs {
  active: boolean;
  kinds: string[];
  labels: string[];
}

export interface QuitPromptPayload {
  files: CleanupFile[];
  summary: CleanupSummary;
  policy: QuitCleanupPolicy;
  config?: QuitCleanupConfig;
  activeJobs?: QuitActiveJobs | null;
}

export interface MenuEvent {
  type:
    | 'undo'
    | 'redo'
    | 'settings'
    | 'export'
    | 'inspector'
    | 'sidebar'
    | 'appearance'
    | 'history'
    | 'save-draft'
    | 'restore-draft'
    | 'import-subtitle'
    | 'import-translation'
    | 'proxy'
    | 'import-proxy'
    | 'clear-original'
    | 'clear-translation'
    | 'play'
    | 'prev-cue'
    | 'next-cue'
    | 'find'
    | 'punct'
    | 'shortcuts'
    | 'view';
  view?: string;
}

declare global {
  interface Window {
    kikusub: {
      info(): Promise<{
        version: string;
        platform: string;
        arch: string;
        dev: boolean;
        repoRoot: string;
        dataDir: string;
        modelsDir: string;
        preferencesPath: string;
        /** 芯片型号（例：Apple M4 Pro）；取不到时是空字符串。 */
        chip: string;
        cores: number;
        /** 物理内存字节数。 */
        totalMemBytes: number;
      }>;
      getSidecar(): Promise<SidecarHandshake | null>;
      onSidecarReady(cb: (payload: SidecarHandshake) => void): () => void;
      onSidecarDown(cb: (info: { code: number | null; signal: string | null }) => void): () => void;
      /** 手动重启内核（崩溃自动重连用完之后的手动出口）。 */
      restartSidecar(): Promise<boolean>;
      /** `purpose`：`visual` 视频或图片 / `visual-video` 只选视频 / `image` 只选图片。 */
      pickMedia(opts?: { purpose?: string }): Promise<string | null>;
      pickMediaMany(): Promise<string[] | null>;
      pickSubtitle(defaultDir?: string, title?: string, exts?: string[]): Promise<string | null>;
      /** TTS 克隆音色的参考音频（wav/mp3/…），返回绝对路径。 */
      pickAudio(defaultDir?: string): Promise<string[]>;
      pickProposal(defaultDir?: string): Promise<string | null>;
      /**
       * 原生保存对话框（核对台「导出音频片段」）。返回用户确认的完整路径，
       * 取消返回 null。`filters` 与 Electron `dialog.showSaveDialog` 同形状。
       */
      pickSavePath(
        defaultPath?: string,
        filters?: { name: string; extensions: string[] }[],
        title?: string,
      ): Promise<string | null>;
      skill: {
        status(): Promise<{
          ok: boolean;
          error?: string;
          name: string;
          targetDir: string;
          installed: boolean;
          upToDate: boolean;
          state?: 'not_installed' | 'up_to_date' | 'outdated' | 'customized' | 'newer_installed';
          changedFiles?: string[];
          updateAvailable?: boolean;
          installedAppVersion?: string;
          appVersion?: string;
          fileCount: number;
          installedAt: number;
        }>;
        install(
          paths: { output_dir: string; export_dir: string },
          opts?: { force?: boolean },
        ): Promise<{
          ok: boolean;
          error?: string;
          targetDir: string;
          installed: boolean;
          upToDate: boolean;
          state?: 'not_installed' | 'up_to_date' | 'outdated' | 'customized' | 'newer_installed';
          changedFiles?: string[];
          updateAvailable?: boolean;
          installedAppVersion?: string;
          appVersion?: string;
          needsConfirm?: boolean;
          reason?: string;
          backupPath?: string;
          fileCount: number;
        }>;
      };
      cli: {
        status(): Promise<{
          ok: boolean;
          error?: string;
          command: string;
          target: string;
          linkPath: string;
          binDir: string;
          targetExists: boolean;
          installed: boolean;
          upToDate: boolean;
          inPath: boolean;
          pathConfigured?: boolean;
          pathSource?: string;
          rawTarget?: string;
          resolvedTarget?: string;
          brokenLink?: boolean;
          pointsToOtherKikusub?: boolean;
          conflict: boolean;
          hint?: { binDir: string; line: string; command: string; note: string };
        }>;
        install(): Promise<{
          ok: boolean;
          error?: string;
          linkPath?: string;
          target?: string;
          installed?: boolean;
          upToDate?: boolean;
          inPath?: boolean;
          pathConfigured?: boolean;
          pathSource?: string;
          rawTarget?: string;
          resolvedTarget?: string;
          brokenLink?: boolean;
          pointsToOtherKikusub?: boolean;
        }>;
        uninstall(): Promise<{ ok: boolean; removed?: boolean; error?: string }>;
        configurePath(): Promise<{
          ok: boolean;
          alreadyConfigured?: boolean;
          file?: string;
          error?: string;
          inPath?: boolean;
          pathConfigured?: boolean;
          pathSource?: string;
        }>;
      };
      update?: {
        check(opts?: { force?: boolean }): Promise<UpdateCheckResult>;
        openRelease(url?: string): Promise<{ ok: boolean; url: string }>;
      };
      aiKey: {
        set(text: string, scope?: 'global' | 'arbitrate'): Promise<{ ok: boolean; reason?: string }>;
        get(scope?: 'global' | 'arbitrate'): Promise<string>;
        clear(scope?: 'global' | 'arbitrate'): Promise<{ ok: boolean }>;
        status(scope?: 'global' | 'arbitrate'): Promise<{
          ok: boolean;
          /** 本机加密永远可用；保留字段是为了未来兼容 */
          available: boolean;
          has: boolean;
          /** local = 已落盘加密；none = 未配置 */
          backend: 'local' | 'none';
          persistent: boolean;
          /** 有密文但解不开（主密钥丢了/文件被改）→ 需要重填 */
          broken?: boolean;
          /** 更早版本用 safeStorage 存的密文（本方案读不了） */
          legacy?: boolean;
        }>;
      };
      pickDirectory(payload: { title?: string; defaultPath?: string }): Promise<string | null>;
      writeClipboard(text: string): Promise<boolean>;
      capturePage?(): Promise<{
        ok: boolean;
        pngBase64?: string;
        size?: { width: number; height: number };
        error?: string;
      }>;
      clearMainLog(): Promise<{ removed: number; freed: number }>;
      revealInFinder(target: string): Promise<void>;
      openPath(target: string): Promise<string>;
      popupContextMenu?(
        items: {
          id?: string;
          label?: string;
          type?: 'normal' | 'separator' | 'submenu';
          enabled?: boolean;
          accelerator?: string;
          submenu?: unknown[];
        }[],
      ): Promise<{ actionId: string | null } | null>;
      setTitle(title: string): void;
      setDocumentEdited(dirty: boolean): void;
      /** 报告「当前打开的媒体」：退出清理据此认出「当前影片的代理」（默认保留）。 */
      setCurrentMedia(mediaPath: string): void;
      setAppearance(appearance: 'auto' | 'light' | 'dark'): void;
      /** 通知主进程播放态：播放时临时关闭 backgroundThrottling，暂停即恢复省电。 */
      setPlaybackActive?(active: boolean): void;
      setStageFullscreen?(active: boolean): Promise<{ ok: boolean; simple?: boolean; active?: boolean }>;
      onFullscreenCursorMove?(
        cb: (payload: { x: number; y: number; dx: number; dy: number }) => void,
      ): () => void;
      syncFullscreenCursor?(): void;
      /**
       * Dock 双胶囊进度：只送「已画好的 PNG + 两行文本」，主进程负责
       * `app.dock.setIcon`。无窗口模式下主进程整块 no-op（AGENTS.md §0.5）。
       */
      setDockProgress?(payload: {
        pngDataUrl: string;
        percentText: string;
        etaText: string;
        state: 'running' | 'paused';
        source?:
          | 'export'
          | 'transcribe'
          | 'dual'
          | 'proxy'
          | 'ai-polish'
          | 'ai-translate'
          | 'download'
          | 'script-align'
          | 'compare'
          | 'local-batch'
          | 'external';
      } | null): void;
      /** 长任务开始：持有 `prevent-app-suspension` 防休眠锁（成对释放）。 */
      dockBegin?(payload?: { basePngDataUrl?: string }): void;
      /** 终态：复位图标 + 释放休眠锁 + （窗口不在前台时）发系统通知。 */
      dockFinish?(payload: {
        status: 'done' | 'error' | 'cancelled';
        title?: string;
        body?: string;
        targetPath?: string;
        /** 只复位图标、不弹通知/不弹跳（同一结果重复收尾时用）。 */
        silent?: boolean;
      }): void;
      getSetupState(): Promise<SetupState>;
      completeSetup(modelsDir: string): Promise<{ ok: boolean; modelsDir: string }>;
      pickModelsDir(): Promise<string | null>;
      setModelsDir(modelsDir: string): Promise<{ ok: boolean; modelsDir: string }>;
      onMenu(cb: (ev: MenuEvent) => void): () => void;
      onQuitPrompt(cb: (payload: QuitPromptPayload) => void): () => void;
      onQuitCancelled(cb: () => void): () => void;
      onQuitFlushRenderer(cb: () => void): () => void;
      notifyQuitFlushDone(): void;
      /** 主进程已在退出：之后的 sidecar:down 是收尾，不是内核崩溃（preload.cjs 的 app:quitting） */
      onQuitting(cb: () => void): () => void;
      getQuitPrompt(): Promise<QuitPromptPayload | null>;
      confirmQuit(
        keepPaths: string[],
        remember?: boolean,
      ): Promise<{ ok: boolean; removed: number; failed: number }>;
      getQuitPolicy(): Promise<QuitCleanupPolicy>;
      setQuitPolicy(policy: QuitCleanupPolicy): Promise<QuitCleanupPolicy>;
      getQuitConfig(): Promise<QuitCleanupConfig>;
      setQuitConfig(config: QuitCleanupConfig): Promise<QuitCleanupConfig>;
      revealQuitFile(filePath: string): Promise<boolean>;
      cancelQuit(): Promise<void>;
      onFileOpened(cb: (path: string) => void): () => void;
      getPathForFile(file: File): string;
      getDevSeed?(): Promise<{ mediaPath: string; cues?: any[] } | null>;
    };
  }
}

export {};

/** Vite 静态资源：图标等图片 */
declare module '*.png' {
  const src: string;
  export default src;
}
