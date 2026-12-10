<script lang="ts">
  /**
   * 「范围与分批」浮层（替代原来的黑盒 `BatchParamsPopover`）。
   *
   * 为什么拆成两个按钮：旧版把「底稿来源 / 提示词模板 / 处理范围 / 分批开关 /
   * 每段条数」五件正交的事塞进一枚按钮，表面只写 `单源 · 1–220`，前面还挂一个
   * 12px 下**看起来就是大写字母 H** 的 `range` 图标。用户既找不到分批入口，
   * 也看不懂为什么按钮写着 1–220。
   *
   * 这里只装「范围 + 分批」两件事，并且**彻底取消「高级」二次折叠**：
   * 打开分批开关，每批条数、快捷档位与实时切分预览立刻可见。改 220 回车 →
   * 下方预览与顶栏、批轨同步变成 2 批，绝不会再出现「改个数字开关自己关掉」。
   */
  import Icon from '../Icon.svelte';
  import ClipScopePicker from '../ClipScopePicker.svelte';
  import { MacButton, PopoverControl, ToggleSwitch } from '../ui';

  export interface ChunkPreview {
    index: number;
    from: number;
    to: number;
    count: number;
    start: number;
    end: number;
  }

  let {
    open = $bindable(false),
    summary,
    highlighted = false,
    busy = false,
    rangeVisible = true,
    scopeCount = 0,
    scopeTotal = 0,
    gapScope = null,
    chunkOn = false,
    chunkSize = 150,
    preview = [],
    disabled = false,
    fmt,
    onToggle,
    onSize,
  }: {
    open?: boolean;
    summary: string;
    highlighted?: boolean;
    busy?: boolean;
    rangeVisible?: boolean;
    /** 当前范围命中的条数。 */
    scopeCount?: number;
    /** 全片条数。 */
    scopeTotal?: number;
    /** 翻译页的「仅待译与过期」范围选项。 */
    gapScope?: {
      count: number;
      active: boolean;
      onToggle: (active: boolean) => void;
      onAdvanced: () => void;
    } | null;
    chunkOn?: boolean;
    chunkSize?: number;
    preview?: ChunkPreview[];
    disabled?: boolean;
    fmt: (sec: number) => string;
    onToggle?: (on: boolean) => void;
    onSize?: (size: number) => void;
  } = $props();

  const PRESETS = [100, 150, 200, 300];

  let sizeText = $state('');
  let sizeEditing = $state(false);

  $effect(() => {
    if (!sizeEditing) sizeText = String(chunkSize);
  });

  const tooSmall = $derived(chunkOn && scopeCount > 0 && scopeCount <= chunkSize && preview.length <= 1);

  function commitSize() {
    sizeEditing = false;
    const value = Number.parseInt(sizeText, 10);
    if (!Number.isFinite(value) || value < 1) {
      sizeText = String(chunkSize);
      return;
    }
    if (value !== chunkSize) onSize?.(value);
  }
</script>

