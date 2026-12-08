<script lang="ts">
  /**
   * 右侧检查器的「当前条目」页（Phase 4 重构版）：
   *
   * 1. 顶部 32px 单行轨控条：`[ 原文 | 译文 | 双语 ]` + `TrackBar`（隐藏单轨 `zh-Hans`，
   *    全同步时静默，仅在待译/原文已改时显轻胶囊，其余收进 `⋯` 菜单）；
   * 2. 当前句编辑卡片：点击时间码或「微调」可展开起止 ±0.1s / 设为播放头 / 贴齐邻句；
   *    原文/译文角标实时展示字数与 CPS，检测到 `\n` 自动浮现「合为单行」；
   *    常态隐藏大号灰掉的「更新此行」按钮，仅 dirty 时浮现轻量「保存 ⌘↵ / 还原」条；
   * 3. 单行高频操作栏：试听 / 聚焦 / 切分 / 复制 / 删除 + 轻量 TTS 朗读控件；
   * 4. 底部纠偏助手默认收折为 36px 紧凑条，有 B 版差异或 AI 判定记录时自动展开。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, SegmentedControl, type SegmentOption } from '../ui';
  import ReviewAssistant from './ReviewAssistant.svelte';
  import TtsControls from './TtsControls.svelte';
  import TrackBar from './TrackBar.svelte';
  import {
    acceptCueTranslation,
    clearCueTranslate,
    cueTranslate,
    requestCueTranslation,
  } from '../../lib/cueTranslate.svelte';
  import {
    app,
    applyCueTimes,
    deleteCue,
    focusRange,
    isTranslationStale,
    play,
    previewRange,
    setTrackMode,
    splitCueAt,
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
  import { clipSummary } from '../../lib/cueClip';
  import { alignCueEnd, alignCueStart } from '../../lib/cueEdit';
  import {
    cueInlineMetrics,
    nudgeCueEnd,
    nudgeCueStart,
    snapCueEndToNext,
    snapCueStartToPrev,
    trackLangLabel,
  } from '../../lib/cueTimeNudge';
  import { flattenNewlines } from '../../lib/punctuation';
  import { chooseSplitTime } from '../../lib/timelineQa';
  import { tc, tcShort } from '../../lib/time';
  import { comboOf, formatCombo } from '../../lib/shortcuts.svelte';
  import { registerCueDraftCommit } from '../../lib/cueDraftCommit';
  import {
    clipBusy,
    clipResult,
    exportCueAudioClip,
    revealClip,
  } from '../../lib/audioClip.svelte';
  import {
    currentFlagCount,
    currentIsFlagged,
    flagFilter,
    toggleCurrentFlag,
  } from '../../lib/reviewFlags.svelte';
  import { clipSummaryLabel, flagTitle } from '../../lib/reviewFlags';

  const cue = $derived(app.cues[play.selected] ?? null);
  const cueDuration = $derived(cue ? Math.max(0, cue.end - cue.start) : 0);
  const hasTrack = $derived(Boolean(app.translations[app.trackLang]));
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
  let editingIndex = $state(-1);
  let aiDraft = $state('');
  let aiModel = $state('');
  let syncKey = $state('');
  let timeNudgeOpen = $state(false);
  let sourceEl = $state<HTMLTextAreaElement | null>(null);
  let targetEl = $state<HTMLTextAreaElement | null>(null);
  /** 上一次原文提交还没回包时记下 `id:text`，避免 blur 与 flush 双触发重复 PATCH。 */
  let pendingSourceKey = '';

  const sourceDirty = $derived(Boolean(cue && app.track !== 'target' && draft !== cue.text));
  const targetDirty = $derived(
    Boolean(cue && app.track !== 'source' && draftTr !== translationAt(play.selected)),
  );
  const isDirty = $derived(sourceDirty || targetDirty);

  const srcMetrics = $derived(cueInlineMetrics(draft, cueDuration));
  const trMetrics = $derived(cueInlineMetrics(draftTr, cueDuration, app.trackLang));
  const canSplit = $derived(Boolean(cue && chooseSplitTime(cue.start, cue.end, play.time) !== null));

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
    editingIndex = idx;
    draft = c.text;
    draftTr = translationAt(idx);
    aiDraft = '';
    aiModel = '';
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
      if (targetChanged) await updateTranslation(index, nextTarget);
      return;
    }
    if (sourceChanged) await commitSource(index, nextSource);
    if (targetChanged) {
      await updateTranslation(index, nextTarget);
      aiDraft = '';
      aiModel = '';
    }
  }

  /**
   * 提交原文。
   *
   * 2026-12-08：点波形时的「先提交后失焦」会同时触发两条路径——`blur()` 让
   * textarea 自己 `onblur={commit}`，以及 `flushCueDraft()` 直接调 `commit()`。
   * 两次按「文本是否变化」都能短路，但第一次的 `updateCue` 还没回包时 `cue.text`
   * 仍是旧值，第二次就会再发一遍 PATCH（一次编辑两步历史）。这里按「同一句的
   * 同一份文本」锁一次，回包前不重复提交；锁在回包后清掉，用户真的又改一版时
   * 仍然能提交。
   */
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

  function revertDraft() {
    if (!cue) return;
    draft = cue.text;
    draftTr = translationAt(play.selected);
    aiDraft = '';
    aiModel = '';
  }

  onMount(() => registerCueDraftCommit(commit));

  function remove() {
    if (!cue) return;
    deleteCue(play.selected);
    play.selected = Math.max(0, play.selected - 1);
  }

  async function splitCurrentCue() {
    if (!cue) return;
    await commit();
    const fresh = app.cues[play.selected];
    if (!fresh) return;
    const cutAt = chooseSplitTime(fresh.start, fresh.end, play.time);
    if (cutAt === null) {
      toast('这条字幕太短（不足 0.12 秒），无法切分', 'warn');
      return;
    }
    const atPlayhead =
      play.time > fresh.start + 0.05 &&
      play.time < fresh.end - 0.05 &&
      Math.abs(cutAt - play.time) < 0.02;
    await splitCueAt(play.selected, cutAt);
    if (!atPlayhead) {
      toast(`播放头不在本句内，已按中点 ${tc(cutAt)} 切分（⌘Z 可撤回）`);
    }
  }

  async function applyTimeAdjust(
    result: { ok: true; start: number; end: number } | { ok: false; reason: string },
    label: string,
  ) {
    if (!result.ok) {
      toast(result.reason, 'warn');
      return;
    }
    await applyCueTimes([{ index: play.selected, start: result.start, end: result.end }], label);
  }

  async function nudgeStart(delta: number) {
    if (!cue) return;
    const res = nudgeCueStart(cue, delta, Number(app.media?.duration ?? 0));
    await applyTimeAdjust(
      res,
      `微调第 #${play.selected + 1} 句起点（${delta > 0 ? '+' : ''}${delta.toFixed(1)}s）`,
    );
  }

  async function nudgeEnd(delta: number) {
    if (!cue) return;
    const res = nudgeCueEnd(cue, delta, Number(app.media?.duration ?? 0));
    await applyTimeAdjust(
      res,
      `微调第 #${play.selected + 1} 句终点（${delta > 0 ? '+' : ''}${delta.toFixed(1)}s）`,
    );
  }

  async function setStartToPlayhead() {
    if (!cue) return;
    const res = alignCueStart(cue, play.time, Number(app.media?.duration ?? 0));
    if (!res.ok) {
      toast(res.reason, 'warn');
      return;
    }
    await applyTimeAdjust(
      { ok: true, start: res.time, end: cue.end },
      `第 #${play.selected + 1} 句起点对齐播放头`,
    );
  }

  async function setEndToPlayhead() {
    if (!cue) return;
    const res = alignCueEnd(cue, play.time, Number(app.media?.duration ?? 0));
    if (!res.ok) {
      toast(res.reason, 'warn');
      return;
    }
    await applyTimeAdjust(
      { ok: true, start: cue.start, end: res.time },
      `第 #${play.selected + 1} 句终点对齐播放头`,
    );
  }

  async function snapStartPrev() {
    const res = snapCueStartToPrev(app.cues, play.selected);
    await applyTimeAdjust(res, `第 #${play.selected + 1} 句起点贴齐前句`);
  }

  async function snapEndNext() {
    const res = snapCueEndToNext(app.cues, play.selected);
    await applyTimeAdjust(res, `第 #${play.selected + 1} 句终点贴齐后句`);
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
    const text = await requestCueTranslation(index, app.trackLang);
    if (!text || play.selected !== index) return;
    draftTr = text;
    aiDraft = text;
    aiModel = cueTranslate.model;
  }

  async function acceptAiDraft() {
    const index = play.selected;
    if (!aiDraft || !draftTr.trim()) return;
    if (await acceptCueTranslation(index, draftTr)) {
      aiDraft = '';
      aiModel = '';
    }
  }

  function dismissAiDraft() {
    aiDraft = '';
    aiModel = '';
    clearCueTranslate();
  }
