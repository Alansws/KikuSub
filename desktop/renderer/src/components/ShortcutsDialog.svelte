<script lang="ts">
  import Icon from './Icon.svelte';
  import { InsetGroup, MacButton, ModalSheet } from './ui';
  import {
    FIXED_SHORTCUTS,
    SHORTCUT_DEFS,
    comboFromEvent,
    comboOf,
    conflictingShortcut,
    formatCombo,
    resetShortcuts,
    savedConflict,
    setShortcut,
    shortcuts,
  } from '../lib/shortcuts.svelte';

  const groups = ['全局', '核对台', '查找', '视图'];

  const savedConflicts = $derived.by(() => {
    const map: Record<string, string> = {};
    for (const def of SHORTCUT_DEFS) {
      const conflict = savedConflict(def.id);
      if (conflict) {
        map[def.id] = conflict.fixed
          ? `与「${conflict.label}」重复（${conflict.reason ?? '系统'}固定）`
          : `与「${conflict.label}」重复`;
      }
    }
    return map;
  });

  function groupDefs(group: string) {
    return SHORTCUT_DEFS.filter((def) => def.group === group);
  }

  function capture(id: string) {
    shortcuts.capturing = id;
    shortcuts.conflict = '';
  }

  function close() {
    shortcuts.capturing = '';
    shortcuts.conflict = '';
    shortcuts.open = false;
  }

  function onKey(e: KeyboardEvent) {
    if (!shortcuts.capturing) return;
    e.preventDefault();
    e.stopImmediatePropagation();

    if (e.key === 'Escape') {
      shortcuts.capturing = '';
      shortcuts.conflict = '';
      return;
    }
    const combo = comboFromEvent(e);
    if (!combo) return;

    const conflict = conflictingShortcut(shortcuts.capturing, combo);
    if (conflict) {
      shortcuts.conflict = conflict.fixed
        ? `与「${conflict.label}」快捷键重复；它由${conflict.reason ?? '系统'}固定，不能占用`
        : `与「${conflict.label}」快捷键重复，请换一个组合`;
      return;
    }
    setShortcut(shortcuts.capturing, combo);
    shortcuts.capturing = '';
  }

  $effect(() => {
    if (!shortcuts.capturing) return;
    const handler = (e: KeyboardEvent) => onKey(e);
    window.addEventListener('keydown', handler, true);
    return () => window.removeEventListener('keydown', handler, true);
  });
</script>

<ModalSheet
  bind:open={shortcuts.open}
  title="键盘快捷键"
  subtitle="点击右侧按键后按下新的组合；重复时会自动拦截并保留原键"
  width={580}
  onclose={close}
>
  <div class="sc-body">
    {#each groups as group (group)}
      <InsetGroup title={group} compact>
        {#each groupDefs(group) as def (def.id)}
          <div
            class="sc-row"
            class:capturing={shortcuts.capturing === def.id}
            class:has-conflict={Boolean(savedConflicts[def.id])}
          >
            <span class="sc-label">
              {def.label}
              {#if def.note}<span class="sc-note">{def.note}</span>{/if}
              {#if savedConflicts[def.id] && shortcuts.capturing !== def.id}
                <span class="sc-inline-warn">
                  <Icon name="warn" size={10} />{savedConflicts[def.id]}
                </span>
              {/if}
            </span>
            <button
              class="sc-key"
              class:listening={shortcuts.capturing === def.id}
              onclick={() => capture(def.id)}
              title="点击后按下新的快捷键"
            >
              {shortcuts.capturing === def.id ? '按下新快捷键…' : formatCombo(comboOf(def.id))}
            </button>
            {#if shortcuts.capturing === def.id && shortcuts.conflict}
              <div class="sc-row-warn" role="alert">
                <Icon name="warn" size={11} />{shortcuts.conflict}
              </div>
            {/if}
          </div>
        {/each}
      </InsetGroup>
    {/each}

    <InsetGroup title="固定快捷键（菜单 / 系统）" compact>
      {#each FIXED_SHORTCUTS as fixed (fixed.id)}
        <div class="sc-row">
          <span class="sc-label">
            {fixed.label}
            <span class="sc-note">{fixed.reason} · 不可修改</span>
          </span>
          <span class="sc-key fixed">{formatCombo(fixed.combo)}</span>
        </div>
      {/each}
    </InsetGroup>
  </div>

  {#snippet footer()}
    <span class="sc-hint">按 Esc 取消当前录制</span>
    <div class="sc-spacer"></div>
    <MacButton variant="secondary" size="sm" onclick={resetShortcuts}>恢复默认</MacButton>
    <MacButton variant="primary" size="sm" onclick={close}>完成</MacButton>
  {/snippet}
</ModalSheet>

<style>
  .sc-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }
  .sc-row {
    position: relative;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1) var(--sp-3);
    min-height: 36px;
    padding: 6px var(--sp-4);
  }
  .sc-row + .sc-row::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }
  .sc-row.capturing {
    background: var(--accent-soft);
  }
  .sc-row.has-conflict {
    background: color-mix(in srgb, var(--warn) 8%, transparent);
  }
  .sc-label {
    flex: 1;
    min-width: 0;
    font-size: 12.5px;
    line-height: 17px;
    color: var(--ink);
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .sc-note {
    font-size: 11px;
    color: var(--ink-3);
  }
  .sc-inline-warn {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin-top: 2px;
    font-size: 11px;
    line-height: 15px;
    color: var(--warn);
  }
  .sc-row-warn {
    flex: 1 0 100%;
    display: flex;
    align-items: center;
    gap: 5px;
    margin: 2px 0 3px;
    padding: var(--sp-1) 7px;
    border-radius: 5px;
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 11.5px;
    line-height: 16px;
  }
  .sc-key {
    appearance: none;
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink);
    min-width: 82px;
    height: 24px;
    padding: 0 9px;
    border-radius: var(--rad-control);
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
    cursor: default;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }
  .sc-key:hover {
    border-color: var(--accent);
  }
  .sc-key.listening {
    border-color: var(--accent);
    color: var(--accent-text);
    background: var(--accent-soft);
    animation: scPulse 900ms var(--ease) infinite alternate;
  }
  .sc-key.fixed {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-color: transparent;
    color: var(--ink-3);
    background: var(--well);
    opacity: 0.78;
  }
  @keyframes scPulse {
    from {
      opacity: 0.72;
    }
    to {
      opacity: 1;
    }
  }

  .sc-hint {
    font-size: 11.5px;
    color: var(--ink-3);
  }
  .sc-spacer {
    flex: 1;
  }
</style>
