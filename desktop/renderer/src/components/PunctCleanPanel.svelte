<script lang="ts">
  /**
   * 清理标点浮层（核对台页头工具条 `ReviewHeader.svelte`）。
   *
   * 形态取舍：不做模态确认框。这个应用里只有快捷键面板和退出确认是模态的，一个
   * 批量小操作每次弹窗会让熟练用户烦；但整表改写又需要「看得见影响范围」。所以
   * 走「按钮 → 同款下拉浮层（带统计与三条前后对比）→ 主按钮」，与「⋯ 更多」菜单
   * 同一套手感，比纯模态轻、比即点即改稳。
   *
   * 2026-11-25：支持译文轨。浮层顶部多了「清理哪一轨」，两轨都清时统计与预览
   * 分成两组（**同一套规则不可能同时适配日语与中文**，所以口径也分两组）。
   *
   * 规则与提交都在 lib 里，这个组件只负责画和键盘；`app.cues` /
   * `app.translationsRevision` 一变（应用、⌘Z、历史跳转），统计与预览会自动重算。
   */
  import Icon from './Icon.svelte';
  import { CheckBox, MacButton, SegmentedControl, type SegmentOption } from './ui';
  import {
    applyPunctClean,
    closePunctPanel,
    effectiveTracks,
    hasTranslationTrack,
    punctOptions,
    punctPanel,
    punctPlans,
    setPunctEllipsis,
    setPunctFlattenNewlines,
    setPunctMid,
    setPunctSkipLongCards,
    setPunctTargetCollapse,
    setPunctTargetEllipsis,
    setPunctTargetPause,
    setPunctTracks,
    targetOptions,
  } from '../lib/punctuationPanel.svelte';
  import { markedSpans, type CleanOptions } from '../lib/punctuation';
  import { anchorPopover } from '../lib/popoverAnchor';
  import { app } from '../lib/store.svelte';

  const PREVIEW_LINES = 3;

  let panelEl: HTMLDivElement | undefined = $state();

  const plans = $derived(punctPlans());
  const tracks = $derived(effectiveTracks());
  const hasTrack = $derived(hasTranslationTrack());
  const sourceCount = $derived(plans.source?.changed.length ?? 0);
  const targetCount = $derived(plans.target?.changed.length ?? 0);
  const tracksOptions = $derived<SegmentOption[]>([
    {
      value: 'source',
      label: '原文',
      title: '只清原文轨（日语规则，行为和以前一样）',
    },
    {
      value: 'target',
      label: '译文',
      disabled: !hasTrack,
      title: hasTrack
        ? '只清当前译文轨：行首行尾清理、折叠重复；句中停顿逗号换成宽空格'
        : '还没有译文轨：先在检查器导入或应用一版译文',
    },
    {
      value: 'both',
      label: '两轨',
      disabled: !hasTrack,
      title: hasTrack ? '两轨一起清：一次提交、⌘Z 一步撤回两轨' : '还没有译文轨：先在检查器导入或应用一版译文',
    },
  ]);

  const midOptions: SegmentOption[] = [
    { value: 'delete', label: '删掉', title: '直接删掉，不留空格（日语字幕不靠空格断句）' },
    { value: 'half', label: '半角空格', title: '换成一个半角空格' },
    { value: 'full', label: '全角空格', title: '换成一个全角空格' },
  ];

  const ellipsisOptions: SegmentOption[] = [
    { value: 'trailing', label: '行尾删', title: '只清行尾的 …（句中的是语气，保留）' },
    { value: 'all', label: '全部删', title: '连句中的 … 一起清掉' },
    { value: 'keep', label: '保留', title: '省略号全部保留' },
  ];

  const targetEllipsisOptions: SegmentOption[] = [
    { value: 'trailing', label: '行尾删', title: '清行首/行尾及行尾 ！？!? 前省略号；中文句中单 … 规范为 ……' },
    { value: 'all', label: '全部删', title: '连句中的省略号一起清掉' },
    { value: 'keep', label: '保留', title: '省略号全部保留，只清句读' },
  ];

  const targetPauseOptions: SegmentOption[] = [
    {
      value: 'half',
      label: '半角空格',
      title: '把句中停顿逗号换成单个半角空格（默认，对齐官方 SRT 风格；千分位、小数与英文逗号不动）',
    },
    {
      value: 'wide',
      label: '宽空格',
      title: '把句中停顿逗号换成两个全角空格（更宽的视觉间隔）',
    },
    { value: 'keep', label: '保留', title: '句中逗号原样保留' },
  ];

  const targetCollapseOptions: SegmentOption[] = [
    { value: 'collapse', label: '折叠', title: '把连写的 ，， / 。。 / 、、 折叠成一个（问号感叹号是强调，不动）' },
    { value: 'keep', label: '不动', title: '重复标点原样保留' },
  ];

  const count = $derived(sourceCount + targetCount);
  const trackLen = $derived(plans.targetTexts.length);

  interface PreviewLine {
    index: number;
    before: string;
    after: string;
    marks: { text: string; hit: boolean }[];
  }

  function previewOf(
    plan: { changed: number[]; texts: string[] } | null,
    texts: string[],
    opts: CleanOptions,
    skipFlatten: ReadonlySet<number>,
  ): PreviewLine[] {
    if (!plan) return [];
    return plan.changed.slice(0, PREVIEW_LINES).map((index) => {
      const lineOpts =
        opts.flattenNewlines && skipFlatten.has(index)
          ? { ...opts, flattenNewlines: false }
          : opts;
      return {
        index,
        before: texts[index] ?? '',
        after: plan.texts[index] ?? '',
        marks: markedSpans(texts[index] ?? '', lineOpts),
      };
    });
  }

  const sourcePreview = $derived(
    previewOf(plans.source, plans.sourceTexts, punctOptions(), plans.skipFlattenIndices),
  );
  const targetPreview = $derived(
    previewOf(plans.target, plans.targetTexts, targetOptions(), plans.skipFlattenIndices),
  );

  /** 把一行文本切成「普通 / 命中」的片段，供 `{#each}` 上色。 */
  function segments(text: string, hit: (ch: string) => boolean) {
    const out: { text: string; hit: boolean }[] = [];
    for (const ch of text) {
      const isHit = hit(ch);
      const last = out[out.length - 1];
      if (last && last.hit === isHit) last.text += ch;
      else out.push({ text: ch, hit: isHit });
    }
    return out;
  }

  /**
   * 「清理后」行：只给换出来的空格上色。
   * 省略号与受保护的小数点由规则层判定，组件不再自己写一份正则。
   */
  const newSegments = (text: string) => segments(text, (ch) => ch === ' ' || ch === '\u3000');

  /**
   * 面板的定位锚点：页头那枚「清理标点」按钮（用 `data-punct-trigger` 认）。
   *
   * 触发器在 `ReviewHeader.svelte`、面板在这里，所以不能直接用 `PopoverControl`
   * （它要求触发器与面板同组件）。改用 `lib/popoverAnchor.ts` 的 action——
   * 同样 portal 到 body、同样走 `computePopoverPosition()` 的翻转与夹紧。
   */
  function resolveAnchor(): HTMLElement | null {
    return document.querySelector<HTMLElement>('[data-punct-trigger]');
  }

  // 浮层打开期间：Enter 直接应用（不落到「删除当前字幕」上）。
  // 用捕获阶段拦住，否则 App 的全局 Enter = 删除当前句会抢先跑掉。
  // 点外部 / Esc 的关闭由 `use:anchorPopover` 回调，不再单独挂裸 backdrop。
  $effect(() => {
    if (!punctPanel.open) return;

    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Enter' || e.metaKey || e.ctrlKey || e.altKey) return;
      // 焦点在浮层里就交给按钮 / 复选框自己处理
      const target = e.target as HTMLElement | null;
      if (target && panelEl?.contains(target)) return;
      e.preventDefault();
      e.stopPropagation();
      void applyPunctClean();
    };

    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  });
