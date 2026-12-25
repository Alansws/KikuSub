/**
 * 本机 TTS 状态与动作（2026-12-14 从 store.svelte.ts 抽出，红线 11）。
 *
 * 支持三档朗读：
 * - 系统语音（macOS `say`，零显存秒出）
 * - ZONOS3-Mini 极速克隆（Apple Silicon MLX 独立 worker，~1 秒/句，默认克隆引擎）
 * - OmniVoice 高保真克隆（PyTorch MPS，~7–8 秒/句）
 * 两套克隆引擎共用同一套 `tts.custom` 音色库。
 */

import {
  api,
  ttsAudioUrl,
  type TtsDownloadStatus,
  type TtsEngineInfo,
  type TtsVoiceInfo,
} from './api';
import type { CloneEngineKey } from './ttsApi';
import * as ttsPrefs from './ttsPrefs';

export type { CloneEngineKey };
export type TtsMode = ttsPrefs.TtsActiveMode;

export interface TtsBridge {
  app: any;
  play: any;
  toast: (...args: any[]) => void;
}

let bridge: TtsBridge | null = null;

export function registerTtsBridge(next: TtsBridge): void {
  bridge = next;
}

function deps(): TtsBridge {
  if (!bridge) throw new Error('tts bridge 尚未注册（应由 store.svelte.ts 初始化）');
  return bridge;
}

const prefs = {
  getItem: (key: string) => (typeof localStorage !== 'undefined' ? localStorage.getItem(key) : null),
};
const initialTtsSpeed = () => ttsPrefs.initialTtsSpeed(prefs);
const initialTtsVoiceId = () => ttsPrefs.initialTtsVoiceId(prefs);
const initialTtsDefaultKind = () => ttsPrefs.initialTtsDefaultKind(prefs);
const initialTtsDefaultVoiceId = () => ttsPrefs.initialTtsDefaultVoiceId(prefs);
const initialTtsCloneEngine = () => ttsPrefs.initialTtsCloneEngine(prefs);
const clampSpeed = ttsPrefs.clampSpeed;

export const CLONE_ENGINE_KEYS: readonly CloneEngineKey[] = ['zonos3', 'omnivoice'];

export const tts = $state({
  loaded: false,
  available: false,
  system: [] as TtsVoiceInfo[],
  custom: [] as TtsVoiceInfo[],
  voiceId: initialTtsVoiceId(),
  speed: initialTtsSpeed(),
  /** 设置页的默认朗读偏好（系统语音 / 克隆音色）。 */
  defaultKind: initialTtsDefaultKind(),
  defaultVoiceId: initialTtsDefaultVoiceId(),
  /** 当前/默认克隆引擎：`zonos3`（极速，默认）或 `omnivoice`（高保真）。 */
  cloneEngine: initialTtsCloneEngine() as CloneEngineKey,
  /** 克隆音色资产目录（outputs/voices），音色库的「在访达中打开」。 */
  voicesDir: '',
  /** 兼容字段：当前激活的克隆引擎信息。 */
  engine: null as TtsEngineInfo | null,
  /** 双克隆引擎状态表（zonos3 / omnivoice）。 */
  engines: {} as Record<string, TtsEngineInfo>,
  /** 兼容字段：当前引擎下载状态。 */
  download: null as TtsDownloadStatus | null,
  /** 按引擎拆分的下载状态表。 */
  downloads: {} as Record<string, TtsDownloadStatus>,
  loading: false,
  playing: false,
  /** 正在朗读 / 生成的是哪一条字幕；-1 = 音色试听，-2 = 调用方用 `tag` 标记的非字幕文本 */
  index: -1,
  /** 非字幕文本的播放标识（三版对照 / AI 判定卡片用）。 */
  tag: '',
  filename: '',
  error: '',
});

let ttsAudio: HTMLAudioElement | null = null;
let ttsSeq = 0;
const ttsPollTimers: Partial<Record<CloneEngineKey, ReturnType<typeof setInterval>>> = {};

