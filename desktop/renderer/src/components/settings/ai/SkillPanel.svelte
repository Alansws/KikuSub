<script lang="ts">
  /**
   * Agent 技能：InsetGroup + InsetRow + MacButton。
   */
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import { app } from '../../../lib/store.svelte';
  import {
    installSkill,
    loadSkill,
    skillState,
    skillStatusLabel,
    skillStatusOk,
  } from '../../../lib/settings/skill.svelte';

  const status = $derived(skillStatusLabel(skillState.info));
  const ok = $derived(skillStatusOk(skillState.info));

  function install() {
    void installSkill({
      output_dir: app.config?.output_dir || '',
      export_dir: app.config?.export_dir || '',
    });
  }
</script>

<InsetGroup description="配置后，agent 可读字幕并写出建议文件，回到「润色 → 重新加载」逐条对照。技能不直接改字幕，也不写入密钥。">
  <InsetRow
    label="安装位置"
    info="装到用户级技能根目录，DSH 等 agent 启动时自动扫描。"
  >
    <span class="set-path path-trunc" title={skillState.info?.targetDir ?? ''}>
      {skillState.info?.targetDir || '—'}
    </span>
    <span class="skill-state" class:ok>{status}</span>
    <MacButton variant="secondary" size="sm" onclick={install} disabled={skillState.busy}>
      {skillState.busy ? '配置中…' : '一键配置'}
    </MacButton>
    <MacButton variant="ghost" size="sm" onclick={loadSkill} disabled={skillState.busy}>
      刷新
    </MacButton>
  </InsetRow>
</InsetGroup>

<style>
  .path-trunc {
    max-width: 220px;
  }
  .skill-state {
    font-size: var(--fs-label);
    color: var(--warn);
    white-space: nowrap;
  }
  .skill-state.ok {
    color: var(--success);
  }
</style>
