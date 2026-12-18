<script lang="ts">
  /**
   * 路径管理：3 条可改（InsetGroup）+ 8 条内部路径默认折叠（.paths-more）。
   */
  import Icon from '../../Icon.svelte';
  import { Badge, InsetGroup, InsetRow, MacButton, PathDisplay } from '../../ui';
  import { settings } from '../../../lib/store.svelte';
  import { diagnostics } from '../../../lib/settings/diagnostics.svelte';
  import {
    EDITABLE_PATHS,
    INTERNAL_PATHS,
    pathBadge,
    pathValue,
    videoExportDisplay,
    videoFollowsExport,
    type PathKey,
  } from '../../../lib/settings/pathGroups';
  import {
    changeExportDir,
    changeModelsDir,
    changeVideoExportDir,
    openPath,
    pathState,
    resetExportDir,
    resetVideoExportDir,
    reveal,
  } from '../../../lib/settings/paths.svelte';

  const paths = $derived(settings.data?.paths ?? diagnostics.data?.paths ?? null);
  const saved = $derived(settings.data?.settings ?? null);

  const editableValues = $derived<Record<string, string>>({
    export_dir: pathValue(paths, 'export_dir'),
    video_export_dir: videoExportDisplay(saved?.video_export_dir ?? '', pathValue(paths, 'video_export_dir')),
    models_dir: pathValue(paths, 'models_dir'),
  });

  function badgeOf(key: PathKey): string {
    if (key === 'export_dir' || key === 'video_export_dir') return pathBadge(saved, key);
    return '';
  }

  function isCustom(key: PathKey): boolean {
    if (key === 'export_dir') return pathBadge(saved, 'export_dir') === '自定义';
    if (key === 'video_export_dir') return pathBadge(saved, 'video_export_dir') === '自定义';
    return false;
  }

  function onChange(key: PathKey) {
    if (key === 'export_dir') void changeExportDir();
    else if (key === 'video_export_dir') void changeVideoExportDir();
    else if (key === 'models_dir') void changeModelsDir();
  }

  function onReset(key: PathKey) {
    if (key === 'export_dir') void resetExportDir();
    else if (key === 'video_export_dir') void resetVideoExportDir();
  }

  function openRow(key: PathKey) {
    if (key === 'video_export_dir') {
      const follow = videoFollowsExport(saved?.video_export_dir);
      openPath(follow ? pathValue(paths, 'export_dir') : pathValue(paths, 'video_export_dir'));
      return;
    }
    openPath(pathValue(paths, key));
  }

  function openInternal(key: PathKey) {
    const value = pathValue(paths, key);
    if (key === 'presets_path' || key === 'settings_path') reveal(value);
    else openPath(value);
  }

  const busy = $derived(pathState.changingExport || pathState.changingModels);
</script>

<InsetGroup>
  {#each EDITABLE_PATHS as row (row.key)}
    <InsetRow label={row.label} sublabel={row.hint}>
      {#if badgeOf(row.key)}
        <Badge tone="neutral">{badgeOf(row.key)}</Badge>
      {/if}
      <MacButton variant="secondary" size="sm" onclick={() => onChange(row.key)} disabled={busy}>
        {busy ? '处理中…' : '更改'}
      </MacButton>
      {#if isCustom(row.key)}
        <MacButton variant="secondary" size="sm" onclick={() => onReset(row.key)} disabled={busy}>
          恢复默认
        </MacButton>
      {/if}
      {#snippet below()}
        {#if row.key === 'video_export_dir' && videoFollowsExport(saved?.video_export_dir)}
          <PathDisplay path="" placeholder="跟随导出文件夹" variant="well" onOpen={() => openRow(row.key)} />
        {:else}
          <PathDisplay
            path={editableValues[row.key]}
            variant="well"
            copyable
            onOpen={editableValues[row.key] ? () => openRow(row.key) : undefined}
          />
        {/if}
      {/snippet}
    </InsetRow>
  {/each}
</InsetGroup>

<details class="paths-more">
  <summary>
    <span class="more-chev"><Icon name="chevron-down" size={11} /></span>
    <span>其余 {INTERNAL_PATHS.length} 个内部路径</span>
  </summary>
  <div class="more-body">
    <InsetGroup>
      {#each INTERNAL_PATHS as row (row.key)}
        <InsetRow label={row.label} compact>
          <PathDisplay
            path={pathValue(paths, row.key)}
            kind={row.key === 'presets_path' || row.key === 'settings_path' ? 'file' : 'dir'}
            variant="inline"
            mono
            copyable
            onOpen={pathValue(paths, row.key) ? () => openInternal(row.key) : undefined}
            openLabel={row.key === 'presets_path' || row.key === 'settings_path' ? '在访达中显示' : '打开'}
          />
        </InsetRow>
      {/each}
    </InsetGroup>
  </div>
</details>

<style>
  .paths-more {
    margin-top: var(--sp-1);
  }
  .paths-more > summary {
    list-style: none;
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--ctl-h);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    font-size: 12px;
    color: var(--ink-2);
  }
  .paths-more > summary::-webkit-details-marker {
    display: none;
  }
  .paths-more > summary:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .more-chev {
    display: grid;
    place-items: center;
    transition: transform var(--dur) var(--ease);
  }
  .paths-more[open] .more-chev {
    transform: rotate(180deg);
  }
  .more-body {
    margin-top: 6px;
  }
</style>
