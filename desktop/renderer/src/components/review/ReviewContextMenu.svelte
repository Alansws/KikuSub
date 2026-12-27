<script lang="ts">
  /**
   * 音轨 / 字幕表的右键菜单。
   *
   * 从 `ReviewView.svelte` 原样搬出（Step 4.1 纯结构拆分）：打开位置与
   * 「合并目标」仍由 ReviewView 判定（它知道选区与轨道多选），这里只负责
   * 菜单里的动作与浮层定位。菜单挂 body，见 lib/portal.ts。
   */
  import Icon from '../Icon.svelte';
  import { insertCueAt } from '../../lib/cueInsert.svelte';
  import {
    app,
    mergeCuesAt,
    play,
    previewRange,
    splitCueAt,
    tts,
  } from '../../lib/store.svelte';
  import { chooseSplitTime } from '../../lib/timelineQa';
  import { portal } from '../../lib/portal';
  import { tcShort } from '../../lib/time';
  import {
    batchFlagCues,
    clearAllFlags,
    currentFlagCount,
    flagFilter,
    openBatchNotePopover,
    openNotePopover,
    toggleCurrentFlag,
    toggleFlagFilter,
  } from '../../lib/reviewFlags.svelte';
  import { cueRangeForAdd } from '../../lib/cueInsertPlan';
  import { clipBusy, exportCueAudioClip } from '../../lib/audioClip.svelte';
  import { flagForCue, isCueFlagged } from '../../lib/reviewFlags';
  import { indicesForLaneKeys } from '../../lib/selection';
  import { openLexiconCapture } from '../../lib/lexicon.svelte';
  import { modulePrefs } from '../../lib/modulePrefs.svelte';
  import { openStyleCapture } from '../../lib/styleMemory.svelte';
  import { resplitPlanFor, triggerResplitAtPlayhead } from '../../lib/cueResplit.svelte';

  interface ContextMenuState {
    x: number;
    y: number;
    t: number;
    index: number;
    merge: number[];
    /** 选中不连续时不能合并的原因；空串 = 正常（有 ≥2 条连续选中）。 */
    mergeBlocked?: string;
  }

  interface VoiceDialogState {
    index: number;
    name: string;
    refText: string;
  }

  let {
    menu = $bindable(null),
    selection = $bindable(null),
    laneSelection = $bindable([]),
    voiceDialog = $bindable(null),
  }: {
    menu?: ContextMenuState | null;
    selection?: { start: number; end: number } | null;
    laneSelection?: string[];
    voiceDialog?: VoiceDialogState | null;
  } = $props();

  /**
   * 落刀点（`null` = 这条太短，切不了）。
   *
   * 2026-12-09 修 bug：原来判据是 `canSplitAt(cue, m.t)`，而字幕表整行右键传进来
   * 的 `t` 是**这一句的起点**——起点永远不满足「在句内 0.1s 以上」，于是右键表格
   * 行时「切割字幕」这一条根本不会出现（只有点波形才有）。既然切分从检查器挪到了
   * 右键菜单，这个入口就必须对表格行也成立：按 `chooseSplitTime()` 取「播放头在
   * 句内就切在播放头，否则按中点」，与检查器原来的口径完全一致。
   */
  const cutAt = $derived.by(() => {
    const m = menu;
    if (!m || m.index < 0) return null;
    const cue = app.cues[m.index];
    if (!cue) return null;
    return chooseSplitTime(cue.start, cue.end, play.time);
  });

  const canSplit = $derived(cutAt !== null);

  /** 右键点中的那一句是否已被标记为疑难句（菜单项要显示「标记」还是「取消标记」）。 */
  const targetFlagged = $derived.by(() => {
    const m = menu;
    if (!m || m.index < 0) return false;
    return isCueFlagged(app.cues[m.index], app.uncertain);
  });

  /** 整片疑难句总数：0 条时「只看疑难句」没有意义，菜单里就不放这一条。 */
  const flagTotal = $derived(currentFlagCount());
  const selectedIndices = $derived.by(() => indicesForLaneKeys(app.cues, laneSelection));
  const showBatchFlag = $derived(
    selectedIndices.length >= 2 && (!menu || menu.index < 0 || selectedIndices.includes(menu.index)),
  );
  const allSelectedFlagged = $derived(
    showBatchFlag && selectedIndices.every((idx) => isCueFlagged(app.cues[idx], app.uncertain)),
  );
  const clipRunning = $derived(clipBusy.index >= 0);
  const resplitPlan = $derived.by(() => {
    if (!menu || menu.merge.length < 2) return { ok: false as const, reason: '' };
    const plan = resplitPlanFor(laneSelection, selection);
    return plan.ok && plan.last > plan.first ? plan : { ok: false as const, reason: '' };
  });
  const singleResplitPlan = $derived(
    menu && menu.merge.length < 2 && menu.index >= 0
      ? resplitPlanFor([], null, menu.index)
      : { ok: false as const, reason: '' },
  );

  function resplitHere(targetIndex?: number) {
    if (targetIndex !== undefined) {
      menu = null;
      void triggerResplitAtPlayhead(
        [],
        null,
        () => {
          laneSelection = [];
          selection = null;
        },
        targetIndex,
      );
      return;
    }
    const lane = [...laneSelection];
    const sel = selection ? { ...selection } : null;
    menu = null;
    void triggerResplitAtPlayhead(lane, sel, () => {
      laneSelection = [];
      selection = null;
    });
  }

  function splitHere() {
    const m = menu;
    const at = cutAt;
    menu = null;
    if (!m || m.index < 0 || at === null) return;
    laneSelection = [];
    selection = null;
    void splitCueAt(m.index, at);
  }

  function mergeHere(indices: number[]) {
    menu = null;
    laneSelection = [];
    selection = null;
    void mergeCuesAt(indices);
  }

  /**
   * 「添加字幕」的落点（2026-12-09 修）：**有时间选区就按选区铺一条**，
   * 没有才在光标处居中插 0.8 秒。
   *
   * 旧实现永远走 `insertCueAt(t)`，把用户框好的一段时间丢在一边——用户必须先加
   * 一条 0.8 秒、再手动把字幕条拉到选区上重新对齐。判定（落点是否在选区内、
   * 选区是否只是「点了一条已有字幕」）在 `lib/cueInsertPlan.ts` 的
   * `cueRangeForAdd()`，纯函数有单测。
   */
  const addRange = $derived.by(() => {
    const m = menu;
    if (!m) return null;
    return cueRangeForAdd(selection, app.cues, m.t);
  });

  async function addCueHere() {
    const t = menu?.t ?? play.time;
    const range = addRange;
    menu = null;
    await insertCueAt(t, range);
  }

  /** 右键「以此句音频新建音色」：先给角色起名，再让后端精确切片。 */
  function openVoiceDialog(index: number) {
    menu = null;
    const cue = app.cues[index];
    if (!cue) return;
    voiceDialog = {
      index,
      name: `角色 ${tts.custom.length + 1}`,
      refText: cue.text,
    };
  }

  function audition() {
    const index = menu?.index ?? -1;
    const cue = app.cues[index];
    menu = null;
    if (cue) previewRange(cue.start, cue.end);
  }

  /**
   * 右键「标记 / 取消疑难句」（2026-12-09 新增）。
   *
   * 之前标记的唯一入口是检查器时间码旁那枚小旗，用户报「只有那一个入口」。
   * 表格行与波形字幕条都走同一个 `menu.index`，所以这一条在两个区域都生效。
   * 走 `toggleCurrentFlag()` 的同一套服务端请求：一次操作 = 一步 ⌘Z。
   */
  function toggleFlagHere() {
    const m = menu;
    const index = m?.index ?? -1;
    menu = null;
    if (index < 0 || !m) return;
    play.selected = index;
    void toggleCurrentFlag({ x: m.x, y: m.y });
  }

  /**
   * 右键「收入个人词库」（2026-12-09）：直开 `LexiconCaptureSheet`。
   *
   * 文案**不带尾部省略号**（`test_ui_label_hygiene.py` 的全站口径：`…` 只留给
   * 「正在进行」与「内容被截断」）；`检查器当前句的操作行` 里不加按钮（那一行已有
   * 6 个元素，348px 检查器宽度塞不下），入口就这两个：本菜单与收录面板本身。
   *
   * 示例会带上**这一句**的 JP / ZH（而不是当前选中句）：用户在表格行上右键哪句，
   * 想记的就是哪句。
   */
  function captureLexiconHere() {
    const index = menu?.index ?? -1;
    menu = null;
    if (index < 0) return;
    openLexiconCapture({ index });
  }

  /**
   * 右键「记入风格校准」（Wave 2 / W2-4）：与「收入个人词库」紧邻，同一份
   * 「这一句」的上下文（`menu.index`，不是当前选中句）。
   *
   * 与检查器那枚按钮走同一个 `openStyleCapture(index)`：即使这句没有 `ai_initial`
   * 也照样能收（预填见 `openStyleCapture` 的两种情形）。
   */
  function captureStyleHere() {
    const index = menu?.index ?? -1;
    menu = null;
    if (index < 0) return;
    play.selected = index;
    openStyleCapture(index);
  }

  /** 右键「导出这一句的音频片段」：任意字幕都能导，与是否疑难无关。 */
  function exportClipHere() {
    const index = menu?.index ?? -1;
    menu = null;
    if (index < 0) return;
    play.selected = index;
    void exportCueAudioClip(index);
  }

  let menuEl = $state<HTMLDivElement | null>(null);
  let clampedPos = $derived.by(() => {
    if (!menu) return { left: 0, top: 0 };
    const vw = typeof window === 'undefined' ? 1440 : window.innerWidth;
    const vh = typeof window === 'undefined' ? 900 : window.innerHeight;
    const estW = 216;
    const estH = menuEl?.offsetHeight || 340;
    return {
      left: Math.max(8, Math.min(menu.x, vw - estW - 8)),
      top: Math.max(8, Math.min(menu.y, vh - estH - 8)),
    };
  });

  $effect(() => {
    if (!menu) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        menu = null;
        return;
      }
      if (!menuEl) return;
      const items = Array.from(
        menuEl.querySelectorAll<HTMLButtonElement>('button.ctx-item:not(:disabled)'),
      );
      if (items.length === 0) return;
      const idx = items.indexOf(document.activeElement as HTMLButtonElement);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        items[(idx + 1) % items.length]?.focus();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        items[(idx - 1 + items.length) % items.length]?.focus();
      } else if (e.key === 'Enter' && idx >= 0) {
        e.preventDefault();
        items[idx]?.click();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });
