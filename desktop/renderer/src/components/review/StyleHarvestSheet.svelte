<script lang="ts">
  /**
   * 全片收官「批量收割」抽屉（2026-12-11）。
   *
   * 列出当前影片所有「AI 初译 vs 我精修后」的差异句，默认勾选前 15 条；点「批量入库」
   * 一次性沉淀，同时把本片「初译通过率」写进 film_metrics——那就是复利曲线的一手数据。
   *
   * 候选来自 `GET /api/style-memory/candidates`（服务端只给真的改了译法的句子：
   * 仅改标点 / 已入库 / 未译的都不会出现）。
   */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet } from '../ui';
  import {
    closeStyleHarvest,
    saveStyleHarvest,
    styleMemory,
    toggleHarvestIndex,
  } from '../../lib/styleMemory.svelte';

  const passPercent = $derived(Math.round(styleMemory.harvestPass.pass_rate * 100));
  const selected = $derived(styleMemory.harvestSelected.length);
</script>

<ModalSheet
  bind:open={styleMemory.harvestOpen}
  title="从本片收割差异"
  subtitle="勾选你要沉淀的句子：AI 初译 → 我的终稿"
  width={780}
  onclose={closeStyleHarvest}
>
  <div class="harvest">
    <div class="pass-bar">
      <span class="pass-title">本片初译通过率</span>
      <span class="pass-num">{passPercent}%</span>
      <span class="pass-detail">
        {styleMemory.harvestPass.accepted} / {styleMemory.harvestPass.with_ai} 条原样通过 ·
        你改了 {styleMemory.harvestPass.edited} 条
      </span>
    </div>

    {#if styleMemory.harvestLoading}
      <div class="sty-empty">正在对比 AI 初译与精修稿…</div>
    {:else if !styleMemory.harvestCandidates.length}
      <div class="sty-empty">
        本片没有可收割的差异：先应用一版 AI 译文，再在核对台逐句精修；改过的地方会出现在这里。
      </div>
    {:else}
      <div class="list">
        {#each styleMemory.harvestCandidates as row (row.index)}
          <label class="item" class:on={styleMemory.harvestSelected.includes(row.index)}>
            <CheckBox
              checked={styleMemory.harvestSelected.includes(row.index)}
              ariaLabel={`选择第 ${row.index + 1} 条差异`}
              onclick={() => toggleHarvestIndex(row.index)}
            />
            <span class="lines">
              <span class="jp">{row.jp}</span>
              <span class="pair">
                <span class="bad">✕ {row.bad_zh}</span>
                <span class="good">✓ {row.good_zh}</span>
              </span>
            </span>
          </label>
        {/each}
      </div>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">
        <Icon name="sparkle" size={10} />
        已选 {selected} 条 · 入库后可在「风格校准」页继续置顶 / 备注
      </span>
      <div class="acts">
        <MacButton size="sm" variant="ghost" onclick={closeStyleHarvest}>稍后再说</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          disabled={!selected || styleMemory.saving}
          onclick={() => void saveStyleHarvest()}
        >
          批量入库（{selected}）
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .harvest {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    min-height: 320px;
    max-height: 56vh;
  }
  .pass-bar {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    padding: var(--sp-2) 10px;
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .pass-title {
    font-size: 11px;
    letter-spacing: 0.02em;
  }
  .pass-num {
    font-family: var(--font-mono);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
  }
  .pass-detail {
    font-size: 10.5px;
    opacity: 0.82;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .item {
    display: flex;
    gap: var(--sp-2);
    align-items: flex-start;
    padding: 7px var(--sp-2);
    border-radius: 7px;
    cursor: default;
    border: 0.5px solid transparent;
  }
  .item:hover {
    background: var(--fill);
  }
  .item.on {
    border-color: var(--line-2);
    background: var(--well);
  }
  .item input {
    margin-top: 3px;
  }
  .lines {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
    color: var(--ink);
  }
  .pair {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1) 10px;
    font-size: 11.5px;
  }
  .bad {
    color: var(--danger);
    text-decoration: line-through;
    text-decoration-thickness: 1px;
    opacity: 0.82;
  }
  .good {
    color: var(--ink-2);
  }
  .sty-empty {
    margin: 28px var(--sp-3);
    text-align: center;
    font-size: 12px;
    line-height: 1.7;
    color: var(--ink-3);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    width: 100%;
  }
  .hint {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    gap: var(--sp-2);
  }
</style>
