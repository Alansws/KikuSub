<script lang="ts">
  /**
   * Dock 双胶囊进度 + 防休眠 + 完成通知的**唯一接线点**（2026-12-13 E2/E3）。
   *
   * 为什么是独立组件而不是塞进 `StatusBar`：它不渲染任何东西，只订阅
   * `exporter` / `app.job` 并把「已画好的 PNG + 两行文本」推给主进程。
   * 挂一次就够，界面组件不必知道 Dock 的存在。
   *
   * 三条纪律：
   * 1. **不用 rAF**：导出时窗口常在后台，rAF 会被挂起 → Dock 停在第一帧；
   * 2. **1000ms 节流 + 文本签名去重**：同样的数字不重复画、不重复发 IPC；
   * 3. **终态一定收尾**：done / error / cancelled 都走 `dockFinish`，
   *    图标复位、休眠锁释放、窗口不在前台才弹通知。
   */
  import { onMount } from 'svelte';
  import iconUrl from '../assets/app-icon.png';
  import { app, exporter } from '../lib/store.svelte';
  import { workspaceSync } from '../lib/workspaceSync.svelte';
  import { telemetryOf } from '../lib/exportProgress';
  import { composeDockBadge, dockBadgePayload, dockBadgeSignature } from '../lib/dockBadge';
  import { bytesText, clockText } from '../lib/exportTelemetryText';

  /** 节流窗口：1s 一次（导出 1 小时 ≈ 3600 次绘制，可忽略）。 */
  const THROTTLE_MS = 1000;

  let baseImage: CanvasImageSource | null = null;
  let lastSignature = '';
  let lastAt = 0;
  let holding = false;
  /** 谁持有 Dock：导出 / 转写 / 代理。终态必须按来源判定，不能一律读 `exporter.result`。 */
  let holdingSource: 'export' | 'transcribe' | 'proxy' | '' = '';
  let finishedFor = '';

  onMount(() => {
    const img = new Image();
    img.onload = () => {
      baseImage = img;
    };
    img.src = iconUrl;
    return () => {
      // 卸载 / 热更新时不要留下「挂着 42%」的脏图标。
      if (holding) window.kikusub.dockFinish?.({ status: 'cancelled' });
    };
  });

  /**
   * 未叠加徽标的底图（PNG data URL）。
   *
   * 打包版 `build/icon.png` 不进 bundle，主进程的 `loadBase()` 可能一个候选都读不到；
   * 这里随 `dock:begin` 送一份底图过去当二道兜底，保证复位时**永远有图可回**。
   */
  function basePng(): string {
    if (!baseImage) return '';
    try {
      const canvas = document.createElement('canvas');
      canvas.width = 256;
      canvas.height = 256;
      const ctx = canvas.getContext('2d');
      if (!ctx) return '';
      ctx.clearRect(0, 0, 256, 256);
      ctx.drawImage(baseImage, 0, 0, 256, 256);
      return canvas.toDataURL('image/png');
    } catch {
      return '';
    }
  }

  function push(payload: ReturnType<typeof dockBadgePayload>, source: 'export' | 'transcribe' | 'proxy') {
    if (!holding) {
      holding = true;
      holdingSource = source;
      window.kikusub.dockBegin?.({ basePngDataUrl: basePng() });
    }
    const signature = dockBadgeSignature(payload);
    const now = Date.now();
    if (signature === lastSignature && now - lastAt < THROTTLE_MS) return;
    lastSignature = signature;
    lastAt = now;
    const pngDataUrl = composeDockBadge(baseImage, payload);
    if (!pngDataUrl) return;
    window.kikusub.setDockProgress?.({ ...payload, pngDataUrl, source });
  }

  function finish(
    status: 'done' | 'error' | 'cancelled',
    title: string,
    body: string,
    targetPath = '',
    silent = false,
  ) {
    if (!holding) return;
    holding = false;
    holdingSource = '';
    lastSignature = '';
    window.kikusub.dockFinish?.({ status, title, body, targetPath, silent });
  }

  /** 导出终态：错误 → 失败；无结果 → 取消；有结果 → 完成（同一结果只弹一次通知）。 */
  function finishExport() {
    const result = exporter.result;
    if (exporter.error) {
      finish('error', '任务失败', exporter.error);
      return;
    }
    if (!result) {
      finish('cancelled', '任务已取消', '');
      return;
    }
    const outputs = result.outputs ?? [];
    const body =
      outputs.length > 1
        ? `已导出 ${outputs.length} 个文件 · 共 ${bytesText(result.size)}`
        : `${result.name} · ${bytesText(result.size)} · 耗时 ${clockText(result.elapsed)}`;
    // 去重只压通知/弹跳：图标与休眠锁**必须**复位，否则 Dock 永远停在最后一张进度图。
    const duplicate = finishedFor === result.path;
    finishedFor = result.path;
    finish('done', '成片导出完成', body, result.path, duplicate);
  }

  /** 转写 / 代理终态：按 `app.job.status` 收尾（不看 `exporter.result`）。 */
  function finishJob() {
    const status = String(app.job?.status || '');
    if (status === 'error') finish('error', '任务失败', String(app.job?.error || '任务失败'));
    else if (status === 'done') finish('done', '任务完成', '');
    else finish('cancelled', '任务已取消', '');
  }

  $effect(() => {
    // 依赖收集：running / 进度 / 遥测 / 结果 / 错误都要参与。
    const running = exporter.running;
    const telemetry = telemetryOf(exporter);
    const etaS = exporter.run.etaS;
    const job = app.job;

    if (running) {
      finishedFor = '';
      push(dockBadgePayload(telemetry, etaS, telemetry.paused), 'export');
      return;
    }
    // 转写 / 压制代理复用同一条 Dock 通道（决策 #1：长任务都值得在 Dock 上看剩余时间）。
    if (job && job.status === 'running' && (app.jobKind === 'transcribe' || app.jobKind === 'proxy')) {
      const percent = Number(job.percent ?? 0);
      push(
        dockBadgePayload(
          { ...telemetry, percentFloat: percent, fps: 0, avgFps: 0 },
          workspaceSync.activeJob?.eta_s ?? null,
        ),
        app.jobKind,
      );
      return;
    }
    if (!holding) return;
    // 关键：按**持有者**判定终态。旧实现一律读 `exporter.result`，于是「先导出过一部片、
    // 再跑转写」时既无 error 又命中 `finishedFor === result.path`，finish() 永远不调用。
    if (holdingSource === 'export') finishExport();
    else finishJob();
  });
</script>
