<script lang="ts">
  /**
   * 全片收官「批量收割」抽屉（2026-12-11，2026-12-14 / T3 重做）。
   *
   * 列出当前影片**全部**「AI 初译 vs 我精修后」的差异句（不再只给前 60 条），
   * 默认全选；顶部可以选目标分组、也可以直接新建一个空分组（这部片单独的语感）；
   * 「批量入库」是**一次请求**（一步撤销），同时把本片「初译通过率」写进
   * film_metrics——那是复利曲线的一手数据。
   *
   * 闭环的另外半截：抽屉里还能「复制已选」把三列文本发给外部 AI 精选，
   * 挑好的结果用「粘贴导入」原样贴回来（格式严格互逆）。
   *
   * 候选来自 `GET /api/style-memory/candidates?profile=…&max_items=0`
   * （服务端只给真的改了译法的句子：仅改标点 / 已入库 / 未译的都不会出现）。
   */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet, SelectControl } from '../ui';
  import {
    closeStyleHarvest,
    copyHarvestCuratePrompt,
    createHarvestProfile,
    importHarvestCurated,
    saveStyleHarvest,
    selectAllHarvest,
    setHarvestProfile,
    styleMemory,
    toggleHarvestIndex,
  } from '../../lib/styleMemory.svelte';
  import { parseCuratedReply } from '../../lib/styleList';

  const passPercent = $derived(Math.round(styleMemory.harvestPass.pass_rate * 100));
  const selected = $derived(styleMemory.harvestSelected.length);
  const total = $derived(styleMemory.harvestCandidates.length);
  const allSelected = $derived(total > 0 && selected === total);
  const targetProfileName = $derived(
    styleMemory.profiles.find((row) => row.id === styleMemory.harvestProfile)?.name ?? '通用默认',
  );
  /** 新建分组输入框（回车 / 失焦提交；用 `saving` 防重入，与风格库页同一条经验）。 */
  let newProfile = $state('');
  let newProfileOpen = $state(false);
  let creating = $state(false);
  /** 同窗粘贴外部 AI 精选结果视图。 */
  let pasteOpen = $state(false);
  let pasteRaw = $state('');
  const parsedCurated = $derived(
    pasteOpen ? parseCuratedReply(pasteRaw, styleMemory.harvestMediaName) : [],
  );

  function handleClose(): void {
    pasteOpen = false;
    pasteRaw = '';
    closeStyleHarvest();
  }

  async function submitCurated(): Promise<void> {
    const imported = await importHarvestCurated(pasteRaw);
    if (imported > 0) {
      pasteRaw = '';
      pasteOpen = false;
    }
  }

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
      await createHarvestProfile(name);
    } finally {
      creating = false;
    }
  }
</script>

<ModalSheet
  bind:open={styleMemory.harvestOpen}
  title="从本片收割差异"
  subtitle={pasteOpen ? '粘贴外部 AI 精选后的样本，预览后一键入库' : '发给外部 AI 精选精华，或直接勾选入库'}
  width={780}
  onclose={handleClose}
