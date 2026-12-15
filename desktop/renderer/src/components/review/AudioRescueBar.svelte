<script lang="ts">
  /**
   * 音频急救候选条（方案 §7）。
   *
   * 形态照抄 `ChapterDraftBar.svelte`：浮动条，独立挂在
   * `components/review/ReviewTransport.svelte`，**零膨胀 `ReviewView.svelte`**（红线 11）。
   *
   * ```text
   * 第 128 句 · 音频急救候选（4 条）                              [Esc]
   * ▸ A  只留左声道          イッたばっかりなのにまたこんなに…    [▶]
   *   B  只留右声道          イッた日陰なのに、またこんなに…      [▶]
   *   C  单声道+局部归一化    御影なのに、まとまらに…             [▶]
   *   D  单声道              御影なのに、まとまらに…             [▶]
   *   ─ 当前稿               ――喜んでるの？                     [▶]
   *                                                  [采纳 A]
   * ```
   *
   * 交互：`↑↓` 切换、`Space` 试听当前条、`⏎` 采纳、`Esc` 取消。
   * **不采纳 = 一个字都不写。**
   *
   * 每条右侧显示该轨的模型转录，供对照——**不是推荐依据**。四轨顺序固定
   * （`L` / `R` / `M_lvl` / `M`），不排序、不标注「推荐」：S354 实测 CER 最优与
   * 耳朵最优不一致，程序推荐只会制造第二个真源。
   */
  import Icon from '../Icon.svelte';
  import { FloatingPill, MacButton } from '../ui';
  import {
    activeCandidate,
    activeRescueEngine,
    adoptCandidate,
    auditionBaseline,
    auditionCandidate,
    closeRescueBar,
    exportCandidateAudio,
    rerunRescueWithEngine,
    rescueBar,
    rescueEngines,
    rescueLeadLabel,
  } from '../../lib/audioRescue.svelte';
  import {
    adoptPayload,
    allCandidatesIdentical,
    candidateLetter,
    candidateMoreLabel,
    candidatePreview,
    canAdopt,
    qualityHint,
    rescueTitle,
  } from '../../lib/audioRescue';

  const payload = $derived(rescueBar.payload);
  const candidates = $derived(payload?.candidates ?? []);
  const current = $derived(activeCandidate());
  const allSame = $derived(allCandidatesIdentical(payload));
  const engineOptions = $derived(rescueEngines());
  const activeEngine = $derived(activeRescueEngine());
  const baselinePreview = $derived(
    candidatePreview({ cues: [], text: payload?.baseline?.text ?? '' }),
  );

  /**
   * 快捷键**不在这里处理**：`↑↓ / Space / ⏎ / Esc` 由 `App.svelte` 的 `onKey`
   * 在全局最前面分派（`handleRescueKey`）。理由：候选条是浮层，焦点通常还在
   * 页面上，Space 会被全局「播放 / 暂停」先吃掉——组件内的 keydown 根本收不到
   * （2026-12-09 无窗口回归实测）。组件内再接一套会变成两处分派、互相抢键。
   */

  function adoptHint(): string {
    if (!current) return '先选一条候选';
    if (!canAdopt(current)) return '这条候选一个字都没转出来';
    const body = payload ? adoptPayload(current, payload) : null;
    const count = body?.cues.length ?? 0;
    return `采纳候选 ${current.id}（${count} 条字幕）· ⌘Z 可撤销`;
  }
</script>

