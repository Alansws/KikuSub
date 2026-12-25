/**
 * 设置页「朗读与音色」的偏好与双克隆引擎（ZONOS3-Mini / OmniVoice）状态机。
 *
 * 每个克隆引擎独立维护校验 / 下载 / 卸载进度状态，互不干扰，切页签不中断轮询。
 */
import { api } from '../api';
import type { CloneEngineKey } from '../ttsApi';
import { confirmSheet } from '../confirmSheet.svelte';
import {
  loadTtsVoices,
  setTtsDefaultKind,
  setTtsDefaultVoiceId,
  toast,
  tts,
} from '../store.svelte';
import {
  cloneEngineFullLabel,
  cloneEngineInfo,
  downloadTtsModel,
  setTtsCloneEngine,
  uninstallTtsModel,
} from '../ttsStore.svelte';

export type TtsUiState = 'idle' | 'verifying' | 'downloading' | 'done' | 'error';

export interface EngineUiSlot {
  uiState: TtsUiState;
  stageText: string;
  checking: boolean;
  uninstalling: boolean;
}

function emptySlot(): EngineUiSlot {
  return { uiState: 'idle', stageText: '', checking: false, uninstalling: false };
}

export const ttsEngineUi = $state<Record<CloneEngineKey, EngineUiSlot>>({
  zonos3: emptySlot(),
  omnivoice: emptySlot(),
});

// 兼容旧引用（默认映射到 omnivoice）
export const ttsPrefs = ttsEngineUi.omnivoice;

const uiTimers: Partial<Record<CloneEngineKey, ReturnType<typeof setTimeout>>> = {};
const lastDownloadStatuses: Partial<Record<CloneEngineKey, string>> = {};

export function clearTtsTimer(engine: CloneEngineKey = 'omnivoice') {
  const t = uiTimers[engine];
  if (t) {
    clearTimeout(t);
    delete uiTimers[engine];
  }
}

export function showTtsState(
  state: TtsUiState,
  stage = '',
  timeout = 0,
  engine: CloneEngineKey = 'omnivoice',
) {
  clearTtsTimer(engine);
  ttsEngineUi[engine].uiState = state;
  ttsEngineUi[engine].stageText = stage;
  if (timeout > 0) {
    uiTimers[engine] = setTimeout(() => {
      ttsEngineUi[engine].uiState = 'idle';
      ttsEngineUi[engine].stageText = '';
      delete uiTimers[engine];
    }, timeout);
  }
}

export function syncTtsDownloadState(engine?: CloneEngineKey) {
  const keys: CloneEngineKey[] = engine ? [engine] : ['zonos3', 'omnivoice'];
  for (const key of keys) {
    const dl = tts.downloads[key] ?? cloneEngineInfo(key)?.download;
    const status = dl?.status ?? 'idle';
    const prev = lastDownloadStatuses[key];
    if (!prev) {
      lastDownloadStatuses[key] = status;
      if (status === 'running') ttsEngineUi[key].uiState = 'downloading';
      continue;
    }
    if (status === prev) continue;
    const label = cloneEngineFullLabel(key);
    if (status === 'running') {
      clearTtsTimer(key);
      ttsEngineUi[key].uiState = 'downloading';
      ttsEngineUi[key].stageText = '';
    } else if (
      status === 'done' &&
      (prev === 'running' || ttsEngineUi[key].uiState === 'downloading')
    ) {
      showTtsState('done', `${label} 模型已就绪`, 1600, key);
    } else if (
      status === 'error' &&
      (prev === 'running' || ttsEngineUi[key].uiState === 'downloading')
    ) {
      showTtsState('error', dl?.error || `${label} 下载失败`, 4500, key);
    }
    lastDownloadStatuses[key] = status;
  }
}

export const ttsPercent = (engine: CloneEngineKey = 'omnivoice') => {
  const slot = ttsEngineUi[engine];
  const dl = tts.downloads[engine] ?? cloneEngineInfo(engine)?.download;
  return slot.uiState === 'downloading'
    ? (dl?.percent ?? 0)
    : slot.uiState === 'done'
      ? 100
      : null;
};

export const ttsBarState = (engine: CloneEngineKey = 'omnivoice') => {
  const s = ttsEngineUi[engine].uiState;
  return s === 'done' ? 'done' : s === 'error' ? 'error' : 'running';
};

export const ttsRightText = (engine: CloneEngineKey = 'omnivoice') => {
  const s = ttsEngineUi[engine].uiState;
  return s === 'verifying' ? '校验中' : s === 'error' ? '失败' : `${ttsPercent(engine) ?? 0}%`;
};

export const ttsStageLine = (engine: CloneEngineKey = 'omnivoice') => {
  const slot = ttsEngineUi[engine];
  const label = cloneEngineFullLabel(engine);
  const dl = tts.downloads[engine] ?? cloneEngineInfo(engine)?.download;
  return slot.uiState === 'verifying'
    ? `正在校验 ${label} 权重…`
    : slot.uiState === 'downloading'
      ? dl?.stage || `正在下载 ${label} 模型…`
      : slot.stageText;
};

