<script lang="ts">
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import VoiceClonePanel from '../../components/settings/engines/VoiceClonePanel.svelte';
  import TtsPrefList from '../../components/settings/appearance/TtsPrefList.svelte';
  import TtsVoiceManager from '../../components/tts/TtsVoiceManager.svelte';
  import { openPath } from '../../lib/settings/paths.svelte';
  import { tts } from '../../lib/store.svelte';
</script>

<div class="sections">
  <SettingsSection
    settingId="voice-model"
    title="OmniVoice 克隆模型"
    caption="从视频中截取 3–10 秒人声，本地克隆声线朗读日文台词（可选）。"
  >
    <VoiceClonePanel onOpenDir={() => openPath(tts.engine?.model_dir ?? '')} />
  </SettingsSection>

  <SettingsSection
    settingId="voice-prefs"
    title="朗读偏好"
    caption="决定核对台「朗读」默认使用的音色层级。"
  >
    <TtsPrefList />
  </SettingsSection>

  <SettingsSection
    settingId="voice-library"
    title="克隆音色库"
    caption="导入参考音频、试听、重命名或删除已保存的克隆音色。"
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
