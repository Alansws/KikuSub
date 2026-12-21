<script lang="ts">
  /**
   * 转写页「已有台本对齐」卡片（Phase 2）。
   *
   * 流程：选择 `.txt` / `.docx` 或粘贴台本 → 规则清洗（去括号指示 / 去 SE 标记 / 去角色名）
   * → 可编辑预览框 → 对齐模型就绪检查（未安装给一键下载）→「开始台本对齐」。
   * 提交后的任务进度与取消走 `lib/scriptAlign.svelte.ts`；本组件只接线。
   */
  import { onMount } from 'svelte';
  import Icon from '../Icon.svelte';
  import {
    InlineNotice,
    InsetGroup,
    InsetRow,
    MacButton,
    SegmentedControl,
    SelectControl,
    ToggleSwitch,
  } from '../ui';
  import { app, setView, settings, toast } from '../../lib/store.svelte';
  import {
    alignerAsset,
    cancelScriptAlign,
    downloadAlignerAsset,
    loadScriptFromPath,
    loadScriptFromText,
    refreshScriptAlignAsset,
    repreviewScript,
    resetScriptAlign,
    scriptAlign,
    scriptAlignLines,
    submitScriptAlign,
  } from '../../lib/scriptAlign.svelte';

  let pasteOpen = $state(false);
  let pasteText = $state('');

  const asset = $derived(alignerAsset());
  const downloading = $derived(
    settings.download?.key === 'qwen3_aligner' && settings.download.status === 'running'
      ? settings.download
      : null,
  );
  const downloadFailed = $derived(
    settings.download?.key === 'qwen3_aligner' && settings.download.status === 'error'
      ? settings.download
      : null,
  );
  const engines = $derived((app.config?.engines ?? []).filter((item) => item.enabled));
  const engineOptions = $derived(
    engines.length
      ? engines.map((item) => ({ value: item.key, label: item.label }))
      : [{ value: 'whisper', label: 'Anime Whisper' }],
  );
  const lines = $derived(scriptAlignLines());
  const stats = $derived(scriptAlign.stats);
  const presetOptions = [
    { value: 'standard', label: '影视通用' },
    { value: 'dlsite', label: 'DLsite 音声' },
  ];
  const languageOptions = [
    { value: 'Japanese', label: '日文' },
    { value: 'Chinese', label: '中文' },
    { value: 'English', label: '英文' },
  ];
  const canSubmit = $derived(
    Boolean(app.media) &&
      !scriptAlign.running &&
      !scriptAlign.parsing &&
      Boolean(asset?.installed) &&
      lines.length > 0,
  );
  const submitHint = $derived(
    !app.media
      ? '请先在导入页打开媒体'
      : !asset?.installed
        ? '请先下载 Qwen3-ForcedAligner-0.6B 对齐模型'
        : !lines.length
          ? '请先导入或粘贴台本并保留至少一行台词'
          : '',
  );

  onMount(() => {
    refreshScriptAlignAsset();
  });

  $effect(() => {
    if (scriptAlign.engineTouched || engines.length === 0) return;
    if (app.engine && engines.some((item) => item.key === app.engine)) {
      scriptAlign.engine = app.engine;
    } else if (!engines.some((item) => item.key === scriptAlign.engine)) {
      scriptAlign.engine = engines[0].key;
    }
  });

  async function pickScript() {
    const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
    if (!bridge?.pickSubtitle) {
      toast('当前环境不支持文件选择，请直接粘贴台本', 'warn');
      pasteOpen = true;
      return;
    }
    const picked = await bridge.pickSubtitle('', '选择台本文件（.txt / .docx）', ['txt', 'docx']);
    if (!picked) return;
    pasteOpen = false;
    await loadScriptFromPath(picked);
  }

  async function parsePaste() {
    const data = await loadScriptFromText(pasteText);
    if (data) pasteOpen = false;
  }

  async function toggleOption(
    key: 'strip_brackets' | 'strip_sfx' | 'strip_speakers' | 'strip_separators',
    next: boolean,
  ) {
    scriptAlign.options[key] = next;
    if (scriptAlign.source) await repreviewScript();
  }
</script>

