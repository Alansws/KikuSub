<script lang="ts">
  /**
   * 「环境与诊断」页签：三张指标卡 + 路径管理（3 条明面 / 8 条折叠）+ 日志诊断（原文默认收起）。
   *
   * 这一页做减法：原来 5 行键值对 + 11 条路径 + 120 行日志平铺，现在首屏只剩
   * 「硬件是否就绪、交付物写在哪、出问题看哪里」三件事。
   */
  import Icon from '../../components/Icon.svelte';
  import { MacButton } from '../../components/ui';
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import HardwareMetrics from '../../components/settings/env/HardwareMetrics.svelte';
  import PathManager from '../../components/settings/env/PathManager.svelte';
  import LogPanel from '../../components/settings/env/LogPanel.svelte';
  import StorageCard from '../../components/settings/env/StorageCard.svelte';
  import { diagnostics, loadDiagnostics, sizeText } from '../../lib/settings/diagnostics.svelte';

  const diag = $derived(diagnostics.data);
  const logMeta = $derived(
    diag
      ? `日志 ${sizeText(diag.log_bytes)} · 最近问题 ${diag.recent_problems.length} 条`
      : '',
  );
</script>

<div class="sections">
  <SettingsSection
    title="运行环境"
    caption="硬件加速与外部依赖；任一项不可用会直接影响导入或转写。"
    meta={diagnostics.loading ? '读取中…' : ''}
  >
    <HardwareMetrics />
    {#if diagnostics.data === null && !diagnostics.loading}
      <div class="env-error">
        <Icon name="warn" size={13} />
        <span>诊断信息读取失败，内核可能还没连上。</span>
        <span class="retry-wrap">
          <MacButton variant="secondary" size="sm" onclick={() => loadDiagnostics()}>重试</MacButton>
        </span>
      </div>
    {/if}
  </SettingsSection>

  <SettingsSection
    settingId="env-paths"
    title="路径管理"
    caption="配置模型、缓存与字幕导出目录；内部缓存路径按需展开查看。"
  >
    <PathManager />
  </SettingsSection>

  <SettingsSection
    title="存储"
    caption="音频缓存、代理与各类派生文件的占用；随时可以清理，不必等到退出。"
  >
    <StorageCard />
  </SettingsSection>

  <SettingsSection
    settingId="env-logs"
    title="日志与诊断"
    caption="打包日志、环境与工程结构（不含字幕与密钥），便于排障。"
    meta={logMeta}
  >
    <LogPanel />
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-6);
  }
  .env-error {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--danger-soft);
    color: var(--danger);
    font-size: var(--fs-label);
  }
  .retry-wrap {
    margin-left: auto;
  }
</style>
