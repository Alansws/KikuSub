<script lang="ts">
  /**
   * 「引擎与模型」页顶部的本机总览看板（640px InsetGroup 质感）。
   *
   * 2026-12（前端设计规范 §1.1 / P0-3）：
   * - 只读硬件参数一律 `Badge`（无 hover / 无 pointer / 无阴影）；
   * - 「加速状态未知」不再是长得像徽标的可点 `.chip`（用户看不出能点），
   *   拆成 `Badge「加速状态未知」` + 明确 `link` 动作「检测加速」（R4）；
   * - 模型目录去等宽字体（R6），改 `formatDisplayPath`（`~` 缩写 + 中间省略），
   *   完整路径留在 `title`；页底那条游离的 `.eng-footnote` 已删除，
   *   目录的「在访达中显示」「更改」两个入口收到这里的 footer（R5 + R7）；
   * - footer 按钮统一档位：`运行首次配置`(primary) / `重新检测`(secondary) /
   *   跳转类(link)，不再 secondary 与 ghost 并排（R1）。
   */
  import Icon from '../../Icon.svelte';
  import { Badge, InsetGroup, MacButton } from '../../ui';
  import StorageMeter from './StorageMeter.svelte';
  import type { EngineInfo, SettingsPayload } from '../../../lib/api';
  import type { UsageSummary } from '../../../lib/settings/engineMetrics';
  import { formatDisplayPath } from '../../../lib/formatPath';
  import { chipLabel, ffmpegVersion, hardware, memoryText } from '../../../lib/settings/hardware.svelte';
  import { warmupKernel } from '../../../lib/settings/memory.svelte';
  import { deviceChipHint, deviceChipLabel, deviceHeadline, deviceState } from '../../../lib/settings/deviceState';

  let {
    engines,
    usage,
    runtime,
    ffmpeg,
    modelsDir,
    busy = false,
    onSetup,
    onRefresh,
    onRevealModels,
    onChangeDir,
  }: {
    engines: EngineInfo[];
    usage: UsageSummary;
    runtime: SettingsPayload['runtime'] | null;
    ffmpeg: SettingsPayload['ffmpeg'] | null;
    modelsDir: string;
    busy?: boolean;
    onSetup: () => void;
    onRefresh: () => void;
    onRevealModels: () => void;
    onChangeDir: () => void;
  } = $props();

  const installedCount = $derived(engines.filter((engine) => engine.installed).length);
  const enabledCount = $derived(engines.filter((engine) => engine.enabled).length);
  const chip = $derived(chipLabel(hardware.info, runtime?.machine ?? ''));
  const arch = $derived(runtime?.machine ?? '');
  const memory = $derived(memoryText(hardware.info?.totalMemBytes ?? 0));
  // 三态判定在 `lib/settings/deviceState.ts`：`unknown`（未预热 / 旧后端）必须显示
  // 中性文案 + 自愈入口，**不能**说成「无加速」（2026-12-12 现场误判过一次）。
  const devState = $derived(deviceState(runtime?.device));
  const isMps = $derived(devState === 'mps');
  const deviceUnknown = $derived(devState === 'unknown');
  const shortDir = $derived(formatDisplayPath(modelsDir));
  let probing = $state(false);

  async function probeAccel() {
    if (probing) return;
    probing = true;
    try {
      await warmupKernel();
      onRefresh();
    } finally {
      probing = false;
    }
  }
</script>