{#if rescueBar.open && payload}
  <div class="rescue-hud-anchor" role="region" aria-label="音频急救候选">
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <FloatingPill class="rescue-bar" position="static" ariaLabel="音频急救候选">
      <div class="rescue-inner" role="group" tabindex="-1" data-rescue-bar>
        <div class="rescue-head">
          <span class="rescue-tag">{rescueTitle(rescueLeadLabel(), candidates.length)}</span>
          {#if allSame}
            <span class="rescue-note" title="四条候选转出来的文本一致：这句大概是素材的上限，换哪条都一样">
              四条内容相同
            </span>
          {/if}
          {#if engineOptions.length > 1}
            <div class="rescue-engines" role="group" aria-label="切换急救识别引擎" data-rescue-engines>
              {#each engineOptions as opt (opt.key)}
                {@const isActive = activeEngine === opt.key}
                {@const isBusy = rescueBar.rerunningEngine === opt.key}
                <button
                  type="button"
                  class="rescue-eng-btn"
                  class:is-active={isActive}
                  data-rescue-engine={opt.key}
                  disabled={rescueBar.running || rescueBar.adopting || (!opt.installed && !isActive)}
                  aria-pressed={isActive}
                  title={!opt.installed && !isActive
                    ? `${opt.label} 尚未下载，请先在「设置 → 引擎与模型」安装`
                    : isActive
                      ? `当前使用 ${opt.label} 识别 4 条候选`
                      : `切换为 ${opt.label} 就地重跑同一选区 4 条候选（不改字幕）`}
                  onclick={() => void rerunRescueWithEngine(opt.key)}
                >
                  {#if isBusy}
                    <span class="spin" aria-hidden="true"></span>
                  {/if}
                  <span>{opt.shortLabel}</span>
                </button>
              {/each}
            </div>
          {/if}
          <span class="rescue-sec" title="四条轨各跑一次识别，合计耗时">
            {payload.elapsed.toFixed(1)}s
          </span>
          <MacButton
            variant="ghost"
            size="sm"
            icon
            class="hud-btn hud-close"
            onclick={() => closeRescueBar()}
            title="关闭候选条（Esc）· 一个字都不写"
            ariaLabel="关闭候选条"
          >
            <Icon name="close" size={10} />
          </MacButton>
        </div>

        <ul
          class="rescue-list"
          class:is-reloading={rescueBar.running}
          role="listbox"
          aria-label="候选音轨"
          aria-busy={rescueBar.running}
        >
          {#each candidates as candidate, index (candidate.id)}
            {@const preview = candidatePreview(candidate)}
            {@const hint = qualityHint(candidate)}
            <li
              class="rescue-row"
              class:is-active={rescueBar.active === index}
              class:is-blank={!canAdopt(candidate)}
              role="option"
              aria-selected={rescueBar.active === index}
              tabindex="-1"
              onclick={() => (rescueBar.active = index)}
              ondblclick={() => void adoptCandidate(index)}
              data-rescue-row={candidate.id}
            >
              <span class="rescue-key">{candidateLetter(index)}</span>
              <span class="rescue-label" title={candidate.recipe}>{candidate.label}</span>
              <span class="rescue-text">
                {#if preview.empty}
                  <em class="rescue-empty">（没转出字）</em>
                {:else}
                  {#each preview.lines as line}
                    <span class="rescue-line">{line}</span>
                  {/each}
                  {#if preview.more > 0}
                    <span class="rescue-more">{candidateMoreLabel(preview.more)}</span>
                  {/if}
                {/if}
                {#if hint}
                  <span class="rescue-quality">{hint}</span>
                {/if}
              </span>
              <MacButton
                variant="ghost"
                size="sm"
                icon
                class="hud-btn rescue-play"
                active={rescueBar.playing === candidate.id}
                onclick={() => auditionCandidate(index)}
                title="试听这条候选（Space）"
                ariaLabel={`试听候选 ${candidate.id}`}
              >
                <Icon name={rescueBar.playing === candidate.id ? 'pause' : 'play'} size={10} />
              </MacButton>
              <!--
                导出这条候选（2026-12-10）：把已经生成好的候选 WAV 原样复制到用户
                选的位置。与「采纳」解耦——导出不改任何字幕，A / B 两条可以都导出来
                拿去音频编辑器里对比。按钮在试听键右边、同一行，不额外占高度。
              -->
              <MacButton
                variant="ghost"
                size="sm"
                icon
                class="hud-btn rescue-export"
                data-rescue-export={candidate.id}
                onclick={() => void exportCandidateAudio(index)}
                disabled={rescueBar.exporting !== '' || !candidate.audio_url}
                title={candidate.audio_url
                  ? `导出候选 ${candidate.id} 的音频（无损 WAV，用系统保存对话框选位置；不写字幕）`
                  : '这条候选没有可导出的音频'}
                ariaLabel={`导出候选 ${candidate.id} 的音频`}
              >
                {#if rescueBar.exporting === candidate.id}
                  <span class="spin" aria-hidden="true"></span>
                {:else}
                  <Icon name="export" size={10} />
                {/if}
              </MacButton>
            </li>
          {/each}
        </ul>

        <div class="rescue-baseline" data-rescue-baseline>
          <span class="rescue-key">─</span>
          <span class="rescue-label">当前稿</span>
          <span class="rescue-text">
            {#if baselinePreview.empty}
              <em class="rescue-empty">（这一段还没有字幕）</em>
            {:else}
              {#each baselinePreview.lines as line}
                <span class="rescue-line">{line}</span>
              {/each}
              {#if baselinePreview.more > 0}
                <span class="rescue-more">{candidateMoreLabel(baselinePreview.more)}</span>
              {/if}
            {/if}
          </span>
          <MacButton
            variant="ghost"
            size="sm"
            icon
            class="hud-btn rescue-play"
            active={rescueBar.playing === '__baseline__'}
            onclick={() => auditionBaseline()}
            disabled={!payload.baseline.audio_url}
            title="试听「原样解码」（16k 单声道 + 动态响度）这一段，与候选 A/B 对比"
            ariaLabel="试听当前稿"
          >
            <Icon name={rescueBar.playing === '__baseline__' ? 'pause' : 'play'} size={10} />
          </MacButton>
          <!--
            「原样」对照也允许导出：用户做 A/B 判断时，最需要的是把「处理前」与
            「处理后」一起交给音频编辑器或外部模型，而不是只能在应用里各听一遍。
          -->
          <MacButton
            variant="ghost"
            size="sm"
            icon
            class="hud-btn rescue-export"
            data-rescue-export="base"
            onclick={() => void exportCandidateAudio(-1, '__baseline__')}
            disabled={rescueBar.exporting !== '' || !payload.baseline.audio_url}
            title={payload.baseline.audio_url
              ? '导出「原样」对照音频（无损 WAV，用系统保存对话框选位置；不写字幕）'
              : '这次急救没有对照音频'}
            ariaLabel="导出当前稿对照音频"
          >
            {#if rescueBar.exporting === '__baseline__'}
              <span class="spin" aria-hidden="true"></span>
            {:else}
              <Icon name="export" size={10} />
            {/if}
          </MacButton>
        </div>

        <div class="rescue-foot">
          <span class="rescue-hint">
            <kbd>↑↓</kbd> 切换 <kbd>Space</kbd> 试听 <kbd>⏎</kbd> 采纳 <kbd>Esc</kbd> 取消
          </span>
          <MacButton
            variant="primary"
            size="sm"
            class="hud-primary"
            disabled={rescueBar.running || rescueBar.adopting || !current || !canAdopt(current)}
            onclick={() => void adoptCandidate()}
            title={adoptHint()}
          >
            {#if rescueBar.adopting}
              <span class="spin"></span>写入中
            {:else}
              采纳 {current ? candidateLetter(rescueBar.active) : ''}
            {/if}
          </MacButton>
        </div>
      </div>
    </FloatingPill>
  </div>
{/if}

<style>
  /* 挂在走带条正上方（与 ChapterDraftBar 同一位：它挂在下方 100%+6px，
     候选条在上方，两者同时出现也不会撞）。 */
  .rescue-hud-anchor {
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    z-index: 40;
    width: min(680px, calc(100vw - 48px));
    pointer-events: none;
  }
  .rescue-hud-anchor :global(.rescue-bar) {
    pointer-events: auto;
    /* FloatingPill 本身是 inline-flex：不显式给宽度的话它只会缩到内容宽，
       多行候选会被挤成一列窄条（2026-12-09 无窗口截图实测 417px）。 */
    display: flex;
    width: 100%;
    max-width: 100%;
    padding: 6px var(--sp-2) 6px 10px;
    /* FloatingPill 默认是胶囊圆角：单行标签好看，多行候选会被圆弧切掉两边、
       底部那行「↑↓ 切换 …」正好压在弧线里。这里换成圆角矩形。 */
    border-radius: 12px;
    min-height: 0;
  }
  .rescue-inner {
    display: flex;
    flex-direction: column;
    gap: 3px;
    width: 100%;
    min-width: 0;
    outline: none;
  }
  .rescue-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .rescue-tag {
    flex: 1 1 auto;
    min-width: 0;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--hud-ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rescue-note {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--hud-warn);
  }
  .rescue-engines {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding: 2px;
    border-radius: var(--rad-pill);
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.14);
  }
  .rescue-eng-btn {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 18px;
    padding: 0 7px;
    border: 0;
    border-radius: var(--rad-pill);
    background: transparent;
    color: var(--hud-ink-2);
    font: inherit;
    font-size: var(--fs-label);
    font-weight: 500;
    line-height: 1;
    cursor: pointer;
    transition: background-color 120ms ease, color 120ms ease;
  }
  .rescue-eng-btn:hover:not(:disabled):not(.is-active) {
    background: rgba(255, 255, 255, 0.12);
    color: var(--hud-ink);
  }
  .rescue-eng-btn.is-active {
    background: rgba(255, 255, 255, 0.22);
    color: var(--hud-ink);
    font-weight: 600;
    cursor: default;
  }
  .rescue-eng-btn:disabled:not(.is-active) {
    opacity: 0.42;
    cursor: default;
  }
  .rescue-sec {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--hud-ink-2);
    font-variant-numeric: tabular-nums;
    font-family: var(--font-mono);
  }

  .rescue-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
    transition: opacity 120ms ease;
  }
  .rescue-list.is-reloading {
    opacity: 0.55;
    pointer-events: none;
  }
  .rescue-row,
  .rescue-baseline {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    height: 24px;
    padding: 0 2px 0 var(--sp-1);
    border-radius: 5px;
    cursor: default;
  }
  .rescue-row:hover {
    background: rgba(255, 255, 255, 0.07);
  }
  .rescue-row.is-active {
    background: rgba(255, 255, 255, 0.13);
  }
  .rescue-row.is-blank .rescue-text {
    opacity: 0.55;
  }
  .rescue-baseline {
    border-top: 1px solid rgba(255, 255, 255, 0.12);
    margin-top: 2px;
    padding-top: 2px;
    height: 26px;
  }
  .rescue-baseline .rescue-label {
    color: var(--hud-ink-2);
  }
  .rescue-baseline .rescue-line {
    color: var(--hud-ink-2);
  }

  .rescue-key {
    flex: 0 0 14px;
    text-align: center;
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--hud-ink-2);
    font-family: var(--font-mono);
  }
  .rescue-row.is-active .rescue-key {
    color: var(--hud-ink);
  }
  .rescue-label {
    flex: 0 0 auto;
    max-width: 128px;
    font-size: 11px;
    color: var(--hud-ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rescue-row.is-active .rescue-label {
    color: var(--hud-ink);
  }
  .rescue-text {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: baseline;
    gap: 6px;
    overflow: hidden;
  }
  .rescue-line {
    flex: 0 1 auto;
    min-width: 0;
    font-size: 11.5px;
    color: var(--hud-ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rescue-line + .rescue-line::before {
    content: ' / ';
    color: var(--hud-ink-2);
  }
  .rescue-more,
  .rescue-quality {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--hud-ink-2);
    white-space: nowrap;
  }
  .rescue-empty {
    font-size: 11px;
    color: var(--hud-ink-2);
    font-style: normal;
  }
  .rescue-hud-anchor :global(.rescue-play) {
    flex: 0 0 auto;
    width: 22px;
    height: 22px;
    padding: 0;
    color: var(--hud-ink-2);
    border-radius: var(--rad-pill);
  }
  .rescue-hud-anchor :global(.rescue-play:hover:not(:disabled)) {
    background: rgba(255, 255, 255, 0.16);
    color: var(--hud-ink);
  }
  .rescue-hud-anchor :global(.rescue-play.on) {
    color: var(--hud-accent);
  }

  /* 导出键与试听键同尺寸、同位置规则（一行两个图标，靠 gap 分开）。 */
  .rescue-hud-anchor :global(.rescue-export) {
    flex: 0 0 auto;
    width: 22px;
    height: 22px;
    padding: 0;
    color: var(--hud-ink-2);
    border-radius: var(--rad-pill);
    opacity: 0.72;
  }
  /* 悬停 / 键盘聚焦才提亮：默认压暗一点，免得两个按钮抢走「试听」的视线。 */
  .rescue-hud-anchor :global(.rescue-export:hover:not(:disabled)) {
    background: rgba(255, 255, 255, 0.16);
    color: var(--hud-ink);
    opacity: 1;
  }
  .rescue-hud-anchor :global(.rescue-export:focus-visible) {
    opacity: 1;
  }
  .rescue-hud-anchor :global(.rescue-export:disabled) {
    opacity: 0.35;
  }
  /* 导出中的小转圈比采纳按钮的更小：22px 的按钮里塞 9px 就够。 */
  .rescue-hud-anchor :global(.rescue-export .spin) {
    width: 9px;
    height: 9px;
  }

  .rescue-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: 3px;
    border-top: 1px solid rgba(255, 255, 255, 0.12);
  }
  .rescue-hint {
    flex: 1 1 auto;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--hud-ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rescue-hint kbd {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    padding: 0 3px;
    border-radius: 3px;
    border: 1px solid rgba(255, 255, 255, 0.18);
    color: var(--hud-ink);
  }
  .rescue-hud-anchor :global(.hud-primary) {
    flex: 0 0 auto;
    border-radius: var(--rad-pill);
    padding: 0 var(--sp-2);
  }
  .rescue-hud-anchor :global(.hud-close) {
    flex: 0 0 auto;
    width: 22px;
    height: 22px;
    padding: 0;
    color: var(--hud-ink-2);
  }
  .rescue-hud-anchor :global(.hud-close:hover) {
    background: rgba(255, 255, 255, 0.14);
    color: var(--hud-ink);
  }

  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: spin 650ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