</script>

{#if punctPanel.open}
  <div
    class="punct-panel"
    role="dialog"
    aria-label="清理标点"
    bind:this={panelEl}
    use:anchorPopover={{
      anchor: resolveAnchor,
      align: 'right',
      width: 340,
      onOutside: closePunctPanel,
      onEscape: closePunctPanel,
      onDetach: closePunctPanel,
    }}
  >
    <div class="pp-head">
      <span>清理标点</span>
      <MacButton variant="ghost" size="sm" icon class="pp-x" onclick={closePunctPanel} title="关闭（Esc）" ariaLabel="关闭">
        <Icon name="close" size={10} />
      </MacButton>
    </div>

    <div class="pp-row">
      <span class="pp-label">清理</span>
      <div class="pp-seg-wrap">
        <SegmentedControl
          class="pp-seg"
          options={tracksOptions}
          value={tracks}
          size="sm"
          block
          ariaLabel="清理哪一轨"
          onchange={(v) => setPunctTracks(v as 'source' | 'target' | 'both')}
        />
      </div>
    </div>

    <div class="pp-row pp-check-row">
      <span class="pp-label">句内换行</span>
      <div class="pp-checks">
        <label
          class="pp-chk"
          title="把单条字幕内的硬换行合并为单行（CJK 直接拼接，英文补空格）；与标点清理同步一步 ⌘Z"
        >
          <CheckBox
            checked={punctPanel.flattenNewlines}
            ariaLabel="合并为单行"
            onclick={() => setPunctFlattenNewlines(!punctPanel.flattenNewlines)}
          />
          <span>合并为单行</span>
          {#if plans.multilineTotal > 0}
            <span class="pp-badge">{plans.multilineTotal}</span>
          {/if}
        </label>
        {#if punctPanel.flattenNewlines}
          <label
            class="pp-chk pp-chk-sub"
            title="超过 7 秒的多行静态提示卡（如片头标题、双声道说明）保持原换行不变"
          >
            <CheckBox
              checked={punctPanel.skipLongCards}
              ariaLabel="跳过超过 7 秒的提示卡"
              onclick={() => setPunctSkipLongCards(!punctPanel.skipLongCards)}
            />
            <span>跳过 &gt;7s 提示卡{#if plans.multilineLongCards > 0}（{plans.multilineLongCards}）{/if}</span>
          </label>
        {/if}
      </div>
    </div>

    {#if tracks !== 'target'}
      <div class="pp-split">原文 · 日语</div>
      <div class="pp-row">
        <span class="pp-label">句中</span>
        <div class="pp-seg-wrap">
          <SegmentedControl
            class="pp-seg"
            options={midOptions}
            value={punctPanel.mid}
            size="sm"
            block
            ariaLabel="句中标记处理方式"
            onchange={(v) => setPunctMid(v as 'delete' | 'half' | 'full')}
          />
        </div>
      </div>

      <div class="pp-row">
        <span class="pp-label">省略号</span>
        <div class="pp-seg-wrap">
          <SegmentedControl
            class="pp-seg"
            options={ellipsisOptions}
            value={punctPanel.ellipsis}
            size="sm"
            block
            ariaLabel="省略号处理方式"
            onchange={(v) => setPunctEllipsis(v as 'trailing' | 'all' | 'keep')}
          />
        </div>
      </div>
    {/if}

    {#if tracks !== 'source' && hasTrack}
      <div class="pp-split">译文 · {app.trackLang}</div>
      <div class="pp-row">
        <span class="pp-label">省略号</span>
        <div class="pp-seg-wrap">
          <SegmentedControl
            class="pp-seg"
            options={targetEllipsisOptions}
            value={punctPanel.targetEllipsis}
            size="sm"
            block
            ariaLabel="译文省略号处理方式"
            onchange={(v) => setPunctTargetEllipsis(v as 'trailing' | 'all' | 'keep')}
          />
        </div>
      </div>

      <div class="pp-row">
        <span class="pp-label">句中逗号</span>
        <div class="pp-seg-wrap">
          <SegmentedControl
            class="pp-seg"
            options={targetPauseOptions}
            value={punctPanel.targetPause}
            size="sm"
            block
            ariaLabel="译文句中停顿逗号处理方式"
            onchange={(v) => setPunctTargetPause(v as 'half' | 'wide' | 'keep')}
          />
        </div>
      </div>

      <div class="pp-row">
        <span class="pp-label">重复标点</span>
        <div class="pp-seg-wrap">
          <SegmentedControl
            class="pp-seg"
            options={targetCollapseOptions}
            value={punctPanel.targetCollapse ? 'collapse' : 'keep'}
            size="sm"
            block
            ariaLabel="译文重复标点处理方式"
            onchange={(v) => setPunctTargetCollapse(v === 'collapse')}
          />
        </div>
      </div>
    {/if}

    {#if plans.source}
      <div class="pp-stat">
        <span><b>{sourceCount}</b> 条原文会改 / 共 {app.cues.length} 条</span>
        <span class="pp-sub">
          行尾 {plans.source.endMarks} 处 · 句中 {plans.source.midMarks} 处{#if plans.source.newlines > 0}{' · '}换行 {plans.source.newlines} 处{/if}
        </span>
      </div>
    {/if}
    {#if plans.target}
      <div class="pp-stat">
        <span><b>{targetCount}</b> 条译文会改 / 共 {trackLen} 条</span>
        <span class="pp-sub">
          行尾 {plans.target.endMarks} 处 · 句中 {plans.target.midMarks} 处{#if plans.target.newlines > 0}{' · '}换行 {plans.target.newlines} 处{/if}
        </span>
      </div>
    {/if}

    {#if count}
      <div class="pp-preview">
        {#if sourcePreview.length}
          <div class="pp-group">原文</div>
          {#each sourcePreview as item (item.index)}
            <div class="pp-line">
              <div class="pp-old">
                {#each item.marks as seg}<span class:del={seg.hit}>{seg.text}</span>{/each}
              </div>
              <div class="pp-new">
                {#each newSegments(item.after) as seg}<span class:sp={seg.hit}>{seg.text}</span>{/each}
              </div>
            </div>
          {/each}
          {#if sourceCount > sourcePreview.length}
            <div class="pp-more">…另 {sourceCount - sourcePreview.length} 条原文</div>
          {/if}
          {#if plans.source?.skipped.length}
            <div class="pp-more">{plans.source.skipped.length} 条原文只有标点，已跳过</div>
          {/if}
        {/if}

        {#if targetPreview.length}
          <div class="pp-group">译文</div>
          {#each targetPreview as item (item.index)}
            <div class="pp-line">
              <div class="pp-old">
                {#each item.marks as seg}<span class:del={seg.hit}>{seg.text}</span>{/each}
              </div>
              <div class="pp-new">
                {#each newSegments(item.after) as seg}<span class:sp={seg.hit}>{seg.text}</span>{/each}
              </div>
            </div>
          {/each}
          {#if targetCount > targetPreview.length}
            <div class="pp-more">…另 {targetCount - targetPreview.length} 条译文</div>
          {/if}
          {#if plans.target?.skipped.length}
            <div class="pp-more">{plans.target.skipped.length} 条译文只有标点，已跳过</div>
          {/if}
        {/if}
      </div>
    {:else}
      <div class="pp-empty">
        {tracks === 'source' ? '这一轨没有需要清理的标点' : '这两轨都没有需要清理的标点'}
      </div>
    {/if}

    <div class="pp-foot">
      <span class="pp-hint">⌘Z 可一步撤回</span>
      <MacButton variant="secondary" size="sm" onclick={closePunctPanel}>取消</MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={!count || punctPanel.busy}
        onclick={() => void applyPunctClean()}
      >
        {punctPanel.busy ? '清理中…' : `清理 ${count} 条`}
      </MacButton>
    </div>
  </div>
{/if}

<style>
  /* 位置、层级、portal 全由 `use:anchorPopover` 给（内联样式）。
     这里只留外观：写 `position` / `top` / `right` / `z-index` 会跟内联样式打架，
     守卫见 desktop/test/popover-portal-guard.test.cjs。 */
  .punct-panel {
    width: 340px;
    max-width: calc(100vw - var(--sp-4));
    /* 上限 640px，且必须给「触发器 + 翻转间隙」留出空间：内容再长也不许长到
       顶穿标题栏（`verify_popover_clip.mjs` 断言弹层不盖住触发器）。
       留 90px = 标题栏 48px + 间距 + 底部呼吸。 */
    max-height: min(640px, calc(100vh - 90px));
    overflow-y: auto;
    padding: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: 8px;
    box-shadow: var(--shadow-pop);
    -webkit-app-region: no-drag;
    animation: ppIn 140ms var(--ease);
  }
  @keyframes ppIn {
    from {
      opacity: 0;
      transform: translateY(-3px);
    }
  }
  .pp-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 500;
    color: var(--ink);
  }
  .pp-x {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    display: grid;
    place-items: center;
    width: 18px;
    height: 18px;
    border-radius: 4px;
    cursor: default;
  }
  .pp-x:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .pp-split {
    font-size: 11px;
    color: var(--ink-3);
    padding-top: var(--sp-1);
    border-top: 1px solid var(--line-2);
  }
  .pp-split:first-of-type {
    border-top: 0;
    padding-top: 0;
  }
  .pp-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .pp-label {
    font-size: 12px;
    color: var(--ink-2);
    flex: 0 0 60px;
    white-space: nowrap;
  }
  .pp-seg-wrap {
    flex: 1 1 auto;
    min-width: 0;
  }
  .pp-check-row {
    align-items: flex-start;
  }
  .pp-checks {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
  }
  .pp-chk {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 12px;
    color: var(--ink);
    cursor: default;
    user-select: none;
  }
  .pp-chk-sub {
    font-size: 11px;
    color: var(--ink-2);
  }
  .pp-badge {
    font-size: var(--fs-label);
    line-height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--warn-soft);
    color: var(--warn);
    font-variant-numeric: tabular-nums;
  }
  .pp-stat {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: 12px;
    color: var(--ink-2);
    padding-top: var(--sp-1);
    border-top: 1px solid var(--line-2);
  }
  .pp-stat b {
    font-size: 14px;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .pp-sub {
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .pp-preview {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: 6px;
    background: var(--fill);
  }
  .pp-group {
    font-size: 11px;
    color: var(--ink-3);
  }
  .pp-line {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }
  /* 字幕文本按全角排：预览用字幕字体，空格的位置才看得出来 */
  .pp-old,
  .pp-new {
    font-family: var(--font-cue);
    font-size: 13px;
    line-height: 18px;
    white-space: pre-wrap;
    word-break: break-all;
  }
  .pp-old {
    color: var(--ink-3);
  }
  .pp-new {
    color: var(--ink);
  }
  /* 要删掉的标点：染色 + 浅底。不加删除线——`、` `。` 这类全角标点本身就有斜笔，
     叠一条删除线会变成一坨看不懂的划痕。 */
  .del {
    color: var(--warn);
    background: var(--warn-soft);
    border-radius: 2px;
  }
  /* 换出来的那个空格：浅底标出来，否则一空格宽几乎看不见 */
  .sp {
    background: var(--accent-soft);
    border-radius: 2px;
  }
  .pp-new::before {
    content: '→';
    color: var(--ink-3);
    margin-right: var(--sp-1);
  }
  .pp-more {
    font-size: 11px;
    color: var(--ink-3);
  }
  .pp-empty {
    font-size: 12px;
    color: var(--ink-3);
    padding: var(--sp-2) 0;
  }
  .pp-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 1px solid var(--line-2);
  }
  .pp-hint {
    flex: 1;
    font-size: 11px;
    color: var(--ink-3);
  }
</style>