export const ttsProgressVisible = (engine: CloneEngineKey = 'omnivoice') =>
  ttsEngineUi[engine].uiState !== 'idle';

const ttsRunning = (engine: CloneEngineKey) =>
  (tts.downloads[engine] ?? cloneEngineInfo(engine)?.download)?.status === 'running';

export async function onDownloadTts(engine: CloneEngineKey = 'omnivoice') {
  const slot = ttsEngineUi[engine];
  if (ttsRunning(engine) || slot.checking || slot.uninstalling) return;
  const info = cloneEngineInfo(engine);
  const label = cloneEngineFullLabel(engine);
  const sizeLabel = info?.approx_label ?? (engine === 'zonos3' ? '约 1.1 GB' : '约 3.3 GB');
  let needsDownload = !info?.installed;

  if (!needsDownload) {
    slot.checking = true;
    showTtsState('verifying', `正在校验 ${label} 权重…`, 0, engine);
    const started = Date.now();
    try {
      const result = await api.verifyTtsModel(engine);
      const remaining = 450 - (Date.now() - started);
      if (remaining > 0) await new Promise((resolve) => setTimeout(resolve, remaining));
      if (result.installed) {
        toast(`校验完成：${label} 权重文件完整`);
        await loadTtsVoices();
        showTtsState('done', `${label} 权重完整`, 1600, engine);
        return;
      }
      const missing = result.missing?.length ? `（缺少 ${result.missing.join('、')}）` : '';
      needsDownload = await confirmSheet({
        title: `补齐 ${label} 权重？`,
        message: `${label} 权重不完整${missing}。\n\n要现在重新下载补齐吗？系统语音不受影响。`,
        confirmLabel: '下载补齐',
      });
      if (!needsDownload) {
        showTtsState('idle', '', 0, engine);
        return;
      }
    } catch (err) {
      toast(`校验失败：${(err as Error).message}`, 'error');
      showTtsState('error', `校验失败：${(err as Error).message}`, 4000, engine);
      return;
    } finally {
      slot.checking = false;
    }
  } else if (
    !(await confirmSheet({
      title: `下载 ${label} 模型？`,
      message: `需下载 ${sizeLabel}。\n\n下载后可离线使用；两套克隆引擎共用同一音色库，系统语音兜底不受影响。`,
      confirmLabel: '下载',
    }))
  ) {
    return;
  }

  showTtsState('downloading', `准备下载 ${label} 模型…`, 0, engine);
  await downloadTtsModel(engine);
  if (!(tts.downloads[engine] ?? cloneEngineInfo(engine)?.download)) {
    showTtsState('error', '下载没有启动，请查看日志', 4000, engine);
  }
}

export async function onUninstallTts(engine: CloneEngineKey) {
  const slot = ttsEngineUi[engine];
  if (ttsRunning(engine) || slot.checking || slot.uninstalling) return;
  const info = cloneEngineInfo(engine);
  const label = cloneEngineFullLabel(engine);
  const sizeLabel = info?.approx_label ?? (engine === 'zonos3' ? '约 1.1 GB' : '约 3.3 GB');
  const ok = await confirmSheet({
    title: `卸载 ${label} 模型？`,
    message: `将删除本地权重文件（释放 ${sizeLabel}）。\n\n你的克隆音色库会保留，之后可随时重新下载。`,
    confirmLabel: '卸载',
    destructive: true,
  });
  if (!ok) return;
  slot.uninstalling = true;
  try {
    const res = await uninstallTtsModel(engine);
    const mb = Math.round((res.freed_bytes || 0) / (1024 * 1024));
    toast(`已卸载 ${label} 模型${mb > 0 ? `（释放 ${mb} MB）` : ''}`);
  } catch (err) {
    toast(`卸载失败：${(err as Error).message}`, 'error');
  } finally {
    slot.uninstalling = false;
  }
}

export function onTtsDefault(kind: 'system' | 'clone') {
  if (kind === 'clone' && !tts.custom.length) {
    toast('还没有克隆音色：先在核对台上传参考音频，或选中一句「从当前句截取」', 'warn');
    return;
  }
  setTtsDefaultKind(kind);
  toast(kind === 'clone' ? '默认朗读音色已切换为克隆音色' : '默认朗读音色已切换为系统语音');
}

export function onTtsCloneEngine(engine: CloneEngineKey) {
  setTtsCloneEngine(engine);
  toast(`默认克隆引擎已切换为 ${cloneEngineFullLabel(engine)}`);
}

export function onTtsDefaultVoice(event: Event) {
  setTtsDefaultVoiceId((event.currentTarget as HTMLSelectElement).value);
}

export function ttsDefaultVoice() {
  return tts.custom.find((voice) => voice.id === tts.defaultVoiceId) ?? null;
}
