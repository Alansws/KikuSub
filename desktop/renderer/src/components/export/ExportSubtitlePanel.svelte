<script lang="ts">
  /**
   * 「导出字幕」页签（清单 §4.4 第 3 条）。
   *
   * 文件格式 / 字幕轨 / 译文语种 / 时间轴坐标 / 最近导出。
   * `ASS` 时内联挂同一个 `ExportStyleInline`（样式本来就该跟着格式走，
   * 而不是另开一个平级页签）。
   *
   * 「时间轴坐标」直接对接后端已有的 `keep_absolute_timeline`：
   * 配剪辑成片时归零，挂全片播放器校对时保留原片时间。
   */
  import { InsetGroup, InsetRow, MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import ExportStyleInline from './ExportStyleInline.svelte';
  import { app, exportCues, setExportSplitByChapter } from '../../lib/store.svelte';
  import { formatRange } from '../../lib/clipRange';
  import type { ClipScope } from '../../lib/clipRange';
  import { ToggleSwitch } from '../ui';

  let {
    scoped = false,
    clip = { start: 0, end: 0, label: '' } as ClipScope,
    hasTranslations = false,
    translationLangs = [],
    defaultTrack = 'source',
    defaultLang = '',
    splitByChapter = false,
  }: {
    scoped?: boolean;
    clip?: ClipScope;
    hasTranslations?: boolean;
    translationLangs?: string[];
    defaultTrack?: 'source' | 'target' | 'both';
    defaultLang?: string;
    splitByChapter?: boolean;
  } = $props();

  let format = $state<'SRT' | 'ASS' | 'VTT' | 'TXT'>('SRT');
  let track = $state<'source' | 'target' | 'both'>(defaultTrack);
  let lang = $state(defaultLang);
  let keepAbsolute = $state(false);
  let busy = $state(false);
  let lastPath = $state('');

  // 成片字幕轨切换时联动（允许在这里独立微调，但初始值跟随）。
  $effect(() => {
    if (defaultTrack !== track && !busy) track = defaultTrack;
  });
  $effect(() => {
    if (defaultLang && defaultLang !== lang) lang = defaultLang;
  });

  let trackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文', disabled: busy },
    { value: 'target', label: '译文', disabled: !hasTranslations || busy },
    { value: 'both', label: '双语', disabled: !hasTranslations || busy },
  ]);
  let formatOptions: SegmentOption[] = [
    { value: 'SRT', label: 'SRT' },
    { value: 'ASS', label: 'ASS' },
    { value: 'VTT', label: 'VTT' },
    { value: 'TXT', label: 'TXT' },
  ];

  async function run() {
    if (busy || !app.cues.length) return;
    busy = true;
    try {
      const res = await exportCues(format, {
        track,
        lang: track === 'source' ? '' : lang || app.trackLang,
        clipStart: scoped && !keepAbsolute ? clip.start : 0,
        clipEnd: scoped && !keepAbsolute ? clip.end : 0,
        clipLabel: scoped ? clip.label : '',
        keepAbsolute: scoped && keepAbsolute,
        segments: scoped && clip.segments?.length ? clip.segments : undefined,
      });
      if (res) lastPath = res.path;
    } finally {
      busy = false;
    }
  }
</script>

<InsetGroup
  title="独立字幕导出"
  description={format === 'ASS'
    ? 'ASS 保留字体、字号、描边与双语独立主副行样式，IINA / mpv / Aegisub 原生可读。'
    : '双语按官方双语 SRT 写法，同一时间轴下原文与译文各一条，译文缺失不留空行。'}
>
  <InsetRow label="文件格式">
    <SegmentedControl
      size="sm"
      value={format}
      options={formatOptions}
      ariaLabel="字幕格式"
      onchange={(v) => (format = v as 'SRT' | 'ASS' | 'VTT' | 'TXT')}
    />
  </InsetRow>

  <InsetRow label="字幕轨">
    <SegmentedControl
      size="sm"
      value={track}
      options={trackOptions}
      ariaLabel="字幕文件轨道"
      onchange={(v) => (track = v as 'source' | 'target' | 'both')}
    />
  </InsetRow>

  {#if track !== 'source'}
    <InsetRow label="译文语种" nowrap>
      <SelectControl
        selectClass="insp-select"
        bind:value={lang}
        ariaLabel="字幕译文语种"
        title="字幕译文语种"
      >
        {#each translationLangs as item (item)}
          <option value={item}>{item}</option>
        {/each}
      </SelectControl>
    </InsetRow>
  {/if}

  {#if scoped}
    <InsetRow label="时间轴坐标" info="归零 = 直接配剪辑成片；保持原片 = 挂全片播放器逐句校对。">
      <SegmentedControl
        size="sm"
        value={keepAbsolute ? 'absolute' : 'relative'}
        options={[
          { value: 'relative', label: '归零' },
          { value: 'absolute', label: '保持原片' },
        ]}
        ariaLabel="时间轴坐标"
        onchange={(v) => (keepAbsolute = v === 'absolute')}
      />
    </InsetRow>
    <div class="scope-line mono">
      范围 {formatRange(clip)}{clip.segments && clip.segments.length > 1 ? ` · ${clip.segments.length} 段` : ''}
    </div>
    {#if clip.segments && clip.segments.length > 1}
      <InsetRow label="按章拆分">
        <ToggleSwitch
          size="sm"
          checked={splitByChapter}
          ariaLabel="字幕按章拆分"
          title="每章各出一份字幕，时间轴各自归零"
          onclick={() => setExportSplitByChapter(!splitByChapter)}
        />
      </InsetRow>
    {/if}
  {/if}

  {#if lastPath}
    <InsetRow label="最近导出">
      <MacButton
        variant="ghost"
        size="sm"
        class="path-link mono"
        title={lastPath}
        onclick={() => window.kikusub.revealInFinder(lastPath)}
      >
        {lastPath.split('/').pop()}
      </MacButton>
    </InsetRow>
  {/if}
</InsetGroup>

{#if format === 'ASS'}
  <ExportStyleInline scope="ass" showBilingual={track === 'both'} />
{/if}

<div class="sub-actions">
  <MacButton
    variant="primary"
    size="lg"
    class="go-btn"
    onclick={run}
    disabled={!app.cues.length || busy}
  >
    {busy ? '导出中…' : format === 'ASS' ? '导出 ASS 字幕' : `导出 ${format} 字幕`}
  </MacButton>
</div>

<style>
  .scope-line {
    padding: 2px 2px 6px;
    color: var(--ink-3);
    font-size: 10.5px;
  }
  .sub-actions {
    display: flex;
    justify-content: flex-end;
    padding: var(--sp-2) 0;
  }
  .go-btn {
    width: 100%;
  }
</style>
