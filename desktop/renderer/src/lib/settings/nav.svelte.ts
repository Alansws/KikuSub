import { readSettingsTab, saveSettingsTab, type SettingsTabId } from './tabs';

export const settingsNav = $state<{
  open: boolean;
  tab: SettingsTabId;
  pendingAnchor: string;
  searchQuery: string;
}>({
  open: false,
  tab: readSettingsTab(),
  pendingAnchor: '',
  searchQuery: '',
});

export function selectSettingsTab(id: SettingsTabId, anchorId = '') {
  settingsNav.tab = id;
  saveSettingsTab(id);
  if (anchorId) {
    settingsNav.pendingAnchor = anchorId;
  }
}

/** 打开独立悬空偏好设置窗，并可选直达指定子页签与锚点（如 'storage', 'env-storage'）。 */
export function openSettings(tab?: SettingsTabId, anchorId = '') {
  if (tab) {
    selectSettingsTab(tab, anchorId);
  } else if (anchorId) {
    settingsNav.pendingAnchor = anchorId;
  }
  settingsNav.open = true;
}

export function closeSettings() {
  settingsNav.open = false;
  settingsNav.searchQuery = '';
  settingsNav.pendingAnchor = '';
}

export function toggleSettings(tab?: SettingsTabId) {
  if (tab) selectSettingsTab(tab);
  if (settingsNav.open) {
    closeSettings();
  } else {
    settingsNav.open = true;
  }
}

export function clearPendingAnchor() {
  settingsNav.pendingAnchor = '';
}

export function clearSettingsSearch() {
  settingsNav.searchQuery = '';
}
