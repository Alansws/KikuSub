<script lang="ts">
  /**
   * 导出预设卡（2026-12-13 E4 首版 / 2026-12-14 P5 重做）。
   *
   * 对标 HandBrake 顶部那条「预设：2026.2.2【CQ参数为65效果更好…】」。
   *
   * ## 为什么从 `InsetGroup` 里搬出来
   *
   * 旧版塞在「导出成片」卡片的第一行：`InsetGroup` 的 `.ui-group-card` 本身 0 padding，
   * 子项要自带水平内边距与分隔线，而预设条两样都没有——整行紧贴卡片左上边界、和下面
   * 「形式」黏在一起，看起来像漏了样式。现在它是**独立一张 surface 圆角卡**，
   * 与下方 `InsetGroup` 保持 `--sp-3` 组间距。
   *
   * ## 为什么只有两颗按钮
   *
   * 348px 右栏里塞「标签 + 下拉 + 存为预设 + 删除」会让下拉框只剩 140px，内置预设名
   * （`日常分享 · 1080p H.265 硬字幕`）被截断到看不清。现在下拉占满主体宽度，
   * 右侧收敛为「＋ 存为预设」与「⋯ 更多」，重命名 / 删除 / 更新都收进浮层。
   *
   * ## 三条不变的红线
   * 1. **切换预设 = 一步历史**：写入全部在 `applyExportPreset()` 的那一次
   *    `editExportUi` 里（见 `lib/exportPresetState.svelte.ts`），⌘Z 一次退回；
   * 2. **出厂预设不可删 / 不可改写**：浮层里的「删除 / 重命名 / 更新」对 `builtin`
   *    一律禁用，后端也会拒；
   * 3. **删除必须二次确认**，绝不一键误删。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SelectControl } from '../ui';
  import { api } from '../../lib/api';
  import { exporter, toast } from '../../lib/store.svelte';
  import { applyExportPreset } from '../../lib/exportPresetState.svelte';
  import {
    configFromUi,
    matchesPreset,
    presetSummary,
    presetTitle,
    type ExportUiSnapshot,
  } from '../../lib/exportPresetConfig';
  import type { ExportPreset } from '../../lib/exportPresetsApi';

  /** 记住上次选中的预设：切页签 / 重进导出页回来时不该退回「（自定义）」。 */
  const ACTIVE_KEY = 'kikusub.exportPreset.active';

  let presets = $state<ExportPreset[]>([]);
  let loadError = $state('');
  let picked = $state<string>(readActive());
  let naming = $state(false);
  let name = $state('');
  let note = $state('');
  let busy = $state(false);
  let error = $state('');
  let menuOpen = $state(false);
  let confirmDelete = $state(false);

  function readActive(): string {
    try {
      return localStorage.getItem(ACTIVE_KEY) || '';
    } catch {
      return '';
    }
  }

  function rememberActive(id: string) {
    try {
      if (id) localStorage.setItem(ACTIVE_KEY, id);
      else localStorage.removeItem(ACTIVE_KEY);
    } catch {
      /* 隐私模式 / 无 localStorage：只是记不住，不影响功能 */
    }
  }

  const current = $derived(presets.find((item) => item.id === picked) ?? null);
  const summary = $derived(presetSummary(current?.config));
  const snapshot = $derived<ExportUiSnapshot>(uiSnapshot());
  /** 套用预设后又手改了任意参数 → 脏态（下拉框不能再装作「就是这个预设」）。 */
  const dirty = $derived(Boolean(current) && !matchesPreset(snapshot, current?.config));
  const builtinList = $derived(presets.filter((item) => item.builtin));
  const mineList = $derived(presets.filter((item) => !item.builtin));

  $effect(() => {
    void load();
  });

  async function load() {
    try {
      const data = await api.exportPresets();
      presets = data.presets ?? [];
      loadError = data.load_error || '';
      // 记住的 id 可能已被删除：退到「（自定义）」而不是留一个空选中项。
      if (picked && !presets.some((item) => item.id === picked)) {
        picked = '';
        rememberActive('');
      }
    } catch (err) {
      loadError = (err as Error).message;
    }
  }

  function uiSnapshot(): ExportUiSnapshot {
    return {
      mode: exporter.mode,
      track: exporter.track,
      lang: exporter.lang,
      resolution: exporter.resolution,
      preset: exporter.preset,
      rateControl: exporter.rateControl,
      quality: exporter.quality,
      bitrateKbps: exporter.bitrateKbps,
      engine: exporter.engine,
      aspect: exporter.aspect,
      fitMode: exporter.fitMode,
      codec: exporter.codec,
      colorSpace: exporter.colorSpace,
      performance: exporter.performance,
      exportSrt: exporter.exportSrt,
      writeChapters: exporter.writeChapters,
      splitByChapter: exporter.splitByChapter,
      container: exporter.container,
      audioTrack: exporter.audioTrack,
      audioCodec: exporter.audioCodec,
      fpsMode: exporter.fpsMode,
      cfr: exporter.cfr,
      style: exporter.style as unknown as Record<string, unknown>,
    };
  }

  function pick(id: string) {
    picked = id;
    rememberActive(id);
    confirmDelete = false;
    const preset = presets.find((item) => item.id === id);
    if (preset) applyExportPreset(preset);
  }

  /** 脏态下的「还原」：把该预设的配置整包再套一次（同样只压一条历史）。 */
  function restore() {
    if (!current) return;
    applyExportPreset(current);
    toast(`已还原到预设「${current.name}」`);
  }

  function openNaming(asNew: boolean) {
    menuOpen = false;
    confirmDelete = false;
    naming = true;
    error = '';
    if (asNew) {
      name = current ? `${current.name} 副本` : '';
      note = '';
    } else {
      name = current?.name ?? '';
      note = current?.note ?? '';
    }
  }

  async function save(asNew: boolean) {
    const target = asNew ? '' : current?.id ?? '';
    const label = name.trim() || (target ? current?.name ?? '' : '');
    if (!label) {
      error = '请填写预设名称';
      return;
    }
    busy = true;
    error = '';
    try {
      const result = await api.saveExportPreset({
        id: target,
        name: label,
        note: note.trim() || current?.note || '',
        config: configFromUi(snapshot),
      });
      presets = result.presets;
      picked = result.preset.id;
      rememberActive(picked);
      naming = false;
      name = '';
      note = '';
      toast(`已保存导出预设「${result.preset.name}」`);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (!current || current.builtin) return;
    busy = true;
    try {
      const result = await api.deleteExportPreset(current.id);
      presets = result.presets;
      picked = '';
      rememberActive('');
      confirmDelete = false;
      menuOpen = false;
      toast(`已删除导出预设「${current.name}」`);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="preset-card">
  <div class="preset-main">
    <span class="preset-label">预设</span>
    <div class="preset-field">
      <SelectControl
        class="preset-select-wrap"
        selectClass="preset-select"
        value={picked}
        title={loadError || '切换导出预设：整套配置一步套用（⌘Z 可整套撤回）'}
        ariaLabel="导出预设"
        onchange={(e) => pick(e.currentTarget.value)}
      >
        <option value="">（自定义）</option>
        {#if mineList.length}
          <optgroup label="我的预设">
            {#each mineList as preset (preset.id)}
              <option value={preset.id}>{preset.name}</option>
            {/each}
          </optgroup>
        {/if}
        {#if builtinList.length}
          <optgroup label="内置预设">
            {#each builtinList as preset (preset.id)}
              <option value={preset.id}>{preset.name}</option>
            {/each}
          </optgroup>
        {/if}
      </SelectControl>
      {#if dirty}
        <span class="dirty-dot" title="当前配置已在预设基础上被修改" aria-label="已修改"></span>
      {/if}
    </div>

    <button
      type="button"
      class="preset-act icon-only"
      onclick={() => openNaming(!current || current.builtin)}
      title={current && !current.builtin ? '把当前配置保存到该预设' : '把当前配置存为新预设'}
      aria-label="存为预设"
      aria-expanded={naming}
    >
      <Icon name="plus" size={12} />
    </button>

    <PopoverControl bind:open={menuOpen} align="right" width={196} variant="menu" ariaLabel="预设更多操作">
      {#snippet trigger({ toggle })}
        <button
          type="button"
          class="preset-act icon-only"
          aria-label="预设更多操作"
          aria-expanded={menuOpen}
          title="更多预设操作"
          onclick={toggle}
        >
          <Icon name="more" size={13} />
        </button>
      {/snippet}
      {#snippet children({ close })}
        <div class="preset-menu">
          <button
            type="button"
            class="menu-item"
            disabled={!current || Boolean(current.builtin) || busy}
            title={current?.builtin ? '出厂预设不可原地改写' : '把当前配置写回该预设，或修改名称与备注'}
            onclick={() => {
              close();
              openNaming(false);
            }}
          >
            更新或编辑「{current?.name ?? '当前预设'}」
          </button>
          <button
            type="button"
            class="menu-item"
            onclick={() => {
              close();
              openNaming(true);
            }}
          >
            另存为新预设
          </button>
          <div class="menu-sep"></div>
          <button
            type="button"
            class="menu-item danger"
            disabled={!current || Boolean(current.builtin) || busy}
            title={current?.builtin ? '出厂预设不可删除' : '删除当前预设'}
            onclick={() => {
              close();
              confirmDelete = true;
            }}
          >
            删除当前预设
          </button>
        </div>
      {/snippet}
    </PopoverControl>
  </div>

  {#if summary || dirty}
    <div class="preset-sub">
      {#if summary}
        <span class="preset-summary mono" title={presetTitle(current ?? { name: '' })}>{summary}</span>
      {/if}
      {#if dirty}
        <button type="button" class="restore" onclick={restore} title="把预设的原始配置套回来">
          还原
        </button>
      {/if}
    </div>
  {/if}

  {#if confirmDelete && current}
    <div class="preset-confirm" role="alert">
      <span>删除预设「{current.name}」？</span>
      <button type="button" class="danger" onclick={() => void remove()} disabled={busy}>删除</button>
      <button type="button" onclick={() => (confirmDelete = false)}>取消</button>
    </div>
  {/if}

  {#if loadError}
    <p class="preset-warn" title={loadError}>预设读取异常：{loadError}</p>
  {/if}

  {#if naming}
    <div class="preset-form">
      <input
        class="preset-input"
        bind:value={name}
        placeholder="预设名称（如：B站 1080p H.265 硬字幕）"
        aria-label="预设名称"
        onkeydown={(e) => {
          if (e.key === 'Enter') void save(true);
          else if (e.key === 'Escape') naming = false;
        }}
      />
      <input
        class="preset-input"
        bind:value={note}
        placeholder="备注（可选）"
        aria-label="预设备注"
        onkeydown={(e) => {
          if (e.key === 'Enter') void save(true);
          else if (e.key === 'Escape') naming = false;
        }}
      />
      <!-- tier-mix-ok: 「保存」是主操作（secondary），「取消」是退出动作（ghost） -->
      <div class="preset-actions">
        {#if current && !current.builtin}
          <MacButton variant="secondary" size="sm" onclick={() => void save(false)} disabled={busy}>
            更新当前
          </MacButton>
        {/if}
        <MacButton variant="secondary" size="sm" onclick={() => void save(true)} disabled={busy}>
          另存为新预设
        </MacButton>
        <MacButton variant="ghost" size="sm" onclick={() => (naming = false)}>取消</MacButton>
      </div>
      {#if error}<p class="preset-warn">{error}</p>{/if}
    </div>
  {/if}
</div>

<style>
  /* 独立一张 surface 卡：不再是 InsetGroup 里贴边的裸行。 */
  .preset-card {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .preset-main {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .preset-label {
    flex: 0 0 auto;
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink-3);
    white-space: nowrap;
  }
  .preset-field {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 1 1 auto;
    min-width: 0;
  }
  /* 皮肤由 SelectControl 提供；这里**不再限制 168px**——348px 右栏下要能完整
     显示「日常分享 · 1080p H.265 硬字幕」这类内置预设名。 */
  .preset-field :global(.preset-select) {
    height: 24px;
    min-width: 0;
    width: 100%;
  }
  .preset-field :global(.preset-select-wrap) {
    min-width: 0;
    flex: 1 1 auto;
  }
  .dirty-dot {
    flex: 0 0 auto;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
  }
  .preset-act {
    appearance: none;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 24px;
    padding: 0 7px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
    white-space: nowrap;
    transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
  }
  .preset-act:hover:not(:disabled) {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
    color: var(--ink);
  }
  .preset-act.icon-only {
    padding: 0 5px;
    font-size: 13px;
    line-height: 1;
  }
  .preset-sub {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .preset-summary {
    flex: 1 1 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .restore {
    appearance: none;
    flex: 0 0 auto;
    border: 0;
    background: transparent;
    padding: 0 2px;
    color: var(--accent);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .restore:hover {
    text-decoration: underline;
  }
  .preset-confirm {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 5px 7px;
    border-radius: var(--rad-control);
    background: color-mix(in srgb, var(--warn) 12%, transparent);
    font-size: var(--fs-label);
    color: var(--ink);
  }
  .preset-confirm span {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .preset-confirm button {
    appearance: none;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    padding: 1px 7px;
    cursor: pointer;
  }
  .preset-confirm button.danger {
    border-color: color-mix(in srgb, var(--warn) 55%, transparent);
    color: var(--warn);
  }
  .preset-menu {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    text-align: left;
    padding: var(--sp-1) var(--sp-2);
    border-radius: 5px;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .menu-item:hover:not(:disabled) {
    background: var(--well);
  }
  .menu-item:disabled {
    color: var(--ink-3);
    cursor: default;
  }
  .menu-item.danger:not(:disabled) {
    color: var(--warn);
  }
  .menu-sep {
    height: 1px;
    margin: 3px var(--sp-1);
    background: var(--line);
  }
  .preset-warn {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--warn);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .preset-form {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .preset-input {
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    min-width: 0;
  }
  .preset-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
</style>
