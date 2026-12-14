/**
 * 本机 TTS 状态与动作（2026-12-14 从 store.svelte.ts 抽出，红线 11）。
 */

import { api, ttsAudioUrl, type TtsDownloadStatus, type TtsEngineInfo, type TtsVoiceInfo } from './api';
import * as ttsPrefs from './ttsPrefs';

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

// 朗读偏好的初始化与迁移在 `lib/ttsPrefs.ts`（纯函数，可脱浏览器测试）。
const prefs = {
  getItem: (key: string) => (typeof localStorage !== 'undefined' ? localStorage.getItem(key) : null),
};
const initialTtsSpeed = () => ttsPrefs.initialTtsSpeed(prefs);
const initialTtsVoiceId = () => ttsPrefs.initialTtsVoiceId(prefs);
const initialTtsDefaultKind = () => ttsPrefs.initialTtsDefaultKind(prefs);
const initialTtsDefaultVoiceId = () => ttsPrefs.initialTtsDefaultVoiceId(prefs);
const clampSpeed = ttsPrefs.clampSpeed;

export const tts = $state({
  loaded: false,
  available: false,
  system: [] as TtsVoiceInfo[],
  custom: [] as TtsVoiceInfo[],
  voiceId: initialTtsVoiceId(),
  speed: initialTtsSpeed(),
  /** 设置页的默认朗读偏好；空字符串表示跟随当前选中的音色。 */
  defaultKind: initialTtsDefaultKind(),
  defaultVoiceId: initialTtsDefaultVoiceId(),
  /** 克隆音色资产目录（outputs/voices），音色库的「在访达中打开」。 */
  voicesDir: '',
  engine: null as TtsEngineInfo | null,
  download: null as TtsDownloadStatus | null,
  loading: false,
  playing: false,
  /** 正在朗读 / 生成的是哪一条字幕；-1 = 音色试听，-2 = 调用方用 `tag` 标记的非字幕文本 */
  index: -1,
  /**
   * 非字幕文本的播放标识（第二引擎复核卡片的「朗读对照」用）。
   * 空串 = 按字幕下标朗读（字幕表 / TTS 卡片）。
   */
  tag: '',
  filename: '',
  error: '',
});

let ttsAudio: HTMLAudioElement | null = null;
/** 防止「点了 A，又点 B」时 A 的慢请求回来把 B 的播放顶掉。 */
let ttsSeq = 0;
let ttsPollTimer: ReturnType<typeof setInterval> | null = null;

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

/** 当前选中的音色（找不到时返回 null，界面据此提示「音色已失效」）。 */
export function ttsVoice(): TtsVoiceInfo | null {
  return (
    tts.custom.find((voice) => voice.id === tts.voiceId) ||
    tts.system.find((voice) => voice.id === tts.voiceId) ||
    null
  );
}

/** 克隆模型是否真的可用（依赖装了 + 权重下了）。 */
export function cloneEngineReady(): boolean {
  return Boolean(tts.engine?.installed && tts.engine?.package_installed);
}

export async function loadTtsVoices() {
  if (!deps().app.connected) return;
  try {
    const data = await api.ttsVoices();
    tts.available = data.available;
    tts.system = data.system;
    tts.custom = data.custom;
    tts.engine = data.engine;
    tts.download = data.engine.download;
    tts.voicesDir = data.voices_dir || '';
    const known = [...data.system, ...data.custom].some((voice) => voice.id === tts.voiceId);
    if (!known) {
      // 默认偏好是克隆音色时，优先用用户保存的默认音色；没有就取最近一个。
      // 克隆音色还不存在就老实退回系统语音，不能让 TTS 变成“没有音色”。
      const preferred =
        tts.defaultKind === 'clone'
          ? data.custom.find((voice) => voice.id === tts.defaultVoiceId)?.id ||
            data.custom[0]?.id ||
            ''
          : '';
      tts.voiceId =
        preferred || data.default || data.system[0]?.id || data.custom[0]?.id || '';
    }
    localStorage.setItem('kikusub.ttsVoiceId', tts.voiceId);
    tts.loaded = true;
  } catch {
    tts.available = false;
    tts.loaded = true;
  }
}

