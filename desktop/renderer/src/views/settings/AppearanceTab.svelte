<script lang="ts">
  /**
   * 「外观与朗读」页签：外观三选一 + 字幕字体 + 章节命名 + 朗读偏好。
   *
   * 2026-11-25 用户拍板把两件事拆开了（见 DESIGN.md）：
   * 1. **外观**默认跟随系统（HIG：不建议应用自己提供明暗开关），设置里保留
   *    「日间校样 / 夜间配音」的显式覆盖，方便夜间长时间工作；
   * 2. **明朝字幕字体**从主题配色里剥离，成为独立的「黑体 / 明朝」偏好。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import AppearancePicker from '../../components/settings/appearance/AppearancePicker.svelte';
  import ChapterNaming from '../../components/settings/appearance/ChapterNaming.svelte';
  import CueFontPicker from '../../components/settings/appearance/CueFontPicker.svelte';
  import PalettePicker from '../../components/settings/appearance/PalettePicker.svelte';
  import ReviewInteractionPrefs from '../../components/settings/appearance/ReviewInteractionPrefs.svelte';
  import TtsPrefList from '../../components/settings/appearance/TtsPrefList.svelte';
  import TtsVoiceManager from '../../components/tts/TtsVoiceManager.svelte';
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
    PALETTES,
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

  <SettingsSection
    title="章节命名"
    caption="按顺序自动命名新建章节，不覆盖手动命名。"
  >
    <ChapterNaming />
  </SettingsSection>

  <SettingsSection
    title="核对台交互"
    caption="自定义核对台时间轴拖动后的默认反馈，修改后立即生效。"
  >
    <ReviewInteractionPrefs />
  </SettingsSection>

  <SettingsSection
    title="朗读"
    caption="决定核对台「朗读」默认用哪一层声音，并管理克隆音色库与本地克隆模型。"
  >
    <TtsPrefList />
    <TtsVoiceManager mode="settings" />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
