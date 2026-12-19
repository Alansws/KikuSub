<script lang="ts">
  /**
   * 顶部 32px 极简轨控条的右侧控件（Phase 4 重构）：
   *
   * - 0 或 1 条译文轨时隐藏语种下拉框（消灭神秘的 `zh-Hans` 孤立选择框）；
   *   仅 ≥2 条译文轨时才渲染可读中文语种切换器（`简体中文` / `繁體中文` / `英文`）。
   * - 整轨全部同步时安静不占位，仅留一个 `⋯` 菜单（菜单顶部展示完整轨数与同步状态，
   *   下方收纳导入 / 补译 / 撤销 / 删除）；
   * - 仅在真有待译或原文已改时浮现一枚紧凑胶囊（点击直接打开补译）。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import { removeTranslationTrack } from '../../lib/trackRemoval.svelte';
  import {
    app,
    importTranslationFromExport,
    setTrackLang,
    translationPendingCounts,
    undoTranslation,
  } from '../../lib/store.svelte';
  import { gapCountsNow, gapListNow, openGapFill } from '../../lib/gapFill.svelte';
  import { compactTrackBadge, trackLangLabel } from '../../lib/cueTimeNudge';

  const trackLangs = $derived(Object.keys(app.translations).sort());
  const track = $derived(app.translations[app.trackLang]);
  const hasTrack = $derived(Boolean(track));
  const count = $derived(Number(track?.count ?? 0));
  const pending = $derived(translationPendingCounts());
  const gapCount = $derived(gapListNow().length);
  const gapInfo = $derived(gapCountsNow());
  const badgeText = $derived(compactTrackBadge(pending.gap, pending.stale));
  const langName = $derived(trackLangLabel(app.trackLang));

  const statusText = $derived(
    !hasTrack
      ? '暂无译文'
      : [
          `${count} 条`,
          pending.stale > 0 ? `${pending.stale} 条原文已改` : '',
          pending.gap > 0 ? `${pending.gap} 条待译` : '',
          !pending.stale && !pending.gap ? '全部同步' : '',
        ]
          .filter(Boolean)
          .join(' · '),
  );

  let open = $state(false);
  let triggerEl = $state<HTMLButtonElement | null>(null);
  let menuEl = $state<HTMLDivElement | null>(null);

  function hide(refocus = false) {
    if (!open) return;
    open = false;
    if (refocus) triggerEl?.focus();
  }

  function run(action: () => void) {
    hide(false);
    action();
  }

  // 打开后把焦点放到第一项（原来是自己的 `show()` 里 await tick；现在开合由
  // `PopoverControl` 的绑定负责，焦点仍归这个组件管）。
  $effect(() => {
    if (!open) return;
    void tick().then(() => {
      if (open) menuEl?.querySelector<HTMLButtonElement>('button')?.focus();
    });
  });

  function onMenuKey(e: KeyboardEvent) {
    if (!open) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      hide(true);
      return;
    }
    if (e.key === 'Tab') {
      hide(false);
      return;
    }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    e.stopPropagation();
    const items = [...(menuEl?.querySelectorAll<HTMLButtonElement>('button') ?? [])];
    if (!items.length) return;
    const at = items.indexOf(document.activeElement as HTMLButtonElement);
    const next =
      e.key === 'ArrowDown'
        ? (at + 1) % items.length
        : (at - 1 + items.length) % items.length;
    items[next]?.focus();
  }
</script>

<div class="track-bar">
  {#if hasTrack}
    {#if badgeText}
      {#if gapCount > 0}
        <button
          type="button"
          class="tb-pill"
          class:warn={pending.stale > 0 && pending.gap === 0}
          onclick={() => void openGapFill(true)}
          title={`${langName} · ${statusText}；点击直接补译当前范围内的 ${gapInfo.total} 条待译`}
        >
          {badgeText}
        </button>
      {:else}
        <button
          type="button"
          class="tb-pill warn"
          onclick={() => (open ? hide(false) : (open = true))}
          title={`${langName} · ${statusText}（「原文已改」= 原文调整后译文可能需要同步）`}
        >
          {badgeText}
        </button>
      {/if}
    {/if}

    <!--
      译文轨菜单（2026-12-10）：从「手写 absolute 弹层」迁到 `PopoverControl`。
      旧实现挂在 `.track-bar` 里（`position: absolute; top: 28px; right: 0`），
      祖先 `aside.inspector` 的 `overflow: hidden` 与 `.ins-scroll` 的 `overflow-y: auto`
      会把它裁掉——与 TTS 弹层同一类隐患，只是宽度够窄时还没露馅。
      选择器 `.tb-menu` / 结构类名保持不变，`verify_phase4_inspector.mjs` 继续可用。
    -->
    <PopoverControl
      bind:open
      align="right"
      width={176}
      variant="menu"
      panelClass="tb-menu"
      ariaLabel="译文轨操作"
      onclose={() => hide(false)}
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <MacButton
          variant="ghost"
          size="sm"
          class="tb-trigger"
          bind:el={triggerEl}
          active={isOpen}
          onclick={toggle}
          title="切换或管理译文轨"
          data-track-status={`${langName} · ${statusText}`}
          ariaLabel="切换或管理译文轨"
          ariaHaspopup="menu"
          ariaExpanded={isOpen}
        >
          <span class="tb-trigger-label">{langName}</span>
          <Icon name="chevron-down" size={11} />
        </MacButton>
      {/snippet}

      {#snippet children()}
        <!-- 内层再包一个本组件作用域的类：`panelClass` 落在外层 `.ui-pop` 上（那是
             `PopoverControl` 的作用域），只有这一层里的选择器能被本组件的 `<style>` 命中。
             脚本仍按 `.tb-menu …` 取元素，结构不变。 -->
        <div
          class="tb-menu-inner"
          role="menu"
          tabindex="-1"
          bind:this={menuEl}
          onkeydown={onMenuKey}
        >
          {#if trackLangs.length >= 2}
            {#each trackLangs as lang (lang)}
              <button
                class="tb-lang-item"
                role="menuitem"
                onclick={() => run(() => setTrackLang(lang))}
              >
                <span>{trackLangLabel(lang)}</span>
                {#if lang === app.trackLang}
                  <Icon name="check" size={11} />
                {/if}
              </button>
            {/each}
            <div class="tb-sep" role="separator"></div>
          {/if}
          <div class="tb-menu-head" title={`${langName} · ${statusText}`}>
            <span class="tb-menu-lang">{langName}</span>
            <span class="tb-status">{statusText}</span>
          </div>
          <div class="tb-sep" role="separator"></div>
          {#if gapCount > 0}
            <button role="menuitem" onclick={() => run(() => void openGapFill(true))}>
              补译待译条目（{gapCount}）
            </button>
          {/if}
          <button
            role="menuitem"
            onclick={() => run(() => importTranslationFromExport())}
            disabled={!app.cues.length}
          >
            导入译文
          </button>
          <button role="menuitem" onclick={() => run(() => undoTranslation())}>撤销译文</button>
          <div class="tb-sep" role="separator"></div>
          <button
            class="danger"
            role="menuitem"
            onclick={() => run(() => removeTranslationTrack())}
            title="删除整条译文轨；原文与时间轴不受影响，⌘Z 可撤回"
          >
            删除译文
          </button>
        </div>
      {/snippet}
    </PopoverControl>
  {:else}
    <MacButton
      variant="ghost"
      size="sm"
      class="tb-import"
      onclick={() => importTranslationFromExport()}
      disabled={!app.cues.length}
      title="选择与当前原文逐条对齐的译文 SRT / VTT"
    >
      导入译文
    </MacButton>
  {/if}
</div>

<style>
  .track-bar {
    position: relative;
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
    flex: 0 1 auto;
  }
  .tb-pill {
    appearance: none;
    border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
    background: var(--accent-soft);
    color: var(--accent-text);
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    font: inherit;
    font-size: var(--fs-label);
    font-weight: 500;
    line-height: 20px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 0 1 auto;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease);
  }
  .tb-pill:hover {
    background: color-mix(in srgb, var(--accent) 18%, transparent);
  }
  .tb-pill:focus-visible {
    outline: none;
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .tb-pill.warn {
    border-color: color-mix(in srgb, var(--warn) 32%, transparent);
    background: var(--warn-soft);
    color: var(--warn);
  }
  .tb-pill.warn:hover {
    background: color-mix(in srgb, var(--warn) 22%, transparent);
  }
  .track-bar :global(.tb-import) {
    font-size: 11.5px;
    color: var(--ink-2);
    padding: 0 6px;
    white-space: nowrap;
  }
  .track-bar :global(.tb-trigger) {
    flex-shrink: 0;
    gap: var(--sp-1);
    padding: 0 var(--sp-2);
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .track-bar :global(.tb-trigger[aria-expanded='true']) {
    background: var(--fill);
    color: var(--ink);
  }
  .tb-trigger-label {
    max-width: 72px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tb-lang-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }

  /* 菜单本体（`.tb-menu`）与关闭逻辑都归 `PopoverControl`：
     旧的手写 backdrop（`.tb-backdrop`）已随之删除——那个类只在被替换掉的
     `{#if open}` 块里用过，留下一份只会让下一个人以为还有两条关闭路径。 */
  .tb-menu-inner {
    display: flex;
    flex-direction: column;
  }
  .tb-menu-head {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1) var(--sp-2);
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
    user-select: none;
  }
  .tb-menu-lang {
    font-weight: 600;
    color: var(--ink-2);
  }
  .tb-status {
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .tb-menu-inner button {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
    line-height: 18px;
    text-align: left;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    cursor: pointer;
    white-space: nowrap;
  }
  .tb-menu-inner button:hover:not(:disabled),
  .tb-menu-inner button:focus-visible {
    background: var(--accent);
    color: var(--on-accent);
    outline: none;
  }
  .tb-menu-inner button:disabled {
    color: var(--ink-muted);
    opacity: 0.6;
    cursor: default;
  }
  .tb-menu-inner button.danger {
    color: var(--danger);
  }
  .tb-menu-inner button.danger:hover,
  .tb-menu-inner button.danger:focus-visible {
    color: var(--on-accent);
  }
  .tb-sep {
    height: 1px;
    margin: var(--sp-1) 2px;
    background: var(--line);
  }
</style>
