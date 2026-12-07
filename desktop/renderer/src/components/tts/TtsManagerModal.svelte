<script lang="ts">
  /**
   * 音色库与克隆管理独立小窗（`portal` 挂到 `body` 避开 `.view-enter` transform 偏移）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import TtsVoiceManager from './TtsVoiceManager.svelte';
  import { portal } from '../../lib/portal';

  let {
    open = false,
    cueIndex = -1,
    initialAction = 'library',
    onclose,
  }: {
    open?: boolean;
    cueIndex?: number;
    initialAction?: 'library' | 'extract';
    onclose: () => void;
  } = $props();

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      onclose();
    }
  }
</script>

{#if open}
  <div
    class="tts-modal-root"
    use:portal
    role="dialog"
    aria-modal="true"
    aria-label="管理朗读音色与克隆模型"
    tabindex="-1"
    onkeydown={onKey}
  >
    <button
      type="button"
      class="tts-modal-backdrop"
      aria-label="关闭音色管理窗口"
      onclick={onclose}
    ></button>
    <div class="tts-modal-card">
      <header class="tts-modal-head">
        <h2>朗读音色与克隆管理</h2>
        <MacButton variant="ghost" size="sm" icon onclick={onclose} title="关闭（Esc）" ariaLabel="关闭">
          <Icon name="close" size={12} />
        </MacButton>
      </header>
      <div class="tts-modal-body">
        <TtsVoiceManager mode="modal" {cueIndex} {initialAction} />
      </div>
    </div>
  </div>
{/if}

<style>
  .tts-modal-root {
    position: fixed;
    inset: 0;
    z-index: 60;
    display: grid;
    place-items: center;
    padding: var(--sp-4);
  }
  .tts-modal-backdrop {
    position: fixed;
    inset: 0;
    border: 0;
    background: rgba(0, 0, 0, 0.34);
    cursor: default;
  }
  .tts-modal-card {
    position: relative;
    z-index: 1;
    width: min(520px, 92vw);
    max-height: min(620px, 86vh);
    display: flex;
    flex-direction: column;
    background: var(--bg-panel);
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
  }
  .tts-modal-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 0.5px solid var(--line);
  }
  .tts-modal-head h2 {
    margin: 0;
    font-size: 13.5px;
    font-weight: 600;
    color: var(--ink);
  }
  .tts-modal-body {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
  }
</style>
