<script lang="ts">
  import Icon from '../components/Icon.svelte';
  import {
    CheckBox,
    InlineNotice,
    InsetGroup,
    InsetRow,
    MacButton,
    SegmentedControl,
    SelectControl,
    TabBar,
    ToggleSwitch,
    type SegmentOption,
  } from '../components/ui';
  import EngineChoiceList from '../components/transcribe/EngineChoiceList.svelte';
  import ScriptAlignCard from '../components/transcribe/ScriptAlignCard.svelte';
  import OutputModeCards from '../components/transcribe/OutputModeCards.svelte';
  import ExpertParamsDrawer from '../components/transcribe/ExpertParamsDrawer.svelte';
  import RunDock from '../components/transcribe/RunDock.svelte';
  import TranscriptState from '../components/transcribe/TranscriptState.svelte';
  import WaveformScopeStrip from '../components/transcribe/WaveformScopeStrip.svelte';
  import { app, cancelJob, setView, startTranscribe, toast } from '../lib/store.svelte';
  import { openSettings } from '../lib/settings/nav.svelte';
  import * as kernel from '../lib/applyMode';
  import {
    type ApplyMode,
    applyHint,
    confirmDestructiveText,
    needsAbsoluteTimeline,
  } from '../lib/applyMode';
  import { defaultTarget, resolvePlan, targetLabel } from '../lib/transcribePlan';
  import {
    applySliceScope,
    chooseTarget,
    noteSubmit,
    resetForMedia,
    restoreScope,
    setScopeFull,
    touchScope,
    transcribeTask,
    type LastRunView,
  } from '../lib/transcribeTask.svelte';
  import { altEngineLabel, dual, refreshAltReview } from '../lib/dualReview.svelte';
  import { takeSlice } from '../lib/transcribeSlice';
  import { parseTimeInput } from '../lib/time';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { type AlignStats, alignDoneText } from '../lib/transcribeJob';
  import { vocalSeparation } from '../lib/vocalSeparation.svelte';
  import { loadGlossary } from '../lib/glossary.svelte';
  import {
    alignerAsset,
    cancelScriptAlign,
    scriptAlign,
    scriptAlignLines,
    submitScriptAlign,
  } from '../lib/scriptAlign.svelte';
  import { tick, untrack } from 'svelte';

  // 进转写页拉一次词表：入口胶囊上的「已定 N 个专名」必须是真的，不是点了才算。
  // 函数内部状态读取全在 untrack 里（2026-12-14 T1：否则与其它页互相唤醒）。
  $effect(() => {
    void app.media?.id;
    untrack(() => void loadGlossary());
  });

  type WorkflowTab = 'asr' | 'align';
  let workflowTab = $state<WorkflowTab>(scriptAlign.running ? 'align' : 'asr');

  let { engine = $bindable('whisper') }: { engine?: string } = $props();

  let outputFormat = $state('SRT');
  let absolute = $state(true);
  let applyMode = $state<ApplyMode>('replace_range');
  let secondaryEngine = $state('');
  let rangeEditing = $state(false);
  let startInput: HTMLInputElement | undefined = $state();
  let targetKey = '';

  const running = $derived(
    app.job?.status === 'queued' ||
      app.job?.status === 'running' ||
      app.job?.status === 'cancelling',
  );
  const pct = $derived(app.job?.percent ?? 0);
  const enabledEngines = $derived((app.config?.engines ?? []).filter((e) => e.enabled));
  const hasEnabledEngine = $derived(enabledEngines.some((e) => e.key === engine));
  const currentEngine = $derived(enabledEngines.find((e) => e.key === engine) ?? null);
  const cues = $derived(app.cues);

  const primaryEngineKey = $derived(
    String(app.reviewSource?.engine || transcribeTask.lastSubmit?.engine || ''),
  );

  function labelOf(key: string): string {
    if (!key) return '';
    return app.config?.engines.find((item) => item.key === key)?.label ?? key;
  }

  const primaryEngineLabel = $derived(labelOf(primaryEngineKey));

  const startSec = $derived(parseTimeInput(transcribeTask.scope.startText));
  const endSec = $derived(parseTimeInput(transcribeTask.scope.endText));

  const fullCover = $derived.by(() => {
    const duration = app.media?.duration || 0;
    const startCovers = startSec === null || startSec <= 0.001;
    const endCovers = endSec === null || endSec >= duration - 0.5;
    return startCovers && endCovers;
  });
  const ctx = $derived({
    fullCover,
    start: transcribeTask.scope.startText,
    end: transcribeTask.scope.endText,
  });

  const dualCandidates = $derived(
    (app.config?.engines ?? []).filter(
      (item) =>
        item.enabled &&
        item.key !== engine &&
        (item.family === 'whisper' || item.family === 'qwen'),
    ),
  );
  const defaultSecondary = $derived.by(() => {
    const preferred = engine === 'qwen' ? 'whisper' : 'qwen';
    return (
      dualCandidates.find((item) => item.key === preferred)?.key ?? dualCandidates[0]?.key ?? ''
    );
  });

  const plan = $derived(
    resolvePlan(
      {
        target: transcribeTask.target,
        ctx,
        apply: applyMode,
        hasCues: cues.length > 0,
        engineLabel: currentEngine?.label ?? engine,
        primaryEngineLabel,
        secondary: secondaryEngine,
        secondaryLabel: labelOf(secondaryEngine),
        candidates: dualCandidates.map((item) => item.key),
        alt: { exists: dual.exists, count: dual.count, engineLabel: altEngineLabel() },
      },
      kernel,
    ),
  );

  const absoluteLocked = $derived(needsAbsoluteTimeline(plan.apply));
  const effectiveAbsolute = $derived(absoluteLocked ? true : absolute);

  const canSeparate = $derived.by(() => {
    if (startSec !== null && endSec !== null && endSec > startSec + 0.2) return true;
    return (app.media?.duration || 0) > 0;
  });

  const estimatedRamGb = $derived(
    (currentEngine?.min_ram_gb ?? 0) +
      (vocalSeparation.enabled ? 3.5 : 0) +
      (transcribeTask.target === 'both' ? 2.0 : 0),
  );
  const ramWarn = $derived.by(() => {
    const totalRam = app.config?.total_ram_gb ?? 0;
    if (!(totalRam > 0)) return '';
    if (estimatedRamGb >= totalRam * 0.85) {
      return `预估需约 ${estimatedRamGb.toFixed(1)} GB，接近物理内存上限，长片建议关闭人声分离或分段转录。`;
    }
    return '';
  });

  const alignAsset = $derived(alignerAsset());
  const alignLines = $derived(scriptAlignLines());
  const alignPresetLabel = $derived(scriptAlign.preset === 'dlsite' ? 'DLsite 音声' : '影视通用');
  const alignBlocked = $derived(
    !app.media
      ? '请先在导入页打开媒体'
      : !alignAsset?.installed
        ? '请先下载 Qwen3-ForcedAligner-0.6B 对齐模型'
        : !alignLines.length
          ? '请先导入或粘贴台本并保留至少一行台词'
          : '',
  );
  const alignDockSummary = $derived(
    `台本对齐 · ${alignLines.length} 行 · ${alignPresetLabel}`,
  );
  const alignDockState = $derived.by<'idle' | 'running' | 'done' | 'error'>(() => {
    if (scriptAlign.running) return 'running';
    if (scriptAlign.error) return 'error';
    if (scriptAlign.result) return 'done';
    return 'idle';
  });

  const workflowOptions: SegmentOption[] = [
    { value: 'asr', label: '语音转写' },
    { value: 'align', label: '台本对齐' },
  ];

  $effect(() => {
    if (transcribeTask.scope.from !== 'full') rangeEditing = true;
  });

  $effect(() => {
    const id = app.media?.id ?? '';
    if (resetForMedia(id)) {
      rangeEditing = false;
      applyMode = 'replace_range';
      absolute = true;
    }
  });

  $effect(() => {
    const req = takeSlice(app);
    if (!req) return;
    applySliceScope(req);
    rangeEditing = true;
  });

  $effect(() => {
    const key = `${app.media?.id ?? ''}:${engine}:${primaryEngineKey}`;
    if (targetKey === key) return;
    targetKey = key;
    if (transcribeTask.targetTouched) return;
    transcribeTask.target = defaultTarget({
      hasCues: cues.length > 0,
      engine,
      primaryEngine: primaryEngineKey,
    });
  });

  $effect(() => {
    if (!dualCandidates.some((item) => item.key === secondaryEngine)) {
      secondaryEngine = defaultSecondary;
    }
  });

  $effect(() => {
    void app.connected;
    void app.media?.id;
    if (app.connected) void refreshAltReview();
  });

  const scopeText = $derived.by(() => {
    if (fullCover) return '整片';
    const span = `${transcribeTask.scope.startText || '片头'} – ${transcribeTask.scope.endText || '片尾'}`;
    return transcribeTask.scope.from === 'chapter' && transcribeTask.scope.label
      ? `${transcribeTask.scope.label} ${span}`
      : span;
  });
  const dockSummary = $derived(
    `${currentEngine?.label ?? engine} · ${scopeText} → ${targetLabel(transcribeTask.target)}`,
  );

  const sourceText = $derived.by(() => {
    if (!rangeEditing) return '';
    if (transcribeTask.scope.from === 'chapter' && transcribeTask.scope.label) {
      return `来源：章节「${transcribeTask.scope.label}」`;
    }
    if (transcribeTask.scope.from === 'review') return '来源：核对台选区';
    if (transcribeTask.scope.from === 'manual') return '来源：手动填写';
    return '';
  });

  const alignNote = $derived(
    alignDoneText(
      (app.job?.result?.align_stats ?? null) as AlignStats | null,
      String(
        app.job?.result?.report?.quality?.engine_family ??
          app.report?.quality?.engine_family ??
          '',
      ),
    ),
  );

  const mine = $derived(
    app.jobKind === 'transcribe' && app.jobMeta?.origin === 'transcribe' && app.job
      ? app.job
      : null,
  );
  const dockSig = $derived(
    `${engine}|${transcribeTask.target}|${transcribeTask.scope.startText}|${transcribeTask.scope.endText}|${plan.apply}`,
  );
  const submittedSig = $derived(
    transcribeTask.lastSubmit
      ? `${transcribeTask.lastSubmit.engine}|${transcribeTask.lastSubmit.target}|${transcribeTask.lastSubmit.startText}|${transcribeTask.lastSubmit.endText}|${transcribeTask.lastSubmit.apply}`
      : '',
  );

  const dockState = $derived.by<'idle' | 'running' | 'done' | 'error'>(() => {
    if (!mine) return 'idle';
    if (mine.status === 'queued' || mine.status === 'running' || mine.status === 'cancelling') {
      return 'running';
    }
    if (!submittedSig || submittedSig !== dockSig) return 'idle';
    if (mine.status === 'done') return 'done';
    if (mine.status === 'error') return 'error';
    return 'idle';
  });

  // 活跃任务优先：任一工作流跑起来时，RunDock 始终显示正在运行的任务进度与取消按钮
  const showAlignDock = $derived(
    scriptAlign.running || (workflowTab === 'align' && dockState !== 'running'),
  );

  const doneInfo = $derived.by(() => {
    if (dockState !== 'done' || !app.job) return { text: '', note: '' };
    const result = app.job.result ?? {};
    if (result.alt_review) {
      return {
        text: `第二版已生成 · 共 ${dual.count} 条`,
        note: `本次 ${Number(result.alt_count ?? 0)} 条 · 核对台未改动`,
      };
    }
    if (result.dual) {
      return {
        text: `双引擎完成 · 主稿 ${cues.length} 条`,
        note: `第二版 ${dual.count} 条`,
      };
    }
    return {
      text: `转写完成 · ${cues.length} 条字幕`,
      note: alignNote || (app.lastSavedPath ? '已自动保存' : ''),
    };
  });

  const doneCta = $derived.by<null | { label: string; onclick: () => void }>(() => {
    if (dockState !== 'done') return null;
    const result = app.job?.result ?? {};
    if (result.alt_review || result.dual) {
      return { label: '查看差异', onclick: () => setView('dual') };
    }
    return null;
  });

  const lastRunView = $derived.by<LastRunView | null>(() => {
    const sub = transcribeTask.lastSubmit;
    if (!sub) return null;
    const result = app.job?.result ?? {};
    const countText = result.alt_review
      ? `第二版 ${dual.count} 条`
      : result.dual
        ? `主稿 ${cues.length} 条 · 第二版 ${dual.count} 条`
        : `核对台 ${cues.length} 条`;
    return {
      engineLabel: labelOf(sub.engine),
      targetText: targetLabel(sub.target),
      rangeText:
        sub.startText || sub.endText
          ? `${sub.startText || '片头'} – ${sub.endText || '片尾'}`
          : '整片',
      countText,
      canReplay: Boolean((sub.startText || sub.endText) && cues.length > 0),
      at: sub.at,
    };
  });

  const scopeOptions: SegmentOption[] = [
    { value: 'full', label: '整片', title: '处理整片' },
    { value: 'range', label: '区间', title: '只处理指定起止时间；留空任一端按片头 / 片尾算' },
  ];

  const applyOptions = $derived<SegmentOption[]>(
    plan.choices.map((opt) => ({
      value: opt.key,
      label: opt.label,
      title: applyHint(opt.key, ctx),
    })),
  );

  const sepModeOptions: SegmentOption[] = [
    {
      value: 'vad_only',
      label: '仅 VAD 切分',
      title: '分离人声只用于 VAD 切分，识别仍听原声：保住日语清辅音细节',
    },
    {
      value: 'to_asr',
      label: '送识别',
      title: '分离人声直接送识别，适合人声被重度背景音盖死的段落',
    },
  ];

  async function startRangeEditing() {
    rangeEditing = true;
    await tick();
    startInput?.focus();
  }

  function useWhole() {
    setScopeFull();
    rangeEditing = false;
  }

  function handleWaveformRange(startText: string, endText: string) {
    touchScope(startText, endText);
    rangeEditing = true;
  }

  function swapRoles() {
    if (!secondaryEngine || secondaryEngine === engine) return;
    const oldPrimaryKey = engine;
    const oldPrimaryLabel = currentEngine?.label ?? engine;
    const oldSecondaryLabel = labelOf(secondaryEngine);
    engine = secondaryEngine;
    secondaryEngine = oldPrimaryKey;
    toast(`已交换：${oldSecondaryLabel} 为主，${oldPrimaryLabel} 为副`, 'info');
  }

  function suggestAlt(engineKey: string) {
    engine = engineKey;
    chooseTarget('alt');
  }

  function replayLastAsAlt() {
    const sub = transcribeTask.lastSubmit;
    if (!sub) return;
    restoreScope(sub.startText, sub.endText);
    rangeEditing = true;
    chooseTarget('alt');
    toast('已填回上一趟的范围，产出改为「第二版」；确认引擎后点生成第二版');
  }

  function revealSaved() {
    if (app.lastSavedPath) window.kikusub.revealInFinder(app.lastSavedPath);
  }

  async function go() {
    if (plan.blocked) {
      toast(plan.blocked, 'warn');
      return;
    }
    if (plan.destructive && cues.length > 0) {
      if (
        !(await confirmSheet({
          title: '确认覆盖原稿？',
          message: confirmDestructiveText(ctx),
          confirmLabel: '覆盖并转写',
          destructive: true,
        }))
      ) return;
    }
    if (
      transcribeTask.target === 'alt' &&
      plan.apply === 'replace' &&
      dual.exists &&
      dual.engine !== engine
    ) {
      if (
        !(await confirmSheet({
          title: '替换当前第二版？',
          message: `整片重转会把第二版整列换成 ${labelOf(engine)} 的结果（现有 ${altEngineLabel()} · ${dual.count} 条）。\n核对台不受影响。`,
          confirmLabel: '替换并转写',
          destructive: true,
        }))
      ) {
        return;
      }
    }
    noteSubmit({
      engine,
      target: transcribeTask.target,
      startText: transcribeTask.scope.startText,
      endText: transcribeTask.scope.endText,
      label: transcribeTask.scope.label,
      apply: plan.apply,
    });
    void startTranscribe(
      {
        engine,
        outputFormat,
        startText: transcribeTask.scope.startText,
        endText: transcribeTask.scope.endText,
        absoluteTimeline: effectiveAbsolute,
        apply: plan.apply,
        altReview: plan.altReview,
        dualEngine: plan.dualEngine || undefined,
      },
      parseTimeInput,
    );
  }
