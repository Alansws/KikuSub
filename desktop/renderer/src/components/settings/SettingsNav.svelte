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
  .set-nav {
    min-width: 0;
  }
</style>
