<script lang="ts">
  /**
   * 「软件内 AI」页签：软件内直调 + 提示词模板库入口。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import AiPanel from '../../components/settings/ai/AiPanel.svelte';
  import { aiState } from '../../lib/settings/aiConfig.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../components/ui';
  import { setView } from '../../lib/store.svelte';
  import { closeSettings } from '../../lib/settings/nav.svelte';

  const directMeta = $derived.by(() => {
    if (!aiState.cfg?.enabled) return '已关闭';
    return aiState.hasKey ? '已启用' : aiState.cfg?.key_optional ? '本地接口' : '未配 Key';
  });
</script>

<div class="sections">
  <SettingsSection
    settingId="ai-direct"
    title="软件内直调"
    caption="用于软件内润色与翻译；使用外部 Agent 时可关闭。"
    meta={directMeta}
  >
    <AiPanel />
  </SettingsSection>

  <SettingsSection
    settingId="ai-prompts"
    title="提示词模板"
    caption="管理单源/双源润色、断句重排与翻译使用的提示词模板。"
  >
    <InsetGroup>
      <InsetRow
        label="提示词模板"
        labelClass="set-row-title"
        sublabel="自定义润色、断句重排与翻译提示词，支持恢复内置默认"
      >
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => {
            closeSettings();
            setView('prompts');
          }}
        >
          管理提示词模板
        </MacButton>
      </InsetRow>
    </InsetGroup>
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
