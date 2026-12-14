/**
 * 「导入代理 / 自选监看画面」的前端胶水（2026-11-27）。
 *
 * ## 为什么要单独一个文件
 *
 * 原来的三个动作写在 `proxySwitch.svelte.ts` 里，直接调 `window.kikusub.pickMedia()`
 * （主进程原生文件框）与 `api.attachProxy()`（HTTP）。这两样在 `node --test` 里都
 * 拿不到：前者要 Electron 的 contextBridge，后者要 sidecar。于是「选原片 / 选外部
 * 视频 → 切预览指针 → 清除代理状态时绝不删原片」这条链路**只能靠真界面验证**，
 * 而上一轮恰恰因为「不打开原生弹窗」把它整段跳过了，等于没测。
 *
 * 这里把三个副作用（**选文件**、**写/清指针**、**刷新媒体**）收成一个可注入的
 * `MonitorDeps`，函数本体变成纯编排：
 *
 * - 组件传真实实现（`window.kikusub.pickMedia` + `api.attachProxy` + `refreshMedia`）；
 * - `desktop/test/monitorSourceFlow.test.mjs` 传 mock dialog / mock IPC，在无窗口、
 *   无 sidecar 的情况下断言调用序列与「只记指针、永不删用户文件」的契约。
 *
 * 规则只有三条，但每一条都对应一次真实事故：
 * 1. 用户取消选文件 → **什么都不做**（不起请求、不 toast）；
 * 2. 选了文件 → 只调 `attach`（服务端只写指针 JSON）→ 刷新媒体；
 * 3. 清除 → 只调 `detach`（只删指针 JSON）→ 刷新媒体。**永远不碰**
 *    `media.path`（原片）与用户自选文件。
 */

/** 一次「选文件」的结果：取消时有 `null` / 空串两种可能，都当取消。 */
export type PickedPath = string | null | undefined;

/**
 * 可注入的副作用集合。
 *
 * 三个字段都只做一件事，测试里替换掉就能覆盖整条链路：
 * - `pickMedia`：原生文件框（主进程 `dialog:pick-media`）；
 * - `attach` / `detach`：`POST` / `DELETE /api/media/{id}/proxy`；
 * - `refreshMedia`：重新 `GET /api/media/{id}`，把新指针与版本号拉回来；
 * - `reveal`：Finder 定位（`revealInFinder`）。
 */
export interface MonitorDeps {
  /** `opts.purpose`：`visual-video` 只选视频 / `image` 只选图片（见 mediaFilters.cjs）。 */
  pickMedia: (opts?: { purpose?: string }) => Promise<PickedPath>;
  attach: (
    mediaId: string,
    path: string,
    opts?: { fit?: 'contain' | 'cover' },
  ) => Promise<unknown>;
  detach: (mediaId: string) => Promise<unknown>;
  refreshMedia: () => Promise<unknown>;
  reveal: (path: string) => Promise<unknown>;
  /** 日志（`logEvent`）。测试里可断言，缺省不报错。 */
  log?: (kind: string, topic: string, detail: string) => void;
  /** 提示（toast）。第一参数是文案，第二参数是等级。 */
  toast?: (message: string, level?: 'info' | 'warn' | 'error') => void;
}

export interface MonitorTarget {
  id: string;
  path?: string;
  monitor_path?: string;
  monitor_kind?: 'external' | 'proxy' | 'source';
  monitor_visual?: 'video' | 'image';
  monitor_fit?: 'contain' | 'cover';
}

/** 「监看画面」面板选文件时的用途与摆放方式。 */
export interface SwitchOptions {
  /** `visual-video` 只选视频 / `image` 只选图片 / 缺省两者都能选。 */
  purpose?: string;
  /** 只对封面图有意义：contain 不裁切（默认）/ cover 铺满。 */
  fit?: 'contain' | 'cover';
}

export type MonitorResult =
  | { ok: true; action: 'attach'; path: string }
  | { ok: true; action: 'detach' }
  | { ok: true; action: 'reveal'; path: string }
  | { ok: false; action: 'attach' | 'detach' | 'reveal'; reason: 'cancelled' | 'no-media' | 'error'; message?: string };

/** 从路径里取文件名（`/a/b/c.mp4` → `c.mp4`）；纯字符串处理，不碰文件系统。 */
export function baseName(path: string): string {
  const parts = String(path || '').split(/[\\/]/);
  const last = parts[parts.length - 1] || String(path || '');
  return last || String(path || '');
}

