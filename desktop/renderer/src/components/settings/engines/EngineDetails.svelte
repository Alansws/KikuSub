<script lang="ts">
  /**
   * 引擎卡的「详情」抽屉：长路径、HF 仓库、支持语种、运行时与操作按钮。
   */
  import Icon from '../../Icon.svelte';
  import { MacButton } from '../../ui';
  import type { EngineInfo } from '../../../lib/api';
  import { runtimeLabel } from '../../../lib/settings/engineMetrics';

  let {
    engine,
    open = false,
    onOpenDir,
    onReveal,
    onVerify,
    verifying = false,
  }: {
    engine: EngineInfo;
    open?: boolean;
    onOpenDir: () => void;
    onReveal: () => void;
    onVerify: () => void;
    verifying?: boolean;
  } = $props();
</script>

<div class="eng-detail" class:open aria-hidden={!open}>
  {#if open}
    <div class="detail-row">
      <span class="detail-k">模型目录</span>
      <span class="detail-v mono set-path" title={engine.model_dir}>{engine.model_dir || '—'}</span>
    </div>
    <div class="detail-row">
      <span class="detail-k">HF 仓库</span>
      <span class="detail-v mono set-path" title={engine.hf_repo}>{engine.hf_repo || '—'}</span>
    </div>
    <div class="detail-row">
      <span class="detail-k">支持语种</span>
      <span class="detail-v detail-multi">{engine.languages?.join(' · ') || '—'}</span>
    </div>
    <div class="detail-row">
      <span class="detail-k">运行时</span>
      <span class="detail-v">{runtimeLabel(engine.family)} · 建议内存 {engine.min_ram_gb} GB</span>
    </div>
    {#if engine.notes}
      <div class="detail-row">
        <span class="detail-k">备注</span>
        <span class="detail-v detail-multi">{engine.notes}</span>
      </div>
    {/if}
    <div class="detail-actions">
      <MacButton variant="secondary" size="sm" onclick={onOpenDir}>
        <Icon name="folder" size={11} />打开目录
      </MacButton>
      <MacButton variant="ghost" size="sm" onclick={onReveal}>在访达中显示</MacButton>
      <MacButton variant="ghost" size="sm" onclick={onVerify} disabled={verifying}>
        {verifying ? '校验中…' : '校验 / 补齐'}
      </MacButton>
    </div>
  {/if}
</div>

<style>
  .eng-detail {
    display: none;
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--well);
    border-bottom-left-radius: var(--rad-card);
    border-bottom-right-radius: var(--rad-card);
  }
  .eng-detail.open {
    display: block;
  }
  .detail-row {
    display: grid;
    grid-template-columns: 4.8em minmax(0, 1fr);
    gap: var(--sp-2);
    align-items: baseline;
    padding: 3px 0;
    font-size: var(--fs-label);
  }
  .detail-k {
    color: var(--ink-3);
  }
  .detail-v {
    color: var(--ink-2);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .detail-v.mono {
    font-family: var(--font-mono);
    font-size: 11.5px;
  }
  .detail-v.detail-multi {
    white-space: normal;
    line-height: 1.5;
    overflow: visible;
  }
  .detail-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: var(--sp-2);
  }
</style>
