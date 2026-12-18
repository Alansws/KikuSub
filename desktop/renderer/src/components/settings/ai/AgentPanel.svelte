<script lang="ts">
  /**
   * 外部 Agent 全托管：统一管理 CLI 软链与随包技能，一键安装/更新。
   */
  import { onMount } from 'svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import { app, toast } from '../../../lib/store.svelte';
  import {
    cliState,
    cliStatusLabel,
    cliStatusOk,
    installCli,
    loadCli,
    uninstallCli,
  } from '../../../lib/settings/cli.svelte';
  import {
    installSkill,
    loadSkill,
    skillState,
    skillStatusLabel,
    skillStatusOk,
  } from '../../../lib/settings/skill.svelte';

  const cliStatus = $derived(cliStatusLabel(cliState.info));
  const cliOk = $derived(cliStatusOk(cliState.info));
  const skillStatus = $derived(skillStatusLabel(skillState.info));
  const skillOk = $derived(skillStatusOk(skillState.info));
  const allOk = $derived(cliOk && skillOk);
  const busy = $derived(cliState.busy || skillState.busy);
  const anyInstalled = $derived(Boolean(cliState.info?.installed || skillState.info?.installed));

  const hint = $derived(cliState.info?.hint ?? null);
  const showHint = $derived(Boolean(cliState.info?.installed && !cliState.info?.inPath));

  onMount(() => {
    void loadCli();
    void loadSkill();
  });

  async function syncAll() {
    if (busy) return;
    if (!cliOk) await installCli();
    if (!skillOk) {
      await installSkill({
        output_dir: app.config?.output_dir || '',
        export_dir: app.config?.export_dir || '',
      });
    }
    if (cliOk && skillOk) {
      await installCli();
      await installSkill({
        output_dir: app.config?.output_dir || '',
        export_dir: app.config?.export_dir || '',
      });
    }
  }

  async function refreshAll() {
    if (busy) return;
    await Promise.all([loadCli(), loadSkill()]);
  }

  async function copyHint() {
    if (!hint) return;
    try {
      const done = await window.kikusub.writeClipboard(hint.command);
      toast(done ? '已复制；贴进终端执行后重开终端' : '复制失败，请手动选中命令', done ? 'info' : 'warn');
    } catch (err) {
      toast((err as Error).message, 'error');
    }
  }
</script>

<InsetGroup>
  <InsetRow label="集成状态" labelClass="set-row-title">
    <span class="agent-state" class:ok={allOk}>
      {allOk ? '已就绪' : anyInstalled ? '需更新' : '未配置'}
    </span>
    <MacButton variant={allOk ? 'secondary' : 'primary'} size="sm" onclick={syncAll} disabled={busy}>
      {busy ? '配置中…' : allOk ? '重新同步' : anyInstalled ? '一键更新' : '一键配置'}
    </MacButton>
    <MacButton variant="ghost" size="sm" onclick={refreshAll} disabled={busy}>
      刷新
    </MacButton>
  </InsetRow>

  <InsetRow
    label="命令行工具"
    labelClass="set-row-title"
    info="软链至 ~/.local/bin/kikusub，供外部 Agent 联动控制。"
  >
    <span class="set-path path-trunc" title={cliState.info?.linkPath ?? ''}>
      {cliState.info?.linkPath || '~/.local/bin/kikusub'}
    </span>
    <span class="cli-state" class:ok={cliOk}>{cliStatus}</span>
    {#if cliState.info?.installed}
      <MacButton variant="ghost" size="sm" onclick={() => void uninstallCli()} disabled={busy}>
        移除
      </MacButton>
    {/if}
  </InsetRow>

  <InsetRow
    label="Agent 技能"
    labelClass="set-row-title"
    info="安装至 ~/.agents/skills/kikusub-subtitle，支持双模式流程。"
  >
    <span class="set-path path-trunc" title={skillState.info?.targetDir ?? ''}>
      {skillState.info?.targetDir || '~/.agents/skills/kikusub-subtitle'}
    </span>
    <span class="skill-state" class:ok={skillOk}>{skillStatus}</span>
  </InsetRow>

  {#if cliState.info?.conflict}
    <InsetRow label="安装冲突">
      <span class="warn-msg">{cliState.info.error}</span>
    </InsetRow>
  {/if}

  {#if showHint && hint}
    <InsetRow
      label="PATH 配置"
      info="将 ~/.local/bin 写入 ~/.zshrc 后重开终端生效。"
    >
      <code class="cli-cmd" title={hint.command}>{hint.command}</code>
      <MacButton variant="ghost" size="sm" onclick={() => void copyHint()}>复制命令</MacButton>
    </InsetRow>
  {/if}
</InsetGroup>

<style>
  .path-trunc {
    max-width: 210px;
  }
  .agent-state,
  .cli-state,
  .skill-state {
    font-size: var(--fs-label);
    color: var(--warn);
    white-space: nowrap;
  }
  .agent-state.ok,
  .cli-state.ok,
  .skill-state.ok {
    color: var(--success);
  }
  .cli-cmd {
    font-family: var(--font-mono);
    font-size: 11px;
    padding: 2px var(--sp-1);
    border-radius: var(--rad-xs);
    background: var(--fill);
    border: 0.5px solid var(--line-2);
    color: var(--ink-2);
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    user-select: all;
  }
  .warn-msg {
    font-size: var(--fs-label);
    color: var(--warn);
  }
</style>
