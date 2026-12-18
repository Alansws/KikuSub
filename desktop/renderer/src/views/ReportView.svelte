<script lang="ts">
  import Icon from '../components/Icon.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../components/ui';
  import { formatDisplayPath } from '../lib/formatPath';
  import { openSettings } from '../lib/settings/nav.svelte';
  import {
    app,
    exportCues,
    focusRange,
    loadReport,
    setView,
    toast,
    toggleQaPanel,
  } from '../lib/store.svelte';

  $effect(() => {
    if (app.view === 'report' && !app.report) loadReport({ silent: true });
  });

  const report = $derived(app.report);
  /** 最近一次转写失败时，即使磁盘上还有旧报告，任务报告也只讲这次失败。 */
  const failedJob = $derived(
    app.job && app.job.kind === 'transcribe' && app.job.status === 'error' ? app.job : null,
  );
  const q = $derived(report?.quality);
  const reviewSource = $derived(app.reviewSource);
  const sourceMismatch = $derived.by(() => {
    if (!reviewSource) return false;
    if (reviewSource.kind === 'import' || reviewSource.kind === 'draft') return true;
    if (
      reviewSource.kind === 'transcription' &&
      reviewSource.job_id &&
      report?.job_id
    ) {
      return reviewSource.job_id !== report.job_id;
    }
    return false;
  });
  const mismatchNote = $derived(
    reviewSource?.kind === 'import' || reviewSource?.kind === 'draft'
      ? '当前核对台用的是导入的字幕，这份报告只属于上一次转写。'
      : '当前核对台来自另一次转写，这份报告不是它的结果。',
  );

  let lastExport = $state('');

  const exportDir = $derived(
    app.job?.result?.export_dir || app.config?.export_dir || app.config?.output_dir || '',
  );
  const savedPath = $derived(app.lastSavedPath || '');

  async function copyRaw() {
    if (!report) return;
    try {
      if (window.kikusub.writeClipboard) await window.kikusub.writeClipboard(report.raw_text);
      else await navigator.clipboard.writeText(report.raw_text);
      toast('任务详报已复制到剪贴板');
    } catch (err) {
      toast(`复制失败：${(err as Error).message}`, 'error');
    }
  }

  async function exportAs(fmt: 'SRT' | 'VTT' | 'TXT') {
    const res = await exportCues(fmt);
    if (res) lastExport = res.path;
  }

  function reveal() {
    if (lastExport) window.kikusub.revealInFinder(lastExport);
  }

  function goToItem(item: any) {
    const start = Number(item.start ?? 0);
    const end = Number(item.end ?? start + 0.5);
    setView('review');
    focusRange(start, end);
  }

  const sectionCount = $derived(
    (report?.sections ?? []).reduce((n, s) => n + (s.items?.length ?? 0), 0),
  );

  function plain(text: string | undefined | null): string {
    return String(text ?? '')
      .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]/gu, '')
      .replace(/\s{2,}/g, ' ')
      .trim();
  }

  function openExportFolder() {
    if (!exportDir) {
      toast('还没有可用的导出文件夹，请先到设置里选择', 'warn');
      return;
    }
    void window.kikusub.openPath(exportDir);
  }
</script>