function ttsAudioEl(): HTMLAudioElement {
  if (!ttsAudio) {
    ttsAudio = new Audio();
    ttsAudio.preload = 'auto';
    ttsAudio.onended = () => {
      tts.playing = false;
    };
    ttsAudio.onerror = () => {
      tts.playing = false;
      tts.error = '音频播放失败';
    };
  }
  return ttsAudio;
}

export function stopTts() {
  ttsSeq += 1;
  if (ttsAudio) {
    ttsAudio.pause();
    try {
      ttsAudio.currentTime = 0;
    } catch {
      /* 还没 loadedmetadata 时忽略 */
    }
  }
  tts.playing = false;
  tts.loading = false;
  tts.tag = '';
}

/** 清理系统语音展示名里的括号地区后缀（如 `Kyoko (日语（日本）)` → `Kyoko`）。 */
export function ttsDisplayName(voice: { name: string; kind: string }): string {
  if (voice.kind !== 'system') return voice.name;
  return voice.name.replace(/\s*[（(].*[）)]\s*$/, '').trim() || voice.name;
}

/** 当前选中的音色（找不到时返回 null）。 */
export function ttsVoice(): TtsVoiceInfo | null {
  return (
    tts.custom.find((voice) => voice.id === tts.voiceId) ||
    tts.system.find((voice) => voice.id === tts.voiceId) ||
    null
  );
}

/** 取指定克隆引擎元信息（不传则取当前激活的克隆引擎）。 */
export function cloneEngineInfo(key?: CloneEngineKey): TtsEngineInfo | null {
  const target = key ?? tts.cloneEngine;
  return tts.engines[target] ?? (target === 'omnivoice' ? tts.engine : null);
}

/** 指定克隆引擎（或当前选中的克隆引擎）是否真正可用（依赖装了 + 权重下了）。 */
export function cloneEngineReady(key?: CloneEngineKey): boolean {
  const info = cloneEngineInfo(key);
  return Boolean(info?.installed && info?.package_installed);
}

/** 任意一套克隆引擎是否就绪。 */
export function anyCloneEngineReady(): boolean {
  return CLONE_ENGINE_KEYS.some((key) => cloneEngineReady(key));
}

/** 当前核对台生效的朗读模式（`system` / `zonos3` / `omnivoice`）。 */
export function activeTtsMode(): TtsMode {
  return ttsPrefs.resolveTtsMode(ttsVoice()?.kind, tts.cloneEngine);
}

export function cloneEngineShortLabel(key: CloneEngineKey): string {
  return key === 'zonos3' ? '极速' : '高保真';
}

export function cloneEngineFullLabel(key: CloneEngineKey): string {
  return key === 'zonos3' ? 'ZONOS3 极速' : 'OmniVoice 高保真';
}

/** 供检查器听觉坞与三版对照 Tooltip 复用的统一摘要。 */
export function activeTtsSummary(): {
  mode: TtsMode;
  modeShort: string;
  engineFull: string;
  voiceLabel: string;
  ready: boolean;
  reason: string;
} {
  const voice = ttsVoice();
  const mode = activeTtsMode();
  if (mode === 'system') {
    const voiceLabel = voice ? ttsDisplayName(voice) : tts.loaded ? '无系统语音' : '读取中…';
    const ready = Boolean(voice);
    return {
      mode,
      modeShort: '系统',
      engineFull: '系统语音 · 零显存',
      voiceLabel,
      ready,
      reason: ready ? '' : '本机没有可用的日语系统语音',
    };
  }
  const info = cloneEngineInfo(mode);
  const ready = Boolean(voice && cloneEngineReady(mode));
  let reason = '';
  if (!voice) {
    reason = '还没有克隆音色：先截取当前句或上传参考音频';
  } else if (!info?.package_installed) {
    reason = mode === 'zonos3' ? '当前环境不支持 MLX 极速引擎' : '当前构建缺少 OmniVoice 依赖';
  } else if (!info?.installed) {
    reason =
      mode === 'zonos3'
        ? 'ZONOS3-Mini 权重未下载（约 1.1 GB）'
        : 'OmniVoice 权重未下载（约 3.3 GB）';
  }
  return {
    mode,
    modeShort: cloneEngineShortLabel(mode),
    engineFull: cloneEngineFullLabel(mode),
    voiceLabel: voice ? voice.name : '未建音色',
    ready,
    reason,
  };
}

