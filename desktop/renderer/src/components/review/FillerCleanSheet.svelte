<script lang="ts">
  /**
   * 清理句首语气词（`ModalSheet`，宽 720）。
   *
   * 为什么是模态浮窗而不是像「清理标点」那样的下拉浮层：这个操作的**核心是看命中**
   * （每条都要人眼决定删不删），下拉浮层塞不下十一条前后对照；而它又比「清理标点」
   * 低频（转写完做一次），模态不会挡路。
   *
   * 前端一行清洗规则都不写：预览与提交都走 `/api/cues/clean-fillers`，规则只在
   * `core/filler_clean.py` 一份。这个组件只负责三件事——把选项摆出来、把命中列表
   * 画成可勾选的前后对照、把勾选结果发出去。
   *
   * 五段（执行方案 §3.6 要求每段都在）：范围 / 两级词表 / 命中列表 / 统计 / 底部动作。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, InfoTooltip, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import {
    applyFillerClean,
    closeFillerPanel,
    fillerPanel,
    muteFillerWord,
    selectedFillerHits,
    selectedFillerWordCount,
    setFillerScope,
    setFillerTier,
    setAllFillerHits,
    toggleFillerExpanded,
    toggleFillerHit,
    type FillerHit,
    type FillerScope,
    type FillerTier,
  } from '../../lib/fillerClean.svelte';

  const scopeOptions: SegmentOption[] = [
    { value: 'current', label: '当前条', title: '只看核对台当前选中的那一条' },
    { value: 'scope', label: '处理范围', title: '跟随会话作用域（章节 / 时间窗 / 条号区间）；没有作用域时就是全片' },
    { value: 'all', label: '全片', title: '忽略作用域锁，检查整张字幕表' },
  ];

  const tierOptions: SegmentOption[] = [
    { value: 'safe', label: '安全档', title: '纯气声与口腔拟声（あっ / あー / んっ / ちゅ…），句首出现基本没有实义' },
    {
      value: 'all',
      label: '含敏感档',
      title: '再加上 あ / ん / うん / いや / あの 这类可能是应答或实义的词；删错了会丢语义',
    },
  ];

  /** 命中行里「要删的部分」怎么切：按服务端给的 `removed` 串逐个从 before 里剥。 */
  function beforeSegments(hit: FillerHit): { text: string; cut: boolean }[] {
    const out: { text: string; cut: boolean }[] = [];
    let rest = hit.before;
    for (const word of hit.removed) {
      const at = rest.indexOf(word);
      if (at < 0) continue;
      if (at > 0) out.push({ text: rest.slice(0, at), cut: false });
      out.push({ text: word, cut: true });
      rest = rest.slice(at + word.length);
      // 词后紧跟的连续分隔符也一起标红（它同样被吞掉了）
      const sep = rest.match(/^[、，,。．.…‥・:：;；♪♫♡♥ \u3000]+/);
      if (sep) {
        out.push({ text: sep[0], cut: true });
        rest = rest.slice(sep[0].length);
      }
    }
    if (rest) out.push({ text: rest, cut: false });
    return out;
  }

  const selected = $derived(selectedFillerHits());
  const selectedCount = $derived(selected.length);
  const allSelected = $derived(
    fillerPanel.hits.length > 0 && fillerPanel.deselected.length === 0,
  );
  const wordCount = $derived(selectedFillerWordCount());
  const multiWordHits = $derived(fillerPanel.hits.filter((hit) => hit.removed.length > 1));

  async function mute(hit: FillerHit, word: string) {
    const ok = await muteFillerWord(word);
    if (ok) toggleFillerExpanded(hit.index);
  }
</script>

<ModalSheet
  bind:open={fillerPanel.open}
  title="清理句首语气词"
  subtitle="先看命中再决定删；只改文字，时间码一条都不动。"
  width={720}
  onclose={closeFillerPanel}
