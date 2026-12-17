<script lang="ts" generics="T">
  import { createVirtualizer } from '@tanstack/svelte-virtual';
  import { untrack, type Snippet } from 'svelte';
  import { get } from 'svelte/store';

  interface Props {
    items: readonly T[];
    estimateSize: (index: number) => number;
    overscan?: number;
    getKey?: (item: T, index: number) => string | number;
    class?: string;
    innerClass?: string;
    gap?: number;
    paddingBottom?: number;
    resetKey?: unknown;
    measure?: boolean;
    onscroll?: (event: Event) => void;
    scrollEl?: HTMLDivElement | null;
    children: Snippet<[item: T, index: number]>;
  }

  let {
    items,
    estimateSize,
    overscan = 8,
    getKey,
    class: className = '',
    innerClass = '',
    gap = 0,
    paddingBottom = 0,
    resetKey,
    measure = true,
    onscroll,
    scrollEl = $bindable<HTMLDivElement | null>(null),
    children,
  }: Props = $props();

  const virtualizer = createVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: items.length,
    getScrollElement: () => scrollEl,
    estimateSize: (index) => estimateSize(index),
    overscan,
    gap,
    getItemKey: getKey ? (index) => getKey(items[index], index) : undefined,
  });

  $effect(() => {
    const count = items.length;
    const el = scrollEl;
    const os = overscan;
    const g = gap;
    const keyFn = getKey;
    const list = items;
    const est = estimateSize;
    untrack(() => {
      get(virtualizer).setOptions({
        count,
        getScrollElement: () => el,
        estimateSize: (index) => est(index),
        overscan: os,
        gap: g,
        getItemKey: keyFn ? (index) => keyFn(list[index], index) : undefined,
      });
    });
  });

  $effect(() => {
    const el = scrollEl;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let prevH = el.clientHeight;
    const ro = new ResizeObserver(() => {
      const nextH = el.clientHeight;
      if (prevH === 0 && nextH > 0) {
        untrack(() => get(virtualizer).measure());
      }
      prevH = nextH;
    });
    ro.observe(el);
    return () => ro.disconnect();
  });

  let prevResetKey: unknown = undefined;
  let hasInitReset = false;
  $effect(() => {
    const next = resetKey;
    if (!hasInitReset) {
      hasInitReset = true;
      prevResetKey = next;
      return;
    }
    if (!Object.is(prevResetKey, next)) {
      prevResetKey = next;
      untrack(() => {
        if (scrollEl) scrollEl.scrollTop = 0;
        get(virtualizer).scrollToOffset(0);
      });
    }
  });

  function measureRow(node: HTMLDivElement) {
    if (!measure) return;
    get(virtualizer).measureElement(node);
  }

  export function scrollToIndex(
    index: number,
    options?:
      | { align?: 'start' | 'center' | 'end' | 'auto'; behavior?: 'auto' | 'smooth' }
      | 'start'
      | 'center'
      | 'end'
      | 'auto',
  ) {
    if (index < 0 || index >= items.length) return;
    const opts = typeof options === 'string' ? { align: options } : options;
    get(virtualizer).scrollToIndex(index, opts);
  }

  export function scrollToOffset(offset: number) {
    if (scrollEl) scrollEl.scrollTop = offset;
    get(virtualizer).scrollToOffset(offset);
  }
</script>

<div class="ui-vlist-scroll {className}" bind:this={scrollEl} {onscroll}>
  <div class="ui-vlist-inner {innerClass}" style:height="{$virtualizer.getTotalSize() + paddingBottom}px">
    {#each $virtualizer.getVirtualItems() as vRow (vRow.key)}
      {#if vRow.index < items.length}
        <div
          class="ui-vlist-item"
          data-index={vRow.index}
          use:measureRow
          style:transform="translateY({vRow.start}px)"
        >
          {@render children(items[vRow.index], vRow.index)}
        </div>
      {/if}
    {/each}
  </div>
</div>

<style>
  .ui-vlist-scroll {
    flex: 1;
    min-height: 0;
    overflow: auto;
    position: relative;
  }
  .ui-vlist-inner {
    position: relative;
    width: 100%;
  }
  .ui-vlist-item {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
  }
</style>