</script>

{#if menu}
  <button
    class="ctx-backdrop"
    use:portal
    aria-label="关闭菜单"
    onclick={() => (menu = null)}
  ></button>
  <div
    bind:this={menuEl}
    class="ctx-menu"
    use:portal
    style="left:{clampedPos.left}px;top:{clampedPos.top}px"
    role="menu"
    aria-label="音轨菜单"
  >
    <div class="ctx-head">
      <span>{tcShort(menu.t)}</span>
      <span class="ctx-hint">
        {menu.index >= 0
          ? `第 ${menu.index + 1} 句`
          : addRange
            ? `选区 ${(addRange.end - addRange.start).toFixed(2)} 秒`
            : '0.8 秒'}
      </span>
    </div>
    {#if menu.merge.length >= 2}
      <button class="ctx-item" onclick={() => mergeHere(menu!.merge)} role="menuitem">
        <Icon name="merge" size={12} />
        <span class="ctx-label">合并这 {menu.merge.length} 句字幕</span>
      </button>
      {#if resplitPlan.ok}
        <button class="ctx-item" role="menuitem" onclick={() => resplitHere()}>
          <Icon name="split" size={12} />
          <span class="ctx-label">在播放头重断为两句</span>
          <span class="ctx-hint">⇧W</span>
        </button>
      {/if}
      <div class="ctx-sep"></div>
    {:else if menu.mergeBlocked}
      <!-- ⌘ 多选不连续：合并会把中间没选的行一起吞掉，服务端也会 422。
           这里只解释原因，不给可点的按钮（波形与字幕表表现一致）。 -->
      <div class="ctx-note" role="note">
        <Icon name="merge" size={12} />
        <span class="ctx-label">无法合并</span>
        <span class="ctx-hint">请连续选择</span>
      </div>
      <p class="ctx-why">{menu.mergeBlocked}</p>
      <div class="ctx-sep"></div>
    {/if}
    {#if menu.index >= 0}
      {#if canSplit}
        <button class="ctx-item" onclick={splitHere} role="menuitem">
          <Icon name="split" size={12} />
          <span class="ctx-label">切割字幕</span>
        </button>
      {/if}
      {#if singleResplitPlan.ok}
        <button
          class="ctx-item"
          role="menuitem"
          data-ctx-resplit-single
          onclick={() => resplitHere(menu!.index)}
        >
          <Icon name="split" size={12} />
          <span class="ctx-label">在播放头重断为两句</span>
          <span class="ctx-hint">⇧W</span>
        </button>
      {/if}
      {#if showBatchFlag}
        <button
          class="ctx-item"
          class:ctx-warn={!allSelectedFlagged}
          onclick={() => {
            const m = menu;
            const indices = [...selectedIndices];
            const turnOn = !allSelectedFlagged;
            menu = null;
            if (!m) return;
            void batchFlagCues(indices, turnOn, { x: m.x, y: m.y });
          }}
          role="menuitem"
          data-ctx-batch-flag
          title={allSelectedFlagged
            ? '取消所选句子的疑难标记（⌘Z 可撤回）'
            : '批量标为待回听（整批占 1 步 ⌘Z）'}
        >
          <Icon name="flag" size={12} />
          <span class="ctx-label">
            {allSelectedFlagged
              ? `取消这 ${selectedIndices.length} 句疑难标记`
              : `批量标记这 ${selectedIndices.length} 句为疑难句`}
          </span>
        </button>
        {#if allSelectedFlagged}
          <button
            class="ctx-item"
            onclick={() => {
              const m = menu;
              const indices = [...selectedIndices];
              const cueIds = indices
                .map((idx) => app.cues[idx]?.id ?? '')
                .filter((id) => Boolean(id));
              menu = null;
              if (!m || !cueIds.length) return;
              openBatchNotePopover(cueIds, indices, '', m.x, m.y, false);
            }}
            role="menuitem"
            data-ctx-batch-flag-note
            title="为所选疑难句统一填写备注"
          >
            <Icon name="pencil" size={12} />
            <span class="ctx-label">批量编辑疑难备注（{selectedIndices.length} 句）</span>
          </button>
        {/if}
      {/if}
      <!-- 疑难句标记的正规入口（2026-12-09）：表格行与波形字幕条共用这一份菜单，
           所以两处右键都能标记 / 取消。检查器那枚小旗保留为快捷入口，不再是唯一路径。 -->
      <button
        class="ctx-item"
        class:ctx-warn={!targetFlagged}
        onclick={toggleFlagHere}
        role="menuitem"
        data-ctx-flag
        title={targetFlagged
          ? '取消这一句的疑难标记（⌘Z 可撤回）'
          : '标为待回听 / 低把握：不改字幕文本，只是你自己的待办（⌘Z 可撤回）'}
      >
        <Icon name="flag" size={12} />
        <span class="ctx-label">{targetFlagged ? '取消疑难标记' : '标记为疑难句'}</span>
      </button>
      {#if targetFlagged}
        <button
          class="ctx-item"
          onclick={() => {
            const m = menu;
            if (!m || m.index < 0) return;
            const cue = app.cues[m.index];
            const flag = flagForCue(cue, app.uncertain);
            const x = m.x;
            const y = m.y;
            const idx = m.index;
            menu = null;
            if (cue?.id) {
              openNotePopover(cue.id, idx, flag?.note ?? '', x, y);
            }
          }}
          role="menuitem"
          data-ctx-flag-note
          title="为这条疑难句添加或修改人工备注"
        >
          <Icon name="pencil" size={12} />
          <span class="ctx-label">编辑疑难备注</span>
        </button>
      {/if}
      {#if flagTotal > 0}
        <button
          class="ctx-item"
          class:on={flagFilter.only}
          onclick={() => {
            menu = null;
            toggleFlagFilter();
          }}
          role="menuitem"
          title={flagFilter.only
            ? `正在只看疑难句（${flagTotal} 条）：点这里回到全量字幕列表`
            : `只看这 ${flagTotal} 条疑难句`}
        >
          <Icon name="listcheck" size={12} />
          <span class="ctx-label">{flagFilter.only ? '显示全部字幕' : '只看疑难句'}</span>
          <span class="ctx-hint">{flagTotal} 条</span>
        </button>
        <button
          class="ctx-item"
          onclick={() => {
            menu = null;
            void clearAllFlags();
          }}
          role="menuitem"
          title="清除全片所有疑难标记（⌘Z 可撤回）"
        >
          <Icon name="close" size={12} />
          <span class="ctx-label">清除全部疑难标记</span>
          <span class="ctx-hint">⌘Z</span>
        </button>
      {/if}
      <div class="ctx-sep"></div>
      <!-- 导出这一句的音频片段：任意一句都能导（不限疑难句），所以菜单项不写「疑难」二字。 -->
      <button
        class="ctx-item"
        onclick={exportClipHere}
        disabled={clipRunning}
        role="menuitem"
        data-ctx-clip
        title="导出本句无损 WAV 音频（前后留 0.5s）"
      >
        <Icon name="export" size={12} />
        <span class="ctx-label">导出这句音频片段</span>
        <span class="ctx-hint">{clipRunning ? '导出中' : 'WAV'}</span>
      </button>
      <button
        class="ctx-item"
        onclick={() => openVoiceDialog(menu!.index)}
        role="menuitem"
      >
        <Icon name="speaker" size={12} />
        <span class="ctx-label">以此句音频新建音色</span>
      </button>
      <button class="ctx-item" onclick={audition} role="menuitem">
        <Icon name="play" size={12} />
        <span class="ctx-label">试听这句原声</span>
      </button>
      <div class="ctx-sep"></div>
      <!-- 收录发生在「正在听这一句」的时刻，所以入口距「试听」只有一条分隔线 -->
      {#if modulePrefs.lexiconEnabled}
        <button
          class="ctx-item"
          onclick={captureLexiconHere}
          role="menuitem"
          data-ctx-lexicon
          title="把这一句里的词连同原文 / 译文例句收进跨片个人词库（速查：⌘⇧Y）"
        >
          <Icon name="book" size={12} />
          <span class="ctx-label">收入个人词库</span>
        </button>
      {/if}
      <!-- 紧邻词库：两者都是「这一句值得留下来」，只是去的地方不同。 -->
      <button
        class="ctx-item"
        onclick={captureStyleHere}
        role="menuitem"
        data-ctx-style
        title="收录本句译法到译文风格"
      >
        <Icon name="star" size={12} />
        <span class="ctx-label">记入风格样本</span>
      </button>
      <div class="ctx-sep"></div>
    {/if}
    <button class="ctx-item" onclick={addCueHere} role="menuitem" data-ctx-add-cue>
      <Icon name="plus" size={12} />
      <span class="ctx-label">添加字幕</span>
      {#if addRange}
        <span class="ctx-hint">选区 {(addRange.end - addRange.start).toFixed(2)}s</span>
      {/if}
    </button>
  </div>
{/if}

<style>
  .ctx-backdrop {
    position: fixed;
    inset: 0;
    z-index: 70;
    border: 0;
    padding: 0;
    background: transparent;
    cursor: default;
  }
  .ctx-sep {
    height: 0.5px;
    margin: var(--sp-1) 6px;
    background: var(--line);
  }
  /* 「选中不连续」的说明条：与菜单项同基线，但不可点（没有 hover 高亮）。 */
  .ctx-note {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    color: var(--ink-3);
  }
  .ctx-note .ctx-label {
    flex: 0 0 auto;
    font-size: 12.5px;
    white-space: nowrap;
  }
  .ctx-why {
    margin: 0 0 2px;
    padding: 0 var(--sp-2) 2px;
    font-size: 11px;
    line-height: 1.45;
    color: var(--ink-3);
  }
  /* 原生上下文菜单的形状：纸白、4px 内边距、6px 圆角、popover 阴影；
     悬停 = 整行强调色 + 白字（macOS 的菜单高亮就是这个），
     右侧说明在同一行里退成半透明的白，不换行、不抖动。 */
  .ctx-menu {
    position: fixed;
    z-index: 71;
    width: 212px;
    padding: 5px;
    border-radius: 8px;
    background: color-mix(in srgb, var(--raise) 88%, transparent);
    backdrop-filter: saturate(180%) blur(20px);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
  }
  .ctx-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2) 5px;
    margin-bottom: var(--sp-1);
    border-bottom: 1px solid var(--line);
    font-size: var(--fs-mono);
    line-height: 14px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    font-family: var(--font-mono);
  }
  .ctx-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    cursor: pointer;
    text-align: left;
  }
  .ctx-item:hover,
  .ctx-item:focus-visible {
    background: var(--accent);
    color: var(--on-accent);
    outline: none;
  }
  .ctx-item:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .ctx-item:disabled:hover {
    background: transparent;
    color: var(--ink);
  }
  /* 疑难标记用朱色图标（与表格页边的小旗同色）：它是「我自己的待办」，
     不是又一个普通编辑动作。悬停时整行仍走 accent 高亮。 */
  .ctx-item.ctx-warn :global(svg) {
    color: var(--warn);
  }
  .ctx-item.ctx-warn:hover :global(svg) {
    color: var(--on-accent);
  }
  .ctx-item.on {
    background: var(--warn-soft);
  }
  .ctx-item.on .ctx-hint {
    color: var(--warn);
  }
  .ctx-label {
    flex: 0 0 auto;
    font-size: 12.5px;
    white-space: nowrap;
  }
  .ctx-hint {
    flex: 1;
    min-width: 0;
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    text-align: right;
  }
  .ctx-item:hover .ctx-hint {
    color: var(--on-accent);
    opacity: 0.78;
  }
</style>
