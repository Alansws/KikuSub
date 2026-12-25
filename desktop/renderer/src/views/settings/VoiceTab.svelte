<script lang="ts">
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import VoiceClonePanel from '../../components/settings/engines/VoiceClonePanel.svelte';
  import TtsPrefList from '../../components/settings/appearance/TtsPrefList.svelte';
  import TtsVoiceManager from '../../components/tts/TtsVoiceManager.svelte';
  import { openPath } from '../../lib/settings/paths.svelte';
</script>

<div class="sections">
  <SettingsSection
    settingId="voice-model"
    title="零样本克隆模型"
    caption="两套本地克隆引擎共用同一音色库：ZONOS3-Mini 极速试听，OmniVoice 高保真复核（均按需下载）。"
  >
    <VoiceClonePanel onOpenDir={(dir) => openPath(dir)} />
  </SettingsSection>

  <SettingsSection
    settingId="voice-prefs"
    title="朗读偏好"
    caption="设置核对台「朗读」默认使用的音色层级与克隆引擎。"
  >
    <TtsPrefList />
  </SettingsSection>

  <SettingsSection
    settingId="voice-library"
    title="共用克隆音色库"
    caption="建一次音色，ZONOS3 极速与 OmniVoice 高保真都能直接复用。"
  >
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
