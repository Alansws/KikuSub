<script lang="ts">
  /**
   * 单句「记入风格校准」确认条（核对台 → 风格库，2026-12-11 / Wave 2 重做）。
   *
   * 入口不再依赖 `hasStyleDiff`：只要当前句有原文就能点（`CuePane` 的常驻按钮与
   * 右键菜单都通到这里）。预填分两种情形，见 `openStyleCapture()`：
   *
   * - 有 AI 初译且被改过 → 三列齐备，⌘↵ 一秒收下；
   * - 没有 AI 初译 / 还没改 → `bad = 当前译文`、`good` 留空并自动聚焦，默认勾上
   *   「同时写回当前句译文轨」，一次 ⌘↵ 同时完成「改译文 + 入风格库」。
   *
   * 原文框不再是只读的（用户经常顺手要修错字/标点）；提交前会做近重复提示，
   * 避免同一句沉淀出多个只差一字的变体。
   */
  import { tick, untrack } from 'svelte';
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet, SelectControl } from '../ui';
  import {
    createCaptureProfile,
    saveStyleCapture,
    styleMemory,
  } from '../../lib/styleMemory.svelte';
  import { nearDuplicates } from '../../lib/styleList';

  let goodEl = $state<HTMLTextAreaElement | null>(null);
  let jpEl = $state<HTMLInputElement | null>(null);
  /** 行内新建分组输入框（回车 / 失焦提交；`creating` 防重入）。 */
  let newProfile = $state('');
  let newProfileOpen = $state(false);
  let creating = $state(false);

  async function commitNewProfile(): Promise<void> {
    const name = newProfile.trim();
    if (creating || !name) {
      newProfileOpen = false;
      newProfile = '';
      return;
    }
    creating = true;
    newProfileOpen = false;
    newProfile = '';
    try {
      await createCaptureProfile(name);
    } finally {
      creating = false;
    }
  }

  /** 同原文、不同理想译文的已有样本：按当前弹窗选中的目标分组计算。 */
  const targetExamples = $derived(
    styleMemory.examples.filter(
      (row) => row.profile === (styleMemory.capture.profile || 'default'),
    ),
  );
  const siblings = $derived(
    nearDuplicates(targetExamples, {
      jp: styleMemory.capture.jp,
      good_zh: styleMemory.capture.good_zh,
      id: styleMemory.capture.id,
    }),
  );

  /**
   * 打开时把焦点交给最该填的那一栏。
   *
   * `untrack` 是必须的：这段要读 `good_zh` 判断该聚焦谁，但它是用户正在输入的
   * 那个字段——不做 untrack 的话每敲一个字 effect 都会重跑并把焦点抢回来。
   */
  $effect(() => {
    if (!styleMemory.captureOpen) return;
    untrack(() => {
      const toGood = !styleMemory.capture.good_zh.trim();
      void tick().then(() => {
        if (toGood) goodEl?.focus();
        else jpEl?.focus();
      });
    });
  });

  async function save() {
    await saveStyleCapture();
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (!styleMemory.captureOpen) return;
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      void save();
    }
  }}
/>

<ModalSheet
  bind:open={styleMemory.captureOpen}
  title="记入风格库"
  subtitle="AI 初译 vs 我的终稿 · 下次翻译会按「✓ 理想」对齐"
  width={620}
  onclose={() => (styleMemory.captureOpen = false)}