</script>

<div class="transcribe-pane">
  <div class="top-strip">
    <div class="top-strip-inner">
      {#if showAlignDock}
        <RunDock
          summary={alignDockSummary}
          detail="已有定稿台本按逐字时间精对齐，完成后写进核对台"
          blocked={alignBlocked}
          buttonLabel={alignDockState === 'error' ? '重试对齐' : '开始台本对齐'}
          disabled={!app.media || !app.connected || scriptAlign.parsing || !alignAsset?.installed || !alignLines.length}
          state={alignDockState}
          pct={scriptAlign.percent}
          stage={scriptAlign.stage || '对齐中'}
          statusText={scriptAlign.result ? `已对齐 ${scriptAlign.result.cue_count} 条字幕` : ''}
          statusNote={scriptAlign.result?.unmatched ? `未匹配 ${scriptAlign.result.unmatched} 行` : ''}
          error={scriptAlign.error}
          doneCta={scriptAlign.result ? { label: '去核对台', onclick: () => setView('review') } : null}
          savedPath=""
          onrun={() => void submitScriptAlign()}
          oncancel={() => cancelScriptAlign()}
          onreveal={() => {}}
        />
      {:else}
        <RunDock
          summary={dockSummary}
          detail={plan.hint}
          blocked={plan.blocked}
          buttonLabel={dockState === 'error'
            ? transcribeTask.target === 'alt'
              ? '重试生成第二版'
              : '重试转写'
            : plan.button}
          disabled={!app.media || !app.connected || !hasEnabledEngine}
          state={dockState}
          {pct}
          stage={app.job?.stage ?? ''}
          statusText={doneInfo.text}
          statusNote={doneInfo.note}
          error={app.job?.error ?? ''}
          doneCta={doneCta}
          savedPath={dockState === 'done' ? app.lastSavedPath : ''}
          onrun={go}
          oncancel={cancelJob}
          onreveal={revealSaved}
        >
          {#snippet extraActions()}
            {#if dockState === 'error'}
              <MacButton variant="ghost" size="sm" onclick={() => openSettings('env')} title="打开环境与诊断查看日志">
                <Icon name="doc" size={11} />查看日志
              </MacButton>
            {/if}
            <MacButton
              variant="secondary"
              size="sm"
              onclick={() => setView('report')}
              disabled={!app.report && !(dockState === 'error' && app.job)}
              title={dockState === 'error' && app.job
                ? '查看本次失败的任务报告'
                : app.report
                  ? '查看本次转写的任务详报'
                  : '跑完一次转写后才有报告'}
            >
              <Icon name="report" size={11} />任务报告
            </MacButton>
          {/snippet}
        </RunDock>
      {/if}
      <div class="wf-tabbar">
        <TabBar
          value={workflowTab}
          options={workflowOptions}
          ariaLabel="转写工作流"
          onchange={(v) => (workflowTab = v as WorkflowTab)}
        />
      </div>
    </div>
  </div>

  <div class="main-scroll">
    {#if workflowTab === 'align'}
      <ScriptAlignCard />
    {:else}
    <div class="tr-layout">
      <div class="tr-main">
        <OutputModeCards
          value={transcribeTask.target}
          hasCues={cues.length > 0}
          dualCount={dualCandidates.length}
          onchange={(v) => chooseTarget(v)}
        />

        <InsetGroup title="识别引擎">
          {#snippet headerAction()}
            <MacButton variant="ghost" size="sm" onclick={() => openSettings('engines')}>
              <Icon name="gear" size={11} />管理引擎
            </MacButton>
          {/snippet}

          <EngineChoiceList
            bind:engine
            engines={enabledEngines}
            onmanage={() => openSettings('engines')}
          />

          {#if transcribeTask.target === 'both'}
            <InsetRow label="副引擎" sublabel="写进第二版（只读对照）" compact>
              <div class="duo-inline">
                <div class="duo-field">
                  <SelectControl
                    selectClass="duo-select"
                    bind:value={secondaryEngine}
                    ariaLabel="副引擎"
                  >
                    {#each dualCandidates as item (item.key)}
                      <option value={item.key}>{item.label}</option>
                    {/each}
                  </SelectControl>
                </div>
                <MacButton
                  variant="ghost"
                  size="sm"
                  onclick={swapRoles}
                  disabled={!secondaryEngine}
                  title="交换主 / 副引擎"
                >
                  <Icon name="split" size={11} />交换
                </MacButton>
              </div>
            </InsetRow>
          {/if}
        </InsetGroup>

        <InsetGroup title="范围与波形">
          <WaveformScopeStrip
            mediaId={app.media?.id ?? ''}
            duration={app.media?.duration ?? 0}
            connected={app.connected}
            {startSec}
            {endSec}
            isRange={rangeEditing}
            {sourceText}
            onSelectRange={handleWaveformRange}
          >
            {#snippet actions()}
              <SegmentedControl
                options={scopeOptions}
                value={rangeEditing ? 'range' : 'full'}
                size="sm"
                ariaLabel="本次范围"
                onchange={(v) => {
                  if (v === 'full') useWhole();
                  else void startRangeEditing();
                }}
              />
            {/snippet}
          </WaveformScopeStrip>

          {#if rangeEditing}
            <InsetRow
              label="起止时间"
              sublabel="留空任一端按片头 / 片尾计，也可直接在上方波形拖拽划区"
            >
              <div class="range-controls">
                <input
                  class="range-input mono"
                  bind:this={startInput}
                  value={transcribeTask.scope.startText}
                  placeholder="片头"
                  aria-label="起始时间"
                  spellcheck="false"
                  oninput={(e) => touchScope(e.currentTarget.value, transcribeTask.scope.endText)}
                />
                <span class="dash" aria-hidden="true">–</span>
                <input
                  class="range-input mono"
                  value={transcribeTask.scope.endText}
                  placeholder="片尾"
                  aria-label="结束时间"
                  spellcheck="false"
                  oninput={(e) =>
                    touchScope(transcribeTask.scope.startText, e.currentTarget.value)}
                />
                <label
                  class="check"
                  title={absoluteLocked
                    ? '「替换选区」必须用原片绝对时间轴'
                    : '用原片时间轴编号，而不是从区间起点重新计时'}
                >
                  <CheckBox
                    checked={effectiveAbsolute}
                    disabled={absoluteLocked}
                    ariaLabel="绝对时间轴"
                    onclick={() => (absolute = !effectiveAbsolute)}
                  />
                  绝对时间轴
                </label>
              </div>
            </InsetRow>
          {/if}
        </InsetGroup>

        <InsetGroup title="输出设置">
          {#if plan.choices.length}
            <InsetRow
              label="写入方式"
              info={applyHint(plan.apply, ctx)}
              compact
            >
              <SegmentedControl
                options={applyOptions}
                value={plan.apply}
                size="sm"
                ariaLabel="结果写入方式"
                onchange={(v) => (applyMode = v as ApplyMode)}
              />
            </InsetRow>
          {/if}

          {#if plan.warning}
            <InlineNotice tone="warn" class="inline-warn">
              <span>{plan.warning}</span>
            </InlineNotice>
          {/if}

          <InsetRow
            label="人声分离"
            info="用 Demucs 分离人声与伴奏；首次下载 80MB 并自动缓存。"
            compact
          >
            <ToggleSwitch
              size="sm"
              checked={vocalSeparation.enabled}
              disabled={!canSeparate}
              ariaLabel="强 BGM / 歌曲分离"
              title="使用 Demucs 分离人声"
              onclick={() => (vocalSeparation.enabled = !vocalSeparation.enabled)}
            />
          </InsetRow>

          {#if vocalSeparation.enabled}
            <InsetRow
              label="分离用途"
              info={vocalSeparation.mode === 'vad_only'
                ? '切分看干净人声、识别听原声，保住日语清辅音细节。'
                : '分离人声直接送识别，仅在人声被彻底盖死时使用。'}
              compact
            >
              <SegmentedControl
                options={sepModeOptions}
                bind:value={vocalSeparation.mode}
                size="sm"
                ariaLabel="人声分离用途"
              />
            </InsetRow>
          {/if}
        </InsetGroup>

        <ExpertParamsDrawer {engine} bind:outputFormat />
      </div>

      <div class="tr-rail">
        <TranscriptState
          {primaryEngineKey}
          {primaryEngineLabel}
          target={transcribeTask.target}
          lastRun={lastRunView}
          {estimatedRamGb}
          {ramWarn}
          engineInstalled={currentEngine ? Boolean(currentEngine.installed) : true}
          engineApproxLabel={currentEngine?.approx_label ?? ''}
          onSuggestAlt={suggestAlt}
          onPickAlt={() => chooseTarget('alt')}
          onReplayAlt={replayLastAsAlt}
        />
      </div>
    </div>
    {/if}
  </div>
</div>

<style>
  .transcribe-pane {
    padding: 0;
    overflow: hidden;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--canvas);
  }

  .top-strip {
    flex: 0 0 auto;
    padding: 0 var(--sp-8);
    border-bottom: 1px solid var(--line);
    background: var(--canvas);
    min-width: 0;
  }
  .top-strip-inner {
    width: 100%;
    max-width: 1080px;
    margin: 0 auto;
  }
  .wf-tabbar {
    height: 34px;
    display: flex;
    align-items: stretch;
    border-top: 0.5px solid var(--line-2);
  }
  .wf-tabbar :global(.ui-tabbar) {
    border-bottom: 0;
  }
  .duo-inline {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }

  .main-scroll {
    overflow-y: auto;
    flex: 1;
    min-height: 0;
    padding: var(--sp-5) var(--sp-8) var(--sp-10);
  }

  .tr-layout {
    width: 100%;
    max-width: 1080px;
    margin: 0 auto;
    display: grid;
    grid-template-columns: minmax(0, 1fr) 308px;
    gap: var(--sp-6);
    align-items: start;
  }
  .tr-main {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }
  /* 右栏 Sticky 紧凑摘要（Stage 4B）：主列滚动时右栏始终锚定可见；
     窗口太矮时右栏内部自己滚，不把底部入口挤没。 */
  .tr-rail {
    min-width: 0;
    position: sticky;
    top: 0;
    align-self: start;
    max-height: calc(100vh - var(--topbar-h) - var(--statusbar-h) - 128px);
    overflow-y: auto;
    overscroll-behavior: contain;
  }

  .range-controls {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .range-input {
    width: 100px;
    height: 26px;
    border: 0.5px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font-size: 12px;
    padding: 0 7px;
  }
  .range-input:hover {
    background: var(--input-bg-hover);
  }
  .range-input:focus {
    outline: none;
    background: var(--input-bg-focus);
    border-color: var(--accent);
  }
  .range-input.mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .dash {
    color: var(--ink-3);
  }
  .check {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 12px;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .check input {
    margin: 0;
    accent-color: var(--accent);
  }

  .inline-warn {
    align-items: center;
    border-radius: 0;
    border-top: 0.5px solid var(--line-2);
    padding: var(--sp-2) var(--sp-4);
    font-size: 11.5px;
  }

  .duo-primary {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--accent-text);
  }

  .duo-field {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-width: 0;
    height: 26px;
    border: 0.5px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    padding-right: 6px;
  }
  .duo-field:focus-within {
    border-color: var(--accent);
    background: var(--input-bg-focus);
  }
  .duo-select {
    appearance: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
    background: transparent;
    border: 0;
    border-radius: var(--rad-control);
    padding: 0 var(--sp-4) 0 var(--sp-2);
    height: 24px;
    max-width: 190px;
    min-width: 120px;
  }
  .duo-select:focus {
    outline: none;
  }
  .duo-field :global(svg) {
    position: absolute;
    right: 6px;
    pointer-events: none;
    color: var(--ink-3);
  }

  @media (max-width: 1080px) {
    .tr-layout {
      grid-template-columns: minmax(0, 1fr) 268px;
      gap: var(--sp-5);
    }
  }
  @media (max-width: 960px) {
    .tr-layout {
      grid-template-columns: minmax(0, 1fr);
    }
    .tr-rail {
      position: static;
      max-height: none;
      overflow: visible;
    }
  }
  @media (max-width: 900px) {
    .top-strip,
    .main-scroll {
      padding-left: var(--sp-4);
      padding-right: var(--sp-4);
    }
  }
</style>
