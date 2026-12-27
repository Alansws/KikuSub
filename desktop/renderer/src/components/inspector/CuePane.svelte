<script lang="ts">
  /**
   * 右侧检查器的「当前条目」页（2026-12-25 视觉与听觉交互全面翻新）：
   *
   * 1. 顶部 32px 单行轨控条：`[ 原文 | 译文 | 双语 ]` + `TrackBar`；
   * 2. 当前句精修卡（单一 `--surface` 卡片，收口编辑与操作，彻底消灭卡片外散落老按钮）：
   *    - 顶行：条号与等宽时间码读数 + 右侧统一 24px 轻图标（聚焦波形 / 复制 / 疑难标记）；
   *    - 中区：原文/译文输入槽（`--input-bg` + 字数/CPS/合为单行）+ dirty 时浮现保存条；
   *    - 底栏（听觉对照坞）：`[ ▶ 原声 ] [ 🔊 朗读 ] [ 引擎·音色 ⌄ ] [ ⋯ ]`
   *      （导出 WAV 片段 / 从当前句截取音色 / 删除此句收进带完整中文标签的 `⋯` 菜单）；
   * 3. 底部「复核与判定」卡（合并旧版双层标题头，三版对照朗读与上方听觉坞共用同一引擎与音色）。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import {
    IconButton,
    MacButton,
    PopoverControl,
    SegmentedControl,
    type SegmentOption,
  } from '../ui';
  import ReviewAssistant from './ReviewAssistant.svelte';
  import TtsControls from './TtsControls.svelte';
  import TrackBar from './TrackBar.svelte';
  import TtsManagerModal from '../tts/TtsManagerModal.svelte';
  import {
    commitCueTranslation,
    cueTranslate,
    requestCueTranslation,
  } from '../../lib/cueTranslate.svelte';
  import {
    app,
    focusRange,
    isTranslationStale,
    play,
    setTrackMode,
    toast,
    translationAt,
    updateCue,
    updateTranslation,
  } from '../../lib/store.svelte';
  import {
    clearCueClip,
    copySelectedCue,
    cueClip,
    pasteCueAtPlayhead,
  } from '../../lib/cueClipboard.svelte';
  import {
    cueInlineMetrics,
    formatCompactCueRange,
    trackLangLabel,
  } from '../../lib/cueTimeNudge';
  import { hasStyleDiff, openStyleCapture } from '../../lib/styleMemory.svelte';
  import { flattenNewlines } from '../../lib/punctuation';
  import { tc } from '../../lib/time';
  import { comboOf, formatCombo } from '../../lib/shortcuts.svelte';
  import { registerCueDraftCommit } from '../../lib/cueDraftCommit';
  import { requestCueDelete } from '../../lib/reviewDelete';
  import { clipBusy, exportCueAudioClip } from '../../lib/audioClip.svelte';
  import {
    currentIsFlagged,
    flagFilter,
    toggleCurrentFlag,
  } from '../../lib/reviewFlags.svelte';
  import { flagForCue, flagStatusOf, flagTitle } from '../../lib/reviewFlags';
  import { flagBannerMeta } from '../../lib/inspectorDensity';
  import { rememberSelection } from '../../lib/lexicon.svelte';
  import { resplitPlanFor, triggerResplitAtPlayhead } from '../../lib/cueResplit.svelte';

  function noteSelection(el: HTMLTextAreaElement | null) {
    if (!el) return;
    const picked = el.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0);
    if (picked.trim()) rememberSelection(picked);
  }

  const cue = $derived(app.cues[play.selected] ?? null);
  const cueDuration = $derived(cue ? Math.max(0, cue.end - cue.start) : 0);
  const activeFlag = $derived(flagForCue(cue, app.uncertain));
  const flagBanner = $derived(
    activeFlag
      ? flagBannerMeta(flagStatusOf(activeFlag), activeFlag.note || '', activeFlag.agent_note || '')
      : { show: false, tone: 'warn' as const, label: '', text: '', actionLabel: '' },
  );
  const clipHasTranslation = $derived(
    Boolean(
      cueClip.value &&
        Object.values(cueClip.value.translations).some((item) => item.text.trim()),
    ),
  );
  const clipBodyText = $derived(
    cueClip.value ? cueClip.value.text.replace(/\s+/g, ' ').trim() : '',
  );
  const hasTrack = $derived(Boolean(app.translations[app.trackLang]));
  let moreOpen = $state(false);
  const canResplitHere = $derived(
    moreOpen && play.selected >= 0 && resplitPlanFor([], null, play.selected).ok,
  );
  let moreBtnEl = $state<HTMLButtonElement | null>(null);
  let moreMenuEl = $state<HTMLDivElement | null>(null);
  let extractModalOpen = $state(false);

  function closeMoreMenu(refocus = false) {
    if (!moreOpen) return;
    moreOpen = false;
    if (refocus) moreBtnEl?.focus();
  }

  function runMoreAction(action: () => void) {
    closeMoreMenu(false);
    action();
  }

  $effect(() => {
    if (!moreOpen) return;
    void tick().then(() => {
      if (moreOpen) moreMenuEl?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus();
    });
  });

  function onMoreMenuKey(e: KeyboardEvent) {
    if (!moreOpen) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closeMoreMenu(true);
      return;
    }
    if (e.key === 'Tab') {
      closeMoreMenu(false);
      return;
    }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    e.stopPropagation();
    const items = [...(moreMenuEl?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])];
    if (!items.length) return;
    const at = items.indexOf(document.activeElement as HTMLButtonElement);
    const next =
      e.key === 'ArrowDown'
        ? (at + 1) % items.length
        : (at - 1 + items.length) % items.length;
    items[next]?.focus();
  }
  const langName = $derived(trackLangLabel(app.trackLang));
  const trackModeOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    {
      value: 'target',
      label: '译文',
      disabled: !hasTrack,
      title: hasTrack ? '只显示译文' : '还没有译文',
    },
    {
      value: 'both',
      label: '双语',
      disabled: !hasTrack,
      title: hasTrack ? '原文 + 译文上下两行' : '还没有译文',
    },
  ]);

  let draft = $state('');
  let draftTr = $state('');
  let syncKey = $state('');
  let flagNoteExpanded = $state(false);
  let sourceEl = $state<HTMLTextAreaElement | null>(null);
  let targetEl = $state<HTMLTextAreaElement | null>(null);
  let pendingSourceKey = '';
  let pendingTargetKey = '';

  $effect(() => {
    void play.selected;
    flagNoteExpanded = false;
  });

  const sourceDirty = $derived(Boolean(cue && app.track !== 'target' && draft !== cue.text));
  const targetDirty = $derived(
    Boolean(cue && app.track !== 'source' && draftTr !== translationAt(play.selected)),
  );
  const isDirty = $derived(sourceDirty || targetDirty);

  const srcMetrics = $derived(cueInlineMetrics(draft, cueDuration));
  const trMetrics = $derived(cueInlineMetrics(draftTr, cueDuration, app.trackLang));

  let seenEditNonce = play.editNonce;
  $effect(() => {
    const nonce = play.editNonce;
    if (nonce === seenEditNonce) return;
    seenEditNonce = nonce;
    void tick().then(() => {
      const el = app.track === 'target' ? targetEl : sourceEl;
      el?.focus();
      el?.select();
    });
  });

  $effect(() => {
    const idx = play.selected;
    const c = app.cues[idx];
    if (!c) return;
    const key = `${idx}:${app.track}:${app.trackLang}:${app.cuesRevision}:${app.translationsRevision}`;
    if (key === syncKey) return;
    syncKey = key;
    draft = c.text;
    draftTr = translationAt(idx);
  });

  async function commit() {
    if (!cue) return;
    const index = play.selected;
    const nextSource = draft;
    const nextTarget = draftTr;
    const sourceChanged = nextSource !== cue.text;
    const targetChanged = nextTarget !== translationAt(index);

    if (app.track === 'source') {
      if (sourceChanged) await commitSource(index, nextSource);
      return;
    }
    if (app.track === 'target') {
      if (targetChanged) await commitTarget(index, nextTarget);
      return;
    }
    if (sourceChanged) await commitSource(index, nextSource);
    if (targetChanged) await commitTarget(index, nextTarget);
  }

  async function commitSource(index: number, text: string) {
    const key = `${cueIdAt(index)}:${text}`;
    if (pendingSourceKey === key) return;
    pendingSourceKey = key;
    try {
      await updateCue(index, { text });
    } finally {
      if (pendingSourceKey === key) pendingSourceKey = '';
    }
  }

  function cueIdAt(index: number): string {
    const c = app.cues[index];
    return c && c.id ? c.id : `#${index}`;
  }

  async function commitTarget(index: number, text: string) {
    const key = `${app.trackLang}:${cueIdAt(index)}:${text}`;
    if (pendingTargetKey === key) return;
    pendingTargetKey = key;
    try {
      await updateTranslation(index, text);
    } finally {
      if (pendingTargetKey === key) pendingTargetKey = '';
    }
  }

  function revertDraft() {
    if (!cue) return;
    draft = cue.text;
    draftTr = translationAt(play.selected);
  }

  onMount(() => registerCueDraftCommit(commit));

  function remove() {
    if (!cue) return;
    requestCueDelete();
  }

  async function flattenSource() {
    if (!cue) return;
    const flat = flattenNewlines(draft);
    if (!flat.newlines || flat.text === draft) return;
    draft = flat.text;
    await updateCue(play.selected, { text: flat.text });
    toast('原文已合为单行（⌘Z 可撤回）');
  }

  async function flattenTarget() {
    if (!cue) return;
    const flat = flattenNewlines(draftTr);
    if (!flat.newlines || flat.text === draftTr) return;
    draftTr = flat.text;
    await updateTranslation(play.selected, flat.text);
    toast('译文已合为单行（⌘Z 可撤回）');
  }

  async function aiTranslate() {
    const index = play.selected;
    if (!cue) return;
    if (sourceDirty) await commitSource(index, draft);
    const text = await requestCueTranslation(index, app.trackLang);
    if (!text || play.selected !== index) return;
    draftTr = text;
    await commitCueTranslation(index, text);
  }
</script>

<!-- 顶部 32px 单行轨控条 -->
<div class="display-row">
  <SegmentedControl
    options={trackModeOptions}
    value={app.track}
    size="sm"
    ariaLabel="字幕显示模式"
    onchange={(v) => setTrackMode(v as 'source' | 'target' | 'both')}
  />
  <TrackBar />
</div>

{#snippet sourceHeader()}
  <div class="edit-label first">
    <span>原文</span>
    <div class="edit-metrics">
      {#if srcMetrics.chars > 0}
        <span
          class="metric-pill"
          class:warn={srcMetrics.tone === 'warn'}
          class:error={srcMetrics.tone === 'error'}
          title={`阅读速度 ${srcMetrics.cps.toFixed(1)} 字/秒（推荐上限 ${srcMetrics.warnLimit}，明显超速 ${srcMetrics.errorLimit}）`}
        >
          {#if srcMetrics.tone === 'ok'}
            {srcMetrics.chars}字
          {:else}
            {srcMetrics.chars}字 · {srcMetrics.cps.toFixed(1)}字/s
          {/if}
        </span>
      {/if}
    </div>
  </div>
{/snippet}

{#snippet sourceFooter()}
  {#if srcMetrics.hasNewline}
    <div class="field-quick-bar">
      <MacButton
        variant="ghost"
        size="sm"
        class="flat-btn"
        onmousedown={(e) => e.preventDefault()}
        onclick={flattenSource}
        title="去掉句内硬换行合并为单行（⌘Z 可撤回）"
      >
        合为单行
      </MacButton>
    </div>
  {/if}
{/snippet}

{#snippet translateHeader(isFirst: boolean)}
  <div class="edit-label" class:first={isFirst}>
    <span>译文 · {langName}</span>
    <div class="edit-metrics">
      {#if trMetrics.chars > 0}
        <span
          class="metric-pill"
          class:warn={trMetrics.tone === 'warn'}
          class:error={trMetrics.tone === 'error'}
          title={`译文阅读速度 ${trMetrics.cps.toFixed(1)} 字/秒（推荐上限 ${trMetrics.warnLimit}，明显超速 ${trMetrics.errorLimit}）`}
        >
          {#if trMetrics.tone === 'ok'}
            {trMetrics.chars}字
          {:else}
            {trMetrics.chars}字 · {trMetrics.cps.toFixed(1)}字/s
          {/if}
        </span>
        <span class="metric-sep" aria-hidden="true"></span>
      {/if}
      {#if cue?.text.trim() && !hasStyleDiff(play.selected)}
        <IconButton
          class="style-star"
          label="记入风格库"
          hint="⌘↵ 提交"
          onclick={() => openStyleCapture()}
          data-style-capture
        >
          <Icon name="star" size={11} />
        </IconButton>
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        class="ai-btn"
        onclick={aiTranslate}
        disabled={cueTranslate.busy}
        title="用本地单句模型翻这一条并写入译文轨（⌘Z 可撤销）"
      >
        <Icon name="sparkle" size={11} />
        {#if cueTranslate.busy && cueTranslate.index === play.selected}
          正在译…
        {:else if translationAt(play.selected)}
          AI 重译
        {:else}
          AI 补译
        {/if}
      </MacButton>
    </div>
  </div>
{/snippet}

{#snippet translateFooter()}
  {#if trMetrics.hasNewline || (cue?.text.trim() && hasStyleDiff(play.selected))}
    <div class="field-quick-bar">
      {#if trMetrics.hasNewline}
        <MacButton
          variant="ghost"
          size="sm"
          class="flat-btn"
          onmousedown={(e) => e.preventDefault()}
          onclick={flattenTarget}
          title="去掉译文句内硬换行合并为单行（⌘Z 可撤回）"
        >
          合为单行
        </MacButton>
      {/if}
      {#if cue?.text.trim() && hasStyleDiff(play.selected)}
        <MacButton
          variant="ghost"
          size="sm"
          class="style-capture-btn"
          data-style-capture
          onclick={() => openStyleCapture()}
          title="把「AI 初译 vs 你改后的译文」记入风格样本"
        >
          <Icon name="star" size={11} />
          记入风格库
        </MacButton>
      {/if}
    </div>
  {/if}
  {#if cueTranslate.error && cueTranslate.index === play.selected}
    <div class="edit-hint">{cueTranslate.error}</div>
  {:else if isTranslationStale(play.selected)}
    <div class="edit-hint">这一条的原文改过了，译文可能需要同步</div>
  {:else if !translationAt(play.selected)}
    <div class="edit-hint">这条还没有译文（局部转写新加进来的句子）</div>
  {/if}
{/snippet}

<!-- 当前句精修卡：顶行（时间码 + 轻动作）+ 编辑区 + 底栏听觉对照坞 -->
<div class="cue-card">
  {#if cue}
    <div class="cue-tc-row">
      <b class="cue-idx">#{play.selected + 1}</b>
      <span
        class="cue-tc"
        title={`${tc(cue.start)} → ${tc(cue.end)} · 时长 ${cueDuration.toFixed(2)}s`}
        data-cue-time
      >
        {formatCompactCueRange(cue.start, cue.end)}
      </span>
      <span class="cue-dur">{cueDuration.toFixed(1)}s</span>
      <div class="cue-head-acts">
        <IconButton
          class="focus-cue"
          label="在波形上聚焦这一句"
          hint="69×"
          onclick={() => focusRange(cue.start, cue.end)}
        >
          <Icon name="target" size={12} />
        </IconButton>
        <IconButton
          class={`flag-toggle${flagBanner.tone === 'ok' ? ' flag-ok' : flagBanner.tone === 'bad' ? ' flag-bad' : ''}`}
          active={currentIsFlagged()}
          disabled={flagFilter.busy}
          label={flagTitle(currentIsFlagged())}
          data-flag-toggle
          onclick={(e) => {
            const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
            void toggleCurrentFlag({ x: rect.right - 220, y: rect.bottom + 6 });
          }}
        >
          <Icon name="flag" size={11} />
        </IconButton>
        <PopoverControl
          bind:open={moreOpen}
          align="right"
          width={216}
          panelClass="cue-more-menu"
          ariaLabel="当前句更多操作"
        >
          {#snippet trigger({ open: isOpen, toggle })}
            <IconButton
              class="cue-more-trigger"
              size="sm"
              active={isOpen}
              label="更多操作"
              hint="复制、导出片段、截取音色或删除"
              ariaHaspopup="menu"
              ariaExpanded={isOpen}
              onclick={toggle}
            >
              <Icon name="more" size={13} />
            </IconButton>
          {/snippet}
          {#snippet children()}
            <div
              class="cm-menu"
              role="menu"
              tabindex="-1"
              bind:this={moreMenuEl}
              onkeydown={onMoreMenuKey}
            >
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                data-copy-cue
                onclick={() => runMoreAction(() => void copySelectedCue())}
              >
                <Icon name="copy" size={12} />
                <span class="cm-label">复制当前句</span>
                <span class="cm-key">{formatCombo(comboOf('review.copyCue'))}</span>
              </button>
              {#if cueClip.value}
                <button
                  type="button"
                  class="cm-item"
                  role="menuitem"
                  onclick={() => runMoreAction(() => void pasteCueAtPlayhead())}
                >
                  <Icon name="paste" size={12} />
                  <span class="cm-label">粘贴到播放头</span>
                  <span class="cm-key">{formatCombo(comboOf('review.pasteCue'))}</span>
                </button>
              {/if}
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                data-resplit-cue
                disabled={!canResplitHere}
                title={canResplitHere ? '在播放头位置把本句拆成两句' : '把播放头移到本句内部后可用'}
                onclick={() =>
                  runMoreAction(() => void triggerResplitAtPlayhead([], null, undefined, play.selected))}
              >
                <Icon name="split" size={12} />
                <span class="cm-label">在播放头重断为两句</span>
                <span class="cm-key">{formatCombo(comboOf('review.resplitAtPlayhead'))}</span>
              </button>
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                data-export-clip
                disabled={clipBusy.index >= 0}
                onclick={() => runMoreAction(() => void exportCueAudioClip(play.selected))}
              >
                <Icon name="export" size={12} />
                <span class="cm-label">导出音频片段（WAV）</span>
              </button>
              <button
                type="button"
                class="cm-item"
                role="menuitem"
                disabled={!app.media}
                onclick={() => runMoreAction(() => (extractModalOpen = true))}
              >
                <Icon name="mic" size={12} />
                <span class="cm-label">截取建克隆音色</span>
              </button>
              <div class="cm-sep" role="separator"></div>
              <button
                type="button"
                class="cm-item danger"
                role="menuitem"
                data-cue-delete
                onclick={() => runMoreAction(remove)}
              >
                <Icon name="trash" size={12} />
                <span class="cm-label">删除此句</span>
                <span class="cm-key">可 ⌘Z</span>
              </button>
            </div>
          {/snippet}
        </PopoverControl>
      </div>
    </div>

    {#if flagBanner.show}
      <div
        class="cue-flag-banner"
        class:ok={flagBanner.tone === 'ok'}
        class:bad={flagBanner.tone === 'bad'}
        role="status"
      >
        <i class="cfb-dot" aria-hidden="true"></i>
        <b class="cfb-label">{flagBanner.label}</b>
        <span
          class="cfb-text"
          class:expanded={flagNoteExpanded}
          role="button"
          tabindex="0"
          aria-expanded={flagNoteExpanded}
          title={flagBanner.text}
          onclick={() => (flagNoteExpanded = !flagNoteExpanded)}
          onkeydown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              e.stopPropagation();
              flagNoteExpanded = !flagNoteExpanded;
            }
          }}
        >
          {flagBanner.text}
        </span>
        <MacButton
          variant="ghost"
          size="sm"
          class="cfb-accept"
          disabled={flagFilter.busy}
          onclick={() => void toggleCurrentFlag()}
          title={flagBanner.tone === 'ok'
            ? '验收并取消当前句的疑难标记（⌘Z 可撤回）'
            : '取消当前句的疑难标记（⌘Z 可撤回）'}
        >
          {flagBanner.actionLabel}
        </MacButton>
      </div>
    {/if}

    {#if app.track === 'source'}
      {@render sourceHeader()}
      <textarea
        class="cue-text"
        bind:this={sourceEl}
        bind:value={draft}
        onblur={commit}
        onmouseup={(e) => noteSelection(e.currentTarget)}
        onkeyup={(e) => noteSelection(e.currentTarget)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
      {@render sourceFooter()}
    {:else if app.track === 'target'}
      {@render translateHeader(true)}
      <textarea
        class="cue-text sub"
        bind:this={targetEl}
        bind:value={draftTr}
        onblur={commit}
        onmouseup={(e) => noteSelection(e.currentTarget)}
        onkeyup={(e) => noteSelection(e.currentTarget)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
      {@render translateFooter()}
    {:else}
      {@render sourceHeader()}
      <textarea
        class="cue-text"
        bind:this={sourceEl}
        bind:value={draft}
        onblur={commit}
        onmouseup={(e) => noteSelection(e.currentTarget)}
        onkeyup={(e) => noteSelection(e.currentTarget)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
      {@render sourceFooter()}
      {@render translateHeader(false)}
      <textarea
        class="cue-text sub"
        bind:this={targetEl}
        bind:value={draftTr}
        onblur={commit}
        onmouseup={(e) => noteSelection(e.currentTarget)}
        onkeyup={(e) => noteSelection(e.currentTarget)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
      {@render translateFooter()}
    {/if}

    {#if isDirty}
      <div class="dirty-bar" role="status">
        <span class="dirty-note">未保存</span>
        <div class="dirty-acts">
          <MacButton
            variant="ghost"
            size="sm"
            class="dirty-revert"
            onmousedown={(e) => e.preventDefault()}
            onclick={revertDraft}
            title="放弃未提交修改，恢复当前已保存文本"
          >
            还原
          </MacButton>
          <MacButton
            variant="primary"
            size="sm"
            class="commit"
            onmousedown={(e) => e.preventDefault()}
            onclick={commit}
            title="保存修改并写入历史（失焦或 ⌘↵ 自动保存）"
          >
            保存 ⌘↵
          </MacButton>
        </div>
      </div>
    {/if}

    <!-- 卡片内底栏：纯净听觉对照坞（原声 + 朗读 + 引擎音色速切） -->
    <div class="cue-dock cue-actions">
      <div class="tts-slot">
        <TtsControls index={play.selected} />
      </div>
    </div>
  {:else}
    <div class="cue-empty">
      {#if app.cues.length}
        未选中字幕，点选左侧任意一句或按 ↓ 选择。
      {:else}
        还没有字幕。到「转写」跑一次，或在音轨上右键添加一条。
      {/if}
    </div>
  {/if}
</div>

{#if cue}
  <ReviewAssistant index={play.selected} text={cue.text} {isDirty} />
{/if}

{#if cueClip.value}
  <div class="clip-strip" aria-label="字幕剪贴板">
    <span class="clip-ico" aria-hidden="true"><Icon name="paste" size={12} /></span>
    <span class="clip-text" title={cueClip.value.text}>{clipBodyText}</span>
    <span class="clip-dur">{cueClip.value.duration.toFixed(2)}s</span>
    {#if clipHasTranslation}
      <span class="clip-tr" title="含译文快照">译</span>
    {/if}
    <MacButton
      variant="ghost"
      size="sm"
      class="clip-paste"
      data-paste-cue
      onclick={() => pasteCueAtPlayhead()}
      title={`粘贴到当前播放头（${formatCombo(comboOf('review.pasteCue'))}）`}
    >
      粘贴
    </MacButton>
    <IconButton
      class="clip-clear"
      label="清空字幕剪贴板"
      onclick={clearCueClip}
    >
      <Icon name="close" size={10} />
    </IconButton>
  </div>
{/if}

<TtsManagerModal
  open={extractModalOpen}
  cueIndex={play.selected}
  initialAction="extract"
  onclose={() => (extractModalOpen = false)}
/>

<style>
  /* 顶部 32px 单行轨控条 */
  .display-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 32px;
    margin-top: 0;
  }

  /* 当前句精修卡 = --surface 圆角分组卡 */
  .cue-card {
    margin-top: var(--sp-2);
    padding: var(--sp-2) var(--sp-3) var(--sp-2);
    background: var(--surface);
    border: 0;
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
  }
  .cue-tc-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .cue-idx {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-weight: 600;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cue-tc {
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
  }
  .cue-dur {
    flex: 0 0 auto;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
    background: var(--fill);
    padding: 1px var(--sp-1);
    border-radius: 4px;
    font-variant-numeric: tabular-nums;
  }
  .cue-head-acts {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    margin-left: auto;
  }
  .cue-head-acts :global(.flag-toggle.ui-btn-active) {
    color: var(--warn);
    background: var(--warn-soft);
    border-color: color-mix(in srgb, var(--warn) 30%, transparent);
  }
  .cue-head-acts :global(.flag-toggle.ui-btn-active:hover:not(:disabled)) {
    color: var(--warn);
    background: color-mix(in srgb, var(--warn) 22%, transparent);
    border-color: color-mix(in srgb, var(--warn) 38%, transparent);
  }
  .cue-head-acts :global(.flag-toggle.flag-ok.ui-btn-active) {
    color: var(--success);
    background: color-mix(in srgb, var(--success) 13%, transparent);
    border-color: color-mix(in srgb, var(--success) 30%, transparent);
  }
  .cue-head-acts :global(.flag-toggle.flag-ok.ui-btn-active:hover:not(:disabled)) {
    color: var(--success);
    background: color-mix(in srgb, var(--success) 20%, transparent);
    border-color: color-mix(in srgb, var(--success) 38%, transparent);
  }
  .cue-head-acts :global(.flag-toggle.flag-bad.ui-btn-active) {
    color: var(--danger);
    background: var(--danger-soft);
    border-color: color-mix(in srgb, var(--danger) 30%, transparent);
  }
  .cue-head-acts :global(.flag-toggle.flag-bad.ui-btn-active:hover:not(:disabled)) {
    color: var(--danger);
    background: color-mix(in srgb, var(--danger) 20%, transparent);
    border-color: color-mix(in srgb, var(--danger) 38%, transparent);
  }
  .cm-menu {
    display: flex;
    flex-direction: column;
    gap: 1px;
    outline: none;
  }
  .cm-item {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
    padding: 5px var(--sp-2);
    border: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    text-align: left;
    cursor: pointer;
  }
  .cm-item:hover:not(:disabled),
  .cm-item:focus-visible:not(:disabled) {
    background: var(--accent);
    color: var(--on-accent);
    outline: none;
  }
  .cm-item:hover:not(:disabled) .cm-key,
  .cm-item:focus-visible:not(:disabled) .cm-key {
    color: color-mix(in srgb, var(--on-accent) 82%, transparent);
  }
  .cm-item.danger {
    color: var(--danger);
  }
  .cm-item.danger:hover:not(:disabled),
  .cm-item.danger:focus-visible:not(:disabled) {
    background: var(--danger);
    color: var(--on-accent);
  }
  .cm-item:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }
  .cm-label {
    flex: 1 1 auto;
    min-width: 0;
    white-space: nowrap;
  }
  .cm-key {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .cm-sep {
    height: 0.5px;
    margin: var(--sp-1) var(--sp-2);
    background: var(--line);
  }

  /* 疑难句 / Agent 备注内联条（支持两行展示与点击展开全文） */
  .cue-flag-banner {
    margin-top: var(--sp-1);
    min-height: 30px;
    padding: 3px 6px 3px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    display: flex;
    align-items: flex-start;
    gap: 6px;
    min-width: 0;
    font-size: var(--fs-label);
  }
  .cue-flag-banner.ok {
    background: color-mix(in srgb, var(--success) 13%, transparent);
    color: var(--success);
  }
  .cue-flag-banner.bad {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .cfb-dot {
    flex: 0 0 6px;
    width: 6px;
    height: 6px;
    margin-top: 9px;
    border-radius: 50%;
    background: currentColor;
  }
  .cfb-label {
    flex: 0 0 auto;
    padding: var(--sp-1) 0;
    line-height: 16px;
    font-weight: 600;
    white-space: nowrap;
  }
  .cfb-text {
    flex: 1 1 auto;
    min-width: 0;
    margin: var(--sp-1) 0;
    padding: 0;
    line-height: 16px;
    color: var(--ink-2);
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    overflow: hidden;
    white-space: normal;
    word-break: break-word;
    cursor: pointer;
  }
  .cfb-text.expanded {
    -webkit-line-clamp: unset;
    display: block;
  }
  .cue-flag-banner :global(.cfb-accept) {
    flex: 0 0 auto;
    align-self: flex-start;
    white-space: nowrap;
  }

  .edit-label {
    margin: var(--sp-2) 0 0;
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .edit-label > span {
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .edit-label.first {
    margin-top: var(--sp-1);
  }
  .edit-metrics {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .metric-pill {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .metric-pill.warn {
    color: var(--warn);
    font-weight: 600;
    padding: 0 5px;
    border-radius: 4px;
    background: var(--warn-soft);
  }
  .metric-pill.error {
    color: var(--danger);
    font-weight: 600;
    padding: 0 5px;
    border-radius: 4px;
    background: var(--danger-soft);
  }
  .metric-sep {
    width: 1px;
    height: 11px;
    background: var(--line);
    flex: 0 0 auto;
  }
  .edit-metrics :global(.ai-btn) {
    gap: var(--sp-1);
    padding: 0 7px;
    border: 1px solid var(--line);
    background: var(--fill);
    color: var(--ink-2);
  }
  .edit-metrics :global(.ai-btn:hover:not(:disabled)) {
    border-color: color-mix(in srgb, var(--accent) 28%, transparent);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .field-quick-bar {
    margin-top: var(--sp-1);
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .field-quick-bar :global(.flat-btn) {
    border: 1px solid color-mix(in srgb, var(--warn) 36%, transparent);
    background: var(--warn-soft);
    color: var(--warn);
    white-space: nowrap;
  }
  .field-quick-bar :global(.flat-btn:hover:not(:disabled)) {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
    color: var(--warn);
  }
  .field-quick-bar :global(.style-capture-btn) {
    gap: var(--sp-1);
    border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
    background: var(--accent-soft);
    color: var(--accent-text);
    white-space: nowrap;
  }
  .field-quick-bar :global(.style-capture-btn:hover:not(:disabled)) {
    background: color-mix(in srgb, var(--accent) 18%, transparent);
    border-color: color-mix(in srgb, var(--accent) 34%, transparent);
    color: var(--accent-text);
  }

  .cue-text {
    display: block;
    width: 100%;
    margin-top: var(--sp-1);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    padding: 6px 9px;
    font: inherit;
    font-family: var(--font-cue);
    font-size: var(--fs-cue-inspector);
    font-weight: 550;
    line-height: var(--lh-cue-inspector);
    letter-spacing: 0.01em;
    color: var(--ink);
    resize: none;
    field-sizing: content;
    min-height: 58px;
    max-height: 180px;
    overflow-y: auto;
    user-select: text;
    outline: none;
    transition:
      border-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .cue-text.sub {
    font-family: var(--font-sans);
    font-size: 15px;
    font-weight: 400;
    line-height: 22px;
    color: var(--ink-2);
    min-height: 48px;
  }
  .cue-text:hover {
    background: var(--input-bg-hover);
  }
  .cue-text:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .edit-hint {
    margin-top: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--warn);
  }
  .edit-metrics :global(.style-star) {
    flex: 0 0 auto;
  }
  .edit-metrics :global(.style-star:hover:not(:disabled)) {
    color: var(--accent-text);
    background: var(--accent-soft);
  }

  /* 仅 dirty 时浮现的保存 / 还原条 */
  .dirty-bar {
    margin-top: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .dirty-note {
    font-size: var(--fs-label);
    color: var(--accent-text);
    font-weight: 500;
  }
  .dirty-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }

  .cue-empty {
    padding: var(--sp-1) 0;
    font-size: var(--fs-sm);
    line-height: 1.6;
    color: var(--ink-3);
  }

  /* 卡片内底栏：听觉对照坞（单行不折行、与卡片自然贴合） */
  .cue-dock {
    display: flex;
    align-items: center;
    flex-wrap: nowrap;
    gap: var(--sp-1);
    margin-top: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
    min-width: 0;
  }
  .tts-slot {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
  }

  /* 翻新字幕剪贴板：统一 --surface 紧凑卡片条，下沉至复核与判定下方 */
  .clip-strip {
    margin-top: var(--sp-2);
    height: 36px;
    padding: 0 6px 0 10px;
    border: 0;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card), inset 2px 0 0 var(--accent-line);
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    min-width: 0;
  }
  .clip-ico {
    flex: 0 0 auto;
    display: inline-flex;
    color: var(--accent-text);
  }
  .clip-text {
    flex: 1 1 auto;
    min-width: 0;
    font-family: var(--font-cue);
    font-size: var(--fs-sm);
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .clip-dur {
    flex: 0 0 auto;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--fill);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .clip-tr {
    flex: 0 0 18px;
    height: 18px;
    border-radius: 4px;
    background: var(--accent-soft);
    color: var(--accent-text);
    display: grid;
    place-items: center;
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .clip-strip :global(.clip-paste) {
    flex: 0 0 auto;
    color: var(--accent-text);
    white-space: nowrap;
  }
  .clip-strip :global(.clip-clear) {
    flex: 0 0 auto;
  }
</style>
