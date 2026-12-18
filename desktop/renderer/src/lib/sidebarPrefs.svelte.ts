/**
 * 侧栏折叠偏好：220px 完整宽度 ↔ 52px 图标条，`⌃⌘S` 或按钮切换并持久化；
 * 同时维护展开态下各导航分组的折叠状态（默认全展开）。
 *
 * 纯界面偏好，和磁吸吸附（`snapPrefs`）、跟随播放头同层；不属于工作区历史，
 * 也不参与任何一次转写 / 导出。**自持一份状态**而不是塞进 `store.svelte.ts`：
 * 那个文件有行数预算（红线 11，只许变短），而这条偏好没有一行是需要跟 store
 * 放在一起的。
 *
 * 收起后的开关不能留在左栏：那 52px 里 macOS 系统红绿灯占 x≈19–71，按钮会被
 * 压在红绿灯上点不到。所以由 `SidebarToggle.svelte` 按状态决定挂在左栏还是顶栏。
 */

const STORAGE_KEY = 'kikusub.sidebarCollapsed';
const GROUPS_STORAGE_KEY = 'kikusub.sidebarGroups';

function initial(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

function initialGroups(): Record<string, boolean> {
  try {
    const raw = localStorage.getItem(GROUPS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const out: Record<string, boolean> = {};
      for (const [k, v] of Object.entries(parsed)) {
        if (typeof v === 'boolean') out[k] = v;
      }
      return out;
    }
    return {};
  } catch {
    return {};
  }
}

export const sidebarPrefs = $state({
  collapsed: initial(),
  collapsedGroups: initialGroups(),
});

export function toggleSidebar(): void {
  sidebarPrefs.collapsed = !sidebarPrefs.collapsed;
  try {
    localStorage.setItem(STORAGE_KEY, sidebarPrefs.collapsed ? '1' : '0');
  } catch {
    /* 隐私模式 / 配额满了：记不住偏好不影响本次使用 */
  }
}

export function isSidebarGroupCollapsed(key: string): boolean {
  return Boolean(sidebarPrefs.collapsedGroups[key]);
}

export function toggleSidebarGroup(key: string): void {
  sidebarPrefs.collapsedGroups = {
    ...sidebarPrefs.collapsedGroups,
    [key]: !sidebarPrefs.collapsedGroups[key],
  };
  try {
    localStorage.setItem(GROUPS_STORAGE_KEY, JSON.stringify(sidebarPrefs.collapsedGroups));
  } catch {
    /* 隐私模式 / 配额满了：记不住偏好不影响本次使用 */
  }
}
