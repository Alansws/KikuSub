<script lang="ts">
  /**
   * 「时间轴体检」列表 —— 质检待核面板的第二个来源（Phase 3 升级版）。
   *
   * 能力闭环（不逼用户来回切 Tab）：
   * 1. 纳入平行译文轨 CPS 检测 + 句内硬换行检测 + 日文 0.35s 闪轴放宽 + 单条超时（>7s）明示；
   * 2. 统一章节胶囊筛选（与人耳交接 / 听写补漏共享 `qaView.chapterId`）；
   * 3. 卡片原地闭环：「收拢重叠 / 贴齐间隙」「合为单行」「切分」「快编」「忽略（持久化）」；
   * 4. 顶部批量操作：「一键清理换行」「一键对齐全部」「恢复已忽略」，全部走一步 ⌘Z 历史。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, SelectControl } from '../ui';
  import { api } from '../../lib/api';
  import { chapters } from '../../lib/chapters.svelte';
  import { glossary } from '../../lib/glossary.svelte';
  import { flattenNewlines } from '../../lib/punctuation';
  import { cuesWithIds } from '../../lib/replaceAllCues';
  import {
    buildQaChapterRanges,
    qaView,
    setQaChapter,
    setTimelinePreset,
    spanInChapter,
    type TimelineFilter,
  } from '../../lib/qaView.svelte';
  import {
    app,
    applyCueSnapshot,
    applyCueTimes,
    jumpToCue,
    loadCueHistory,
    loadTranslations,
    play,
    scheduleDraftSave,
    splitCueAt,
    toast,
    updateCue,
  } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';
  import {
    DLSITE_LANG_PROFILES,
    LANG_PROFILES,
    chooseSplitTime,
    minGapMs,
    planAllTimelineFixes,
    planCharsetFix,
    planTimelineFix,
    timelineKindLabel,
    timelineQaCounts,
    timelineQaIssues,
    type TimelineQaIssue,
    type TimelineQaKind,
    type TimelineQaPreset,
  } from '../../lib/timelineQa';
  import {
    dismissTimelineIssue,
    dismissedSetFor,
    mediaDismissKey,
    restoreAllTimelineIssues,
    restoreTimelineIssue,
  } from '../../lib/timelineQaDismiss.svelte';

  const activeTrack = $derived(app.translations[app.trackLang]);
  const translationTexts = $derived(
    activeTrack && activeTrack.texts.length === app.cues.length ? activeTrack.texts : undefined,
  );
  const mediaKey = $derived(mediaDismissKey(app.media));
  const dismissedIds = $derived(dismissedSetFor(mediaKey));

  const allIssues = $derived(
    timelineQaIssues(app.cues, {
      fps: app.media?.video_fps,
      translations: translationTexts,
      targetLang: app.trackLang,
      preset: qaView.timelinePreset,
      glossaryEntities: glossary.entries,
    }),
  );
  const activeAll = $derived(allIssues.filter((it) => !dismissedIds.has(it.id)));
  const dismissedAll = $derived(allIssues.filter((it) => dismissedIds.has(it.id)));

  const chapterRanges = $derived(
    buildQaChapterRanges(chapters.marks ?? [], Number(app.media?.duration ?? 0)),
  );
  $effect(() => {
    if (qaView.chapterId !== 'all' && !chapterRanges.some((c) => c.id === qaView.chapterId)) {
      setQaChapter('all');
    }
  });

  const activeChapter = $derived(
    qaView.chapterId === 'all'
      ? null
      : (chapterRanges.find((c) => c.id === qaView.chapterId) ?? null),
  );

  const activeScoped = $derived(
    activeChapter
      ? activeAll.filter((it) => spanInChapter(it.start, it.end, activeChapter))
      : activeAll,
  );
  const dismissedScoped = $derived(
    activeChapter
      ? dismissedAll.filter((it) => spanInChapter(it.start, it.end, activeChapter))
      : dismissedAll,
  );

  const counts = $derived(timelineQaCounts(activeScoped));
  const gapMs = $derived(minGapMs(app.media?.video_fps));
  const collideCount = $derived(counts.overlap + counts.gap);
  const newlineCount = $derived(counts.newline);

  let aligningAll = $state(false);
  let flatteningAll = $state(false);
  let busyId = $state('');

  // 原地快编状态
  let editingId = $state('');
  let editSource = $state('');
  let editTarget = $state('');
  let editStart = $state(0);
  let editEnd = $state(0);
  let editSaving = $state(false);

  const FILTERS: { key: Exclude<TimelineFilter, 'dismissed'>; label: string; kinds: TimelineQaKind[] }[] = [
    {
      key: 'all',
      label: '全部',
      kinds: [
        'cps',
        'flash',
        'ghost',
        'overlap',
        'gap',
        'newline',
        'charset',
        'omit',
        'glossary',
        'untranslated',
        'cpl',
      ],
    },
    { key: 'read', label: '速度', kinds: ['cps'] },
    { key: 'time', label: '长短', kinds: ['flash', 'ghost'] },
    { key: 'collide', label: '碰撞', kinds: ['overlap', 'gap'] },
    { key: 'newline', label: '换行', kinds: ['newline'] },
    { key: 'text', label: '规范', kinds: ['charset', 'omit', 'glossary', 'untranslated', 'cpl'] },
  ];

  const PRESET_OPTIONS: { value: TimelineQaPreset; label: string }[] = [
    { value: 'standard', label: '影视通用' },
    { value: 'dlsite', label: 'DLsite 音声' },
  ];

  $effect(() => {
    if (qaView.timelineFilter === 'dismissed' && dismissedScoped.length === 0) {
      qaView.timelineFilter = 'all';
    }
  });

  const shown = $derived.by(() => {
    if (qaView.timelineFilter === 'dismissed') return dismissedScoped;
    const active = FILTERS.find((item) => item.key === qaView.timelineFilter);
    if (!active || qaView.timelineFilter === 'all') return activeScoped;
    return activeScoped.filter((issue) => active.kinds.includes(issue.kind));
  });

  function locate(issue: TimelineQaIssue) {
    if (issue.cue_index < 0 || issue.cue_index >= app.cues.length) return;
    jumpToCue(issue.cue_index);
  }

  function advanceAfter(handledId: string) {
    const idx = shown.findIndex((it) => it.id === handledId);
    const next =
      shown.slice(idx + 1).find((it) => it.id !== handledId) ??
      shown.find((it) => it.id !== handledId);
    if (next) locate(next);
  }

  async function align(issue: TimelineQaIssue) {
    const changes = planTimelineFix(issue, app.cues);
    if (!changes) {
      toast('这两句没法自动对齐，请手动拖一下时间轴', 'warn');
      return;
    }
    const verb = issue.kind === 'overlap' ? '消除碰撞' : '贴齐间隙';
    await applyCueTimes(changes, `对齐时间轴：${verb}`);
    toast(`已${verb}（0ms 间隙，⌘Z 可撤回）`);
  }

  async function alignAll() {
    if (aligningAll) return;
    const plan = planAllTimelineFixes(app.cues, { fps: app.media?.video_fps });
    const scopedIndices = activeChapter
      ? new Set(
          app.cues
            .map((c, i) => (spanInChapter(c.start, c.end, activeChapter) ? i : -1))
            .filter((i) => i >= 0),
        )
      : null;
    const changes = scopedIndices
      ? plan.changes.filter((ch) => scopedIndices.has(ch.index))
      : plan.changes;
    const fixedTotal = scopedIndices ? changes.length : plan.fixedOverlaps + plan.fixedGaps;
    if (!changes.length) {
      if (plan.skipped > 0) {
        toast(`有 ${plan.skipped} 处完全重叠无法自动收拢，请手动拖动时间轴`, 'warn');
      } else {
        toast('没有需要对齐的碰撞或极短间隙');
      }
      return;
    }
    aligningAll = true;
    try {
      await applyCueTimes(changes, `一键对齐 ${fixedTotal} 处碰撞与间隙`);
      const extra = plan.skipped > 0 ? `，另有 ${plan.skipped} 处需手动调整` : '';
      toast(`已对齐 ${fixedTotal} 处碰撞与间隙（⌘Z 可撤回）${extra}`);
    } finally {
      aligningAll = false;
    }
  }

  async function flattenSingle(issue: TimelineQaIssue) {
    if (busyId) return;
    busyId = issue.id;
    try {
      const targetIdxSet = new Set(issue.indices);
      let srcChanged = 0;
      let trChanged = 0;
      const nextCues = cuesWithIds(
        app.cues,
        app.cues.map((c, idx) => {
          if (!targetIdxSet.has(idx)) return c.text;
          const flat = flattenNewlines(c.text);
          if (flat.newlines > 0 && flat.text !== c.text) srcChanged += 1;
          return flat.text;
        }),
      );
      let nextTexts: string[] | undefined;
      if (translationTexts) {
        const mapped = translationTexts.map((t, idx) => {
          if (!targetIdxSet.has(idx)) return t;
          const flat = flattenNewlines(t);
          if (flat.newlines > 0 && flat.text !== t) trChanged += 1;
          return flat.text;
        });
        if (trChanged > 0) nextTexts = mapped;
      }
      if (!srcChanged && !trChanged) {
        toast('这条字幕已经没有句内换行了');
        return;
      }
      const nextAfter =
        shown.find((it, i) => i > shown.findIndex((x) => x.id === issue.id)) ??
        shown.find((it) => it.id !== issue.id);
      const data = await api.replaceAll({
        label: '合为单行（清理句内换行）',
        cues: srcChanged ? nextCues : undefined,
        lang: nextTexts ? app.trackLang : '',
        texts: nextTexts,
      });
      applyCueSnapshot(data);
      if (nextTexts) await loadTranslations({ keepPref: true });
      scheduleDraftSave();
      void loadCueHistory();
      toast('已合为单行（⌘Z 可撤回）');
      if (nextAfter) locate(nextAfter);
    } catch (err) {
      toast((err as Error).message || '合为单行失败', 'error');
    } finally {
      busyId = '';
    }
  }

  async function flattenAllNewlines() {
    if (flatteningAll) return;
    const nlIssues = activeScoped.filter((it) => it.kind === 'newline');
    if (!nlIssues.length) {
      toast('没有可清理的句内硬换行');
      return;
    }
    const targetIndices = new Set<number>();
    for (const it of nlIssues) {
      for (const idx of it.indices) targetIndices.add(idx);
    }
    let srcChanged = 0;
    let trChanged = 0;
    const nextCues = cuesWithIds(
      app.cues,
      app.cues.map((c, idx) => {
        if (!targetIndices.has(idx)) return c.text;
        const flat = flattenNewlines(c.text);
        if (flat.newlines > 0 && flat.text !== c.text) srcChanged += 1;
        return flat.text;
      }),
    );
    let nextTexts: string[] | undefined;
    if (translationTexts) {
      const mapped = translationTexts.map((t, idx) => {
        if (!targetIndices.has(idx)) return t;
        const flat = flattenNewlines(t);
        if (flat.newlines > 0 && flat.text !== t) trChanged += 1;
        return flat.text;
      });
      if (trChanged > 0) nextTexts = mapped;
    }
    if (!srcChanged && !trChanged) {
      toast('没有需要合并的句内换行');
      return;
    }
    flatteningAll = true;
    try {
      const parts = [
        srcChanged ? `原文 ${srcChanged} 条` : '',
        trChanged ? `译文 ${trChanged} 条` : '',
      ].filter(Boolean);
      const data = await api.replaceAll({
        label: `清理句内换行（${parts.join(' / ')}）`,
        cues: srcChanged ? nextCues : undefined,
        lang: nextTexts ? app.trackLang : '',
        texts: nextTexts,
      });
      applyCueSnapshot(data);
      if (nextTexts) await loadTranslations({ keepPref: true });
      scheduleDraftSave();
      void loadCueHistory();
      toast(`已清理句内换行：${parts.join('、')}（⌘Z 可一步撤回）`);
    } catch (err) {
      toast((err as Error).message || '批量清理换行失败', 'error');
    } finally {
      flatteningAll = false;
    }
  }

  /** 一键净化 `charset` 卡片：清掉控制符 / 乱码 / 残留标签与英文行弯引号，一步 ⌘Z 可撤回。 */
  async function sanitizeIssue(issue: TimelineQaIssue) {
    if (busyId) return;
    busyId = issue.id;
    try {
      const plan = planCharsetFix(issue, app.cues, {
        translations: translationTexts,
        targetLang: app.trackLang,
      });
      if (!plan.length) {
        toast('这条没有可自动净化的字符（署名等请手动删改）');
        return;
      }
      const srcMap = new Map<number, string>();
      const trMap = new Map<number, string>();
      for (const change of plan) {
        if (change.track === 'source') srcMap.set(change.index, change.text);
        else trMap.set(change.index, change.text);
      }
      const nextCues = srcMap.size
        ? cuesWithIds(
            app.cues,
            app.cues.map((c, idx) => srcMap.get(idx) ?? c.text),
          )
        : undefined;
      const nextTexts =
        trMap.size && translationTexts
          ? translationTexts.map((t, idx) => trMap.get(idx) ?? t)
          : undefined;
      const nextAfter =
        shown.find((it, i) => i > shown.findIndex((x) => x.id === issue.id)) ??
        shown.find((it) => it.id !== issue.id);
      const data = await api.replaceAll({
        label: '净化特殊字符 / 残留标签',
        cues: nextCues,
        lang: nextTexts ? app.trackLang : '',
        texts: nextTexts,
      });
      applyCueSnapshot(data);
      if (nextTexts) await loadTranslations({ keepPref: true });
      scheduleDraftSave();
      void loadCueHistory();
      toast('已净化特殊字符 / 残留标签（⌘Z 可撤回）');
      if (nextAfter) locate(nextAfter);
    } catch (err) {
      toast((err as Error).message || '净化失败', 'error');
    } finally {
      busyId = '';
    }
  }

  async function splitIssue(issue: TimelineQaIssue) {
    if (busyId) return;
    const cue = app.cues[issue.cue_index];
    if (!cue) return;
    const at = chooseSplitTime(cue.start, cue.end, play.time);
    if (at === null) {
      toast('这条字幕太短，无法继续切分', 'warn');
      return;
    }
    busyId = issue.id;
    try {
      await splitCueAt(issue.cue_index, at);
    } finally {
      busyId = '';
    }
  }

  function startInlineEdit(issue: TimelineQaIssue) {
    if (editingId === issue.id) {
      editingId = '';
      return;
    }
    const cue = app.cues[issue.cue_index];
    if (!cue) return;
    editingId = issue.id;
    editSource = cue.text;
    editTarget = translationTexts ? String(translationTexts[issue.cue_index] ?? '') : '';
    editStart = cue.start;
    editEnd = cue.end;
    locate(issue);
  }

  function nudgeEdit(edge: 'start' | 'end', delta: number) {
    const dur = Number(app.media?.duration ?? 0);
    if (edge === 'start') {
      const next = Math.max(0, Math.round((editStart + delta) * 1000) / 1000);
      if (next < editEnd - 0.05) editStart = next;
    } else {
      const ceiling = dur > 0 ? dur : editEnd + 60;
      const next = Math.min(ceiling, Math.round((editEnd + delta) * 1000) / 1000);
      if (next > editStart + 0.05) editEnd = next;
    }
  }

  async function saveInlineEdit(issue: TimelineQaIssue) {
    if (editSaving) return;
    const cue = app.cues[issue.cue_index];
    if (!cue) {
      editingId = '';
      return;
    }
    const srcTextChanged = editSource !== cue.text;
    const timeChanged =
      Math.abs(editStart - cue.start) > 1e-4 || Math.abs(editEnd - cue.end) > 1e-4;
    const origTarget = translationTexts ? String(translationTexts[issue.cue_index] ?? '') : '';
    const trChanged = Boolean(translationTexts && editTarget !== origTarget);

    if (!srcTextChanged && !timeChanged && !trChanged) {
      editingId = '';
      return;
    }
    editSaving = true;
    try {
      if (trChanged) {
        const nextCues =
          srcTextChanged || timeChanged
            ? cuesWithIds(
                app.cues.map((c, idx) =>
                  idx === issue.cue_index ? { ...c, start: editStart, end: editEnd, text: editSource } : c,
                ),
                app.cues.map((c, idx) => (idx === issue.cue_index ? editSource : c.text)),
              )
            : undefined;
        const nextTexts = translationTexts!.map((t, idx) =>
          idx === issue.cue_index ? editTarget : t,
        );
        const data = await api.replaceAll({
          label: `时间轴快编 #${issue.cue_index + 1}`,
          cues: nextCues,
          lang: app.trackLang,
          texts: nextTexts,
        });
        applyCueSnapshot(data);
        await loadTranslations({ keepPref: true });
        scheduleDraftSave();
        void loadCueHistory();
      } else {
        await updateCue(
          issue.cue_index,
          { start: editStart, end: editEnd, text: editSource },
          `时间轴快编 #${issue.cue_index + 1}`,
        );
      }
      editingId = '';
      toast('已保存修改（⌘Z 可撤回）');
    } catch (err) {
      toast((err as Error).message || '保存失败', 'error');
    } finally {
      editSaving = false;
    }
  }

  function dismissOne(issue: TimelineQaIssue) {
    if (!mediaKey || !issue.dismissible) return;
    if (editingId === issue.id) editingId = '';
    advanceAfter(issue.id);
    dismissTimelineIssue(mediaKey, issue.id);
    toast('已忽略此条提示（可在「已忽略」中恢复）');
  }

  function restoreOne(issue: TimelineQaIssue) {
    if (!mediaKey) return;
    restoreTimelineIssue(mediaKey, issue.id);
    toast('已恢复该条时间轴提示');
  }

  function restoreAll() {
    if (!mediaKey) return;
    restoreAllTimelineIssues(mediaKey);
    qaView.timelineFilter = 'all';
    toast('已恢复本片全部已忽略的时间轴提示');
  }

  const severityLabel = (issue: TimelineQaIssue) =>
    issue.severity === 'error' ? '必须处理' : '建议处理';
