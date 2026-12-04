<script lang="ts">
  /**
   * 命令行工具：把 app 内的 kikusub 软链到 ~/.local/bin，并给出 PATH 引导。
   */
  import { onMount } from 'svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import { toast } from '../../../lib/store.svelte';
  import {
    cliState,
    cliStatusLabel,
    cliStatusOk,
    installCli,
    loadCli,
    uninstallCli,
  } from '../../../lib/settings/cli.svelte';

  const status = $derived(cliStatusLabel(cliState.info));
  const ok = $derived(cliStatusOk(cliState.info));
  const hint = $derived(cliState.info?.hint ?? null);
  const showHint = $derived(Boolean(cliState.info?.installed && !cliState.info?.inPath));
  const targetPath = $derived(
    cliState.info?.target || '/Applications/KikuSub.app/Contents/Resources/bin/kikusub',
  );

  onMount(() => {
    void loadCli();
  });

  async function copyHint() {
    if (!hint) return;
    try {
      const done = await window.kikusub.writeClipboard(hint.command);
      toast(done ? '已复制；贴进终端执行后重开终端' : '复制失败，请手动选中命令', done ? 'info' : 'warn');
    } catch (err) {
      toast((err as Error).message, 'error');
    }
  }

  function install() {
    void installCli();
  }
</script>

<InsetGroup description="运行中的 App 会把端口/token 写到 outputs/runtime.json（0600）；CLI 只读它，提案提交后界面 2 秒内自动刷新。">
  <InsetRow
    label="命令位置"
    info="外部 Agent 用 kikusub project / cues / cue / listen / propose 读工程、提交审阅提案；应用仍由你在界面里点。"
  >
    <span class="set-path path-trunc" title={cliState.info?.linkPath ?? ''}>
      {cliState.info?.linkPath || '~/.local/bin/kikusub'}
    </span>
    <span class="cli-state" class:ok>{status}</span>
    <MacButton variant="secondary" size="sm" onclick={install} disabled={cliState.busy}>
      {cliState.busy ? '安装中…' : cliState.info?.installed ? '重新安装' : '安装命令'}
    </MacButton>
    {#if cliState.info?.installed}
      <MacButton variant="ghost" size="sm" onclick={() => void uninstallCli()} disabled={cliState.busy}>
        移除
      </MacButton>
    {/if}
    <MacButton variant="ghost" size="sm" onclick={() => void loadCli()} disabled={cliState.busy}>
      刷新
    </MacButton>
  </InsetRow>

  {#if cliState.info?.conflict}
    <InsetRow label="安装冲突">
      <span class="warn-msg">{cliState.info.error}</span>
    </InsetRow>
  {/if}

  {#if showHint && hint}
    <InsetRow
      label="PATH 提示"
      info="macOS 默认不包含 ~/.local/bin；执行右侧命令写入 ~/.zshrc 后重开终端。"
    >
      <code class="cli-cmd" title={hint.command}>{hint.command}</code>
      <MacButton variant="ghost" size="sm" onclick={() => void copyHint()}>复制命令</MacButton>
    </InsetRow>
  {/if}

  <InsetRow label="兜底路径" info="未装软链或 PATH 不可用时，可直接用该路径运行。">
    <span class="set-path path-trunc" title={targetPath}>{targetPath}</span>
  </InsetRow>
</InsetGroup>

<style>
  .path-trunc {
    max-width: 220px;
  }
  .cli-state {
    font-size: var(--fs-label);
    color: var(--warn);
    white-space: nowrap;
  }
  .cli-state.ok {
    color: var(--success);
  }
  .cli-cmd {
    font-family: var(--font-mono);
    font-size: 11px;
    padding: 2px var(--sp-1);
    border-radius: var(--rad-xs);
    background: var(--well);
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