</script>

<!-- 顶部 32px 单行轨控条：左显示模式、右轨状态与操作（隐藏单轨 zh-Hans 下拉） -->
<div class="display-row">
  <SegmentedControl
    class="seg"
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
          {srcMetrics.chars}字 · {srcMetrics.cps.toFixed(1)}字/s
        </span>
      {/if}
      {#if srcMetrics.hasNewline}
        <button
          type="button"
          class="flat-btn"
          onmousedown={(e) => e.preventDefault()}
          onclick={flattenSource}
          title="去掉句内硬换行合并为单行（⌘Z 可撤回）"
        >
          合为单行
        </button>
      {/if}
    </div>
  </div>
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
          {trMetrics.chars}字 · {trMetrics.cps.toFixed(1)}字/s
        </span>
      {/if}
      {#if trMetrics.hasNewline}
        <button
          type="button"
          class="flat-btn"
          onmousedown={(e) => e.preventDefault()}
          onclick={flattenTarget}
          title="去掉译文句内硬换行合并为单行（⌘Z 可撤回）"
        >
          合为单行
        </button>
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        class="ai-btn"
        onclick={aiTranslate}
        disabled={cueTranslate.busy}
        title="用本地单句模型翻这一条：只填草稿，点「采纳」才保存（可 ⌘Z 撤回）"
      >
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
  {#if cueTranslate.error && cueTranslate.index === play.selected}
    <div class="edit-hint">{cueTranslate.error}</div>
  {:else if aiDraft}
    <div class="ai-draft">
      <span class="ai-tag">AI 草稿 · 未保存{aiModel ? ` · ${aiModel}` : ''}</span>
      <MacButton
        variant="ghost"
        size="sm"
        class="ai-link"
        onclick={acceptAiDraft}
        disabled={cueTranslate.busy}
      >
        采纳
      </MacButton>
      <MacButton variant="ghost" size="sm" class="ai-link muted" onclick={dismissAiDraft}>
        收起
      </MacButton>
    </div>
  {:else if isTranslationStale(play.selected)}
    <div class="edit-hint">这一条的原文改过了，译文可能需要同步</div>
  {:else if !translationAt(play.selected)}
    <div class="edit-hint">这条还没有译文（局部转写新加进来的句子）</div>
  {/if}
{/snippet}

<!-- 当前句卡片：可展开时间微调 + 实时字数/CPS/换行提示 + 脏态保存还原条 -->
<div class="cue-card">
  {#if cue}
    <div class="cue-tc-row">
      <b class="cue-idx">#{play.selected + 1}</b>
      <button
        type="button"
        class="cue-tc-btn"
        onclick={() => (timeNudgeOpen = !timeNudgeOpen)}
        title={`${tc(cue.start)} → ${tc(cue.end)} · ${cueDuration.toFixed(2)}s（点击展开或收起起止时间微调条）`}
        aria-expanded={timeNudgeOpen}
      >
        <span class="cue-tc">
          {cue.end >= 3600 ? tc(cue.start) : tcShort(cue.start)} → {cue.end >= 3600
            ? tc(cue.end)
            : tcShort(cue.end)} · {cueDuration.toFixed(2)}s
        </span>
      </button>
      <MacButton
        variant="ghost"
        size="sm"
        active={timeNudgeOpen}
        class="tc-toggle"
        onclick={() => (timeNudgeOpen = !timeNudgeOpen)}
        title="展开起止时间微调（±0.1s / 对齐播放头 / 贴齐邻句）"
        ariaExpanded={timeNudgeOpen}
      >
        微调
      </MacButton>
      <!-- 疑难标记：人工「待回听 / 低把握」。不改文本、不冒充模型置信度，
           只是用户自己的回顾待办；再点一次取消（⌘Z 可撤回）。 -->
      <MacButton
        variant={currentIsFlagged() ? 'secondary' : 'ghost'}
        size="sm"
        class="flag-toggle"
        active={currentIsFlagged()}
        onclick={() => void toggleCurrentFlag()}
        disabled={flagFilter.busy}
        title={flagTitle(currentIsFlagged())}
        ariaPressed={currentIsFlagged()}
        ariaLabel={currentIsFlagged() ? '取消疑难标记' : '标记为待回听'}
        data-flag-toggle
      >
        <Icon name="flag" size={11} />
        <span>{currentIsFlagged() ? '疑难' : '标记'}</span>
      </MacButton>
    </div>

    {#if currentFlagCount() > 0}
      <div class="flag-hint" data-flag-hint>
        <span class="flag-dot" aria-hidden="true"></span>
        <span>
          全片 {currentFlagCount()} 条疑难句
          {#if currentIsFlagged()}（这一条已标记）{/if}
        </span>
        <MacButton
          variant="ghost"
          size="sm"
          class="flag-export"
          onclick={() => void exportCueAudioClip(play.selected)}
          disabled={!currentIsFlagged() || clipBusy.index >= 0}
          title="把这一句的音频（含前后 0.5 秒留白）导出成无损 WAV 片段"
        >
          {clipBusy.index === play.selected ? '导出中…' : '导出片段'}
        </MacButton>
      </div>
    {/if}

    {#if timeNudgeOpen}
      <div class="tc-nudge" role="group" aria-label="起止时间微调">
        <div class="tc-nudge-row">
          <span class="tc-nudge-lbl">起点</span>
          <button type="button" class="tc-chip" onclick={() => nudgeStart(-0.1)} title="起点提前 0.1 秒">−0.1s</button>
          <button type="button" class="tc-chip" onclick={() => nudgeStart(0.1)} title="起点延后 0.1 秒">+0.1s</button>
          <button type="button" class="tc-chip" onclick={setStartToPlayhead} title="把起点设为当前播放头位置">播放头</button>
          <button type="button" class="tc-chip" onclick={snapStartPrev} title="把起点无缝贴齐到前一句终点">贴前句</button>
        </div>
        <div class="tc-nudge-row">
          <span class="tc-nudge-lbl">终点</span>
          <button type="button" class="tc-chip" onclick={() => nudgeEnd(-0.1)} title="终点提前 0.1 秒">−0.1s</button>
          <button type="button" class="tc-chip" onclick={() => nudgeEnd(0.1)} title="终点延后 0.1 秒">+0.1s</button>
          <button type="button" class="tc-chip" onclick={setEndToPlayhead} title="把终点设为当前播放头位置">播放头</button>
          <button type="button" class="tc-chip" onclick={snapEndNext} title="把终点无缝贴齐到后一句起点">贴后句</button>
        </div>
      </div>
    {/if}

    {#if app.track === 'source'}
      {@render sourceHeader()}
      <textarea
        class="cue-text"
        bind:this={sourceEl}
        bind:value={draft}
        onblur={commit}
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
    {:else if app.track === 'target'}
      {@render translateHeader(true)}
      <textarea
        class="cue-text sub"
        bind:this={targetEl}
        bind:value={draftTr}
        onblur={commit}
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
        onkeydown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void commit();
          }
        }}
        spellcheck="false"
        rows="2"
      ></textarea>
      {@render translateHeader(false)}
      <textarea
        class="cue-text sub"
        bind:this={targetEl}
        bind:value={draftTr}
        onblur={commit}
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

    {#if isDirty && !aiDraft}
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
            title="保存修改并写入历史（失焦或 ⌘↵ 也会自动保存）"
          >
            保存 ⌘↵
          </MacButton>
        </div>
      </div>
    {/if}
  {:else}
    <div class="cue-empty">还没有字幕。到「转写」跑一次，或在音轨上右键添加一条。</div>
  {/if}
</div>

{#if cue}
  <!-- 单行高频操作栏：试听 / 聚焦 / 切分 / 复制 / 删除 + 轻量 TTS 触发器 -->
  <div class="cue-actions">
    <MacButton
      variant="secondary"
      size="sm"
      class="listen-orig"
      onclick={() => previewRange(cue.start, cue.end)}
      title="试听原片这一句的原声（右侧喇叭为 TTS 朗读）"
    >
      <Icon name="play" size={11} /><span>试听</span>
    </MacButton>
    <MacButton
      variant="secondary"
      size="sm"
      class="focus-cue"
      onclick={() => focusRange(cue.start, cue.end)}
      title="在波形上聚焦放大这一句（69×）"
    >
      <Icon name="search" size={11} /><span>聚焦</span>
    </MacButton>
    <MacButton
      variant="secondary"
      size="sm"
      class="split-cue"
      onclick={splitCurrentCue}
      disabled={!canSplit}
      title="在播放头位置把本句一分为二（播放头不在本句内时按中点切分，⌘Z 可撤回）"
    >
      <Icon name="split" size={11} /><span>切分</span>
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      data-copy-cue
      onclick={() => copySelectedCue()}
      title={`复制这句的字幕文本与时长（${formatCombo(comboOf('review.copyCue'))}）`}
      ariaLabel="复制这句字幕"
    >
      <Icon name="copy" size={12} />
    </MacButton>
    <MacButton
      variant="destructive"
      size="sm"
      icon
      onclick={remove}
      title="删除此句"
      ariaLabel="删除此句"
    >
      <Icon name="trash" size={12} />
    </MacButton>
    <div class="tts-slot">
      <TtsControls index={play.selected} />
    </div>
  </div>
{/if}

{#if clipResult.path}
  <!-- 刚导出的音频片段：显示落盘路径，可一键在访达里定位（不自动上传任何地方）。 -->
  <div class="clip-file" aria-label="已导出的音频片段" data-clip-result>
    <Icon name="speaker" size={12} />
    <span class="clip-file-text" title={clipResult.path}>
      已导出 {clipResult.filename} · {clipSummaryLabel(clipResult.duration, clipResult.pad)}
    </span>
    <MacButton
      variant="ghost"
      size="sm"
      class="clip-reveal"
      onclick={() => revealClip()}
      title={`在访达中显示：${clipResult.path}`}
    >
      在访达中显示
    </MacButton>
  </div>
{/if}

{#if cueClip.value}
  <div class="clip-strip" aria-label="字幕剪贴板">
    <Icon name="paste" size={12} />
    <span class="clip-text" title={cueClip.value.text}>{clipSummary(cueClip.value)}</span>
    <MacButton
      variant="ghost"
      size="sm"
      class="clip-paste"
      data-paste-cue
      onclick={() => pasteCueAtPlayhead()}
      title={`在播放头新建一条（${formatCombo(comboOf('review.pasteCue'))}）`}
    >
      粘贴到播放头
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="clip-clear"
      onclick={clearCueClip}
      title="清空字幕剪贴板"
      ariaLabel="清空字幕剪贴板"
    >
      <Icon name="close" size={10} />
    </MacButton>
  </div>
{/if}

{#if cue}
  <ReviewAssistant index={play.selected} text={cue.text} />
{/if}

<style>
  /* 顶部 32px 单行轨控条 */
  .display-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 32px;
    margin-top: 0;
  }

  /* 当前句 = --surface 圆角分组卡 */
  .cue-card {
    margin-top: var(--sp-2);
    padding: var(--sp-2) var(--sp-3) var(--sp-3);
    background: var(--surface);
    border: 0;
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
  }
  .cue-tc-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .cue-idx {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-weight: 600;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cue-tc-btn {
    flex: 1 1 auto;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px var(--sp-1);
    border-radius: 4px;
    text-align: left;
    cursor: pointer;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    transition: background var(--dur-fast) var(--ease);
  }
  .cue-tc-btn:hover {
    background: var(--fill);
  }
  .cue-tc {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    white-space: nowrap;
  }
  .cue-tc-row :global(.tc-toggle) {
    flex: 0 0 auto;
    height: 22px;
    padding: 0 6px;
    font-size: 11px;
    color: var(--ink-3);
  }

  /* 可展开起止时间微调条 */
  .tc-nudge {
    margin-top: 6px;
    padding-top: 6px;
    border-top: 0.5px solid var(--line);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .tc-nudge-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .tc-nudge-lbl {
    flex: 0 0 28px;
    font-size: 11px;
    color: var(--ink-3);
    font-weight: 500;
  }
  .tc-chip {
    flex: 1 1 0;
    min-width: 0;
    height: 22px;
    padding: 0 var(--sp-1);
    border: 1px solid var(--well-line);
    border-radius: 4px;
    background: var(--well);
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    white-space: nowrap;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .tc-chip:hover {
    background: var(--well-hover);
    border-color: var(--line);
    color: var(--ink);
  }

  .edit-label {
    margin: var(--sp-2) 0 0;
    font-size: 11.5px;
    line-height: 16px;
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .edit-label.first {
    margin-top: 6px;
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
    font-size: 10.5px;
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .metric-pill.warn {
    color: var(--warn);
    font-weight: 600;
  }
  .metric-pill.error {
    color: var(--danger);
    font-weight: 600;
  }
  .flat-btn {
    appearance: none;
    border: 1px solid color-mix(in srgb, var(--warn) 36%, transparent);
    background: var(--warn-soft);
    color: var(--warn);
    height: 18px;
    padding: 0 5px;
    border-radius: 4px;
    font: inherit;
    font-size: 10.5px;
    font-weight: 500;
    line-height: 16px;
    cursor: pointer;
    white-space: nowrap;
  }
  .flat-btn:hover {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
  }

  .cue-text {
    display: block;
    width: 100%;
    margin-top: var(--sp-1);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    padding: 5px 9px;
    font: inherit;
    font-family: var(--font-cue);
    font-size: var(--fs-cue-inspector);
    font-weight: 550;
    line-height: var(--lh-cue-inspector);
    letter-spacing: 0.01em;
    color: var(--ink);
    resize: none;
    min-height: 60px;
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
    min-height: 50px;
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
    margin-top: 6px;
    font-size: 11.5px;
    color: var(--warn);
  }
  .cue-card :global(.ai-btn) {
    height: 20px;
    padding: 0 5px;
    font-size: 11px;
  }
  .ai-draft {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin-top: 6px;
    font-size: 12px;
    line-height: 16px;
  }
  .ai-tag {
    color: var(--accent-text);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .cue-card :global(.ai-link) {
    color: var(--accent-text);
    height: 20px;
    padding: 0 var(--sp-1);
    font-size: 12px;
  }
  .cue-card :global(.ai-link.muted) {
    color: var(--text-3);
  }

  /* 仅 dirty 时浮现的保存 / 还原条 */
  .dirty-bar {
    margin-top: var(--sp-2);
    padding-top: 6px;
    border-top: 0.5px solid var(--line);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .dirty-note {
    font-size: 11px;
    color: var(--accent-text);
    font-weight: 500;
  }
  .dirty-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .dirty-bar :global(.dirty-revert) {
    color: var(--ink-3);
    font-size: 11.5px;
  }
  .dirty-bar :global(.commit) {
    font-size: 11.5px;
  }

  .cue-empty {
    padding-top: var(--sp-1);
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--ink-3);
  }

  /* 单行高频操作栏：全员一行落在 316px 内，绝不折行 */
  .cue-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin-top: var(--sp-2);
    min-width: 0;
  }
  .cue-actions :global(.listen-orig),
  .cue-actions :global(.focus-cue),
  .cue-actions :global(.split-cue) {
    padding: 0 7px;
    gap: var(--sp-1);
    white-space: nowrap;
  }
  .tts-slot {
    margin-left: auto;
    display: flex;
    align-items: center;
    flex: 0 0 auto;
    position: relative;
  }

  /* 疑难标记条：一像素细线 + 一枚安静的点，不抢「当前句」的朱线。 */
  .flag-hint {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 6px;
    padding: var(--sp-1) 2px 0;
    font-size: 10.5px;
    line-height: 1.3;
    color: var(--ink-3);
    border-top: 0.5px solid var(--line-2);
  }
  .flag-dot {
    width: 5px;
    height: 5px;
    flex: 0 0 auto;
    border-radius: 50%;
    background: var(--warn);
  }
  .flag-hint :global(.flag-export) {
    margin-left: auto;
    font-size: 10.5px;
    padding: 0 6px;
    white-space: nowrap;
  }
  .cue-tc-row :global(.flag-toggle) {
    padding: 0 6px;
    gap: var(--sp-1);
    white-space: nowrap;
    color: var(--ink-3);
  }
  .cue-tc-row :global(.flag-toggle.on) {
    color: var(--warn);
    border-color: var(--warn-soft);
    background: var(--warn-soft);
  }

  .clip-file {
    margin-top: var(--sp-2);
    padding: var(--sp-2) 0;
    border-top: 0.5px solid var(--line-2);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 11px;
    color: var(--ink-3);
    min-width: 0;
  }
  .clip-file-text {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: 10.5px;
  }
  .clip-file :global(.clip-reveal) {
    flex: 0 0 auto;
    white-space: nowrap;
  }

  .clip-strip {
    margin-top: var(--sp-2);
    padding: var(--sp-2) 0;
    border: 0;
    border-top: 0.5px solid var(--line-2);
    border-radius: 0;
    background: transparent;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
    color: var(--text-2);
  }
  .clip-text {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .clip-strip :global(.clip-paste) {
    color: var(--accent-text);
  }
  .clip-strip :global(.clip-clear) {
    flex: 0 0 22px;
    width: 22px;
    height: 22px;
  }
</style>