</script>

<div class="tqa">
  <div class="preset-bar">
    <span class="preset-title">体检规范</span>
    <SelectControl
      class="tqa-preset"
      selectClass="tqa-preset-sel"
      size="sm"
      value={qaView.timelinePreset}
      options={PRESET_OPTIONS}
      ariaLabel="时间轴体检规范"
      title="切换时间轴体检采用的规范（影视通用 / DLsite 音声）"
      onchange={(e) => setTimelinePreset(e.currentTarget.value as TimelineQaPreset)}
    />
  </div>
  {#if app.cues.length}
    {#if qaView.timelineFilter === 'dismissed'}
      <div class="batch-bar">
        <span class="batch-meta">已忽略 {dismissedScoped.length} 处提示</span>
        <MacButton variant="ghost" size="sm" class="act" onclick={restoreAll}>
          全部恢复
        </MacButton>
      </div>
    {:else if (collideCount > 0 && (qaView.timelineFilter === 'all' || qaView.timelineFilter === 'collide')) || (newlineCount > 0 && (qaView.timelineFilter === 'all' || qaView.timelineFilter === 'newline'))}
      <div class="batch-bar">
        <span class="batch-meta">
          {counts.total} 处问题
        </span>
        <div class="batch-acts">
          {#if newlineCount > 0 && (qaView.timelineFilter === 'all' || qaView.timelineFilter === 'newline')}
            <MacButton
              variant="secondary"
              size="sm"
              class="act"
              onclick={() => void flattenAllNewlines()}
              disabled={flatteningAll}
              title="合并范围内句内换行（原文/译文同步，可 ⌘Z）"
            >
              {flatteningAll ? '清理中…' : `清理换行 (${newlineCount})`}
            </MacButton>
          {/if}
          {#if collideCount > 0 && (qaView.timelineFilter === 'all' || qaView.timelineFilter === 'collide')}
            <MacButton
              variant="primary"
              size="sm"
              class="act"
              onclick={() => void alignAll()}
              disabled={aligningAll}
              title="将所有碰撞与极短间隙一次性收拢为 0ms 无缝衔接（⌘Z 可撤回）"
            >
              {aligningAll ? '对齐中…' : '一键对齐'}
            </MacButton>
          {/if}
        </div>
      </div>
    {/if}
  {/if}

  <div class="tqa-body">
    {#if !app.cues.length}
      <div class="tqa-empty">
        <div class="tqa-empty-icon"><Icon name="wave" size={18} /></div>
        <div class="tqa-empty-title">还没有可体检的字幕</div>
        <div class="tqa-empty-sub">转写完成或导入字幕后，这里会按 CPS、时长、碰撞与句内换行逐条列出。</div>
      </div>
    {:else if !shown.length}
      <div class="tqa-empty">
        <div class="tqa-empty-icon"><Icon name="check" size={18} /></div>
        <div class="tqa-empty-title">
          {qaView.timelineFilter === 'all'
            ? '时间轴体检通过'
            : `没有「${FILTERS.find((f) => f.key === qaView.timelineFilter)?.label ?? '已忽略'}」问题`}
        </div>
        <div class="tqa-empty-sub">
          {#if qaView.timelinePreset === 'dlsite'}
            标准：单条 {DLSITE_LANG_PROFILES.ja.minDur}s–{DLSITE_LANG_PROFILES.ja.maxDur}s；仅多人对白(-
            )允许换行；CPS 中文 ≤ {DLSITE_LANG_PROFILES.zh.cps}、日文 ≤ {DLSITE_LANG_PROFILES.ja.cps}、英文 ≤
            {DLSITE_LANG_PROFILES.en.cps} 字/秒；间隙 ≥ {gapMs}ms（碰撞必须消除）。
          {:else}
            标准：中文 ≤ {LANG_PROFILES.zh.cps}、日文 ≤ {LANG_PROFILES.ja.cps}、英文 ≤
            {LANG_PROFILES.en.cps} 字/秒；日文 ≥ {LANG_PROFILES.ja.minDur}s、单条 ≤ {LANG_PROFILES.zh.maxDur}s；间隙 ≥ {gapMs}ms。
          {/if}
        </div>
      </div>
    {:else}
      {#each shown as issue (issue.id)}
        {@const isDismissedView = qaView.timelineFilter === 'dismissed'}
        {@const isEditing = editingId === issue.id}
        {@const cueObj = app.cues[issue.cue_index]}
        {@const canSplit =
          !isDismissedView &&
          (issue.kind === 'ghost' || issue.kind === 'cps' || issue.kind === 'cpl') &&
          Boolean(cueObj && chooseSplitTime(cueObj.start, cueObj.end, play.time) !== null)}
        <article class="item" class:error={issue.severity === 'error'} class:dismissed={isDismissedView}>
          <button class="main" onclick={() => locate(issue)} title="定位到这一句">
            <span class="line1">
              <i class="dot" aria-hidden="true"></i>
              <span class="kind">{timelineKindLabel(issue.kind, qaView.timelinePreset)}</span>
              <span class="sev">{severityLabel(issue)}</span>
              <span class="time">
                {tcShort(issue.start)}{issue.kind === 'gap' || issue.kind === 'overlap'
                  ? ` ⇢ ${tcShort(issue.end)}`
                  : ''}
              </span>
            </span>
            {#if issue.text}
              <span class="text">{issue.text}</span>
            {/if}
            <span class="detail">{issue.detail}</span>
          </button>

          {#if isEditing}
            <div class="inline-edit">
              <div class="ie-times">
                <div class="ie-trow">
                  <span class="ie-tgroup">
                    <span class="ie-tlbl">起</span>
                    <span class="ie-tval">{tcShort(editStart)}</span>
                    <button type="button" class="ie-nudge" onclick={() => nudgeEdit('start', -0.1)} title="起点提前 0.1 秒">-0.1</button>
                    <button type="button" class="ie-nudge" onclick={() => nudgeEdit('start', 0.1)} title="起点推后 0.1 秒">+0.1</button>
                  </span>
                  <span class="ie-dur">{Math.max(0, editEnd - editStart).toFixed(2)}s</span>
                </div>
                <div class="ie-trow">
                  <span class="ie-tgroup">
                    <span class="ie-tlbl">止</span>
                    <span class="ie-tval">{tcShort(editEnd)}</span>
                    <button type="button" class="ie-nudge" onclick={() => nudgeEdit('end', -0.1)} title="终点提前 0.1 秒">-0.1</button>
                    <button type="button" class="ie-nudge" onclick={() => nudgeEdit('end', 0.1)} title="终点推后 0.1 秒">+0.1</button>
                  </span>
                </div>
              </div>
              <textarea
                class="ie-area"
                rows="2"
                bind:value={editSource}
                aria-label="编辑原文"
                onkeydown={(e) => {
                  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                    e.preventDefault();
                    void saveInlineEdit(issue);
                  }
                }}
              ></textarea>
              {#if translationTexts}
                <textarea
                  class="ie-area ie-tr"
                  rows="2"
                  bind:value={editTarget}
                  aria-label="编辑译文"
                  onkeydown={(e) => {
                    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                      e.preventDefault();
                      void saveInlineEdit(issue);
                    }
                  }}
                ></textarea>
              {/if}
              <div class="ie-acts">
                <MacButton
                  variant="primary"
                  size="sm"
                  class="act"
                  disabled={editSaving}
                  onclick={() => void saveInlineEdit(issue)}
                >
                  {editSaving ? '保存中…' : '保存'}
                </MacButton>
                <MacButton
                  variant="ghost"
                  size="sm"
                  class="act"
                  disabled={editSaving}
                  onclick={() => (editingId = '')}
                >
                  取消
                </MacButton>
              </div>
            </div>
          {/if}

          <div class="acts">
            {#if isDismissedView}
              <MacButton variant="secondary" size="sm" class="act" onclick={() => restoreOne(issue)}>
                恢复提示
              </MacButton>
            {:else}
              {#if issue.fix === 'align'}
                <MacButton variant="primary" size="sm" class="act" onclick={() => void align(issue)}>
                  {issue.kind === 'overlap' ? '收拢重叠' : '贴齐间隙'}
                </MacButton>
              {:else if issue.fix === 'flatten'}
                <MacButton
                  variant="primary"
                  size="sm"
                  class="act"
                  disabled={busyId === issue.id}
                  onclick={() => void flattenSingle(issue)}
                >
                  合为单行
                </MacButton>
              {/if}

              {#if issue.fix === 'sanitize'}
                <MacButton
                  variant="primary"
                  size="sm"
                  class="act"
                  disabled={busyId === issue.id}
                  onclick={() => void sanitizeIssue(issue)}
                  title="清除控制符、乱码与残留样式标签（英文行弯引号转半角，⌘Z 可撤回）"
                >
                  {busyId === issue.id ? '净化中…' : '一键净化'}
                </MacButton>
              {/if}

              {#if canSplit}
                <MacButton
                  variant={issue.kind === 'ghost' ? 'secondary' : 'ghost'}
                  size="sm"
                  class="act"
                  disabled={busyId === issue.id}
                  onclick={() => void splitIssue(issue)}
                  title="在播放头位置切分为两条（播放头不在句内时按中点切分，⌘Z 可撤回）"
                >
                  <Icon name="split" size={10} />切分
                </MacButton>
              {/if}

              {#if issue.kind !== 'overlap' && issue.kind !== 'gap'}
                <MacButton
                  variant="ghost"
                  size="sm"
                  class="act"
                  onclick={() => startInlineEdit(issue)}
                  title="在卡片内直接修改文本或起止时间"
                >
                  <Icon name="pencil" size={10} />{isEditing ? '收起' : '快编'}
                </MacButton>
              {/if}

              {#if issue.dismissible}
                <MacButton
                  variant="ghost"
                  size="sm"
                  class="act dismiss-btn"
                  onclick={() => dismissOne(issue)}
                  title="忽略此条提示（持久化保存，可随时在「已忽略」中恢复）"
                >
                  <Icon name="check" size={10} />忽略
                </MacButton>
              {/if}
            {/if}
          </div>
        </article>
      {/each}
    {/if}
  </div>
</div>

<style>
  .tqa {
    flex: 1 1 0;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    overflow-x: hidden;
    display: flex;
    flex-direction: column;
    min-height: 0;
    height: 100%;
    color: var(--ink);
  }
  .preset-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 2px var(--sp-2) 6px;
    flex: 0 0 auto;
    min-width: 0;
  }
  .preset-title {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .preset-bar :global(.tqa-preset) {
    flex: 0 1 auto;
    min-width: 0;
  }
  .preset-bar :global(.tqa-preset-sel) {
    height: 22px;
    font-size: var(--fs-label);
    font-weight: 550;
  }
  .chapter-pills {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding: 0 var(--sp-2) 6px;
    flex: 0 0 auto;
  }
  .ch-pill {
    appearance: none;
    border: 1px solid var(--line);
    background: var(--fill);
    color: var(--ink-2);
    border-radius: var(--rad-sm);
    padding: 2px 7px;
    font-size: var(--fs-label);
    line-height: 1.4;
    cursor: pointer;
    font-variant-numeric: tabular-nums;
    max-width: 140px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .ch-pill:hover {
    border-color: var(--line-2);
    color: var(--ink);
  }
  .ch-pill.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 600;
  }
  .filters-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0 var(--sp-2) var(--sp-2);
    flex: 0 0 auto;
    min-width: 0;
    max-width: 100%;
  }
  .filters-wrap {
    flex: 1 1 auto;
    min-width: 0;
  }
  .filters-wrap :global(.ui-seg-item) {
    padding: 0 3px;
    gap: 2px;
    font-size: var(--fs-label);
    min-width: 0;
  }
  .dismissed-pill {
    appearance: none;
    flex: 0 0 auto;
    border: 1px solid var(--line);
    background: var(--fill);
    color: var(--ink-3);
    border-radius: var(--rad-control);
    padding: 0 6px;
    height: 24px;
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    white-space: nowrap;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .dismissed-pill:hover {
    color: var(--ink);
    border-color: var(--line-2);
  }
  .dismissed-pill.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 600;
  }
  .batch-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
    max-width: 100%;
    margin: 0 var(--sp-2) var(--sp-2);
    padding: 5px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    flex: 0 0 auto;
  }
  .batch-meta {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .batch-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .tqa-body {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    padding: var(--sp-1) var(--sp-2) var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .item {
    display: flex;
    flex-direction: column;
    min-width: 0;
    max-width: 100%;
    border-radius: var(--rad-md);
    border: 1px solid var(--line);
    background: var(--surface);
    padding: var(--sp-2) 9px;
    gap: 5px;
    transition: border-color var(--dur-fast) var(--ease);
  }
  .item:hover {
    border-color: var(--line-2);
  }
  .item.dismissed {
    opacity: 0.72;
  }
  .item.error .dot {
    background: var(--danger);
  }
  .main {
    appearance: none;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    text-align: left;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
    cursor: pointer;
    border-radius: 4px;
  }
  .main:focus-visible {
    outline: 1px solid var(--accent-ring);
  }
  .line1 {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
  }
  .dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
    flex: 0 0 6px;
  }
  .kind {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
  }
  .sev {
    font-size: var(--fs-label);
    color: var(--ink-3);
    border: 1px solid var(--line);
    border-radius: 3px;
    padding: 0 3px;
    line-height: 13px;
    white-space: nowrap;
  }
  .item.error .sev {
    color: var(--danger);
    border-color: color-mix(in srgb, var(--danger) 32%, transparent);
  }
  .time {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .text {
    font-family: var(--font-cue);
    font-size: 12px;
    line-height: 17px;
    color: var(--ink-2);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
    max-width: 100%;
  }
  .detail {
    font-size: var(--fs-label);
    line-height: 15px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
    max-width: 100%;
  }
  .inline-edit {
    display: flex;
    flex-direction: column;
    gap: 5px;
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line);
  }
  .ie-times {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .ie-trow {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .ie-tgroup {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .ie-tlbl {
    color: var(--ink-3);
  }
  .ie-tval {
    font-family: var(--font-mono);
    color: var(--ink-2);
  }
  .ie-nudge {
    appearance: none;
    border: 1px solid var(--line);
    background: var(--fill);
    color: var(--ink-2);
    border-radius: 3px;
    padding: 0 var(--sp-1);
    height: 18px;
    font-size: var(--fs-label);
    font-family: var(--font-mono);
    cursor: pointer;
  }
  .ie-nudge:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .ie-dur {
    margin-left: auto;
    font-family: var(--font-mono);
    color: var(--ink-3);
  }
  .ie-area {
    width: 100%;
    box-sizing: border-box;
    resize: vertical;
    border: 1px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--input-bg, var(--well));
    color: var(--ink);
    font-family: var(--font-cue);
    font-size: 12px;
    line-height: 1.45;
    padding: 5px 7px;
  }
  .ie-area:focus {
    outline: none;
    border-color: var(--accent);
  }
  .ie-tr {
    font-family: var(--font-sans);
  }
  .ie-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .acts {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding-top: 2px;
  }
  .acts :global(.act) {
    height: 22px;
    padding: 0 7px;
    font-size: 11px;
  }
  .acts :global(.dismiss-btn) {
    margin-left: auto;
    color: var(--ink-3);
  }
  .tqa-empty {
    padding: 26px 14px;
    text-align: center;
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: center;
  }
  .tqa-empty-icon {
    width: 30px;
    height: 30px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent);
  }
  .tqa-empty-title {
    font-size: 12.5px;
    font-weight: 600;
  }
  .tqa-empty-sub {
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
    max-width: 280px;
  }
</style>