>
  <div class="fc-body">
    <!-- ① 范围 -->
    <div class="fc-row">
      <span class="fc-label">范围</span>
      <div class="fc-seg">
        <SegmentedControl
          class="fc-seg-ctl"
          options={scopeOptions}
          value={fillerPanel.scope}
          size="sm"
          block
          ariaLabel="清理范围"
          onchange={(value) => setFillerScope(value as FillerScope)}
        />
      </div>
      {#if fillerPanel.rangeLabel}
        <span class="fc-range">第 {fillerPanel.rangeLabel} 条</span>
      {/if}
    </div>

    <!-- ② 两级词表 -->
    <div class="fc-row">
      <span class="fc-label">词表</span>
      <div class="fc-seg">
        <SegmentedControl
          class="fc-seg-ctl"
          options={tierOptions}
          value={fillerPanel.tier}
          size="sm"
          block
          ariaLabel="词表档位"
          onchange={(value) => setFillerTier(value as FillerTier)}
        />
      </div>
      <InfoTooltip
        text="安全档：纯气声与口腔拟声，句首出现基本没有实义。敏感档另有 あ / ん / うん / いや / あの 等——它们可能是应答、否定或指示词，删掉会丢语义，所以默认不勾。"
        label="词表档位说明"
      />
      <span class="fc-words">
        自加 {fillerPanel.wordCounts.extra} · 别删 {fillerPanel.wordCounts.muted}
      </span>
    </div>

    <!-- ③ 命中列表 -->
    <div class="fc-list-head">
      <button
        type="button"
        class="fc-check"
        aria-pressed={allSelected}
        title={allSelected ? '取消全选' : '全选'}
        onclick={() => setAllFillerHits(!allSelected)}
      >
        <span class="fc-box" class:on={allSelected}>
          {#if allSelected}<Icon name="check" size={10} />{/if}
        </span>
        <span>{allSelected ? '取消全选' : '全选'}</span>
      </button>
      <span class="fc-list-title">命中</span>
      {#if fillerPanel.loading}
        <span class="fc-loading">计算中…</span>
      {/if}
    </div>

    <div class="fc-list" role="list">
      {#if !fillerPanel.ready}
        <div class="fc-empty">正在统计…</div>
      {:else if !fillerPanel.hits.length}
        <div class="fc-empty">
          {fillerPanel.tier === 'safe'
            ? '这一范围内没有需要清理的句首语气词。'
            : '这一范围内没有命中——连敏感档也没抓到的句首词。'}
        </div>
      {:else}
        {#each fillerPanel.hits as hit (hit.index)}
          {@const checked = !fillerPanel.deselected.includes(hit.index)}
          {@const expanded = fillerPanel.expanded.includes(hit.index)}
          <div class="fc-hit" role="listitem" class:off={!checked}>
            <button
              type="button"
              class="fc-check fc-hit-check"
              aria-pressed={checked}
              aria-label={`第 ${hit.index + 1} 条${checked ? '已勾选' : '未勾选'}`}
              onclick={() => toggleFillerHit(hit.index)}
            >
              <span class="fc-box" class:on={checked}>
                {#if checked}<Icon name="check" size={10} />{/if}
              </span>
            </button>
            <span class="fc-idx">{hit.index + 1}</span>
            <div class="fc-lines">
              {#if fillerPanel.redacted}
                <div class="fc-before fc-redacted">
                  第 {hit.index + 1} 条命中（敏感模式不回显正文，共剥掉 {hit.removed.length} 个词）
                </div>
              {:else}
                <div class="fc-before">
                  {#each beforeSegments(hit) as seg}<span class:cut={seg.cut}>{seg.text}</span>{/each}
                </div>
                <div class="fc-after">
                  <span class="fc-arrow" aria-hidden="true">→</span>{hit.after}
                </div>
              {/if}
            </div>
            <div class="fc-actions">
              {#if fillerPanel.redacted}
                <span class="fc-muted-hint">—</span>
              {:else if hit.removed.length === 1}
                <MacButton
                  variant="ghost"
                  size="sm"
                  title={`把「${hit.removed[0]}」加进「以后别删」，重新统计后它不会再命中`}
                  onclick={() => void mute(hit, hit.removed[0])}
                >
                  以后别删「{hit.removed[0]}」
                </MacButton>
              {:else}
                <MacButton
                  variant="ghost"
                  size="sm"
                  active={expanded}
                  ariaExpanded={expanded}
                  title="这一条被连续剥掉了几个词，点开按词选择要保留哪个"
                  onclick={() => toggleFillerExpanded(hit.index)}
                >
                  以后别删（{hit.removed.length} 个词）
                </MacButton>
              {/if}
            </div>
            {#if expanded && hit.removed.length > 1 && !fillerPanel.redacted}
              <div class="fc-wordbar">
                {#each hit.removed as word}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    class="fc-wordbtn"
                    title={`把「${word}」加进「以后别删」`}
                    onclick={() => void mute(hit, word)}
                  >
                    + 别删「{word}」
                  </MacButton>
                {/each}
              </div>
            {/if}
          </div>
        {/each}
      {/if}
    </div>

    <!-- ④ 统计 -->
    <div class="fc-stat">
      <span>
        命中 <b>{fillerPanel.hits.length}</b> 条 / 共 {fillerPanel.totalInScope} 条
      </span>
      <span class="fc-stat-mid">
        已选 <b>{selectedCount}</b> 条 · {wordCount} 个词
        {#if multiWordHits.length}
          · <span class="fc-stat-warn">{multiWordHits.length} 条多词</span>
        {/if}
      </span>
      <span class="fc-hint">⌘Z 可一步撤回</span>
    </div>
  </div>

  {#snippet footer()}
    <div class="fc-foot">
      <span class="fc-foot-hint">时间码与疑难句标记都不会变</span>
      <MacButton variant="secondary" size="sm" onclick={closeFillerPanel}>取消</MacButton>
      <MacButton
        variant="primary"
        size="sm"
        disabled={!selectedCount || fillerPanel.loading}
        title={selectedCount ? `清理勾选的 ${selectedCount} 条（⌘↵）` : '先勾选要清理的条目'}
        onclick={() => void applyFillerClean()}
      >
        {fillerPanel.loading ? '清理中…' : `清理 ${selectedCount} 条`}
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .fc-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    min-width: 0;
  }
  .fc-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .fc-label {
    flex: 0 0 34px;
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .fc-seg {
    flex: 1 1 auto;
    min-width: 0;
  }
  .fc-seg-ctl {
    width: 100%;
  }
  .fc-range {
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .fc-words {
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .fc-list-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
  }
  .fc-list-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .fc-loading {
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .fc-check {
    appearance: none;
    border: 0;
    background: transparent;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0;
    font-size: 11.5px;
    color: var(--ink-2);
    cursor: default;
  }
  .fc-box {
    width: 13px;
    height: 13px;
    border-radius: var(--rad-xs);
    border: 1px solid var(--line);
    background: var(--input-bg);
    display: grid;
    place-items: center;
    color: var(--on-accent);
    flex: 0 0 auto;
  }
  .fc-box.on {
    background: var(--accent);
    border-color: var(--accent);
  }

  /* 命中列表做成**物理凹槽**（DESIGN §2.1 / §4.3）：`--well` 轨道托起每一行。
     亮度方向在四套色板里都成立（Light well<surface / Dark well<surface），
     所以「已勾选 = --surface 浮起」在两种主题下都是同一个视觉方向；
     直接铺在 ModalSheet 的 `--raise` 上就会反了（Dark 下 surface 比 raise 暗）。 */
  .fc-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: min(46vh, 400px);
    overflow-y: auto;
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--well);
  }
  .fc-empty {
    padding: var(--sp-6) var(--sp-4);
    text-align: center;
    color: var(--ink-3);
    font-size: 12.5px;
  }

  /* 命中行：`--surface` 浮起一层 + `--shadow-card` 的 0.5px 外缝，
     刻意**不写 1px border**（DESIGN §1.2 第 1 条：禁止细灰框平铺）。 */
  .fc-hit {
    display: grid;
    grid-template-columns: auto auto minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--sp-2);
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  /* 未勾选：只把正文压到次级墨色，不整行降透明度——
     否则「以后别删」按钮和条号会一起糊掉，用户看不清自己取消了哪条。 */
  .fc-hit.off {
    background: transparent;
    box-shadow: none;
  }
  .fc-hit.off .fc-idx,
  .fc-hit.off .fc-before,
  .fc-hit.off .fc-after {
    color: var(--ink-3);
  }
  .fc-hit:hover {
    background: var(--raise);
  }
  .fc-hit-check {
    padding: 0;
  }
  .fc-idx {
    min-width: 26px;
    text-align: right;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .fc-lines {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }
  /* 字幕文本按全角排：预览用字幕字体，删掉的那一截才看得出来 */
  .fc-before,
  .fc-after {
    font-family: var(--font-cue);
    font-size: 13px;
    line-height: 19px;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .fc-before {
    color: var(--ink-2);
  }
  /* 要删掉的那一截：用 Diff 的删除色，不新造颜色。
     刻意**不加删除线**——全角假名叠一条划线会糊成一坨（清理标点面板踩过同一个坑）。 */
  .fc-before .cut {
    color: var(--diff-del-ink);
    background: var(--diff-del-bg);
    border-radius: var(--rad-xs);
  }
  .fc-after {
    color: var(--ink);
  }
  .fc-arrow {
    margin-right: var(--sp-1);
    color: var(--ink-3);
    font-family: var(--font-sans);
    font-size: 11px;
  }
  .fc-redacted {
    color: var(--ink-3);
    font-size: 12px;
    font-family: var(--font-sans);
  }
  .fc-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  /* 行内动作平时弱化，Hover / 展开时才显眼（DESIGN §3.4 第 4 条）。
     弱化靠**文字色**而不是整体透明度：0.55 的透明度叠在未勾选行上会让按钮彻底不可辨。 */
  .fc-actions :global(.ui-btn) {
    color: var(--ink-3);
  }
  .fc-hit:hover .fc-actions :global(.ui-btn),
  .fc-hit.off:hover .fc-actions :global(.ui-btn),
  .fc-actions :global(.ui-btn):hover,
  .fc-actions :global(.ui-btn):focus-visible,
  .fc-actions :global(.ui-btn-active) {
    color: var(--accent-text);
  }
  .fc-muted-hint {
    color: var(--ink-3);
    font-size: 11px;
  }
  .fc-wordbar {
    grid-column: 3 / -1;
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding-top: 2px;
  }
  .fc-wordbtn {
    font-variant-numeric: tabular-nums;
  }

  .fc-stat {
    display: flex;
    align-items: baseline;
    gap: var(--sp-3);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .fc-stat b {
    font-size: 14px;
    color: var(--ink);
  }
  .fc-stat-mid {
    color: var(--ink-2);
  }
  .fc-stat-warn {
    color: var(--warn);
  }
  .fc-hint {
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
  }

  .fc-foot {
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .fc-foot-hint {
    flex: 1;
    font-size: 11px;
    color: var(--ink-3);
  }
</style>
