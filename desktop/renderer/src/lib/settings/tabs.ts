/**
 * 设置页的 8 个子页签（MacWhisper 4 组 × 8 项双栏导航）。
 *
 * 为什么要独立成文件：页签 id 要同时被多处使用——侧栏 ⌘, 之后的落点（记忆）、
 * 截图脚本、深链跳转、以及测试。
 */

export type SettingsTabId =
  | 'general'
  | 'appearance'
  | 'engines'
  | 'voice'
  | 'ai'
  | 'agent'
  | 'storage'
  | 'env';

export type SettingsTabGroupId = 'core' | 'speech' | 'intelligence' | 'system';

export interface SettingsTabGroupSpec {
  id: SettingsTabGroupId;
  label: string;
}

export interface SettingsTabSpec {
  id: SettingsTabId;
  group: SettingsTabGroupId;
  label: string;
  /** Icon.svelte 的图标名（不要用 emoji）。 */
  icon: string;
  /** app.css 低饱和语义色令牌（如 '--tag-0'、'--ink-2'），禁止硬编码 hex。 */
  iconTone: string;
  /** 读屏与右侧顶栏副标的一句话。 */
  hint: string;
}

export const SETTINGS_TAB_GROUPS: SettingsTabGroupSpec[] = [
  { id: 'core', label: '常规' },
  { id: 'speech', label: '转写与语音' },
  { id: 'intelligence', label: '智能与扩展' },
  { id: 'system', label: '系统' },
];

export const SETTINGS_TABS: SettingsTabSpec[] = [
  {
    id: 'general',
    group: 'core',
    label: '通用',
    icon: 'gear',
    iconTone: '--ink-2',
    hint: '媒体导入、退出清理、章节命名与核对台交互',
  },
  {
    id: 'appearance',
    group: 'core',
    label: '外观',
    icon: 'swatch',
    iconTone: '--tag-4',
    hint: '外观模式、界面配色与字幕字体',
  },
  {
    id: 'engines',
    group: 'speech',
    label: '转写引擎',
    icon: 'chip',
    iconTone: '--tag-0',
    hint: '本机模型总览与四个转写引擎',
  },
  {
    id: 'voice',
    group: 'speech',
    label: '朗读与音色',
    icon: 'mic',
    iconTone: '--tag-3',
    hint: 'OmniVoice 克隆模型、朗读偏好与音色库',
  },
  {
    id: 'ai',
    group: 'intelligence',
    label: '软件内 AI',
    icon: 'sparkle',
    iconTone: '--tag-1',
    hint: '直调 API 模型配置与提示词模板',
  },
  {
    id: 'agent',
    group: 'intelligence',
    label: '本机与 Agent',
    icon: 'sliders',
    iconTone: '--tag-2',
    hint: '外部 Agent 全托管与本机 LM Studio 模型',
  },
  {
    id: 'storage',
    group: 'system',
    label: '路径与存储',
    icon: 'folder',
    iconTone: '--tag-5',
    hint: '模型与导出路径、磁盘占用与清理',
  },
  {
    id: 'env',
    group: 'system',
    label: '环境与诊断',
    icon: 'gauge',
    iconTone: '--ink-3',
    hint: '硬件加速、运行环境与日志诊断',
  },
];

/** 记忆用：上次停在哪一页。 */
export const SETTINGS_TAB_STORAGE_KEY = 'kikusub.settingsTab';

interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

const DEFAULT_TAB: SettingsTabId = 'general';

export function isSettingsTabId(value: unknown): value is SettingsTabId {
  return SETTINGS_TABS.some((tab) => tab.id === value);
}

/** 按分组返回导航列表，保持 SETTINGS_TAB_GROUPS 与 SETTINGS_TABS 声明顺序。 */
export function tabsByGroup(): Array<{ group: SettingsTabGroupSpec; items: SettingsTabSpec[] }> {
  return SETTINGS_TAB_GROUPS.map((group) => ({
    group,
    items: SETTINGS_TABS.filter((tab) => tab.group === group.id),
  }));
}

export function tabSpecOf(id: SettingsTabId): SettingsTabSpec {
  return SETTINGS_TABS.find((tab) => tab.id === id) ?? SETTINGS_TABS[0];
}

/** 读上次的页签；旧值/坏值/无 localStorage 都退回第一页。 */
export function readSettingsTab(storage?: StorageLike | null): SettingsTabId {
  const store = storage ?? (typeof localStorage === 'undefined' ? null : localStorage);
  if (!store) return DEFAULT_TAB;
  try {
    const raw = store.getItem(SETTINGS_TAB_STORAGE_KEY);
    return isSettingsTabId(raw) ? raw : DEFAULT_TAB;
  } catch {
    return DEFAULT_TAB;
  }
}

export function saveSettingsTab(id: SettingsTabId, storage?: StorageLike | null) {
  const store = storage ?? (typeof localStorage === 'undefined' ? null : localStorage);
  if (!store || !isSettingsTabId(id)) return;
  try {
    store.setItem(SETTINGS_TAB_STORAGE_KEY, id);
  } catch {
    /* 隐私模式写不进去时忽略：页签记忆不是关键数据 */
  }
}

/** ↑/↓ 切换：到头绕回另一端（macOS 侧栏列表的习惯；分段控件时代是 ←/→）。 */
export function stepSettingsTab(current: SettingsTabId, delta: number): SettingsTabId {
  const index = SETTINGS_TABS.findIndex((tab) => tab.id === current);
  if (index < 0) return DEFAULT_TAB;
  const count = SETTINGS_TABS.length;
  const next = (((index + delta) % count) + count) % count;
  return SETTINGS_TABS[next].id;
}

export { DEFAULT_TAB as DEFAULT_SETTINGS_TAB };
