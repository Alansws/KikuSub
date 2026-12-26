<script lang="ts">
  /**
   * 新手 3 步快速上手卡片：只在导入页完全为空（无历史工程与作品夹）时呈现，
   * 3 列横向紧凑条，帮助首次打开软件的用户快速理解核心路径。
   */
  import Icon from '../Icon.svelte';
  import { IconButton } from '../ui';

  const DISMISS_KEY = 'kikusub.quickstart.dismissed';

  function readDismissed(): boolean {
    try {
      return localStorage.getItem(DISMISS_KEY) === '1';
    } catch {
      return false;
    }
  }

  let dismissed = $state(readDismissed());

  function dismiss() {
    dismissed = true;
    try {
      localStorage.setItem(DISMISS_KEY, '1');
    } catch {
      // 忽略受限存储环境
    }
  }

  const steps = [
    { title: '1 · 准备素材', desc: '视频、音频或现有字幕' },
    { title: '2 · 本地转写', desc: '离线识别或台本精确对齐' },
    { title: '3 · 精校与导出', desc: '听音修订、翻译并导出成片' },
  ];
</script>

{#if !dismissed}
  <div class="qs-wrap" data-testid="quickstart-guide">
    <div class="qs-grid">
      {#each steps as step (step.title)}
        <div class="qs-cell">
          <div class="qs-title">{step.title}</div>
          <div class="qs-desc">{step.desc}</div>
        </div>
      {/each}
    </div>
    <div class="qs-close">
      <IconButton label="不再提示" size="sm" onclick={dismiss}>
        <Icon name="x" size={12} />
      </IconButton>
    </div>
  </div>
{/if}

<style>
  .qs-wrap {
    position: relative;
    width: min(620px, 100%);
    margin: 0 auto;
    padding: var(--sp-3) var(--sp-5);
    border-radius: var(--rad-card);
    background: color-mix(in srgb, var(--surface) 68%, transparent);
    border: 0.5px solid var(--line-2);
    text-align: center;
  }
  .qs-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-4);
  }
  .qs-cell {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .qs-title {
    font-size: var(--fs-sm);
    font-weight: 550;
    color: var(--ink-2);
  }
  .qs-desc {
    font-size: var(--fs-label);
    line-height: 1.45;
    color: var(--ink-3);
  }
  .qs-close {
    position: absolute;
    top: var(--sp-1);
    right: var(--sp-1);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .qs-wrap:hover .qs-close,
  .qs-wrap:focus-within .qs-close {
    opacity: 1;
    pointer-events: auto;
  }
  @media (max-width: 640px) {
    .qs-grid {
      grid-template-columns: 1fr;
      gap: var(--sp-2);
    }
  }
</style>
