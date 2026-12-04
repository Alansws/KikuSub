import { readSettingsTab, saveSettingsTab, type SettingsTabId } from './tabs';

export const settingsNav = $state<{ open: boolean; tab: SettingsTabId }>({
  open: false,
  tab: readSettingsTab(),
});

export function selectSettingsTab(id: SettingsTabId) {
  settingsNav.tab = id;
  saveSettingsTab(id);
}

/** 打开独立悬空偏好设置窗，并可选直达指定子页签（如 'engines' / 'ai'）。 */
export function openSettings(tab?: SettingsTabId) {
  if (tab) selectSettingsTab(tab);
  settingsNav.open = true;
}

export function closeSettings() {
  settingsNav.open = false;
}

export function toggleSettings(tab?: SettingsTabId) {
  if (tab) selectSettingsTab(tab);
  settingsNav.open = !settingsNav.open;
}
