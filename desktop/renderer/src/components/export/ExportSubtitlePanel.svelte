<script lang="ts">
  /**
   * 「导出字幕」页签（清单 §4.4 第 3 条 · Wave 1 重构）。
   *
   * 文件格式 / 字幕轨 / 译文语种 / 时间轴坐标 / 最近导出。
   * `ASS` 时内联挂同一个 `ExportStyleInline`（样式本来就该跟着格式走，
   * 而不是另开一个平级页签）。
   *
   * W1-1 状态收口：本组件不再持有第二份 `$state` 或自己的「导出」按钮，
   * 全部读写 `lib/exportSubtitle.svelte.ts` 的单一真源——底部 Dock 也读同一份。
   * 旧版面板自己的按钮与 Dock 各读一套状态，底栏永远导默认的 SRT + source。
   */
  import { InsetGroup, InsetRow, MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import ExportStyleInline from './ExportStyleInline.svelte';
  import type { ClipScope } from '../../lib/clipRange';
  import { formatRange } from '../../lib/clipRange';
  import { ToggleSwitch } from '../ui';
  import { exportSubtitle } from '../../lib/exportSubtitle.svelte';
  import { setExportSplitByChapter } from '../../lib/store.svelte';
  import type { SubtitleFormat, SubtitleTrack } from '../../lib/exportSubtitleState';

  let {
    scoped = false,
    clip = { start: 0, end: 0, label: '' } as ClipScope,
    hasTranslations = false,
    translationLangs = [],
    splitByChapter = false,
  }: {
    scoped?: boolean;
    clip?: ClipScope;
    hasTranslations?: boolean;
    translationLangs?: string[];
    splitByChapter?: boolean;
  } = $props();

  let trackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文', disabled: exportSubtitle.busy },
    { value: 'target', label: '译文', disabled: !hasTranslations || exportSubtitle.busy },
    { value: 'both', label: '双语', disabled: !hasTranslations || exportSubtitle.busy },
  ]);
  let formatOptions: SegmentOption[] = [
    { value: 'SRT', label: 'SRT' },
    { value: 'ASS', label: 'ASS' },
    { value: 'VTT', label: 'VTT' },
    { value: 'TXT', label: 'TXT' },
  ];
</script>

<InsetGroup title="字幕导出">
  <InsetRow label="文件格式">
    <SegmentedControl
      size="sm"
      value={exportSubtitle.format}
      options={formatOptions}
      ariaLabel="字幕格式"
      onchange={(v) => (exportSubtitle.format = v as SubtitleFormat)}
    />
  </InsetRow>

  <InsetRow label="字幕轨">
    <SegmentedControl
      size="sm"
      value={exportSubtitle.track}
      options={trackOptions}
      ariaLabel="字幕文件轨道"
      onchange={(v) => (exportSubtitle.track = v as SubtitleTrack)}
    />
  </InsetRow>

  {#if exportSubtitle.track !== 'source'}
    <InsetRow label="译文语种" nowrap>
      <SelectControl
        selectClass="insp-select"
        bind:value={exportSubtitle.lang}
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
    <InsetRow
      label="时间轴坐标"
      sublabel={`${formatRange(clip)}${clip.segments && clip.segments.length > 1 ? ` · ${clip.segments.length} 段` : ''}`}
      info="归零 = 直接配剪辑成片；保持原片 = 挂全片播放器逐句校对。"
    >
      <SegmentedControl
        size="sm"
        value={exportSubtitle.keepAbsolute ? 'absolute' : 'relative'}
        options={[
          { value: 'relative', label: '归零' },
          { value: 'absolute', label: '保持原片' },
        ]}
        ariaLabel="时间轴坐标"
        onchange={(v) => (exportSubtitle.keepAbsolute = v === 'absolute')}
      />
    </InsetRow>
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

  {#if exportSubtitle.lastPath}
    <InsetRow label="最近导出">
      <!-- 2026-12（R6 + §2.1 Link 档）：文件名是**跳转入口**，用 link 而不是 ghost；
           文件名用 sans，完整路径留在 title 里（不再 `--font-mono`）。 -->
      <MacButton
        variant="link"
        size="sm"
        class="path-link"
        title={`在访达中显示：${exportSubtitle.lastPath}`}
        onclick={() => window.kikusub.revealInFinder(exportSubtitle.lastPath)}
      >
        {exportSubtitle.lastPath.split('/').pop()}
      </MacButton>
    </InsetRow>
  {/if}
</InsetGroup>

{#if exportSubtitle.format === 'ASS'}
  <ExportStyleInline scope="ass" showBilingual={exportSubtitle.track === 'both'} />
{/if}
