<script lang="ts">
  /**
   * 导出页「导出字幕」左舞台（Stage 4C）。
   *
   * 2026-12-16：切到「导出字幕」页签时，左区不再保留视频监看 / 编码规格 /
   * 入出点波形（那些只属于成片导出），而是换成字幕预览：
   *   - 顶部：格式 · 字幕轨 · 条数 · 约体积 的单行摘要 + 回到核对台；
   *   - ASS 时多一条深底「样式效果」样张（读 `exporter.style` 的填色/描边/字号）；
   *   - 主体：按当前字幕轨列出逐条时间码与原文 / 译文；
   *   - 底部：范围与时间轴坐标一行。
   *
   * 纯展示组件：只读 store 与 props，不写任何导出状态。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app, exporter, setView } from '../../lib/store.svelte';
  import { exportSubtitle } from '../../lib/exportSubtitle.svelte';
  import { formatRange } from '../../lib/clipRange';
  import { tcShort } from '../../lib/time';
  import type { ClipScope } from '../../lib/clipRange';

  let {
    scoped = false,
    clip = { start: 0, end: 0, label: '' } as ClipScope,
    scopeCount = 0,
  }: {
    scoped?: boolean;
    clip?: ClipScope;
    scopeCount?: number;
  } = $props();

  const TRACK_LABEL: Record<string, string> = {
    source: '原文',
    target: '译文',
    both: '双语',
  };

  const trackLabel = $derived(TRACK_LABEL[exportSubtitle.track] ?? exportSubtitle.track);
  const lang = $derived(exportSubtitle.lang || app.trackLang);
  const translationTexts = $derived(app.translations[lang]?.texts ?? []);
  const showSource = $derived(exportSubtitle.track !== 'target');
  const showTarget = $derived(exportSubtitle.track !== 'source');

  const rows = $derived.by(() => {
    const out: {
      key: string;
      no: number;
      start: number;
      end: number;
      source: string;
      target: string;
    }[] = [];
    const rebase = scoped && !exportSubtitle.keepAbsolute;
    app.cues.forEach((cue, idx) => {
      if (scoped && !(cue.end > clip.start && cue.start < clip.end)) return;
      out.push({
        key: `${idx}-${cue.start}-${cue.end}`,
        no: out.length + 1,
        start: rebase ? Math.max(0, cue.start - clip.start) : cue.start,
        end: rebase ? Math.max(0, cue.end - clip.start) : cue.end,
        source: cue.text,
        target: translationTexts[idx] ?? '',
      });
    });
    return out;
  });

  const count = $derived(scoped ? scopeCount || rows.length : app.cues.length);

  /** 粗略体积估算：按当前格式拼出正文再量 UTF-8 字节数（只做量级提示，不冒充精确值）。 */
  const approxBytes = $derived.by(() => {
    const pad = (n: number, w = 2) => String(n).padStart(w, '0');
    const stamp = (sec: number, sep: ',' | '.') => {
      const ms = Math.max(0, Math.round(sec * 1000));
      const h = Math.floor(ms / 3600000);
      const m = Math.floor((ms % 3600000) / 60000);
      const s = Math.floor((ms % 60000) / 1000);
      const milli = ms % 1000;
      return `${pad(h)}:${pad(m)}:${pad(s)}${sep}${pad(milli, 3)}`;
    };
    const linesOf = (row: (typeof rows)[number]) => {
      const out: string[] = [];
      if (showSource && row.source) out.push(row.source);
      if (showTarget) out.push(row.target || '');
      return out;
    };
    const format = exportSubtitle.format;
    let text = '';
    if (format === 'TXT') {
      text = rows.map((row) => linesOf(row).filter(Boolean).join('\n')).join('\n');
    } else if (format === 'VTT') {
      text = 'WEBVTT\n\n' + rows
        .map((row, i) => `${i + 1}\n${stamp(row.start, '.')} --> ${stamp(row.end, '.')}\n${linesOf(row).join('\n')}\n`)
        .join('\n');
    } else if (format === 'ASS') {
      // ASS 事件行含样式前缀与时间码，粗略按每行多 40 字节算。
      text = rows
        .map((row) => `Dialogue: 0,${stamp(row.start, '.')},${stamp(row.end, '.')},Default,,0,0,0,,${linesOf(row).join('\\N')}`)
        .join('\n');
    } else {
      text = rows
        .map((row, i) => `${i + 1}\n${stamp(row.start, ',')} --> ${stamp(row.end, ',')}\n${linesOf(row).join('\n')}\n`)
        .join('\n');
    }
    try {
      return new TextEncoder().encode(text).length;
    } catch {
      return text.length * 3;
    }
  });

  const sizeLabel = $derived.by(() => {
    const bytes = approxBytes;
    if (!bytes) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    return `约 ${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
  });

  const styleSampleText = $derived(rows[0]?.source || '字幕样式预览');
  const styleSizePx = $derived(Math.round(14 * (exporter.style.size || 1)));
  const weightMap: Record<string, number> = { regular: 400, medium: 500, bold: 700 };
</script>

<section class="subtitle-stage" aria-label="字幕预览">
  <header class="sp-head">
    <div class="sp-head-main">
      <span class="sp-title">字幕预览</span>
      <span class="sp-summary mono" title="按右侧设置实时估算">
        {exportSubtitle.format} · {trackLabel} · {count} 条 · {sizeLabel}
      </span>
    </div>
    <MacButton variant="ghost" size="sm" onclick={() => setView('review')} title="回到核对台继续编辑字幕">
      <Icon name="listcheck" size={12} />回到核对台
    </MacButton>
  </header>

  {#if exportSubtitle.format === 'ASS'}
    <div class="ass-sample" aria-label="ASS 样式效果">
      <span class="ass-tag">样式效果</span>
      <span
        class="ass-line"
        style:color={exporter.style.fill}
        style:-webkit-text-stroke={`0.8px ${exporter.style.outline_color}`}
        style:paint-order="stroke fill"
        style:font-size={`${styleSizePx}px`}
        style:font-weight={weightMap[exporter.style.weight] ?? 500}
        style:text-shadow={exporter.style.shadow ? `0 2px 4px ${exporter.style.outline_color}` : 'none'}
      >{styleSampleText}</span>
    </div>
  {/if}

  <div class="sp-list" role="list" aria-label="字幕条目">
    {#if !rows.length}
      <div class="sp-empty">
        <span>还没有可导出的字幕</span>
        <span class="sp-empty-sub">先在转写页生成主稿，或导入一份字幕文件。</span>
      </div>
    {:else}
      {#each rows as row (row.key)}
        <div class="sp-row" role="listitem">
          <span class="sp-no mono" aria-hidden="true">{row.no}</span>
          <span class="sp-time mono">{tcShort(row.start)} → {tcShort(row.end)}</span>
          <div class="sp-text">
            {#if showSource}
              <p class="sp-src">{row.source}</p>
            {/if}
            {#if showTarget}
              <p class="sp-tgt" class:missing={!row.target}>{row.target || '（此条未翻译）'}</p>
            {/if}
          </div>
        </div>
      {/each}
    {/if}
  </div>

  <footer class="sp-foot">
    <span class="sp-foot-item">
      <Icon name="range" size={11} />
      {scoped ? `范围 ${formatRange(clip)}` : '全片'}
    </span>
    <span class="sp-foot-dot" aria-hidden="true">·</span>
    <span class="sp-foot-item">
      {exportSubtitle.keepAbsolute ? '时间轴保持原片' : scoped ? '时间轴归零' : '原片时间轴'}
    </span>
    {#if exportSubtitle.format === 'ASS'}
      <span class="sp-foot-dot" aria-hidden="true">·</span>
      <span class="sp-foot-item">样式随 ASS 一起写入</span>
    {/if}
  </footer>
</section>

<style>
  .subtitle-stage {
    flex: 1 1 auto;
    min-height: 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .sp-head {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
  }
  .sp-head-main {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    min-width: 0;
    flex-wrap: wrap;
  }
  .sp-title {
    font-size: var(--fs-body);
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
  }
  .sp-summary {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ass-sample {
    flex: 0 0 auto;
    margin: var(--sp-3) var(--sp-4) 0;
    padding: var(--sp-3) var(--sp-4);
    border-radius: var(--rad-control);
    background: var(--stage-room);
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
    overflow: hidden;
  }
  .ass-tag {
    align-self: flex-start;
    font-size: 11px;
    color: var(--hud-ink-2);
    opacity: 0.85;
  }
  .ass-line {
    max-width: 100%;
    text-align: center;
    line-height: 1.35;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .sp-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-2) 0;
  }
  .sp-row {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    padding: 7px var(--sp-4);
  }
  .sp-row + .sp-row {
    border-top: 0.5px solid var(--line-2);
  }
  .sp-no {
    flex: 0 0 24px;
    text-align: right;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .sp-time {
    flex: 0 0 auto;
    min-width: 128px;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .sp-text {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sp-src {
    margin: 0;
    font-size: 13px;
    line-height: 19px;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .sp-tgt {
    margin: 0;
    font-size: 12.5px;
    line-height: 18px;
    color: var(--ink-2);
    overflow-wrap: anywhere;
  }
  .sp-tgt.missing {
    color: var(--ink-3);
    font-style: italic;
  }
  .sp-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-1);
    padding: 48px var(--sp-4);
    color: var(--ink-2);
    font-size: 13px;
  }
  .sp-empty-sub {
    font-size: 12px;
    color: var(--ink-3);
  }
  .sp-foot {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
  }
  .sp-foot-item {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .sp-foot-dot {
    color: var(--ink-3);
  }
</style>
