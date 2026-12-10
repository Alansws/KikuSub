<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import ClipScopePicker from '../ClipScopePicker.svelte';
  import { InfoTooltip, MacButton, PopoverControl, SegmentedControl } from '../ui';
  import BatchRangeBar from './BatchRangeBar.svelte';
  import SegmentPlannerBar from './SegmentPlannerBar.svelte';
  import type { SegmentPlan } from '../../lib/segmentPlan';
  import SourceSwitch from './SourceSwitch.svelte';
  import TemplatePicker from './TemplatePicker.svelte';
  import type { DEFAULT_BATCH_SIZE } from '../../lib/cueBatch';
  import { setView } from '../../lib/store.svelte';

  interface SourceConfig {
    source: 'single' | 'dual';
    hasB: boolean;
    aCount: number;
    bCount: number;
    bLabel?: string;
    dualLabel?: string;
    onchange: (next: 'single' | 'dual') => void;
    onimport?: () => void;
  }

  interface LangConfig {
    value: string;
    onchange: (value: string) => void;
  }

  interface TemplateConfig {
    items: { id: string; name: string }[];
    value: string;
    title?: string;
    onchange: (id: string) => void;
  }

  /** K-3：翻译页的「仅待译与过期」范围选项；复用 GapFill 的条号集合。 */
  interface GapScopeConfig {
    /** 待译 + 过期（原文已改）条数；0 时仍显示但禁用。 */
    count: number;
    active: boolean;
    onToggle: (active: boolean) => void;
    /** 高级：打开补译编辑 Sheet（逐条勾选 / 改译文 / 应用）。 */
    onAdvanced: () => void;
  }

  interface BatchConfig {
    from: number;
    to: number;
    spanFrom: number;
    spanTo: number;
    count: number;
    total: number;
    size: typeof DEFAULT_BATCH_SIZE | number;
    manual: boolean;
    disabled: boolean;
    onApply: (from: number, to: number) => void;
    onStep: (direction: 1 | -1) => void;
    onSize: (size: number) => void;
    onReset: () => void;
    /** K-2a：时间锚定分段（显式开关 + 分段胶囊），优先于旧的自由条号。 */
    plan?: SegmentPlan;
    planOn?: boolean;
    planIndex?: number;
    fmt?: (sec: number) => string;
    onPlanToggle?: (on: boolean) => void;
    onPlanSelect?: (index: number) => void;
    onPlanStep?: (direction: 1 | -1) => void;
    onPlanRebuild?: () => void;
  }

  let {
    open = $bindable(false),
    summary,
    highlighted = false,
    busy = false,
    source = null,
    lang = null,
    templates = null,
    rangeVisible = true,
    batch = null,
    gapScope = null,
    showStrictCount = false,
    strictCount = $bindable(false),
    footerLink = undefined,
    manageTemplates = false,
  }: {
    open?: boolean;
    summary: string;
    highlighted?: boolean;
    busy?: boolean;
    source?: SourceConfig | null;
    lang?: LangConfig | null;
    templates?: TemplateConfig | null;
    rangeVisible?: boolean;
    batch?: BatchConfig | null;
    gapScope?: GapScopeConfig | null;
    showStrictCount?: boolean;
    strictCount?: boolean;
    footerLink?: Snippet;
    manageTemplates?: boolean;
  } = $props();

  const LANG_OPTIONS = [
    { value: 'zh-Hans', label: '简体中文' },
    { value: 'zh-Hant', label: '繁體中文' },
    { value: 'en', label: 'English' },
  ];
</script>

