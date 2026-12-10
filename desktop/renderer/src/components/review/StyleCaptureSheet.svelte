<script lang="ts">
  /**
   * 单句「记入风格校准」确认条（核对台 → 风格库，2026-12-11）。
   *
   * 只在「有 AI 初译且当前译文与它不同」时出现（`hasStyleDiff`）：这时用户刚刚
   * 用一句精修表达了一个偏好，一键把三元组（原文 / AI 初译 / 我的终稿）沉淀下来。
   * 三列已经预填好，可顺手补一句备注、勾「置顶为黄金示范」或加词锚。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet } from '../ui';
  import { saveStyleCapture, styleMemory } from '../../lib/styleMemory.svelte';

  async function save() {
    await saveStyleCapture();
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (!styleMemory.captureOpen) return;
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      void save();
    }
  }}
/>

<ModalSheet
  bind:open={styleMemory.captureOpen}
  title="记入风格校准"
  subtitle="AI 初译 vs 我的终稿 · 下次翻译会按「✓ 理想」对齐"
  width={620}
  onclose={() => (styleMemory.captureOpen = false)}
>
  <div class="caps">
    <label class="f">
      <span class="lb">日语原文</span>
      <input class="in jp" bind:value={styleMemory.capture.jp} readonly />
    </label>
    <div class="cols">
      <label class="f">
        <span class="lb">AI 初译（✕ 避免）</span>
        <textarea class="in bad" rows="2" bind:value={styleMemory.capture.bad_zh}></textarea>
      </label>
      <label class="f">
        <span class="lb">我的理想译文（✓ 理想）</span>
        <textarea class="in good" rows="2" bind:value={styleMemory.capture.good_zh}></textarea>
      </label>
    </div>
    <div class="cols">
      <label class="f">
        <span class="lb">纠偏备注（选填）</span>
        <input class="in" bind:value={styleMemory.capture.reason} placeholder="为什么这么改：直白度 / 用词 / 语序…" />
      </label>
      <label class="f">
        <span class="lb">词锚（选填，逗号分隔）</span>
        <input class="in" bind:value={styleMemory.capture.terms} placeholder="我慢汁, 立ってる" />
      </label>
    </div>
    <label class="check">
      <input type="checkbox" bind:checked={styleMemory.capture.pinned} />
      置顶为黄金示范（每批固定带入，稳定全片语感）
    </label>
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint"><Icon name="sparkle" size={10} /> ⌘↵ 收下</span>
      <div class="acts">
        <MacButton size="sm" variant="ghost" onclick={() => (styleMemory.captureOpen = false)}>
          取消
        </MacButton>
        <MacButton
          size="sm"
          variant="primary"
          disabled={!styleMemory.capture.jp.trim() || !styleMemory.capture.good_zh.trim() || styleMemory.saving}
          onclick={() => void save()}
        >
          收进风格库
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .caps {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lb {
    font-size: 10.5px;
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .in {
    width: 100%;
    border-radius: 7px;
    border: 0.5px solid var(--line);
    background: var(--well);
    outline: none;
    font: inherit;
    font-size: 12.5px;
    color: var(--ink);
    padding: 6px 9px;
    resize: vertical;
  }
  .in:focus {
    border-color: var(--accent-ring);
  }
  .in.jp {
    font-family: var(--font-cue);
    font-size: 14px;
  }
  .bad {
    color: var(--danger);
  }
  .good {
    color: var(--ink);
  }
  .check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-3);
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
