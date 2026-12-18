<script lang="ts">
  /**
   * 「路径与存储」页签：路径管理 + 存储占用与清理。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import PathManager from '../../components/settings/env/PathManager.svelte';
  import StorageCard from '../../components/settings/env/StorageCard.svelte';
</script>

<div class="sections">
  <SettingsSection
    settingId="env-paths"
    title="路径管理"
    caption="配置模型、缓存与字幕导出目录；内部缓存路径按需展开查看。"
  >
    <PathManager />
  </SettingsSection>

  <SettingsSection
    settingId="env-storage"
    title="存储占用与清理"
    caption="音频缓存、代理与各类派生文件的占用；随时可以清理，不必等到退出。"
  >
    <StorageCard />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
