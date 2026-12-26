<script lang="ts">
  /**
   * 生成中居中实时进度舞台（`PolishView` 与 `TranslateView` 共用）。
   * 只在「当前没有建议且正在生成」时替换空态，避免画布中央呆滞显示「还没有建议」。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';

  let {
    title,
    stage = '',
    progress = 0,
    etaS = null,
    cancelling = false,
    onCancel,
  }: {
    title: string;
    stage?: string;
    progress?: number;
    etaS?: number | null;
    cancelling?: boolean;
    onCancel: () => void;
  } = $props();

  const pct = $derived(Math.min(100, Math.max(0, Math.round(progress))));
  const etaText = $derived.by(() => {
    if (etaS === null || !Number.isFinite(etaS) || etaS <= 0) return '';
    const sec = Math.max(1, Math.round(etaS));
    if (sec >= 3600) {
      const h = Math.floor(sec / 3600);
      const m = Math.floor((sec % 3600) / 60);
      return m > 0 ? `预计剩余 ${h} 小时 ${m} 分` : `预计剩余 ${h} 小时`;
    }
    return sec >= 60 ? `预计剩余 ${Math.floor(sec / 60)} 分 ${sec % 60} 秒` : `预计剩余 ${sec}s`;
  });
  const subText = $derived([stage || '正在处理当前范围', `${pct}%`, etaText].filter(Boolean).join(' · '));
</script>

<div class="ags-wrap" role="status" aria-live="polite">
  <div class="ags-icon" aria-hidden="true">
    <Icon name="sparkle" size={20} />
  </div>
  <h2 class="ags-title">{title}</h2>
  <p class="ags-sub">{subText}</p>
  <div class="ags-track" aria-hidden="true">
    <div class="ags-fill" style:width="{pct}%"></div>
  </div>
  <div class="ags-actions">
    <MacButton
      variant="secondary"
      size="md"
      disabled={cancelling}
      onclick={onCancel}
    >
      {cancelling ? '正在中断连接…' : '停止并保留已完成'}
    </MacButton>
  </div>
</div>

<style>
  .ags-wrap {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-3);
    padding: var(--sp-10) var(--sp-6);
    text-align: center;
  }
  .ags-icon {
    width: 40px;
    height: 40px;
    border-radius: var(--rad-card);
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-text);
    animation: ags-pulse 1.8s var(--ease) infinite;
  }
  @keyframes ags-pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.72; transform: scale(0.96); }
  }
  .ags-title {
    margin: 0;
    font-size: 15px;
    font-weight: 600;
    color: var(--ink);
  }
  .ags-sub {
    margin: 0;
    font-size: 12.5px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .ags-track {
    width: min(280px, 80vw);
    height: 4px;
    border-radius: var(--rad-pill);
    background: var(--well);
    overflow: hidden;
  }
  .ags-fill {
    height: 100%;
    border-radius: var(--rad-pill);
    background: var(--accent);
    transition: width 220ms var(--ease);
  }
  .ags-actions {
    margin-top: var(--sp-1);
  }
  @media (prefers-reduced-motion: reduce) {
    .ags-icon { animation: none; }
  }
</style>
