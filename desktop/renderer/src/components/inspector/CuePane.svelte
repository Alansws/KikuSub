<script lang="ts">
  /**
   * 右侧检查器的「当前条目」页（Phase 4 重构版）：
   *
   * 1. 顶部 32px 单行轨控条：`[ 原文 | 译文 | 双语 ]` + `TrackBar`（隐藏单轨 `zh-Hans`，
   *    全同步时静默，仅在待译/原文已改时显轻胶囊，其余收进 `⋯` 菜单）；
   * 2. 当前句编辑卡片：点击时间码或「微调」可展开起止 ±0.1s / 设为播放头 / 贴齐邻句；
   *    原文/译文角标实时展示字数与 CPS，检测到 `\n` 自动浮现「合为单行」；
   *    常态隐藏大号灰掉的「更新此行」按钮，仅 dirty 时浮现轻量「保存 ⌘↵ / 还原」条；
   * 3. 单行高频操作栏：试听 / 聚焦 / 导出片段 / 复制 / 删除 + 轻量 TTS 朗读控件
   *    （2026-12-09：切分按钮从这里撤掉——它与右键菜单里那条「切割字幕」重复，
   *    而且占掉了这一行最该给「导出片段」的位置，那个功能因此一直找不到入口）；
   * 4. 底部纠偏助手**默认展开**（2026-12-09），布局改为「标题条 + 可扫读的三版证据」。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, PopoverControl, SegmentedControl, type SegmentOption } from '../ui';
  import ReviewAssistant from './ReviewAssistant.svelte';
  import TtsControls from './TtsControls.svelte';
  import TrackBar from './TrackBar.svelte';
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
  import { clipSummary } from '../../lib/cueClip';
  import { cueInlineMetrics, trackLangLabel } from '../../lib/cueTimeNudge';
  import { hasStyleDiff, openStyleCapture } from '../../lib/styleMemory.svelte';
  import { flattenNewlines } from '../../lib/punctuation';
  import { tc, tcShort } from '../../lib/time';
  import { comboOf, formatCombo } from '../../lib/shortcuts.svelte';
  import { registerCueDraftCommit } from '../../lib/cueDraftCommit';
  import { requestCueDelete } from '../../lib/reviewDelete';
  import { clipBusy, exportCueAudioClip } from '../../lib/audioClip.svelte';
  import {
    currentFlagCount,
    currentIsFlagged,
    flagFilter,
    toggleCurrentFlag,
  } from '../../lib/reviewFlags.svelte';
  import { clipSummaryLabel, flagTitle } from '../../lib/reviewFlags';
  import { rememberSelection } from '../../lib/lexicon.svelte';

  /**
   * 记一次非空选区（个人词库收录面板要用它预填「词条」）。
   *
   * **必须提前记**：面板是被按钮 / 右键菜单打开的，那一刻焦点已经离开 `textarea`，
   * 再去读 `document.activeElement.selectionStart` 读到的永远是空。所以在这里
   * （`mouseup` / `keyup`）留一份 5 分钟内有效的快照；空选区的 `mouseup` 不清掉
   * 上一次的快照——用户可能先划词、再去点菜单。
   */
  function noteSelection(el: HTMLTextAreaElement | null) {
    if (!el) return;
    const picked = el.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0);
    if (picked.trim()) rememberSelection(picked);
  }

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
  let syncKey = $state('');
  let sourceEl = $state<HTMLTextAreaElement | null>(null);
  let targetEl = $state<HTMLTextAreaElement | null>(null);
  /** 上一次原文提交还没回包时记下 `id:text`，避免 blur 与 flush 双触发重复 PATCH。 */
  let pendingSourceKey = '';
  /** 译文同理：`lang:id:text`，消除同毫秒双 PATCH 与双步历史。 */
  let pendingTargetKey = '';

  const sourceDirty = $derived(Boolean(cue && app.track !== 'target' && draft !== cue.text));
  const targetDirty = $derived(
    Boolean(cue && app.track !== 'source' && draftTr !== translationAt(play.selected)),
  );
  const isDirty = $derived(sourceDirty || targetDirty);

  const srcMetrics = $derived(cueInlineMetrics(draft, cueDuration));
  const trMetrics = $derived(cueInlineMetrics(draftTr, cueDuration, app.trackLang));

  let moreOpen = $state(false);
  $effect(() => {
    void play.selected;
    moreOpen = false;
  });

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

  /**
   * 提交译文：与 `commitSource` 同一套防重入锁。
   *
   * 2026-12-14 现场日志：改完译文点波形 / 表行失焦时，`flushCueDraftForCanvas` 与
   * textarea 自身的 `onblur` 在同一毫秒各发一次 `PATCH /api/translations/...`，
   * 既制造重复请求又压了两步历史。回包前按 `lang:cueId:text` 锁住第二次。
   */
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

  /**
   * 删除当前句：**走核对台的同一条路径**（2026-12-14 / T1）。
   *
   * 旧实现自己 `deleteCue()` 后 `play.selected = Math.max(0, play.selected - 1)`：
   * 没 await（删第 0 句时下标仍是 0）、也没告诉核对台「刚删过一句」，于是删完按
   * `↓` 会从顶上来的下一句再往后跳一句。现在只发一个请求，判定与锚点记账都在
   * `ReviewView.deleteSelectedNow()` 里（`lib/reviewDelete.ts` 是那座桥）。
   */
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

  /**
   * AI 补译 / 重译：**结果直接落轨**（2026-12-11 用户要求「不要出现『未保存，采纳』
   * 的提示，直接落框……效果不好我直接撤销」）。
   *
   * 两处顺序是真的重要：
   * - **原文框有未保存改动时先提交原文再请求**：AI 的依据是原文，不落等于在翻旧句；
   * - 拿到结果后仍要复核 `play.selected`：请求期间用户点了别的句子，结果就作废
   *   （与「换片 / 改句」同一条既有口径），不能把 A 句的译文写进 B 句。
   */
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

