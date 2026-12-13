<script lang="ts">
  /**
   * 导出预设条（2026-12-13 E4）：下拉切换 + 保存为预设 + 删除。
   *
   * 对标 HandBrake 顶部那条「预设：2026.2.2【CQ参数为65效果更好…】」。
   *
   * 三条约束：
   * 1. **切换预设 = 一步历史**：写入全部在 `applyExportPreset()` 的那一次
   *    `editExportUi` 里（见 `lib/exportPresetState.svelte.ts`），⌘Z 一次退回；
   * 2. **出厂预设不可删 / 不可改写**：删除按钮对 `builtin` 直接禁用，保存时
   *    后端也会拒（`ExportPresetError`），界面只是不让人白点；
   * 3. **右栏 348px**：常态只有一行（标签 + 下拉 + 两个按钮），命名行按需展开。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, SelectControl } from '../ui';
  import { api } from '../../lib/api';
  import { exporter, toast } from '../../lib/store.svelte';
  import { applyExportPreset } from '../../lib/exportPresetState.svelte';
  import { configFromUi, presetSummary, presetTitle } from '../../lib/exportPresetConfig';
  import type { ExportPreset } from '../../lib/exportPresetsApi';

  let presets = $state<ExportPreset[]>([]);
  let loadError = $state('');
  let picked = $state('');
  let naming = $state(false);
  let name = $state('');
  let note = $state('');
  let busy = $state(false);
  let error = $state('');

  const current = $derived(presets.find((item) => item.id === picked) ?? null);
  const summary = $derived(presetSummary(current?.config));

  $effect(() => {
    void load();
  });

  async function load() {
    try {
      const data = await api.exportPresets();
      presets = data.presets ?? [];
      loadError = data.load_error || '';
    } catch (err) {
      loadError = (err as Error).message;
    }
  }

  function pick(id: string) {
    picked = id;
    const preset = presets.find((item) => item.id === id);
    if (preset) applyExportPreset(preset);
  }

  function snapshot() {
    return configFromUi({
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
      style: exporter.style as unknown as Record<string, unknown>,
    });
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
        config: snapshot(),
      });
      presets = result.presets;
      picked = result.preset.id;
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
      toast(`已删除导出预设「${current.name}」`);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="preset-row">
  <span class="pb-label">预设</span>
  <SelectControl
    class="preset-select-wrap"
    selectClass="preset-select"
    value={picked}
    title={loadError || '切换导出预设：整套配置一步套用（⌘Z 可整套撤回）'}
    ariaLabel="导出预设"
    onchange={(e) => pick(e.currentTarget.value)}
  >
    <option value="">（自定义）</option>
    {#each presets as preset (preset.id)}
      <option value={preset.id}>{preset.name}</option>
    {/each}
  </SelectControl>
  <MacButton
    variant="ghost"
    size="sm"
    onclick={() => {
      naming = !naming;
      name = current && !current.builtin ? current.name : '';
      note = current?.note ?? '';
      error = '';
    }}
    title={current && !current.builtin ? '保存到当前预设（或另存为新预设）' : '把当前配置保存为预设'}
    ariaExpanded={naming}
  >
    <Icon name="check" size={11} />存为预设
  </MacButton>
  <MacButton
    variant="ghost"
    size="sm"
    icon
    onclick={remove}
    disabled={busy || !current || current.builtin}
    title={current?.builtin ? '出厂预设不可删除（可另存为新预设）' : '删除当前预设'}
    ariaLabel="删除导出预设"
  >
    <Icon name="trash" size={11} />
  </MacButton>
</div>

{#if summary}
  <p class="preset-summary mono" title={presetTitle(current ?? { name: '' })}>{summary}</p>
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
      }}
    />
    <input
      class="preset-input"
      bind:value={note}
      placeholder="备注（可选）"
      aria-label="预设备注"
      onkeydown={(e) => {
        if (e.key === 'Enter') void save(true);
      }}
    />
    <!-- tier-mix-ok: 「更新 / 另存」是主操作（secondary），「取消」是退出动作（ghost） -->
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

<style>
  .preset-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .pb-label {
    flex: 0 0 auto;
    font-size: var(--fs-sm);
    font-weight: 550;
    color: var(--ink-2);
  }
  /* 皮肤由 SelectControl 提供，这里只保宽度区间（预设名长短差异大）。 */
  .preset-row :global(.preset-select) {
    height: 24px;
    min-width: 0;
    max-width: 168px;
  }
  .preset-row :global(.preset-select-wrap) {
    min-width: 0;
    flex: 1 1 auto;
  }
  .preset-summary {
    margin: 2px 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .preset-warn {
    margin: 2px 0 0;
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
    margin-top: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-card);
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
