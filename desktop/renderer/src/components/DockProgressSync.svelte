<script lang="ts">
  /**
   * Dock 双胶囊进度 + 防休眠 + 完成通知的**唯一接线点**（2026-12-13 E2/E3；2026-12-16 全任务统一）。
   *
   * 为什么是独立组件而不是塞进 `StatusBar`：它不渲染任何东西，只把
   * `selectActiveDockTask()` 选出的当前长任务画成「已画好的 PNG + 两行文本」推给主进程。
   * 任务优先级与 ETA 来源全在纯函数模块 `lib/dockTask.ts`（零 Svelte 依赖、可单测），
   * 这里只负责接线与节流。
   *
   * 三条纪律：
   * 1. **不用 rAF**：导出时窗口常在后台，rAF 会被挂起 → Dock 停在第一帧；
   * 2. **1000ms 节流 + 文本签名去重**：同样的数字不重复画、不重复发 IPC；
   * 3. **终态一定收尾**：done / error / cancelled 都走 `dockFinish`，
   *    图标复位、休眠锁释放、窗口不在前台才弹通知。
   */
  import { onMount } from 'svelte';
  import iconUrl from '../assets/app-icon.png';
  import { app, exporter, settings } from '../lib/store.svelte';
  import { workspaceSync } from '../lib/workspaceSync.svelte';
  import { ai } from '../lib/aiWorkspace.svelte';
  import { scriptAlign } from '../lib/scriptAlign.svelte';
  import { secondOpinion } from '../lib/secondOpinion.svelte';
  import { composeDockBadge, dockBadgePayload, dockBadgeSignature } from '../lib/dockBadge';
  import { bytesText, clockText } from '../lib/exportTelemetryText';
  import type { ExportTelemetry } from '../lib/exportProgress';
  import {
    dockCompletionMessage,
    selectActiveDockTask,
    type DockSource,
    type DockTaskSnapshot,
    type DockTerminalStatus,
  } from '../lib/dockTask';

  /** 节流窗口：1s 一次（导出 1 小时 ≈ 3600 次绘制，可忽略）。 */
  const THROTTLE_MS = 1000;

  let baseImage: CanvasImageSource | null = null;
  let lastSignature = '';
  let lastAt = 0;
  let holding = false;
  /** 谁持有 Dock（全工作流任务来源）。终态必须按来源判定，不能一律读 `exporter.result`。 */
  let holdingSource: DockSource | '' = '';
  let holdingId = '';
  let holdingSilent = false;
  let finishedFor = '';

  /** 全工作流统一选择器：优先级 1–8 见 `lib/dockTask.ts`。 */
  const active = $derived(
    selectActiveDockTask({
      exporter,
      job: app.job,
      ai,
      scriptAlign,
      secondOpinion,
      download: settings.download,
      activeLocalBatch: workspaceSync.activeLocalBatch,
      activeJob: workspaceSync.activeJob,
    }),
  );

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

  function push(task: DockTaskSnapshot) {
    if (holding && (holdingSource !== task.source || holdingId !== task.id)) {
      // 单槽任务理论上不会并发；若出现切换，静默复位旧持有再接管，避免残留脏图标/休眠锁。
      window.kikusub.dockFinish?.({ status: 'cancelled', silent: true });
      holding = false;
      holdingSource = '';
      holdingId = '';
      holdingSilent = false;
      lastSignature = '';
    }
    if (!holding) {
      holding = true;
      holdingSource = task.source;
      holdingId = task.id;
      holdingSilent = Boolean(task.silentFinish);
      if (task.source === 'export') finishedFor = '';
      lastSignature = '';
      window.kikusub.dockBegin?.({ basePngDataUrl: basePng() });
    } else if (task.silentFinish) {
      holdingSilent = true;
    }
    const payload = dockBadgePayload(
      { percentFloat: task.percentFloat } as ExportTelemetry,
      task.etaS,
      task.paused,
    );
    const signature = dockBadgeSignature(payload);
    const now = Date.now();
    if (signature === lastSignature && now - lastAt < THROTTLE_MS) return;
    lastSignature = signature;
    lastAt = now;
    const pngDataUrl = composeDockBadge(baseImage, payload);
    if (!pngDataUrl) return;
    window.kikusub.setDockProgress?.({ ...payload, pngDataUrl, source: task.source });
  }

  interface Completion {
    status: DockTerminalStatus;
    error: string;
    body: string;
    targetPath: string;
  }

  /** 按持有来源读取对应状态源的终态，不跨任务乱读。 */
  function completionOf(source: DockSource): Completion {
    if (source === 'export') {
      if (exporter.error) return { status: 'error', error: exporter.error, body: '', targetPath: '' };
      const result = exporter.result;
      if (!result) return { status: 'cancelled', error: '', body: '', targetPath: '' };
      const outputs = result.outputs ?? [];
      const body =
        outputs.length > 1
          ? `已导出 ${outputs.length} 个文件 · 共 ${bytesText(result.size)}`
          : `${result.name} · ${bytesText(result.size)} · 耗时 ${clockText(result.elapsed)}`;
      return { status: 'done', error: '', body, targetPath: result.path };
    }
    if (source === 'ai-polish' || source === 'ai-translate') {
      if (ai.jobError) return { status: 'error', error: ai.jobError, body: '', targetPath: '' };
      if (ai.progress >= 100) return { status: 'done', error: '', body: '', targetPath: '' };
      return { status: 'cancelled', error: '', body: '', targetPath: '' };
    }
    if (source === 'compare') {
      if (secondOpinion.status === 'error') {
        return { status: 'error', error: secondOpinion.error || '复核失败', body: '', targetPath: '' };
      }
      if (secondOpinion.status === 'done') return { status: 'done', error: '', body: '', targetPath: '' };
      return { status: 'cancelled', error: '', body: '', targetPath: '' };
    }
    if (source === 'download') {
      const dl = settings.download;
      if (dl?.status === 'error') return { status: 'error', error: dl.stage || '下载失败', body: '', targetPath: '' };
      if (dl?.status === 'done') {
        return { status: 'done', error: '', body: dl.label ? `${dl.label} 已就绪` : '', targetPath: '' };
      }
      return { status: 'cancelled', error: '', body: '', targetPath: '' };
    }
    if (source === 'local-batch') {
      const batch = workspaceSync.activeLocalBatch;
      if (batch && batch.status === 'error') {
        return { status: 'error', error: batch.stage || '本地批处理失败', body: '', targetPath: '' };
      }
      if (batch && batch.status === 'cancelled') {
        return { status: 'cancelled', error: '', body: '', targetPath: '' };
      }
      return { status: 'done', error: '', body: batch?.stage || '', targetPath: '' };
    }
    if (source === 'external') {
      const job = workspaceSync.activeJob;
      if (job && job.status === 'error') {
        return { status: 'error', error: job.stage || '后台任务失败', body: '', targetPath: '' };
      }
      if (job && job.status === 'cancelled') {
        return { status: 'cancelled', error: '', body: '', targetPath: '' };
      }
      return { status: 'done', error: '', body: job?.stage || '', targetPath: '' };
    }
    // app.job 系：transcribe / dual / proxy / script-align
    if (source === 'script-align' && scriptAlign.error) {
      return { status: 'error', error: scriptAlign.error, body: '', targetPath: '' };
    }
    const status = String(app.job?.status || '');
    if (status === 'error') {
      return { status: 'error', error: String(app.job?.error || '任务失败'), body: '', targetPath: '' };
    }
    if (status === 'done') {
      return { status: 'done', error: '', body: String(app.job?.stage || ''), targetPath: '' };
    }
    if (source === 'script-align' && scriptAlign.result) {
      return { status: 'done', error: '', body: scriptAlign.stage || '', targetPath: '' };
    }
    return { status: 'cancelled', error: '', body: '', targetPath: '' };
  }

  function finishCurrent() {
    if (!holding || !holdingSource) return;
    const source = holdingSource;
    const info = completionOf(source);
    const kind = source === 'external' ? String(workspaceSync.activeJob?.kind || '') : '';
    const copy = dockCompletionMessage(source, info.status, {
      error: info.error,
      body: info.body,
      kind,
    });
    // 去重只压通知/弹跳：图标与休眠锁**必须**复位，否则 Dock 永远停在最后一张进度图。
    let silent =
      holdingSilent ||
      source === 'compare' ||
      Boolean(source === 'external' && workspaceSync.activeJob?.silent_finish) ||
      Boolean(app.job?.silent_finish);
    if (source === 'export' && info.status === 'done') {
      const resultPath = exporter.result?.path || '';
      const duplicate = finishedFor === resultPath;
      finishedFor = resultPath;
      silent = silent || duplicate;
    }
    holding = false;
    holdingSource = '';
    holdingId = '';
    holdingSilent = false;
    lastSignature = '';
    window.kikusub.dockFinish?.({
      status: info.status,
      title: copy.title,
      body: copy.body,
      targetPath: info.targetPath,
      silent,
    });
  }

  $effect(() => {
    const task = active;
    if (task) {
      push(task);
      return;
    }
    if (holding) finishCurrent();
  });
</script>
