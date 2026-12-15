<script lang="ts">
  /**
   * 键盘快捷键面板（2026-12-11 · Wave 3 重做）。
   *
   * 旧版是 580px 单栏 55 行长滚：没有搜索、没有分组、改错了不能单条恢复、
   * 也没法解绑，键帽是一个 `--well` 灰块（「⌥Q」挤成一坨，读不出是两个键）。
   *
   * 新版四件事：
   *
   * 1. **720px 双栏**：左侧分组导航（全部 / 5 个功能组 / 只读键），右侧列表；
   * 2. **实时搜索**：按功能名、说明、或按键符号（`⌥Q` / `⌘B` / `alt+q`）过滤；
   * 3. **物理键帽**：一个组合拆成多枚 `<kbd>`（`[⌥] [Q]`），`--raise` + `--btn-line`
   *    + `--shadow-btn`，与键盘上手指的动作对得上；
   * 4. **逐条维护**：hover 出现「恢复默认 ↺」与「解绑 ✕」；录制时按 Backspace 直接
   *    解绑、按 Esc 只取消录制（不再连带关掉整个面板，靠 `escapeGuard`）。
   *
   * 冲突处理仍是硬规则：**保留原键不保存**，提示显示在正在录制的那一行下面
   * （面板底部用户看不到）。撞上菜单 / 系统固定键时不给「直接替换」——那会
   * 把一个能保存的组合变成按下去就退出应用。
   */
  import Icon from './Icon.svelte';
  import { MacButton, ModalSheet } from './ui';
  import {
    EXPORT_SHORTCUTS,
    FIXED_SHORTCUTS,
    GROUP_ORDER,
    SHORTCUT_DEFS,
    comboFromEvent,
    comboOf,
    comboToKeys,
    conflictingShortcut,
    customizedCount,
    clearShortcut,
    isCustomized,
    resetShortcut,
    resetShortcuts,
    savedConflict,
    setShortcut,
    shortcutMatchesQuery,
    shortcuts,
    takeOverShortcut,
    type FixedShortcut,
    type ShortcutDef,
  } from '../lib/shortcuts.svelte';

  /** 左栏选中的分组：空串 = 全部；`readonly` = 导出页专用 + 系统固定。 */
  let activeGroup = $state('');
  let query = $state('');
  let onlyCustom = $state(false);
  /** 录制中撞到冲突时暂存的那个组合，供「直接替换」使用。 */
  let pendingCombo = $state('');

  const READONLY = 'readonly';

  type Row =
    | { kind: 'def'; def: ShortcutDef }
    | { kind: 'fixed'; item: FixedShortcut };

  interface Section {
    title: string;
    rows: Row[];
  }

  const customized = $derived.by(() => {
    // 读一次 map，改键后计数与「已自定义」胶囊一起更新。
    void shortcuts.map;
    return customizedCount();
  });

  const sections = $derived.by<Section[]>(() => {
    const out: Section[] = [];
    const wantGroups = activeGroup && activeGroup !== READONLY
      ? GROUP_ORDER.filter((group) => group === activeGroup)
      : activeGroup === READONLY
        ? []
        : GROUP_ORDER;

    for (const group of wantGroups) {
      const rows: Row[] = SHORTCUT_DEFS.filter((def) => def.group === group)
        .filter((def) => !onlyCustom || isCustomized(def.id))
        .filter((def) =>
          shortcutMatchesQuery(query, {
            label: def.label,
            note: def.note,
            combo: comboOf(def.id),
          }),
        )
        .map((def) => ({ kind: 'def', def }));
      if (rows.length) out.push({ title: group, rows });
    }

    if (!activeGroup || activeGroup === READONLY) {
      const readonlyGroups: [string, FixedShortcut[]][] = [
        ['导出页专用（仅导出页生效）', EXPORT_SHORTCUTS],
        ['系统固定（菜单 / 系统占用）', FIXED_SHORTCUTS],
      ];
      for (const [title, items] of readonlyGroups) {
        const rows: Row[] = items
          .filter((item) =>
            shortcutMatchesQuery(query, { label: item.label, note: item.reason, combo: item.combo }),
          )
          .map((item) => ({ kind: 'fixed', item }));
        if (rows.length && !onlyCustom) out.push({ title, rows });
      }
    }
    return out;
  });

  function groupCount(group: string): number {
    return SHORTCUT_DEFS.filter((def) => def.group === group).length;
  }

  function capture(id: string) {
    shortcuts.capturing = id;
    shortcuts.conflict = '';
    pendingCombo = '';
  }

  function close() {
    shortcuts.capturing = '';
    shortcuts.conflict = '';
    pendingCombo = '';
    shortcuts.open = false;
  }

  function stopCapture() {
    shortcuts.capturing = '';
    shortcuts.conflict = '';
    pendingCombo = '';
  }

  function onKey(e: KeyboardEvent) {
    if (!shortcuts.capturing) return;
    e.preventDefault();
    e.stopImmediatePropagation();

    if (e.key === 'Escape') {
      stopCapture();
      return;
    }
    // Backspace / Delete：清空这条绑定（解绑），比「再找一个不冲突的键」快。
    if (e.key === 'Backspace' || e.key === 'Delete') {
      clearShortcut(shortcuts.capturing);
      stopCapture();
      return;
    }
    const combo = comboFromEvent(e);
    if (!combo) return;

    const conflict = conflictingShortcut(shortcuts.capturing, combo);
    if (conflict) {
      pendingCombo = combo;
      shortcuts.conflict = conflict.fixed
        ? `与「${conflict.label}」快捷键重复；它由${conflict.reason ?? '系统'}固定，不能占用`
        : `与「${conflict.label}」快捷键重复，请换一个组合（或直接替换）`;
      return;
    }
    setShortcut(shortcuts.capturing, combo);
    stopCapture();
  }

  function takeOver() {
    if (!shortcuts.capturing || !pendingCombo) return;
    if (takeOverShortcut(shortcuts.capturing, pendingCombo)) stopCapture();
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
  subtitle="点击右侧键帽后按下新组合；↺ 恢复默认，✕ 解绑，Backspace 也可解绑"
  width={720}
  maxHeight="min(78vh, 680px)"
  escapeGuard={() => Boolean(shortcuts.capturing)}
  onclose={close}
>
  <div class="sc-body" data-sc-panel>
    <div class="sc-bar">
      <div class="sc-search">
        <Icon name="search" size={12} />
        <input
          data-sc-search
          type="search"
          placeholder="搜索功能、说明或按键（如 ⌥Q、⌘B）"
          bind:value={query}
          aria-label="搜索快捷键"
        />
      </div>
      <button
        type="button"
        class="sc-only"
        class:on={onlyCustom}
        data-sc-only-custom
        aria-pressed={onlyCustom}
        onclick={() => (onlyCustom = !onlyCustom)}
      >
        仅看已修改
        <span class="sc-only-n">{customized}</span>
      </button>
    </div>

    <div class="sc-cols">
      <nav class="sc-rail" data-sc-rail aria-label="快捷键分组">
        <button
          type="button"
          class="sc-rail-item"
          class:on={activeGroup === ''}
          onclick={() => (activeGroup = '')}
        >
          全部
        </button>
        {#each GROUP_ORDER as group (group)}
          <button
            type="button"
            class="sc-rail-item"
            class:on={activeGroup === group}
            data-sc-group-nav={group}
            onclick={() => (activeGroup = group)}
          >
            {group}
            <span class="sc-rail-n">{groupCount(group)}</span>
          </button>
        {/each}
        <button
          type="button"
          class="sc-rail-item"
          class:on={activeGroup === READONLY}
          onclick={() => (activeGroup = READONLY)}
        >
          只读键
        </button>
      </nav>

      <div class="sc-list">
        {#each sections as section (section.title)}
          <section class="sc-sec" data-sc-group={section.title}>
            <h3 class="sc-sec-title">{section.title}</h3>
            {#each section.rows as row (row.kind === 'def' ? row.def.id : row.item.id)}
              {#if row.kind === 'def'}
                {@const def = row.def}
                {@const conflict = savedConflict(def.id)}
                {@const custom = isCustomized(def.id)}
                <div
                  class="sc-row"
                  class:capturing={shortcuts.capturing === def.id}
                  class:has-conflict={Boolean(conflict)}
                  data-sc-row={def.id}
                >
                  <div class="sc-meta">
                    <span class="sc-label">
                      {def.label}
                      {#if custom}<span class="sc-chip" data-sc-custom>已自定义</span>{/if}
                    </span>
                    {#if def.note}<span class="sc-note">{def.note}</span>{/if}
                    {#if conflict && shortcuts.capturing !== def.id}
                      <span class="sc-inline-warn">
                        <Icon name="warn" size={10} />{conflict.fixed
                          ? `与「${conflict.label}」重复（${conflict.reason ?? '系统'}固定）`
                          : `与「${conflict.label}」重复`}
                      </span>
                    {/if}
                  </div>

                  <div class="sc-keys">
                    <button
                      type="button"
                      class="sc-cap"
                      class:listening={shortcuts.capturing === def.id}
                      data-sc-cap={def.id}
                      onclick={() => capture(def.id)}
                      title="点击后按下新的快捷键"
                    >
                      {#if shortcuts.capturing === def.id}
                        <span class="sc-listen">按下新快捷键…</span>
                      {:else if comboOf(def.id)}
                        {#each comboToKeys(comboOf(def.id)) as key (key)}
                          <kbd class="sc-key">{key}</kbd>
                        {/each}
                      {:else}
                        <span class="sc-unbound">未绑定</span>
                      {/if}
                    </button>
                    <div class="sc-tools">
                      <button
                        type="button"
                        class="sc-tool"
                        data-sc-reset={def.id}
                        title="恢复默认"
                        aria-label={`把「${def.label}」恢复默认`}
                        onclick={() => resetShortcut(def.id)}
                      >
                        <Icon name="undo" size={11} />
                      </button>
                      <button
                        type="button"
                        class="sc-tool"
                        data-sc-unbind={def.id}
                        title="解绑（清除这条快捷键）"
                        aria-label={`解绑「${def.label}」`}
                        onclick={() => clearShortcut(def.id)}
                      >
                        <Icon name="close" size={11} />
                      </button>
                    </div>
                  </div>

                  {#if shortcuts.capturing === def.id && shortcuts.conflict}
                    <div class="sc-row-warn" role="alert">
                      <Icon name="warn" size={11} />{shortcuts.conflict}
                      {#if pendingCombo}
                        <button type="button" class="sc-take" data-sc-takeover onclick={takeOver}>
                          直接替换
                        </button>
                      {/if}
                    </div>
                  {/if}
                </div>
              {:else}
                {@const item = row.item}
                <div class="sc-row readonly" data-sc-row={item.id}>
                  <div class="sc-meta">
                    <span class="sc-label">{item.label}</span>
                    <span class="sc-note">{item.reason} · 不可修改</span>
                  </div>
                  <div class="sc-keys">
                    <span class="sc-cap fixed">
                      {#each comboToKeys(item.combo) as key (key)}
                        <kbd class="sc-key">{key}</kbd>
                      {/each}
                    </span>
                  </div>
                </div>
              {/if}
            {/each}
          </section>
        {/each}

        {#if !sections.length}
          <p class="sc-empty" data-sc-empty>没有匹配的快捷键</p>
        {/if}
      </div>
    </div>
  </div>

  {#snippet footer()}
    <span class="sc-hint">Esc 取消当前录制 · Backspace 解绑</span>
    <div class="sc-spacer"></div>
    <MacButton variant="secondary" size="sm" onclick={resetShortcuts}>全部恢复默认</MacButton>
    <MacButton variant="primary" size="sm" onclick={close}>完成</MacButton>
  {/snippet}
</ModalSheet>

<style>
  .sc-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    min-height: 0;
  }
  .sc-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .sc-search {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink-3);
  }
  .sc-search:focus-within {
    border-color: var(--accent-line);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .sc-search input {
    flex: 1;
    min-width: 0;
    appearance: none;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
  }
  .sc-search input::placeholder {
    color: var(--ink-muted);
  }
  .sc-only {
    appearance: none;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--btn-line);
    background: var(--btn-bg);
    box-shadow: var(--shadow-btn);
    color: var(--ink-2);
    font: inherit;
    font-size: 12px;
    cursor: default;
  }
  .sc-only.on {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .sc-only-n {
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
  }
  .sc-only.on .sc-only-n {
    color: var(--accent-text);
  }

  .sc-cols {
    display: flex;
    gap: var(--sp-3);
    min-height: 0;
    height: min(58vh, 470px);
  }
  .sc-rail {
    flex: 0 0 152px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding-right: var(--sp-2);
    border-right: 0.5px solid var(--line-2);
    overflow-y: auto;
  }
  .sc-rail-item {
    appearance: none;
    border: 0;
    background: transparent;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    color: var(--ink-2);
    font: inherit;
    font-size: 12px;
    text-align: left;
    cursor: default;
  }
  .sc-rail-item:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .sc-rail-item.on {
    background: var(--sb-active-bg);
    color: var(--accent-text);
    font-weight: 600;
  }
  .sc-rail-n {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .sc-rail-item.on .sc-rail-n {
    color: var(--accent-text);
    opacity: 0.78;
  }

  .sc-list {
    flex: 1;
    min-width: 0;
    overflow-y: auto;
    padding-right: var(--sp-1);
  }
  .sc-sec + .sc-sec {
    margin-top: var(--sp-4);
  }
  .sc-sec-title {
    position: sticky;
    top: 0;
    z-index: 1;
    margin: 0 0 2px;
    padding: var(--sp-1) 0 var(--sp-1) var(--sp-3);
    background: var(--raise);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }

  .sc-row {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 38px;
    padding: 6px var(--sp-3);
    border-radius: var(--rad-control);
  }
  .sc-row:hover {
    background: var(--row-hover);
  }
  .sc-row.capturing {
    background: var(--accent-soft);
  }
  .sc-row.has-conflict {
    background: color-mix(in srgb, var(--warn) 8%, transparent);
  }
  .sc-meta {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .sc-label {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: 12.5px;
    line-height: 17px;
    color: var(--ink);
  }
  .sc-note {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
  }
  .sc-chip {
    flex: 0 0 auto;
    height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
    line-height: 15px;
    letter-spacing: 0.02em;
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

  .sc-keys {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .sc-cap {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    min-width: 62px;
    height: 26px;
    padding: 0 7px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--btn-line);
    background: var(--btn-bg);
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    font: inherit;
    cursor: default;
    justify-content: center;
    transition:
      border-color var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .sc-cap:hover {
    border-color: var(--accent-line);
  }
  .sc-cap.fixed {
    border-color: transparent;
    box-shadow: none;
    background: transparent;
    opacity: 0.72;
    min-width: 0;
    padding: 0;
  }
  .sc-cap.listening {
    min-width: 132px;
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-text);
    animation: scPulse 900ms var(--ease) infinite alternate;
  }
  .sc-key {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 18px;
    height: 18px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-xs);
    border: 0.5px solid var(--btn-line);
    background: var(--raise);
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 1;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .sc-cap.fixed .sc-key {
    border-color: var(--line-2);
    background: var(--well);
    color: var(--ink-3);
  }
  .sc-listen {
    font-size: 11.5px;
    white-space: nowrap;
  }
  .sc-unbound {
    font-size: 11.5px;
    color: var(--ink-3);
  }
  .sc-tools {
    display: flex;
    align-items: center;
    gap: 2px;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .sc-row:hover .sc-tools,
  .sc-row:focus-within .sc-tools {
    opacity: 1;
  }
  .sc-tool {
    appearance: none;
    width: 22px;
    height: 22px;
    display: grid;
    place-items: center;
    border: 0;
    border-radius: var(--rad-xs);
    background: transparent;
    color: var(--ink-3);
    cursor: default;
  }
  .sc-tool:hover {
    background: var(--fill-strong);
    color: var(--ink);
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
  .sc-take {
    appearance: none;
    margin-left: auto;
    height: 20px;
    padding: 0 7px;
    border-radius: var(--rad-xs);
    border: 0.5px solid currentColor;
    background: transparent;
    color: inherit;
    font: inherit;
    font-size: 11px;
    cursor: default;
  }
  .sc-take:hover {
    background: color-mix(in srgb, var(--warn) 16%, transparent);
  }
  .sc-empty {
    margin: var(--sp-8) 0;
    text-align: center;
    font-size: 12.5px;
    color: var(--ink-3);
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
