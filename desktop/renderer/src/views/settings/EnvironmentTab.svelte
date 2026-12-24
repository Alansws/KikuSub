<script lang="ts">
  /**
   * 「环境与诊断」页签：运行环境 + 日志与诊断。
   */
  import Icon from '../../components/Icon.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../components/ui';
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import HardwareMetrics from '../../components/settings/env/HardwareMetrics.svelte';
  import LogPanel from '../../components/settings/env/LogPanel.svelte';
  import { diagnostics, loadDiagnostics, sizeText } from '../../lib/settings/diagnostics.svelte';
  import { checkForUpdate, openReleasePage, updateState } from '../../lib/updateState.svelte';

  const diag = $derived(diagnostics.data);
  const logMeta = $derived(
    diag
      ? `日志 ${sizeText(diag.log_bytes)} · 最近问题 ${diag.recent_problems.length} 条`
      : '',
  );
  let appVersion = $state('');
  $effect(() => {
    void window.kikusub?.info().then((info) => {
      appVersion = info.version;
    }).catch(() => {});
  });
  const updateSublabel = $derived.by(() => {
    if (updateState.checking) return '正在检查 GitHub 最新正式版…';
    if (updateState.status === 'update') {
      return updateState.summary
        ? `发现新版本 v${updateState.latestVersion}：${updateState.summary}`
        : `发现新版本 v${updateState.latestVersion}，可前往 Releases 下载`;
    }
    if (updateState.status === 'latest') return '当前已是最新正式版';
    if (updateState.status === 'error') return '暂时无法连接 GitHub，可稍后再试';
    return '只检查官方正式版，不会自动覆盖本机应用';
  });
</script>

<div class="sections">
  <SettingsSection
    settingId="env-runtime"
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
    settingId="env-logs"
    title="日志与诊断"
    caption="打包日志、环境与工程结构（不含字幕与密钥），便于排障。"
    meta={logMeta}
  >
    <LogPanel />
  </SettingsSection>

  <SettingsSection
    settingId="env-update"
    title="版本与更新"
    caption="新版本通过 GitHub Releases 发布，检查结果仅作温和提醒。"
  >
    <InsetGroup>
      <InsetRow
        label={appVersion ? `当前版本 v${appVersion}` : '当前版本'}
        sublabel={updateSublabel}
      >
        <div class="update-actions">
          {#if updateState.status === 'update'}
            <MacButton variant="primary" size="sm" onclick={() => void openReleasePage()}>
              前往下载
            </MacButton>
          {/if}
          <MacButton
            variant="secondary"
            size="sm"
            disabled={updateState.checking}
            onclick={() => void checkForUpdate(true)}
          >
            {updateState.checking ? '检查中…' : '检查更新'}
          </MacButton>
        </div>
      </InsetRow>
    </InsetGroup>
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
  .update-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
