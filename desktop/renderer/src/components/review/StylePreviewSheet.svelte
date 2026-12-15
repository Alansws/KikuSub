<script lang="ts">
  /**
   * 「预览本次附带的校准示范」小浮层（2026-12-11）。
   *
   * 复制提示词 / 点「API 生成」之前，先看一眼这一批会命中哪几条、占多少字符。
   * 数据来自 `POST /api/style-memory/preview-match`（**不推进** `used_count`）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet } from '../ui';
  import { styleMemory } from '../../lib/styleMemory.svelte';
</script>

<ModalSheet
  bind:open={styleMemory.previewOpen}
  title="本次附带的校准示范"
  subtitle="黄金置顶固定带入，其余按本批台词动态命中"
  width={560}
  onclose={() => (styleMemory.previewOpen = false)}
>
  <div class="prev">
    <div class="nums">
      <span class="chip"><b>{styleMemory.previewCount}</b> 条示范</span>
      <span class="chip"><b>{styleMemory.previewPinned}</b> 黄金</span>
      <span class="chip"><b>{styleMemory.previewDynamic}</b> 动态命中</span>
      <span class="chip"><b>{styleMemory.previewChars}</b> 字符</span>
      {#if styleMemory.previewTermPrefs}
        <span class="chip"><b>{styleMemory.previewTermPrefs}</b> 词偏好</span>
      {/if}
    </div>
    {#if !styleMemory.previewItems.length}
      <div class="blank">这一批没有命中任何样本：照常翻译，不受影响。</div>
    {:else}
      <div class="list">
        {#each styleMemory.previewItems as item (item.id)}
          <div class="item">
            {#if item.pinned}<Icon name="star" size={10} />{/if}
            <span class="jp">{item.jp}</span>
          </div>
        {/each}
      </div>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">分组：{styleMemory.active} · 关闭时翻译不带任何示范</span>
      <MacButton size="sm" variant="primary" onclick={() => (styleMemory.previewOpen = false)}>
        知道了
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .prev {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    max-height: 52vh;
  }
  .nums {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .chip {
    font-size: 11px;
    color: var(--ink-3);
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-variant-numeric: tabular-nums;
  }
  .chip b {
    font-family: var(--font-mono);
    color: var(--ink-2);
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .item {
    display: flex;
    align-items: center;
    gap: 5px;
    padding: 5px var(--sp-2);
    border-radius: 6px;
    font-size: 12px;
    color: var(--ink-2);
  }
  .item:hover {
    background: var(--fill);
  }
  .item :global(svg) {
    color: var(--warn);
    flex: 0 0 auto;
  }
  .jp {
    font-family: var(--font-cue);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .blank {
    padding: 30px var(--sp-3);
    text-align: center;
    font-size: 12px;
    color: var(--ink-3);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-2);
  }
  .hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