<div class="report-wrap">
  <div class="report-col">
    {#if failedJob}
      <PageHeader
        title="转写任务报告"
        subtitle={`${app.media?.name ?? ''} · 本次任务未完成`}
      >
        <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
          回到转写页
        </MacButton>
      </PageHeader>
      <div class="banner">
        <Icon name="warn" size={12} />
        <span>转写引擎异常中断。技术详情只留在报告与日志里，方便排查或反馈时复制。</span>
      </div>
      <InsetGroup title="失败详情" description="完整日志可在「环境与诊断」查看">
        <div class="failure-body">
          <pre class="failure-code" data-report-error>{failedJob.error || '未记录错误信息'}</pre>
          <div class="failure-actions">
            <MacButton variant="secondary" size="sm" onclick={() => openSettings('env')}>
              <Icon name="doc" size={11} />查看日志
            </MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
              <Icon name="refresh" size={11} />回到转写页重试
            </MacButton>
          </div>
        </div>
      </InsetGroup>
    {:else if !report}
      <div class="report-empty">
        <span class="empty-ico"><Icon name="report" size={22} /></span>
        <div class="empty-title">还没有任务报告</div>
        <p class="hint">
          跑一次整片转写后，这里会显示任务概览、生效参数、质检清单与逐条明细。
        </p>
        {#if app.cues.length}
          <div class="empty-export">
            <p class="hint">
              当前核对台已有 <b>{app.cues.length}</b> 条字幕，可直接导出或返回核对。
            </p>
            <div class="export-row">
              <MacButton variant="secondary" size="sm" onclick={() => exportAs('SRT')}>导出 SRT</MacButton>
              <MacButton variant="secondary" size="sm" onclick={() => exportAs('VTT')}>导出 VTT</MacButton>
              <MacButton variant="secondary" size="sm" onclick={() => exportAs('TXT')}>导出 TXT</MacButton>
              <MacButton variant="primary" size="sm" onclick={() => setView('review')}>回到核对台</MacButton>
            </div>
            {#if lastExport}
              <span class="path" title={lastExport}>{formatDisplayPath(lastExport)}</span>
            {/if}
          </div>
        {/if}
      </div>
    {:else}
      <PageHeader
        title="转录任务详报"
        subtitle={`${app.cues.length} 条 · ${app.media?.name ?? ''} · ${sectionCount} 条明细`}
      >
        <MacButton variant="secondary" size="sm" onclick={copyRaw} title="复制纯文本报告">
          <Icon name="copy" size={11} />复制全文
        </MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          icon
          onclick={() => loadReport()}
          title="重新拉取报告"
          ariaLabel="重新拉取报告"
        >
          <Icon name="refresh" size={12} />
        </MacButton>
      </PageHeader>

      {#if sourceMismatch}
        <div class="banner">
          <Icon name="warn" size={12} />
          <span>{mismatchNote}</span>
        </div>
      {/if}

      {#if typeof report.interrupted === 'boolean'
        ? report.interrupted
        : report.overview.find((r) => r.label === '完成状态')?.value?.includes('打断') ||
          report.raw_text.includes('转录已中途打断')}
        <div class="banner">
          <Icon name="warn" size={12} />
          <span>本次转写被中途打断，报告只统计已保存的字幕。</span>
        </div>
      {/if}

      <InsetGroup title="任务概览">
        {#each report.overview as row (row.label)}
          <InsetRow label={row.label} compact>
            <span class="v" class:mono={/路径|文件名|耗时|时间/.test(row.label)}>
              {plain(row.value)}
            </span>
          </InsetRow>
        {/each}
      </InsetGroup>

      <InsetGroup title="质检速览" description={plain(q?.headline)}>
        {#snippet headerAction()}
          <MacButton variant="secondary" size="sm" onclick={() => toggleQaPanel(true)}>
            去逐项核对
          </MacButton>
        {/snippet}
        <div class="chips-wrap">
          <span class="chip" class:ok={(q?.coverage ?? 0) === 0} class:warn={(q?.coverage ?? 0) > 0}>
            漏检（未覆盖） <b>{q?.coverage ?? 0}</b>
          </span>
          <span
            class="chip"
            class:ok={(q?.low_confidence ?? 0) === 0}
            class:soft={(q?.low_confidence ?? 0) > 0}
          >
            低置信 <b>{q?.low_confidence ?? 0}</b>
          </span>
          {#if !q?.qwen_limited}
            <span class="chip muted">
              切片内：空 {q?.missed ?? 0} / 删 {q?.dropped ?? 0} / 短 {q?.suspect ?? 0}
            </span>
          {:else}
            <span class="chip muted">该引擎只覆盖切片内空结果</span>
          {/if}
          <span class="chip" class:muted={q?.degraded === 0}>
            降级对齐 <b>{q?.degraded ?? 0}</b>
          </span>
          {#if q?.hidden_missed}
            <span class="chip muted">另有 {q.hidden_missed} 处近静音段未列入</span>
          {/if}
        </div>
      </InsetGroup>

      <InsetGroup title="质检与对齐明细" description="展开看逐条，点时间码回核对台">
        {#each report.sections as s (s.id)}
          <details class="report-sec" open={s.id === 'missed' || (s.items?.length ?? 0) > 0}>
            <summary>
              <span class="st">{s.title}</span>
              <span class="sh" class:muted={s.disabled}>{plain(s.headline)}</span>
              {#if s.items?.length}
                <span class="sn">{s.items.length}</span>
              {/if}
              {#if s.truncated}
                <span class="sn muted">另有 {s.truncated} 条</span>
              {/if}
            </summary>

            {#if s.note}
              <div class="note">{plain(s.note)}</div>
            {/if}
            {#if s.hidden_text}
              <div class="note muted">{plain(s.hidden_text)}</div>
            {/if}

            {#if s.items?.length}
              <div class="items">
                {#each s.items as item, i (i)}
                  <div class="item">
                    <button
                      class="time-link"
                      onclick={() => goToItem(item)}
                      title="跳到核对台并聚焦这一段"
                    >
                      {item.time_text ?? `${Number(item.start ?? 0).toFixed(2)}s`}
                    </button>
                    {#if item.rule_text}
                      <span class="tag">{item.rule_text}</span>
                    {:else if item.reason_text}
                      <span class="tag">{item.reason_text}</span>
                    {/if}
                    {#if item.dur}
                      <span class="dur">{Number(item.dur).toFixed(2)}s</span>
                    {/if}
                    {#if item.chars}
                      <span class="dur">{item.chars} 字</span>
                    {/if}
                    {#if item.text}
                      <span class="it-text">{item.text}</span>
                    {/if}
                    {#if item.peak !== null && item.peak !== undefined}
                      <span class="peak">峰值 {Number(item.peak).toFixed(2)}</span>
                    {/if}
                  </div>
                {/each}
              </div>
            {:else if s.empty_text && plain(s.empty_text) !== plain(s.headline)}
              <div class="note muted">{plain(s.empty_text)}</div>
            {/if}
          </details>
        {/each}
      </InsetGroup>

      <InsetGroup title="执行生效参数">
        <details class="report-sec">
          <summary>
            <span class="st">参数快照</span>
            <span class="sh muted">{report.params.length} 项</span>
          </summary>
          <div class="params-list">
            {#each report.params as row (row.label)}
              <InsetRow label={row.label} compact>
                <span class="v mono">{row.value}</span>
              </InsetRow>
            {/each}
          </div>
        </details>
      </InsetGroup>

      <InsetGroup
        title="保存与导出"
        description="转写完成即自动写入导出文件夹；这里的按钮导出核对台当前时间轴"
      >
        <div class="export-card-body">
          {#if savedPath}
            <div class="saved-line">
              <span class="saved-ok"><Icon name="check" size={11} />本次转写已自动保存</span>
              <span class="path" title={savedPath}>{formatDisplayPath(savedPath)}</span>
              <MacButton
                variant="ghost"
                size="sm"
                onclick={() => window.kikusub.revealInFinder(savedPath)}
              >
                在访达中显示
              </MacButton>
            </div>
          {/if}
          <div class="export-row">
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('SRT')}>导出 SRT</MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('VTT')}>导出 VTT</MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('TXT')}>导出 TXT</MacButton>
            <!-- 2026-12（R1 分层）：导出三档是**本页动作**（secondary），
                 打开目录 / 在访达是**跳转**（link），两层不再同档并排。 -->
            <span class="export-row-gap"></span>
            <MacButton variant="link" size="sm" onclick={openExportFolder} title={exportDir}>
              <Icon name="folder" size={11} />打开导出文件夹
            </MacButton>
            {#if lastExport}
              <MacButton variant="link" size="sm" onclick={reveal}>
                <Icon name="folder" size={11} />在访达中显示
              </MacButton>
              <span class="path" title={lastExport}>{formatDisplayPath(lastExport)}</span>
            {/if}
          </div>
        </div>
      </InsetGroup>
    {/if}
  </div>
</div>

<style>
  .report-wrap {
    padding: var(--sp-6) var(--sp-8) var(--sp-10);
    overflow-y: auto;
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 820px);
    justify-content: center;
    align-content: start;
    background: var(--canvas);
  }
  .report-col {
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
    min-width: 0;
  }
  .report-col :global(.page-head) {
    margin-bottom: 0;
  }

  .report-empty {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    padding: var(--sp-10) var(--sp-6);
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
    text-align: center;
  }
  .empty-ico {
    width: 44px;
    height: 44px;
    border-radius: var(--rad-card);
    background: var(--fill);
    color: var(--ink-2);
    display: grid;
    place-items: center;
    margin-bottom: var(--sp-1);
  }
  .empty-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .hint {
    margin: 0;
    color: var(--ink-3);
    font-size: 12px;
    line-height: 1.55;
  }

  .empty-export {
    margin-top: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    background: var(--canvas);
    border: 1px solid var(--line-2);
    border-radius: var(--rad-seg);
    max-width: 520px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
  }

  .banner {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
    color: var(--warn);
    background: var(--warn-soft);
    border-radius: var(--rad-card);
    padding: var(--sp-2) var(--sp-4);
  }

  .v {
    font-size: var(--fs-ui);
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 480px;
  }
  .v.mono {
    font-family: var(--font-mono);
    font-size: 12px;
  }

  .chips-wrap {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    padding: var(--sp-3) var(--sp-4);
  }
  .chip {
    display: inline-flex;
    align-items: baseline;
    gap: 5px;
    font-size: 12px;
    color: var(--ink-2);
    background: var(--fill);
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-pill);
    padding: var(--sp-1) var(--sp-3);
    font-variant-numeric: tabular-nums;
  }
  .chip b {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .chip.ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .chip.ok b {
    color: var(--success);
  }
  .chip.warn {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .chip.warn b {
    color: var(--danger);
  }
  .chip.soft {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .chip.soft b {
    color: var(--warn);
  }
  .chip.muted {
    background: var(--fill);
    border: 0.5px solid var(--line-2);
    color: var(--ink-3);
  }

  .report-sec {
    position: relative;
  }
  .report-sec + .report-sec::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  summary {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    padding: 10px var(--sp-4);
    font-size: 12.5px;
    cursor: default;
    list-style: none;
  }
  summary::-webkit-details-marker {
    display: none;
  }
  summary:hover {
    background: var(--row-hover);
  }
  .st {
    width: 112px;
    flex: 0 0 112px;
    font-weight: 500;
    color: var(--ink);
  }
  .sh {
    flex: 1;
    min-width: 0;
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sh.muted,
  .muted {
    color: var(--ink-3);
  }
  .sn {
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    flex: 0 0 auto;
  }

  .note {
    font-size: 12px;
    color: var(--ink-2);
    padding: 0 var(--sp-4) var(--sp-2);
    line-height: 1.5;
  }
  .items {
    padding: 0 var(--sp-4) var(--sp-3);
  }
  .item {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    padding: var(--sp-1) 0;
    border-top: 0.5px solid var(--line-2);
    font-size: 12px;
    min-width: 0;
  }
  .time-link {
    appearance: none;
    border: 0;
    background: transparent;
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--accent-text);
    padding: 0;
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
  }
  .time-link:hover {
    text-decoration: underline;
  }
  .tag {
    font-size: 11px;
    color: var(--ink-2);
    background: var(--fill);
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-xs);
    padding: 0 5px;
    flex: 0 0 auto;
  }
  .dur,
  .peak {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    flex: 0 0 auto;
  }
  .it-text {
    flex: 1;
    min-width: 0;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .params-list {
    border-top: 0.5px solid var(--line-2);
  }

  .export-card-body {
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .saved-line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    font-size: 12px;
    color: var(--ink-3);
  }
  .saved-ok {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
    color: var(--success);
    font-weight: 500;
  }
  .saved-line .path {
    flex: 1;
    min-width: 0;
  }

  .export-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  /* 动作组（导出三档）与跳转组（打开目录 / 在访达）之间的弹性留白。 */
  .export-row-gap {
    flex: 1 1 auto;
    min-width: var(--sp-2);
  }
  /* 2026-12（R6）：普通页面的输出目录走 sans + `~` 缩写，
     完整路径留在 title 里。`--font-mono` 只留给时间码 / 数值列 / 快捷键。 */
  .path {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 420px;
  }
  .failure-body {
    padding: var(--sp-3) var(--sp-4);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .failure-code {
    margin: 0;
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 1px solid var(--line-2);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 1.55;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-word;
    user-select: text;
    max-height: 260px;
    overflow: auto;
  }
  .failure-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
</style>