>
  <div class="caps">
    <div class="target-bar">
      <span class="target-label">收进分组</span>
      <SelectControl
        class="target-select"
        selectClass="capture-profile"
        size="md"
        value={styleMemory.capture.profile || 'default'}
        ariaLabel="收进哪个分组"
        data-sty-capture-profile
        onchange={(e) => (styleMemory.capture.profile = e.currentTarget.value)}
      >
        {#each styleMemory.profiles as profile (profile.id)}
          <option value={profile.id}>{profile.name}</option>
        {/each}
      </SelectControl>
      {#if newProfileOpen}
        <input
          class="target-new"
          data-sty-capture-new-profile
          bind:value={newProfile}
          placeholder="新分组名（回车创建）"
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) {
              e.preventDefault();
              e.stopPropagation();
              void commitNewProfile();
            } else if (e.key === 'Escape') {
              e.preventDefault();
              e.stopPropagation();
              newProfileOpen = false;
              newProfile = '';
            }
          }}
          onblur={() => void commitNewProfile()}
        />
      {:else}
        <button
          type="button"
          class="target-add"
          title="新建一个空分组，本次与后续单句收录直接进它"
          onclick={() => (newProfileOpen = true)}
        >
          + 新建分组
        </button>
      {/if}
    </div>
    <label class="f">
      <span class="lb">
        日语原文
        <span class="lb-hint">可直接修正错字与标点</span>
      </span>
      <input
        bind:this={jpEl}
        class="in jp"
        data-sty-capture-jp
        bind:value={styleMemory.capture.jp}
        autocomplete="off"
        spellcheck="false"
      />
    </label>
    <div class="cols">
      <label class="f">
        <span class="lb">✕ AI 不理想（选填）</span>
        <textarea
          class="in bad"
          data-sty-capture-bad
          rows="2"
          bind:value={styleMemory.capture.bad_zh}
        ></textarea>
      </label>
      <label class="f">
        <span class="lb">✓ 我的理想译文</span>
        <textarea
          bind:this={goodEl}
          class="in good"
          data-sty-capture-good
          rows="2"
          bind:value={styleMemory.capture.good_zh}
        ></textarea>
      </label>
    </div>
    <div class="cols">
      <label class="f">
        <span class="lb">纠偏备注（选填）</span>
        <input
          class="in"
          bind:value={styleMemory.capture.reason}
          placeholder="为什么这么改：直白度 / 用词 / 语序"
        />
      </label>
      <label class="f">
        <span class="lb">词锚（选填，逗号分隔）</span>
        <input class="in" bind:value={styleMemory.capture.terms} placeholder="我慢汁, 立ってる" />
      </label>
    </div>
    <div class="checks">
      <label class="check">
        <CheckBox bind:checked={styleMemory.capture.pinned} ariaLabel="置顶这条样本" />
        置顶为黄金示范（每批固定带入，稳定全片语感）
      </label>
      <label class="check">
        <CheckBox bind:checked={styleMemory.captureWriteBack} ariaLabel="同时写回这句译文" data-sty-capture-writeback />
        同时把「我的理想译文」写回当前句译文轨
      </label>
    </div>
    {#if siblings.length}
      <p class="dup" role="note">
        <Icon name="warn" size={10} />
        这句已收过 {siblings.length} 种别的译法（{siblings[0].good_zh.slice(0, 18)}…
        {siblings.length > 1 ? ' 等' : ''}）· 提交会新增一条并列样本
      </p>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint"><Icon name="sparkle" size={10} /> ⌘↵ 收下</span>
      <div class="acts">
        <MacButton size="sm" variant="ghost" onclick={() => (styleMemory.captureOpen = false)}>
          取消
        </MacButton>
        <MacButton
          size="sm"
          variant="primary"
          data-sty-capture-save
          disabled={!styleMemory.capture.jp.trim() ||
            !styleMemory.capture.good_zh.trim() ||
            styleMemory.saving}
          onclick={() => void save()}
        >
          记入风格库
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .caps {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .target-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .target-label {
    letter-spacing: 0.02em;
  }
  .target-select :global(.capture-profile) {
    height: 26px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .target-add {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 2px var(--sp-1);
    cursor: default;
  }
  .target-add:hover {
    color: var(--ink);
  }
  .target-new {
    width: 160px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--accent-ui);
    background: var(--input-bg);
    box-shadow: 0 0 0 3px var(--accent-soft);
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    outline: none;
  }
  .cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lb {
    display: inline-flex;
    align-items: baseline;
    gap: 6px;
    font-size: var(--fs-label);
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .lb-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    opacity: 0.72;
  }
  /* 输入框走 DESIGN.md §2.1：--input-bg + 1px --well-line + --input-shadow。 */
  .in {
    width: 100%;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    outline: none;
    font: inherit;
    font-size: 12.5px;
    color: var(--ink);
    padding: 6px 9px;
    resize: vertical;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .in:hover {
    background: var(--input-bg-hover);
  }
  .in:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .in.jp {
    font-family: var(--font-cue);
    font-size: 14px;
  }
  .bad {
    color: var(--ink);
  }
  .good {
    color: var(--ink);
  }
  .checks {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .dup {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin: 0;
    font-size: var(--fs-label);
    line-height: 1.5;
    color: var(--warn);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-3);
  }
  .hint {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    gap: var(--sp-2);
  }
</style>