export function setTtsVoiceId(voiceId: string) {
  tts.voiceId = voiceId;
  localStorage.setItem('kikusub.ttsVoiceId', voiceId);
  stopTts();
}

/**
 * 设置页切换默认朗读偏好。
 *
 * 切换后立刻把当前音色也换过去，否则用户会看到「默认设为克隆音色」但
 * TTS 面板仍选着 Kyoko，以为设置没生效。没有克隆音色时保留偏好，
 * 等用户建好音色后下次启动自动生效。
 */
export function setTtsDefaultKind(kind: 'system' | 'clone') {
  tts.defaultKind = kind === 'clone' ? 'clone' : 'system';
  localStorage.setItem('kikusub.ttsDefaultKind', tts.defaultKind);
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
    localStorage.removeItem('kikusub.ttsDefaultVoiceId');
    return;
  }
  const voice = tts.custom.find((item) => item.id === voiceId);
  if (!voice) return;
  tts.defaultKind = 'clone';
  tts.defaultVoiceId = voice.id;
  localStorage.setItem('kikusub.ttsDefaultKind', 'clone');
  localStorage.setItem('kikusub.ttsDefaultVoiceId', voice.id);
  setTtsVoiceId(voice.id);
}

export function setTtsSpeed(speed: number) {
  tts.speed = clampSpeed(speed);
  localStorage.setItem('kikusub.ttsSpeed', String(tts.speed));
  stopTts();
}

/** 朗读某一条字幕。再点一次同一条 = 停止。 */
export async function speakCue(index: number) {
  const cue = deps().app.cues[index];
  if (!cue) return;
  if (tts.playing && tts.index === index) {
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

/**
 * 朗读任意一段文本（「另一引擎复核」的 TTS 对照）。
 *
 * `tag` 由调用方给（例如 `so:3:alt`），界面据此判断哪个按钮在播；
 * `index=-2` 是「这段文字不属于字幕表」的哨兵，避免被字幕卡片当成当前句。
 */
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
  if (voice.kind === 'clone' && !cloneEngineReady()) {
    deps().toast('克隆模型还没就绪：先点「下载克隆模型」，或改用系统语音', 'warn');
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

/** 下载 OmniVoice 权重（约 3.3GB），期间轮询进度并刷新音色列表。 */
export async function downloadTtsModel() {
  try {
    tts.download = await api.downloadTtsModel();
  } catch (err) {
    deps().toast(`启动下载失败：${(err as Error).message}`, 'error');
    return;
  }
  if (ttsPollTimer) clearInterval(ttsPollTimer);
  ttsPollTimer = setInterval(async () => {
    try {
      const status = await api.ttsModelStatus();
      tts.download = status;
      if (status.status === 'done' || status.status === 'error') {
        if (ttsPollTimer) clearInterval(ttsPollTimer);
        ttsPollTimer = null;
        if (status.status === 'done') {
          deps().toast('克隆模型已就绪，可以试听日文效果了', 'info');
        } else {
          deps().toast(`模型下载失败：${status.error || '未知错误'}`, 'error');
        }
        await loadTtsVoices();
      }
    } catch {
      /* 轮询失败下一轮再试 */
    }
  }, 1500);
}

export async function uploadTtsVoice(name: string, path: string, refText = '') {
  const voice = await api.uploadTtsVoice({ path, name, ref_text: refText });
  await loadTtsVoices();
  setTtsVoiceId(voice.id);
  deps().toast(`已保存音色「${voice.name}」`, 'info');
  return voice;
}

/**
 * 一次上传多段参考音频：每段独立存成一个音色（OmniVoice 的克隆单位就是
 * 一段 3–10 秒的参考音频，不能把多段拼成同一个 embedding）。
 */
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
    // 中途失败也要把已经建好的音色刷出来，不能让界面上看不到它们。
    await loadTtsVoices();
    if (created.length) setTtsVoiceId(created[created.length - 1].id);
  }
  return created;
}

/** 从某句字幕在视频里的区间切出声线，建立克隆音色。 */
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