<InsetGroup title="已有台本对齐">
  {#snippet headerAction()}
    <div class="sa-head-acts">
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => void pickScript()}
        disabled={scriptAlign.parsing || scriptAlign.running}
      >
        <Icon name="folder" size={11} />选择台本
      </MacButton>
      <MacButton
        variant="ghost"
        size="sm"
        onclick={() => (pasteOpen = !pasteOpen)}
        disabled={scriptAlign.running}
      >
        粘贴文本
      </MacButton>
    </div>
  {/snippet}

  {#if scriptAlign.source === 'file' && scriptAlign.path}
    <InsetRow label="当前台本" sublabel={scriptAlign.path} compact>
      <MacButton variant="ghost" size="sm" onclick={resetScriptAlign} disabled={scriptAlign.running}>
        清空
      </MacButton>
    </InsetRow>
  {:else if scriptAlign.source === 'paste'}
    <InsetRow label="当前台本" sublabel="粘贴文本" compact>
      <MacButton variant="ghost" size="sm" onclick={resetScriptAlign} disabled={scriptAlign.running}>
        清空
      </MacButton>
    </InsetRow>
  {/if}

  {#if pasteOpen}
    <div class="sa-block">
      <textarea
        class="sa-area"
        rows="6"
        bind:value={pasteText}
        placeholder="把台本全文粘贴到这里（支持日文 / 中文；清洗规则与文件导入一致）"
        aria-label="粘贴台本原文"
        spellcheck="false"
      ></textarea>
      <div class="sa-paste-acts">
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => void parsePaste()}
          disabled={scriptAlign.parsing || !pasteText.trim()}
        >
          {scriptAlign.parsing ? '解析中…' : '解析并清洗'}
        </MacButton>
        <MacButton variant="ghost" size="sm" onclick={() => (pasteOpen = false)}>收起</MacButton>
      </div>
    </div>
  {/if}

  <InsetRow
    label="去括号指示"
    sublabel="剔除（…）/ (…) / 【…】动作与舞台说明，保留真实括号台词"
    compact
  >
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.options.strip_brackets}
      disabled={scriptAlign.running}
      ariaLabel="去括号指示"
      onclick={() => void toggleOption('strip_brackets', !scriptAlign.options.strip_brackets)}
    />
  </InsetRow>
  <InsetRow label="去 SE 标记" sublabel="剔除 SE: / BGM: / ※ 注释行" compact>
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.options.strip_sfx}
      disabled={scriptAlign.running}
      ariaLabel="去 SE 标记"
      onclick={() => void toggleOption('strip_sfx', !scriptAlign.options.strip_sfx)}
    />
  </InsetRow>
  <InsetRow label="去角色名" sublabel="剔除独立角色名行及行首「角色名：」前缀" compact>
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.options.strip_speakers}
      disabled={scriptAlign.running}
      ariaLabel="去角色名"
      onclick={() => void toggleOption('strip_speakers', !scriptAlign.options.strip_speakers)}
    />
  </InsetRow>
  <InsetRow label="去分隔线" sublabel="剔除 --- / === / ☆☆☆ 等纯符号装饰分隔线" compact>
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.options.strip_separators}
      disabled={scriptAlign.running}
      ariaLabel="去分隔线"
      onclick={() => void toggleOption('strip_separators', !scriptAlign.options.strip_separators)}
    />
  </InsetRow>

  <div class="sa-block">
    <div class="sa-editor-head">
      <span class="sa-editor-title">清洗预览（可直接编辑）</span>
      <span class="sa-editor-meta">{lines.length} 行台词</span>
    </div>
    <textarea
      class="sa-area sa-preview"
      rows="8"
      bind:value={scriptAlign.cleanedText}
      placeholder="导入或粘贴台本后，这里会显示规则清洗后的台词；可先手动微调再提交。"
      aria-label="清洗后的台本预览"
      spellcheck="false"
    ></textarea>
    {#if stats}
      <div class="sa-stats">
        共 {stats.total_lines} 行 · 保留 {stats.kept_lines} 行 · 剔除 {stats.removed_lines} 行（括号指示
        {stats.stripped_brackets + stats.removed_annotations} · SE {stats.removed_sfx} · 角色名
        {stats.removed_speakers} · 分隔线 {stats.removed_separators}）
      </div>
    {/if}
  </div>

  <InsetRow
    label="目标规范"
    info="影视通用 0.7–7s（日语 0.35–7s）；DLsite 规范 1–12s。"
    compact
  >
    <SegmentedControl
      options={presetOptions}
      bind:value={scriptAlign.preset}
      size="sm"
      ariaLabel="目标规范"
    />
  </InsetRow>
  <InsetRow label="对齐语言" compact>
    <SelectControl
      class="sa-engine"
      bind:value={scriptAlign.language}
      options={languageOptions}
      size="sm"
      ariaLabel="对齐语言"
    />
  </InsetRow>
  <InsetRow
    label="锚定引擎"
    info="先用 ASR 锚定时间窗，再逐字精对齐；勾选复用则跳过 ASR。"
    compact
  >
    <SelectControl
      class="sa-engine"
      value={scriptAlign.engine}
      options={engineOptions}
      size="sm"
      ariaLabel="锚定引擎"
      onchange={(e) => {
        scriptAlign.engineTouched = true;
        scriptAlign.engine = e.currentTarget.value;
      }}
    />
  </InsetRow>
  <InsetRow
    label="复用当前转写作骨架"
    sublabel={app.cues.length
      ? `当前已有 ${app.cues.length} 条字幕可作锚定骨架`
      : '当前还没有字幕，将用锚定引擎重新识别'}
    compact
  >
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.reuseExistingCues}
      disabled={!app.cues.length || scriptAlign.running}
      ariaLabel="复用当前转写作骨架"
      onclick={() => (scriptAlign.reuseExistingCues = !scriptAlign.reuseExistingCues)}
    />
  </InsetRow>
  <InsetRow
    label="人声分离辅助 VAD"
    info="强 BGM 时先分离人声辅助切分（识别仍听原声，首次下 80MB）。"
    compact
  >
    <ToggleSwitch
      size="sm"
      checked={scriptAlign.separateVocals}
      disabled={scriptAlign.reuseExistingCues || scriptAlign.running}
      ariaLabel="人声分离辅助 VAD"
      onclick={() => (scriptAlign.separateVocals = !scriptAlign.separateVocals)}
    />
  </InsetRow>

  {#if asset?.installed}
    <InsetRow label="对齐模型" sublabel={`${asset.label} · 已就绪`} compact>
      <span class="sa-ready"><Icon name="check" size={11} />就绪</span>
    </InsetRow>
  {:else if asset}
    <div class="sa-model-notice">
      <InlineNotice tone="warn">
        <div class="sa-notice-body">
          <span>
            尚未安装 {asset.label}（约 {(asset.approx_bytes / 1024 ** 3).toFixed(2)} GB），首次对齐前需先下载。
          </span>
          <MacButton
            variant="secondary"
            size="sm"
            onclick={() => void downloadAlignerAsset()}
            disabled={Boolean(downloading)}
          >
            {downloading ? `下载中 ${downloading.percent}%` : '下载对齐模型'}
          </MacButton>
        </div>
        {#if downloadFailed}
          <div class="sa-download-err">{downloadFailed.stage}</div>
        {/if}
      </InlineNotice>
    </div>
  {:else}
    <div class="sa-model-notice">
      <InlineNotice tone="info">
        <div class="sa-notice-body">
          <span>正在检查对齐模型状态…</span>
          <MacButton variant="ghost" size="sm" onclick={refreshScriptAlignAsset}>刷新</MacButton>
        </div>
      </InlineNotice>
    </div>
  {/if}

  <div class="sa-block sa-submit">
    {#if scriptAlign.result}
      <InlineNotice tone="success">
        <div class="sa-notice-body">
          <span>
            已对齐 {scriptAlign.result.cue_count} 条字幕{scriptAlign.result.unmatched
              ? ` · 未匹配台本行 ${scriptAlign.result.unmatched}`
              : ''}{scriptAlign.result.extra_speech
              ? ` · 音频多出语音 ${scriptAlign.result.extra_speech}`
              : ''}
          </span>
          <MacButton variant="ghost" size="sm" onclick={() => setView('review')}>去核对台</MacButton>
        </div>
      </InlineNotice>
    {/if}
    {#if scriptAlign.error}
      <InlineNotice tone="danger">{scriptAlign.error}</InlineNotice>
    {/if}
    <div class="sa-actions">
      {#if scriptAlign.running}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => cancelScriptAlign()}
          disabled={!scriptAlign.jobId}
        >
          取消对齐
        </MacButton>
        <span class="sa-progress-text">{scriptAlign.stage || '对齐中…'} · {scriptAlign.percent}%</span>
      {:else}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => void submitScriptAlign()}
          disabled={!canSubmit}
        >
          开始台本对齐
        </MacButton>
        {#if submitHint}
          <span class="sa-hint">{submitHint}</span>
        {/if}
      {/if}
    </div>
  </div>
</InsetGroup>

<style>
  .sa-head-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .sa-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
    min-width: 0;
  }
  .sa-area {
    width: 100%;
    box-sizing: border-box;
    resize: vertical;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink);
    font-family: var(--font-cue);
    font-size: var(--fs-ui);
    line-height: 1.5;
    padding: var(--sp-2);
  }
  .sa-area::placeholder {
    color: var(--ink-3);
  }
  .sa-area:focus {
    outline: none;
    border-color: var(--accent-ui);
    background: var(--input-bg-focus);
  }
  .sa-preview {
    min-height: 132px;
  }
  .sa-paste-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .sa-editor-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .sa-editor-title {
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-2);
  }
  .sa-editor-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .sa-stats {
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--ink-3);
    overflow-wrap: anywhere;
  }
  .sa-ready {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--success);
    white-space: nowrap;
  }
  .sa-model-notice {
    margin: var(--sp-2) var(--sp-4);
  }
  .sa-notice-body {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .sa-download-err {
    margin-top: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--danger);
    overflow-wrap: anywhere;
  }
  .sa-submit {
    gap: var(--sp-2);
  }
  .sa-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .sa-progress-text {
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
  }
  .sa-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow-wrap: anywhere;
  }
</style>
