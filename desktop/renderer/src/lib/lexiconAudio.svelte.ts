/**
 * 个人词库的原片原声播放与切片偏好（P4，2026-12-15）。
 *
 * - 捕获偏好（`kikusub.lexicon.captureAudio`）默认开启，存 localStorage；
 * - 播放：有 `audio_clip` 时先抛给 `<audio>` 播原声，404 / 解码失败时**静默回落**
 *   到核对台同款 TTS（不弹错、不打断复习）；
 * - 同时只播一个片段；再点同一条 = 停止。
 */
import { api, lexiconAudioUrl } from './api';
import type { LexiconExample } from './lexiconApi';

const PREF_KEY = 'kikusub.lexicon.captureAudio';
export const audioPref = $state({ capture: initialPref() });

function initialPref(): boolean {
  try {
    const raw = localStorage.getItem(PREF_KEY);
    return raw === null ? true : raw === '1';
  } catch {
    return true;
  }
}

export function setCaptureAudio(on: boolean): void {
  audioPref.capture = Boolean(on);
  try {
    localStorage.setItem(PREF_KEY, on ? '1' : '0');
  } catch {
    /* 隐私模式 / 配额满：不写偏好也不影响本次会话 */
  }
}

let node: HTMLAudioElement | null = null;
let playingKey = '';
let playSeq = 0;
export const clipPlayer = $state({ key: '', playing: false, loading: false });

function stopNode() {
  if (node) {
    node.pause();
    try {
      node.currentTime = 0;
    } catch {
      /* 尚未 loadedmetadata */
    }
  }
  node = null;
  clipPlayer.playing = false;
  clipPlayer.loading = false;
  playingKey = '';
}

/** 正在播 / 正在加载的原声 key（组件用来亮按钮）。 */
export function clipActive(key: string): boolean {
  return clipPlayer.key === key && (clipPlayer.playing || clipPlayer.loading);
}

/**
 * 播放一条例句的原声切片；`fallback` 在没有切片或播放失败时调用（通常是 TTS）。
 * 返回 true = 播的是原声，false = 已回落到 TTS（或无需播放）。
 */
export async function playExampleClip(
  key: string,
  example: { jp?: string; audio_clip?: string },
  fallback?: () => void | Promise<void>,
): Promise<boolean> {
  const clip = String(example?.audio_clip ?? '').trim();
  if (!clip) {
    if (fallback) await fallback();
    return false;
  }
  if (playingKey === key) {
    stopNode();
    const seq = ++playSeq;
    if (seq > 0) return true;
  }
  stopNode();
  const seq = ++playSeq;
  clipPlayer.key = key;
  clipPlayer.loading = true;
  const audio = new Audio();
  node = audio;
  playingKey = key;
  audio.preload = 'auto';
  let settled = false;
  const fallbackOnce = async () => {
    if (settled) return;
    settled = true;
    if (seq !== playSeq) return;
    stopNode();
    if (fallback) await fallback();
  };
  audio.onerror = () => void fallbackOnce();
  audio.onended = () => {
    if (seq === playSeq) stopNode();
  };
  audio.src = lexiconAudioUrl(clip);
  try {
    await audio.play();
    if (seq !== playSeq) return true;
    clipPlayer.loading = false;
    clipPlayer.playing = true;
    return true;
  } catch {
    await fallbackOnce();
    return false;
  }
}

export function stopLexiconClip(): void {
  playSeq += 1;
  stopNode();
}

/** 收录弹窗保存前裁当前句原声；没有媒体时直接跳过（调用方按当前会话已判断）。 */
export async function captureClipForCue(
  cardId: string,
  start: number,
  end: number,
): Promise<string> {
  const data = await api.captureLexiconClip({ card_id: cardId, start, end });
  return String(data.audio_clip || '');
}
