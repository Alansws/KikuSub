<script lang="ts">
  import { tick } from 'svelte';
  import { MacButton, ModalSheet } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    createStyleProfile,
    removeStyleProfile,
    renameStyleProfile,
  } from '../../lib/styleMemory.svelte';

  let {
    open = $bindable(false),
    mode = 'create',
    profileId = '',
    initialName = '',
    sampleCount = 0,
    onclose = undefined,
  }: {
    open?: boolean;
    mode?: 'create' | 'edit';
    profileId?: string;
    initialName?: string;
    sampleCount?: number;
    onclose?: () => void;
  } = $props();

  let name = $state('');
  let saving = $state(false);
  let inputEl = $state<HTMLInputElement | null>(null);

  $effect(() => {
    if (!open) return;
    name = initialName;
    void tick().then(() => {
      inputEl?.focus();
      if (mode === 'edit') inputEl?.select();
    });
  });

  function close() {
    open = false;
    onclose?.();
  }

  async function submit() {
    const trimmed = name.trim();
    if (!trimmed || saving) return;
    if (mode === 'edit' && trimmed === initialName.trim()) {
      close();
      return;
    }
    saving = true;
    try {
      const ok =
        mode === 'edit'
          ? await renameStyleProfile(profileId, trimmed)
          : await createStyleProfile(trimmed);
      if (ok) close();
    } finally {
      saving = false;
    }
  }

  async function handleDelete() {
    const targetId = profileId;
    const targetName = initialName;
    const count = sampleCount;
    if (!targetId || targetId === 'default') return;
    open = false;
    onclose?.();
    const ok = await confirmSheet({
      title: `删除风格分组「${targetName}」？`,
      message:
        count > 0
          ? `该分组内有 ${count} 条对比样本，删除后样本不会丢失，会自动归到「通用默认」。`
          : '该分组内目前没有对比样本，确认删除这个分组？',
      confirmLabel: '删除分组',
      destructive: true,
    });
    if (ok) await removeStyleProfile(targetId);
  }
</script>

<ModalSheet
  bind:open
  title={mode === 'edit' ? '编辑风格分组' : '新建风格分组'}
  width={420}
  onclose={close}
>
  <div class="profile-form">
    <input
      bind:this={inputEl}
      class="profile-input"
      bind:value={name}
      placeholder="如：成人互动、日常对话"
      aria-label="风格分组名称"
      autocomplete="off"
      spellcheck="false"
      onkeydown={(e) => {
        if (e.key === 'Enter' && !e.isComposing) {
          e.preventDefault();
          void submit();
        }
      }}
    />
  </div>

  {#snippet footer()}
    <div class="foot">
      {#if mode === 'edit' && profileId && profileId !== 'default'}
        <MacButton
          size="sm"
          variant="destructive"
          data-sty-profile-delete
          onclick={() => void handleDelete()}
        >
          删除分组
        </MacButton>
      {:else}
        <span aria-hidden="true"></span>
      {/if}
      <div class="foot-acts">
        <MacButton size="sm" variant="ghost" onclick={close}>取消</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          disabled={!name.trim() || saving}
          data-sty-profile-submit
          onclick={() => void submit()}
        >
          {#if saving}
            {mode === 'edit' ? '保存中…' : '创建中…'}
          {:else}
            {mode === 'edit' ? '保存' : '创建'}
          {/if}
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .profile-form {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .profile-input {
    width: 100%;
    height: 30px;
    padding: 0 10px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .profile-input:hover {
    background: var(--input-bg-hover);
  }
  .profile-input:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .foot {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