<PopoverControl bind:open align="right" width={424} ariaLabel="批次与参数设置">
  {#snippet trigger({ open: isOpen, toggle })}
    <MacButton
      variant="secondary"
      size="sm"
      active={isOpen || highlighted}
      ariaExpanded={isOpen}
      ariaHaspopup="dialog"
      class="wdl-params-btn {highlighted ? 'is-scoped' : ''}"
      onclick={toggle}
      title="配置底稿来源、提示词模板、处理范围与批次"
    >
      <Icon name="range" size={12} />
      <span class="wdl-params-label">{summary}</span>
      <Icon name="chevron-down" size={10} />
    </MacButton>
  {/snippet}

  {#snippet children({ close })}
    <div class="bpp-body">
      {#if source}
        <div class="bpp-row">
          <span class="bpp-k">底稿来源</span>
          <div class="bpp-v">
            <SourceSwitch {...source} />
          </div>
        </div>
      {/if}

      {#if lang}
        <div class="bpp-row">
          <span class="bpp-k">目标语种</span>
          <div class="bpp-v">
            <SegmentedControl
              size="sm"
              options={LANG_OPTIONS}
              value={lang.value}
              ariaLabel="目标语种"
              onchange={(next) => lang.onchange(next)}
            />
          </div>
        </div>
      {/if}

      {#if templates && templates.items.length}
        <div class="bpp-row">
          <span class="bpp-k">提示词模板</span>
          <div class="bpp-v">
            <TemplatePicker
              items={templates.items}
              value={templates.value}
              title={templates.title ?? '提示词模板'}
              onchange={templates.onchange}
            />
          </div>
        </div>
      {/if}

      {#if rangeVisible}
        <div class="bpp-row bpp-row-col">
          <span class="bpp-k">处理范围</span>
          <div class="bpp-v-full">
            <ClipScopePicker compact label="" disabled={busy} />
            {#if gapScope}
              <!-- K-3：补译并入范围选项，不再由 GapFillCard 在顶栏抢一排按钮 -->
              <label class="bpp-chk gap-scope" title="复制提示词 / API 生成 / 粘贴结果都只针对这些条目">
                <input
                  type="checkbox"
                  checked={gapScope.active}
                  onchange={(e) => gapScope.onToggle((e.currentTarget as HTMLInputElement).checked)}
                />
                <span>仅待译与过期（{gapScope.count} 条）</span>
              </label>
              {#if gapScope.active}
                <button
                  type="button"
                  class="aiw-link gap-advanced"
                  onclick={() => { close(); gapScope.onAdvanced(); }}
                >高级：逐条检查补译内容</button>
              {/if}
            {/if}
          </div>
        </div>
      {/if}

      {#if batch}
        <div class="bpp-row bpp-row-col">
          <span class="bpp-k">本次批次</span>
          <div class="bpp-v-full">
            {#if batch.plan}
              <!-- K-2a：默认给时间锚定分段（开关即生效 + 胶囊）；自由条号收进它的「高级」。
                   旧 BatchRangeBar 只在没传 plan 时兜底，供尚未迁移的调用方使用。 -->
              <SegmentPlannerBar
                enabled={batch.planOn ?? false}
                plan={batch.plan}
                index={batch.planIndex ?? 0}
                size={batch.size}
                disabled={batch.disabled}
                fmt={batch.fmt ?? ((sec) => String(Math.floor(sec)))}
                onToggle={batch.onPlanToggle}
                onSelect={batch.onPlanSelect}
                onStep={batch.onPlanStep}
                onSize={batch.onSize}
                onRebuild={batch.onPlanRebuild}
              />
            {:else}
              <BatchRangeBar {...batch} />
            {/if}
          </div>
        </div>
      {/if}

      {#if showStrictCount}
        <div class="bpp-row">
          <span class="bpp-k bpp-k-tip">
            <span>条数校验</span>
            <InfoTooltip text="默认关闭：带时间轴的译文可自动对齐合并或空缺；开启后条数不符整批拒绝" />
          </span>
          <div class="bpp-v">
            <label class="bpp-chk">
              <input type="checkbox" bind:checked={strictCount} />
              <span>严格要求条数一致</span>
            </label>
          </div>
        </div>
      {/if}

      {#if footerLink || manageTemplates}
        <div class="bpp-foot" role="presentation" onclick={() => close()}>
          {#if manageTemplates}
            <button type="button" class="aiw-link" onclick={() => setView('prompts')}>管理模板</button>
          {/if}
          {#if footerLink}{@render footerLink()}{/if}
        </div>
      {/if}
    </div>
  {/snippet}
</PopoverControl>

<style>
  .wdl-params-label {
    font-variant-numeric: tabular-nums;
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .bpp-body {
    display: flex;
    flex-direction: column;
  }

  .bpp-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 10px 0;
  }

  .bpp-row + .bpp-row {
    border-top: 0.5px solid var(--line-2);
  }

  .bpp-row-col {
    flex-direction: column;
    align-items: stretch;
    gap: 6px;
  }

  .bpp-k {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
    flex: 0 0 auto;
  }

  .bpp-k-tip {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }

  .bpp-v {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    min-width: 0;
    flex: 1 1 auto;
  }

  .bpp-v-full {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }

  .bpp-chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink);
    cursor: default;
    user-select: none;
  }

  .bpp-foot {
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .gap-scope { justify-content: flex-start; }
  .gap-advanced { align-self: flex-start; }
</style>