export async function loadTtsVoices() {
  if (!deps().app.connected) return;
  try {
    const data = await api.ttsVoices();
    tts.available = data.available;
    tts.system = data.system;
    tts.custom = data.custom;
    const enginesMap: Record<string, TtsEngineInfo> = data.engines
      ? { ...data.engines }
      : { omnivoice: data.engine };
    tts.engines = enginesMap;
    const dlMap: Record<string, TtsDownloadStatus> = {};
    for (const [k, eng] of Object.entries(enginesMap)) {
      if (eng?.download) dlMap[k] = eng.download;
    }
    tts.downloads = dlMap;

    // 首次未显式存过偏好时：优先 zonos3（极速），若仅 omnivoice 已就绪则自动对齐它。
    const savedEngine =
      typeof localStorage !== 'undefined' ? localStorage.getItem(ttsPrefs.TTS_KEYS.cloneEngine) : null;
    if (!savedEngine) {
      const z3Ok = Boolean(enginesMap.zonos3?.installed && enginesMap.zonos3?.package_installed);
      const omniOk = Boolean(enginesMap.omnivoice?.installed && enginesMap.omnivoice?.package_installed);
      tts.cloneEngine = z3Ok || !omniOk ? 'zonos3' : 'omnivoice';
    }

    tts.engine = enginesMap[tts.cloneEngine] ?? data.engine;
    tts.download = tts.engine?.download ?? data.engine?.download ?? null;
    tts.voicesDir = data.voices_dir || '';

    const known = [...data.system, ...data.custom].some((voice) => voice.id === tts.voiceId);
    if (!known) {
      const preferred =
        tts.defaultKind === 'clone'
          ? data.custom.find((voice) => voice.id === tts.defaultVoiceId)?.id ||
            data.custom[0]?.id ||
            ''
          : '';
      tts.voiceId =
        preferred || data.default || data.system[0]?.id || data.custom[0]?.id || '';
    }
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('kikusub.ttsVoiceId', tts.voiceId);
    }
    tts.loaded = true;
  } catch {
    tts.available = false;
    tts.loaded = true;
  }
}

export function setTtsVoiceId(voiceId: string) {
  tts.voiceId = voiceId;
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem('kikusub.ttsVoiceId', voiceId);
  }
  stopTts();
}

export function setTtsCloneEngine(engine: CloneEngineKey) {
  const next = ttsPrefs.normalizeCloneEngine(engine);
  tts.cloneEngine = next;
  if (tts.engines[next]) {
    tts.engine = tts.engines[next];
    tts.download = tts.downloads[next] ?? tts.engines[next].download ?? null;
  }
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(ttsPrefs.TTS_KEYS.cloneEngine, next);
  }
  stopTts();
}

/** 核对台三档引擎一键切换（系统 / 极速克隆 / 高保真克隆）。 */
export function switchTtsMode(mode: TtsMode): { ok: boolean; needsVoice?: boolean } {
  if (mode === 'system') {
    const cur = ttsVoice();
    if (cur?.kind !== 'system') {
      const target = tts.system[0];
      if (target) setTtsVoiceId(target.id);
    } else {
      stopTts();
    }
    return { ok: true };
  }
  setTtsCloneEngine(mode);
  const cur = ttsVoice();
  if (cur?.kind !== 'clone') {
    const target =
      tts.custom.find((v) => v.id === tts.defaultVoiceId) || tts.custom[0];
    if (target) {
      setTtsVoiceId(target.id);
    } else {
      return { ok: false, needsVoice: true };
    }
  }
  return { ok: true };
}