/**
 * 切换监看画面：选一个视频文件（原片 / 缓存代理 / 任意本地视频都合法）。
 *
 * 不校验「是不是软件压的代理」——画面放什么由用户决定。唯一的拦截
 * （「代理任务正在跑」）在调用方的 `before` 里做，不塞进这个纯编排。
 */
export async function runSwitchMonitor(
  media: MonitorTarget | null | undefined,
  deps: MonitorDeps,
  opts: SwitchOptions = {},
): Promise<MonitorResult> {
  if (!media?.id) {
    deps.toast?.('请先导入媒体', 'warn');
    return { ok: false, action: 'attach', reason: 'no-media' };
  }
  let picked: PickedPath;
  try {
    picked = await deps.pickMedia(opts.purpose ? { purpose: opts.purpose } : undefined);
  } catch (err) {
    // 原生框抛错（权限 / 已销毁）：不当作「选了文件」，也不发请求。
    deps.toast?.(`打开文件选择失败：${(err as Error).message}`, 'error');
    return { ok: false, action: 'attach', reason: 'error', message: (err as Error).message };
  }
  const path = String(picked ?? '').trim();
  if (!path) {
    // 用户取消：静默返回。**不** 发 attach、**不** toast（取消不是错误）。
    return { ok: false, action: 'attach', reason: 'cancelled' };
  }
  try {
    deps.log?.('info', 'monitor-switch', path);
    // 只传路径：服务端写一个指针 JSON，不复制 / 不硬链接 / 不改写源文件。
    // `fit` 只对封面图有意义，视频传了也会被服务端忽略成 contain。
    await deps.attach(media.id, path, opts.fit ? { fit: opts.fit } : undefined);
    await deps.refreshMedia();
    deps.toast?.(`监看画面已切换到「${baseName(path)}」（只记路径，原文件未被改动）`);
    return { ok: true, action: 'attach', path };
  } catch (err) {
    deps.toast?.(`切换监看画面失败：${(err as Error).message}`, 'error');
    return { ok: false, action: 'attach', reason: 'error', message: (err as Error).message };
  }
}

/**
 * 清除监看覆盖：回到「缓存代理 → 原片」的自动选择。
 *
 * **只删那个指针 JSON**：`web_proxies/` 的缓存与用户的原片 / 外部视频都不动。
 * 所以这里只调 `detach`，绝不出现任何删除文件的调用。
 */
export async function runClearMonitor(
  media: MonitorTarget | null | undefined,
  deps: MonitorDeps,
): Promise<MonitorResult> {
  if (!media?.id) return { ok: false, action: 'detach', reason: 'no-media' };
  if (media.monitor_kind !== 'external') {
    // 当前不是手动指定的：点了也不该发 DELETE（会把「没有覆盖」当成一次编辑）。
    deps.toast?.('当前监看画面不是手动指定的文件');
    return { ok: false, action: 'detach', reason: 'cancelled' };
  }
  try {
    await deps.detach(media.id);
    await deps.refreshMedia();
    deps.toast?.('已清除监看文件选择，回到自动选择的画面');
    return { ok: true, action: 'detach' };
  } catch (err) {
    deps.toast?.(`清除监看文件失败：${(err as Error).message}`, 'error');
    return { ok: false, action: 'detach', reason: 'error', message: (err as Error).message };
  }
}

/** Finder 里定位当前脚本**真正在放**的那个文件（代理 / 自选 / 原片）。 */
export async function runRevealMonitor(
  media: MonitorTarget | null | undefined,
  deps: MonitorDeps,
  resolvePath: (media: MonitorTarget | null | undefined) => string,
): Promise<MonitorResult> {
  const path = resolvePath(media);
  if (!path) {
    deps.toast?.('还没有可定位的媒体文件', 'warn');
    return { ok: false, action: 'reveal', reason: 'no-media' };
  }
  try {
    deps.log?.('info', 'monitor-reveal', path);
    await deps.reveal(path);
    return { ok: true, action: 'reveal', path };
  } catch (err) {
    deps.toast?.(`无法在 Finder 中定位：${(err as Error).message}`, 'error');
    return { ok: false, action: 'reveal', reason: 'error', message: (err as Error).message };
  }
}
