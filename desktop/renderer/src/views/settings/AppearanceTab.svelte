<script lang="ts">
  /**
   * 「外观」页签：外观模式、界面配色与字幕字体。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import AppearancePicker from '../../components/settings/appearance/AppearancePicker.svelte';
  import CueFontPicker from '../../components/settings/appearance/CueFontPicker.svelte';
  import PalettePicker from '../../components/settings/appearance/PalettePicker.svelte';
  import { app } from '../../lib/store.svelte';
  import {
    appearance,
    setAppearance,
    setCueFont,
    setPalette,
  } from '../../lib/appearanceState.svelte';
  import {
    APPEARANCE_SHOTS,
    CUE_FONTS,
    cueFontName,
    paletteName,
    type ThemeId,
  } from '../../lib/themes';

  const resolvedName = $derived(
    APPEARANCE_SHOTS.find((shot) => shot.id === (app.theme as ThemeId))?.name ?? app.theme,
  );
</script>

<div class="sections">
  <SettingsSection
    settingId="appearance-theme"
    title="外观"
    caption="默认跟随系统日夜自动切换，也可手动锁定明暗。"
    meta={`当前：${resolvedName}`}
  >
    <AppearancePicker
      current={appearance.preference}
      resolved={app.theme as ThemeId}
      systemDark={appearance.systemDark}
      palette={appearance.palette}
      onselect={(id) => setAppearance(id)}
    />
  </SettingsSection>

  <SettingsSection
    settingId="appearance-palette"
    title="界面配色"
    caption="四套双模色板，实时切换，不影响字号与排版。"
    meta={`当前：${paletteName(appearance.palette)}`}
  >
    <PalettePicker
      current={appearance.palette}
      resolved={app.theme as ThemeId}
      onselect={(id) => setPalette(id)}
    />
  </SettingsSection>

  <SettingsSection
    settingId="appearance-font"
    title="字幕字体"
    caption="仅切换字幕正文（原文/译文）字体；黑体易扫读，明朝近成片。"
    meta={`当前：${cueFontName(appearance.cueFont)}（${CUE_FONTS.length} 种）`}
  >
    <CueFontPicker current={appearance.cueFont} onselect={(id) => setCueFont(id)} />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
