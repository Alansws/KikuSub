<script lang="ts">
  /**
   * 转写页「本次产出」模式选卡（Stage 4B）。
   *
   * 2026-12-16 从「转写配置」里的 `SegmentedControl` 提升为页面级三卡：
   * 产出是这一趟最重的决定（写主稿 / 只写第二版 / 两版一起），原来和「写入方式 /
   * 人声分离 / 输出格式」长得一模一样，扫一眼分不出主次。
   *
   * 视觉语言与导出页 `ExportModeCards` 同源：三张卡都常驻一行「代价 / 后果」短语，
   * 选之前就能横向比较；选中态 = 强调色描边 + 浅强调底 + 单选圆点。
   * 不可用档位把原因直接写进卡片副标题（不是只靠灰掉 + title），
   * 符合 DESIGN.md「不可用按钮附近必须给出一行原因」。
   */
  import Icon from '../Icon.svelte';
  import { InfoTooltip } from '../ui';
  import type { OutputTarget } from '../../lib/transcribePlan';

  let {
    value = 'primary' as OutputTarget,
    hasCues = false,
    dualCount = 0,
    onchange,
  }: {
    value?: OutputTarget;
    hasCues?: boolean;
    dualCount?: number;
    onchange?: (value: OutputTarget) => void;
  } = $props();

  const cards = $derived([
    {
      key: 'primary' as const,
      icon: 'listcheck',
      title: '主稿',
      desc: '写进核对台，成为当前字幕',
      disabled: false,
      reason: '',
    },
    {
      key: 'alt' as const,
      icon: 'rows',
      title: '第二版',
      desc: hasCues ? '只读对照，核对台一条不动' : '先有一版主稿，第二版才有东西可对照',
      disabled: !hasCues,
      reason: hasCues ? '' : '先有一版主稿，第二版才有东西可对照',
    },
    {
      key: 'both' as const,
      icon: 'split',
      title: '两版一起',
      desc: dualCount ? '顺序跑两个引擎，副稿进第二版' : '需要再启用一个日语引擎',
      disabled: !dualCount,
      reason: dualCount ? '' : '需要再启用一个日语引擎，才能两版一起跑',
    },
  ]);
</script>

<div class="output-mode">
  <div class="om-head">
    <span class="om-title">本次产出</span>
    <InfoTooltip text="主稿写进核对台；第二版只做对照，不会改动主稿；两版一起会顺序跑两个引擎（需 12GB 以上内存）。" />
  </div>
  <div class="om-grid" role="radiogroup" aria-label="本次产出">
    {#each cards as card (card.key)}
      {@const active = value === card.key}
      <button
        type="button"
        role="radio"
        aria-checked={active}
        class="om-card"
        class:active
        disabled={card.disabled}
        data-output-mode={card.key}
        title={card.disabled ? card.reason : card.desc}
        onclick={() => {
          if (active) return;
          onchange?.(card.key);
        }}
      >
        <span class="om-ico" aria-hidden="true"><Icon name={card.icon} size={14} /></span>
        <span class="om-text">
          <span class="om-name">{card.title}</span>
          <span class="om-desc">{card.desc}</span>
        </span>
        <span class="om-dot" aria-hidden="true"></span>
      </button>
    {/each}
  </div>
</div>

<style>
  .output-mode {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .om-head {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0 var(--sp-4);
    min-height: 18px;
  }
  .om-title {
    font-size: 11.5px;
    font-weight: 600;
    line-height: 16px;
    letter-spacing: 0.01em;
    color: var(--ink-2);
  }
  .om-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-2);
    min-width: 0;
  }
  .om-card {
    appearance: none;
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
    min-width: 0;
    padding: 10px var(--sp-2) 10px var(--sp-3);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    color: var(--ink);
    font: inherit;
    text-align: left;
    cursor: default;
    transition:
      border-color var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .om-card:hover:not(:disabled):not(.active) {
    border-color: var(--btn-line-hover);
    background: var(--raise-hover);
  }
  .om-card.active {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .om-card:disabled {
    opacity: 0.55;
  }
  .om-card:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .om-ico {
    flex: 0 0 auto;
    display: grid;
    place-items: center;
    width: 16px;
    height: 18px;
    color: var(--ink-3);
  }
  .om-card.active .om-ico {
    color: var(--accent-text);
  }
  .om-text {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .om-name {
    font-size: 12.5px;
    line-height: 18px;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .om-card.active .om-name {
    font-weight: 600;
  }
  .om-desc {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-2);
    text-wrap: pretty;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .om-dot {
    flex: 0 0 auto;
    width: 14px;
    height: 14px;
    margin-top: 2px;
    border-radius: 50%;
    border: 1.5px solid var(--line-strong);
    display: grid;
    place-items: center;
  }
  .om-card.active .om-dot {
    border-color: var(--accent);
  }
  .om-card.active .om-dot::after {
    content: '';
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
  }
</style>
