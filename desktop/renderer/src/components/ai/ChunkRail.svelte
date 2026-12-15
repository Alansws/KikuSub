<script lang="ts">
  /**
   * 分批轨（Chunk Rail）：主工作条下方一条 34px 的轻底色轨道。
   *
   * 只在「分批开着且批数 ≥ 2」时渲染。三件事：
   *  1. 一眼看出「我做到第几批了」——摘要 + 可点胶囊；
   *  2. 点胶囊即切批，切批清空粘贴框但保留每批已解析的草稿；
   *  3. 最右是「每批 N 条」与「不拆批」——两个出口，永不死锁。
   *
   * 重排页的批次会随覆盖平移（第 1 批 218 条合成 165 条后，第 2 批的**当前**
   * 条号会变），所以悬停气泡同时给出原稿区间与当前表区间，消除「条号怎么变了」。
   */
  import { MacButton } from '../ui';

  export interface RailChunk {
    id: string;
    index: number;
    from: number;
    to: number;
    count: number;
    start: number;
    end: number;
    /** 当前表里的条号区间（重排平移之后）；与 from/to 相同可省略。 */
    liveFrom?: number;
    liveTo?: number;
    status: 'todo' | 'copied' | 'draft' | 'applied';
  }

  let {
    chunks,
    active = 1,
    chunkSize = 150,
    disabled = false,
    fmt,
    onSelect,
    onEditSize,
    onDisable,
  }: {
    chunks: RailChunk[];
    /** 1 基批号。 */
    active?: number;
    chunkSize?: number;
    disabled?: boolean;
    fmt: (sec: number) => string;
    onSelect?: (index: number) => void;
    onEditSize?: () => void;
    onDisable?: () => void;
  } = $props();

  const total = $derived(chunks.length);
  const current = $derived(chunks.find((chunk) => chunk.index === active) ?? chunks[0] ?? null);
  const doneCount = $derived(chunks.filter((chunk) => chunk.status === 'applied').length);
  const allDone = $derived(total > 0 && doneCount === total);
  /** 批数 ≤ 6 时写全 `第 1 批 · 218 条`；更多时只留编号，省宽度。 */
  const verbose = $derived(total <= 6);

  function chunkTitle(chunk: RailChunk): string {
    const head = `第 ${chunk.index}/${total} 批 · ${fmt(chunk.start)}–${fmt(chunk.end)} · ${chunk.count} 条`;
    const live =
      chunk.liveFrom !== undefined &&
      chunk.liveTo !== undefined &&
      (chunk.liveFrom !== chunk.from || chunk.liveTo !== chunk.to)
        ? `\n当前表：第 ${chunk.liveFrom}–${chunk.liveTo} 条`
        : '';
    const status =
      chunk.status === 'applied'
        ? '\n已应用（⌘Z 可撤回）'
        : chunk.status === 'draft'
          ? '\n已粘贴，待应用'
          : chunk.status === 'copied'
            ? '\n提示词已复制，等待粘回'
            : '';
    return `${head}${live}${status}`;
  }
</script>

{#if total > 1}
  <div class="chunk-rail" role="tablist" aria-label="分批轨">
    <span class="rail-meta">
      {#if current}
        第 {current.index}/{total} 批 · {fmt(current.start)}–{fmt(current.end)} · {current.count} 条
      {:else}
        分批
      {/if}
      {#if doneCount > 0}
        <em>· 已完成 {doneCount}/{total}</em>
      {/if}
    </span>

    <div class="rail-pills">
      {#each chunks as chunk (chunk.id)}
        <button
          type="button"
          role="tab"
          aria-selected={chunk.index === active}
          class="rail-pill"
          class:active={chunk.index === active}
          class:done={chunk.status === 'applied'}
          class:draft={chunk.status === 'draft'}
          class:copied={chunk.status === 'copied'}
          disabled={disabled}
          onclick={() => onSelect?.(chunk.index)}
          title={chunkTitle(chunk)}
        >
          {#if verbose}
            <span class="pill-no">{chunk.index}</span>
            <span class="pill-count">{chunk.count} 条</span>
          {:else}
            {chunk.index}
          {/if}
          {#if chunk.status === 'applied'}
            <span class="pill-mark">✓</span>
          {:else if chunk.index === active}
            <span class="pill-mark dot">●</span>
          {/if}
        </button>
      {/each}
    </div>

    <span class="rail-spacer"></span>

    {#if allDone}
      <span class="rail-done" title="所有批次都已写入核对台，可逐批 ⌘Z 撤回">
        全部 {total}/{total} 批已应用 · ⌘Z 可逐批撤回
      </span>
    {/if}

    <button
      type="button"
      class="rail-link"
      onclick={() => onEditSize?.()}
      title="改每批条数：已应用的批次原样保留，只重切剩余部分"
    >
      每批 {chunkSize} 条
    </button>
    <MacButton variant="ghost" size="sm" onclick={() => onDisable?.()} title="关掉分批，整段一次做完">
      不拆批
    </MacButton>
  </div>
{/if}

<style>
  .chunk-rail {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 34px;
    padding: 0 var(--sp-4);
    min-width: 0;
    flex-wrap: wrap;
  }

  .rail-meta {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .rail-meta em {
    font-style: normal;
    color: var(--ink-3);
  }

  .rail-pills {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
    min-width: 0;
  }

  .rail-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 7px;
    border: 1px solid var(--line);
    border-radius: var(--rad-pill);
    background: var(--raise);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .rail-pill:hover:not(:disabled) {
    border-color: var(--accent-line);
    color: var(--ink);
  }
  .rail-pill:disabled {
    opacity: 0.55;
    cursor: default;
  }
  .rail-pill.active {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--ink);
  }
  .rail-pill.done {
    border-color: color-mix(in srgb, var(--success) 38%, var(--line));
    color: var(--ink-2);
  }
  .rail-pill.draft {
    border-color: color-mix(in srgb, var(--warn) 45%, var(--line));
    background: var(--warn-soft);
  }
  .rail-pill.copied {
    border-style: dashed;
    border-color: var(--accent-line);
  }

  .pill-no {
    font-weight: 600;
  }
  .pill-count {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .pill-mark {
    font-size: var(--fs-label);
    line-height: 1;
    color: var(--success);
  }
  .pill-mark.dot {
    color: var(--accent);
  }

  .rail-spacer {
    flex: 1 1 auto;
    min-width: var(--sp-2);
  }

  .rail-done {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--success);
    white-space: nowrap;
  }

  .rail-link {
    flex: 0 0 auto;
    border: 0;
    background: none;
    padding: 0 2px;
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    white-space: nowrap;
  }
  .rail-link:hover {
    color: var(--ink);
    text-decoration: underline;
  }
</style>
