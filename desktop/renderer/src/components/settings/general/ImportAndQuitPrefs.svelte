<script lang="ts">
  import {
    InsetGroup,
    InsetRow,
    SegmentedControl,
    ToggleSwitch,
    type SegmentOption,
  } from '../../ui';
  import { api } from '../../../lib/api';
  import { toast } from '../../../lib/store.svelte';
  import type { MediaImportMode } from '../../../lib/mediaImportApi';
  import type {
    FragmentCleanupRule,
    ProxyCleanupRule,
    QuitCleanupConfig,
    QuitCleanupMode,
  } from '../../../global';

  const DEFAULT_QUIT_CONFIG: QuitCleanupConfig = {
    mode: 'ask',
    fragments: 'superseded',
    proxies: 'non-current',
    skipPromptWhenNothingToClean: true,
  };

  let quitConfig = $state<QuitCleanupConfig>({ ...DEFAULT_QUIT_CONFIG });
  let importMode = $state<MediaImportMode>('leave');

  const importModeOptions: SegmentOption[] = [
    { value: 'leave', label: '保留在原位', title: '不复制原片，零额外磁盘占用（默认）' },
    { value: 'copy', label: '拷贝到资源库', title: '导入时复制到受管媒体库，删原片不影响工程' },
    { value: 'ask', label: '每次询问', title: '导入文件时弹窗选择保留或拷贝' },
  ];

  const quitModeOptions: SegmentOption[] = [
    { value: 'ask', label: '每次询问', title: '退出时弹面板确认（默认）' },
    { value: 'auto', label: '自动清理', title: '退出时按规则静默清理' },
    { value: 'never', label: '不清理', title: '退出时不删任何临时文件' },
  ];

  const fragmentRuleOptions: SegmentOption[] = [
    { value: 'superseded', label: '仅已覆盖', title: '仅清理已有工程快照的片段字幕' },
    { value: 'all', label: '全部清理', title: '清理全部区间转写片段字幕' },
    { value: 'keep', label: '保留', title: '保留全部片段字幕' },
  ];

  const proxyRuleOptions: SegmentOption[] = [
    { value: 'non-current', label: '仅历史片', title: '保留当前影片代理，清理其它影片代理' },
    { value: 'all', label: '全部清理', title: '清理全部视频代理' },
    { value: 'keep', label: '保留', title: '保留全部视频代理' },
  ];

  async function loadPolicy() {
    try {
      quitConfig = (await window.kikusub.getQuitConfig?.()) ?? { ...DEFAULT_QUIT_CONFIG };
    } catch {
      quitConfig = { ...DEFAULT_QUIT_CONFIG };
    }
    try {
      const s = await api.getSettings();
      importMode = s.settings.media_import_mode ?? 'leave';
    } catch {
      importMode = 'leave';
    }
  }

  async function changeImportMode(next: string) {
    const value = next as MediaImportMode;
    try {
      const s = await api.patchSettings({ media_import_mode: value });
      importMode = s.settings.media_import_mode ?? value;
    } catch (err) {
      toast(`保存导入策略失败：${(err as Error).message}`, 'error');
    }
  }

  async function saveQuitConfig(patch: Partial<QuitCleanupConfig>) {
    const next: QuitCleanupConfig = { ...quitConfig, ...patch };
    try {
      quitConfig = (await window.kikusub.setQuitConfig?.(next)) ?? next;
    } catch (err) {
      toast(`保存退出清理策略失败：${(err as Error).message}`, 'error');
    }
  }

  $effect(() => {
    void loadPolicy();
  });
</script>

<div class="iq-groups">
  <InsetGroup>
    <InsetRow
      settingId="general-import"
      label="导入媒体策略"
      sublabel="决定新导入音视频是原地引用还是拷贝进受管资源库"
    >
      <SegmentedControl
        value={importMode}
        options={importModeOptions}
        size="sm"
        ariaLabel="导入媒体策略"
        onchange={(value) => void changeImportMode(value)}
      />
    </InsetRow>
  </InsetGroup>

  <InsetGroup
    description="退出弹窗勾选「以后按本次规则自动处理」会更新下列规则，可随时改回「每次询问」。"
  >
    <InsetRow settingId="general-quit" label="退出行为">
      <SegmentedControl
        value={quitConfig.mode}
        options={quitModeOptions}
        size="sm"
        ariaLabel="退出行为"
        onchange={(value) => void saveQuitConfig({ mode: value as QuitCleanupMode })}
      />
    </InsetRow>

    {#if quitConfig.mode !== 'never'}
      <InsetRow label="片段字幕" sublabel="已覆盖默认清理，无工程快照保留">
        <SegmentedControl
          value={quitConfig.fragments}
          options={fragmentRuleOptions}
          size="sm"
          ariaLabel="片段字幕清理规则"
          onchange={(value) => void saveQuitConfig({ fragments: value as FragmentCleanupRule })}
        />
      </InsetRow>
      <InsetRow label="视频代理" sublabel="当前打开影片代理默认保留">
        <SegmentedControl
          value={quitConfig.proxies}
          options={proxyRuleOptions}
          size="sm"
          ariaLabel="视频代理清理规则"
          onchange={(value) => void saveQuitConfig({ proxies: value as ProxyCleanupRule })}
        />
      </InsetRow>
    {/if}

    {#if quitConfig.mode === 'ask'}
      <InsetRow label="无建议清理项时直接退出">
        <ToggleSwitch
          size="sm"
          checked={quitConfig.skipPromptWhenNothingToClean}
          ariaLabel="无建议清理项时直接退出"
          onclick={() =>
            void saveQuitConfig({
              skipPromptWhenNothingToClean: !quitConfig.skipPromptWhenNothingToClean,
            })}
        />
      </InsetRow>
    {/if}
  </InsetGroup>
</div>

<style>
  .iq-groups {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
</style>
