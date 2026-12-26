<script lang="ts">
  /**
   * 紧凑 AI 通道切换胶囊：只在 `canSwitch === true`（已配本机或云端 API 且当前页支持直调）时显示。
   * 未配 API 时整颗隐藏，避免「自动 API 不可用」灰按钮或去设置黄字刷屏。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import type { ChannelView } from '../../lib/aiChannel';
  import { openSettings } from '../../lib/settings/nav.svelte';

  let {
    view,
    model = '',
    disabled = false,
    onSelect,
  }: {
    view: ChannelView;
    model?: string;
    disabled?: boolean;
    onSelect: (channel: 'api' | 'manual') => void;
  } = $props();

  let open = $state(false);

  function pick(channel: 'api' | 'manual') {
    open = false;
    onSelect(channel);
  }
</script>

{#if view.canSwitch}
  <PopoverControl bind:open align="right" variant="menu" width={236} ariaLabel="切换执行通道">
    {#snippet trigger({ open: isOpen, toggle })}
      <MacButton
        variant="secondary"
        size="sm"
        active={isOpen}
        {disabled}
        ariaExpanded={isOpen}
        ariaHaspopup="menu"
        onclick={toggle}
        title="切换自动生成或外部手动通道"
      >
        <Icon name={view.isApi ? 'sparkle' : 'paste'} size={11} />
        <span>{view.pillLabel}</span>
        <Icon name="chevron-down" size={10} />
      </MacButton>
    {/snippet}

    {#snippet children()}
      <div class="acp-menu" role="menu">
        <MacButton
          variant="ghost"
          size="sm"
          class="acp-item {view.isApi ? 'is-on' : ''}"
          onclick={() => pick('api')}
        >
          <span class="acp-dot" class:on={view.isApi} aria-hidden="true"></span>
          <span class="acp-copy">
            <span class="acp-title">{view.effective === 'local' ? '本机模型' : '云端 API'}</span>
            <span class="acp-sub">{model || '未填模型'}</span>
          </span>
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          class="acp-item {!view.isApi ? 'is-on' : ''}"
          onclick={() => pick('manual')}
        >
          <span class="acp-dot" class:on={!view.isApi} aria-hidden="true"></span>
          <span class="acp-copy">
            <span class="acp-title">外部手动</span>
            <span class="acp-sub">复制提示词给网页 AI</span>
          </span>
        </MacButton>
        <div class="acp-sep" role="separator"></div>
        <MacButton
          variant="ghost"
          size="sm"
          class="acp-item"
          onclick={() => {
            open = false;
            openSettings('ai');
          }}
        >
          <Icon name="gear" size={12} />
          <span>配置模型与密钥…</span>
        </MacButton>
      </div>
    {/snippet}
  </PopoverControl>
{/if}

<style>
  .acp-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .acp-menu :global(.acp-item) {
    width: 100%;
    height: auto;
    min-height: 30px;
    justify-content: flex-start;
    padding: 5px var(--sp-2);
    text-align: left;
  }
  .acp-menu :global(.acp-item.is-on) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .acp-dot {
    width: 6px;
    height: 6px;
    border-radius: var(--rad-pill);
    background: var(--line);
    flex: 0 0 auto;
  }
  .acp-dot.on {
    background: var(--accent);
  }
  .acp-copy {
    display: flex;
    flex-direction: column;
    min-width: 0;
    gap: 1px;
  }
  .acp-title {
    font-size: 12.5px;
    font-weight: 550;
    line-height: 16px;
  }
  .acp-sub {
    font-size: 11px;
    color: var(--ink-3);
    font-family: var(--font-mono);
    line-height: 14px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .acp-sep {
    height: 0.5px;
    background: var(--line-2);
    margin: 2px var(--sp-1);
  }
</style>
