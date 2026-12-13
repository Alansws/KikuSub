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
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet } from '../ui';
  import {
    copyStyleDistill,
    runStyleDistillLocal,
    saveDistilledPrefs,
    styleMemory,
  } from '../../lib/styleMemory.svelte';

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
    <!-- 本机直跑：不复制不粘贴，直接给可勾选回写的草稿（2026-12-13 / S-B6）。 -->
    <section class="local">
      <header class="local-head">
        <span class="local-title">
          <Icon name="sparkle" size={11} />
          本机直接提炼
        </span>
        <MacButton
          size="sm"
          variant="ghost"
          data-sty-distill-local
          disabled={styleMemory.distillLocalBusy}
          title="用本机模型把样本变成可勾选的词偏好与规则草稿（敏感模式只走本机回环）"
          onclick={() => void runStyleDistillLocal()}
        >
          {styleMemory.distillLocalBusy ? '提炼中…' : '开始提炼'}
        </MacButton>
      </header>
      {#if styleMemory.distillError}
        <p class="local-error" role="note">
          <Icon name="warn" size={10} />
          {styleMemory.distillError}
        </p>
      {/if}
      {#if styleMemory.distillPrefs.length || styleMemory.distillRules.length}
        <div class="local-body">
          {#if styleMemory.distillPrefs.length}
            <div class="local-sec">
              <span class="local-label">词偏好（勾中的写进库）</span>
              {#each styleMemory.distillPrefs as row, index (row.jp)}
                <label class="local-row">
                  <CheckBox checked={true} ariaLabel={`采纳「${row.jp}」`} />
                  <span class="local-jp">{row.jp}</span>
                  <span class="local-arrow">→</span>
                  <span class="local-good">{row.prefer}</span>
                  {#if row.avoid.length}
                    <span class="local-avoid">不用：{row.avoid.join(' / ')}</span>
                  {/if}
                </label>
              {/each}
            </div>
          {/if}
          {#if styleMemory.distillRules.length}
            <div class="local-sec">
              <span class="local-label">规则</span>
              {#each styleMemory.distillRules as rule, index (index)}
                <p class="local-rule">{rule}</p>
              {/each}
            </div>
          {/if}
          <div class="local-acts">
            <MacButton
              size="sm"
              variant="primary"
              data-sty-distill-save
              disabled={!styleMemory.distillPrefs.length}
              onclick={() => void saveDistilledPrefs()}
            >
              写入 {styleMemory.distillPrefs.length} 条词偏好
            </MacButton>
            <span class="hint">规则请复制上面的提示词手工并入模板</span>
          </div>
        </div>
      {/if}
    </section>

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

  /* 本机直跑区（2026-12-13 / S-B6）：与「复制给外部模型」并列，不是替代关系。 */
  .local {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .local-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .local-title {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-2);
  }
  .local-error {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    color: var(--danger);
  }
  .local-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .local-sec {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .local-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .local-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
  }
  .local-jp {
    font-family: var(--font-cue);
    color: var(--ink);
  }
  .local-arrow {
    color: var(--ink-3);
  }
  .local-good {
    color: var(--accent-text);
  }
  .local-avoid {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .local-rule {
    margin: 0;
    font-size: var(--fs-sm);
    line-height: 1.6;
    color: var(--ink-2);
  }
  .local-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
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
