<script lang="ts">
  import { untrack } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import { EmptyState, InsetGroup, InsetRow, MacButton } from '../components/ui';
  import { api } from '../lib/api';
  import { formatDisplayPath } from '../lib/formatPath';
  import type { ReportIssueGroup, ReportIssueItem } from '../lib/opsApi';
  import {
    cpsHealthLabel,
    formatPercent,
    formatRtfSpeed,
    readinessTone,
  } from '../lib/reportHelpers';
  import { openQaPanel } from '../lib/qaView.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import {
    app,
    exportCues,
    focusRange,
    qa,
    refreshCues,
    setView,
    toast,
    toggleQaPanel,
  } from '../lib/store.svelte';

  let refreshSeq = 0;
  let loading = $state(false);
  let aligning = $state(false);
  let lastExport = $state('');

  async function refreshNow(silent = true) {
    const seq = ++refreshSeq;
    loading = true;
    try {
      const data = await api.getReport();
      if (seq === refreshSeq) app.report = data;
    } catch (err) {
      if (!silent && seq === refreshSeq) toast((err as Error).message, 'warn');
    } finally {
      if (seq === refreshSeq) loading = false;
    }
  }

  $effect(() => {
    const active = app.view === 'report';
    const sig = `${app.media?.id ?? ''}:${app.cuesRevision}:${app.translationsRevision}:${qa.payload?.revision ?? ''}`;
    if (active) untrack(() => void refreshNow(true));
    void sig;
  });

  const report = $derived(app.report);
  const failedJob = $derived(
    app.job &&
      (app.job.kind === 'transcribe' || app.job.kind === 'dual') &&
      app.job.status === 'error'
      ? app.job
      : null,
  );

  const readiness = $derived(report?.readiness);
  const metrics = $derived(report?.metrics);
  const blockers = $derived(report?.blockers ?? []);
  const advisories = $derived(report?.advisories ?? []);
  const lastRun = $derived(report?.last_run ?? null);
  const diagParams = $derived(report?.diagnostics?.params ?? report?.params ?? []);

  const toneInfo = $derived(readinessTone(readiness?.status));
  const isEmpty = $derived(!report || readiness?.status === 'empty' || (metrics?.cue_count ?? 0) === 0);

  const hasTimelineErrors = $derived(blockers.some((g) => g.id === 'timeline_errors'));
  const hasGlossaryMissing = $derived(blockers.some((g) => g.id === 'glossary_missing'));
  const hasTranslationGaps = $derived(blockers.some((g) => g.id === 'translation_gaps'));

  const exportDir = $derived(
    app.job?.result?.export_dir || app.config?.export_dir || app.config?.output_dir || '',
  );
  const savedPath = $derived(app.lastSavedPath || lastRun?.out_path || '');

  function formatFinishedAt(ts: number | undefined): string {
    if (!ts || !Number.isFinite(ts)) return '—';
    try {
      return new Date(ts * 1000).toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return '—';
    }
  }

  async function runTimelineAlign() {
    if (aligning) return;
    aligning = true;
    try {
      const res = await api.alignTimeline({ preset: 'dlsite' });
      await refreshCues();
      await refreshNow(true);
      const fixed = (res.fixed_overlaps ?? 0) + (res.fixed_gaps ?? 0);
      const skipMsg = res.skipped > 0 ? `（另有 ${res.skipped} 处需手动调整）` : '';
      toast(`时间轴已对齐：修复 ${fixed} 处${skipMsg}`, 'info');
    } catch (err) {
      toast(`时间轴对齐失败：${(err as Error).message}`, 'error');
    } finally {
      aligning = false;
    }
  }

  async function copyRaw() {
    if (!report?.raw_text) return;
    try {
      if (window.kikusub.writeClipboard) await window.kikusub.writeClipboard(report.raw_text);
      else await navigator.clipboard.writeText(report.raw_text);
      toast('工程体检报告已复制到剪贴板');
    } catch (err) {
      toast(`复制失败：${(err as Error).message}`, 'error');
    }
  }

  async function exportAs(fmt: 'SRT' | 'VTT' | 'TXT') {
    const res = await exportCues(fmt);
    if (res) lastExport = res.path;
  }

  function reveal() {
    const target = lastExport || savedPath;
    if (target) window.kikusub.revealInFinder(target);
  }

  function openExportFolder() {
    if (!exportDir) {
      toast('还没有可用的导出文件夹，请先到设置里选择', 'warn');
      return;
    }
    void window.kikusub.openPath(exportDir);
  }

  function handleGroupAction(group: ReportIssueGroup) {
    if (group.id === 'garble_errors') {
      openQaPanel('timeline');
    } else if (group.action === 'align_timeline') {
      void runTimelineAlign();
    } else if (group.action === 'glossary') {
      setView('glossary');
    } else if (group.action === 'translate') {
      setView('translate');
    } else if (group.action === 'dual') {
      setView('dual');
    } else if (group.action === 'qa') {
      setView('review');
      toggleQaPanel(true);
    } else {
      setView('review');
    }
  }

  function handleItemClick(group: ReportIssueGroup, item: ReportIssueItem) {
    if (group.id === 'glossary_missing') {
      setView('glossary');
      return;
    }
    const start = Number(item.start ?? 0);
    const end = Number(item.end ?? start + 0.5);
    setView('review');
    focusRange(start, end);
  }
