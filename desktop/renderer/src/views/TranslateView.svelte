<script lang="ts">
  /**
   * 双语翻译页：全宽双栏对照工作台。
   * 译文永远写进平行轨，原文与时间轴一个字节都不改（D-3/D-4）。
   */
  import Icon from '../components/Icon.svelte';
  import GapFillCard from '../components/GapFillCard.svelte';
  import AiApplyBar from '../components/ai/AiApplyBar.svelte';
  import BatchParamsPopover from '../components/ai/BatchParamsPopover.svelte';
  import GlossaryDrawer from '../components/ai/GlossaryDrawer.svelte';
  import ProposalMenu from '../components/ai/ProposalMenu.svelte';
  import SrtPasteSheet from '../components/ai/SrtPasteSheet.svelte';
  import AiConfirmSheet from '../components/ai/AiConfirmSheet.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { InfoTooltip, MacButton, SegmentedControl } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { openSettings } from '../lib/settings/nav.svelte';
  import { untrack } from 'svelte';
  import {
    ai,
    aiApiReady,
    aiBatchActive,
    aiBatchSpan,
    aiEntryLabel,
    aiSetup,
    applyAiProposal,
    cancelAiPolish,
    copyAiPrompt,
    discardAiProposal,
    importAiProposal,
    loadAiProposal,
    loadAiSetup,
    parseAiPastedSrt,
    rebuildAiPlan,
    resetAiBatch,
    saveAiProposalAs,
    selectAiSegment,
    setAiBatch,
    setAiBatchOn,
    setAiBatchSize,
    setAiChannel,
    setAiEdit,
    setAiKind,
    setAiLang,
    setAllAiAccept,
    startAiTranslate,
    stepAiBatch,
    stepAiSegment,
    syncAiBatchScope,
    toggleAiAccept,
  } from '../lib/aiWorkspace.svelte';
  import { mediaUrl } from '../lib/api';
  import {
    loadPrompts,
    prompts,
    promptItemsFor,
    selectPromptTemplate,
  } from '../lib/promptStore.svelte';
  import { clipSpan } from '../lib/clipRange';
  import { glossary, loadGlossary } from '../lib/glossary.svelte';
  import { app, exporter, focusRange, jumpToCue, setView, toast } from '../lib/store.svelte';
  import { tcShort } from '../lib/time';
  import { mediaUnplayable } from '../lib/videoFallback';

  let editing = $state(0);
  let draft = $state('');
  let paramsOpen = $state(false);

  const mediaSrc = $derived(
    app.media ? mediaUrl(app.media.id, Boolean(app.media.proxy_ready), app.media.proxy_version) : '',
  );

  const alignmentRows = $derived(
    new Map((ai.proposal?.alignment?.rows ?? []).map((row) => [row.i, row])),
  );

  const rows = $derived.by(() => {
    const map = new Map((ai.proposal?.items ?? []).map((it) => [it.i, it]));
    return app.cues.map((cue, idx) => {
      const i = idx + 1;
      const item = map.get(i);
      const after = ai.edits[i] !== undefined ? ai.edits[i] : (item?.after ?? cue.text);
      return {
        i,
        start: cue.start,
        end: cue.end,
        before: cue.text,
        after,
        note: item?.note ?? '',
        changed: after !== cue.text,
        accepted: ai.accept[i] !== false,
        align: alignmentRows.get(i) ?? null,
      };
    });
  });

  const scopeSpan = $derived(clipSpan(app.cues, exporter.clip));
  const scoped = $derived(exporter.clip.end > 0);
  const restricted = $derived(scoped || aiBatchActive());
  const batch = $derived(aiBatchSpan());
  const scopedRows = $derived(batch.count > 0 ? rows.slice(batch.from - 1, batch.to) : []);
  const proposalRange = $derived(ai.proposal?.source.range ?? null);
  const rangeMismatch = $derived(
    Boolean(proposalRange) &&
      restricted &&
      (proposalRange!.from !== batch.from || proposalRange!.to !== batch.to),
  );

  const visibleErrors = $derived(ai.errors.filter((e) => !/还没有提案/.test(e)));
  const changedCount = $derived(scopedRows.filter((r) => r.changed).length);
  const acceptedCount = $derived(scopedRows.filter((r) => r.changed && r.accepted).length);
  const visible = $derived(ai.changedOnly ? scopedRows.filter((r) => r.changed) : scopedRows);
  const hasNotes = $derived(scopedRows.some((r) => r.note.trim().length > 0));
  const translateTemplates = $derived(promptItemsFor('translate'));
  const alignment = $derived(ai.proposal?.alignment ?? null);
  const alignmentNote = $derived.by(() => {
    if (!alignment) return '';
    const counts = alignment.counts;
    const parts = [
      counts.merged ? `合并覆盖 ${counts.merged} 个槽位` : '',
      counts.missing ? `空缺 ${counts.missing} 条` : '',
      counts.out_of_range ? `范围外 ${counts.out_of_range} 条` : '',
      counts.drift ? `时间戳偏差 ${counts.drift} 条` : '',
    ].filter(Boolean);
    return parts.join(' · ');
  });

  const apiReady = $derived(aiSetup.loaded && aiApiReady());
  const invalid = $derived(Boolean(ai.proposal) && !ai.digestMatch);

  const channelOptions = $derived([
    {
      value: 'api',
      label: '自动 API',
      icon: 'sparkle',
      disabled: !apiReady,
      title: apiReady
        ? '把原文字幕翻译成所选语种（只生成建议，不改原文）'
        : '设置 → AI 优化里启用并填写 API Key；也可以直接用「外部手动」',
    },
    {
      value: 'manual',
      label: '外部手动',
      icon: 'paste',
      title: '复制提示词到网页版 / 任意聊天模型，再把回复粘回来',
    },
  ]);

  const langLabel = $derived(
    ai.lang === 'en' ? 'English' : ai.lang === 'zh-Hant' ? '繁體' : '简体',
  );

  const paramsSummary = $derived.by(() => {
    if (aiBatchActive()) return `${langLabel} · ${batch.from}–${batch.to}`;
    if (scoped && exporter.clip.label) return `${langLabel} · ${exporter.clip.label}`;
    if (scoped) return `${langLabel} · ${batch.count} 条`;
    return `${langLabel} · 全片 ${app.cues.length} 条`;
  });

  const pasteTitle = $derived(
    aiBatchActive()
      ? `粘贴译文 · 本批第 ${batch.from}–${batch.to} 条`
      : '粘贴模型返回的译文 SRT',
  );

  const pasteSubtitle = $derived(
    ai.strictCount
      ? '已开启严格条数校验：条数必须与本批复制出去的一致，否则整批拒绝。'
      : '序号不参与对齐，时间轴仍用原文；带时间轴可少条或自动合并对齐。',
  );

  $effect(() => {
    void app.connected;
    void app.media?.id;
    void ai.lang;
    if (ai.kind !== 'translate') setAiKind('translate');
    if (app.connected) {
      void loadAiProposal();
      void loadPrompts();
      void loadAiSetup(true);
      void loadGlossary(app.media?.path ?? '');
    }
  });

  $effect(() => {
    void exporter.clip.start;
    void exporter.clip.end;
    void exporter.clip.label;
    if (!app.connected) return;
    untrack(() => syncAiBatchScope());
  });

  $effect(() => () => stopAudition());

  function goto(row: { i: number; start: number; end: number }) {
    setView('review');
    jumpToCue(row.i - 1, { seek: false });
    focusRange(row.start, row.end);
  }

  function playRow(row: { i: number; start: number; end: number; before: string }) {
    auditionCue({
      key: `translate:${row.i}`,
      start: row.start,
      end: row.end,
      mediaSrc,
      unplayable: mediaUnplayable(app.media),
      tc: tcShort(row.start),
      label: `#${row.i}`,
      text: row.before,
    });
  }

  function startEdit(i: number, text: string) {
    editing = i;
    draft = text;
  }

  function commitEdit(i: number) {
    if (editing !== i) return;
    setAiEdit(i, draft);
    editing = 0;
  }

  function cancelEdit() {
    editing = 0;
  }

  function onEditKey(e: KeyboardEvent, i: number) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      commitEdit(i);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelEdit();
    }
  }

  function focusOnMount(node: HTMLTextAreaElement) {
    node.focus();
    node.select();
  }

  function openPasteSheet() {
    ai.pasteOpen = true;
  }

  async function quickClipboardPaste() {
    try {
      const text = await navigator.clipboard?.readText?.();
      if (text && text.trim()) {
        ai.pasteText = text;
        ai.pasteOpen = true;
        return;
      }
    } catch {
      /* 降级为打开弹窗让用户手动 ⌘V */
    }
    ai.pasteOpen = true;
    toast('请在弹窗内按 ⌘V 粘贴模型返回的 SRT');
  }

  async function parsePaste() {
    await parseAiPastedSrt();
    if (!ai.pasteText.trim()) ai.pasteOpen = false;
  }
