/**
 * Layer 3 · 设置与引擎下载动作（Package 2A）。
 */

import { api, logEvent } from './api';
import { beginDownload, failedDownload, reduceDownload } from './downloadState';
import { app, refreshConfig, settings, toast } from './state/kernel.svelte';

export async function loadSettings(force = false) {
  if (settings.data && !force) return settings.data;
  settings.loading = true;
  settings.error = '';
  try {
    settings.data = await api.getSettings();
    app.settings = settings.data.settings;
    return settings.data;
  } catch (err) {
    settings.error = (err as Error).message;
    logEvent('error', 'settings-load', settings.error);
    return null;
  } finally {
    settings.loading = false;
  }
}

export async function updateSettings(patch: Parameters<typeof api.patchSettings>[0]) {
  try {
    const data = await api.patchSettings(patch);
    settings.data = data;
    app.settings = data.settings;
    await refreshConfig();
    logEvent('info', 'settings-update', JSON.stringify(patch));
    toast('设置已保存');
    return data;
  } catch (err) {
    toast((err as Error).message, 'error');
    logEvent('error', 'settings-update', String(err), patch);
    return null;
  }
}

export async function toggleEngine(key: string, enabled: boolean) {
  const current = settings.data?.engines.find((e) => e.key === key);
  const keys = new Set(settings.data?.settings.enabled_engines ?? []);
  if (enabled) keys.add(key);
  else keys.delete(key);
  const ordered = (settings.data?.engines ?? []).map((e) => e.key).filter((k) => keys.has(k));
  const data = await updateSettings({ enabled_engines: ordered });
  if (data && current) {
    toast(enabled ? `已启用 ${current.label}` : `已停用 ${current.label}`);
  }
}

async function runDownload(
  key: string,
  label: string,
  start: () => Promise<{ id: string }>,
) {
  if (settings.download?.status === 'running') {
    toast('已有模型正在下载，请等它完成', 'warn');
    return;
  }
  settings.download = beginDownload(key, label);
  logEvent('info', 'engine-download-start', key);
  try {
    const job = await start();
    api.streamJob(job.id, (ev) => {
      const next = reduceDownload(settings.download, key, ev);
      if (!next) return;
      settings.download = next;
      if (ev.type === 'done') {
        toast(`${label} 已就绪`);
        logEvent('info', 'engine-download-done', key);
        void loadSettings(true);
        void refreshConfig();
      }
      if (ev.type === 'error') {
        toast(`下载失败：${next.stage}`, 'error');
        logEvent('error', 'engine-download-failed', key, ev.message);
      }
    });
  } catch (err) {
    settings.download = failedDownload(key, label, (err as Error).message);
    toast((err as Error).message, 'error');
    logEvent('error', 'engine-download-start', key, String(err));
  }
}

export async function downloadEngine(key: string) {
  const info = settings.data?.engines.find((e) => e.key === key);
  await runDownload(key, info?.label ?? key, () => api.downloadEngine(key));
}

export async function downloadVadAsset(key: string) {
  const info = settings.data?.vad_assets?.find((a) => a.key === key);
  await runDownload(key, info?.label ?? key, () => api.downloadVadAsset(key));
}