>
  <div class="harvest" class:is-empty={!pasteOpen && !total && !styleMemory.harvestLoading}>
    <div class="target-bar">
      <span class="target-label">收进分组</span>
      <SelectControl
        class="target-select"
        selectClass="harvest-profile"
        size="md"
        value={styleMemory.harvestProfile}
        ariaLabel="收割到哪个分组"
        data-sty-harvest-profile
        onchange={(e) => void setHarvestProfile(e.currentTarget.value)}
      >
        {#each styleMemory.profiles as profile (profile.id)}
          <option value={profile.id}>{profile.name}</option>
        {/each}
      </SelectControl>
      {#if newProfileOpen}
        <input
          class="target-new"
          bind:value={newProfile}
          placeholder="新分组名（回车创建）"
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) {
              e.preventDefault();
              void commitNewProfile();
            } else if (e.key === 'Escape') {
              e.preventDefault();
              newProfileOpen = false;
              newProfile = '';
            }
          }}
          onblur={() => void commitNewProfile()}
        />
      {:else}
        <button type="button" class="target-add" title="新建一个空分组，收割直接收进它" onclick={() => (newProfileOpen = true)}>
          + 新建分组
        </button>
      {/if}
      <span class="target-spacer"></span>
      {#if total && !pasteOpen}
        <button
          type="button"
          class="select-all"
          data-sty-harvest-all
          onclick={() => selectAllHarvest(!allSelected)}
        >
          {allSelected ? '取消全选' : `全选（${total} 条）`}
        </button>
      {/if}
    </div>

    {#if pasteOpen}
      <div class="paste-pane">
        <textarea
          class="paste-box"
          bind:value={pasteRaw}
          data-sty-harvest-paste
          placeholder="将外部 AI 返回的精华样本粘贴到这里"
        ></textarea>
        <p class="paste-summary" data-sty-harvest-paste-summary>
          {#if parsedCurated.length > 0}
            已识别 <b>{parsedCurated.length}</b> 条精华样本，将归入分组「{targetProfileName}」
          {:else if pasteRaw.trim()}
            暂未识别到有效样本，请确认每行格式为「原文；AI 初译；理想译文」
          {:else}
            支持直接粘贴外部 AI 的整段回复，会自动剥离序号、表头与代码块
          {/if}
        </p>
        {#if parsedCurated.length > 0}
          <div class="paste-preview">
            {#each parsedCurated.slice(0, 5) as row, idx (idx)}
              <div class="paste-item">
                <span class="jp">{row.jp}</span>
                <span class="pair">
                  {#if row.bad_zh}
                    <span class="bad">✕ {row.bad_zh}</span>
                  {/if}
                  <span class="good">✓ {row.good_zh}</span>
                </span>
              </div>
            {/each}
            {#if parsedCurated.length > 5}
              <p class="paste-more">其余 {parsedCurated.length - 5} 条将在导入时一并入库</p>
            {/if}
          </div>
        {/if}
      </div>
    {:else}
      <div class="pass-bar">
        <span class="pass-title">本片初译通过率</span>
        <span class="pass-num">{passPercent}%</span>
        <span class="pass-detail">
          {styleMemory.harvestPass.accepted} / {styleMemory.harvestPass.with_ai} 条原样通过 ·
          你改了 {styleMemory.harvestPass.edited} 条
        </span>
      </div>

      {#if styleMemory.harvestLoading}
        <div class="sty-empty">正在对比 AI 初译与精修稿…</div>
      {:else if !styleMemory.harvestCandidates.length}
        <div class="sty-empty">
          本片没有可收割的差异：先应用一版 AI 译文，再在核对台逐句精修；改过的地方会出现在这里。
        </div>
      {:else}
        <div class="list">
          {#each styleMemory.harvestCandidates as row (row.index)}
            <label class="item" class:on={styleMemory.harvestSelected.includes(row.index)}>
              <CheckBox
                checked={styleMemory.harvestSelected.includes(row.index)}
                ariaLabel={`选择第 ${row.index + 1} 条差异`}
                onclick={() => toggleHarvestIndex(row.index)}
              />
              <span class="lines">
                <span class="jp">{row.jp}</span>
                <span class="pair">
                  <span class="bad">✕ {row.bad_zh}</span>
                  <span class="good">✓ {row.good_zh}</span>
                </span>
              </span>
            </label>
          {/each}
        </div>
      {/if}
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      {#if pasteOpen}
        <span class="hint">
          <Icon name="sparkle" size={10} />
          {#if styleMemory.harvestMediaName}
            自动附带出处「{styleMemory.harvestMediaName}」
          {:else}
            自动去重后归入「{targetProfileName}」
          {/if}
        </span>
        <div class="acts">
          <MacButton
            size="sm"
            variant="ghost"
            data-sty-harvest-paste-toggle
            onclick={() => (pasteOpen = false)}
          >
            返回候选列表
          </MacButton>
          <MacButton
            size="sm"
            variant="primary"
            data-sty-harvest-import-curated
            disabled={!parsedCurated.length || styleMemory.saving}
            onclick={() => void submitCurated()}
          >
            导入精选（{parsedCurated.length}）
          </MacButton>
        </div>
      {:else if total}
        <span class="hint">
          <Icon name="sparkle" size={10} />
          已选 {selected} / {total} 条
        </span>
        <div class="acts">
          <MacButton
            size="sm"
            variant="secondary"
            data-sty-harvest-copy
            disabled={!selected}
            title="附带当前分组已有参考样本，复制给外部 AI 精选精华"
            onclick={() => void copyHarvestCuratePrompt()}
          >
            复制给外部 AI 精选
          </MacButton>
          <MacButton
            size="sm"
            variant="ghost"
            data-sty-harvest-paste-toggle
            onclick={() => (pasteOpen = true)}
          >
            粘贴 AI 精选结果
          </MacButton>
          <MacButton
            size="sm"
            variant="primary"
            disabled={!selected || styleMemory.saving}
            onclick={() => void saveStyleHarvest()}
          >
            直接入库（{selected}）
          </MacButton>
        </div>
      {:else}
        <span class="hint"></span>
        <div class="acts">
          <MacButton size="sm" variant="secondary" onclick={handleClose}>关闭</MacButton>
        </div>
      {/if}
    </div>
  {/snippet}
</ModalSheet>

<style>
  .harvest {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    min-height: 320px;
    max-height: 56vh;
  }
  /* 空态高度随内容自适应收缩，不再留一大片白框。 */
  .harvest.is-empty {
    min-height: 0;
  }
  .harvest.is-empty .list {
    flex: 0 0 auto;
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
  .target-select :global(.harvest-profile) {
    height: 26px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .target-add,
  .select-all {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 2px var(--sp-1);
    cursor: default;
  }
  .target-add:hover,
  .select-all:hover {
    color: var(--ink);
  }
  .target-spacer {
    flex: 1 1 auto;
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
  .pass-bar {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    padding: var(--sp-2) 10px;
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .pass-title {
    font-size: 11px;
    letter-spacing: 0.02em;
  }
  .pass-num {
    font-family: var(--font-mono);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
  }
  .pass-detail {
    font-size: var(--fs-label);
    opacity: 0.82;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .item {
    display: flex;
    gap: var(--sp-2);
    align-items: flex-start;
    padding: 7px var(--sp-2);
    border-radius: 7px;
    cursor: default;
    border: 0.5px solid transparent;
  }
  .item:hover {
    background: var(--fill);
  }
  .item.on {
    border-color: var(--line-2);
    background: var(--well);
  }
  .item input {
    margin-top: 3px;
  }
  .lines {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
    color: var(--ink);
  }
  .pair {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1) 10px;
    font-size: 11.5px;
  }
  .bad {
    color: var(--danger);
    text-decoration: line-through;
    text-decoration-thickness: 1px;
    opacity: 0.82;
  }
  .good {
    color: var(--ink-2);
  }
  .sty-empty {
    margin: 28px var(--sp-3);
    text-align: center;
    font-size: 12px;
    line-height: 1.7;
    color: var(--ink-3);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    width: 100%;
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
  .paste-pane {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .paste-box {
    width: 100%;
    height: 150px;
    resize: vertical;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    line-height: 1.55;
    color: var(--ink);
    outline: none;
  }
  .paste-box:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .paste-summary {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .paste-summary b {
    color: var(--accent-text);
    font-weight: 600;
  }
  .paste-preview {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
  }
  .paste-item {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1) 0;
    border-bottom: 0.5px solid var(--line-2);
  }
  .paste-item:last-child {
    border-bottom: 0;
  }
  .paste-more {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-xs);
    color: var(--ink-3);
  }
</style>
