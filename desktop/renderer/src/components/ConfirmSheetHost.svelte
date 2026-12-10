<script lang="ts">
  /**
   * 全局确认框宿主：独立挂载在 #app 之外，不随任何业务视图切页销毁。
   * 队列与键盘策略在 lib/confirmSheetQueue.ts，纯逻辑由 node --test 覆盖。
   */
  import { onMount } from 'svelte';
  import { MacButton, ModalSheet } from './ui';
  import {
    mountConfirmSheetHost,
    type ConfirmSheetHostController,
  } from '../lib/confirmSheet.svelte';
  import {
    createConfirmSheetQueue,
    normalizeConfirmRequest,
    type ConfirmSheetRequest,
    type ConfirmSheetState,
  } from '../lib/confirmSheetQueue';

  const queue = createConfirmSheetQueue();
  let pending = $state<ConfirmSheetState | null>(null);
  let confirmButton = $state<HTMLButtonElement | null>(null);

  const controller: ConfirmSheetHostController = {
    show(request) {
      queue.ask(request).then(() => sync());
      sync();
      return queue.active ? normalizeConfirmRequest(queue.active) : null;
    },
    confirm() {
      const settled = queue.confirm();
      if (settled) sync();
      return settled;
    },
    cancel() {
      const settled = queue.cancel();
      if (settled) sync();
      return settled;
    },
  };

  function sync() {
    const request = queue.take();
    pending = request ? normalizeConfirmRequest(request) : null;
    if (pending) queueMicrotask(() => confirmButton?.focus());
  }

  function cancel() {
    controller.cancel();
  }

  function onKeydown(event: KeyboardEvent) {
    if (!pending || event.isComposing) return;
    if (event.key === 'Enter') {
      // 只接管对话框内的 Enter；别抢后台页面的键盘动作。
      const target = event.target as HTMLElement | null;
      if (!target?.closest('.ui-sheet')) return;
      // 焦点在「取消」或关闭按钮上时，Enter 尊重该按钮，不强行确认。
      if (target.closest('button') && !confirmButton?.contains(target)) return;
      event.preventDefault();
      event.stopPropagation();
      controller.confirm();
    }
  }

  onMount(() => {
    const unmount = mountConfirmSheetHost(controller);
    window.addEventListener('keydown', onKeydown);
    return () => {
      window.removeEventListener('keydown', onKeydown);
      unmount();
      queue.settleAllCancelled();
      pending = null;
    };
  });
</script>

<ModalSheet open={Boolean(pending)} title={pending?.title ?? '确认操作'} width={460} onclose={cancel}>
  {#if pending}
    <p class="confirm-message">{pending.message}</p>
  {/if}

  {#snippet footer()}
    <MacButton variant="ghost" size="md" onclick={cancel}>取消</MacButton>
    <MacButton
      bind:el={confirmButton}
      variant={pending?.destructive ? 'destructive' : 'primary'}
      size="md"
      onclick={() => controller.confirm()}
    >
      {pending?.confirmLabel ?? '确定'}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .confirm-message {
    margin: 0;
    color: var(--ink);
    font-size: var(--fs-md);
    line-height: 1.55;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    user-select: text;
  }
</style>