<!-- 顶部 32px 单行轨控条：左显示模式、右轨状态与操作（隐藏单轨 zh-Hans 下拉） -->
<div class="display-row">
  <!-- §7 #7：旧的 `class="seg"` 挂在这里完全无效（app.css 的 `.seg` 只服务
       旧版 `.seg button`，而 SegmentedControl 用的是 `.ui-seg`）—— 一处历史残留，删掉。 -->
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
          {srcMetrics.chars}字 · {srcMetrics.cps.toFixed(1)}字/s
        </span>
      {/if}
      {#if srcMetrics.hasNewline}
        <!-- 「合为单行」是**动作**，所以保留按钮外形（R4 只禁止非交互元素长按钮）。
             迁到 MacButton ghost 后不再私写 `appearance/border/background`；
             `.flat-btn` 类名保留 —— verify_phase4_inspector 按它计数（必须仍是 2）。 -->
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
      {#if cue?.text.trim()}
        <!--
          常驻「记入风格校准」（Wave 2 / W2-4）。
          旧实现只在 `hasStyleDiff()` 为真时出现，而 GVH-710 的 390 条 `ai_initial`
          全为空（老工程迁移 / 双语 SRT 导入没写），按钮整片隐身，用户只能来回切页
          手工复制粘贴。现在只要这句有原文就有一个入口：有差异时显示文字按钮（并高亮），
          没有差异时收成一枚小星，避免挤爆 348px 检查器的这一行。
        -->
        {#if hasStyleDiff(play.selected)}
          <MacButton
            variant="ghost"
            size="sm"
            class="ai-btn"
            data-style-capture
            onclick={() => openStyleCapture()}
            title="把「AI 初译 vs 你改后的译文」记进风格校准库：下次翻译按你的修法对齐"
          >
            记入风格库
          </MacButton>
        {:else}
          <!-- 纯图标动作 → `IconButton`（`label` 必填，自动出 aria-label + title）。 -->
          <IconButton
            class="style-star"
            label="记入风格库"
            hint="这句没有 AI 初译也可以先收一条，⌘↵ 提交"
            onclick={() => openStyleCapture()}
            data-style-capture
          >
            <Icon name="star" size={11} />
          </IconButton>
        {/if}
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        class="ai-btn"
        onclick={aiTranslate}
        disabled={cueTranslate.busy}
        title="用本地单句模型翻这一条并直接写入译文轨（⌘Z 可撤销）"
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
  {:else if isTranslationStale(play.selected)}
    <div class="edit-hint">这一条的原文改过了，译文可能需要同步</div>
  {:else if !translationAt(play.selected)}
    <div class="edit-hint">这条还没有译文（局部转写新加进来的句子）</div>
  {/if}
{/snippet}

<!-- 当前句卡片：可展开时间微调 + 实时字数/CPS/换行提示 + 脏态保存还原条 -->
<div class="cue-card">
  {#if cue}
    <!-- 时间码是读数，不是按钮：起止时间直接在波形上拖字幕块两端改。
         窄栏时允许折行，绝不截成「⋯」——被截断的时间码等于没有读数。 -->
    <div class="cue-tc-row">
      <b class="cue-idx">#{play.selected + 1}</b>
      <span
        class="cue-tc"
        title={`${tc(cue.start)} → ${tc(cue.end)} · 时长 ${cueDuration.toFixed(2)}s`}
        data-cue-time
      >
        {cue.end >= 3600 ? tc(cue.start) : tcShort(cue.start)} → {cue.end >= 3600
          ? tc(cue.end)
          : tcShort(cue.end)} · {cueDuration.toFixed(2)}s
      </span>
      <!-- 疑难标记：人工「待回听 / 低把握」。不改文本、不冒充模型置信度，
           只是用户自己的回顾待办；再点一次取消（⌘Z 可撤回）。 -->
      <MacButton
        variant={currentIsFlagged() ? 'secondary' : 'ghost'}
        size="sm"
        icon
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
      </MacButton>
    </div>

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
            title="保存修改并写入历史（失焦或 ⌘↵ 也会自动保存）"
          >
            保存 ⌘↵
          </MacButton>
        </div>
      </div>
    {/if}
  {:else}
    <!-- 删除后仍选中顶上来的下一句（只有删光才会 selected=-1）；真没选中时
         明确告诉用户点一句 / 按 ↓，不要拿「这一条已删除」误导。 -->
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
  <!--
    Stage 5：操作行统一为「试听 ▾ Split Button + 聚焦 + 复制 + ⋯」。
    - 试听 ▾（TtsControls）：主按钮试听原声，▾ 弹层锚定在试听下方（朗读当前句 / 音色 / 语速）；
    - 聚焦 / 复制：同一档 ghost 图标 + 文字；
    - ⋯：低频动作收进菜单（导出音频片段 / 删除此句）。
    切分仍在右键菜单里，检查器里不出现切分按钮。
  -->
  <div class="cue-actions">
    <div class="tts-slot">
      <TtsControls index={play.selected} />
    </div>
    <MacButton
      variant="ghost"
      size="sm"
      class="focus-cue cue-act"
      onclick={() => focusRange(cue.start, cue.end)}
      title="在波形上聚焦放大这一句（69×）"
    >
      <Icon name="search" size={12} /><span>聚焦</span>
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      class="copy-cue cue-act"
      data-copy-cue
      onclick={() => copySelectedCue()}
      title={`复制这句字幕（${formatCombo(comboOf('review.copyCue'))}）`}
    >
      <Icon name="copy" size={12} /><span>复制</span>
    </MacButton>
    <span class="act-sep" aria-hidden="true"></span>
    <span class="grow"></span>
    <PopoverControl
      bind:open={moreOpen}
      align="right"
      width={204}
      variant="menu"
      panelClass="cue-more-menu"
      ariaLabel="更多条目操作"
      onclose={() => (moreOpen = false)}
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <MacButton
          variant="ghost"
          size="sm"
          icon
          active={isOpen}
          class="cue-more"
          ariaLabel="更多条目操作"
          ariaExpanded={isOpen}
          title="更多：导出音频片段 / 删除此句"
          onclick={toggle}
        >
          <Icon name="more" size={13} />
        </MacButton>
      {/snippet}
      {#snippet children()}
        <div class="cue-more-inner" role="menu" aria-label="更多条目操作">
          <button
            type="button"
            class="cue-menu-item"
            role="menuitem"
            data-export-clip
            onclick={() => {
              moreOpen = false;
              void exportCueAudioClip(play.selected);
            }}
            disabled={clipBusy.index >= 0}
            title="导出本句无损 WAV（前后留 0.5s）"
          >
            <Icon name="export" size={12} />
            <span class="cmi-label">{clipBusy.index === play.selected ? '导出中…' : '导出音频片段'}</span>
            <span class="cmi-sub">WAV</span>
          </button>
          <button
            type="button"
            class="cue-menu-item danger"
            role="menuitem"
            data-cue-delete
            onclick={() => {
              moreOpen = false;
              remove();
            }}
            title="删除此句（可 ⌘Z 撤销）"
          >
            <Icon name="trash" size={12} />
            <span class="cmi-label">删除此句</span>
          </button>
        </div>
      {/snippet}
    </PopoverControl>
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
  /* 时间码是读数不是按钮：不截断、不省略号，窄了就折行（时间码被截断等于没有读数）。
     起止时间直接在波形上拖字幕块两端改，这里只负责显示。 */
  .cue-tc {
    flex: 1 1 auto;
    min-width: 0;
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    overflow-wrap: anywhere;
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
    font-size: var(--fs-label);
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
  /* 「合为单行」：MacButton ghost + 告警色皮肤（它是动作，保留按钮外形）。 */
  .edit-metrics :global(.flat-btn) {
    height: 18px;
    padding: 0 5px;
    border-radius: 4px;
    border: 1px solid color-mix(in srgb, var(--warn) 36%, transparent);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-label);
    font-weight: 500;
    line-height: 16px;
    white-space: nowrap;
  }
  .edit-metrics :global(.flat-btn:hover:not(:disabled)) {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
    color: var(--warn);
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
    field-sizing: content;
    min-height: 60px;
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
  /* 无 AI 初译时的常驻「记入风格校准」小星：与 ai-btn 同高，只占 20px。
     IconButton 默认 ghost 皮肤已含 hover 反馈，这里只压尺寸。 */
  .edit-metrics :global(.style-star) {
    flex: 0 0 auto;
    width: 20px;
    height: 20px;
    border-radius: 4px;
    color: var(--ink-3);
  }
  .edit-metrics :global(.style-star:hover:not(:disabled)) {
    color: var(--accent-text);
    background: var(--accent-soft);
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
  /**
   * 高频操作栏（P3-1 定稿）：**一行，不折行**。
   *
   * verify_phase4_inspector.mjs:326 断言「全员单行且不溢出检查器右缘」
   * （判据：`.cue-actions button` 的 `maxTop - minTop <= 4` 且
   * `maxRight <= inspectorRect.right + 1`）。所以：
   *   - 容器 `flex-wrap: nowrap`；
   *   - 按钮一律 `white-space: nowrap` 且内边距压到 6px；
   *   - TTS 紧跟试听（第 2 位），不再 `margin-left: auto` 顶到最右。
   */
  .cue-actions {
    display: flex;
    align-items: center;
    flex-wrap: nowrap;
    gap: var(--sp-1);
    margin-top: var(--sp-2);
    min-width: 0;
  }
  /* 分组细竖线：宽 1px、上下各留 2px，用负外边距吃掉 flex gap，
     所以每条只增加 1px 宽度（348px 检查器一行 6 个按钮，宽度很紧）。 */
  .cue-actions .act-sep {
    flex: 0 0 1px;
    align-self: stretch;
    margin: 2px -2px;
    background: var(--line-2);
  }
  .cue-actions :global(.listen-orig),
  .cue-actions :global(.focus-cue),
  .cue-actions :global(.export-clip),
  .cue-actions :global(.cue-act) {
    padding: 0 6px;
    gap: var(--sp-1);
    white-space: nowrap;
    flex: 0 0 auto;
  }
  /* 删除：同 ghost 皮肤，**仅 Hover 显红**（不再默认红框红字）。 */
  .cue-actions :global(.cue-del:hover:not(:disabled)) {
    color: var(--danger);
    background: var(--danger-soft);
  }

  .cue-actions .grow {
    flex: 1 1 auto;
  }
  .cue-actions :global(.cue-more) {
    width: 26px;
    height: 26px;
    color: var(--ink-2);
  }
  .cue-more-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .cue-menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    text-align: left;
    cursor: default;
  }
  .cue-menu-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .cue-menu-item:disabled {
    opacity: 0.42;
  }
  .cue-menu-item.danger {
    color: var(--danger);
  }
  .cue-menu-item.danger:hover:not(:disabled) {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .cmi-label {
    flex: 1 1 auto;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cmi-sub {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }

  /* TTS 紧挨试听（第 2 位），26px 热区。 */
  .tts-slot {
    display: flex;
    align-items: center;
    flex: 0 0 auto;
    position: relative;
  }
  .tts-slot :global(.tts-listen) {
    min-width: 26px;
    height: 26px;
  }

  /* 导出片段的空闲态提示：导出时按钮里转一圈，不额外占一行。 */
  .clip-spin {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    border: 1.5px solid color-mix(in srgb, var(--ink-3) 40%, transparent);
    border-top-color: var(--ink-3);
    animation: clipspin 700ms linear infinite;
  }
  @keyframes clipspin {
    to {
      transform: rotate(360deg);
    }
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
    color: var(--ink-2);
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