<PopoverControl bind:open align="right" width={396} ariaLabel="处理范围与分批">
  {#snippet trigger({ open: isOpen, toggle })}
    <MacButton
      variant="secondary"
      size="sm"
      active={isOpen || highlighted}
      ariaExpanded={isOpen}
      ariaHaspopup="dialog"
      onclick={toggle}
      class="wdl-scope-btn"
      title="处理范围与分批：选章节 / 时间范围，或拆成多批逐段做"
    >
      <Icon name="layers" size={12} />
      <span class="scp-label">{summary}</span>
      <Icon name="chevron-down" size={10} />
    </MacButton>
  {/snippet}

  {#snippet children({ close })}
    <div class="scp-body">
      {#if rangeVisible}
        <div class="scp-block">
          <div class="scp-head">
            <span class="scp-k">处理范围</span>
            <span class="scp-count" title="当前范围命中的条数 / 全片条数">
              {scopeCount}{#if scopeTotal && scopeCount !== scopeTotal}<em> / {scopeTotal}</em>{/if} 条
            </span>
          </div>
          <ClipScopePicker compact label="" disabled={busy} />
          {#if gapScope}
            <label class="scp-chk" title="复制提示词 / 粘贴结果都只针对这些条目">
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
                class="scp-link"
                onclick={() => { close(); gapScope.onAdvanced(); }}
              >高级：逐条检查补译内容</button>
            {/if}
          {/if}
        </div>
      {/if}

      <div class="scp-block">
        <div class="scp-head">
          <span class="scp-k">分批发送</span>
          <ToggleSwitch
            size="sm"
            checked={chunkOn}
            disabled={disabled || scopeCount <= 0}
            label="分批发送"
            onclick={() => onToggle?.(!chunkOn)}
          />
        </div>
        <p class="scp-note">拆成多批逐段复制与回填，适合条目多或网页模型。</p>

        {#if chunkOn}
          <div class="scp-size-row">
            <label class="scp-size">
              <span>每批约</span>
              <input
                class="scp-input"
                inputmode="numeric"
                value={sizeText}
                disabled={disabled}
                oninput={(e) => {
                  sizeEditing = true;
                  sizeText = (e.currentTarget as HTMLInputElement).value;
                }}
                onblur={commitSize}
                onkeydown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    commitSize();
                  }
                }}
              />
              <span>条</span>
            </label>
            <div class="scp-presets">
              {#each PRESETS as preset}
                <button
                  type="button"
                  class="scp-preset"
                  class:on={preset === chunkSize}
                  disabled={disabled}
                  onclick={() => onSize?.(preset)}
                >{preset}</button>
              {/each}
            </div>
          </div>

          {#if tooSmall}
            <p class="scp-hint">
              当前共 {scopeCount} 条，小于每批 {chunkSize} 条 —— 调小每批条数就能拆开。
            </p>
          {:else if preview.length}
            <p class="scp-hint">
              当前将切为 {preview.length} 批（按静音停顿自动微调边界）：
            </p>
            <ul class="scp-preview">
              {#each preview as chunk (chunk.index)}
                <li>
                  <b>第 {chunk.index} 批</b>
                  <span class="scp-clock">{fmt(chunk.start)}–{fmt(chunk.end)}</span>
                  <span class="scp-range">第 {chunk.from}–{chunk.to} 条</span>
                  <span class="scp-n">{chunk.count} 条</span>
                </li>
              {/each}
            </ul>
          {/if}
        {:else}
          <p class="scp-hint">关闭时整段一次做完（共 {scopeCount} 条）。</p>
        {/if}
      </div>
    </div>
  {/snippet}
</PopoverControl>

<style>
  .scp-label {
    font-variant-numeric: tabular-nums;
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .scp-body {
    display: flex;
    flex-direction: column;
  }

  .scp-block {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 10px 0;
  }
  .scp-block + .scp-block {
    border-top: 0.5px solid var(--line-2);
  }

  .scp-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }

  .scp-k {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
  }

  .scp-count {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .scp-count em {
    font-style: normal;
    color: var(--ink-3);
    opacity: 0.75;
  }

  .scp-note,
  .scp-hint {
    margin: 0;
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
  }
  .scp-hint {
    color: var(--ink-2);
  }

  .scp-chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink);
    cursor: default;
    user-select: none;
  }

  .scp-link {
    align-self: flex-start;
    border: 0;
    background: none;
    padding: 0;
    color: var(--accent);
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .scp-link:hover {
    text-decoration: underline;
  }

  .scp-size-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }

  .scp-size {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink-2);
  }

  .scp-input {
    width: 56px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

  .scp-presets {
    display: inline-flex;
    gap: var(--sp-1);
  }

  .scp-preset {
    min-width: 38px;
    height: 22px;
    padding: 0 6px;
    border: 1px solid var(--line);
    border-radius: var(--rad-xs);
    background: var(--raise);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    cursor: pointer;
  }
  .scp-preset:hover:not(:disabled) {
    border-color: var(--accent-line);
    color: var(--ink);
  }
  .scp-preset.on {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--ink);
  }
  .scp-preset:disabled {
    opacity: 0.5;
    cursor: default;
  }

  .scp-preview {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 3px;
    max-height: 168px;
    overflow-y: auto;
  }
  .scp-preview li {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    min-width: 0;
  }
  .scp-preview b {
    color: var(--ink-2);
    font-weight: 550;
    white-space: nowrap;
  }
  .scp-clock {
    white-space: nowrap;
  }
  .scp-range {
    white-space: nowrap;
  }
  .scp-n {
    margin-left: auto;
    white-space: nowrap;
  }
</style>
