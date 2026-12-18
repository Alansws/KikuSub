<script lang="ts">
  /**
   * 引擎卡的「详情」抽屉：长路径、HF 仓库、支持语种、运行时与操作按钮。
   *
   * 2026-12（前端设计规范 §1.1 / P0-2）：
   * - 路径与 HF 仓库**去等宽**，改 `formatDisplayPath`（`~` 缩写 + 中间省略），
   *   完整值留在 `title`（R6 等宽白名单不含普通页面路径）；
   * - 操作行统一同档：`打开目录` / `在访达中显示` 是**跳转/查看** → `link`，
   *   `校验文件` 是**本页动作** → `secondary`。原来 secondary + ghost 并排，
   *   用户会把无框的那颗当成状态说明（R1）；
   * - 文案 `校验 / 补齐` → `校验文件`（R2 一个按钮一个动词）。
   */
  import Icon from '../../Icon.svelte';
  import { MacButton } from '../../ui';
  import type { EngineInfo } from '../../../lib/api';
  import { formatDisplayPath } from '../../../lib/formatPath';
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
      <span class="detail-v set-path" title={engine.model_dir}>
        {formatDisplayPath(engine.model_dir)}
      </span>
    </div>
    <div class="detail-row">
      <span class="detail-k">HF 仓库</span>
      <span class="detail-v set-path" title={engine.hf_repo}>
        {engine.hf_repo || '—'}
      </span>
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
      <!-- 跳转/查看 → link（不改数据）；本页动作 → secondary。同组不再混 ghost。 -->
      <MacButton variant="link" size="sm" onclick={onOpenDir}>
        <Icon name="folder" size={11} />打开目录
      </MacButton>
      <MacButton variant="link" size="sm" onclick={onReveal}>在访达中显示</MacButton>
      <span class="action-gap"></span>
      <MacButton
        variant="secondary"
        size="sm"
        onclick={onVerify}
        disabled={verifying}
        title="检查模型文件，缺失时自动下载"
      >
        {verifying ? '校验中…' : '校验文件'}
      </MacButton>
    </div>
  {/if}
</div>

<style>
  .eng-detail {
    display: none;
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--canvas);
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
  .detail-v.detail-multi {
    white-space: normal;
    line-height: 1.5;
    overflow: visible;
  }
  .detail-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-3);
    margin-top: var(--sp-2);
  }
  /* link 组与动作按钮之间拉开，视觉上分两层但不加竖线（本区只有 3 项）。 */
  .action-gap {
    flex: 1 1 auto;
    min-width: 0;
  }
</style>