</script>

<div class="report-wrap">
  <div class="report-col">
    {#if failedJob}
      <PageHeader
        title="工程体检与转写报告"
        subtitle={`${app.media?.name ?? ''} · 本次任务未完成`}
      >
        <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
          <Icon name="chevron-left" size={12} />返回
        </MacButton>
        <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
          回到转写页
        </MacButton>
      </PageHeader>
      <div class="status-banner danger">
        <Icon name="warn" size={13} />
        <span>转写引擎异常中断。技术详情只留在报告与日志里，方便排查或反馈时复制。</span>
      </div>
      <InsetGroup title="失败详情" description="完整日志可在「环境与诊断」查看">
        <div class="failure-body">
          <pre class="failure-code" data-report-error>{failedJob.error || '未记录错误信息'}</pre>
          <div class="failure-actions">
            <MacButton variant="secondary" size="sm" onclick={() => openSettings('env')}>
              <Icon name="doc" size={11} />查看日志
            </MacButton>
            <MacButton variant="primary" size="sm" onclick={() => setView('transcribe')}>
              <Icon name="refresh" size={11} />回到转写页重试
            </MacButton>
          </div>
        </div>
      </InsetGroup>
    {:else if isEmpty}
      <div class="empty-stage">
        <EmptyState
          icon="report"
          title={loading ? '正在读取工程体检…' : '当前还没有字幕'}
          text={readiness?.headline || '完成一次转写或导入字幕后，这里会实时显示交付就绪度与问题清单。'}
        >
          {#snippet actions()}
            <MacButton variant="secondary" size="sm" onclick={() => setView('review')}>
              去核对台导入
            </MacButton>
            <MacButton variant="primary" size="sm" onclick={() => setView('transcribe')}>
              开始转写
            </MacButton>
          {/snippet}
        </EmptyState>
      </div>
    {:else if report && readiness && metrics}
      <PageHeader
        title="工程体检与转写报告"
        subtitle={report.media_name || app.media?.name || '当前工程'}
      >
        <MacButton variant="secondary" size="sm" onclick={() => setView('transcribe')}>
          <Icon name="chevron-left" size={12} />返回
        </MacButton>
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => void refreshNow(false)}
          disabled={loading}
        >
          <Icon name="refresh" size={11} />{loading ? '刷新中…' : '重新体检'}
        </MacButton>
        <MacButton variant="secondary" size="sm" onclick={copyRaw}>
          <Icon name="copy" size={11} />复制全文
        </MacButton>
      </PageHeader>

      <!-- 1. 交付就绪度状态卡 -->
      <div class="readiness-card tone-{toneInfo.tone}">
        <div class="readiness-main">
          <span class="readiness-ico"><Icon name={toneInfo.icon} size={16} /></span>
          <div class="readiness-copy">
            <div class="readiness-headline">{readiness.headline}</div>
            <div class="readiness-meta">
              <span class="badge tone-{toneInfo.tone}">{toneInfo.label}</span>
              <span>硬阻断 <b>{readiness.blocker_count}</b> 项</span>
              <span>建议复核 <b>{readiness.advisory_count}</b> 项</span>
              {#if readiness.source_only}
                <span class="muted">纯原文模式（未启用译文门禁）</span>
              {/if}
            </div>
          </div>
        </div>
        <div class="readiness-actions">
          <MacButton variant="secondary" size="sm" onclick={() => toggleQaPanel(true)}>
            打开质检面板
          </MacButton>
          {#if hasTimelineErrors}
            <MacButton
              variant="primary"
              size="sm"
              onclick={runTimelineAlign}
              disabled={aligning}
            >
              {aligning ? '对齐中…' : '一键时间轴对齐'}
            </MacButton>
          {:else if hasGlossaryMissing}
            <MacButton variant="primary" size="sm" onclick={() => setView('glossary')}>
              去术语表补译名
            </MacButton>
          {:else if hasTranslationGaps}
            <MacButton variant="primary" size="sm" onclick={() => setView('translate')}>
              去翻译页补全
            </MacButton>
          {:else}
            <MacButton variant="primary" size="sm" onclick={() => setView('review')}>
              回到核对台
            </MacButton>
          {/if}
        </div>
      </div>

      <!-- 2. 字幕与双语实况 KPI -->
      <InsetGroup title="字幕与双语实况">
        <div class="kpi-grid">
          <div class="kpi-cell">
            <div class="kpi-label">字幕总条数</div>
            <div class="kpi-val">{metrics.cue_count} <span class="kpi-unit">条</span></div>
            <div class="kpi-sub">{metrics.char_count} 字</div>
          </div>
          <div class="kpi-cell">
            <div class="kpi-label">语音覆盖率</div>
            <div class="kpi-val">{formatPercent(metrics.coverage_ratio)}</div>
            <div class="kpi-sub">
              {metrics.speech_duration_s.toFixed(1)}s / {metrics.media_duration_s > 0 ? `${metrics.media_duration_s.toFixed(1)}s` : '—'}
            </div>
          </div>
          <div class="kpi-cell">
            <div class="kpi-label">平均语速</div>
            <div class="kpi-val">
              {metrics.avg_cps > 0 ? metrics.avg_cps.toFixed(1) : '—'}
              {#if metrics.avg_cps > 0}<span class="kpi-unit">字/秒</span>{/if}
            </div>
            <div class="kpi-sub">
              {cpsHealthLabel(metrics.avg_cps)} · 峰值 {metrics.max_cps > 0 ? metrics.max_cps.toFixed(1) : '—'}
            </div>
          </div>
          <div class="kpi-cell">
            <div class="kpi-label">双语译文</div>
            {#if metrics.translation.exists}
              <div class="kpi-val">
                {metrics.translation.translated}/{metrics.cue_count}
              </div>
              <div class="kpi-sub">
                {metrics.translation.lang || 'zh-Hans'} · 漏翻 {metrics.translation.missing} · 过期 {metrics.translation.stale}
              </div>
            {:else}
              <div class="kpi-val muted">尚未翻译</div>
              <div class="kpi-sub">
                <MacButton variant="link" size="sm" onclick={() => setView('translate')}>
                  <span>去翻译页</span>
                  <Icon name="arrow-right" size={11} />
                </MacButton>
              </div>
            {/if}
          </div>
        </div>
        {#if metrics.has_alt_track || metrics.chapter_count > 0}
          <InsetRow label="辅助轨道与结构">
            <span class="row-meta">
              {#if metrics.has_alt_track}B 轨副稿 {metrics.alt_cue_count} 条{/if}
              {#if metrics.has_alt_track && metrics.chapter_count > 0} · {/if}
              {#if metrics.chapter_count > 0}章节 {metrics.chapter_count} 段{/if}
            </span>
          </InsetRow>
        {/if}
      </InsetGroup>

      <!-- 3. 待处理问题清单 -->
      <InsetGroup title="待处理问题清单">
        {#if blockers.length === 0 && advisories.length === 0}
          <div class="all-clear">
            <Icon name="check" size={14} />
            <span>所有硬门禁与复核项均已清零，可直接导出交付。</span>
          </div>
        {/if}

        {#if blockers.length > 0}
          <details class="issue-bucket" open>
            <summary class="bucket-summary">
              <span class="bucket-title danger">硬阻断（需修复后导出）</span>
              <span class="bucket-count">{readiness.blocker_count} 项</span>
            </summary>
            <div class="bucket-body">
              {#each blockers as group (group.id)}
                <div class="issue-group">
                  <div class="group-head">
                    <span class="group-title">{group.title}（{group.count}）</span>
                    <MacButton variant="secondary" size="sm" onclick={() => handleGroupAction(group)}>
                      {#if group.action === 'align_timeline'}
                        一键对齐
                      {:else if group.action === 'glossary'}
                        去术语表
                      {:else if group.action === 'translate'}
                        去翻译页
                      {:else}
                        去核对台
                      {/if}
                    </MacButton>
                  </div>
                  <div class="issue-list">
                    {#each group.items as item (item.id)}
                      <button
                        type="button"
                        class="issue-row"
                        onclick={() => handleItemClick(group, item)}
                      >
                        {#if item.cue_index}
                          <span class="cue-num">#{item.cue_index}</span>
                        {/if}
                        {#if item.time_text}
                          <span class="time-code">{item.time_text}</span>
                        {/if}
                        <span class="issue-tag">{item.tag}</span>
                        <span class="issue-summary">{item.summary}</span>
                      </button>
                    {/each}
                    {#if group.truncated > 0}
                      <div class="truncated-note">另有 {group.truncated} 条未展开</div>
                    {/if}
                  </div>
                </div>
              {/each}
            </div>
          </details>
        {/if}

        {#if advisories.length > 0}
          <details class="issue-bucket">
            <summary class="bucket-summary">
              <span class="bucket-title warn">建议复核</span>
              <span class="bucket-count">{readiness.advisory_count} 项</span>
            </summary>
            <div class="bucket-body">
              {#each advisories as group (group.id)}
                <div class="issue-group">
                  <div class="group-head">
                    <span class="group-title">{group.title}（{group.count}）</span>
                    <MacButton variant="secondary" size="sm" onclick={() => handleGroupAction(group)}>
                      {group.action === 'dual' ? '去双引擎对比' : group.action === 'qa' ? '打开质检' : '去核对台'}
                    </MacButton>
                  </div>
                  <div class="issue-list">
                    {#each group.items as item (item.id)}
                      <button
                        type="button"
                        class="issue-row"
                        onclick={() => handleItemClick(group, item)}
                      >
                        {#if item.cue_index}
                          <span class="cue-num">#{item.cue_index}</span>
                        {/if}
                        {#if item.time_text}
                          <span class="time-code">{item.time_text}</span>
                        {/if}
                        <span class="issue-tag">{item.tag}</span>
                        <span class="issue-summary">{item.summary}</span>
                      </button>
                    {/each}
                    {#if group.truncated > 0}
                      <div class="truncated-note">另有 {group.truncated} 条未展开</div>
                    {/if}
                  </div>
                </div>
              {/each}
            </div>
          </details>
        {/if}
      </InsetGroup>

      <!-- 4. 最近一次转写回执 + 导出与交付 -->
      <InsetGroup title={lastRun ? '最近一次转写回执与导出' : '导出与交付'}>
        {#if lastRun}
          <InsetRow label="识别引擎">
            <span class="row-meta">
              {lastRun.primary_engine_label || lastRun.primary_engine || '—'}
              {#if lastRun.mode === 'dual' && lastRun.secondary_engine_label}
                + {lastRun.secondary_engine_label}
                {#if lastRun.secondary_cancelled}
                  （副引擎已取消）
                {:else if lastRun.secondary_error}
                  （副引擎异常）
                {/if}
              {/if}
            </span>
          </InsetRow>
          <InsetRow label="耗时与倍速">
            <span class="row-meta">{formatRtfSpeed(lastRun.speed_x, lastRun.elapsed_s)}</span>
          </InsetRow>
          {#if lastRun.separate_vocals}
            <InsetRow label="人声分离">
              <span class="row-meta">已开启（{lastRun.separate_mode || 'vad_only'}）</span>
            </InsetRow>
          {/if}
          {#if lastRun.alignment_summary}
            <InsetRow label="时间戳对齐">
              <span class="row-meta">{lastRun.alignment_summary}</span>
            </InsetRow>
          {/if}
          <InsetRow label="完成时间">
            <span class="row-meta">{formatFinishedAt(lastRun.finished_at)}</span>
          </InsetRow>
        {/if}

        <div class="export-card-body">
          {#if savedPath}
            <div class="saved-line">
              <span class="saved-ok"><Icon name="check" size={12} />已自动保存</span>
              <span class="path" title={savedPath}>{formatDisplayPath(savedPath)}</span>
            </div>
          {/if}
          <div class="export-row">
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('SRT')}>导出 SRT</MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('VTT')}>导出 VTT</MacButton>
            <MacButton variant="secondary" size="sm" onclick={() => exportAs('TXT')}>导出 TXT</MacButton>
            <span class="export-row-gap"></span>
            <MacButton variant="secondary" size="sm" onclick={openExportFolder}>打开导出目录</MacButton>
            {#if lastExport || savedPath}
              <MacButton variant="secondary" size="sm" onclick={reveal}>在访达中显示</MacButton>
            {/if}
          </div>
          {#if lastExport}
            <span class="path" title={lastExport}>本次导出：{formatDisplayPath(lastExport)}</span>
          {/if}
        </div>
      </InsetGroup>

      <!-- 最底部默认折叠：技术诊断快照 -->
      {#if diagParams.length > 0}
        <details class="diag-details">
          <summary class="diag-summary">技术诊断快照（参数与引擎细节，共 {diagParams.length} 项）</summary>
          <InsetGroup>
            {#each diagParams as row (row.label)}
              <InsetRow label={row.label}>
                <span class="row-meta">{row.value}</span>
              </InsetRow>
            {/each}
          </InsetGroup>
        </details>
      {/if}
    {/if}
  </div>
</div>

<style>
  .report-wrap {
    height: 100%;
    overflow: auto;
    padding: var(--sp-5) var(--sp-6);
  }
  .report-col {
    max-width: 820px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }
  .empty-stage {
    min-height: 360px;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .status-banner {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    font-size: 12px;
    background: var(--danger-soft);
    color: var(--danger);
  }

  .readiness-card {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-4);
    padding: var(--sp-4);
    border-radius: var(--rad-card);
    background: var(--surface);
    border: 0.5px solid var(--line-2);
    box-shadow: var(--shadow-card);
    flex-wrap: wrap;
  }
  .readiness-card.tone-ok {
    border-color: color-mix(in srgb, var(--success) 35%, transparent);
  }
  .readiness-card.tone-warn {
    border-color: color-mix(in srgb, var(--warn) 35%, transparent);
  }
  .readiness-card.tone-danger {
    border-color: color-mix(in srgb, var(--danger) 40%, transparent);
  }
  .readiness-main {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-3);
    min-width: 0;
    flex: 1 1 320px;
  }
  .readiness-ico {
    width: 28px;
    height: 28px;
    border-radius: var(--rad-pill);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: 0 0 28px;
    background: var(--fill);
    color: var(--ink-2);
  }
  .tone-ok .readiness-ico {
    background: var(--success-soft);
    color: var(--success);
  }
  .tone-warn .readiness-ico {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .tone-danger .readiness-ico {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .readiness-copy {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .readiness-headline {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .readiness-meta {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .badge {
    font-size: var(--fs-label);
    font-weight: 500;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-2);
  }
  .badge.tone-ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .badge.tone-warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .badge.tone-danger {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .readiness-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }

  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
  @media (max-width: 720px) {
    .kpi-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  .kpi-cell {
    padding: var(--sp-3) var(--sp-4);
    border-right: 0.5px solid var(--line-2);
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-cell:last-child {
    border-right: 0;
  }
  .kpi-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .kpi-val {
    font-size: 16px;
    font-weight: 600;
    color: var(--ink);
  }
  .kpi-unit {
    font-size: var(--fs-label);
    font-weight: 400;
    color: var(--ink-3);
  }
  .kpi-sub {
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .link-btn {
    appearance: none;
    border: 0;
    padding: 0;
    background: transparent;
    font-size: var(--fs-label);
    color: var(--accent-text);
    cursor: pointer;
  }
  .link-btn:hover {
    text-decoration: underline;
  }

  .all-clear {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    font-size: 12.5px;
    color: var(--success);
  }

  .issue-bucket + .issue-bucket {
    border-top: 0.5px solid var(--line-2);
  }
  .bucket-summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-3) var(--sp-4);
    font-size: 12.5px;
    font-weight: 500;
    list-style: none;
    cursor: pointer;
  }
  .bucket-summary::-webkit-details-marker {
    display: none;
  }
  .bucket-summary:hover {
    background: var(--row-hover);
  }
  .bucket-title.danger {
    color: var(--danger);
  }
  .bucket-title.warn {
    color: var(--warn);
  }
  .bucket-count {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .bucket-body {
    padding: 0 var(--sp-4) var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .issue-group {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .group-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding-bottom: var(--sp-1);
  }
  .group-title {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink);
  }
  .issue-list {
    display: flex;
    flex-direction: column;
  }
  .issue-row {
    appearance: none;
    border: 0;
    background: transparent;
    width: 100%;
    text-align: left;
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-xs);
    font-size: 12px;
    color: var(--ink);
    cursor: pointer;
  }
  .issue-row:hover {
    background: var(--row-hover);
  }
  .cue-num {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
  }
  .time-code {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--accent-text);
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
  }
  .issue-tag {
    font-size: var(--fs-label);
    color: var(--ink-2);
    background: var(--fill);
    border-radius: var(--rad-xs);
    padding: 0 5px;
    flex: 0 0 auto;
  }
  .issue-summary {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
  }
  .truncated-note {
    padding: var(--sp-1) var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  .row-meta {
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .muted {
    color: var(--ink-3);
  }

  .export-card-body {
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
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
  .export-row-gap {
    flex: 1 1 auto;
    min-width: var(--sp-2);
  }
  .path {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 420px;
  }

  .diag-details {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .diag-summary {
    font-size: var(--fs-label);
    color: var(--ink-3);
    cursor: pointer;
    padding: var(--sp-1) 0;
    list-style: none;
  }
  .diag-summary::-webkit-details-marker {
    display: none;
  }
  .diag-summary:hover {
    color: var(--ink-2);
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
    border: 0.5px solid var(--line-2);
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
