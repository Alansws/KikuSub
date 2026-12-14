<script lang="ts">
  /**
   * 全片巡检队列（2026-12-13 · Q1-S3）。
   *
   * 两层，语义**不能混**：
   *
   * - **L1 确定命中（exact）**：原文命中了实体别名（`甘夏 / 栞菜 / 叶`）——这是
   *   Tier 1，可以放心「一键全部替换」；
   * - **L2 疑似队列（phonetic / dual）**：读音相近或双引擎分歧——**绝不自动改**。
   *   同一片里正常句子照样在用这些词（实测 `こんな` 有 6 处是正常的），所以每条
   *   都要人听一眼：`▶` 试听 1 秒、勾选后批量改、或「记为别名」把这种错法收进池子。
   *
   * 顶部那个比例（`16 / 212 条 = 7.5%`）是这一屏的核心指标：它让用户知道「还剩多少活」。
   */
  import Icon from '../Icon.svelte';
  import { CheckBox, IconButton, MacButton } from '../ui';
  import type { GlossaryHit, GlossaryScanResponse } from '../../lib/glossaryApi';
  import { groupHitsByCue, hitKey } from '../../lib/glossaryQueue';

  let {
    scan = null,
    busy = false,
    applying = false,
    picked = {},
    onscan,
    onaudition,
    ontogglepick,
    onapply,
    onremember,
    onclear,
  }: {
    scan?: GlossaryScanResponse | null;
    busy?: boolean;
    applying?: boolean;
    picked?: Record<string, true>;
    onscan: () => void;
    onaudition: (hit: GlossaryHit) => void;
    ontogglepick: (hit: GlossaryHit) => void;
    onapply: (mode: 'exact' | 'picked') => void;
    onremember: (hit: GlossaryHit) => void;
    onclear: () => void;
  } = $props();

  const summary = $derived(scan?.summary ?? null);
  const pickedCount = $derived(
    (scan?.phonetic ?? []).filter((hit) => picked[hitKey(hit)]).length,
  );

  // 同一句可能命中多个实体：按句折叠（避免同一行刷四遍）。
  // 折叠规则是**纯逻辑**，在 `lib/glossaryQueue.ts` 里有单测，这里只调用。
  const exactRows = $derived(groupHitsByCue(scan?.exact ?? []));
  const phoneticRows = $derived(groupHitsByCue(scan?.phonetic ?? []));
</script>