/** 设置页切换默认朗读偏好（系统语音 / 克隆音色）。 */
export function setTtsDefaultKind(kind: 'system' | 'clone') {
  tts.defaultKind = kind === 'clone' ? 'clone' : 'system';
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem('kikusub.ttsDefaultKind', tts.defaultKind);
  }
  if (tts.defaultKind === 'clone') {
    const target =
      tts.custom.find((voice) => voice.id === tts.defaultVoiceId) || tts.custom[0];
    if (target) setTtsVoiceId(target.id);
    else stopTts();
  } else {
    const target = tts.system[0];
    if (target) setTtsVoiceId(target.id);
  }
}

/** 把某个克隆音色设为默认（音色库里的「设为默认」）。 */
export function setTtsDefaultVoiceId(voiceId: string) {
  if (!voiceId) {
    tts.defaultVoiceId = '';
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem('kikusub.ttsDefaultVoiceId');
    }
    return;
  }
  const voice = tts.custom.find((item) => item.id === voiceId);
  if (!voice) return;
  tts.defaultKind = 'clone';
  tts.defaultVoiceId = voice.id;
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem('kikusub.ttsDefaultKind', 'clone');
    localStorage.setItem('kikusub.ttsDefaultVoiceId', voice.id);
  }
  setTtsVoiceId(voice.id);
}

export function setTtsSpeed(speed: number) {
  tts.speed = clampSpeed(speed);
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem('kikusub.ttsSpeed', String(tts.speed));
  }
  stopTts();
}

/** 朗读某一条字幕。再点一次同一条 = 停止。 */
export async function speakCue(index: number) {
  const cue = deps().app.cues[index];
  if (!cue) return;
  if (tts.playing && tts.index === index && !tts.tag) {
    stopTts();
    return;
  }
  await speakText(cue.text, index);
}

/** 音色管理里的「试听」：优先读当前句，没有字幕时用固定样例。 */
export async function previewTtsVoice() {
  if (tts.playing && tts.index === -1 && !tts.tag) {
    stopTts();
    return;
  }
  const selected = deps().play ? deps().app.cues[deps().play.selected] : undefined;
  const sample = selected?.text?.trim() || 'こんにちは。これは音色のテストです。';
  await speakText(sample, -1);
}

/** 朗读任意一段文本（三版对照 / AI 判定卡片的朗读对照）。 */
export async function speakTextTagged(text: string, tag: string) {
  await speakText(text, -2, tag);
}

async function speakText(rawText: string, index: number, tag = '') {
  const text = (rawText || '').trim();
  if (!text) {
    deps().toast('这句没有文本，先输入日文再朗读', 'warn');
    return;
  }
  const voice = ttsVoice();
  if (!voice) {
    deps().toast('还没有可用音色，请先选择系统音色或新建克隆音色', 'warn');
    return;
  }
  const cloneKey = tts.cloneEngine;
  if (voice.kind === 'clone' && !cloneEngineReady(cloneKey)) {
    const label = cloneEngineFullLabel(cloneKey);
    deps().toast(`${label} 模型还没就绪：请先到设置下载，或切换引擎/系统语音`, 'warn');
    return;
  }
  const audio = ttsAudioEl();
  stopTts();
  const seq = ++ttsSeq;
  tts.loading = true;
  tts.index = index;
  tts.tag = tag;
  tts.error = '';
  try {
    const result = await api.synthesizeTts({
      text,
      voice_id: voice.id,
      speed: tts.speed,
      clone_engine: voice.kind === 'clone' ? cloneKey : '',
    });
    if (seq !== ttsSeq) return;
    tts.filename = result.filename;
    audio.src = ttsAudioUrl(result.filename);
    await audio.play();
    if (seq !== ttsSeq) {
      audio.pause();
      return;
    }
    tts.playing = true;
  } catch (err) {
    if (seq === ttsSeq) {
      tts.error = (err as Error).message;
      deps().toast(`TTS 失败：${(err as Error).message}`, 'error');
    }
  } finally {
    if (seq === ttsSeq) tts.loading = false;
  }
}

