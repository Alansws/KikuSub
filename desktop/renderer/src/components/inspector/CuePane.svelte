<script lang="ts">
  /**
   * 右侧检查器的「当前条目」页：显示模式行、译文轨信息、稿纸卡（原文 / 译文编辑）、
   * 操作行（试听原声 / TTS 朗读 / 聚焦 / 复制 / 删除 / 更新此行）、字幕剪贴板。
   *
   * 2026-11-21 从 Inspector.svelte 抽出来（Step 3）：那一个文件已经 2200 行，而
   * 「当前条目」是核对期间真正一直要用的那一块，改它的排版不该先读完整份检查器。
   *
   * TTS 只有一个图标按钮 + 音色下拉常驻在操作行里（`TtsControls`）；语速、上传 /
   * 截取 / 音色库 / 管理收进它自己按需展开的面板——原来的底部「TTS 对照」大卡片
   * 在标准窗口高度下会被底部保存栏截断，用户得滚动才看得见。
   *
   * 2026-11-25（Step 4.2.1）：显示模式行与「#1 单句编辑」之间的整轨读数与三个裸链接
   * 压成一条单行的 `TrackBar`（读在左、入口在右、删除进菜单），下方用一条发丝线
   * 把「整轨」与「这一句」分开。整轨逻辑全在那个组件里，这里只剩显示模式与单句编辑。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, SegmentedControl, type SegmentOption } from '../ui';
  import ReviewAssistant from './ReviewAssistant.svelte';
  import {
    acceptCueTranslation,
    clearCueTranslate,
    cueTranslate,
    requestCueTranslation,
  } from '../../lib/cueTranslate.svelte';
  import TtsControls from './TtsControls.svelte';
  import TrackBar from './TrackBar.svelte';
  import {
    app,
    deleteCue,
    focusRange,
    isTranslationStale,
    play,
    previewRange,
    setTrackLang,
    setTrackMode,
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
  import { tc } from '../../lib/time';
  import { comboOf, formatCombo } from '../../lib/shortcuts.svelte';
  import { registerCueDraftCommit } from '../../lib/cueDraftCommit';

  const cue = $derived(app.cues[play.selected] ?? null);
  const trackLangs = $derived(Object.keys(app.translations).sort());
  const hasTrack = $derived(Boolean(app.translations[app.trackLang]));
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
  /** 非空 = 输入框里是 AI 刚填的草稿（还没采纳），提示条据此显示。 */
  let aiDraft = $state('');
  let aiModel = $state('');
  /** 同步键：换了选中行 / 语种 / 显示模式 / 换了一版译文，才重新灌编辑框 */
  let syncKey = $state('');
  let sourceEl = $state<HTMLTextAreaElement | null>(null);
  let targetEl = $state<HTMLTextAreaElement | null>(null);

  // 右键「添加字幕」后把光标直接放进文本框，用户不用再点一下。
  // 只在 nonce **变化**时聚焦：切页重挂载时如果直接读旧 nonce，
  // 每次回到核对页都会把整段文本选中，用户按空格试听就把字幕替换成空格了。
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

  // 选中行 / 语种 / 模式 / 译文版本变化时，把文本灌进编辑框。
  // 不用 `editingIndex` 单判：切到译文模式时同一行也要换内容。
  $effect(() => {
    const idx = play.selected;
    const c = app.cues[idx];
    if (!c) return;
    // 撤销 / 历史跳转 / 删除 / 切割 / 合并后，cue 与译文都会重新拉取：
    // 只用 created_at 当版本号时，⌘Z 恢复了原文、右侧编辑框却还是空白的。
    const key = `${idx}:${app.track}:${app.trackLang}:${app.cuesRevision}:${app.translationsRevision}`;
    if (key === syncKey) return;
    syncKey = key;
    editingIndex = idx;
    draft = c.text;
    draftTr = translationAt(idx);
    aiDraft = '';
    aiModel = '';
  });

  /** 只提交当前显示模式里真正可见的那几个框。 */
  async function commit() {
    if (!cue) return;
    const index = play.selected;
    const nextSource = draft;
    const nextTarget = draftTr;
    const sourceChanged = nextSource !== cue.text;
    const targetChanged = nextTarget !== translationAt(index);

    if (app.track === 'source') {
      if (sourceChanged) await updateCue(index, { text: nextSource });
      return;
    }
    if (app.track === 'target') {
      if (targetChanged) await updateTranslation(index, nextTarget);
      return;
    }
    // 双语：两个框都能改。必须先落原文再落译文——服务端在改译文时会用
    // 当前原文刷新 base，顺序反了会让「原文改过了」的提示永远消不掉。
    if (sourceChanged) await updateCue(index, { text: nextSource });
    if (targetChanged) {
      await updateTranslation(index, nextTarget);
      aiDraft = '';
      aiModel = '';
    }
  }

  // 快捷键复制 / 粘贴前也要先提交文本框里的草稿；注册到共享桥，App.svelte
  // 与检查器按钮走同一条等待逻辑。
  onMount(() => registerCueDraftCommit(commit));

  function remove() {
    if (!cue) return;
    deleteCue(play.selected);
    play.selected = Math.max(0, play.selected - 1);
  }

  /**
   * 请本地单句模型翻这一条，结果直接填进译文输入框（可改）。
   * 只有点「采纳」（或 ⌘↵ / 更新此行）才落轨——AI 草稿绝不留进历史。
   */
  async function aiTranslate() {
    const index = play.selected;
    const text = await requestCueTranslation(index, app.trackLang);
    // 请求期间可能已经换了句：草稿只归发起时那一条，不许写进别的输入框。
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

<div class="display-row">
    <SegmentedControl
      class="seg"
      options={trackModeOptions}
      value={app.track}
      size="sm"
      ariaLabel="字幕显示模式"
      onchange={(v) => setTrackMode(v as 'source' | 'target' | 'both')}
    />
    <div class="row-end">
      <select
        class="lang-sel"
        value={app.trackLang}
        title="译文语种"
        onchange={(e) => setTrackLang(e.currentTarget.value)}
      >
        {#each trackLangs as lang (lang)}
          <option value={lang}>{lang}</option>
        {/each}
        {#if !trackLangs.length}
          <option value={app.trackLang}>{app.trackLang}</option>
        {/if}
      </select>
    </div>
  </div>
  <!-- 整轨：一行读数 + 一个入口（低频动作进 ⋯ 菜单）。 -->
  <TrackBar />

{#snippet translateHeader()}
  <div class="edit-label">
    <span>译文 · {app.trackLang}</span>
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
{/snippet}

{#snippet translateFooter()}
  {#if cueTranslate.error && cueTranslate.index === play.selected}
    <div class="edit-hint">{cueTranslate.error}</div>
  {:else if aiDraft}
    <div class="ai-draft">
      <span class="ai-tag">AI 草稿 · 未保存{aiModel ? ` · ${aiModel}` : ''}</span>
      <MacButton variant="ghost" size="sm" class="ai-link" onclick={acceptAiDraft} disabled={cueTranslate.busy}>采纳</MacButton>
      <MacButton variant="ghost" size="sm" class="ai-link muted" onclick={dismissAiDraft}>收起</MacButton>
    </div>
  {:else if isTranslationStale(play.selected)}
    <div class="edit-hint">这一条的原文改过了，译文可能需要同步</div>
  {:else if !translationAt(play.selected)}
    <div class="edit-hint">这条还没有译文（局部转写新加进来的句子）</div>
  {/if}
{/snippet}

  <!-- 当前句 = --surface 浮层卡片；顶部左时间码、右句号，内部 --well 凹槽编辑框。 -->
  <div class="cue-card">
    {#if cue}
      <div class="cue-tc-row">
        <span class="cue-tc">{tc(cue.start)} → {tc(cue.end)} · {(cue.end - cue.start).toFixed(2)}s</span>
        <b class="cue-idx">#{play.selected + 1}</b>
      </div>

      {#if app.track === 'source'}
        <textarea
          class="cue-text"
          bind:this={sourceEl}
          bind:value={draft}
          onblur={commit}
          onkeydown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit();
          }}
          spellcheck="false"
          rows="2"
        ></textarea>
      {:else if app.track === 'target'}
        {@render translateHeader()}
        <textarea
          class="cue-text sub"
          bind:this={targetEl}
          bind:value={draftTr}
          onblur={commit}
          onkeydown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit();
          }}
          spellcheck="false"
          rows="2"
        ></textarea>
        {@render translateFooter()}
      {:else}
        <div class="edit-label">原文</div>
        <textarea
          class="cue-text"
          bind:this={sourceEl}
          bind:value={draft}
          onblur={commit}
          onkeydown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit();
          }}
          spellcheck="false"
          rows="2"
        ></textarea>
        {@render translateHeader()}
        <textarea
          class="cue-text sub"
          bind:this={targetEl}
          bind:value={draftTr}
          onblur={commit}
          onkeydown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit();
          }}
          spellcheck="false"
          rows="2"
        ></textarea>
        {@render translateFooter()}
      {/if}
    {:else}
      <div class="cue-empty">还没有字幕。到「转写」跑一次，或在音轨上右键添加一条。</div>
    {/if}
  </div>

  {#if cue}
    <!-- 两行：第一行「听」（原声 + TTS 朗读与音色），第二行「改」。 -->
    <div class="actions">
      <MacButton
        variant="secondary"
        size="md"
        class="listen-orig"
        onclick={() => previewRange(cue.start, cue.end)}
        title="试听原片这一句的原声（下方的朗读是 TTS 合成，两者可对照）"
      >
        <Icon name="play" size={11} />试听原声
      </MacButton>
      <TtsControls index={play.selected} />
    </div>
    <div class="actions edit-row">
      <MacButton
        variant="secondary"
        size="md"
        onclick={() => focusRange(cue.start, cue.end)}
        title="在波形上聚焦放大这一句"
      >
        <Icon name="search" size={11} />聚焦
      </MacButton>
      <MacButton
        variant="ghost"
        size="md"
        icon
        data-copy-cue
        onclick={() => copySelectedCue()}
        title={`复制这句的字幕文本与时长（${formatCombo(comboOf('review.copyCue'))}）；再把播放头移到目标位置粘贴`}
        ariaLabel="复制这句字幕"
      >
        <Icon name="copy" size={12} />
      </MacButton>
      <MacButton
        variant="destructive"
        size="md"
        icon
        onclick={remove}
        title="删除此句"
        ariaLabel="删除此句"
      >
        <Icon name="trash" size={12} />
      </MacButton>
      <MacButton
        variant="primary"
        size="md"
        class="commit"
        onclick={commit}
        disabled={app.track === 'source'
          ? draft === cue.text
          : draft === cue.text && draftTr === translationAt(play.selected)}
      >
        更新此行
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
      >粘贴到播放头</MacButton>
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
  .display-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin-top: 0;
  }
  .row-end {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .lang-sel {
    height: 28px;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    padding: 0 7px;
  }
  .lang-sel:focus-visible {
    border-color: var(--accent-ui);
    outline: none;
  }
  /* 当前句 = --surface 圆角分组卡，落在 --bg-inspector 上建立景深 */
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
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .cue-tc {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.01em;
    white-space: nowrap;
  }
  .cue-idx {
    font-family: var(--font-mono);
    font-weight: 500;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cue-text {
    display: block;
    width: 100%;
    margin-top: 6px;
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
    min-height: 64px;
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
    min-height: 52px;
  }
  .cue-text:hover {
    background: var(--input-bg-hover);
  }
  .cue-card:focus-within .cue-text {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .edit-label {
    margin: var(--sp-2) 0 0;
    font-size: 12px;
    line-height: 16px;
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .edit-hint {
    margin-top: 6px;
    font-size: 12px;
    color: var(--warn);
  }
  .cue-card :global(.ai-btn) {
    margin-left: auto;
    height: 22px;
    font-size: 11.5px;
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
  .cue-empty {
    padding-top: var(--sp-1);
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--ink-3);
  }

  .actions {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: var(--sp-3);
  }
  /* 第一行「试听原声」微收内边距，确保与 朗读 / 音色 / ⚙ 同排落在 316px 内 */
  .actions :global(.listen-orig) {
    padding: 0 var(--sp-2);
  }
  .actions.edit-row {
    margin-top: 6px;
  }
  .actions :global(.commit) {
    flex: 1;
    justify-content: center;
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
