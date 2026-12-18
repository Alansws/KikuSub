<script lang="ts">
  import Icon from '../Icon.svelte';
  import { InfoTooltip, MacButton, ModalSheet, ToggleSwitch } from '../ui';

  let {
    open = $bindable(false),
    value = $bindable(''),
    title,
    subtitle = '',
    placeholder = '1\n00:00:00,500 --> 00:00:01,500\n在此粘贴字幕文本',
    parsing = false,
    parseLabel = '解析成建议',
    replaceWarning = false,
    showStrictCount = false,
    strictCount = $bindable(false),
    showFlattenNewlines = false,
    flattenNewlines = $bindable(true),
    acceptExt = '.srt',
    hint = '',
    error = '',
    onParse,
    onImportFile = undefined,
    onclose = undefined,
    onValueChange = undefined,
  }: {
    open?: boolean;
    value?: string;
    title: string;
    subtitle?: string;
    placeholder?: string;
    parsing?: boolean;
    parseLabel?: string;
    replaceWarning?: boolean;
    showStrictCount?: boolean;
    strictCount?: boolean;
    showFlattenNewlines?: boolean;
    flattenNewlines?: boolean;
    acceptExt?: '.srt' | '.json';
    hint?: string;
    error?: string;
    onParse: () => void | Promise<void>;
    onImportFile?: () => void | Promise<void>;
    onclose?: () => void;
    onValueChange?: (next: string) => void;
  } = $props();

  let textareaEl = $state<HTMLTextAreaElement | null>(null);
  let dragging = $state(false);
  let clipHint = $state('');

  const blockEstimate = $derived.by(() => {
    const trimmed = value.trim();
    if (!trimmed) return 0;
    if (acceptExt === '.json') {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) return parsed.length;
        if (Array.isArray(parsed?.ops)) return parsed.ops.length;
      } catch {
        return 0;
      }
      return 0;
    }
    return trimmed.split(/\r?\n\s*\r?\n/).filter((b) => b.includes('-->')).length;
  });

  /** 本地能直接看出的无效输入：按钮置灰并在其上方说明原因，不再静默无反应。 */
  const invalidReason = $derived.by(() => {
    const trimmed = value.trim();
    if (!trimmed) return '';
    if (acceptExt === '.json') {
      try {
        JSON.parse(trimmed);
        return '';
      } catch {
        return '内容不是有效的 JSON 提案文件';
      }
    }
    if (blockEstimate > 0) return '';
    return '没有识别到 SRT 时间轴：每条需要一行 00:00:01,000 --> 00:00:02,000';
  });
  const shownError = $derived(error || invalidReason);

  $effect(() => {
    if (!open) {
      clipHint = '';
      dragging = false;
      return;
    }
    requestAnimationFrame(() => {
      textareaEl?.focus();
    });
  });

  async function readClipboard() {
    clipHint = '';
    try {
      const text = await navigator.clipboard?.readText?.();
      if (text && text.trim()) {
        value = text;
        onValueChange?.(text);
        return;
      }
      clipHint = '剪贴板里没有文本，请按 ⌘V 粘贴';
    } catch {
      clipHint = '无法直接读取剪贴板，请在下方按 ⌘V 粘贴';
    }
    textareaEl?.focus();
  }

  function onDropFile(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    dragging = false;
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    void file.text().then((text) => {
      if (!text.trim()) return;
      value = text;
      onValueChange?.(text);
    });
  }

  function onTextareaKeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      if (!parsing && value.trim()) {
        event.preventDefault();
        void onParse();
      }
    }
  }
</script>

