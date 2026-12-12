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

export interface CleanupFile {
  path: string;
  name: string;
  kind: 'fragment' | 'proxy';
  size: number;
  mtime: number;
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
      pickSubtitle(defaultDir?: string, title?: string): Promise<string | null>;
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
          fileCount: number;
          installedAt: number;
        }>;
        install(paths: { output_dir: string; export_dir: string }): Promise<{
          ok: boolean;
          error?: string;
          targetDir: string;
          installed: boolean;
          upToDate: boolean;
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
        }>;
        uninstall(): Promise<{ ok: boolean; removed?: boolean; error?: string }>;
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
      clearMainLog(): Promise<{ removed: number; freed: number }>;
      revealInFinder(target: string): Promise<void>;
      openPath(target: string): Promise<string>;
      setTitle(title: string): void;
      setDocumentEdited(dirty: boolean): void;
      setAppearance(appearance: 'auto' | 'light' | 'dark'): void;
      getSetupState(): Promise<SetupState>;
      completeSetup(modelsDir: string): Promise<{ ok: boolean; modelsDir: string }>;
      pickModelsDir(): Promise<string | null>;
      setModelsDir(modelsDir: string): Promise<{ ok: boolean; modelsDir: string }>;
      onMenu(cb: (ev: MenuEvent) => void): () => void;
      onQuitPrompt(cb: (payload: { files: CleanupFile[] }) => void): () => void;
      onQuitCancelled(cb: () => void): () => void;
      /** 主进程已在退出：之后的 sidecar:down 是收尾，不是内核崩溃（preload.cjs 的 app:quitting） */
      onQuitting(cb: () => void): () => void;
      getQuitPrompt(): Promise<{ files: CleanupFile[] } | null>;
      confirmQuit(keepPaths: string[]): Promise<{ ok: boolean; removed: number; failed: number }>;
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
