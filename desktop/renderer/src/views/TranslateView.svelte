<script lang="ts">
  /**
   * 双语翻译页：全宽双栏对照工作台。
   * 译文永远写进平行轨，原文与时间轴一个字节都不改（D-3/D-4）。
   */
  import Icon from '../components/Icon.svelte';
  import GapFillCard from '../components/GapFillCard.svelte';
  import AiApplyBar from '../components/ai/AiApplyBar.svelte';
  import ChunkRail from '../components/ai/ChunkRail.svelte';
  import ScopeChunkPopover from '../components/ai/ScopeChunkPopover.svelte';
  import SourceTemplatePopover from '../components/ai/SourceTemplatePopover.svelte';
  import StatusStrip, { type StatusItem } from '../components/ai/StatusStrip.svelte';
  import SrtPasteSheet from '../components/ai/SrtPasteSheet.svelte';
  import AiConfirmSheet from '../components/ai/AiConfirmSheet.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { CheckBox, EmptyState, IconButton, InfoTooltip, MacButton, SegmentedControl, SelectControl, VirtualList } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { openSettings } from '../lib/settings/nav.svelte';
  import {
    loadStyleMemory,
    previewStyleBatch,
    setStyleProfileChoice,
    STYLE_OFF,
    styleMemory,
    styleProfileChoice,
  } from '../lib/styleMemory.svelte';
  import { untrack } from 'svelte';
  import {
    ai,
    aiApiReady,
    aiBatchActive,
    aiBatchSpan,
    aiChunkList,
    aiChunkPreview,
    aiCurrentChunk,
    aiEntryLabel,
    aiScopeSpan,
    aiSetup,
    applyAiProposal,
    cancelAiPolish,
    copyAiPrompt,
    discardAiProposal,
    ensureAiChunkPlan,
    importAiProposal,
    loadAiProposal,
    loadAiSetup,
    parseAiPastedSrt,
    replanAiChunks,
    restoreAiChunkSnapshot,
    selectAiChunk,
    setAiChannel,
    setAiChunkOn,
    setAiChunkSize,
    setAiEdit,
    setAiKind,
    setAiLang,
    setAllAiAccept,
    startAiTranslate,
    stepAiChunk,
    syncAiChunkScope,
    toggleAiAccept,
  } from '../lib/aiWorkspace.svelte';
  import {
    applyGapFill,
    discardGapItems,
    gapCountsNow,
    gapFill,
    gapListNow,
    openGapFill,
    setAllGapAccepted,
    setGapScopeMode,
    toggleGapAccepted,
    updateGapItem,
  } from '../lib/gapFill.svelte';
  import { monitorSrc } from '../lib/monitorSource';
  import {
    loadPrompts,
    prompts,
    promptItemsFor,
    selectPromptTemplate,
    setActivePromptCategory,
  } from '../lib/promptStore.svelte';
  import { rememberRulesTab } from '../lib/rulesTab.svelte';
  import { clipSpan } from '../lib/clipRange';
  import GlossaryTriggerButton from '../components/GlossaryTriggerButton.svelte';
  import { loadGlossary } from '../lib/glossary.svelte';
  import { app, exporter, focusRange, jumpToCue, setView } from '../lib/store.svelte';
  import { tcShort } from '../lib/time';
  import { mediaUnplayable } from '../lib/videoFallback';

  let editing = $state(0);
  let draft = $state('');
  let sourceOpen = $state(false);
  let scopeOpen = $state(false);

  const stylePreviewEnabled = $derived(
    styleProfileChoice.value !== STYLE_OFF && styleMemory.examples.length > 0,
  );

  const mediaSrc = $derived(
    monitorSrc(app.media),
  );

  const hasTrackForLang = $derived(Boolean(app.translations[ai.lang]));
  const gapCounts = $derived(gapCountsNow(ai.lang));
  const gapTotalCount = $derived(gapCounts.pending + gapCounts.stale);
  const isGapMode = $derived(gapFill.scopeMode === 'gap');
  const hasProposal = $derived(isGapMode ? gapFill.items.length > 0 : Boolean(ai.proposal));
  /** 页面级空态（无字幕 / 无提案）：不套整页白卡，由居中空态承接唯一 Primary。 */
  const isEmpty = $derived(!app.cues.length || !hasProposal);

  const alignmentRows = $derived(
    new Map((ai.proposal?.alignment?.rows ?? []).map((row) => [row.i, row])),
  );

  const gapItemMap = $derived(new Map(gapFill.items.map((item) => [item.i, item])));
  const gapTargetSet = $derived(
    new Set(gapFill.items.length ? gapFill.items.map((it) => it.i) : gapListNow(ai.lang, true)),
  );

  const rows = $derived.by(() => {
    if (isGapMode) {
      return app.cues.map((cue, idx) => {
        const i = idx + 1;
        const item = gapItemMap.get(i);
        const after = item ? item.after : '';
        return {
          i,
          start: cue.start,
          end: cue.end,
          before: cue.text,
          after,
          note: '',
          changed: Boolean(item && item.after.trim()),
          accepted: item ? item.accepted : true,
          align: null,
        };
      });
    }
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
  const restricted = $derived(scoped || aiBatchActive() || isGapMode);
  const batch = $derived(aiBatchSpan());
  const scopedRows = $derived.by(() => {
    if (isGapMode) return rows.filter((r) => gapTargetSet.has(r.i));
    return batch.count > 0 ? rows.slice(batch.from - 1, batch.to) : [];
  });
  const proposalRange = $derived(ai.proposal?.source.range ?? null);
  const rangeMismatch = $derived(
    !isGapMode &&
      Boolean(proposalRange) &&
      restricted &&
      (proposalRange!.from !== batch.from || proposalRange!.to !== batch.to),
  );

  const visibleErrors = $derived(ai.errors.filter((e) => !/还没有提案/.test(e)));
  const changedCount = $derived(scopedRows.filter((r) => r.changed).length);
  const acceptedCount = $derived(scopedRows.filter((r) => r.changed && r.accepted).length);
  const visible = $derived(
    hasProposal && ai.changedOnly ? scopedRows.filter((r) => r.changed) : scopedRows,
  );
  const visibleChanged = $derived(visible.filter((r) => r.changed));
  const allVisibleAccepted = $derived(
    visibleChanged.length > 0 && visibleChanged.every((r) => r.accepted),
  );
  const someVisibleAccepted = $derived(visibleChanged.some((r) => r.accepted));
  const hasNotes = $derived(!isGapMode && scopedRows.some((r) => r.note.trim().length > 0));
  const translateTemplates = $derived(promptItemsFor('translate'));
  const alignment = $derived(isGapMode ? null : (ai.proposal?.alignment ?? null));
  const alignmentOtherNote = $derived.by(() => {
    if (!alignment) return '';
    const counts = alignment.counts;
    const parts = [
      counts.merged ? `合并覆盖 ${counts.merged} 个槽位` : '',
      counts.out_of_range ? `范围外 ${counts.out_of_range} 条` : '',
      counts.drift ? `时间戳偏差 ${counts.drift} 条` : '',
    ].filter(Boolean);
    return parts.join(' · ');
  });

  const apiReady = $derived(aiSetup.loaded && aiApiReady());
  const invalid = $derived(!isGapMode && Boolean(ai.proposal) && !ai.digestMatch);
  /**
   * 顶栏要显示的那一条错误。
   *
   * 服务端在「提案对不上当前字幕」时也会回一条 `源文本已变化…`——它和底部应用区的
   * 失效灰字说的是同一件事（2026-12-14 T7）。失效时把它滤掉，顶栏不再压红带，
   * 用户看到的是底部一句中性灰「怎么办」。
   */
  const shownError = $derived(
    visibleErrors.find((text) => !(invalid && /源文本已变化/.test(text))) ?? '',
  );

  const chunkList = $derived(aiChunkList());
  const activeChunk = $derived(aiBatchActive() ? aiCurrentChunk() : null);
  /** Q1：刚复制完这一批 → 「粘贴结果」升级为蓝色主按钮并写明批号。 */
  const pendingPaste = $derived(
    Boolean(activeChunk && ai.chunkCopied[activeChunk.id]),
  );

  const scopeSummary = $derived.by(() => {
    if (isGapMode) return `仅待译与过期 · ${gapTargetSet.size} 条`;
    if (aiBatchActive()) return `分 ${chunkList.length} 批 · ${batch.count} 条`;
    if (scoped && exporter.clip.label) return `${exporter.clip.label} · ${batch.count} 条`;
    if (scoped) return `范围 ${batch.count} 条`;
    return `全片 ${app.cues.length} 条`;
  });

  const pasteTitle = $derived(
    isGapMode
      ? `粘贴补译结果 · ${gapTargetSet.size} 条`
      : aiBatchActive() && activeChunk
        ? `粘贴第 ${activeChunk.index}/${chunkList.length} 批译文 · 对应第 ${batch.from}–${batch.to} 条`
        : '粘贴模型返回的译文 SRT',
  );

  const pasteSubtitle = $derived(
    isGapMode
      ? '只输出待译条目、序号保留全片条号；解析按条号严格 1:1 回填。'
      : ai.strictCount
        ? '已开启严格条数校验：条数必须与本批复制出去的一致，否则整批拒绝。'
        : '序号不参与对齐，时间轴仍用原文；带时间轴可少条或自动合并对齐。',
  );

  $effect(() => {
    if (app.view !== 'translate') return;
    void app.connected;
    void app.media?.id;
    void ai.lang;
    if (untrack(() => ai.kind) !== 'translate') setAiKind('translate');
    if (app.connected) {
      void loadAiProposal();
      void loadPrompts();
      void loadAiSetup(true);
      untrack(() => void loadGlossary());
      void loadStyleMemory();
    }
  });

  $effect(() => {
    if (app.view !== 'translate') return;
    void app.cuesRevision;
    void ai.chunkOn;
    if (app.connected && ai.kind === 'translate') {
      untrack(() => ensureAiChunkPlan());
    }
  });

  $effect(() => {
    if (isGapMode && (!hasTrackForLang || (gapTotalCount === 0 && !gapFill.items.length))) {
      setGapScopeMode('all', ai.lang);
    }
  });

  const channelOptions = $derived([
    {
      value: 'api',
      label: '自动 API',
      icon: 'sparkle',
      disabled: !apiReady,
      title: apiReady
        ? '把原文字幕翻译成所选语种（只生成建议，不改原文）'
        : '设置 → Agent 与 AI 里启用并填写 API Key；也可以直接用「外部手动」',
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

  const sourceSummary = $derived(`${langLabel} 译文`);

  /** 4D：来源 / 模型收进 ⋯ 菜单顶部一行，工具栏不再外露 `Agent 文件 fake-demo`。 */
  const proposalNote = $derived.by(() => {
    if (!ai.proposal) return '';
    const entry = ai.proposal.entry;
    const model =
      entry === 'skill'
        ? '随包 Agent'
        : ai.proposal.model && ai.proposal.model !== 'manual-paste'
          ? ai.proposal.model
          : '模型未记录';
    return `来源：${aiEntryLabel()} · ${model}`;
  });

  $effect(() => {
    void exporter.clip.start;
    void exporter.clip.end;
    void exporter.clip.label;
    if (!app.connected) return;
    untrack(() => syncAiChunkScope());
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
    if (isGapMode) updateGapItem(i, draft);
    else setAiEdit(i, draft);
    editing = 0;
  }

  function jumpToFirstMissing() {
    document
      .querySelector('.row.align-missing, .row.align-merged, .row.align-drift')
      ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  const statusItems = $derived.by<StatusItem[]>(() => {
    const items: StatusItem[] = [];
    // 2026-12-14 T7：这里原来有一条 `id: 'invalid'` 的红底报错（带「更新建议 / 丢弃」
    // 两个动作），和底部应用区的失效提示重复喊同一件事，还在顶栏制造一条红带。
    // 现在失效只在底部以中性灰字说明，且逐行勾选/编辑置灰——用户直接重来。
    if (!isGapMode && ai.chunkStale && ai.chunkStaleReason) {
      items.push({
        id: 'chunk-stale',
        level: 0,
        tone: 'warn',
        text: ai.chunkStaleReason,
        actions: staleActions,
      });
    } else if (isGapMode && gapFill.error) {
      items.push({ id: 'gap-err', level: 0, tone: 'err', text: gapFill.error });
    } else if (!isGapMode && ai.proposal && shownError) {
      items.push({ id: 'err', level: 0, tone: 'err', text: shownError });
    } else if (rangeMismatch && proposalRange) {
      items.push({
        id: 'range-mismatch',
        level: 1,
        tone: 'warn',
        text: `这份译文对应第 ${proposalRange.from}–${proposalRange.to} 条，当前批次是第 ${batch.from}–${batch.to} 条；应用只写回建议范围。`,
      });
    }
    if (alignment && alignment.counts.missing > 0) {
      items.push({
        id: 'align-missing',
        level: 1,
        tone: 'warn',
        text: `有 ${alignment.counts.missing} 句未匹配到译文（已标黄，应用时保留原译文）`,
        actions: missingActions,
      });
    }
    if (alignment && alignmentOtherNote) {
      items.push({
        id: 'align-other',
        level: 2,
        tone: 'warn',
        text: `时间轴对齐：${alignmentOtherNote}；合并槽位保留空位，时间轴仍用原文。`,
      });
    }
    const warns = isGapMode ? gapFill.warnings : ai.warnings;
    warns.forEach((warning, idx) => {
      items.push({
        id: `warn-${idx}`,
        level: 2,
        tone: 'warn',
        text: warning,
        actions: !isGapMode && /改动率|整体改写/.test(warning) ? warningActions : undefined,
      });
    });
    return items;
  });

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
    ai.pasteError = '';
    ai.pasteOpen = true;
  }

  async function parsePaste() {
    await parseAiPastedSrt();
    if (!ai.pasteText.trim()) ai.pasteOpen = false;
  }
</script>

{#snippet missingActions()}
  <button type="button" class="aiw-link" onclick={jumpToFirstMissing}>定位第 1 处</button>
{/snippet}

{#snippet staleActions()}
  <MacButton variant="link" size="sm" onclick={() => replanAiChunks(true)}>重新分批</MacButton>
  {#if ai.chunkHasSnapshot}
    <MacButton variant="link" size="sm" onclick={() => restoreAiChunkSnapshot()}>恢复上一版</MacButton>
  {/if}
{/snippet}

{#snippet warningActions()}
  <MacButton variant="link" size="sm" onclick={() => (ai.changedOnly = true)}>只看改动</MacButton>
  <MacButton
    variant="link"
    size="sm"
    class="aiw-link-danger"
    title="丢弃这份建议，回到空态"
    onclick={() => void discardAiProposal()}
  >
    回退
  </MacButton>
{/snippet}

<WorkbenchDiffLayout
  framed={!isEmpty}
  progress={ai.generating ? ai.progress : null}
  class="ai"
>
  {#snippet left()}
    <div class="aiw-lane-wrap">
      {#if apiReady}
        <SegmentedControl
          size="sm"
          class="aiw-lane-seg"
          options={channelOptions}
          value={ai.channel}
          ariaLabel="执行通道"
          onchange={(next) => setAiChannel(next as 'api' | 'manual')}
        />
      {/if}
    </div>
  {/snippet}

  {#snippet center()}
    <SourceTemplatePopover
      bind:open={sourceOpen}
      summary={sourceSummary}
      highlighted={false}
      busy={ai.generating || ai.applying}
      lang={{
        value: ai.lang,
        onchange: (val) => setAiLang(val),
      }}
      templates={{
        items: translateTemplates,
        value: prompts.selected,
        title: '翻译提示词模板（在译制规范 · 提示词模板里编辑）',
        onchange: (id) => void selectPromptTemplate(id, 'translate'),
      }}
      showStrictCount={!isGapMode}
      bind:strictCount={ai.strictCount}
      onManage={() => {
        setActivePromptCategory('translate');
        rememberRulesTab('prompts');
        setView('prompts');
      }}
    />

    <ScopeChunkPopover
      bind:open={scopeOpen}
      summary={scopeSummary}
      highlighted={restricted}
      busy={ai.generating || ai.applying}
      scopeCount={scopeSpan.count}
      scopeTotal={app.cues.length}
      gapScope={hasTrackForLang && (gapTotalCount > 0 || isGapMode)
        ? {
            count: gapTotalCount,
            active: isGapMode,
            onToggle: (on) => setGapScopeMode(on ? 'gap' : 'all', ai.lang),
            onAdvanced: () => void openGapFill(false, ai.lang),
          }
        : null}
      chunkOn={ai.chunkOn}
      chunkSize={ai.chunkSize}
      preview={aiChunkPreview()}
      disabled={ai.generating || ai.applying || isGapMode}
      fmt={tcShort}
      onToggle={setAiChunkOn}
      onSize={setAiChunkSize}
    />

    <GlossaryTriggerButton />

    <!-- 翻译风格校准：按「AI 初译 vs 我的终稿」的对比样本动态注入（关闭时不带） -->
    <label
      class="aiw-style-pick"
      title="开关动态翻译风格校准"
    >
      <Icon name="sparkle" size={10} />
      <!-- 2026-12：裸 `<select>` → `SelectControl`（原来这枚下拉没有任何皮肤，
           直接吃浏览器原生外观）。`data-style-pick` 由 `SelectControl` 透传到
           `<select>` 上，`verify_style_memory.mjs` 按它取值。 -->
      <!-- 三态（2026-12-13 / S-B2）：`''` 从没设置过（库里有样本时自动跟随当前分组）、
           `off` 用户显式关掉、其它 = 选定分组。旧实现只有两态，于是「从没设置过」
           被显示成「关闭」，52 条样本一次都没生效。 -->
      <SelectControl
        class="aiw-style-select"
        selectClass="aiw-select"
        size="sm"
        value={styleProfileChoice.value}
        ariaLabel="翻译风格校准分组"
        data-style-pick
        onchange={(e) => setStyleProfileChoice(e.currentTarget.value)}
      >
        <!-- 三态必须**三个** option（2026-12-14 T4）：旧实现只给 `off` 一个 option、
             靠文案切换假装三态，于是 `value === ''` 时没有匹配项，下拉显示错位。
             文案统一带「风格：」前缀，一眼能分清「自动 / 关闭 / 选定分组」。 -->
        <option value="">
          {styleMemory.examples.length
            ? `风格：自动（${styleMemory.profiles.find((p) => p.id === (styleMemory.active || 'default'))?.name ?? '通用默认'}）`
            : '风格：默认'}
        </option>
        <option value={STYLE_OFF}>风格：关闭</option>
        {#each styleMemory.profiles as profile (profile.id)}
          <option value={profile.id}>风格：{profile.name}</option>
        {/each}
      </SelectControl>
    </label>

    <IconButton
      variant="ghost"
      size="sm"
      class="aiw-style-preview-btn"
      data-style-preview
      disabled={!stylePreviewEnabled}
      label={stylePreviewEnabled
        ? '预览本次校准示范'
        : styleProfileChoice.value === STYLE_OFF
          ? '译文风格已关闭，开启后可预览示范'
          : '译文风格暂无样本'}
      onclick={() => {
        const span = aiScopeSpan();
        void previewStyleBatch(span.from, span.to);
      }}
    >
      <Icon name="eye" size={12} />
    </IconButton>

    {#if isGapMode}
      <div class="aiw-status-inline">
        <span class="aiw-chip accent">仅待译与过期 · {gapTargetSet.size} 条</span>
        {#if hasProposal}
          <button type="button" class="aiw-link danger" onclick={discardGapItems}>丢弃</button>
        {/if}
      </div>
    {:else if hasProposal}
      <MacButton
        variant="ghost"
        size="sm"
        active={ai.changedOnly}
        ariaPressed={ai.changedOnly}
        onclick={() => (ai.changedOnly = !ai.changedOnly)}
        title={ai.changedOnly ? '当前只显示有改动的行（点击看全量）' : '只显示有改动的行'}
      >
        只看改动
      </MacButton>
    {:else if ai.loading}
      <span class="aiw-hint">正在读取建议…</span>
    {/if}
  {/snippet}

  {#snippet right()}
    <div class="aiw-actions">
      {#if ai.channel === 'api'}
        {#if !apiReady && aiSetup.loaded}
          <MacButton
            variant="secondary"
            size="sm"
            onclick={() => openSettings('ai')}
            title="在设置中启用并配置 AI Key"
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
        {#if !isEmpty || ai.generating}
          <MacButton
            variant="primary"
            size="sm"
            onclick={startAiTranslate}
            disabled={ai.generating || !app.cues.length || !apiReady}
            title={apiReady
              ? '把原文字幕翻译成所选语种（只生成建议，不改原文）'
              : '先在设置 → Agent 与 AI 里启用并配置 API Key'}
          >
            {ai.generating ? `生成中 ${ai.progress}%` : 'API 生成'}
          </MacButton>
        {/if}
      {:else}
        <MacButton
          variant={pendingPaste || isEmpty ? 'secondary' : 'primary'}
          size="sm"
          onclick={() => void copyAiPrompt()}
          disabled={!app.cues.length}
          title={isGapMode
            ? '只复制当前范围里待译与过期的条目'
            : aiBatchActive()
              ? `复制第 ${ai.chunkIndex}/${chunkList.length} 批的提示词`
              : '复制全片提示词；可粘到任意网页版模型，再把回复粘回来'}
        >
          复制提示词
        </MacButton>
        <MacButton
          variant={pendingPaste ? 'primary' : 'secondary'}
          size="sm"
          onclick={openPasteSheet}
          disabled={!app.cues.length}
          title={isGapMode ? '粘贴补译返回的 SRT，按条号严格回填' : '粘贴模型返回的 SRT，按时间轴对齐原句'}
        >
          {pendingPaste ? `粘贴第 ${ai.chunkIndex} 批结果` : '粘贴结果'}
        </MacButton>
      {/if}
      <InfoTooltip
        text={[
          '译文写入独立平行轨，不改动原文与时间轴。',
          ai.proposal && !isGapMode ? proposalNote : '',
          '应用后支持 ⌘Z 一次整批退回。',
        ]
          .filter(Boolean)
          .join('\n')}
        placement="bottom"
        label="双语翻译说明"
      />
    </div>
  {/snippet}

  {#snippet rail()}
    {#if !isGapMode && aiBatchActive()}
      <ChunkRail
        chunks={chunkList}
        active={ai.chunkIndex}
        chunkSize={ai.chunkSize}
        disabled={ai.generating || ai.applying}
        fmt={tcShort}
        onSelect={selectAiChunk}
        onEditSize={() => (scopeOpen = true)}
        onDisable={() => setAiChunkOn(false)}
      />
    {/if}
  {/snippet}

  {#snippet status()}
    {#if statusItems.length}
      <StatusStrip items={statusItems} variant="inline" />
    {/if}
  {/snippet}

  {#if ai.loading && !isGapMode}
    <EmptyState icon="doc" title="正在读取建议…" />
  {:else if !app.cues.length}
    <EmptyState
      icon="doc"
      title="还没有字幕"
      text="先转写或导入一份日文字幕，翻译只读取核对台里的原文一列。"
    >
      {#snippet actions()}
        <MacButton variant="primary" size="md" onclick={() => setView('transcribe')}>去转写页</MacButton>
        <MacButton variant="secondary" size="md" onclick={() => setView('import')}>导入字幕</MacButton>
      {/snippet}
    </EmptyState>
  {:else if !hasProposal && isGapMode}
    <EmptyState
      icon="check"
      title="没有待补译文"
      text="当前范围里的译文都已补齐。"
    />
  {:else if !hasProposal}
    <EmptyState
      icon={ai.channel === 'api' ? 'sparkle' : 'paste'}
      title="还没有译文建议"
      text={ai.channel === 'api'
        ? `将原文翻译为「${ai.lang === 'en' ? 'English' : ai.lang === 'zh-Hant' ? '繁體中文' : '简体中文'}」，写入平行译文轨，原文与时间轴不改。`
        : '复制提示词给外部模型翻译，再把 SRT 粘回来按时间轴对齐。'}
      hint={ai.channel === 'api'
        ? (apiReady ? '生成后可逐条核对并写入平行译文轨。' : '先在设置里配好 API Key。')
        : '可在「粘贴结果」弹窗内直接拖入或导入建议文件。'}
    >
      {#snippet actions()}
        {#if ai.channel === 'api'}
          <MacButton
            variant="primary"
            size="md"
            onclick={startAiTranslate}
            disabled={ai.generating || !apiReady}
          >
            {ai.generating ? `生成中 ${ai.progress}%` : 'API 生成'}
          </MacButton>
          {#if !apiReady && aiSetup.loaded}
            <MacButton variant="secondary" size="md" onclick={() => openSettings('ai')}>去设置</MacButton>
          {/if}
        {:else}
          <MacButton variant="primary" size="md" onclick={() => void copyAiPrompt()}>
            复制提示词
          </MacButton>
          <MacButton variant="secondary" size="md" onclick={openPasteSheet}>粘贴结果</MacButton>
        {/if}
      {/snippet}
    </EmptyState>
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
      <span class="head-check">
        <CheckBox
          size="sm"
          checked={allVisibleAccepted}
          indeterminate={someVisibleAccepted && !allVisibleAccepted}
          disabled={invalid || !visibleChanged.length}
          ariaLabel="全选当前列表"
          title={allVisibleAccepted ? '取消全选当前列表' : '全选当前列表'}
          onclick={() => (isGapMode ? setAllGapAccepted(!allVisibleAccepted) : setAllAiAccept(!allVisibleAccepted))}
        />
      </span>
    </div>

    <VirtualList
      class="list"
      items={visible}
      estimateSize={() => 44}
      getKey={(row) => row.i}
      resetKey={`${ai.changedOnly}:${isGapMode}`}
    >
      {#snippet children(row)}
        {@const align = row.align}
        {@const playing = audition.key === `translate:${row.i}`}
        <div
          class="row"
          class:no-notes={!hasNotes}
          class:changed={row.changed}
          class:off={!row.accepted}
          class:stale={invalid}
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
            aria-disabled={invalid}
            ondblclick={() => {
              if (!invalid) startEdit(row.i, row.after);
            }}
            onkeydown={(e) => {
              if (invalid) return;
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
              {#if !isGapMode && ai.edits[row.i] !== undefined}<span class="tag">已手改</span>{/if}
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
              disabled={invalid}
              onclick={() => (isGapMode ? toggleGapAccepted(row.i) : toggleAiAccept(row.i))}
              title={invalid
                ? '建议已失效：原字幕变了，重新生成或重新粘贴后再勾选'
                : row.accepted
                  ? '已采纳（点击排除）'
                  : '已排除（点击采纳）'}
              aria-label={row.accepted ? `排除第 ${row.i} 条` : `采纳第 ${row.i} 条`}
            >
              <Icon name="check" size={11} />
            </button>
          </div>
        </div>
      {/snippet}
    </VirtualList>

    <AiApplyBar
      applyLabel="应用到核对台"
      accepted={acceptedCount}
      changed={changedCount}
      requireAccepted={isGapMode}
      busy={isGapMode ? gapFill.stage === 'applying' : ai.applying}
      invalid={invalid}
      showSelectAll={false}
      onAll={(value) => (isGapMode ? setAllGapAccepted(value) : setAllAiAccept(value))}
      onApply={() => (isGapMode ? void applyGapFill({ stay: true }) : void applyAiProposal())}
    >
      {#snippet extra()}
        {#if isGapMode}
          <button type="button" class="aiw-link danger" data-discard-proposal onclick={discardGapItems}>丢弃</button>
        {:else}
          <button
            type="button"
            class="aiw-link danger"
            data-discard-proposal
            disabled={ai.applying}
            onclick={() => void discardAiProposal()}
          >
            丢弃建议
          </button>
        {/if}
      {/snippet}
    </AiApplyBar>
  {/if}
</WorkbenchDiffLayout>

{#if app.view === 'translate'}
  <AiConfirmSheet />
  <GapFillCard />
  <SrtPasteSheet
    bind:open={ai.pasteOpen}
    bind:value={ai.pasteText}
    title={pasteTitle}
    subtitle={pasteSubtitle}
    placeholder={'1\n00:00:00,500 --> 00:00:01,500\n早上好\n\n2\n…'}
    parsing={ai.parsing}
    parseLabel={isGapMode ? '解析补译' : aiBatchActive() ? '解析并回填本批' : '解析成建议'}
    replaceWarning={hasProposal}
    showFlattenNewlines={!isGapMode}
    bind:flattenNewlines={ai.flattenNewlines}
    error={ai.pasteError}
    onValueChange={() => (ai.pasteError = '')}
    onParse={parsePaste}
    onImportFile={isGapMode ? undefined : importAiProposal}
  />
{/if}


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
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 78px 64px;
    gap: var(--sp-3);
    align-items: start;
    padding: var(--sp-2) var(--sp-4);
  }
  .cols.no-notes,
  .row.no-notes {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 64px;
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
    font-size: var(--fs-label);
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
    background: transparent;
    border-radius: var(--rad-control);
    padding: 2px 6px;
    margin: -2px -6px;
    cursor: text;
    min-height: 20px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .right:hover {
    border-color: var(--line);
    background: var(--row-hover);
  }
  .right:focus-within {
    border-color: var(--accent-ui);
    background: var(--input-bg);
    box-shadow: 0 0 0 2px var(--accent-soft);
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
    background: var(--input-bg);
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
  .head-check {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    padding-right: 2px;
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
  /*
   * 失效态（2026-12-14 T7）：原字幕变了，这份译文建议不能再写。
   * 顶栏的红条已经去掉，所以「点不动」必须看得出来——整表降透明度，
   * 勾选与双击编辑都禁掉（`.off` 是「被排除」，语义不同，不复用）。
   */
  .row.stale {
    opacity: 0.45;
  }
  .row.stale .aiw-pin,
  .row.stale .right {
    pointer-events: none;
  }
  .row.align-merged {
    box-shadow: inset 2px 0 0 var(--accent);
  }
  .row.align-missing {
    box-shadow: inset 2px 0 0 var(--warn);
    background: var(--warn-soft);
  }
  .align-tag {
    margin-top: 2px;
    align-self: flex-start;
    font-size: var(--fs-label);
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
    background: var(--warn);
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
</style>