<ModalSheet bind:open {title} {subtitle} width={640} {onclose}>
  <div class="paste">
    <div class="paste-head">
      <MacButton
        variant="secondary"
        size="sm"
        class="paste-clip-btn"
        onclick={() => void readClipboard()}
        title="从系统剪贴板读取内容并填入下方（⌘V）"
      >
        <Icon name="paste" size={12} />
        <kbd class="paste-kbd">⌘V</kbd>
        <span>读取剪贴板</span>
      </MacButton>

      {#if onImportFile}
        <MacButton
          variant="ghost"
          size="sm"
          onclick={() => void onImportFile?.()}
          title="从本地选择已保存的建议文件"
        >
          <Icon name="folder" size={12} />
          <span>导入文件</span>
        </MacButton>
      {/if}

      <div class="paste-spacer"></div>

      {#if replaceWarning}
        <span class="paste-warn-pill" title="解析成功后，当前建议的手改与采纳状态会被新结果替换">
          将替换当前建议
        </span>
      {/if}

      <span class="paste-stats">
        {#if value.trim()}
          {#if blockEstimate > 0}
            预估 <b>{blockEstimate}</b> {acceptExt === '.json' ? '项' : '条'} ·
          {/if}
          {value.length} 字
        {:else}
          支持拖入 {acceptExt} 文件
        {/if}
      </span>
    </div>

    {#if clipHint}
      <div class="paste-clip-hint">{clipHint}</div>
    {/if}

    <div
      class="paste-drop"
      class:dragging
      role="group"
      aria-label="粘贴或拖入内容"
      ondragover={(e) => {
        e.preventDefault();
        e.stopPropagation();
        dragging = true;
      }}
      ondragleave={(e) => {
        e.stopPropagation();
        dragging = false;
      }}
      ondrop={onDropFile}
    >
      <textarea
        bind:this={textareaEl}
        class="paste-box"
        bind:value
        oninput={(e) => onValueChange?.(e.currentTarget.value)}
        spellcheck="false"
        aria-label={title}
        {placeholder}
        onkeydown={onTextareaKeydown}
      ></textarea>
    </div>
  </div>

  {#snippet footer()}
    <div class="paste-foot">
      <div class="paste-foot-left">
        <!--
          P8-5：这两个是**开关语义**（开 / 关一个行为），换成 ui/ToggleSwitch 的小号，
          与其它页面的开关长得一样。
        -->
        {#if showStrictCount}
          <span class="chk strict-check" title="开启后回到等条数强校验：条数不符整批拒绝">
            <ToggleSwitch
              size="sm"
              checked={strictCount}
              ariaLabel="严格要求条数一致"
              onclick={() => (strictCount = !strictCount)}
            />
            <span>严格要求条数一致</span>
          </span>
          <InfoTooltip text="关闭时按时间戳对齐原句，合并与空缺会高亮标出。" />
        {/if}
        {#if showFlattenNewlines}
          <span
            class="chk strict-check"
            title="自动折叠口语单条内多余硬换行（CJK 直接拼接，英文补空格）；超过 7 秒的多行画面提示卡自动保留"
          >
            <ToggleSwitch
              size="sm"
              checked={flattenNewlines}
              ariaLabel="折叠句内换行"
              onclick={() => (flattenNewlines = !flattenNewlines)}
            />
            <span>折叠句内换行</span>
          </span>
        {/if}
        {#if !showStrictCount && !showFlattenNewlines && hint}
          <span class="paste-foot-hint">{hint}</span>
        {/if}
      </div>

      <div class="paste-foot-actions">
        {#if shownError}
          <span class="paste-error" role="alert">{shownError}</span>
        {/if}
        <div class="paste-foot-btns">
          <MacButton
            variant="secondary"
            size="md"
            onclick={() => {
              open = false;
              onclose?.();
            }}
          >
            取消
          </MacButton>
          <MacButton
            variant="primary"
            size="md"
            disabled={parsing || !value.trim() || Boolean(invalidReason)}
            onclick={() => void onParse()}
          >
            {parsing ? '解析中…' : parseLabel}
          </MacButton>
        </div>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  :global(.paste-clip-btn) {
    gap: 7px;
  }
  .paste {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }

  .paste-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }

  .paste-spacer {
    flex: 1 1 auto;
  }

  .paste-stats {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .paste-stats b {
    color: var(--ink);
    font-weight: 600;
  }

  .paste-warn-pill {
    font-size: 11px;
    line-height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-xs);
    background: var(--warn-soft);
    color: var(--warn);
    font-weight: 500;
  }

  .paste-clip-hint {
    font-size: 11.5px;
    color: var(--warn);
  }

  .paste-drop {
    border-radius: var(--rad-card);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    overflow: hidden;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }

  .paste-drop:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
    background: var(--input-bg-focus);
  }

  .paste-drop.dragging {
    border-color: var(--accent);
    background: var(--accent-soft);
  }


  .paste-kbd {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 16px;
    padding: 1px 5px;
    margin: 0 3px;
    border-radius: var(--rad-xs);
    background: var(--fill);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .paste-box {
    width: 100%;
    min-height: 240px;
    max-height: 46vh;
    resize: vertical;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: 12px;
    line-height: 1.6;
    padding: var(--sp-3);
  }

  .paste-foot {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }

  .paste-foot-left {
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px var(--sp-3);
    min-width: 0;
  }

  .strict-check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink-2);
    cursor: default;
    user-select: none;
  }

  .paste-foot-hint {
    font-size: 11.5px;
    color: var(--ink-3);
  }

  .paste-foot-actions {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--sp-1);
    flex: 0 1 auto;
    min-width: 0;
  }
  .paste-foot-btns {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .paste-error {
    max-width: 340px;
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--danger);
    text-align: right;
  }
</style>