<div class="sq">
  <div class="sq-head">
    <span class="sq-title">
      全片巡检
      {#if summary}
        <span class="sq-ratio">
          {summary.candidates} / {summary.cues} 条 · {Math.round(summary.ratio * 1000) / 10}%
        </span>
      {/if}
    </span>
    <MacButton variant="secondary" size="sm" disabled={busy} onclick={onscan}>
      <Icon name="search" size={11} />
      <span>{busy ? '巡检中…' : scan ? '重新巡检' : '开始巡检'}</span>
    </MacButton>
  </div>

  {#if !scan}
    <p class="sq-empty">
      巡检会同时扫<b>当前原文</b>与<b>第二引擎副稿</b>：先列出确定命中（可一键统一），
      再把读音相近 / 双引擎吵起来的句子压成一份很短的待审队列，逐条听一下就能改完。
    </p>
  {:else}
    <div class="sq-layer">
      <div class="sq-layer-head">
        <span class="sq-layer-title">
          L1 确定命中 <b>{scan.exact.length}</b> 处
        </span>
        {#if scan.exact.length}
          <MacButton
            variant="primary"
            size="sm"
            disabled={applying}
            onclick={() => onapply('exact')}
            title="把命中别名的原文一次改成规范写法（译文同步），⌘Z 可一步退回"
          >
            一键全部替换
          </MacButton>
        {/if}
      </div>
      {#if !exactRows.length}
        <p class="sq-empty small">没有别名命中——要么已经改干净了，要么这条别名在片里确实没出现。</p>
      {:else}
        <div class="sq-list">
          {#each exactRows as row (row.index)}
            <div class="sq-row">
              <MacButton
                variant="ghost"
                size="sm"
                class="sq-tc"
                title="试听这一句"
                onclick={() => onaudition(row.hits[0])}
              >
                <Icon name="play" size={9} />
                #{row.index}
              </MacButton>
              <span class="sq-text">{row.text}</span>
              <span class="sq-map">
                {#each row.hits as hit, i (hit.entity_id)}
                  {#if i > 0}<span class="sq-sep">·</span>{/if}
                  <span class="sq-from">{hit.span}</span>
                  <span class="sq-arrow">→</span>
                  <span class="sq-to">{hit.canonical}</span>
                {/each}
              </span>
            </div>
          {/each}
        </div>
      {/if}
    </div>

    <div class="sq-layer">
      <div class="sq-layer-head">
        <span class="sq-layer-title">
          L2 疑似误听 <b>{scan.phonetic.length}</b> 处
          <span class="sq-hint">听一遍再决定 · 绝不自动改</span>
        </span>
        {#if pickedCount}
          <MacButton
            variant="primary"
            size="sm"
            disabled={applying}
            onclick={() => onapply('picked')}
          >
            替换勾选的 {pickedCount} 条
          </MacButton>
        {/if}
      </div>
      {#if !phoneticRows.length}
        <p class="sq-empty small">没有疑似命中。</p>
      {:else}
        <div class="sq-list">
          {#each phoneticRows as row (row.index)}
            <div class="sq-row suspect">
              <CheckBox
                checked={row.hits.some((hit) => picked[hitKey(hit)])}
                onchange={() => ontogglepick(row.hits[0])}
                ariaLabel={`选择第 ${row.index} 句`}
              />
              <MacButton
                variant="ghost"
                size="sm"
                class="sq-tc"
                title="试听这一句"
                onclick={() => onaudition(row.hits[0])}
              >
                <Icon name="play" size={9} />
                #{row.index}
              </MacButton>
              <div class="sq-body">
                <span class="sq-text">{row.text}</span>
                <span class="sq-reason">
                  {#each row.hits as hit, i (hit.entity_id + hit.span)}
                    {#if i > 0}<span class="sq-sep">·</span>{/if}
                    {hit.reason}（{row.hits[0].similarity ? hit.span : hit.span}）
                  {/each}
                </span>
              </div>
              <div class="sq-row-actions">
                {#each row.hits as hit (hit.entity_id + hit.span)}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    onclick={() => onremember(hit)}
                    title={`把「${hit.span}」记入「${hit.canonical}」的别名池（以后自动命中）`}
                  >
                    记为别名
                  </MacButton>
                {/each}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>

    <div class="sq-foot">
      <span class="sq-hint">
        已扫 {summary?.entities ?? 0} 个实体 · 双引擎交叉 {scan.cues.length} 条
      </span>
      <MacButton variant="ghost" size="sm" onclick={onclear}>清空结果</MacButton>
    </div>
  {/if}
</div>

<style>
  .sq {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .sq-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .sq-title {
    display: inline-flex;
    align-items: baseline;
    gap: 6px;
    color: var(--ink);
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .sq-ratio {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 400;
    font-variant-numeric: tabular-nums;
  }
  .sq-empty {
    margin: 0;
    padding: var(--sp-3);
    border: 1px dashed var(--line);
    border-radius: var(--rad-card);
    color: var(--ink-3);
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
  }
  .sq-empty.small {
    padding: var(--sp-2) var(--sp-3);
    font-size: var(--fs-label);
  }
  .sq-layer {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .sq-layer-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .sq-layer-title {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .sq-layer-title b {
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .sq-hint {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 400;
  }
  .sq-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sq-row {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 3px var(--sp-2);
    border-radius: var(--rad-control);
    font-size: var(--fs-sm);
  }
  .sq-row:hover {
    background: var(--line-2);
  }
  .sq-row.suspect {
    align-items: flex-start;
  }
  .sq-tc {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    border: 0;
    border-radius: var(--rad-pill);
    padding: 0 var(--sp-1);
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-mono);
    font-family: var(--font-mono);
    cursor: pointer;
  }
  .sq-tc:hover {
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  .sq-body {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
    flex: 1 1 auto;
  }
  .sq-text {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink);
    word-break: break-all;
  }
  .sq-reason {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .sq-map {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .sq-from {
    color: var(--warn);
  }
  .sq-arrow {
    color: var(--ink-3);
  }
  .sq-to {
    color: var(--accent-text);
  }
  .sq-sep {
    color: var(--line);
  }
  .sq-row-actions {
    flex: none;
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .sq-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 1px solid var(--line-2);
  }
</style>