</script>

<WorkbenchDiffLayout
  framed={true}
  progress={ai.generating ? ai.progress : null}
  class="ai"
>
  {#snippet left()}
    <div class="aiw-lane-wrap">
      <SegmentedControl
        size="sm"
        class="aiw-lane-seg"
        options={channelOptions}
        value={ai.channel}
        ariaLabel="执行通道"
        onchange={(next) => setAiChannel(next as 'api' | 'manual')}
      />
      <InfoTooltip
        text="译文走平行轨：原文与时间轴都不动，应用后回核对台双语对照。"
        placement="bottom"
      />
    </div>
  {/snippet}

  {#snippet center()}
    <BatchParamsPopover
      bind:open={paramsOpen}
      summary={paramsSummary}
      highlighted={restricted}
      busy={ai.generating || ai.applying}
      lang={{
        value: ai.lang,
        onchange: (val) => setAiLang(val),
      }}
      templates={{
        items: translateTemplates,
        value: prompts.selected,
        title: '翻译提示词模板（在提示词库的「翻译」页签里编辑）',
        onchange: (id) => void selectPromptTemplate(id, 'translate'),
      }}
      batch={{
        from: batch.from,
        to: batch.to,
        spanFrom: scopeSpan.from,
        spanTo: scopeSpan.to,
        count: batch.count,
        total: app.cues.length,
        size: ai.batchSize,
        manual: aiBatchActive(),
        disabled: ai.generating || ai.applying,
        onApply: setAiBatch,
        onStep: stepAiBatch,
        onSize: setAiBatchSize,
        onReset: resetAiBatch,
        // K-2a：与润色页同一套时间锚定分段（学一遍，两页全会用）
        plan: ai.plan,
        planOn: ai.segmentsOn,
        planIndex: ai.planIndex,
        fmt: tcShort,
        onPlanToggle: (on: boolean) => {
          setAiBatchOn(on);
          if (on) rebuildAiPlan();
        },
        onPlanSelect: selectAiSegment,
        onPlanStep: stepAiSegment,
        onPlanRebuild: rebuildAiPlan,
      }}
      showStrictCount={true}
      bind:strictCount={ai.strictCount}
    >
      {#snippet footerLink()}
        <button type="button" class="aiw-link" onclick={() => setView('review')}>
          回核对台 →
        </button>
      {/snippet}
    </BatchParamsPopover>

    <MacButton
      variant="secondary"
      size="sm"
      active={glossary.entries.length > 0}
      onclick={() => (glossary.open = true)}
      title="维护本片人名与术语写法，复制提示词与自动 API 都会自动带入"
    >
      <Icon name="quote" size={11} />
      <span>专名词表</span>
      {#if glossary.entries.length > 0}
        <span class="aiw-glossary-badge">{glossary.entries.length}</span>
      {/if}
    </MacButton>

    {#if ai.proposal}
      <div class="aiw-status-inline">
        <span
          class="aiw-chip accent"
          title={ai.proposal.entry === 'manual'
            ? '从外部模型复制提示词、再把回复粘回来的结果'
            : ai.proposal.entry === 'skill'
              ? '由随包 Agent 技能写出的提案文件'
              : '在本机「生成译文建议」里调用模型得到的结果'}
        >{aiEntryLabel()}</span>
        {#if ai.proposal.model && ai.proposal.model !== 'manual-paste'}
          <span class="aiw-mono">{ai.proposal.model}</span>
        {/if}
        <ProposalMenu
          loading={ai.loading}
          generating={ai.generating}
          saving={ai.saving}
          onReload={() => void loadAiProposal(true)}
          onSaveAs={() => void saveAiProposalAs()}
          onDiscard={() => void discardAiProposal()}
        />
      </div>
    {:else if ai.loading}
      <span class="aiw-hint">正在读取建议…</span>
    {/if}
  {/snippet}

  {#snippet right()}
    {#if ai.channel === 'api'}
      {#if !apiReady && aiSetup.loaded}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => openSettings('ai')}
          title="设置 → AI 优化里启用并配置 API Key"
        >
          去设置
        </MacButton>
      {/if}
      {#if ai.generating}
        <MacButton
          variant="destructive"
          size="sm"
          disabled={ai.cancelling}
          onclick={cancelAiPolish}
          title={ai.cancelling ? '正在中断连接…' : '立即停止并断开当前请求'}
        >
          {ai.cancelling ? '正在中断…' : '停止'}
        </MacButton>
      {/if}
      <MacButton
        variant="primary"
        size="sm"
        onclick={startAiTranslate}
        disabled={ai.generating || !app.cues.length || !apiReady}
        title={apiReady
          ? '把原文字幕翻译成所选语种（只生成建议，不改原文）'
          : '先在设置 → AI 优化里启用并配置 API Key'}
      >
        {ai.generating ? `生成中 ${ai.progress}%` : '生成译文建议'}
      </MacButton>
    {:else}
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => void copyAiPrompt()}
        disabled={!app.cues.length}
        title={aiBatchActive()
          ? '复制本批（整批范围）的提示词；与「补译」里的「复制待译」不同 —— 后者只含还没有译文的条目'
          : '复制全片提示词；可粘到任意网页版模型，再把回复粘回来'}
      >
        <!--
          P8-2：统一叫「复制提示词」。它复制的是**整批范围**的提示词，
          与补译面板里只含待译条目的那份不是一回事 —— 差异写在 tooltip 里。
        -->
        复制提示词
      </MacButton>
      <MacButton
        variant="primary"
        size="sm"
        onclick={openPasteSheet}
        disabled={!app.cues.length}
        title="粘贴模型返回的 SRT，按时间轴对齐原句"
      >
        粘贴结果
      </MacButton>
    {/if}
  {/snippet}

  {#snippet banners()}
    <GapFillCard />

    {#if invalid}
      <div class="aiw-banner err">
        <Icon name="warn" size={11} />
        <span>
          源文本已变化：这份译文是针对另一版字幕生成的，应用会被拒绝。请重新生成或重新粘贴后再应用。
        </span>
        <button
          type="button"
          class="aiw-link"
          onclick={() => {
            setAiChannel('api');
            void startAiTranslate();
          }}
        >
          重新生成
        </button>
      </div>
    {:else if ai.proposal && visibleErrors.length}
      <div class="aiw-banner err">
        <Icon name="warn" size={11} />
        <span>{visibleErrors[0]}</span>
      </div>
    {:else if rangeMismatch && proposalRange}
      <div class="aiw-banner warn">
        <Icon name="warn" size={11} />
        <span>
          这份译文建议覆盖第 {proposalRange.from}–{proposalRange.to} 条，当前处理批次是第
          {batch.from}–{batch.to} 条：应用会按建议自己的范围写回。
        </span>
      </div>
    {/if}

    {#if alignment && alignmentNote}
      <div class="aiw-banner warn" class:align-out={alignment.counts.out_of_range > 0}>
        <Icon name="warn" size={11} />
        <span>
          时间轴对齐：{alignmentNote}。合并覆盖的槽位保持空位，不重复写入；时间轴仍用原文。
        </span>
      </div>
    {/if}

    {#if ai.warnings.length}
      <div class="aiw-banner warn">
        <Icon name="warn" size={11} />
        <span>
          {ai.warnings.slice(0, 3).join('；')}{ai.warnings.length > 3 ? ` …另有 ${ai.warnings.length - 3} 条提示` : ''}
        </span>
      </div>
    {/if}
  {/snippet}

  {#if ai.loading}
    <div class="aiw-empty">
      <div class="aiw-empty-title">正在读取建议…</div>
    </div>
  {:else if !app.cues.length}
    <div class="aiw-empty">
      <div class="aiw-empty-title">还没有字幕</div>
      <div class="aiw-empty-text">先转写或导入一份日文字幕，翻译只读取核对台里的原文一列。</div>
      <div class="empty-actions">
        <MacButton variant="primary" size="sm" onclick={() => setView('transcribe')}>去转写页</MacButton>
        <MacButton variant="secondary" size="sm" onclick={() => setView('import')}>导入字幕</MacButton>
      </div>
    </div>
  {:else if !ai.proposal}
    <div class="aiw-table">
      <div class="aiw-cols translate-empty-cols">
        <span>时间码</span>
        <span>原文（只读）</span>
        <span>AI 译文</span>
      </div>

      <div class="aiw-split-body">
        <div class="aiw-split-left">
          {#each scopedRows as row (row.i)}
            {@const playing = audition.key === `translate:${row.i}`}
            <div class="aiw-row translate-left-row">
              <div class="aiw-time">
                <button class="aiw-tc" onclick={() => goto(row)} title="回到核对台定位这一句">
                  {tcShort(row.start)}
                </button>
                <span class="aiw-idx">#{row.i}</span>
              </div>
              <div class="aiw-cell">{row.before}</div>
              <button
                type="button"
                class="row-play-btn"
                class:on={playing}
                onclick={() => playRow(row)}
                title={playing ? '停止试听' : '试听这一句'}
                aria-label={playing ? '停止试听' : `试听第 ${row.i} 句`}
              >
                <Icon name={playing ? 'pause' : 'play'} size={10} />
              </button>
            </div>
          {/each}
        </div>

        <div class="aiw-split-right">
          <div class="aiw-split-empty">
            <span class="aiw-split-icon">
              <Icon name={ai.channel === 'api' ? 'sparkle' : 'paste'} size={18} />
            </span>
            <h3 class="aiw-split-title">还没有译文建议</h3>
            <p class="aiw-split-sub">
              {#if ai.channel === 'api'}
                将原文翻译为「{ai.lang === 'en' ? 'English' : ai.lang === 'zh-Hant' ? '繁體中文' : '简体中文'}」，写入平行译文轨，原文与时间轴不改。
              {:else}
                复制提示词给外部模型，再将返回的 SRT 粘回此处，支持按时间轴自动对齐。
              {/if}
            </p>
            <div class="aiw-split-actions">
              {#if ai.channel === 'api'}
                {#if apiReady}
                  <MacButton
                    variant="primary"
                    size="md"
                    onclick={startAiTranslate}
                    disabled={ai.generating}
                  >
                    {ai.generating ? `生成中 ${ai.progress}%` : '生成译文建议'}
                  </MacButton>
                {:else}
                  <MacButton variant="primary" size="md" onclick={() => openSettings('ai')}>
                    去设置配置 API
                  </MacButton>
                {/if}
                <MacButton variant="secondary" size="md" onclick={importAiProposal}>
                  导入建议文件
                </MacButton>
              {:else}
                <MacButton variant="primary" size="md" onclick={() => void copyAiPrompt()}>
                  复制提示词
                </MacButton>
                <MacButton variant="secondary" size="md" onclick={() => void quickClipboardPaste()}>
                  ⌘V 粘贴结果
                </MacButton>
                <MacButton variant="ghost" size="md" onclick={importAiProposal}>
                  导入建议文件
                </MacButton>
              {/if}
            </div>
          </div>
        </div>
      </div>
    </div>
  {:else if !visible.length}
    <div class="aiw-inline-empty">
      <Icon name="check" size={16} />
      <span>{ai.changedOnly ? '这一栏没有改动；取消「只看改动」可以看全量。' : '当前没有字幕。'}</span>
      {#if ai.changedOnly}
        <button type="button" class="aiw-link" onclick={() => (ai.changedOnly = false)}>看全量</button>
      {/if}
    </div>
  {:else}
    <div class="cols" class:no-notes={!hasNotes}>
      <span class="c-time">时间码</span>
      <span class="c-side">原文（只读）</span>
      <span class="c-side">AI 译文（双击可改）</span>
      {#if hasNotes}<span class="c-note">理由</span>{/if}
      <span></span>
    </div>

    <div class="list">
      {#each visible as row (row.i)}
        {@const align = row.align}
        {@const playing = audition.key === `translate:${row.i}`}
        <div
          class="row"
          class:no-notes={!hasNotes}
          class:changed={row.changed}
          class:off={!row.accepted}
          class:align-drift={Boolean(align && (align.drift ?? 0) > 0.5)}
          class:align-merged={align?.state === 'merged'}
          class:align-missing={align?.state === 'missing'}
        >
          <div class="c-time">
            <button class="tc" onclick={() => goto(row)} title="回到核对台定位这一句">
              {tcShort(row.start)}
            </button>
            <span class="idx">#{row.i}</span>
            {#if align && (align.state !== 'ok' || (align.drift ?? 0) > 0.5)}
              <span
                class="align-tag"
                class:merged={align.state === 'merged'}
                class:missing={align.state === 'missing'}
                class:drift={(align.drift ?? 0) > 0.5}
                title={align.label}
              >
                {align.state === 'merged' ? '合并覆盖' : align.state === 'missing' ? '空缺' : '时间轴'}
              </span>
            {/if}
          </div>

          <div class="c-side left">{row.before}</div>

          <div
            class="c-side right"
            role="button"
            tabindex="0"
            ondblclick={() => startEdit(row.i, row.after)}
            onkeydown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                startEdit(row.i, row.after);
              }
            }}
          >
            {#if editing === row.i}
              <textarea
                use:focusOnMount
                bind:value={draft}
                onkeydown={(e) => onEditKey(e, row.i)}
                onblur={() => commitEdit(row.i)}
                spellcheck="false"
              ></textarea>
            {:else if row.after}
              <span class="txt">{row.after}</span>
              {#if ai.edits[row.i] !== undefined}<span class="tag">已手改</span>{/if}
            {:else if align}
              <span class="align-empty" title={align.label}>
                {align.state === 'merged' ? '（合并覆盖，槽位置空）' : '（没有匹配到译文）'}
              </span>
            {:else}
              <span class="align-empty">（空位）</span>
            {/if}
          </div>

          {#if hasNotes}<div class="c-note">{row.note}</div>{/if}

          <div class="row-actions">
            <button
              type="button"
              class="row-play-btn"
              class:on={playing}
              onclick={() => playRow(row)}
              title={playing ? '停止试听' : '试听这一句'}
              aria-label={playing ? '停止试听' : `试听第 ${row.i} 句`}
            >
              <Icon name={playing ? 'pause' : 'play'} size={10} />
            </button>
            <button
              class="aiw-pin"
              class:on={row.accepted}
              onclick={() => toggleAiAccept(row.i)}
              title={row.accepted ? '已采纳（点击排除）' : '已排除（点击采纳）'}
              aria-label={row.accepted ? `排除第 ${row.i} 条` : `采纳第 ${row.i} 条`}
            >
              <Icon name="check" size={11} />
            </button>
          </div>
        </div>
      {/each}
    </div>

    <AiApplyBar
      applyLabel="应用译文"
      accepted={acceptedCount}
      requireAccepted={false}
      busy={ai.applying}
      invalid={invalid}
      changedOnly={ai.changedOnly}
      onChangedOnly={(value) => (ai.changedOnly = value)}
      onAll={setAllAiAccept}
      onApply={applyAiProposal}
    />
  {/if}
</WorkbenchDiffLayout>

<AiConfirmSheet />
<SrtPasteSheet
  bind:open={ai.pasteOpen}
  bind:value={ai.pasteText}
  title={pasteTitle}
  subtitle={pasteSubtitle}
  placeholder={'1\n00:00:00,500 --> 00:00:01,500\n早上好\n\n2\n…'}
  parsing={ai.parsing}
  parseLabel={aiBatchActive() ? '解析并回填本批' : '解析成建议'}
  replaceWarning={Boolean(ai.proposal)}
  showStrictCount={true}
  bind:strictCount={ai.strictCount}
  showFlattenNewlines={true}
  bind:flattenNewlines={ai.flattenNewlines}
  onParse={parsePaste}
  onImportFile={importAiProposal}
/>

<GlossaryDrawer />

<style>
  .aiw-lane-wrap {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }

  .aiw-status-inline {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-left: auto;
    min-width: 0;
  }

  .translate-empty-cols {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr);
  }
  .translate-left-row {
    grid-template-columns: 88px minmax(0, 1fr) 26px;
  }

  .cols,
  .row {
    display: grid;
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 78px 54px;
    gap: var(--sp-3);
    align-items: start;
    padding: var(--sp-2) var(--sp-4);
  }
  .cols.no-notes,
  .row.no-notes {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 54px;
  }
  .cols {
    position: sticky;
    top: 0;
    z-index: 1;
    font-size: var(--fs-label);
    line-height: var(--lh-label);
    font-weight: 500;
    letter-spacing: 0.03em;
    color: var(--ink-3);
    background: var(--surface);
    border-bottom: 1px solid var(--line-2);
    padding-top: 7px;
    padding-bottom: 7px;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow: auto;
  }
  .row {
    border-bottom: 0.5px solid var(--line-2);
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    line-height: var(--lh-cue);
    content-visibility: auto;
    contain-intrinsic-size: auto 44px;
    transition: background var(--dur-fast) var(--ease);
  }
  .row:hover {
    background: var(--row-hover);
  }
  .row.off {
    opacity: 0.42;
  }
  .c-time {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .tc {
    border: 0;
    background: transparent;
    padding: 0;
    color: var(--ink-2);
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 550;
    letter-spacing: -0.01em;
    font-variant-numeric: tabular-nums;
    cursor: default;
    text-align: left;
  }
  .tc:hover {
    color: var(--accent-text);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .idx {
    font-family: var(--font-mono);
    font-size: 10.5px;
    line-height: 14px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .c-side,
  .c-note {
    white-space: pre-wrap;
    word-break: break-word;
    min-width: 0;
  }
  .left {
    color: var(--ink-2);
  }
  .right {
    border-radius: var(--rad-control);
    padding: 2px 6px;
    margin: -2px -6px;
    cursor: text;
    min-height: 20px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .row.changed .right {
    background: var(--accent-soft);
    border-color: var(--accent-line);
  }
  .row.changed .left {
    color: var(--ink);
  }
  .right textarea {
    width: 100%;
    min-height: 46px;
    resize: vertical;
    font: inherit;
    line-height: inherit;
    padding: 3px 5px;
    border-radius: var(--rad-xs);
    border: 1px solid var(--accent);
    background: var(--well-focus);
    color: var(--ink);
    outline: none;
  }
  .tag {
    margin-left: 6px;
    font-size: 11px;
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: var(--fill-strong);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .c-note {
    font-size: 12px;
    color: var(--ink-3);
  }
  .row-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-1);
  }
  .empty-actions {
    display: flex;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }

  .row.align-drift {
    box-shadow: inset 2px 0 0 var(--warn);
  }
  .row.align-merged {
    box-shadow: inset 2px 0 0 var(--accent);
  }
  .row.align-missing {
    box-shadow: inset 2px 0 0 var(--danger);
  }
  .align-tag {
    margin-top: 2px;
    align-self: flex-start;
    font-size: 10.5px;
    line-height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--fill-strong);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .align-tag.merged {
    background: var(--accent);
    color: var(--on-accent);
  }
  .align-tag.missing {
    background: var(--danger);
    color: var(--on-accent);
  }
  .align-tag.drift {
    background: var(--warn);
    color: var(--on-accent);
  }
  .align-empty {
    color: var(--ink-3);
    font-style: italic;
  }
  .align-out {
    border-left: 3px solid var(--danger);
  }
</style>
