/**
 * 轻量级版本更新状态（纯渲染层）。
 *
 * 仅在启动后延迟静默检查一次；若发现新版本，在底栏与设置页给出温和提示，
 * 点击后打开官方 Releases 页面。绝不弹窗打断当前核对工作。
 */

const DISMISS_KEY = 'kikusub.update.dismissedVersion';

function readDismissed(): string {
  try {
    return localStorage.getItem(DISMISS_KEY) || '';
  } catch {
    return '';
  }
}

export const updateState = $state({
  checking: false,
  checked: false,
  status: 'idle' as 'idle' | 'update' | 'latest' | 'error',
  currentVersion: '',
  latestVersion: '',
  releaseUrl: '',
  summary: '',
  error: '',
  dismissedVersion: readDismissed(),
});

let backgroundScheduled = false;

export function hasVisibleUpdate(): boolean {
  return (
    updateState.status === 'update' &&
    Boolean(updateState.latestVersion) &&
    updateState.dismissedVersion !== updateState.latestVersion
  );
}

export async function checkForUpdate(force = false): Promise<void> {
  const bridge = window.kikusub?.update;
  if (!bridge || updateState.checking) return;
  updateState.checking = true;
  updateState.error = '';
  try {
    const res = await bridge.check({ force });
    updateState.checked = true;
    updateState.status = res.status;
    updateState.currentVersion = res.currentVersion;
    updateState.latestVersion = res.latestVersion;
    updateState.releaseUrl = res.releaseUrl;
    updateState.summary = res.summary;
    updateState.error = res.error || '';
  } catch (err) {
    updateState.checked = true;
    updateState.status = 'error';
    updateState.error = (err as Error).message || '检查更新失败';
  } finally {
    updateState.checking = false;
  }
}

export function scheduleBackgroundUpdateCheck(): void {
  if (backgroundScheduled) return;
  backgroundScheduled = true;
  setTimeout(() => {
    void checkForUpdate(false);
  }, 5000);
}

export function dismissCurrentUpdate(): void {
  if (!updateState.latestVersion) return;
  updateState.dismissedVersion = updateState.latestVersion;
  try {
    localStorage.setItem(DISMISS_KEY, updateState.latestVersion);
  } catch {
    // 忽略受限存储环境
  }
}

export async function openReleasePage(): Promise<void> {
  const bridge = window.kikusub?.update;
  if (!bridge) return;
  await bridge.openRelease(updateState.releaseUrl || undefined);
}
