<script lang="ts">
  /**
   * 「本机与 Agent」页签：外部 Agent 全托管 + 本机模型（LM Studio）。
   */
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import AgentPanel from '../../components/settings/ai/AgentPanel.svelte';
  import LocalModelPanel from '../../components/settings/ai/LocalModelPanel.svelte';
  import { aiState } from '../../lib/settings/aiConfig.svelte';
  import { advancedAiMeta } from '../../lib/settings/aiFold';
  import { skillIsProtected, skillState, skillStatusOk } from '../../lib/settings/skill.svelte';
  import { cliState, cliStatusOk } from '../../lib/settings/cli.svelte';

  const agentMeta = $derived.by(() => {
    const cliOk = cliStatusOk(cliState.info);
    const skillOk = skillStatusOk(skillState.info);
    if (cliOk && skillOk) {
      return skillIsProtected(skillState.info) ? '已就绪 · 含自定义' : '已就绪';
    }
    if (cliState.info?.installed || skillState.info?.installed) return '需更新';
    return '未配置';
  });

  const localMeta = $derived(advancedAiMeta(aiState.cfg, aiState.arbHasKey));
</script>

<div class="sections">
  <SettingsSection
    settingId="agent-external"
    title="外部 Agent 全托管"
    caption="连接外部 Agent（CLI + Skill + PATH）；全模态听音精校需支持音频读取的客户端。"
    meta={agentMeta}
  >
    <AgentPanel />
  </SettingsSection>

  <SettingsSection
    settingId="ai-local"
    title="本机模型（LM Studio）"
    caption="敏感模式隔离处理与双引擎单句判定。"
    meta={localMeta}
  >
    <LocalModelPanel />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
</style>
