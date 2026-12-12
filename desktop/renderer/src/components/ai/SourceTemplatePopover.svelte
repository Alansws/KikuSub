<script lang="ts">
  /**
   * 「来源与模板」浮层。
   *
   * 从原来的黑盒 `BatchParamsPopover` 拆出来的另一半：这里只装「底稿来源」
   * 「提示词模板」（翻译页另有目标语种与条数校验）。范围与分批在
   * `ScopeChunkPopover` 里 —— 一枚按钮管一件事，用户不用猜。
   *
   * 同时删掉了两条历史噪声底链（`只是改字？去锁轴润色 →` /
   * `断句本身错了？去重排润色 →`）：锁轴与重排早已合并进同一页的两个 Tab，
   * 留着只会让人以为还有第三个页面。
   */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, PopoverControl, SegmentedControl } from '../ui';
  import SourceSwitch from './SourceSwitch.svelte';
  import TemplatePicker from './TemplatePicker.svelte';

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

  let {
    open = $bindable(false),
    summary,
    highlighted = false,
    busy = false,
    source = null,
    lang = null,
    templates = null,
    showStrictCount = false,
    strictCount = $bindable(false),
    manageTemplates = true,
    onManage,
  }: {
    open?: boolean;
    summary: string;
    highlighted?: boolean;
    busy?: boolean;
    source?: SourceConfig | null;
    lang?: LangConfig | null;
    templates?: TemplateConfig | null;
    showStrictCount?: boolean;
    strictCount?: boolean;
    manageTemplates?: boolean;
    onManage?: () => void;
  } = $props();

  const LANG_OPTIONS = [
    { value: 'zh-Hans', label: '简体中文' },
    { value: 'zh-Hant', label: '繁體中文' },
    { value: 'en', label: 'English' },
  ];
</script>

<PopoverControl bind:open align="right" width={360} ariaLabel="底稿来源与提示词模板">
  {#snippet trigger({ open: isOpen, toggle })}
    <MacButton
      variant="secondary"
      size="sm"
      active={isOpen || highlighted}
      ariaExpanded={isOpen}
      ariaHaspopup="dialog"
      onclick={toggle}
      class="wdl-params-btn"
      title="底稿来源与提示词模板"
    >
      <Icon name="sliders" size={12} />
      <span class="stp-label">{summary}</span>
      <Icon name="chevron-down" size={10} />
    </MacButton>
  {/snippet}

  {#snippet children({ close })}
    <div class="stp-body">
      {#if source}
        <div class="stp-row">
          <span class="stp-k">底稿来源</span>
          <div class="stp-v">
            <SourceSwitch {...source} />
          </div>
        </div>
      {/if}

      {#if lang}
        <div class="stp-row">
          <span class="stp-k">目标语种</span>
          <div class="stp-v">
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
        <div class="stp-row">
          <span class="stp-k">提示词模板</span>
          <div class="stp-v">
            <TemplatePicker
              items={templates.items}
              value={templates.value}
              title={templates.title ?? '提示词模板'}
              onchange={templates.onchange}
            />
          </div>
        </div>
      {/if}

      {#if showStrictCount}
        <div class="stp-row">
          <span class="stp-k">校验</span>
          <div class="stp-v">
            <label class="stp-chk" title="默认关闭：带时间轴的译文可自动对齐合并或空缺；开启后条数不符整批拒绝">
              <CheckBox bind:checked={strictCount} ariaLabel="严格条数一致" />
              <span>严格要求条数一致</span>
            </label>
          </div>
        </div>
      {/if}

      {#if manageTemplates}
        <div class="stp-foot">
          <button
            type="button"
            class="stp-link"
            onclick={() => {
              close();
              onManage?.();
            }}
          >管理提示词模板 →</button>
        </div>
      {/if}
    </div>
  {/snippet}
</PopoverControl>

<style>
  .stp-label {
    max-width: 200px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .stp-body {
    display: flex;
    flex-direction: column;
  }

  .stp-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 10px 0;
  }
  .stp-row + .stp-row {
    border-top: 0.5px solid var(--line-2);
  }

  .stp-k {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
    flex: 0 0 auto;
  }

  .stp-v {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    min-width: 0;
    flex: 1 1 auto;
  }

  .stp-chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink);
    cursor: default;
    user-select: none;
  }

  .stp-foot {
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
    display: flex;
    align-items: center;
    justify-content: flex-end;
  }

  .stp-link {
    border: 0;
    background: none;
    padding: 0;
    color: var(--ink-3);
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .stp-link:hover {
    color: var(--ink);
    text-decoration: underline;
  }
</style>