/** 下载指定克隆引擎权重（默认 `omnivoice` 保持向后兼容），期间独立轮询进度。 */
export async function downloadTtsModel(engine: CloneEngineKey = 'omnivoice') {
  const key = ttsPrefs.normalizeCloneEngine(engine);
  try {
    const st = await api.downloadTtsModel(key);
    tts.downloads = { ...tts.downloads, [key]: st };
    if (key === tts.cloneEngine) tts.download = st;
  } catch (err) {
    deps().toast(`启动下载失败：${(err as Error).message}`, 'error');
    return;
  }
  const prev = ttsPollTimers[key];
  if (prev) clearInterval(prev);
  ttsPollTimers[key] = setInterval(async () => {
    try {
      const status = await api.ttsModelStatus(key);
      tts.downloads = { ...tts.downloads, [key]: status };
      if (key === tts.cloneEngine) tts.download = status;
      if (status.status === 'done' || status.status === 'error') {
        const timer = ttsPollTimers[key];
        if (timer) clearInterval(timer);
        delete ttsPollTimers[key];
        const label = cloneEngineFullLabel(key);
        if (status.status === 'done') {
          deps().toast(`${label} 模型已就绪，可以试听日文效果了`, 'info');
        } else {
          deps().toast(`${label} 下载失败：${status.error || '未知错误'}`, 'error');
        }
        await loadTtsVoices();
      }
    } catch {
      /* 轮询失败下一轮再试 */
    }
  }, 1500);
}

/** 卸载指定克隆引擎权重并刷新状态。 */
export async function uninstallTtsModel(engine: CloneEngineKey) {
  const key = ttsPrefs.normalizeCloneEngine(engine);
  stopTts();
  const res = await api.uninstallTtsModel(key);
  await loadTtsVoices();
  return res;
}

export async function uploadTtsVoice(name: string, path: string, refText = '') {
  const voice = await api.uploadTtsVoice({ path, name, ref_text: refText });
  await loadTtsVoices();
  setTtsVoiceId(voice.id);
  deps().toast(`已保存音色「${voice.name}」`, 'info');
  return voice;
}

export async function uploadTtsVoices(
  paths: string[],
  onProgress?: (done: number, total: number, name: string) => void,
) {
  const created: TtsVoiceInfo[] = [];
  try {
    for (let i = 0; i < paths.length; i += 1) {
      const path = paths[i];
      const name = path.split('/').pop()?.replace(/\.[^.]+$/, '') || '新音色';
      onProgress?.(i, paths.length, name);
      created.push(await api.uploadTtsVoice({ path, name }));
      onProgress?.(i + 1, paths.length, name);
    }
  } finally {
    await loadTtsVoices();
    if (created.length) setTtsVoiceId(created[created.length - 1].id);
  }
  return created;
}

/** 从某句字幕在视频里的区间切出声线，建立共用克隆音色。 */
export async function extractTtsVoiceFromCue(index: number, name: string, refText = '') {
  const cue = deps().app.cues[index];
  if (!cue) throw new Error('这句字幕不存在');
  if (!deps().app.media) throw new Error('还没有导入视频，无法切片');
  const voice = await api.extractTtsVoice({
    media_id: deps().app.media.id,
    start: cue.start,
    end: cue.end,
    name,
    text: (refText || cue.text).trim(),
  });
  await loadTtsVoices();
  setTtsVoiceId(voice.id);
  deps().toast(`已从这句提取音色「${voice.name}」`, 'info');
  return voice;
}

export async function renameTtsVoice(voiceId: string, name: string) {
  const voice = await api.renameTtsVoice(voiceId, name);
  await loadTtsVoices();
  setTtsVoiceId(voice.id);
  return voice;
}

export async function updateTtsRefText(voiceId: string, refText: string) {
  const voice = await api.updateTtsRefText(voiceId, refText);
  await loadTtsVoices();
  return voice;
}

export async function deleteTtsVoice(voiceId: string) {
  await api.deleteTtsVoice(voiceId);
  await loadTtsVoices();
}
