<script lang="ts">
  /**
   * 设置页顶部凹槽分段导航（复用 Phase 1 SegmentedControl 原语）。
   */
  import { SegmentedControl, type SegmentOption } from '../ui';
  import { SETTINGS_TABS, type SettingsTabId } from '../../lib/settings/tabs';

  let {
    tab,
    engineCount = null,
    onchange,
  }: {
    tab: SettingsTabId;
    engineCount?: number | null;
    onchange: (id: SettingsTabId) => void;
  } = $props();

  const options = $derived<SegmentOption[]>(
    SETTINGS_TABS.map((item) => ({
      id: `set-tab-${item.id}`,
      ariaControls: `set-pane-${item.id}`,
      value: item.id,
      label: item.label,
      icon: item.icon,
      badge: item.id === 'engines' && engineCount ? engineCount : undefined,
      title: item.hint,
    })),
  );
</script>

<nav class="set-nav" aria-label="设置分区">
  <SegmentedControl
    {options}
    value={tab}
    block
    ariaLabel="设置分区"
    onchange={(v) => onchange(v as SettingsTabId)}
  />
</nav>

<style>
  /* `overflow-x: auto` 是极窄场景的兜底（2026-12-09 加第 5 页签时补的）：
     `FloatingPreferencesWindow` 的 `minW` 提到 600 之后，5 项在 600px 下余
     4.6px；但用户仍可能把窗口拖到更窄（或系统字号更大），那时轨道要能横向滚，
     而不是把「个人词库」压成两行。兜底只加在这一层，不动 `SegmentedControl`
     的通用行为——它被全站几十处复用。 */
  .set-nav {
    min-width: 0;
    overflow-x: auto;
    scrollbar-width: none;
  }
  /* N4（2026-12）：三处浮层的隐藏写法原来三种（height:0 / display:none /
     scrollbar-width:none 各写各的），统一成 display:none + scrollbar-width:none。 */
  .set-nav::-webkit-scrollbar {
    display: none;
  }
</style>
