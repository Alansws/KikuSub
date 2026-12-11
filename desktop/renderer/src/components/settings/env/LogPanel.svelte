<script lang="ts">
  /**
   * 日志与诊断：紧凑 InsetGroup 面板 + MacButton 操作条 + 可折叠原文。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, MacButton } from '../../ui';
  import {
    cleanOldLogs,
    clearAllLogs,
    copyDiagnosticsSummary,
    copyRecentLogs,
    diagnostics,
    exportDiagBundle,
    loadDiagnostics,
    sizeText,
  } from '../../../lib/settings/diagnostics.svelte';
  import { openPath, reveal } from '../../../lib/settings/paths.svelte';

  const diag = $derived(diagnostics.data);
  const problems = $derived(diag?.recent_problems ?? []);
  const tailLines = $derived((diag?.log_tail ?? '').split('\n').filter(Boolean).length);
  const logBig = $derived((diag?.log_bytes ?? 0) > 8 * 1024 * 1024);
  const lastBundle = $derived(diagnostics.lastBundle);
</script>

<InsetGroup>
  <div class="log-summary">
    <span class="log-dot" class:on={diag?.log_exists}></span>
    <span class="log-state">
      {diag?.log_exists ? '已写入' : '尚未生成'} · {sizeText(diag?.log_bytes ?? 0)} · 保留 14 天 / 64 MB
    </span>
    <span class="set-path log-path" title={diag?.log_path ?? ''}>{diag?.log_path || '—'}</span>
  </div>

  {#if lastBundle}
    <div class="log-last">
      <Icon name="tray" size={11} />
      <span>上次导出：{lastBundle.name}（{sizeText(lastBundle.bytes)}，{lastBundle.entries} 个文件）</span>
      <MacButton variant="ghost" size="sm" onclick={() => reveal(lastBundle.path)}>显示</MacButton>
    </div>
  {/if}

  <div class="log-actions">
    <MacButton variant="primary" size="sm" onclick={exportDiagBundle} disabled={diagnostics.exporting}>
      <Icon name="tray" size={11} />
      {diagnostics.exporting ? '打包中…' : '导出诊断包'}
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={copyDiagnosticsSummary}>
      <Icon name="copy" size={11} />
      {diagnostics.copying === 'diag' ? '已复制' : '复制精简诊断'}
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={copyRecentLogs}>
      <Icon name="copy" size={11} />
      {diagnostics.copying === 'log' ? '已复制' : '复制最近日志'}
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={() => openPath(diag?.paths.log_dir ?? '')}>
      <Icon name="folder" size={11} />打开日志目录
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={cleanOldLogs} disabled={diagnostics.cleaning}>
      <Icon name="refresh" size={11} />
      {diagnostics.cleaning ? '清理中…' : '清理旧日志'}
    </MacButton>
    <MacButton variant="destructive" size="sm" onclick={clearAllLogs} disabled={diagnostics.cleaning}>
      <Icon name="trash" size={11} />清空全部日志
    </MacButton>
    <span class="log-refresh">
      <MacButton variant="ghost" size="sm" onclick={() => loadDiagnostics()} disabled={diagnostics.loading}>
        {diagnostics.loading ? '读取中…' : '刷新'}
      </MacButton>
    </span>
  </div>

  {#if logBig}
    <div class="log-warn">
      <Icon name="warn" size={12} />
      <span>日志已超过 {sizeText(diag?.log_bytes ?? 0)}，可点「清空全部日志」释放空间（不影响字幕和设置）。</span>
    </div>
  {/if}

  {#if problems.length}
    <pre class="log-problems" aria-label="最近问题">{problems.join('\n')}</pre>
  {:else}
    <p class="log-empty">最近日志里没有 ERROR / WARNING。</p>
  {/if}

  <details class="log-more">
    <summary>
      <span class="more-chev"><Icon name="chevron-down" size={11} /></span>
      <span>查看最近日志原文（{tailLines} 行）</span>
    </summary>
    <pre class="log-raw">{diag?.log_tail || '（空）'}</pre>
  </details>
</InsetGroup>

<style>
  .log-summary {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    min-width: 0;
  }
  .log-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
    flex: 0 0 6px;
  }
  .log-dot.on {
    background: var(--success);
  }
  .log-state {
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .log-path {
    flex: 1 1 180px;
    text-align: right;
    color: var(--ink-3);
  }
  .log-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--well);
  }
  .log-last {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-2);
    min-width: 0;
  }
  .log-last > span {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .log-refresh {
    margin-left: auto;
  }
  .log-warn {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-label);
  }
  .log-problems,
  .log-raw {
    margin: 0;
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-family: var(--font-mono);
    font-size: 11.5px;
    line-height: 1.5;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-all;
    max-height: 120px;
    overflow: auto;
    user-select: text;
  }
  .log-raw {
    max-height: 200px;
    background: var(--well);
    border-bottom-left-radius: var(--rad-card);
    border-bottom-right-radius: var(--rad-card);
  }
  .log-empty {
    margin: 0;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .log-more > summary {
    list-style: none;
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .log-more > summary::-webkit-details-marker {
    display: none;
  }
  .log-more > summary:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .more-chev {
    display: grid;
    place-items: center;
    transition: transform var(--dur) var(--ease);
  }
  .log-more[open] .more-chev {
    transform: rotate(180deg);
  }
  .log-more[open] > summary {
    border-bottom: 0.5px solid var(--line-2);
  }
</style>
