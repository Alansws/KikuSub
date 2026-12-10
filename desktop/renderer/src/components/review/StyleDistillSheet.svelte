<script lang="ts">
  /**
   * 「提炼风格规则」复利蒸馏弹窗（2026-12-11）。
   *
   * 把当前分组的对比样本 + 当前翻译提示词打成一个元提示词，复制给外部最强模型
   * （Claude / Gemini / GPT 网页版），让它输出「用词对照表 + 避坑规则 + 翻译 V2」，
   * 再把 V2 粘贴进「提示词库」。这是飞轮的最后一环：
   *
   *   单句纠偏 → 动态 Few-Shot 生效 → 规则蒸馏升级模板 → 下一片初译通过率跃升。
   */
  import { MacButton, ModalSheet } from '../ui';
  import { copyStyleDistill, styleMemory } from '../../lib/styleMemory.svelte';

  async function copy(): Promise<void> {
    await copyStyleDistill();
  }
</script>

<ModalSheet
  bind:open={styleMemory.distillOpen}
  title="提炼风格规则"
  subtitle={`用当前分组的 ${styleMemory.distillCount} 条对比样本，让更强的模型升级「翻译 V2」`}
  width={760}
  onclose={() => (styleMemory.distillOpen = false)}
>
  <div class="distill">
    {#if styleMemory.distillBusy}
      <div class="sty-empty">正在打包样本…</div>
    {:else if !styleMemory.distillPrompt}
      <div class="sty-empty">当前分组还没有对比样本：先在核对台改几句、收割入库后再来。</div>
    {:else}
      <textarea class="prompt mono" readonly value={styleMemory.distillPrompt}></textarea>
      <p class="note">
        复制后粘给外部模型；它输出的新版提示词直接粘进「提示词库 → 翻译」保存为一版
        「翻译V2」。占位符（{'{'}{'{'}SRT{'}'}{'}'} 等）不会被这段文字改动。
      </p>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">{styleMemory.distillPrompt.length} 字符</span>
      <div class="acts">
        <MacButton size="sm" variant="ghost" onclick={() => (styleMemory.distillOpen = false)}>
          关闭
        </MacButton>
        <MacButton
          size="sm"
          variant="primary"
          disabled={!styleMemory.distillPrompt.trim()}
          onclick={() => void copy()}
        >
          复制蒸馏提示词
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .distill {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .prompt {
    width: 100%;
    height: min(420px, 48vh);
    resize: vertical;
    padding: 10px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink-2);
    font-size: 11px;
    line-height: 1.6;
    outline: none;
    user-select: text;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .note {
    margin: 0;
    font-size: 10.5px;
    line-height: 1.6;
    color: var(--ink-3);
  }
  .sty-empty {
    padding: var(--sp-10) var(--sp-3);
    text-align: center;
    font-size: 12px;
    color: var(--ink-3);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
  }
  .hint {
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    gap: var(--sp-2);
  }
</style>
