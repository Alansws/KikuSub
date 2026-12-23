<script lang="ts">
  /**
   * 外部 Agent 全托管：统一管理 CLI 软链与随包技能，一键安装/更新。
   */
  import { onMount } from 'svelte';
  import { InsetGroup, InsetRow, MacButton, PathDisplay } from '../../ui';
  import { openPath, reveal } from '../../../lib/settings/paths.svelte';
  import { app } from '../../../lib/store.svelte';
  import {
    cliState,
    cliStatusLabel,
    cliStatusOk,
    configureCliPath,
    installCli,
    loadCli,
    uninstallCli,
  } from '../../../lib/settings/cli.svelte';
  import {
    installSkill,
    loadSkill,
    skillIsProtected,
    skillNeedsUpdate,
    skillState,
    skillStatusLabel,
    skillStatusOk,
  } from '../../../lib/settings/skill.svelte';

  const cliStatus = $derived(cliStatusLabel(cliState.info));
  const cliOk = $derived(cliStatusOk(cliState.info));
  const skillStatus = $derived(skillStatusLabel(skillState.info));
  const skillOk = $derived(skillStatusOk(skillState.info));
  const skillProtected = $derived(skillIsProtected(skillState.info));
  const allOk = $derived(cliOk && skillOk);
  const busy = $derived(cliState.busy || skillState.busy);
  const anyInstalled = $derived(Boolean(cliState.info?.installed || skillState.info?.installed));

  const hint = $derived(cliState.info?.hint ?? null);
  const showHint = $derived(Boolean(cliState.info?.installed && !cliState.info?.inPath));

  let confirmOverwrite = $state(false);

  onMount(() => {
    void loadCli();
    void loadSkill();
  });

  function currentPaths() {
    return {
      output_dir: app.config?.output_dir || '',
      export_dir: app.config?.export_dir || '',
    };
  }

  async function syncAll() {
    if (busy) return;
    const paths = currentPaths();
    const shouldSyncCli = !cliOk || allOk;
    const shouldSyncSkill =
      skillNeedsUpdate(skillState.info) || (allOk && !skillIsProtected(skillState.info));
    if (shouldSyncCli) await installCli();
    if (shouldSyncSkill) await installSkill(paths);
  }

  async function confirmRestoreSkill() {
    if (busy) return;
    confirmOverwrite = false;
    await installSkill(currentPaths(), { force: true });
  }

  async function refreshAll() {
    if (busy) return;
    confirmOverwrite = false;
    await Promise.all([loadCli(), loadSkill()]);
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
    <span class="cli-state" class:ok={cliOk}>{cliStatus}</span>
    {#if cliState.info?.installed}
      <MacButton variant="ghost" size="sm" onclick={() => void uninstallCli()} disabled={busy}>
        移除
      </MacButton>
    {/if}
    {#snippet below()}
      <PathDisplay
        path={cliState.info?.linkPath || '~/.local/bin/kikusub'}
        kind="file"
        variant="well"
        copyable
        onOpen={cliState.info?.linkPath ? () => reveal(cliState.info!.linkPath!) : undefined}
      />
      {#if cliState.info?.installed && !cliState.info?.upToDate}
        {#if cliState.info.brokenLink}
          <p class="row-subnote">软链目标已移动或删除，点「一键更新」重新指向当前应用</p>
        {:else if cliState.info.pointsToOtherKikusub}
          <p class="row-subnote">
            当前指向另一位置的应用（{cliState.info.rawTarget}），点「一键更新」切换至当前应用
          </p>
        {/if}
      {/if}
    {/snippet}
  </InsetRow>

  <InsetRow
    label="Agent 技能"
    labelClass="set-row-title"
    info="安装至 ~/.agents/skills/kikusub-subtitle，支持双模式流程。"
  >
    <span
      class="skill-state"
      class:ok={skillOk && !skillProtected}
      class:neutral={skillProtected}
    >
      {skillStatus}
    </span>
    {#if skillProtected}
      {#if confirmOverwrite}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => void confirmRestoreSkill()}
          disabled={busy}
        >
          确认覆盖（自动备份）
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          onclick={() => {
            confirmOverwrite = false;
          }}
          disabled={busy}
        >
          取消
        </MacButton>
      {:else}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => {
            confirmOverwrite = true;
          }}
          disabled={busy}
        >
          恢复随包版
        </MacButton>
      {/if}
    {/if}
    {#snippet below()}
      <PathDisplay
        path={skillState.info?.targetDir || '~/.agents/skills/kikusub-subtitle'}
        kind="dir"
        variant="well"
        copyable
        onOpen={skillState.info?.targetDir ? () => openPath(skillState.info!.targetDir!) : undefined}
      />
      {#if skillState.info?.state === 'customized'}
        <p class="row-subnote">
          检测到本地修改，一键更新不会覆盖它{skillState.info.updateAvailable ? '（随包有新版）' : ''}
        </p>
      {:else if skillState.info?.state === 'newer_installed'}
        <p class="row-subnote">
          本机技能版本（v{skillState.info.installedAppVersion}）高于当前应用（v{skillState.info.appVersion}）
        </p>
      {/if}
    {/snippet}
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
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => void configureCliPath()}
        disabled={busy}
      >
        写入 ~/.zshrc
      </MacButton>
      {#snippet below()}
        <PathDisplay path={hint.command} kind="command" variant="well" copyable />
      {/snippet}
    </InsetRow>
  {/if}
</InsetGroup>

<style>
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
  .skill-state.neutral {
    color: var(--ink-2);
  }
  .row-subnote {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    line-height: 1.4;
  }
  .warn-msg {
    font-size: var(--fs-label);
    color: var(--warn);
  }
</style>
