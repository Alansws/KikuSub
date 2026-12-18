<script lang="ts">
  /**
   * 日志与诊断：紧凑 InsetGroup 面板 + MacButton 操作条 + 可折叠原文。
   */
  import Icon from '../../Icon.svelte';
  import { InlineNotice, InsetGroup, MacButton, PathDisplay, PopoverControl } from '../../ui';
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
  let moreOpen = $state(false);
</script>

<InsetGroup>
  <div class="log-summary">
    <div class="log-summary-head">
      <span class="log-dot" class:on={diag?.log_exists}></span>
      <span class="log-state">
        {diag?.log_exists ? '已写入' : '尚未生成'} · {sizeText(diag?.log_bytes ?? 0)} · 保留 14 天 / 64 MB
      </span>
    </div>
    <PathDisplay
      path={diag?.log_path ?? ''}
      kind="file"
      variant="well"
      copyable
      onOpen={diag?.log_path ? () => reveal(diag.log_path) : undefined}
    />
  </div>

  {#if lastBundle}
    <div class="log-last">
      <Icon name="tray" size={11} />
      <span>上次导出：{lastBundle.name}（{sizeText(lastBundle.bytes)}，{lastBundle.entries} 个文件）</span>
      <MacButton variant="ghost" size="sm" onclick={() => reveal(lastBundle.path)}>显示</MacButton>
    </div>
  {/if}

  <div class="log-actions">
    <MacButton variant="secondary" size="sm" onclick={exportDiagBundle} disabled={diagnostics.exporting}>
      <Icon name="tray" size={11} />
      {diagnostics.exporting ? '打包中…' : '导出诊断包'}
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={copyDiagnosticsSummary}>
      <Icon name="copy" size={11} />
      {diagnostics.copying === 'diag' ? '已复制' : '复制精简诊断'}
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={() => loadDiagnostics()} disabled={diagnostics.loading}>
      {diagnostics.loading ? '读取中…' : '刷新'}
    </MacButton>
    <span class="log-more-wrap">
      <PopoverControl bind:open={moreOpen} align="right" width={180} ariaLabel="更多日志操作">
        {#snippet trigger({ open: isOpen, toggle })}
          <MacButton
            variant="ghost"
            size="sm"
            icon
            active={isOpen}
            onclick={toggle}
            title="更多日志操作"
            ariaLabel="更多日志操作"
            ariaExpanded={isOpen}
            ariaHaspopup="menu"
          >
            <Icon name="more" size={13} />
          </MacButton>
        {/snippet}
        {#snippet children({ close })}
          <div class="log-menu" role="menu">
            <button
              type="button"
              class="log-menu-item"
              role="menuitem"
              onclick={() => {
                close();
                void openPath(diag?.paths.log_dir ?? '');
              }}
            >
              <Icon name="folder" size={11} />
              <span>打开日志目录</span>
            </button>
            <button
              type="button"
              class="log-menu-item"
              role="menuitem"
              onclick={() => {
                close();
                void copyRecentLogs();
              }}
            >
              <Icon name="copy" size={11} />
              <span>{diagnostics.copying === 'log' ? '已复制' : '复制最近日志'}</span>
            </button>
            <button
              type="button"
              class="log-menu-item"
              role="menuitem"
              disabled={diagnostics.cleaning}
              onclick={() => {
                close();
                void cleanOldLogs();
              }}
            >
              <Icon name="refresh" size={11} />
              <span>{diagnostics.cleaning ? '清理中…' : '清理旧日志'}</span>
            </button>
            <button
              type="button"
              class="log-menu-item log-menu-danger"
              role="menuitem"
              disabled={diagnostics.cleaning}
              onclick={() => {
                close();
                void clearAllLogs();
              }}
            >
              <Icon name="trash" size={11} />
              <span>清空全部日志</span>
            </button>
          </div>
        {/snippet}
      </PopoverControl>
    </span>
  </div>

  {#if logBig}
    <InlineNotice tone="warn" class="log-warn">
      <span>日志已超过 {sizeText(diag?.log_bytes ?? 0)}，可从更多菜单「清空全部日志」释放空间（不影响字幕和设置）。</span>
    </InlineNotice>
  {/if}

  {#if problems.length}
    <details class="log-problems-fold">
      <summary>
        <span class="more-chev"><Icon name="chevron-down" size={11} /></span>
        <span>最近检测到 {problems.length} 条异常日志</span>
      </summary>
      <pre class="log-problems" aria-label="最近问题">{problems.join('\n')}</pre>
    </details>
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
    flex-direction: column;
    align-items: stretch;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    min-width: 0;
  }
  .log-summary-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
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
  .log-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--canvas);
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
  .log-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .log-menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    text-align: left;
    cursor: default;
  }
  .log-menu-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .log-menu-item:disabled {
    opacity: 0.45;
  }
  .log-more-wrap {
    margin-left: auto;
  }
  .log-menu-danger {
    color: var(--danger);
  }
  .log-menu-danger:hover:not(:disabled) {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .log-problems-fold {
    border-top: 0.5px solid var(--line-2);
  }
  .log-problems-fold > summary {
    list-style: none;
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    font-size: var(--fs-label);
    color: var(--warn);
  }
  .log-problems-fold > summary::-webkit-details-marker {
    display: none;
  }
  .log-problems-fold[open] .more-chev {
    transform: rotate(180deg);
  }
  .log-warn {
    align-items: center;
    border-radius: 0;
    border-top: 0.5px solid var(--line-2);
    padding: var(--sp-2) var(--sp-4);
    font-size: var(--fs-label);
  }
  .log-problems,
  .log-raw {
    margin: 0;
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 1.55;
    color: var(--ink-2);
    /* 日志按原行显示，长行横向滚动，绝不把 `-> 200` 拆成两行。 */
    white-space: pre;
    word-break: normal;
    max-height: 120px;
    overflow: auto;
    user-select: text;
  }
  .log-raw {
    max-height: 200px;
    background: var(--canvas);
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