<InsetGroup>
  <div class="hero-top">
    <div class="hero-id">
      <div class="hero-eyebrow">
        <span class="eyebrow-dot" class:ok={isMps}></span>
        {deviceHeadline(runtime?.device)}
      </div>
      <div class="hero-device">
        <b>{chip}</b>
        <span>{arch}{isMps ? ' · MPS 加速' : ''}</span>
      </div>
      <!-- 只读参数一律 Badge；能点的只有一个明确的 link 动作。 -->
      <div class="hero-chips">
        <Badge tone={deviceUnknown ? 'warn' : isMps ? 'ok' : 'warn'}>
          {deviceChipLabel(runtime?.device)}{deviceUnknown ? '' : ` ${deviceChipHint(runtime?.device)}`}
        </Badge>
        {#if deviceUnknown}
          <MacButton
            variant="link"
            size="sm"
            class="probe-accel"
            disabled={probing}
            onclick={probeAccel}
            title="预热推理内核，拿到精确的加速状态（首次转写也会快一步）"
          >
            {probing ? '检测中…' : '检测加速'}
          </MacButton>
        {/if}
        {#if memory}
          <Badge tone="neutral">{memory} 内存</Badge>
        {/if}
        {#if runtime?.python}
          <Badge tone="neutral">Python {runtime.python}</Badge>
        {/if}
        {#if ffmpeg?.ok}
          <Badge tone="neutral">ffmpeg {ffmpegVersion(ffmpeg.version)}</Badge>
        {:else}
          <Badge tone="warn">ffmpeg 未找到</Badge>
        {/if}
        {#if runtime?.version}
          <Badge tone="neutral">v{runtime.version}</Badge>
        {/if}
      </div>
    </div>

    <div class="hero-stats">
      <div class="stat">
        <span class="stat-k">已就绪</span>
        <span class="stat-v">{installedCount} / {engines.length}</span>
      </div>
      <div class="stat">
        <span class="stat-k">已启用</span>
        <span class="stat-v">{enabledCount} 个</span>
      </div>
    </div>
  </div>

  <div class="hero-meter">
    <StorageMeter {usage} />
  </div>

  <!--
    模型目录一行（R5 内容不出容器 / R7 能跳转就给入口）。
    原来这条信息以等宽完整绝对路径飘在整页最底部（`.eng-footnote`），
    既跑出卡片、又暴露用户名、还写着「可在『环境与诊断』里更改」却不给入口。
    现在收进卡片 footer：sans + `~` 缩写 + 省略号 + 完整路径进 tooltip，
    行尾直接给两个跳转入口。
  -->
  <div class="hero-path">
    <span class="path-k">模型目录</span>
    <span class="path-v" title={modelsDir || '—'}>{shortDir}</span>
    <span class="path-acts">
      <MacButton
        variant="link"
        size="sm"
        onclick={onRevealModels}
        disabled={!modelsDir}
        title="在访达中打开模型目录"
      >
        在访达中显示
      </MacButton>
      <MacButton variant="link" size="sm" onclick={onChangeDir} title="前往「环境与诊断」修改模型目录">
        更改
      </MacButton>
    </span>
  </div>

  <div class="hero-foot">
    <MacButton variant="secondary" size="sm" onclick={onSetup}>
      <Icon name="export" size={11} />运行首次配置
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={onRefresh} disabled={busy}>
      <Icon name="refresh" size={11} />{busy ? '检测中…' : '重新检测'}
    </MacButton>
    <!--
      「打开模型根目录」已删：上面的模型目录行已有「在访达中显示」，同一件事
      给两个入口属于重复（§0.4 内容不重复展示）。
    -->
    <span class="foot-note">本地处理，不上传</span>
  </div>
</InsetGroup>

<style>
  .hero-top {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-4);
  }
  .hero-id {
    min-width: 0;
  }
  .hero-eyebrow {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-label);
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--ink-3);
  }
  .eyebrow-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
  }
  .eyebrow-dot.ok {
    background: var(--success);
  }
  .hero-device {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
    min-width: 0;
    flex-wrap: wrap;
  }
  .hero-device b {
    font-size: var(--fs-display);
    line-height: var(--lh-display);
    font-weight: 650;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .hero-device span {
    font-size: var(--fs-ui);
    color: var(--ink-2);
  }
  .hero-chips {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-top: var(--sp-2);
  }
  .hero-stats {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--sp-3);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .stat {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .stat-k {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .stat-v {
    font-size: var(--fs-ui);
    font-weight: 500;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .hero-meter {
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }
  .hero-path {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    min-width: 0;
    font-size: var(--fs-label);
  }
  .path-k {
    flex: 0 0 auto;
    color: var(--ink-3);
  }
  /* 路径用 sans（R6）：`--font-mono` 白名单不含普通页面的文件夹路径。 */
  .path-v {
    flex: 1 1 auto;
    min-width: 0;
    color: var(--ink-2);
    font-family: var(--font-sans);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .path-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-3);
    flex: 0 0 auto;
  }
  .hero-foot {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }
  .foot-note {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
</style>
