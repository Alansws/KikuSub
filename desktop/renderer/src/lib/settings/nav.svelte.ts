import { setView } from '../store.svelte';
import { readSettingsTab, saveSettingsTab, type SettingsTabId } from './tabs';

export const settingsNav = $state<{ tab: SettingsTabId }>({
  tab: readSettingsTab(),
});

export function selectSettingsTab(id: SettingsTabId) {
  settingsNav.tab = id;
  saveSettingsTab(id);
}

/** 跳转到设置页，并可选直达指定子页签（如 'engines' / 'ai'）。 */
export function openSettings(tab?: SettingsTabId) {
  if (tab) selectSettingsTab(tab);
  setView('settings');
}
