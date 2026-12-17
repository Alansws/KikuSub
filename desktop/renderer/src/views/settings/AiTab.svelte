<script lang="ts">
  /**
   * 「Agent 与 AI」页签：外部 Agent 全托管 → 本机模型 → 软件内直调。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import AgentPanel from '../../components/settings/ai/AgentPanel.svelte';
  import LocalModelPanel from '../../components/settings/ai/LocalModelPanel.svelte';
  import AiPanel from '../../components/settings/ai/AiPanel.svelte';
  import { aiState } from '../../lib/settings/aiConfig.svelte';
  import { advancedAiMeta } from '../../lib/settings/aiFold';
  import { skillState, skillStatusOk } from '../../lib/settings/skill.svelte';
  import { cliState, cliStatusOk } from '../../lib/settings/cli.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../components/ui';
  import { setView } from '../../lib/store.svelte';
  import { closeSettings } from '../../lib/settings/nav.svelte';

  const agentMeta = $derived.by(() => {
    const cliOk = cliStatusOk(cliState.info);
    const skillOk = skillStatusOk(skillState.info);
    if (cliOk && skillOk) return '已就绪';
    if (cliState.info?.installed || skillState.info?.installed) return '需更新';
    return '未配置';
  });

  const localMeta = $derived(advancedAiMeta(aiState.cfg, aiState.arbHasKey));

  const directMeta = $derived.by(() => {
    if (!aiState.cfg?.enabled) return '已关闭';
    return aiState.hasKey ? '已启用' : aiState.cfg?.key_optional ? '本地接口' : '未配 Key';
  });
</script>

<div class="sections">
  <SettingsSection
    title="外部 Agent"
    caption="连接 Antigravity、Claude Code 等外部 Agent。"
    meta={agentMeta}
  >
    <AgentPanel />
  </SettingsSection>

  <SettingsSection
    settingId="ai-local"
    title="本机模型"
    caption="敏感模式隔离处理与双引擎单句判定。"
    meta={localMeta}
  >
    <LocalModelPanel />
  </SettingsSection>

  <SettingsSection
    settingId="ai-direct"
    title="软件内直调"
    caption="用于软件内润色与翻译；使用外部 Agent 时可关闭。"
    meta={directMeta}
  >
    <AiPanel />
  </SettingsSection>

  <SettingsSection
    title="提示词库"
    caption="管理单源/双源润色、断句重排与翻译使用的提示词模板。"
  >
    <InsetGroup>
      <InsetRow
        label="提示词模板"
        labelClass="set-row-title"
        info="自定义润色、断句重排与翻译提示词，支持恢复内置默认。"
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
