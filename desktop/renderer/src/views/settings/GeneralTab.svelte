<script lang="ts">
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import ImportAndQuitPrefs from '../../components/settings/general/ImportAndQuitPrefs.svelte';
  import WorkspaceModulePrefs from '../../components/settings/general/WorkspaceModulePrefs.svelte';
  import ChapterNaming from '../../components/settings/appearance/ChapterNaming.svelte';
  import ReviewInteractionPrefs from '../../components/settings/appearance/ReviewInteractionPrefs.svelte';
</script>

<div class="sections">
  <SettingsSection title="媒体与退出" caption="新导入媒体的保存方式，以及退出窗口时的临时文件清理规则。">
    <ImportAndQuitPrefs />
  </SettingsSection>

  <SettingsSection
    settingId="general-chapter"
    title="章节命名"
    caption="按顺序自动命名新建章节，不覆盖手动命名。"
  >
    <ChapterNaming />
  </SettingsSection>

  <SettingsSection
    settingId="general-review"
    title="核对台交互"
    caption="自定义核对台时间轴拖动后的默认反馈，修改后立即生效。"
  >
    <ReviewInteractionPrefs />
  </SettingsSection>

  <SettingsSection
    settingId="general-modules"
    title="工作台模块"
    caption="按需隐藏不使用的可选学习模块，不删除本地已保存数据。"
  >
    <WorkspaceModulePrefs />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
