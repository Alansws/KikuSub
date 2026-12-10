<script lang="ts">
  /**
   * 锁轴润色页：全宽双栏/三栏比对工作台。
   * 时间轴铁律（D-1）不变：1:1 对齐，所有采用粒度都走 `apply_polish()`，一次 ⌘Z 全退。
   */
  import Icon from '../components/Icon.svelte';
  import AiApplyBar from '../components/ai/AiApplyBar.svelte';
  import BatchParamsPopover from '../components/ai/BatchParamsPopover.svelte';
  import GlossaryDrawer from '../components/ai/GlossaryDrawer.svelte';
  import ProposalMenu from '../components/ai/ProposalMenu.svelte';
  import SegmentRail from '../components/ai/SegmentRail.svelte';
  import SrtPasteSheet from '../components/ai/SrtPasteSheet.svelte';
  import AiConfirmSheet from '../components/ai/AiConfirmSheet.svelte';
  import WorkbenchDiffLayout from '../components/ai/WorkbenchDiffLayout.svelte';
  import { audition, auditionCue, stopAudition } from '../components/ai/auditionMeta.svelte';
  import { InfoTooltip, MacButton, PopoverControl, SegmentedControl } from '../components/ui';
  import '../components/ai/ai-workbench.css';
  import { openSettings } from '../lib/settings/nav.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { untrack } from 'svelte';
  import {
    ai,
    aiApiReady,
    aiBatchActive,
    aiBatchKey,
    aiBatchSpan,
    aiEntryLabel,
    aiSetup,
    applyAiAcceptedDiffs,
    applyAiAllDiffs,
    applyAiWholeColumn,
    cancelAiPolish,
    copyAiPrompt,
    discardAiProposal,
    importAiProposal,
    loadAiProposal,
    loadAiSetup,
    parseAiPastedSrt,
    planAiSegments,
    rebuildAiPlan,
    resetAiBatch,
    selectAiSegment,
    saveAiProposalAs,
    setAiBatch,
    setAiBatchOn,
    setAiBatchSize,
    setAiChannel,
    setAiEdit,
    setAiKind,
    setAiMode,
    setAllAiAccept,
    startAiPolish,
    stepAiBatch,
    stepAiSegment,
    syncAiBatchScope,
    toggleAiAccept,
    segmentKey,
  } from '../lib/aiWorkspace.svelte';
  import { mediaUrl } from '../lib/api';
  import { clipSpan } from '../lib/clipRange';
  import { altEngineLabel, dual, refreshAltReview } from '../lib/dualReview.svelte';
  import { DiffCache } from '../lib/diffCache';
  import { glossary, loadGlossary } from '../lib/glossary.svelte';
  import { bRefsFor } from '../lib/previewDiff';
  import { loadPrompts, promptItemsFor, prompts, selectPromptTemplate } from '../lib/promptStore.svelte';
  import { recallScroll, rememberScroll } from '../lib/scrollMemory';
  import { app, exporter, focusRange, jumpToCue, setView, toast } from '../lib/store.svelte';
  import { tcShort } from '../lib/time';
  import { charDiff } from '../lib/textDiff';
  import { mediaUnplayable } from '../lib/videoFallback';

  let editing = $state(0);
  let draft = $state('');
  let bCollapsed = $state(false);
  let applyMenuOpen = $state(false);
  let paramsOpen = $state(false);
  /** P6-5：失效横幅里「重新生成」的二次确认弹层。 */
  let regenConfirmOpen = $state(false);
  let showNotes = $state(false);
  let listEl = $state<HTMLDivElement | null>(null);

  const mediaSrc = $derived(
    app.media ? mediaUrl(app.media.id, Boolean(app.media.proxy_ready), app.media.proxy_version) : '',
  );

  const polishTemplates = $derived(
    promptItemsFor(ai.mode === 'dual' ? 'polish_dual' : 'polish_single'),
  );
  const activeTemplateId = $derived(
    ai.mode === 'dual' ? prompts.selectedPolishDual : prompts.selectedPolishSingle,
  );

  const apiReady = $derived(aiSetup.loaded && aiApiReady());

  const channelOptions = $derived([
    {
      value: 'api',
      label: '自动 API',
      icon: 'sparkle',
      disabled: !apiReady,
      title: apiReady
        ? '在本机调用已配置的模型生成建议（不修改字幕）'
        : '设置 → AI 优化里启用并填写 API Key；也可以直接用「外部手动」',
    },
    {
      value: 'manual',
      label: '外部手动',
      icon: 'paste',
      title: '复制提示词到网页版 / 任意聊天模型，再把回复粘回来',
    },
  ]);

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
      };
    });
  });

  /**
   * 词级 diff 的缓存（2026-12 前端优化 · A6 / P6-1）。
   *
   * 硬约束：一部片子 858–1000 行，`charDiff` 是 O(n·m) 的 LCS，
   * **绝不能在勾选/取消某一行时把整张表重算一遍**。
   *
   * - 只对 `before !== after` 的行调用 `charDiff`（缓存类内部已判）；
   * - 按 `before + '\0' + after` 为 key 缓存，提案重载时整表清空；
   * - 渲染层用普通 `Map.get` 读缓存，**不新增每行的 reactive 计算**。
   */
  const diffCache = new DiffCache();

  /** 提案重载后缓存全部作废（内容变了，旧结果不再对应）。 */
  function clearDiffCache(): void {
    diffCache.clear();
  }

  /** 取一行的 diff 片段（只在这一行**首次**出现时才真的算）。 */
  function diffSegments(before: string, after: string) {
    return diffCache.get(before, after, () =>
      charDiff(before, after).ops.map((op) => ({ op: op.op, text: op.text })),
    );
  }

  const bRefs = $derived(dual.exists ? bRefsFor(app.cues, dual.cues) : []);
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
  const activeSegment = $derived(
    ai.longMode && ai.segments.length
      ? ai.segments[Math.min(ai.segmentIndex, ai.segments.length - 1)]
      : null,
  );
  const segmentRows = $derived(
    ai.longMode && activeSegment
      ? scopedRows.filter(
          (r) => r.i >= (activeSegment?.from ?? 0) && r.i <= (activeSegment?.to ?? 0),
        )
      : scopedRows,
  );
  const visible = $derived(
    ai.proposal && ai.changedOnly ? segmentRows.filter((r) => r.changed) : segmentRows,
  );

  function segmentFilled(segment: (typeof ai.segments)[number]): boolean {
    if (ai.filled[segmentKey(segment)]) return true;
    return Boolean(ai.proposal) && ai.proposal?.entry !== 'manual';
  }
  const filledCount = $derived(ai.segments.filter((seg) => segmentFilled(seg)).length);
  const hasAnyNotes = $derived(Boolean(ai.proposal) && rows.some((row) => row.note.trim().length > 0));
  const dualVisible = $derived(ai.mode === 'dual' && !bCollapsed);
  const invalid = $derived(Boolean(ai.proposal) && !ai.digestMatch);

  const paramsSummary = $derived.by(() => {
    const src = ai.mode === 'dual' ? '双源' : '单源';
    if (aiBatchActive()) return `${src} · ${batch.from}–${batch.to}`;
    if (scoped && exporter.clip.label) return `${src} · ${exporter.clip.label}`;
    if (scoped) return `${src} · ${batch.count} 条`;
    return `${src} · 全片 ${app.cues.length} 条`;
  });

  const pasteTitle = $derived.by(() => {
    if (aiBatchActive()) return `粘贴润色结果 · 本批第 ${batch.from}–${batch.to} 条`;
    if (ai.longMode && activeSegment) return `粘贴润色结果 · 第 ${activeSegment.from}–${activeSegment.to} 条`;
    return '粘贴模型返回的润色 SRT';
  });

  const pasteSubtitle = $derived.by(() => {
    if (aiBatchActive()) return '复制出去几条就要粘回几条（润色不允许增减条数）';
    if (ai.longMode && activeSegment) return '序号可用全局或本段 1 起，解析后只回填当前分段';
    return '只取文本，条数必须与当前范围一致；序号与时间码保持核对台不变';
  });

  const listKey = $derived(
    aiBatchKey(`polish:${ai.mode}:${activeSegment ? segmentKey(activeSegment) : 'all'}`),
  );
  let restoredKey = '';

  $effect(() => {
    const key = listKey;
    if (!listEl || restoredKey === key) return;
    restoredKey = key;
    const target = recallScroll(key);
    const apply = () => {
      if (!listEl) return;
      listEl.scrollTop = target;
      rememberScroll(key, listEl.scrollTop);
    };
    apply();
    requestAnimationFrame(apply);
  });

  function onListScroll() {
    if (listEl) rememberScroll(listKey, listEl.scrollTop);
  }

  function selectSegment(index: number) {
    if (index === ai.segmentIndex) return;
    ai.segmentIndex = index;
    ai.pasteText = '';
    ai.pasteOpen = false;
  }

  $effect(() => {
    void app.connected;
    void app.media?.id;
    void ai.lang;
    if (ai.kind !== 'polish') setAiKind('polish');
    if (app.connected) {
      void loadAiProposal().then(() => clearDiffCache());
      void loadPrompts();
      void refreshAltReview();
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

  $effect(() => {
    void dual.exists;
    void dual.count;
    void app.cuesRevision;
    void ai.mode;
    void exporter.clip.start;
    void exporter.clip.end;
    if (app.connected && ai.kind === 'polish') {
      if (ai.mode === 'dual' && !dual.exists && dual.mediaId === (app.media?.id ?? '')) {
        setAiMode('single');
        return;
      }
      planAiSegments();
    }
  });

  $effect(() => () => stopAudition());

  function goto(row: { i: number; start: number; end: number }) {
    setView('review');
    jumpToCue(row.i - 1, { seek: false });
    focusRange(row.start, row.end);
  }

  function playRow(row: { i: number; start: number; end: number; before: string }) {
    auditionCue({
      key: `polish:${row.i}`,
      start: row.start,
      end: row.end,
      mediaSrc,
      unplayable: mediaUnplayable(app.media),
      tc: tcShort(row.start),
      label: `#${row.i}`,
      text: row.before,
    });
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

  function startEdit(i: number, text: string) {
    editing = i;
    draft = text;
  }

  function commitEdit(i: number) {
    if (editing !== i) return;
    setAiEdit(i, draft);
    editing = 0;
  }

  function onEditKey(e: KeyboardEvent, i: number) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      commitEdit(i);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      editing = 0;
    }
  }

  /** P6-5：二次确认里要给用户看「用哪个模型、大概多久」。 */
  const aiModelLabel = $derived(aiSetup.model || '（未配置模型）');

  /**
   * P6-3：提案来源压成一个词（图标 + 一个词）。
   *
   * 完整来源 / 模型 / 是否双源都收进这枚标签的悬停气泡 —— 顶栏右侧不再
   * 挂一长串元数据胶囊。
   */
  const statusPillLabel = $derived.by(() => {
    const entry = ai.proposal?.entry ?? 'api';
    if (entry === 'manual') return '外部回复';
    if (entry === 'cli') return 'Agent 命令行';
    if (entry === 'skill') return 'Agent 文件';
    return '本机生成';
  });

  /** P6-3：悬停气泡里一行一条：来源 / 模型 / 是否双源。 */
  const statusPillTitle = $derived.by(() => {
    const entry = ai.proposal?.entry ?? 'api';
    const source =
      entry === 'manual'
        ? '从外部模型复制提示词、再把回复粘回来的结果'
        : entry === 'cli'
          ? '外部 Agent 通过 kikusub CLI 提交的提案'
          : entry === 'skill'
            ? '由随包 Agent 技能写出的提案文件'
            : '在本机「生成润色建议」里调用模型得到的结果';
    const model =
      ai.proposal?.model && ai.proposal.model !== 'manual-paste'
        ? `模型：${ai.proposal.model}`
        : '模型：未记录';
    const dup = ai.proposal?.source.digest_b ? '双源：是（B 版参与比对）' : '双源：否';
    return `${statusPillLabel}\n来源：${source}\n${model}\n${dup}`;
  });

  const regenEtaLabel = $derived.by(() => {
    const n = batch.count || app.cues.length;
    // 经验值：本机/外部 API 每 200 条一块，一块约 20–60 秒。
    const chunks = Math.max(1, Math.ceil(n / 200));
    const lo = chunks * 20;
    const hi = chunks * 60;
    const fmt = (s: number) => (s < 60 ? `${s} 秒` : `${Math.round(s / 60)} 分钟`);
    return `约 ${fmt(lo)}–${fmt(hi)}（${n} 条）`;
  });

  function focusOnMount(node: HTMLTextAreaElement) {
    node.focus();
    node.select();
  }

  function railStatus(segment: (typeof ai.segments)[number]): 'done' | 'todo' {
    return segmentFilled(segment) ? 'done' : 'todo';
  }
</script>

{#snippet diffCell(row: (typeof rows)[number])}
  <!--
    P6-1：左列 A 用 --diff-del-bg / --diff-del-ink 标**删改**。
    这是这一页的灵魂功能 —— 旧代码左右两列都是纯白字，用户只能肉眼找茬。
    复用 lib/textDiff 的 charDiff（与 DualView / SecondOpinionCard 同一套语义色）。

    A6 硬约束：diff 只在首次遇到这一对文本时算一次（DiffCache），
    勾选/取消某行不会重算整张表。
  -->
  {#if row.changed}
    {#each diffSegments(row.before, row.after) as seg}
      {#if seg.op === 'del'}<mark class="del">{seg.text}</mark>{:else if seg.op === 'eq'}{seg.text}{/if}
    {/each}
  {:else}
    {row.before}
  {/if}
{/snippet}

<WorkbenchDiffLayout
  framed={true}
  progress={ai.generating ? ai.progress : null}
  class="polish"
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
        text="时间轴锁定：条数与时间码 1:1 不动，应用后回核对台逐句对照。若断句本身有误请去「重排润色」。"
        placement="bottom"
      />
    </div>
  {/snippet}

  {#snippet center()}
    <BatchParamsPopover
      bind:open={paramsOpen}
      summary={paramsSummary}
      highlighted={restricted || ai.mode === 'dual'}
      busy={ai.generating || ai.applying}
      source={{
        source: ai.mode,
        hasB: dual.exists,
        aCount: app.cues.length,
        bCount: dual.count,
        bLabel: altEngineLabel(),
        onchange: (next) => setAiMode(next),
      }}
      templates={{
        items: polishTemplates,
        value: activeTemplateId,
        title: '润色提示词模板',
        onchange: (id) =>
          void selectPromptTemplate(id, ai.mode === 'dual' ? 'polish_dual' : 'polish_single'),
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
        // K-2a：时间锚定分段（开关即生效，胶囊代替裸条号）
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
    >
      {#snippet footerLink()}
        <button type="button" class="aiw-link" onclick={() => setView('reshape')}>
          断句本身错了？去重排润色 →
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
        <!--
          P6-3：原来这里是「外部手动」+「双源」+「qwen3.8-27b」三个独立胶囊，
          一长串元数据把右区挤满。现在**合并成一枚极简状态标签**：
          图标 + 一个词；「双源」与模型名收进这枚标签的悬停气泡（一行一条）。
          顶栏右侧因此从 6 个元素降到 3 个。
        -->
        <span
          class="aiw-chip accent aiw-status-pill"
          title={statusPillTitle}
          aria-label={statusPillTitle}
        >
          <Icon name={ai.proposal.entry === 'manual' ? 'paste' : 'sparkle'} size={11} />
          <span>{statusPillLabel}</span>
        </span>
        {#if ai.mode === 'dual'}
          <MacButton
            variant="ghost"
            size="sm"
            onclick={() => (bCollapsed = !bCollapsed)}
            title="折叠 B 栏，给终稿更多宽度"
          >
            {bCollapsed ? '展开 B 栏' : '折叠 B 栏'}
          </MacButton>
        {/if}
        <ProposalMenu
          loading={ai.loading}
          generating={ai.generating}
          saving={ai.saving}
          onReload={() => void loadAiProposal(true).then(() => clearDiffCache())}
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
        <!--
          K-2b（2026-12）：请求层已改成**可秒断**（取消时直接 shutdown socket，
          实测 <100ms），所以文案不必再写「等这一块跑完」。点一次就置灰，
          防止用户以为没反应而反复点。
        -->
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
      <!--
        P6-5 ②：「生成润色建议」原来是 primary 大按钮，一眼就点得到，而默认通道
        应当是「外部手动」。现在降为 **secondary** 并收进 `⋯`（ProposalMenu 上面的
        溢出菜单），API 分支不再是这一屏最显眼的动作。
      -->
      <MacButton
        variant="secondary"
        size="sm"
        onclick={startAiPolish}
        disabled={ai.generating || !app.cues.length || !apiReady}
        title={apiReady
          ? '生成一份润色建议（不修改字幕）'
          : '先在设置 → AI 优化里启用并配置 API Key'}
      >
        {ai.generating ? `生成中 ${ai.progress}%` : '生成润色建议'}
      </MacButton>
    {:else}
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => void copyAiPrompt()}
        disabled={!app.cues.length}
        title={aiBatchActive()
          ? '复制本批的提示词；只包含这一批的条目'
          : ai.longMode
            ? '复制当前分段的提示词'
            : '复制提示词；可粘到任意网页版模型，再把回复粘回来'}
      >
        {aiBatchActive() ? '复制本批提示词' : ai.longMode ? '复制本段提示词' : '复制提示词'}
      </MacButton>
      <MacButton
        variant="primary"
        size="sm"
        onclick={openPasteSheet}
        disabled={!app.cues.length}
        title={aiBatchActive() || ai.longMode ? '粘贴当前分段的模型回复' : '粘贴模型返回的 SRT'}
      >
        粘贴回复
      </MacButton>
    {/if}
  {/snippet}

  {#snippet rail()}
    {#if ai.mode === 'dual' && ai.longMode && ai.segments.length}
      <SegmentRail
        compact
        label={`长片分段 · 已回填 ${filledCount}/${ai.segments.length}`}
        segments={ai.segments}
        active={ai.segmentIndex}
        status={railStatus}
        onselect={selectSegment}
      />
    {/if}
  {/snippet}

  {#snippet banners()}
    {#if invalid}
      <div class="aiw-banner err">
        <Icon name="warn" size={11} />
        <span>
          源文本已变化：这份建议是针对另一版字幕生成的，应用会被拒绝。请重新生成或重新粘贴后再应用。
        </span>
        <!--
          P6-5 ①：「重新生成」**不再直接触发 API** —— 改成二次确认弹层，
          写清会用哪个模型、大概多久、可以随时取消。旧代码是一条裸链接，
          点一下就打 API。
        -->
        <PopoverControl bind:open={regenConfirmOpen} align="right" width={300} ariaLabel="重新生成确认">
          {#snippet trigger({ toggle })}
            <button type="button" class="aiw-link" onclick={toggle}>重新生成</button>
          {/snippet}
          {#snippet children({ close })}
            <div class="regen-confirm">
              <div class="rc-title">用外部 API 重新生成？</div>
              <div class="rc-row"><span>模型</span><b>{aiModelLabel}</b></div>
              <div class="rc-row"><span>预计</span><b>{regenEtaLabel}</b></div>
              <div class="rc-note">
                会按当前批次范围重新请求一次；生成过程中可以随时取消，
                取消在当前这一块跑完后生效。
              </div>
              <div class="rc-actions">
                <MacButton variant="ghost" size="sm" onclick={close}>取消</MacButton>
                <MacButton
                  variant="primary"
                  size="sm"
                  onclick={() => {
                    close();
                    setAiChannel('api');
                    void startAiPolish();
                  }}
                >
                  确认生成
                </MacButton>
              </div>
            </div>
          {/snippet}
        </PopoverControl>
      </div>
    {:else if visibleErrors.length}
      <div class="aiw-banner err"><Icon name="warn" size={11} /><span>{visibleErrors[0]}</span></div>
    {:else if rangeMismatch && proposalRange}
      <div class="aiw-banner warn">
        <Icon name="warn" size={11} />
        <span>
          这份建议覆盖第 {proposalRange.from}–{proposalRange.to} 条，当前处理批次是第
          {batch.from}–{batch.to} 条：应用只写回建议自己的范围，范围外不动。
        </span>
      </div>
    {/if}

    {#if ai.warnings.length}
      <div class="aiw-banner warn">
        <Icon name="warn" size={11} />
        <span>
          {ai.warnings.slice(0, 3).join('；')}{ai.warnings.length > 3
            ? ` …另有 ${ai.warnings.length - 3} 条提示`
            : ''}
        </span>
      </div>
    {/if}
  {/snippet}

  {#if !app.cues.length}
    <div class="aiw-empty">
      <div class="aiw-empty-title">还没有字幕</div>
      <div class="aiw-empty-text">先在转写页跑一次，或从导入页导入一份 SRT。</div>
      <div class="empty-actions">
        <MacButton variant="primary" size="sm" onclick={() => setView('transcribe')}>去转写页</MacButton>
        <MacButton variant="secondary" size="sm" onclick={() => setView('import')}>导入字幕</MacButton>
      </div>
    </div>
  {:else if !ai.proposal}
    <div class="aiw-table">
      <div class="aiw-cols polish-empty-cols" class:dual={dualVisible}>
        <span>时间码</span>
        <span>A · 核对台（只读）</span>
        {#if dualVisible}
          <span class="ref-head">B · {altEngineLabel()}（参考）</span>
        {/if}
        <span>AI 终稿</span>
      </div>

      <div class="aiw-split-body">
        <div class="aiw-split-left" bind:this={listEl} onscroll={onListScroll}>
          {#each segmentRows as row (row.i)}
            {@const ref = bRefs[row.i - 1]}
            {@const playing = audition.key === `polish:${row.i}`}
            <div class="aiw-row polish-left-row" class:dual={dualVisible}>
              <div class="aiw-time">
                <button class="aiw-tc" onclick={() => goto(row)} title="回到核对台定位这一句">
                  {tcShort(row.start)}
                </button>
                <span class="aiw-idx">#{row.i}</span>
              </div>

              <div class="aiw-cell">{@render diffCell(row)}</div>

              {#if dualVisible}
                <div
                  class="aiw-cell dim ref-cell"
                  title={ref
                    ? `B#${ref.first + 1}${ref.last > ref.first ? `–B#${ref.last + 1}` : ''}`
                    : '这一段没有时间重叠的 B 条目'}
                >
                  {ref?.text ?? ''}
                </div>
              {/if}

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
            <h3 class="aiw-split-title">还没有润色建议</h3>
            <p class="aiw-split-sub">
              {#if ai.channel === 'api'}
                调用本机配置的模型，按全片语境修正错别字与听写偏差，时间轴保持 1:1 不动。
              {:else}
                复制提示词给外部模型，再将返回的 SRT 粘回此处逐条对比与采纳。
              {/if}
            </p>
            <div class="aiw-split-actions">
              {#if ai.channel === 'api'}
                {#if apiReady}
                  <MacButton
                    variant="primary"
                    size="md"
                    onclick={startAiPolish}
                    disabled={ai.generating}
                  >
                    {ai.generating ? `生成中 ${ai.progress}%` : '生成建议'}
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
  {:else}
    <div class="aiw-table">
      <div class="aiw-cols" class:dual={dualVisible}>
        <span>时间码</span>
        <span>A · 核对台（只读）</span>
        {#if dualVisible}
          <span class="ref-head">B · {altEngineLabel()}（参考）</span>
        {/if}
        <span class="final-head">
          AI 终稿
          <!-- P6-4：失效时表头挂一枚灰标，配合整表降透明，说明勾选为什么点不动。 -->
          {#if invalid}
            <span class="stale-chip" title="源文本已变化，这份建议已失效">已失效</span>
          {:else}
            <span class="aiw-hint">双击可改</span>
          {/if}
        </span>
        <span></span>
      </div>

      <div class="aiw-list" bind:this={listEl} onscroll={onListScroll}>
        {#if !visible.length}
          <div class="aiw-inline-empty">
            <Icon name="check" size={16} />
            <span>{ai.changedOnly ? '这一栏没有改动' : '当前没有字幕'}</span>
            {#if ai.changedOnly}
              <button type="button" class="aiw-link" onclick={() => (ai.changedOnly = false)}>
                看全量
              </button>
            {/if}
          </div>
        {:else}
          {#each visible as row (row.i)}
            {@const ref = bRefs[row.i - 1]}
            {@const playing = audition.key === `polish:${row.i}`}
            <div
              class="aiw-row"
              class:dual={dualVisible}
              class:changed={row.changed}
              class:off={!row.accepted}
              class:stale={invalid}
            >
              <div class="aiw-time">
                <button class="aiw-tc" onclick={() => goto(row)} title="回到核对台定位这一句">
                  {tcShort(row.start)}
                </button>
                <span class="aiw-idx">#{row.i}</span>
              </div>

              <div class="aiw-cell">{@render diffCell(row)}</div>

              {#if dualVisible}
                <div
                  class="aiw-cell dim ref-cell"
                  title={ref
                    ? `B#${ref.first + 1}${ref.last > ref.first ? `–B#${ref.last + 1}` : ''}`
                    : '这一段没有时间重叠的 B 条目'}
                >
                  {ref?.text ?? ''}
                </div>
              {/if}

              <div
                class="aiw-cell final-cell"
                class:changed={row.changed}
                role="button"
                tabindex="0"
                aria-label={`编辑第 ${row.i} 条终稿`}
                ondblclick={() => startEdit(row.i, row.after)}
                onkeydown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    startEdit(row.i, row.after);
                  }
                }}
                title="双击可改这一条的终稿"
              >
                {#if editing === row.i}
                  <textarea
                    use:focusOnMount
                    bind:value={draft}
                    onkeydown={(e) => onEditKey(e, row.i)}
                    onblur={() => commitEdit(row.i)}
                    spellcheck="false"
                  ></textarea>
                {:else}
                  <!--
                    P6-1：右列终稿用 --diff-ins-bg / --diff-ins-ink 标**新增**。
                    <mark class="ins"> 与 DualView 同一套语义色。
                  -->
                  <span class="txt"
                    >{#if row.changed}
                      {#each diffSegments(row.before, row.after) as seg}
                        {#if seg.op === 'ins'}<mark class="ins">{seg.text}</mark>{:else if seg.op === 'eq'}{seg.text}{/if}
                      {/each}
                    {:else}
                      {row.after}
                    {/if}
                  </span>
                  {#if ai.edits[row.i] !== undefined}<span class="tag">已手改</span>{/if}
                  {#if showNotes && row.note}
                    <span class="note-inline" title={row.note}>{row.note}</span>
                  {/if}
                {/if}
              </div>

              <div class="pin-cell">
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
                  onclick={() => toggleAiAccept(row.i)}
                  title={invalid
                    ? '建议已失效：源文本变了，勾选不会生效'
                    : row.accepted
                      ? '已采纳（点击排除）'
                      : '已排除（点击采纳）'}
                  aria-label={row.accepted ? `排除第 ${row.i} 条` : `采纳第 ${row.i} 条`}
                >
                  <Icon name="check" size={11} />
                </button>
              </div>
            </div>
          {/each}
        {/if}
      </div>
    </div>

    <AiApplyBar
      applyLabel={`应用采纳${acceptedCount ? ` · ${acceptedCount}` : ''}`}
      accepted={acceptedCount}
      changed={changedCount}
      busy={ai.applying}
      invalid={invalid}
      changedOnly={ai.changedOnly}
      onChangedOnly={(value) => (ai.changedOnly = value)}
      onAll={setAllAiAccept}
      onApply={applyAiAcceptedDiffs}
    >
      {#snippet extra()}
        {#if hasAnyNotes}
          <label class="aiw-check" title="在终稿下方显示逐条理由">
            <input type="checkbox" bind:checked={showNotes} />
            理由
          </label>
        {/if}
        <PopoverControl bind:open={applyMenuOpen} align="right" width={184} ariaLabel="更多应用方式">
          {#snippet trigger({ open: isOpen, toggle })}
            <MacButton
              variant="ghost"
              size="sm"
              active={isOpen}
              onclick={toggle}
              disabled={invalid}
              title={invalid
                ? '源文本已变化：重新生成后才能应用'
                : '更多应用方式（会忽略右侧的采纳/排除）'}
            >
              <span>更多应用</span>
              <Icon name="chevron-down" size={10} />
            </MacButton>
          {/snippet}

          {#snippet children({ close })}
            <div class="apply-menu" role="menu">
              <button
                type="button"
                class="apply-menu-item"
                role="menuitem"
                onclick={async () => {
                  close();
                  if (
                    await confirmSheet({
                      title: '应用全部差异？',
                      message:
                        '会忽略右侧逐条的采纳/排除，把所有与 A 不同的条目写回核对台。\n⌘Z 可整批退回。',
                      confirmLabel: '全部应用',
                      destructive: true,
                    })
                  ) {
                    void applyAiAllDiffs();
                  }
                }}
              >
                全部差异 · 忽略采纳
              </button>
              <button
                type="button"
                class="apply-menu-item"
                role="menuitem"
                onclick={async () => {
                  close();
                  if (
                    await confirmSheet({
                      title: '整列应用 AI 终稿？',
                      message: '会无视右侧的采纳/排除，把整栏写回核对台。\n⌘Z 可整批退回。',
                      confirmLabel: '整列应用',
                      destructive: true,
                    })
                  ) {
                    void applyAiWholeColumn();
                  }
                }}
              >
                整列应用 · 无视采纳
              </button>
            </div>
          {/snippet}
        </PopoverControl>
      {/snippet}
    </AiApplyBar>
  {/if}
</WorkbenchDiffLayout>

<AiConfirmSheet />
<SrtPasteSheet
  bind:open={ai.pasteOpen}
  bind:value={ai.pasteText}
  title={pasteTitle}
  subtitle={pasteSubtitle}
  parsing={ai.parsing}
  parseLabel={aiBatchActive() ? '解析并回填本批' : ai.longMode ? '解析并回填本段' : '解析成建议'}
  replaceWarning={Boolean(ai.proposal)}
  hint="条数不符整段拒绝 · ⌘Enter 解析"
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

  .aiw-cols,
  .aiw-row {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1.15fr) 54px;
  }
  .aiw-cols.dual,
  .aiw-row.dual {
    grid-template-columns: 88px minmax(0, 0.9fr) minmax(0, 0.9fr) minmax(0, 1.15fr) 54px;
  }

  /* P6-4：表头的「已失效」灰标。 */
  .stale-chip {
    display: inline-flex;
    align-items: center;
    height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    box-shadow: inset 0 0 0 1px var(--well-line);
    color: var(--ink-3);
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.01em;
    vertical-align: middle;
  }

  /* P6-5：失效横幅的「重新生成」二次确认弹层。 */
  .regen-confirm {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .rc-title {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .rc-row {
    display: flex;
    justify-content: space-between;
    gap: var(--sp-3);
    font-size: 12px;
    color: var(--ink-3);
  }
  .rc-row b {
    color: var(--ink);
    font-weight: 550;
  }
  .rc-note {
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
  }
  .rc-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }

  .polish-empty-cols {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr);
  }
  .polish-empty-cols.dual {
    grid-template-columns: 88px minmax(0, 0.75fr) minmax(0, 0.75fr) minmax(0, 1fr);
  }
  .polish-left-row {
    grid-template-columns: 88px minmax(0, 1fr) 26px;
  }
  .polish-left-row.dual {
    grid-template-columns: 88px minmax(0, 1fr) minmax(0, 1fr) 26px;
  }

  .final-head {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .ref-head {
    color: var(--ink-3);
  }
  .ref-cell {
    border-left: 0.5px solid var(--line-2);
    padding-left: var(--sp-2);
  }
  .aiw-row.off {
    opacity: 0.42;
  }
  /**
   * P6-4：**失效态**（源指纹对不上，应用会被拒绝）。
   *
   * 独立类名，**不复用 `.off`**（`.off` 是「这一条被排除」，语义不同；
   * 失效要的是「整表禁用」）。红条 + 红字已经警示过了，但亮蓝勾还在骗人 ——
   * 现在整表降透明度并禁用勾选。
   */
  .aiw-row.stale {
    opacity: 0.45;
  }
  .aiw-row.stale .aiw-pin,
  .aiw-row.stale .row-play-btn {
    pointer-events: none;
  }
  .aiw-row.stale .final-cell {
    pointer-events: none;
  }

  .final-cell {
    border-radius: var(--rad-control);
    padding: 2px 6px;
    margin: -2px -6px;
    cursor: text;
    min-height: 20px;
    border: 1px solid transparent;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .aiw-row.changed .final-cell {
    background: var(--accent-soft);
    border-color: var(--accent-line);
  }
  .final-cell textarea {
    width: 100%;
    min-height: 44px;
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
    line-height: 16px;
    padding: 0 5px;
    border-radius: var(--rad-xs);
    background: var(--fill-strong);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .note-inline {
    display: block;
    margin-top: 2px;
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
    white-space: pre-wrap;
    word-break: break-word;
  }
  .pin-cell {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    /* P6-2：试听按钮与勾选框拉开 ≥16px —— 旧值 8px，两个控件挨在一起，
       手指点试听时容易误勾。 */
    gap: var(--sp-4);
    min-height: 22px;
  }
  .empty-actions {
    display: flex;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
  }

  .apply-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: calc(-1 * var(--sp-2));
    padding: var(--sp-1);
  }
  .apply-menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    line-height: 18px;
    text-align: left;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-xs);
    cursor: default;
    white-space: nowrap;
  }
  .apply-menu-item:hover {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
</style>
